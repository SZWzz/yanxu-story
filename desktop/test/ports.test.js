'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const {
  PREFERRED_PORTS,
  classifyHealth,
  findFreePort,
  findPreferredFreePort,
  originFor,
  waitForHealthy,
} = require('../src/ports');

function jsonResponse(status, body) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  };
}

test('the desktop bind address is loopback only', () => {
  assert.equal(originFor(4321), 'http://127.0.0.1:4321');
});

test('a healthy workspace requires a built UI', () => {
  assert.deepEqual(
    classifyHealth({ status: 'healthy', ready: true, ui: { built: true } }),
    { ready: true, reason: 'healthy', detail: '' },
  );
  const degraded = classifyHealth({ status: 'degraded', ready: false, ui: { built: true } });
  assert.equal(degraded.ready, false);
  assert.equal(degraded.reason, 'degraded');
  const missingUi = classifyHealth({ status: 'healthy', ready: true, ui: { built: false } });
  assert.equal(missingUi.ready, false);
  assert.equal(missingUi.reason, 'ui-not-built');
  assert.match(missingUi.detail, /重新安装/);
  assert.doesNotMatch(missingUi.detail, /frontend|构建产物/);
});

test('findFreePort returns a usable loopback port', async () => {
  const port = await findFreePort();
  assert.equal(typeof port, 'number');
  assert.ok(port > 0 && port < 65536);
});

test('findPreferredFreePort picks the first available preferred port and falls back to ephemeral port 0', async () => {
  assert.deepEqual(PREFERRED_PORTS, [47865, 47866, 47867, 47868, 47869]);
  const net = require('node:net');
  const blocker = net.createServer();
  await new Promise((resolve) => blocker.listen({ port: 0, host: '127.0.0.1' }, resolve));
  const blockedPort = blocker.address().port;
  const fallbackProbe = net.createServer();
  await new Promise((resolve) => fallbackProbe.listen({ port: 0, host: '127.0.0.1' }, resolve));
  const openPort = fallbackProbe.address().port;
  await new Promise((resolve) => fallbackProbe.close(resolve));

  try {
    const chosen = await findPreferredFreePort({ preferredPorts: [blockedPort, openPort] });
    assert.equal(chosen, openPort);

    const ephemeral = await findPreferredFreePort({ preferredPorts: [blockedPort] });
    assert.equal(typeof ephemeral, 'number');
    assert.ok(ephemeral > 0 && ephemeral !== blockedPort);
  } finally {
    await new Promise((resolve) => blocker.close(resolve));
  }
});

test('healthy is only reported after the server answers', async () => {
  const calls = [];
  const result = await waitForHealthy({
    origin: 'http://127.0.0.1:9',
    timeoutMs: 1000,
    intervalMs: 1,
    sleep: async () => {},
    fetchImpl: async () => {
      calls.push(1);
      return calls.length < 3 ? jsonResponse(503, {}) : jsonResponse(200, {
        status: 'healthy', ready: true, ui: { built: true },
      });
    },
  });

  assert.equal(result.ok, true);
  assert.equal(calls.length, 3);
});

test('a degraded service fails the gate instead of being shown as an empty workspace', async () => {
  const result = await waitForHealthy({
    origin: 'http://127.0.0.1:9',
    timeoutMs: 1000,
    intervalMs: 1,
    fetchImpl: async () => jsonResponse(200, { status: 'degraded', ready: false, ui: { built: true } }),
  });

  assert.equal(result.ok, false);
  assert.equal(result.reason, 'degraded');
});

test('an exited sidecar aborts the wait before the timeout', async () => {
  let stopped = false;
  const started = Date.now();
  const result = await waitForHealthy({
    origin: 'http://127.0.0.1:9',
    timeoutMs: 30000,
    intervalMs: 5,
    isStopped: () => stopped,
    fetchImpl: async () => {
      stopped = true;
      throw new Error('connection refused');
    },
  });

  assert.equal(result.ok, false);
  assert.equal(result.reason, 'sidecar-exited');
  assert.ok(Date.now() - started < 5000);
});

test('a timeout is reported as a timeout with the last seen reason', async () => {
  const result = await waitForHealthy({
    origin: 'http://127.0.0.1:9',
    timeoutMs: 30,
    intervalMs: 1,
    sleep: async () => {},
    fetchImpl: async () => {
      throw new Error('connection refused');
    },
  });

  assert.equal(result.ok, false);
  assert.equal(result.reason, 'timeout');
  assert.match(result.detail, /unreachable/);
});
