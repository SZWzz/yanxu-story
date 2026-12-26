'use strict';

/**
 * Preload scripts run in a sandbox, so they cannot import `src/ipc.js` — the
 * channel strings are necessarily duplicated. This test keeps the copy honest:
 * a renamed channel in either place fails here instead of turning into a
 * silently dead button in the packaged app.
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const { CHANNELS } = require('../src/ipc');

const SOURCE = fs.readFileSync(path.join(__dirname, '..', 'src', 'preload.js'), 'utf8');

test('every shell channel appears verbatim in the preload bridge', () => {
  for (const channel of Object.values(CHANNELS)) {
    assert.ok(SOURCE.includes(`'${channel}'`), `preload.js is missing ${channel}`);
  }
});

test('the bridge exposes only workspace, appearance, and update commands', () => {
  const exposed = [...SOURCE.matchAll(/^\s{2}(\w+):/gm)].map((match) => match[1]).sort();
  assert.deepEqual(exposed, [
    'cancelUpdateDownload',
    'checkForUpdates',
    'chooseWorkspace',
    'confirmDefaultWorkspace',
    'downloadUpdate',
    'getStatus',
    'getUpdateState',
    'initialTheme',
    'isDesktop',
    'onStatus',
    'onUpdate',
    'openDownloadedUpdate',
    'platform',
    'quit',
    'restartServer',
    'retryBoot',
    'revealWorkspace',
    'setTheme',
    'setUpdatePreferences',
    'switchWorkspace',
  ]);
});

test('the bridge never hands the renderer a filesystem or process API', () => {
  for (const forbidden of [
    'require(\'node:fs\')',
    'require("node:fs")',
    'child_process',
    'shell.openPath',
    'webContents',
  ]) {
    assert.equal(SOURCE.includes(forbidden), false, `preload must not expose ${forbidden}`);
  }
});

test('the main window keeps Node out of the renderer', () => {
  const main = fs.readFileSync(path.join(__dirname, '..', 'src', 'main.js'), 'utf8');

  assert.match(main, /nodeIntegration:\s*false/);
  assert.match(main, /contextIsolation:\s*true/);
  assert.match(main, /sandbox:\s*true/);
  assert.match(main, /webviewTag:\s*false/);
});
