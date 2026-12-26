'use strict';

/**
 * The only bridge between the shell pages and the main process.
 *
 * Sandboxed preload scripts cannot require local files, so channel names are
 * repeated here verbatim; `test/preload.test.js` fails if they drift from
 * `src/ipc.js`. Folder choice stays in the main process. Appearance accepts only
 * a theme enum; workspace commands remain parameterless.
 */

const { contextBridge, ipcRenderer } = require('electron');

const CHANNEL_STATUS_CHANGED = 'yanxu:status-changed';
const CHANNEL_UPDATE_CHANGED = 'yanxu:update-changed';
const themeHint = new URLSearchParams(window.location.search).get('desktopTheme');

contextBridge.exposeInMainWorld('yanxuDesktop', {
  isDesktop: true,
  platform: process.platform,
  initialTheme: ['light', 'dark', 'system'].includes(themeHint) ? themeHint : null,
  getStatus: () => ipcRenderer.invoke('yanxu:get-status'),
  setTheme: (theme) => ipcRenderer.invoke('yanxu:set-theme', theme),
  getUpdateState: () => ipcRenderer.invoke('yanxu:get-update-state'),
  checkForUpdates: (options) => (options ? ipcRenderer.invoke('yanxu:check-for-updates', options) : ipcRenderer.invoke('yanxu:check-for-updates')),
  downloadUpdate: () => ipcRenderer.invoke('yanxu:download-update'),
  cancelUpdateDownload: () => ipcRenderer.invoke('yanxu:cancel-update-download'),
  openDownloadedUpdate: () => ipcRenderer.invoke('yanxu:open-downloaded-update'),
  setUpdatePreferences: (prefs) => ipcRenderer.invoke('yanxu:set-update-preferences', prefs),
  confirmDefaultWorkspace: () => ipcRenderer.invoke('yanxu:confirm-default-workspace'),
  chooseWorkspace: () => ipcRenderer.invoke('yanxu:choose-workspace'),
  switchWorkspace: () => ipcRenderer.invoke('yanxu:switch-workspace'),
  restartServer: () => ipcRenderer.invoke('yanxu:restart-server'),
  retryBoot: () => ipcRenderer.invoke('yanxu:retry-boot'),
  revealWorkspace: () => ipcRenderer.invoke('yanxu:reveal-workspace'),
  quit: () => ipcRenderer.invoke('yanxu:quit'),
  onStatus: (callback) => {
    if (typeof callback !== 'function') return () => {};
    const listener = (_event, value) => callback(value);
    ipcRenderer.on(CHANNEL_STATUS_CHANGED, listener);
    return () => ipcRenderer.removeListener(CHANNEL_STATUS_CHANGED, listener);
  },
  onUpdate: (callback) => {
    if (typeof callback !== 'function') return () => {};
    const listener = (_event, value) => callback(value);
    ipcRenderer.on(CHANNEL_UPDATE_CHANGED, listener);
    return () => ipcRenderer.removeListener(CHANNEL_UPDATE_CHANGED, listener);
  },
});
