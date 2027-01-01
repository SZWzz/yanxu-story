'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createRequire } = require('node:module');
const { createHash } = require('node:crypto');
const config = require('../forge.config');
const assets = path.resolve(__dirname, '../assets');

test('application and installer makers use the project icons', () => {
  assert.equal(config.packagerConfig.icon, path.join(assets, 'icon'));
  const nsis = config.makers.find((maker) => maker.name === 'electron-forge-maker-nsis');
  assert.equal(nsis.config.installerIcon, path.join(assets, 'icon.ico'));
  assert.equal(nsis.config.uninstallerIcon, path.join(assets, 'icon.ico'));
  assert.equal(config.makers.find((maker) => maker.name.endsWith('maker-dmg')).config.icon, path.join(assets, 'icon.icns'));
});

test('the runtime PNG preserves the existing project mark', () => {
  const digest = (file) => createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  assert.equal(digest(path.join(assets, 'icon.png')), digest(path.resolve(__dirname, '../../frontend/public/icon-512.png')));
});

test('the welcome banner ships with both offline entries', () => {
  const name = 'welcome-river.svg';
  const local = fs.readFileSync(path.join(assets, name), 'utf8');
  const web = fs.readFileSync(path.resolve(__dirname, '../../frontend/public', name), 'utf8');
  assert.equal(local, web);
  assert.equal(config.packagerConfig.ignore.some((pattern) => pattern.test('/assets/' + name)), false);
  assert.doesNotMatch(local, /<(script|foreignObject)\b|href=["'](?!#)/i);
});

test('the real BrowserWindow receives the bundled PNG for Linux and window icons', () => {
  const filename = path.resolve(__dirname, '../src/main.js');
  const nativeRequire = createRequire(filename);
  let options;
  class Window {
    constructor(value) { options = value; this.webContents = { on() {}, setWindowOpenHandler() {} }; }
    on() {}
    once() {}
  }
  const electron = { app: { requestSingleInstanceLock: () => false, quit() {} }, BrowserWindow: Window };
  const context = vm.createContext({ require: (name) => name === 'electron' ? electron : nativeRequire(name), __dirname: path.dirname(filename), process: { env: {}, platform: 'linux' }, console, URL });
  vm.runInContext(fs.readFileSync(filename, 'utf8'), context);
  context.createWindow();
  assert.equal(options.icon, path.join(assets, 'icon.png'));
  assert.ok(fs.existsSync(options.icon));
});

test('macOS icon includes a valid high-resolution PNG representation', () => {
  const bytes = fs.readFileSync(path.join(assets, 'icon.icns'));
  assert.equal(bytes.toString('ascii', 0, 4), 'icns');
  assert.equal(bytes.readUInt32BE(4), bytes.length);
  let found = false;
  for (let offset = 8; offset < bytes.length;) {
    const size = bytes.readUInt32BE(offset + 4);
    assert.ok(size > 8 && offset + size <= bytes.length);
    if (bytes.toString('ascii', offset, offset + 4) === 'ic10') {
      assert.equal(bytes.toString('ascii', offset + 9, offset + 12), 'PNG');
      assert.equal(bytes.readUInt32BE(offset + 24), 1024);
      found = true;
    }
    offset += size;
  }
  assert.equal(found, true);
});

test('Windows icon has valid small and 256px images for taskbar and installer', () => {
  const bytes = fs.readFileSync(path.join(assets, 'icon.ico'));
  assert.equal(bytes.readUInt16LE(0), 0);
  assert.equal(bytes.readUInt16LE(2), 1);
  const count = bytes.readUInt16LE(4);
  const sizes = [];
  for (let i = 0; i < count; i++) {
    const row = 6 + i * 16;
    const side = bytes[row] || 256;
    sizes.push(side);
    const length = bytes.readUInt32LE(row + 8);
    const offset = bytes.readUInt32LE(row + 12);
    assert.ok(offset >= 6 + count * 16 && offset + length <= bytes.length);
    assert.equal(bytes.toString('ascii', offset + 1, offset + 4), 'PNG');
    assert.equal(bytes.readUInt32BE(offset + 16), side);
  }
  assert.ok(sizes.includes(16) && sizes.includes(32) && sizes.includes(256));
});
