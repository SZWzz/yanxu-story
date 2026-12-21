'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createRequire } = require('node:module');

const MAIN_PATH = path.resolve(__dirname, '../src/main.js');
const MAIN_SOURCE = fs.readFileSync(MAIN_PATH, 'utf8');

function loadMainHarness(options = {}) {
  const nativeRequire = createRequire(MAIN_PATH);
  const externalOpened = [];
  const windowOpenHandlers = [];
  const windows = [];
  const appListeners = new Map();
  let nextSenderId = 1;

  function makeWindow() {
    const listeners = new Map();
    let currentUrl = '';
    const win = {
      destroyed: false,
      loadedUrls: [],
      loadedFiles: [],
      isDestroyed() {
        return this.destroyed;
      },
      isMinimized() {
        return false;
      },
      restore() {},
      focus() {},
      show() {},
      setBackgroundColor() {},
      once(event, fn) {
        this.on(event, fn);
      },
      on(event, fn) {
        if (!listeners.has(event)) listeners.set(event, []);
        listeners.get(event).push(fn);
      },
      emit(event, ...args) {
        for (const fn of listeners.get(event) || []) fn(...args);
      },
      async loadFile(filePath) {
        this.loadedFiles.push(filePath);
        currentUrl = `file://${filePath}`;
      },
      async loadURL(url) {
        if (options.loadURL) await options.loadURL(url, this);
        this.loadedUrls.push(url);
        currentUrl = url;
      },
      webContents: {
        id: nextSenderId++,
        getURL() {
          return currentUrl;
        },
        send() {},
        setWindowOpenHandler(fn) {
          windowOpenHandlers.push(fn);
        },
        on() {},
      },
    };
    windows.push(win);
    return win;
  }

  class FakeBrowserWindow {
    constructor() {
      return makeWindow();
    }
    static getAllWindows() {
      return windows.filter((win) => !win.destroyed);
    }
  }

  const electron = {
    app: {
      isPackaged: false,
      requestSingleInstanceLock: () => (options.singleInstanceLock !== undefined ? options.singleInstanceLock : false),
      getPath: (name) => (name === 'userData' ? '/tmp/yanxu-test-userdata' : '/tmp/yanxu-test-home'),
      setPath() {},
      whenReady: () => (options.deferWhenReady ? new Promise(() => {}) : Promise.resolve()),
      on(event, fn) {
        if (!appListeners.has(event)) appListeners.set(event, []);
        appListeners.get(event).push(fn);
      },
      quit() {},
    },
    BrowserWindow: FakeBrowserWindow,
    dialog: {
      showOpenDialog: async () => ({ canceled: true, filePaths: [] }),
      showMessageBox: async () => ({ response: 1 }),
    },
    ipcMain: { handle() {} },
    shell: {
      openExternal: (url) => externalOpened.push(url),
      openPath: async () => '',
    },
    nativeTheme: { shouldUseDarkColors: false },
  };

  const sidecarInstances = [];
  class FakeSupervisor {
    constructor(opts) {
      this.opts = opts;
      this.state = 'stopped';
      this.stopped = false;
      this.stopCalls = 0;
      sidecarInstances.push(this);
    }
    async start() {
      if (options.onSupervisorStart) return options.onSupervisorStart(this);
      this.state = 'running';
      return { origin: 'http://127.0.0.1:45123', port: 45123, health: { status: 'healthy' } };
    }
    async stop() {
      this.stopCalls += 1;
      this.stopped = true;
      this.state = 'stopped';
    }
  }

  const context = vm.createContext({
    require: (name) => {
      if (name === 'electron') return electron;
      if (name === './sidecar') {
        return {
          SidecarSupervisor: FakeSupervisor,
          sidecarEnvironment: (_base, cfg) => cfg,
        };
      }
      if (name === './workspace') {
        return {
          defaultWorkspaceRoot: () => '/tmp/yanxu-default',
          inspectWorkspace: (root) => ({ kind: 'ok', root: root || '/tmp/yanxu-default', hadExistingVault: false }),
        };
      }
      return nativeRequire(name);
    },
    process: { env: {}, platform: process.platform },
    __dirname: path.dirname(MAIN_PATH),
    console: { log() {}, error() {} },
    URL,
    setTimeout,
    clearTimeout,
  });

  vm.runInContext(MAIN_SOURCE, context);
  return {
    context,
    electron,
    externalOpened,
    windowOpenHandlers,
    windows,
    sidecarInstances,
    appListeners,
  };
}

test('external http(s) popups open in the system browser while app origin popups are denied silently', () => {
  const harness = loadMainHarness();
  harness.context.createWindow();
  vm.runInContext("status.serverOrigin = 'http://127.0.0.1:45123';", harness.context);

  const handler = harness.windowOpenHandlers[0];
  assert.equal(handler({ url: 'https://example.com/docs' }).action, 'deny');
  assert.deepEqual(harness.externalOpened, ['https://example.com/docs']);

  assert.equal(handler({ url: 'http://127.0.0.1:45123/notes' }).action, 'deny');
  assert.deepEqual(harness.externalOpened, ['https://example.com/docs']);

  assert.equal(handler({ url: 'javascript:alert(1)' }).action, 'deny');
  assert.deepEqual(harness.externalOpened, ['https://example.com/docs']);
});

test('startEngine stops the started sidecar if loadURL fails instead of leaking an orphan process', async () => {
  const harness = loadMainHarness({
    loadURL: async () => {
      throw new Error('ERR_ABORTED');
    },
  });
  harness.context.createWindow();
  vm.runInContext(
    "layout = { sidecar: { command: 'python', args: [] }, pluginsDir: '/tmp/p', configFile: '/tmp/c', resourceRoot: '/tmp/r' };" +
      "status.workspaceRoot = '/tmp/vault';",
    harness.context,
  );

  const ok = await harness.context.startEngine();
  assert.equal(ok, false);
  assert.equal(harness.sidecarInstances.length, 1);
  assert.equal(harness.sidecarInstances[0].stopCalls, 1);
  assert.equal(vm.runInContext('supervisor', harness.context), null);
});

test('onExit does not resurrect a window once quitting has started', async () => {
  const harness = loadMainHarness();
  const win = harness.context.createWindow();
  vm.runInContext(
    "layout = { sidecar: { command: 'python', args: [] }, pluginsDir: '/tmp/p', configFile: '/tmp/c', resourceRoot: '/tmp/r' };" +
      "status.workspaceRoot = '/tmp/vault';",
    harness.context,
  );

  assert.equal(await harness.context.startEngine(), true);
  assert.equal(harness.sidecarInstances.length, 1);

  win.destroyed = true;
  win.emit('closed');
  vm.runInContext('quitting = true;', harness.context);

  const callsBefore = harness.windows.length;
  harness.sidecarInstances[0].opts.onExit({ code: 1, signal: null });
  assert.equal(harness.windows.length, callsBefore);
});

test('startEngine stops any previously running sidecar before starting a new one', async () => {
  const harness = loadMainHarness();
  harness.context.createWindow();
  vm.runInContext(
    "layout = { sidecar: { command: 'python', args: [] }, pluginsDir: '/tmp/p', configFile: '/tmp/c', resourceRoot: '/tmp/r' };" +
      "status.workspaceRoot = '/tmp/vault';",
    harness.context,
  );

  assert.equal(await harness.context.startEngine(), true);
  assert.equal(await harness.context.startEngine(), true);
  assert.equal(harness.sidecarInstances.length, 2);
  assert.equal(harness.sidecarInstances[0].stopCalls, 1);
  assert.equal(harness.sidecarInstances[1].stopCalls, 0);
});

test('activate reloads the current phase into a recreated window', async () => {
  const harness = loadMainHarness({ singleInstanceLock: true, deferWhenReady: true });
  vm.runInContext("mainWindow = null; status.phase = 'first-run';", harness.context);
  for (const listener of harness.appListeners.get('activate') || []) {
    await listener();
  }
  assert.equal(harness.windows.length, 1);
  assert.equal(harness.windows[0].loadedFiles.length, 1);
});
