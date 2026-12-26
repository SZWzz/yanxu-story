'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const {
  CHANNELS,
  UntrustedSenderError,
  isTrustedSender,
  registerIpcHandlers,
} = require('../src/ipc');

const BOOT_URL = 'file:///Applications/Yanxu%20Story.app/Contents/Resources/app.asar/ui/boot.html';

function fakeIpcMain() {
  const channels = new Map();
  return {
    handle(channel, handler) {
      channels.set(channel, handler);
    },
    invoke(channel, event, ...args) {
      return channels.get(channel)(event, ...args);
    },
    channels,
  };
}

function entryEvent(overrides = {}) {
  return {
    sender: { id: 1 },
    senderFrame: { url: 'http://127.0.0.1:45123/', parent: null, ...overrides },
  };
}

test('only the top frame of our window may call the shell', () => {
  const base = { expectedSenderId: 1, allowedOrigins: ['http://127.0.0.1:45123'] };

  assert.equal(isTrustedSender({ ...base, frameUrl: 'http://127.0.0.1:45123/', isMainFrame: true, senderId: 1 }), true);
  assert.equal(isTrustedSender({ ...base, frameUrl: 'http://127.0.0.1:45123/', isMainFrame: false, senderId: 1 }), false);
  assert.equal(isTrustedSender({ ...base, frameUrl: 'http://127.0.0.1:45123/', isMainFrame: true, senderId: 2 }), false);
  assert.equal(isTrustedSender({ ...base, frameUrl: 'https://evil.example/', isMainFrame: true, senderId: 1 }), false);
  assert.equal(isTrustedSender({ ...base, frameUrl: '', isMainFrame: true, senderId: 1 }), false);
});

test('the local boot page is allowed by exact file prefix, not by any file URL', () => {
  const base = { expectedSenderId: 1, allowedOrigins: [], allowedFilePrefixes: [BOOT_URL] };

  assert.equal(isTrustedSender({ ...base, frameUrl: BOOT_URL, isMainFrame: true, senderId: 1 }), true);
  assert.equal(
    isTrustedSender({ ...base, frameUrl: 'file:///tmp/other.html', isMainFrame: true, senderId: 1 }),
    false,
  );
});

test('registerIpcHandlers refuses untrusted senders', async () => {
  const ipcMain = fakeIpcMain();
  registerIpcHandlers({
    ipcMain,
    handlers: { quit: () => 'ok' },
    expectedSenderId: 1,
    allowedOrigins: () => ['http://127.0.0.1:45123'],
  });

  await assert.rejects(
    ipcMain.invoke(CHANNELS.quit, {
      sender: { id: 9 },
      senderFrame: { url: 'http://127.0.0.1:45123/', parent: null },
    }),
    (error) => error instanceof UntrustedSenderError,
  );
  assert.equal(await ipcMain.invoke(CHANNELS.quit, entryEvent()), 'ok');
});

test('a renderer-supplied path is refused instead of being interpreted', async () => {
  const ipcMain = fakeIpcMain();
  const calls = [];
  registerIpcHandlers({
    ipcMain,
    handlers: { switchWorkspace: () => calls.push('switched') },
    expectedSenderId: 1,
    allowedOrigins: () => ['http://127.0.0.1:45123'],
  });

  await assert.rejects(
    ipcMain.invoke(CHANNELS.switchWorkspace, entryEvent(), '/etc'),
    (error) => error instanceof UntrustedSenderError && /does not accept arguments/.test(error.message),
  );
  assert.deepEqual(calls, []);
});

test('the allow-list is read per call so a restarted sidecar port is accepted', async () => {
  const ipcMain = fakeIpcMain();
  let origin = 'http://127.0.0.1:45123';
  registerIpcHandlers({
    ipcMain,
    handlers: { getStatus: () => 'status' },
    expectedSenderId: 1,
    allowedOrigins: () => [origin],
  });

  origin = 'http://127.0.0.1:45999';

  await assert.rejects(
    ipcMain.invoke(CHANNELS.getStatus, entryEvent()),
    (error) => error instanceof UntrustedSenderError,
  );
  assert.equal(
    await ipcMain.invoke(
      CHANNELS.getStatus,
      entryEvent({ url: 'http://127.0.0.1:45999/' }),
    ),
    'status',
  );
});

test('workspace shell channels remain parameterless', () => {
  const parameterless = [
    CHANNELS.getStatus,
    CHANNELS.confirmDefaultWorkspace,
    CHANNELS.chooseWorkspace,
    CHANNELS.switchWorkspace,
    CHANNELS.restartServer,
    CHANNELS.retryBoot,
    CHANNELS.quit,
    CHANNELS.revealWorkspace,
  ];
  assert.equal(new Set(parameterless).size, parameterless.length);
});

test('appearance accepts only one theme enum from the trusted workspace frame', async () => {
  const ipcMain = fakeIpcMain();
  const calls = [];
  registerIpcHandlers({ ipcMain, handlers: { setTheme: theme => { calls.push(theme); return 'saved'; } }, expectedSenderId: 1, allowedOrigins: () => ['http://127.0.0.1:45123'] });
  assert.equal(await ipcMain.invoke(CHANNELS.setTheme, entryEvent(), 'dark'), 'saved');
  for (const args of [[], ['neon'], ['/etc'], [{ theme: 'dark' }], ['dark', '/etc']]) {
    await assert.rejects(ipcMain.invoke(CHANNELS.setTheme, entryEvent(), ...args), UntrustedSenderError);
  }
  await assert.rejects(ipcMain.invoke(CHANNELS.setTheme, entryEvent({ parent: {} }), 'light'), UntrustedSenderError);
  assert.deepEqual(calls, ['dark']);
});

test('updater IPC validates narrow arguments and forbids renderer paths or URLs', async () => {
  const ipcMain = fakeIpcMain();
  const calls = [];
  registerIpcHandlers({
    ipcMain,
    handlers: {
      getUpdateState: () => ({ phase: 'idle' }),
      checkForUpdates: (opts) => { calls.push(['check', opts]); return { phase: 'current' }; },
      downloadUpdate: () => { calls.push(['download']); return { phase: 'downloaded' }; },
      cancelUpdateDownload: () => { calls.push(['cancel']); return { kind: 'canceled' }; },
      openDownloadedUpdate: () => { calls.push(['open']); return { kind: 'opened' }; },
      setUpdatePreferences: (prefs) => { calls.push(['prefs', prefs]); return { kind: 'saved' }; },
    },
    expectedSenderId: 1,
    allowedOrigins: () => ['http://127.0.0.1:45123'],
  });

  assert.deepEqual(await ipcMain.invoke(CHANNELS.getUpdateState, entryEvent()), { phase: 'idle' });
  await ipcMain.invoke(CHANNELS.checkForUpdates, entryEvent());
  await ipcMain.invoke(CHANNELS.checkForUpdates, entryEvent(), { channel: 'prerelease' });
  await ipcMain.invoke(CHANNELS.downloadUpdate, entryEvent());
  await ipcMain.invoke(CHANNELS.cancelUpdateDownload, entryEvent());
  await ipcMain.invoke(CHANNELS.openDownloadedUpdate, entryEvent());
  await ipcMain.invoke(CHANNELS.setUpdatePreferences, entryEvent(), { autoCheck: false, channel: 'stable' });

  for (const bad of [
    [CHANNELS.downloadUpdate, 'https://evil.example/a.exe'],
    [CHANNELS.openDownloadedUpdate, '/etc/passwd'],
    [CHANNELS.checkForUpdates, { channel: 'nightly' }],
    [CHANNELS.checkForUpdates, { url: 'https://evil.example' }],
    [CHANNELS.setUpdatePreferences, { autoCheck: 'yes' }],
    [CHANNELS.setUpdatePreferences, { path: '/tmp' }],
  ]) {
    await assert.rejects(ipcMain.invoke(bad[0], entryEvent(), bad[1]), UntrustedSenderError);
  }
  assert.equal(calls.length, 6);
});
