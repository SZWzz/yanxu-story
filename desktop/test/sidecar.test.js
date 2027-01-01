'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const childProcess = require('node:child_process');
const path = require('node:path');

const { SidecarSupervisor, sidecarEnvironment } = require('../src/sidecar');

const FIXTURE = path.join(__dirname, 'fixtures', 'fake-sidecar.js');

function supervisor(overrides = {}) {
  const lines = [];
  const instance = new SidecarSupervisor({
    spawn: childProcess.spawn,
    logger: (event, detail) => lines.push([event, detail]),
    ...overrides,
  });
  instance._lines = lines;
  return instance;
}

function launch(instance, mode, extra = {}) {
  return instance.start({
    command: process.execPath,
    args: [FIXTURE, mode, ...(extra.args || [])],
    env: { PATH: process.env.PATH },
    healthTimeoutMs: extra.healthTimeoutMs || 10000,
    portAttempts: extra.portAttempts || 1,
  });
}

function waitFor(predicate, timeoutMs = 4000) {
  const started = Date.now();
  return new Promise((resolve, reject) => {
    const tick = () => {
      if (predicate()) return resolve();
      if (Date.now() - started > timeoutMs) return reject(new Error('condition not met in time'));
      setTimeout(tick, 20);
    };
    tick();
  });
}

function isAlive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return error.code === 'EPERM';
  }
}

test('start resolves only after /health is healthy, and reports the loopback origin', async () => {
  const instance = supervisor();
  try {
    const result = await launch(instance, 'healthy');

    assert.equal(instance.state, 'running');
    assert.match(instance.origin, /^http:\/\/127\.0\.0\.1:\d+$/);
    assert.equal(result.port, instance.port);
    assert.equal(result.health.status, 'healthy');
  } finally {
    await instance.stop({ timeoutMs: 2000 });
  }
});

test('a degraded sidecar is refused instead of being shown as an empty workspace', async () => {
  const instance = supervisor();
  await assert.rejects(launch(instance, 'degraded'), (error) => {
    assert.equal(error.code, 'sidecar-degraded');
    assert.match(error.message, /暂时无法打开工作区|退出/);
    return true;
  });
  assert.equal(instance.state, 'stopped');
});

test('a missing UI build is refused with a packaging-specific reason', async () => {
  const instance = supervisor();
  await assert.rejects(launch(instance, 'no-ui'), (error) => {
    assert.equal(error.code, 'sidecar-ui-not-built');
    return true;
  });
});

test('a crash before health fails fast and keeps the stderr evidence', async () => {
  const instance = supervisor();
  const started = Date.now();
  await assert.rejects(launch(instance, 'crash'), (error) => {
    assert.equal(error.code, 'sidecar-exited');
    assert.match(error.detail, /deliberate crash/);
    return true;
  });
  assert.ok(Date.now() - started < 5000, 'must not wait for the health timeout');
  assert.equal(instance.state, 'stopped');
});

test('a port conflict is retried on a fresh port', async () => {
  const attempts = [];
  const instance = supervisor({
    findFreePort: async () => (attempts.length === 0 ? 45991 : 45992),
    spawn: (command, args, options) => {
      attempts.push(options.env.PORT);
      const mode = attempts.length === 1 ? 'port-conflict' : 'healthy';
      return childProcess.spawn(process.execPath, [FIXTURE, mode], options);
    },
  });
  try {
    const result = await launch(instance, 'healthy', { portAttempts: 2 });
    assert.equal(attempts.length, 2);
    assert.equal(result.port, 45992);
    assert.notEqual(attempts[0], attempts[1]);
  } finally {
    await instance.stop({ timeoutMs: 2000 });
  }
});

test('stop terminates the sidecar and the helper process it spawned', async () => {
  const instance = supervisor();
  const result = await launch(instance, 'with-child');
  const parentPid = instance.child.pid;
  const grandchildLine = instance._lines.find(
    ([event, line]) => event === 'sidecar.stdout' && String(line).startsWith('grandchild '),
  );
  assert.ok(grandchildLine, 'fixture should report its helper pid');
  const grandchildPid = Number(String(grandchildLine[1]).split(' ')[1]);
  assert.ok(isAlive(parentPid) && isAlive(grandchildPid));

  await instance.stop({ timeoutMs: 2000 });

  await waitFor(() => !isAlive(grandchildPid));
  assert.equal(isAlive(grandchildPid), false);
  assert.equal(instance.state, 'stopped');
  assert.ok(result.port > 0);
});

test('a sidecar that ignores SIGTERM is force-killed at the deadline', async () => {
  const instance = supervisor();
  const result = await launch(instance, 'ignore-sigterm');
  const pid = instance.child.pid;

  const stopResult = await instance.stop({ timeoutMs: 300 });

  assert.equal(stopResult.forced, true);
  await waitFor(() => !isAlive(pid));
  assert.equal(isAlive(pid), false);
});

test('stopping while the sidecar is still starting leaves nothing behind', async () => {
  const instance = supervisor();
  const starting = launch(instance, 'healthy', { args: ['2500'] });
  await waitFor(() => instance.child && instance.child.pid);
  const pid = instance.child.pid;

  await instance.stop({ timeoutMs: 2000 });

  await assert.rejects(starting, (error) => {
    assert.equal(error.code, 'sidecar-cancelled');
    return true;
  });
  await waitFor(() => !isAlive(pid));
  assert.equal(isAlive(pid), false);
  assert.equal(instance.state, 'stopped');
});

test('an unexpected exit is reported as crashed, not as a running sidecar', async () => {
  const exits = [];
  const instance = supervisor({ onExit: (info) => exits.push(info) });
  await launch(instance, 'healthy');
  const pid = instance.child.pid;

  process.kill(pid, 'SIGKILL');
  const info = await instance.waitForExit();
  await waitFor(() => instance.state === 'crashed');

  if (process.platform === 'win32') {
    assert.equal(info.signal, null);
    assert.ok(Number.isInteger(info.code) && info.code !== 0);
  } else {
    assert.equal(info.signal, 'SIGKILL');
  }
  assert.equal(exits.length, 1);
  assert.equal(instance.state, 'crashed');
  assert.equal(isAlive(pid), false);
});

test('starting twice is refused instead of spawning a second engine', async () => {
  const instance = supervisor();
  try {
    await launch(instance, 'healthy');
    await assert.rejects(launch(instance, 'healthy'), (error) => error.code === 'sidecar-busy');
  } finally {
    await instance.stop({ timeoutMs: 2000 });
  }
});

test('the sidecar environment passes absolute locations and a loopback bind', () => {
  const env = sidecarEnvironment(
    { PATH: '/usr/bin' },
    {
      workspaceRoot: 'relative/vault',
      pluginsDir: 'relative/plugins',
      configFile: 'config.yaml',
      resourceRoot: '.',
    },
  );

  assert.equal(env.STORYIDE_HOST, '127.0.0.1');
  assert.equal(env.NOTES_DIR, path.resolve('relative/vault'));
  assert.equal(env.PLUGINS_DIR, path.resolve('relative/plugins'));
  assert.equal(env.STORYIDE_CONFIG_FILE, path.resolve('config.yaml'));
  assert.equal(env.STORYIDE_RESOURCE_ROOT, path.resolve('.'));
  assert.equal(env.PATH, '/usr/bin');
});

test('on Windows the whole process tree is stopped with taskkill /T /F', async () => {
  const calls = [];
  const instance = supervisor({
    platform: 'win32',
    // Simulate `taskkill`: the real child is a POSIX node process, so killing it
    // here is what taskkill would have done on Windows.
    execFileSync: (command, args, options) => {
      calls.push({ command, args, options });
      try {
        process.kill(instance.child.pid, 'SIGKILL');
      } catch {
        /* already gone */
      }
    },
  });
  const result = await launch(instance, 'healthy');
  const pid = instance.child.pid;

  const stopped = await instance.stop({ timeoutMs: 2000 });

  assert.equal(stopped.forced, true);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].command, 'taskkill');
  assert.deepEqual(calls[0].args, ['/pid', String(pid), '/T', '/F']);
  assert.equal(calls[0].options.windowsHide, true);
  assert.equal(result.port > 0, true);
  assert.equal(instance.state, 'stopped');
});

test('a failing taskkill falls back to signalling the child directly', async () => {
  const instance = supervisor({
    platform: 'win32',
    execFileSync: () => {
      throw new Error('taskkill unavailable');
    },
  });
  await launch(instance, 'healthy');
  const pid = instance.child.pid;

  const result = await instance.stop({ timeoutMs: 2000 });

  assert.equal(result.exited, true);
  await waitFor(() => !isAlive(pid));
  assert.equal(isAlive(pid), false);
});

test('sidecarEnvironment injects bundled llama-server path only when not overridden', () => {
  const cfg = {
    workspaceRoot: '/tmp/ws',
    pluginsDir: '/tmp/plugins',
    configFile: '/tmp/config.yaml',
    resourceRoot: '/tmp/res',
    llamaServerPath: '/tmp/app/Contents/Resources/llama/llama-server',
  };
  const env = sidecarEnvironment({}, cfg);
  assert.equal(env.STORYIDE_LLAMA_SERVER, path.resolve(cfg.llamaServerPath));
  assert.equal(env.STORYIDE_LLAMA_BUNDLED, '1');

  const overridden = sidecarEnvironment({ STORYIDE_LLAMA_SERVER: '/custom/llama-server' }, cfg);
  assert.equal(overridden.STORYIDE_LLAMA_SERVER, '/custom/llama-server');
  assert.equal(overridden.STORYIDE_LLAMA_BUNDLED, undefined);
});
