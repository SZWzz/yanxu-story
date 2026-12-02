'use strict';

/**
 * The narrow IPC surface between the shell pages and the main process.
 *
 * Two rules are enforced here, not by convention:
 *  - every handler checks who is calling: the top-level frame of our own window,
 *    and only from the boot page or from the exact loopback origin the sidecar is
 *    serving;
 *  - no handler accepts a filesystem path from the renderer. Folder choice is a
 *    system dialog owned by the main process, so a compromised page cannot ask us
 *    to read or write an arbitrary location.
 */

const CHANNELS = Object.freeze({
  getStatus: 'yanxu:get-status',
  setTheme: 'yanxu:set-theme',
  statusChanged: 'yanxu:status-changed',
  confirmDefaultWorkspace: 'yanxu:confirm-default-workspace',
  chooseWorkspace: 'yanxu:choose-workspace',
  switchWorkspace: 'yanxu:switch-workspace',
  restartServer: 'yanxu:restart-server',
  retryBoot: 'yanxu:retry-boot',
  quit: 'yanxu:quit',
  revealWorkspace: 'yanxu:reveal-workspace',
});

class UntrustedSenderError extends Error {
  constructor(detail) {
    super(`refused IPC call from an untrusted sender: ${detail}`);
    this.name = 'UntrustedSenderError';
  }
}

function originOf(url) {
  try {
    return new URL(String(url)).origin;
  } catch {
    return null;
  }
}

/**
 * @param {{frameUrl?: string, isMainFrame?: boolean, senderId?: number,
 *          expectedSenderId?: number|null, allowedOrigins?: string[],
 *          allowedFilePrefixes?: string[]}} info
 */
function isTrustedSender(info) {
  const source = info || {};
  if (source.isMainFrame === false) return false;
  if (source.expectedSenderId != null && source.senderId !== source.expectedSenderId) return false;
  const frameUrl = String(source.frameUrl || '');
  if (!frameUrl) return false;

  const origin = originOf(frameUrl);
  if (origin && origin !== 'null' && (source.allowedOrigins || []).includes(origin)) return true;
  return (source.allowedFilePrefixes || []).some(
    (prefix) => Boolean(prefix) && frameUrl.startsWith(prefix),
  );
}

function senderInfo(event) {
  const frame = event && event.senderFrame;
  return {
    frameUrl: frame && frame.url,
    isMainFrame: frame ? frame.parent === null : false,
    senderId: event && event.sender ? event.sender.id : null,
  };
}

/**
 * Register the shell's IPC handlers. The guard is evaluated per call, so a
 * restart that changes the loopback port updates the allow-list without
 * re-registering anything.
 */
function registerIpcHandlers(options) {
  const ipcMain = options.ipcMain;
  const handlers = options.handlers || {};
  // A window id is not stable across window recreation, so callers may pass a
  // getter; it is resolved per call.
  const resolveSenderId = () => {
    const value = options.expectedSenderId;
    if (typeof value === 'function') return value();
    return value == null ? null : value;
  };
  const allowedOrigins = () => (options.allowedOrigins ? options.allowedOrigins() : []);
  const allowedFilePrefixes = () => (options.allowedFilePrefixes ? options.allowedFilePrefixes() : []);
  const logger = options.logger || (() => {});

  const registered = [];
  for (const [name, channel] of Object.entries(CHANNELS)) {
    const handler = handlers[name];
    if (channel === CHANNELS.statusChanged) continue;
    if (typeof handler !== 'function') continue;
    ipcMain.handle(channel, async (event, ...args) => {
      const info = senderInfo(event);
      const trusted = isTrustedSender({
        ...info,
        expectedSenderId: resolveSenderId(),
        allowedOrigins: allowedOrigins(),
        allowedFilePrefixes: allowedFilePrefixes(),
      });
      if (!trusted) {
        logger('ipc.refused', { channel, ...info });
        throw new UntrustedSenderError(`${channel} from ${info.frameUrl || '<no frame>'}`);
      }
      if (name === 'setTheme') {
        if (args.length !== 1 || !['light', 'dark', 'system'].includes(args[0])) {
          throw new UntrustedSenderError(`${channel} accepts only a theme enum`);
        }
        return handler(args[0]);
      }
      if (args.length > 0) {
        // Workspace commands remain parameterless: the main process owns paths.
        throw new UntrustedSenderError(`${channel} does not accept arguments`);
      }
      return handler();
    });
    registered.push(channel);
  }
  return registered;
}

module.exports = {
  CHANNELS,
  UntrustedSenderError,
  isTrustedSender,
  originOf,
  registerIpcHandlers,
  senderInfo,
};
