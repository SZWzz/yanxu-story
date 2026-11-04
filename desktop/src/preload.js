'use strict';

/**
 * The only bridge between the shell pages and the main process.
 *
 * Sandboxed preload scripts cannot require local files, so channel names are
 * repeated here verbatim; `test/preload.test.js` fails if they drift from
 * `src/ipc.js`. No filesystem path ever travels in either direction: every call
 * is parameterless and the answer is a status snapshot.
 */

const { contextBridge, ipcRenderer } = require('electron');

const CHANNEL_STATUS_CHANGED = 'yanxu:status-changed';

contextBridge.exposeInMainWorld('yanxuDesktop', {
  isDesktop: true,
  platform: process.platform,
  getStatus: () => ipcRenderer.invoke('yanxu:get-status'),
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
});
