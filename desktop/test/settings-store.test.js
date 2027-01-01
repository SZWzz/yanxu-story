'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const {
  SETTINGS_VERSION,
  SettingsStore,
  parseSettingsDocument,
  serializeSettings,
  settingsPath,
} = require('../src/settings-store');

test('a settings file only carries the workspace and desktop preferences', () => {
  const document = serializeSettings({
    workspaceRoot: '/Users/author/Documents/Yanxu Story',
    preferences: { theme: 'dark', autoCheckUpdates: false, updateChannel: 'prerelease', providerKey: 'sk-should-not-be-here' },
  });
  const parsed = parseSettingsDocument(document);

  assert.equal(parsed.ok, true);
  assert.deepEqual(parsed.settings, {
    version: SETTINGS_VERSION,
    workspaceRoot: '/Users/author/Documents/Yanxu Story',
    preferences: { theme: 'dark', autoCheckUpdates: false, updateChannel: 'prerelease' },
  });
  assert.equal(document.includes('sk-should-not-be-here'), false);
});

test('a document without a workspace is a valid first-run state', () => {
  assert.deepEqual(parseSettingsDocument('{"version": 1}'), {
    ok: true,
    settings: { version: 1, workspaceRoot: null, preferences: {} },
  });
});

test('a relative workspace path is refused instead of resolved against the cwd', () => {
  assert.deepEqual(parseSettingsDocument('{"version": 1, "workspaceRoot": "./data"}'), {
    ok: false,
    reason: 'invalid-workspace',
  });
});

test('an unknown version is refused instead of being reinterpreted as v1', () => {
  assert.deepEqual(parseSettingsDocument('{"version": 99, "workspaceRoot": "/tmp/vault"}'), {
    ok: false,
    reason: 'unsupported-version',
  });
  assert.deepEqual(parseSettingsDocument('{"workspaceRoot": "/tmp/vault"}'), {
    ok: false,
    reason: 'corrupt',
  });
});

test('broken JSON is corrupt, not an empty configuration', () => {
  assert.deepEqual(parseSettingsDocument('{ not json'), { ok: false, reason: 'corrupt' });
  assert.deepEqual(parseSettingsDocument('[]'), { ok: false, reason: 'corrupt' });
});

test('load reports missing settings without creating anything', () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'yanxu-settings-'));
  const store = new SettingsStore({ filePath: settingsPath(directory) });

  assert.deepEqual(store.load(), { kind: 'missing' });
  assert.deepEqual(fs.readdirSync(directory), []);
});

test('save then load round-trips and requests private file permissions', (t) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'yanxu-settings-'));
  const write = t.mock.method(fs, 'writeFileSync');
  const store = new SettingsStore({ filePath: settingsPath(directory) });

  store.save({ workspaceRoot: path.join(directory, 'vault'), preferences: {} });
  const loaded = store.load();

  assert.equal(loaded.kind, 'ok');
  assert.equal(loaded.settings.workspaceRoot, path.join(directory, 'vault'));
  assert.equal(write.mock.calls[0].arguments[2].mode, 0o600);
  if (process.platform !== 'win32') {
    assert.equal(fs.statSync(settingsPath(directory)).mode & 0o777, 0o600);
  }
});

test('a corrupt file is quarantined, never overwritten in place', () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'yanxu-settings-'));
  const file = settingsPath(directory);
  fs.writeFileSync(file, '{"version": 1, "workspaceRoot": "relative/path"}', 'utf8');
  const store = new SettingsStore({ filePath: file, now: () => Date.UTC(2026, 9, 24) });

  const result = store.load();

  assert.equal(result.kind, 'corrupt');
  assert.equal(result.reason, 'invalid-workspace');
  assert.ok(result.quarantinedTo && fs.existsSync(result.quarantinedTo));
  assert.equal(fs.existsSync(file), false);
  assert.deepEqual(store.load(), { kind: 'missing' });
});
