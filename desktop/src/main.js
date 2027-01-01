'use strict';

/**
 * Electron main process for the Yanxu Story desktop shell.
 *
 * Responsibilities, in order of appearance:
 *  1. show the first-run workspace choice before any backend exists;
 *  2. persist one absolute workspace root under `userData`;
 *  3. start the Python sidecar on a loopback port and wait for `/health`;
 *  4. only then load the existing React workspace from that origin;
 *  5. on quit, cancel the engine politely and leave no orphan process.
 *
 * The page never gets Node: `nodeIntegration` is off, context isolation and the
 * sandbox are on, and the only bridge is `preload.js`.
 */

const { app, BrowserWindow, dialog, ipcMain, Menu, shell, nativeTheme } = require('electron');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

const { needsSwitchConfirmation, planBoot } = require('./boot-plan');
const { CHANNELS, registerIpcHandlers } = require('./ipc');
const { buildApplicationMenuTemplate, buildContextMenuTemplate } = require('./menu');
const { desktopLayout } = require('./paths');
const { SettingsStore, settingsPath } = require('./settings-store');
const { SidecarSupervisor, sidecarEnvironment } = require('./sidecar');
const { DesktopUpdater } = require('./updater');
const { defaultWorkspaceRoot, inspectWorkspace } = require('./workspace');

const BOOT_PAGE = path.join(__dirname, '..', 'ui', 'boot.html');
const APP_SCHEME = /^https?:$/;

let mainWindow = null;
let supervisor = null;
let layout = null;
let settingsStore = null;
let settings = null;
let updater = null;
let autoUpdateTimer = null;
let quitting = false;

/**
 * Packaged smoke-test hook (used by `desktop/scripts/smoke-packaged-app.sh`).
 *
 * It is opt-in through environment variables so a normal launch can never end
 * up here: a temporary workspace is confirmed automatically, the window is not
 * shown, the ready origin is written to a JSON file, and the app quits through
 * the same graceful path a user's Quit uses.
 */
const SMOKE_WORKSPACE = String(process.env.YANXU_DESKTOP_SMOKE_WORKSPACE || '').trim();
const SMOKE_RESULT = String(process.env.YANXU_DESKTOP_SMOKE_RESULT || '').trim();
const IS_SMOKE = Boolean(SMOKE_WORKSPACE);

if (process.platform === 'win32' && typeof app.setAppUserModelId === 'function') {
  app.setAppUserModelId('com.yanxustory.desktop');
}

if (process.env.YANXU_DESKTOP_USER_DATA) {
  // Keep smoke runs (and tests) away from the author's real userData.
  app.setPath('userData', path.resolve(process.env.YANXU_DESKTOP_USER_DATA));
}

const status = {
  phase: 'booting',
  isPackaged: app.isPackaged,
  platform: process.platform,
  workspaceRoot: null,
  defaultWorkspaceRoot: null,
  hadExistingVault: false,
  serverOrigin: null,
  port: null,
  notice: '',
  error: null,
  theme: null,
};

const UNSAVED_LOCATION = '本次可以使用这个文件夹，但未能保存位置。下次打开砚叙时请先核对工作区。';

function windowBackground() {
  const dark = status.theme === 'dark' || (!status.theme || status.theme === 'system') && nativeTheme?.shouldUseDarkColors;
  return dark ? '#14141A' : '#F0F1F5';
}

function setTheme(theme) {
  if (!['light', 'dark', 'system'].includes(theme)) return { kind: 'refused' };
  const next = { ...settings, preferences: { ...settings?.preferences, theme } };
  try { settingsStore.save(next); }
  catch (error) {
    log('appearance.save-failed', { code: error && error.code });
    return { kind: 'failed' };
  }
  settings = next;
  if (status.notice === UNSAVED_LOCATION && settings.workspaceRoot === status.workspaceRoot) status.notice = '';
  update({ theme });
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.setBackgroundColor(windowBackground());
  return { kind: 'saved' };
}

function snapshot() {
  return { ...status, error: status.error ? { ...status.error } : null };
}

function broadcast() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  try {
    mainWindow.webContents.send(CHANNELS.statusChanged, snapshot());
  } catch {
    /* the window is going away; the next getStatus call still reports the truth */
  }
}

function update(patch) {
  Object.assign(status, patch);
  broadcast();
}

function fail(code, message, detail = '') {
  update({ phase: 'error', error: { code, message, detail }, serverOrigin: null, port: null });
}

function log(event, detail) {
  // Structured, bounded logging: paths and error codes only, never credentials.
  const serialized = detail === undefined ? '' : typeof detail === 'string' ? detail : JSON.stringify(detail);
  console.log(`[desktop] ${event}${serialized ? ` ${serialized}` : ''}`);
}

function allowedOrigins() {
  return status.serverOrigin ? [new URL(status.serverOrigin).origin] : [];
}

function isAppUrl(url) {
  try {
    return allowedOrigins().includes(new URL(url).origin);
  } catch {
    return false;
  }
}

function isExternalHttpUrl(url) {
  try {
    return APP_SCHEME.test(new URL(url).protocol) && !isAppUrl(url);
  } catch {
    return false;
  }
}

function isAllowedNavigation(url) {
  if (String(url).startsWith('file://')) return String(url).startsWith(pathToFileUrl(BOOT_PAGE));
  return isAppUrl(url);
}

function pathToFileUrl(filePath) {
  return pathToFileURL(path.resolve(filePath)).href;
}

function wireWindow(window) {
  window.webContents.setWindowOpenHandler(({ url }) => {
    // The workspace opens documentation links in the author's browser; the app
    // itself never opens a second Electron window onto remote content.
    if (isExternalHttpUrl(url)) shell.openExternal(url);
    return { action: 'deny' };
  });
  window.webContents.on('will-navigate', (event, url) => {
    if (!isAllowedNavigation(url)) {
      event.preventDefault();
      log('navigation.refused', { url });
    }
  });
  window.webContents.on('context-menu', (_event, params) => {
    if (!Menu || typeof Menu.buildFromTemplate !== 'function') return;
    const template = buildContextMenuTemplate(params, { webContents: window.webContents });
    if (template.length > 0) Menu.buildFromTemplate(template).popup({ window });
  });
  window.on('closed', () => {
    if (mainWindow === window) mainWindow = null;
  });
}

function setupApplicationMenu() {
  if (process.platform === 'darwin' && typeof app.setAboutPanelOptions === 'function') {
    app.setAboutPanelOptions({
      applicationName: 'Yanxu Story',
      applicationVersion: typeof app.getVersion === 'function' ? app.getVersion() : '',
      copyright: 'Copyright © Yanxu Story contributors (AGPL-3.0-or-later)',
    });
  }
  if (!Menu || typeof Menu.setApplicationMenu !== 'function') return;
  const template = buildApplicationMenuTemplate({
    platform: process.platform,
    isPackaged: Boolean(app.isPackaged),
    appName: typeof app.getName === 'function' ? app.getName() : 'Yanxu Story',
    actions: {
      switchWorkspace: () => switchWorkspace(),
      revealWorkspace: () => revealWorkspace(),
      restartServer: () => restartServer(),
      openExternal: (url) => {
        if (isExternalHttpUrl(url)) shell.openExternal(url);
      },
    },
  });
  if (template === null) {
    Menu.setApplicationMenu(null);
  } else {
    Menu.setApplicationMenu(Menu.buildFromTemplate(template));
  }
}

function createWindow() {
  const window = new BrowserWindow({
    width: 1360,
    height: 880,
    minWidth: 440,
    minHeight: 520,
    show: !IS_SMOKE,
    backgroundColor: windowBackground(),
    title: 'Yanxu Story',
    ...(process.platform === 'darwin'
      ? {
          titleBarStyle: 'hiddenInset',
          trafficLightPosition: { x: 14, y: 12 },
        }
      : {
          autoHideMenuBar: true,
        }),
    icon: path.join(__dirname, '..', 'assets', 'icon.png'),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
      webviewTag: false,
      spellcheck: true,
    },
  });
  wireWindow(window);
  if (!IS_SMOKE) window.once('ready-to-show', () => window.show());
  mainWindow = window;
  return window;
}

async function showBootPage() {
  const window = mainWindow || createWindow();
  const current = window.webContents.getURL();
  if (!current.startsWith(pathToFileUrl(BOOT_PAGE))) {
    await window.loadFile(BOOT_PAGE, { query: { theme: status.theme || 'system' } });
  }
}

function loadSettings() {
  settingsStore = new SettingsStore({ filePath: settingsPath(app.getPath('userData')) });
  const result = settingsStore.load();
  if (result.kind === 'ok') return result.settings;

  if (result.kind === 'corrupt') {
    // Never guess what a broken file meant; the author re-confirms the location.
    status.notice = result.quarantinedTo
      ? `无法读取桌面版设置。原文件已保留为 ${path.basename(result.quarantinedTo)}，请重新选择工作区。`
      : '无法读取桌面版设置，请重新选择工作区。';
    log('settings.corrupt', { reason: result.reason, quarantinedTo: result.quarantinedTo });
  }
  return { version: 1, workspaceRoot: null, preferences: {} };
}

function persistWorkspace(root) {
  settings = { ...settings, workspaceRoot: root };
  status.workspaceRoot = root;
  try {
    settingsStore.save(settings);
    status.notice = '';
  } catch (error) {
    log('settings.save-failed', { code: error && error.code });
    status.notice = UNSAVED_LOCATION;
  }
}

let engineQueue = Promise.resolve();

function serializeEngine(task) {
  const run = engineQueue.then(task, task);
  engineQueue = run.catch(() => {});
  return run;
}

async function stopEngineUnlocked(timeoutMs = 6000) {
  if (!supervisor) return;
  const active = supervisor;
  supervisor = null;
  update({ phase: 'stopping', serverOrigin: null, port: null });
  try {
    await active.stop({ timeoutMs });
  } catch (error) {
    log('sidecar.stop-failed', { code: error && error.code });
  }
}

async function startEngineUnlocked() {
  if (quitting) return false;
  if (supervisor) await stopEngineUnlocked();
  update({ phase: 'starting', error: null, serverOrigin: null, port: null });
  const inspected = inspectWorkspace(status.workspaceRoot);
  if (inspected.kind !== 'ok') {
    fail(`workspace-${inspected.reason}`, inspected.detail, status.workspaceRoot || '');
    if (mainWindow && !mainWindow.isDestroyed()) await showBootPage();
    return false;
  }
  update({
    workspaceRoot: inspected.root,
    hadExistingVault: inspected.hadExistingVault,
  });

  const activeSupervisor = new SidecarSupervisor({
    logger: log,
    onExit: ({ code, signal }) => {
      if (supervisor !== activeSupervisor || quitting) return;
      fail(
        'sidecar-exited',
        '本地服务已退出。请重启本地服务，再打开工作区。',
        `code=${code === null ? 'null' : code} signal=${signal === null ? 'null' : signal}`,
      );
      if (mainWindow && !mainWindow.isDestroyed()) showBootPage();
    },
  });
  supervisor = activeSupervisor;

  try {
    const started = await activeSupervisor.start({
      command: layout.sidecar.command,
      args: layout.sidecar.args,
      cwd: layout.resourceRoot,
      env: sidecarEnvironment(process.env, {
        workspaceRoot: inspected.root,
        pluginsDir: layout.pluginsDir,
        configFile: layout.configFile,
        resourceRoot: layout.resourceRoot,
        llamaServerPath: layout.llamaServerPath,
      }),
      healthTimeoutMs: 90000,
      portAttempts: 3,
    });
    if (quitting || supervisor !== activeSupervisor) {
      await activeSupervisor.stop({ timeoutMs: 2000 }).catch(() => {});
      if (supervisor === activeSupervisor) supervisor = null;
      return false;
    }
    update({
      phase: 'ready',
      serverOrigin: started.origin,
      port: started.port,
      error: null,
    });
    if (!mainWindow || mainWindow.isDestroyed()) {
      throw new Error('desktop window closed before loading workspace');
    }
    const entry = new URL(`${started.origin}/`);
    if (status.theme) entry.searchParams.set('desktopTheme', status.theme);
    await mainWindow.loadURL(entry.href);
    if (IS_SMOKE) await finishSmoke(started);
    else scheduleSilentUpdateCheck();
    return true;
  } catch (error) {
    if (supervisor === activeSupervisor) supervisor = null;
    await activeSupervisor.stop({ timeoutMs: 2000 }).catch(() => {});
    if (quitting) return false;
    fail(
      (error && error.code) || 'sidecar-failed',
      (error && error.message) || '本地服务启动失败。',
      (error && error.detail) || '',
    );
    if (mainWindow && !mainWindow.isDestroyed()) await showBootPage();
    return false;
  }
}

async function startEngine() {
  return serializeEngine(() => startEngineUnlocked());
}

async function finishSmoke(started) {
  const report = {
    ok: true,
    phase: status.phase,
    workspaceRoot: status.workspaceRoot,
    serverOrigin: started.origin,
    loadedUrl: mainWindow.webContents.getURL(),
    isPackaged: app.isPackaged,
    platform: process.platform,
  };
  try {
    const response = await fetch(`${started.origin}/api/config`);
    const config = await response.json();
    report.apiConfig = { workspaceRoot: config.workspaceRoot, version: config.version };
  } catch (error) {
    report.ok = false;
    report.error = String((error && error.message) || error);
  }
  const text = `${JSON.stringify(report, null, 2)}\n`;
  if (SMOKE_RESULT) {
    try {
      require('node:fs').writeFileSync(SMOKE_RESULT, text, 'utf8');
    } catch (error) {
      console.error(`[desktop] smoke: could not write ${SMOKE_RESULT}: ${error && error.message}`);
    }
  }
  console.log(`[desktop] smoke: ${JSON.stringify(report)}`);
  setTimeout(() => app.quit(), 200);
}

async function stopEngine(timeoutMs = 6000) {
  return serializeEngine(() => stopEngineUnlocked(timeoutMs));
}

/**
 * Switch the workspace without moving data: stop the engine, point the settings
 * at the new folder, start again. The old vault is reported as untouched.
 */
async function switchWorkspace() {
  const previous = status.workspaceRoot;
  const window = mainWindow;
  let selection;
  if (path.isAbsolute(previous || '') && previous) {
    selection = await dialog.showOpenDialog(window, {
      title: '选择新的工作区位置',
      message: `当前工作区：${previous}`,
      defaultPath: previous,
      properties: ['openDirectory', 'createDirectory'],
      buttonLabel: '使用这个文件夹',
    });
  } else {
    selection = await dialog.showOpenDialog(window, {
      title: '选择工作区位置',
      defaultPath: status.defaultWorkspaceRoot,
      properties: ['openDirectory', 'createDirectory'],
      buttonLabel: '使用这个文件夹',
    });
  }
  if (!selection || selection.canceled || !selection.filePaths || !selection.filePaths[0]) {
    return { kind: 'canceled', status: snapshot() };
  }
  const candidate = selection.filePaths[0];
  const inspected = inspectWorkspace(candidate);
  if (inspected.kind !== 'ok') {
    // Keep the live workspace and IPC intact when the user picks an invalid folder.
    if (status.phase === 'ready' && status.serverOrigin) {
      await dialog.showMessageBox(window, {
        type: 'error',
        buttons: ['确定'],
        defaultId: 0,
        title: '无法使用该工作区位置',
        message: inspected.detail || '所选文件夹不能用作工作区。',
        detail: candidate,
      });
      return {
        kind: 'refused',
        reason: `workspace-${inspected.reason}`,
        detail: inspected.detail,
        status: snapshot(),
      };
    }
    fail(`workspace-${inspected.reason}`, inspected.detail, candidate);
    return { kind: 'refused', status: snapshot() };
  }

  if (needsSwitchConfirmation(previous, inspected.root)) {
    const confirmation = await dialog.showMessageBox(window, {
      type: 'warning',
      buttons: ['切换并重启', '取消'],
      defaultId: 1,
      cancelId: 1,
      title: '切换工作区',
      message: `切换到这个工作区？\n\n新位置：${inspected.root}`,
      detail:
        `旧位置的数据不会移动、复制或删除：${previous}\n` +
        '原有项目和写作记录都会保留，需要时可以切回原来的文件夹。',
    });
    if (confirmation.response !== 0) return { kind: 'canceled', status: snapshot() };
  }

  await stopEngine();
  persistWorkspace(inspected.root);
  update({ workspaceRoot: inspected.root, hadExistingVault: inspected.hadExistingVault });
  const ok = await startEngine();
  return { kind: ok ? 'switched' : 'failed', status: snapshot() };
}

async function confirmDefaultWorkspace() {
  const candidate = status.defaultWorkspaceRoot;
  const inspected = inspectWorkspace(candidate);
  if (inspected.kind !== 'ok') {
    fail(`workspace-${inspected.reason}`, inspected.detail, candidate);
    return { kind: 'refused', status: snapshot() };
  }
  persistWorkspace(inspected.root);
  const ok = await startEngine();
  return { kind: ok ? 'started' : 'failed', status: snapshot() };
}

async function chooseWorkspace() {
  const window = mainWindow;
  const selection = await dialog.showOpenDialog(window, {
    title: '选择工作区位置',
    defaultPath: status.defaultWorkspaceRoot,
    properties: ['openDirectory', 'createDirectory'],
    buttonLabel: '使用这个文件夹',
  });
  if (!selection || selection.canceled || !selection.filePaths || !selection.filePaths[0]) {
    return { kind: 'canceled', status: snapshot() };
  }
  const inspected = inspectWorkspace(selection.filePaths[0]);
  if (inspected.kind !== 'ok') {
    fail(`workspace-${inspected.reason}`, inspected.detail, selection.filePaths[0]);
    return { kind: 'refused', status: snapshot() };
  }
  persistWorkspace(inspected.root);
  const ok = await startEngine();
  return { kind: ok ? 'started' : 'failed', status: snapshot() };
}

async function restartServer() {
  await stopEngine();
  const ok = await startEngine();
  return { kind: ok ? 'restarted' : 'failed', status: snapshot() };
}

async function retryBoot() {
  if (!status.workspaceRoot) {
    update({ phase: 'first-run', error: null });
    await showBootPage();
    return { kind: 'first-run', status: snapshot() };
  }
  const ok = await startEngine();
  return { kind: ok ? 'started' : 'failed', status: snapshot() };
}

async function revealWorkspace() {
  if (!status.workspaceRoot) return { kind: 'no-workspace' };
  const error = await shell.openPath(status.workspaceRoot);
  return error ? { kind: 'failed', detail: error } : { kind: 'opened' };
}

function broadcastUpdate(updateState) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  try {
    mainWindow.webContents.send(CHANNELS.updateChanged, updateState);
  } catch {
    /* window closing */
  }
}

function setUpdatePreferences(prefs) {
  const nextPrefs = { ...(settings?.preferences || {}) };
  if (typeof prefs.autoCheck === 'boolean') nextPrefs.autoCheckUpdates = prefs.autoCheck;
  if (['auto', 'stable', 'prerelease'].includes(prefs.channel)) nextPrefs.updateChannel = prefs.channel;
  const next = { ...settings, preferences: nextPrefs };
  try {
    settingsStore.save(next);
    settings = next;
    if (status.notice === UNSAVED_LOCATION && settings.workspaceRoot === status.workspaceRoot) update({ notice: '' });
  } catch (error) {
    log('updater.prefs-save-failed', { code: error && error.code });
    return { kind: 'failed', state: updater ? updater.snapshot() : null };
  }
  const state = updater ? updater.setPreferences(prefs) : null;
  return { kind: 'saved', state };
}

function scheduleSilentUpdateCheck() {
  if (IS_SMOKE || !updater || autoUpdateTimer) return;
  if (settings?.preferences?.autoCheckUpdates === false) return;
  autoUpdateTimer = setTimeout(() => {
    autoUpdateTimer = null;
    if (quitting || !updater) return;
    updater.checkForUpdates({ silent: true }).catch(() => {});
  }, 5000);
  if (typeof autoUpdateTimer.unref === 'function') autoUpdateTimer.unref();
}

function initUpdater() {
  if (updater) return updater;
  const version = typeof app.getVersion === 'function' ? app.getVersion() : '0.0.0';
  updater = new DesktopUpdater({
    currentVersion: version,
    platform: process.platform,
    arch: process.arch,
    downloadDir: path.join(app.getPath('userData'), 'updates'),
    autoCheck: settings?.preferences?.autoCheckUpdates !== false,
    channel: settings?.preferences?.updateChannel || 'auto',
    logger: log,
    onChange: (state) => broadcastUpdate(state),
    openPath: (filePath) => shell.openPath(filePath),
    showItemInFolder: (filePath) => shell.showItemInFolder(filePath),
    stopEngine: () => stopEngine(),
    startEngine: () => startEngine(),
    quitApp: () => app.quit(),
  });
  return updater;
}

function registerHandlers() {
  registerIpcHandlers({
    ipcMain,
    logger: log,
    expectedSenderId: () => (mainWindow ? mainWindow.webContents.id : null),
    allowedOrigins,
    allowedFilePrefixes: () => [pathToFileUrl(BOOT_PAGE)],
    handlers: {
      getStatus: () => snapshot(),
      setTheme,
      getUpdateState: () => (updater ? updater.snapshot() : null),
      checkForUpdates: (opts) => initUpdater().checkForUpdates(opts || {}),
      downloadUpdate: () => initUpdater().downloadUpdate(),
      cancelUpdateDownload: () => initUpdater().cancelDownload(),
      openDownloadedUpdate: () => initUpdater().openDownloadedUpdate(),
      setUpdatePreferences,
      confirmDefaultWorkspace,
      chooseWorkspace,
      switchWorkspace,
      restartServer,
      retryBoot,
      revealWorkspace,
      quit: () => {
        app.quit();
        return { kind: 'quitting' };
      },
    },
  });
}

async function boot() {
  log('boot', { packaged: app.isPackaged, resources: process.resourcesPath });
  layout = desktopLayout({
    isPackaged: app.isPackaged,
    resourcesPath: process.resourcesPath,
    repoRoot: path.resolve(__dirname, '..', '..'),
    userDataPath: app.getPath('userData'),
    pythonInterpreter: process.env.YANXU_PYTHON || undefined,
  });
  settings = IS_SMOKE
    ? { version: 1, workspaceRoot: SMOKE_WORKSPACE, preferences: {} }
    : loadSettings();
  status.theme = ['light', 'dark', 'system'].includes(settings.preferences?.theme) ? settings.preferences.theme : null;
  status.defaultWorkspaceRoot = defaultWorkspaceRoot(app.getPath('home'));
  initUpdater();
  registerHandlers();

  const plan = planBoot({ settings, smokeWorkspace: IS_SMOKE ? SMOKE_WORKSPACE : '' });
  if (plan.kind === 'first-run') {
    update({ phase: 'first-run', workspaceRoot: null });
    await showBootPage();
    return;
  }
  status.workspaceRoot = plan.workspaceRoot;
  update({ phase: 'booting' });
  await showBootPage();
  await startEngine();
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (!mainWindow) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  });

  app.whenReady().then(() => {
    setupApplicationMenu();
    createWindow();
    boot().catch((error) => {
      log('boot.failed', { message: error && error.message });
      fail('boot-failed', '砚叙启动失败，请重试。', (error && error.message) || '');
    });
  });

  app.on('activate', () => {
    if (quitting || BrowserWindow.getAllWindows().length > 0) return;
    const window = createWindow();
    if (status.phase === 'ready' && status.serverOrigin) {
      const entry = new URL(`${status.serverOrigin}/`);
      if (status.theme) entry.searchParams.set('desktopTheme', status.theme);
      window.loadURL(entry.href).catch(() => showBootPage());
    } else {
      showBootPage().catch(() => {});
    }
  });

  app.on('window-all-closed', () => {
    // Close means quit: leaving the app resident would keep the sidecar alive
    // with no window to show its state.
    app.quit();
  });

  app.on('before-quit', (event) => {
    if (quitting) return;
    event.preventDefault();
    quitting = true;
    if (autoUpdateTimer) {
      clearTimeout(autoUpdateTimer);
      autoUpdateTimer = null;
    }
    if (updater) updater.cancelDownload();
    stopEngine()
      .catch(() => {})
      .finally(() => app.quit());
  });
}
