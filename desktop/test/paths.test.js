'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const { desktopLayout, developmentInterpreter } = require('../src/paths');

const RESOURCES = path.join(path.sep, 'Applications', 'Yanxu Story.app', 'Contents', 'Resources');
const USER_DATA = path.join(path.sep, 'Users', 'author', 'Library', 'Application Support', 'Yanxu Story');

test('packaged macOS runs the frozen sidecar next to app.asar and reads resources from _internal', () => {
  const layout = desktopLayout({
    isPackaged: true,
    resourcesPath: RESOURCES,
    userDataPath: USER_DATA,
    platform: 'darwin',
  });

  assert.equal(layout.mode, 'packaged');
  assert.equal(layout.sidecar.command, path.join(RESOURCES, 'sidecar', 'yanxu-sidecar'));
  assert.deepEqual(layout.sidecar.args, []);
  assert.equal(layout.resourceRoot, path.join(RESOURCES, 'sidecar', '_internal'));
  assert.equal(layout.configFile, path.join(RESOURCES, 'sidecar', '_internal', 'config.yaml'));
  assert.equal(layout.pluginsDir, path.join(USER_DATA, 'plugins'));
  assert.equal(layout.llamaServerPath, path.join(RESOURCES, 'llama', 'llama-server'));
});

test('packaged Windows uses the .exe suffix', () => {
  const layout = desktopLayout({
    isPackaged: true,
    resourcesPath: 'C:\\Program Files\\Yanxu Story\\resources',
    userDataPath: 'C:\\Users\\author\\AppData\\Roaming\\Yanxu Story',
    platform: 'win32',
  });

  assert.equal(
    layout.sidecar.command,
    path.join('C:\\Program Files\\Yanxu Story\\resources', 'sidecar', 'yanxu-sidecar.exe'),
  );
  assert.equal(
    layout.llamaServerPath,
    path.join('C:\\Program Files\\Yanxu Story\\resources', 'llama', 'llama-server.exe'),
  );
});

test('development runs the checkout with the project virtualenv and never the install directory', () => {
  const repoRoot = path.join(path.sep, 'code', 'yanxu-story');
  const layout = desktopLayout({
    isPackaged: false,
    repoRoot,
    userDataPath: USER_DATA,
    platform: 'darwin',
  });

  assert.equal(layout.mode, 'development');
  assert.equal(layout.sidecar.command, path.join(repoRoot, '.venv', 'bin', 'python'));
  assert.deepEqual(layout.sidecar.args, [path.join(repoRoot, 'desktop', 'sidecar', 'main.py')]);
  assert.equal(layout.resourceRoot, repoRoot);
  assert.equal(layout.configFile, path.join(repoRoot, 'config.yaml'));
  assert.equal(layout.pluginsDir, path.join(USER_DATA, 'plugins'));
  assert.equal(layout.llamaServerPath, null);
});

test('development on Windows uses Scripts/python.exe', () => {
  assert.equal(
    developmentInterpreter('C:\\code\\yanxu-story', 'win32'),
    path.join('C:\\code\\yanxu-story', '.venv', 'Scripts', 'python.exe'),
  );
});

test('a packaged layout without a resources path is an error, not a guess', () => {
  assert.throws(() => desktopLayout({ isPackaged: true, userDataPath: USER_DATA }), /resourcesPath/);
  assert.throws(() => desktopLayout({ isPackaged: false, userDataPath: USER_DATA }), /repoRoot/);
});
