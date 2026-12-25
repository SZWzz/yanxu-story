'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createRequire } = require('node:module');
const { pathToFileURL } = require('node:url');

test('the real main-process allow-list accepts encoded installed paths', async () => {
  const filename = path.resolve(__dirname, '../src/main.js');
  const nativeRequire = createRequire(filename);
  for (const bundle of ['Yanxu Story.app', '延续 写作 #100%.app']) {
    const directory = path.resolve('/Applications', bundle, 'Contents/Resources/app.asar/src');
    const handlers = new Map();
    const electron = { app: { isPackaged: true, requestSingleInstanceLock: () => false, quit() {} }, ipcMain: { handle: (name, fn) => handlers.set(name, fn) } };
    const context = vm.createContext({ require: (name) => name === 'electron' ? electron : nativeRequire(name), process: { env: {}, platform: process.platform }, __dirname: directory, console, URL });
    vm.runInContext(fs.readFileSync(filename, 'utf8'), context);
    context.registerHandlers();
    const frameUrl = pathToFileURL(path.resolve(directory, '../ui/boot.html')).href;
    assert.equal(context.isAllowedNavigation(frameUrl), true);
    const status = await handlers.get('yanxu:get-status')({ sender: { id: 1 }, senderFrame: { url: frameUrl, parent: null } });
    assert.equal(status.phase, 'booting');
    await assert.rejects(handlers.get('yanxu:get-status')({ sender: { id: 1 }, senderFrame: { url: 'file:///tmp/other.html', parent: null } }), /untrusted sender/);
  }
});

test('a rejected startup status becomes a recoverable error instead of a permanent spinner', async () => {
  const nodes = new Map();
  function element() { return { hidden: false, dataset: {}, textContent: '', setAttribute(name, value) { this[name] = value; }, replaceChildren(...children) { this.children = children; }, addEventListener(name, fn) { this[name] = fn; } }; }
  const document = { querySelector: (selector) => { if (!nodes.has(selector)) nodes.set(selector, element()); return nodes.get(selector); }, createElement: element };
  let subscriptions = 0;
  let fail = true;
  const api = { getStatus: async () => { if (fail) throw new Error('IPC refused'); return { phase: 'first-run' }; }, onStatus: () => { subscriptions++; } };
  const context = vm.createContext({ window: { yanxuDesktop: api }, document, console, setInterval, clearInterval });
  const source = fs.readFileSync(path.resolve(__dirname, '../ui/boot.js'), 'utf8').replace(/boot\(\);\s*$/, 'globalThis.completion = boot();');
  vm.runInContext(source, context);
  await context.completion.catch(() => {});
  assert.equal(nodes.get('[data-role="title"]').textContent, '无法连接桌面工作区');
  assert.match(nodes.get('[data-role="detail"]').textContent, /IPC refused/);
  fail = false;
  await nodes.get('[data-role="actions"]').children[0].click();
  assert.equal(nodes.get('[data-role="title"]').textContent, '为作品选一个位置');
  assert.equal(subscriptions, 1);
});

test('both first-run confirmation paths pass the chosen root to engine startup', async () => {
  const filename = path.resolve(__dirname, '../src/main.js');
  const nativeRequire = createRequire(filename);
  for (const action of ['confirmDefaultWorkspace', 'chooseWorkspace']) {
    const root = path.resolve('/tmp', 'author selected workspace');
    const electron = { app: { requestSingleInstanceLock: () => false, quit() {} }, dialog: { showOpenDialog: async () => ({ canceled: false, filePaths: [root] }) } };
    const context = vm.createContext({
      require: (name) => name === 'electron' ? electron : name === './workspace' ? { inspectWorkspace: () => ({ kind: 'ok', root, hadExistingVault: false }) } : nativeRequire(name),
      process: { env: {}, platform: process.platform }, __dirname: path.dirname(filename), console, URL,
    });
    vm.runInContext(fs.readFileSync(filename, 'utf8'), context);
    vm.runInContext('settingsStore = { save() {} }; settings = {};', context);
    let engineRoot;
    context.startEngine = async () => { engineRoot = vm.runInContext('status.workspaceRoot', context); return true; };
    await context[action]();
    assert.equal(engineRoot, root, action);
  }
});

test('appearance persists only its preference, keeps the workspace and survives reopening settings', () => {
  const filename = path.resolve(__dirname, '../src/main.js');
  const nativeRequire = createRequire(filename);
  const electron = { app: { requestSingleInstanceLock: () => false, quit() {} } };
  const context = vm.createContext({ require: name => name === 'electron' ? electron : nativeRequire(name), process: { env: {}, platform: process.platform }, __dirname: path.dirname(filename), console, URL });
  vm.runInContext(fs.readFileSync(filename, 'utf8'), context);
  vm.runInContext("settings = { version: 1, workspaceRoot: '/author/vault', preferences: {} }; settingsStore = { save(value) { globalThis.saved = value; } };", context);
  assert.equal(context.setTheme('dark').kind, 'saved');
  assert.equal(context.saved.workspaceRoot, '/author/vault');
  assert.equal(context.saved.preferences.theme, 'dark');
  assert.equal(context.snapshot().theme, 'dark');
  assert.equal(context.setTheme('/tmp/other').kind, 'refused');
  vm.runInContext('settingsStore = { save() { throw new Error("readonly"); } };', context);
  assert.equal(context.setTheme('light').kind, 'failed');
  assert.equal(context.snapshot().theme, 'dark', 'failed persistence does not pretend to save a new preference');
});

test('boot page exposes a macOS-only titlebar drag strip without capturing interactive controls', () => {
  const html = fs.readFileSync(path.resolve(__dirname, '../ui/boot.html'), 'utf8');
  const css = fs.readFileSync(path.resolve(__dirname, '../ui/boot.css'), 'utf8');
  const js = fs.readFileSync(path.resolve(__dirname, '../ui/boot.js'), 'utf8');
  assert.match(html, /class="titlebar-drag"[^>]*aria-hidden="true"/);
  assert.match(js, /document\.documentElement\.dataset\.platform\s*=/);
  assert.match(css, /:root\[data-platform="darwin"\]\s+\.titlebar-drag\s*\{[^}]*-webkit-app-region:\s*drag/);
  assert.match(css, /button[^}]*-webkit-app-region:\s*no-drag/);
});
