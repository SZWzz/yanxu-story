'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createRequire } = require('node:module');

const MAIN_PATH = path.resolve(__dirname, '../src/main.js');
const MAIN_SOURCE = fs.readFileSync(MAIN_PATH, 'utf8');
const DESKTOP_VERSION = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../package.json'), 'utf8')).version;

function loadMainHarness(options = {}) {
  const nativeRequire = createRequire(MAIN_PATH);
  const externalOpened = [];
  const windowOpenHandlers = [];
  const webContentsListeners = new Map();
  const menuCalls = [];
  const aboutPanelCalls = [];
  const appUserModelIds = [];
  const windows = [];
  const windowOptions = [];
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
        on(event, fn) {
          if (!webContentsListeners.has(event)) webContentsListeners.set(event, []);
          webContentsListeners.get(event).push(fn);
        },
      },
    };
    windows.push(win);
    return win;
  }

  class FakeBrowserWindow {
    constructor(opts) {
      windowOptions.push(opts);
      return makeWindow();
    }
    static getAllWindows() {
      return windows.filter((win) => !win.destroyed);
    }
  }

  const electron = {
    app: {
      isPackaged: Boolean(options.isPackaged),
      getName: () => options.appName || 'Yanxu Story',
      getVersion: () => DESKTOP_VERSION,
      setAppUserModelId: (id) => appUserModelIds.push(id),
      setAboutPanelOptions: (opts) => aboutPanelCalls.push(opts),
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
    Menu: {
      buildFromTemplate: (template) => ({ template, popup(opts) { menuCalls.push({ type: 'popup', template, opts }); } }),
      setApplicationMenu: (menu) => menuCalls.push({ type: 'set', menu }),
    },
    dialog: {
      showOpenDialog: options.showOpenDialog || (async () => ({ canceled: true, filePaths: [] })),
      showMessageBox: options.showMessageBox || (async () => ({ response: 1 })),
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
          inspectWorkspace: options.inspectWorkspace || ((root) => ({ kind: 'ok', root: root || '/tmp/yanxu-default', hadExistingVault: false })),
        };
      }
      return nativeRequire(name);
    },
    process: { env: {}, platform: options.platform || process.platform },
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
    webContentsListeners,
    menuCalls,
    aboutPanelCalls,
    appUserModelIds,
    windows,
    windowOptions,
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

test('createWindow pins macOS traffic lights inside the hiddenInset titlebar', () => {
  const mac = loadMainHarness({ platform: 'darwin' });
  mac.context.createWindow();
  assert.equal(mac.windowOptions[0].titleBarStyle, 'hiddenInset');
  assert.equal(mac.windowOptions[0].trafficLightPosition.x, 14);
  assert.equal(mac.windowOptions[0].trafficLightPosition.y, 12);

  const win = loadMainHarness({ platform: 'win32' });
  win.context.createWindow();
  assert.equal(win.windowOptions[0].titleBarStyle, undefined);
  assert.equal(win.windowOptions[0].trafficLightPosition, undefined);
  assert.equal(win.windowOptions[0].autoHideMenuBar, true);
});

test('setupApplicationMenu installs localized macOS menu and clears menu bar on Windows and Linux', () => {
  const mac = loadMainHarness({ platform: 'darwin', isPackaged: true });
  mac.context.setupApplicationMenu();
  const macSet = mac.menuCalls.find((entry) => entry.type === 'set');
  assert.ok(macSet && macSet.menu);
  assert.deepEqual(macSet.menu.template.map((item) => item.label), ['Yanxu Story', '文件', '编辑', '视图', '窗口', '帮助']);
  assert.equal(mac.aboutPanelCalls.length, 1);
  assert.equal(mac.aboutPanelCalls[0].applicationName, 'Yanxu Story');

  const win = loadMainHarness({ platform: 'win32', isPackaged: true });
  win.context.setupApplicationMenu();
  assert.deepEqual(win.menuCalls.filter((entry) => entry.type === 'set').map((entry) => entry.menu), [null]);
  assert.deepEqual(win.appUserModelIds, ['com.yanxustory.desktop']);

  const linux = loadMainHarness({ platform: 'linux', isPackaged: true });
  linux.context.setupApplicationMenu();
  assert.deepEqual(linux.menuCalls.filter((entry) => entry.type === 'set').map((entry) => entry.menu), [null]);
  assert.deepEqual(linux.appUserModelIds, []);
});

test('wireWindow pops up a native context menu only for editable inputs or non-empty selections', () => {
  const harness = loadMainHarness({ platform: 'darwin' });
  const win = harness.context.createWindow();
  const handlers = harness.webContentsListeners.get('context-menu') || [];
  assert.equal(handlers.length, 1);

  handlers[0]({}, { isEditable: false, selectionText: '  ' });
  assert.equal(harness.menuCalls.filter((entry) => entry.type === 'popup').length, 0);

  handlers[0]({}, { isEditable: false, selectionText: 'hello' });
  const popups = harness.menuCalls.filter((entry) => entry.type === 'popup');
  assert.equal(popups.length, 1);
  assert.equal(popups[0].opts.window, win);
  assert.deepEqual(popups[0].template.map((item) => item.role), ['copy']);
});

test('switchWorkspace keeps ready serverOrigin and IPC intact when chosen folder is invalid', async () => {
  const alerts = [];
  const harness = loadMainHarness({
    showOpenDialog: async () => ({ canceled: false, filePaths: ['/invalid/readonly'] }),
    showMessageBox: async (_win, opts) => {
      alerts.push(opts);
      return { response: 0 };
    },
    inspectWorkspace: () => ({ kind: 'refused', reason: 'not-writable', detail: '目录不可写' }),
  });
  harness.context.createWindow();
  vm.runInContext(
    "status.phase = 'ready'; status.serverOrigin = 'http://127.0.0.1:47865'; status.port = 47865; status.workspaceRoot = '/tmp/ok';",
    harness.context,
  );

  const result = await harness.context.switchWorkspace();
  assert.equal(result.kind, 'refused');
  assert.equal(result.reason, 'workspace-not-writable');
  assert.equal(result.detail, '目录不可写');
  assert.equal(result.status.phase, 'ready');
  assert.equal(result.status.serverOrigin, 'http://127.0.0.1:47865');
  assert.equal(result.status.port, 47865);
  assert.equal(alerts.length, 1);
});

function prepareWorkspace(harness) {
  const win = harness.context.createWindow();
  vm.runInContext(
    "layout = { sidecar: { command: 'python', args: [] }, pluginsDir: '/tmp/p', configFile: '/tmp/c', resourceRoot: '/tmp/r' };" +
      "settingsStore = { save() {} }; settings = {}; status.defaultWorkspaceRoot = '/tmp/default';",
    harness.context,
  );
  return win;
}

for (const action of ['confirmDefaultWorkspace', 'chooseWorkspace', 'switchWorkspace']) {
  test(`${action} reports failed when the chosen workspace cannot start`, async () => {
    const harness = loadMainHarness({
      showOpenDialog: async () => ({ canceled: false, filePaths: ['/tmp/new'] }),
      showMessageBox: async () => ({ response: 0 }),
      onSupervisorStart: async () => { throw new Error('服务没有启动'); },
    });
    const win = prepareWorkspace(harness);
    const result = await harness.context[action]();
    assert.equal(result.kind, 'failed');
    assert.equal(result.status.phase, 'error');
    assert.equal(result.status.error.message, '服务没有启动');
    assert.equal(result.status.serverOrigin, null);
    assert.equal(win.loadedFiles.length, 1);
  });
}

test('a directory that disappears during workspace switching leaves working boot controls', async () => {
  let checks = 0;
  const harness = loadMainHarness({
    showOpenDialog: async () => ({ canceled: false, filePaths: ['/tmp/new'] }),
    showMessageBox: async () => ({ response: 0 }),
    inspectWorkspace: root => ++checks === 1 ? { kind: 'ok', root } : { kind: 'refused', reason: 'missing', detail: '文件夹不存在' },
  });
  const win = prepareWorkspace(harness);
  await win.loadURL('http://127.0.0.1:45123/');
  const result = await harness.context.switchWorkspace();
  assert.equal(result.status.phase, 'error');
  assert.equal(harness.sidecarInstances.length, 0);
  assert.equal(win.loadedFiles.length, 1);
  assert.equal(result.kind, 'failed');
});

test('a temporary workspace stays marked until its location is actually saved', async () => {
  const harness = loadMainHarness();
  prepareWorkspace(harness);
  vm.runInContext("settingsStore.save = () => { throw new Error('无写入权限'); }", harness.context);
  const result = await harness.context.confirmDefaultWorkspace();
  assert.equal(result.status.phase, 'ready');
  assert.match(result.status.notice, /未能保存位置/);
  assert.match((await harness.context.restartServer()).status.notice, /未能保存位置/);
  vm.runInContext('settingsStore.save = () => {}', harness.context);
  harness.context.setTheme('dark');
  assert.equal(harness.context.snapshot().notice, '');
});
