#!/usr/bin/env node
'use strict';

/**
 * Packaged smoke test: prove the installed layout really runs the bundled sidecar
 * against the chosen workspace, and that the workspace survives a restart.
 *
 * The sequence is the acceptance path in miniature:
 *   1. launch the packaged app with a fresh workspace → it must reach `ready` and
 *      load the app origin (not the boot page);
 *   2. start the *bundled* sidecar directly on that same workspace, create a
 *      project and write a note through the HTTP API → the file must land inside
 *      `<workspace>/.storyide/projects/<id>/notes`;
 *   3. launch the packaged app again on the same workspace → same absolute
 *      workspace root, and the note written in step 2 is still there.
 *
 * Nothing is written to the developer's real vault: everything lives in a temp
 * directory that is removed afterwards unless `--keep` is passed.
 *
 * Usage: node desktop/scripts/smoke-packaged-app.js [--app <binary>] [--keep]
 */

const { spawn } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');

const DESKTOP_ROOT = path.resolve(__dirname, '..');
const PRODUCT = 'Yanxu Story';
const APP_TIMEOUT_MS = 240000;
const SIDECAR_TIMEOUT_MS = 120000;

function candidateExecutable() {
  const platformDir = `${PRODUCT}-${process.platform}-${process.arch}`;
  if (process.platform === 'darwin') {
    return path.join(DESKTOP_ROOT, 'out', platformDir, `${PRODUCT}.app`, 'Contents', 'MacOS', PRODUCT);
  }
  if (process.platform === 'win32') {
    return path.join(DESKTOP_ROOT, 'out', platformDir, `${PRODUCT}.exe`);
  }
  return path.join(DESKTOP_ROOT, 'out', platformDir, PRODUCT);
}

function bundleSidecar(executable) {
  if (process.platform === 'darwin') {
    const resources = path.resolve(executable, '..', '..', 'Resources');
    return {
      binary: path.join(resources, 'sidecar', 'yanxu-sidecar'),
      resourceRoot: path.join(resources, 'sidecar', '_internal'),
    };
  }
  const resources = path.join(path.dirname(executable), 'resources');
  return {
    binary: path.join(resources, 'sidecar', process.platform === 'win32' ? 'yanxu-sidecar.exe' : 'yanxu-sidecar'),
    resourceRoot: path.join(resources, 'sidecar', '_internal'),
  };
}

function parseArgs(argv) {
  const options = { app: candidateExecutable(), keep: false };
  for (let index = 0; index < argv.length; index += 1) {
    if (argv[index] === '--app') options.app = path.resolve(argv[index + 1]);
    if (argv[index] === '--keep') options.keep = true;
  }
  return options;
}

function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitFor(predicate, timeoutMs, what) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const value = await predicate();
    if (value) return value;
    await sleep(200);
  }
  throw new Error(`timed out waiting for ${what}`);
}

async function launchApp({ app, workspace, userData, cwd }) {
  const resultFile = path.join(userData, 'smoke-result.json');
  try {
    fs.rmSync(resultFile);
  } catch {
    /* first run */
  }
  const child = spawn(app, [], {
    cwd,
    env: {
      ...process.env,
      YANXU_DESKTOP_SMOKE_WORKSPACE: workspace,
      YANXU_DESKTOP_USER_DATA: userData,
      YANXU_DESKTOP_SMOKE_RESULT: resultFile,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let output = '';
  child.stdout.on('data', (chunk) => {
    output += chunk;
  });
  child.stderr.on('data', (chunk) => {
    output += chunk;
  });

  const report = await waitFor(
    () => (fs.existsSync(resultFile) ? JSON.parse(fs.readFileSync(resultFile, 'utf8')) : null),
    APP_TIMEOUT_MS,
    'the packaged app smoke report',
  );
  const exit = await new Promise((resolve) => {
    if (child.exitCode !== null) return resolve({ code: child.exitCode, signal: child.signalCode });
    const timer = setTimeout(() => {
      child.kill('SIGKILL');
      resolve({ code: 'timeout', signal: null });
    }, 30000);
    child.once('exit', (code, signal) => {
      clearTimeout(timer);
      resolve({ code, signal });
    });
  });
  return { report, exit, output };
}

async function withBundledSidecar({ binary, resourceRoot, workspace, pluginsDir, run }) {
  const port = await freePort();
  const origin = `http://127.0.0.1:${port}`;
  const child = spawn(binary, [], {
    cwd: os.tmpdir(),
    env: {
      ...process.env,
      NOTES_DIR: workspace,
      PLUGINS_DIR: pluginsDir,
      STORYIDE_CONFIG_FILE: path.join(resourceRoot, 'config.yaml'),
      STORYIDE_RESOURCE_ROOT: resourceRoot,
      STORYIDE_HOST: '127.0.0.1',
      PORT: String(port),
      DEMO_MODE: 'false',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  try {
    await waitFor(async () => {
      try {
        const response = await fetch(`${origin}/health`);
        return response.ok;
      } catch {
        return false;
      }
    }, SIDECAR_TIMEOUT_MS, 'the bundled sidecar health check');
    return await run(origin);
  } finally {
    child.kill('SIGTERM');
    await new Promise((resolve) => {
      const timer = setTimeout(() => {
        child.kill('SIGKILL');
        resolve();
      }, 15000);
      child.once('exit', () => {
        clearTimeout(timer);
        resolve();
      });
    });
  }
}

async function postJson(origin, pathname, body) {
  const response = await fetch(`${origin}${pathname}`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  });
  const payload = await response.json().catch(() => null);
  return { status: response.status, payload };
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  if (!fs.existsSync(options.app)) {
    throw new Error(`packaged app not found: ${options.app} (run \`npm --prefix desktop run make\` first)`);
  }
  const sidecar = bundleSidecar(options.app);
  if (!fs.existsSync(sidecar.binary)) {
    throw new Error(`bundled sidecar not found: ${sidecar.binary}`);
  }

  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'yanxu-packaged-smoke-'));
  const workspace = path.join(root, 'vault');
  const userData = path.join(root, 'user-data');
  const cwd = path.join(root, 'cwd');
  const plugins = path.join(root, 'plugins');
  for (const directory of [workspace, userData, cwd, plugins]) fs.mkdirSync(directory, { recursive: true });

  const expectedRoot = fs.realpathSync(workspace);
  const problems = [];
  const evidence = { app: options.app, sidecar: sidecar.binary, workspace: expectedRoot };

  // 1. First launch on an empty workspace.
  const first = await launchApp({ app: options.app, workspace, userData, cwd });
  evidence.firstRun = { report: first.report, exit: first.exit };
  if (first.report.ok !== true) problems.push('first launch report.ok was not true');
  if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(String(first.report.serverOrigin))) {
    problems.push(`first launch origin is not loopback: ${first.report.serverOrigin}`);
  }
  if (!String(first.report.loadedUrl || '').startsWith(String(first.report.serverOrigin))) {
    problems.push(`first launch loaded ${first.report.loadedUrl} instead of the app origin`);
  }
  if (first.report.workspaceRoot !== expectedRoot) {
    problems.push(`first launch workspaceRoot=${first.report.workspaceRoot}`);
  }
  if (first.report.apiConfig?.workspaceRoot !== expectedRoot) {
    problems.push(`first launch /api/config workspaceRoot=${first.report.apiConfig?.workspaceRoot}`);
  }
  if (first.exit.code === 'timeout') problems.push('first launch did not quit');

  // 2. Create a project and write a note through the bundled sidecar.
  let notePath = null;
  try {
    evidence.project = await withBundledSidecar({
      binary: sidecar.binary,
      resourceRoot: sidecar.resourceRoot,
      workspace,
      pluginsDir: plugins,
      run: async (origin) => {
        const created = await postJson(origin, '/api/story/projects', {
          project_id: 'smoke-project',
          name: 'Smoke project',
          description: 'created by the packaged smoke test',
        });
        if (created.status !== 200) throw new Error(`create project returned ${created.status}`);
        const written = await postJson(origin, '/api/notes/Smoke.md?project_id=smoke-project', {
          content: '# Smoke\n\nwritten by the packaged smoke test\n',
          if_absent: true,
          operation_id: 'packaged-smoke-note-1',
        });
        if (written.status >= 300) throw new Error(`write note returned ${written.status}`);
        return { createStatus: created.status, noteStatus: written.status };
      },
    });
  } catch (error) {
    problems.push(`project/note step failed: ${error && error.message}`);
  }
  notePath = path.join(workspace, '.storyide', 'projects', 'smoke-project', 'notes', 'Smoke.md');
  if (!fs.existsSync(notePath)) {
    problems.push(`note was not written under the workspace: ${notePath}`);
  } else {
    evidence.noteBytes = fs.statSync(notePath).size;
  }

  // 3. Second launch on the same workspace: same root, data still present.
  const second = await launchApp({ app: options.app, workspace, userData, cwd });
  evidence.secondRun = { report: second.report, exit: second.exit };
  if (second.report.ok !== true) problems.push('second launch report.ok was not true');
  if (second.report.workspaceRoot !== first.report.workspaceRoot) {
    problems.push(
      `restart changed the workspace root: ${first.report.workspaceRoot} → ${second.report.workspaceRoot}`,
    );
  }
  if (!fs.existsSync(notePath)) problems.push('the note disappeared after the restart');
  if (second.exit.code === 'timeout') problems.push('second launch did not quit');

  for (const stray of [path.join(cwd, '.storyide'), path.join(root, '.storyide')]) {
    if (fs.existsSync(stray)) problems.push(`state leaked outside the workspace: ${stray}`);
  }

  const summary = { ...evidence, problems };
  console.log(JSON.stringify(summary, null, 2));
  if (options.keep) console.log(`kept ${root}`);
  else fs.rmSync(root, { recursive: true, force: true });

  if (problems.length) {
    const tail = `${first.output}\n${second.output}`.split('\n').slice(-30).join('\n');
    console.error(`smoke: FAILED\n${tail}`);
    process.exitCode = 1;
    return;
  }
  console.log('smoke: ok');
}

main().catch((error) => {
  console.error(`smoke: ${error && error.stack ? error.stack : error}`);
  process.exitCode = 1;
});
