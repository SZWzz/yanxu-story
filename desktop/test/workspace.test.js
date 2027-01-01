'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const {
  STATE_DIRECTORY,
  defaultWorkspaceRoot,
  expandHome,
  inspectWorkspace,
} = require('../src/workspace');

function tempDir(prefix = 'yanxu-workspace-') {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}

test('the suggested first-run location is <home>/Documents/Yanxu Story', () => {
  assert.equal(
    defaultWorkspaceRoot('/Users/author'),
    path.join('/Users/author', 'Documents', 'Yanxu Story'),
  );
});

test('only ~, ~/ and ~\\ expand; other tildes stay literal', () => {
  assert.equal(expandHome('~', '/Users/author'), '/Users/author');
  assert.equal(expandHome('~/vault', '/Users/author'), path.join('/Users/author', 'vault'));
  assert.equal(expandHome('~other/vault', '/Users/author'), '~other/vault');
});

test('a missing folder is created and reported as new', () => {
  const parent = tempDir();
  const root = path.join(parent, 'Documents', 'Yanxu Story');

  const result = inspectWorkspace(root);

  assert.equal(result.kind, 'ok');
  // Stored canonically (temp dirs on macOS live behind the /var → /private/var link).
  assert.equal(result.root, fs.realpathSync(root));
  assert.equal(result.created, true);
  assert.equal(result.hadExistingVault, false);
  assert.ok(fs.statSync(root).isDirectory());
});

test('an existing vault is opened, never cleared', () => {
  const root = tempDir('yanxu-existing-vault-');
  const state = path.join(root, STATE_DIRECTORY);
  fs.mkdirSync(state);
  fs.writeFileSync(path.join(state, 'story.sqlite3'), 'author data', 'utf8');

  const result = inspectWorkspace(root);

  assert.equal(result.kind, 'ok');
  assert.equal(result.hadExistingVault, true);
  assert.equal(result.created, false);
  assert.equal(fs.readFileSync(path.join(state, 'story.sqlite3'), 'utf8'), 'author data');
});

test('a relative path is refused: the backend must get an absolute location', () => {
  const result = inspectWorkspace('./data');

  assert.equal(result.kind, 'invalid');
  assert.equal(result.reason, 'relative');
  assert.match(result.detail, /绝对路径/);
});

test('a file is not a workspace', () => {
  const file = path.join(tempDir(), 'notes.md');
  fs.writeFileSync(file, 'x', 'utf8');

  const result = inspectWorkspace(file);

  assert.equal(result.kind, 'invalid');
  assert.equal(result.reason, 'not-a-directory');
});

test('an unwritable folder is refused before anything is written into it', (t) => {
  const root = tempDir('yanxu-readonly-');
  if (process.platform === 'win32') {
    // chmod does not change a Windows ACL. Simulate a denied exclusive create
    // while accessSync still considers the selected directory writable.
    t.mock.method(fs, 'openSync', (file, flags) => {
      assert.equal(path.dirname(file), fs.realpathSync(root));
      assert.equal(flags, 'wx');
      throw Object.assign(new Error('access denied'), { code: 'EACCES' });
    });
    const result = inspectWorkspace(root);
    assert.equal(result.kind, 'invalid');
    assert.equal(result.reason, 'not-writable');
    assert.deepEqual(fs.readdirSync(root), []);
    return;
  }
  fs.chmodSync(root, 0o500);
  try {
    const result = inspectWorkspace(root);
    if (process.getuid && process.getuid() === 0) {
      // root bypasses permission bits; do not pretend the check ran.
      assert.equal(result.kind, 'ok');
      return;
    }
    assert.equal(result.kind, 'invalid');
    assert.equal(result.reason, 'not-writable');
  } finally {
    fs.chmodSync(root, 0o700);
  }
});

test('a vanished parent that cannot be created is a named error, not a crash', () => {
  const blocker = path.join(tempDir(), 'blocker');
  fs.writeFileSync(blocker, 'x', 'utf8');

  const result = inspectWorkspace(path.join(blocker, 'nested', 'vault'));

  assert.equal(result.kind, 'invalid');
  assert.ok(['cannot-create', 'unreadable'].includes(result.reason));
});

test('a .storyide file is not treated as an existing vault', () => {
  const root = tempDir('yanxu-bad-vault-');
  fs.writeFileSync(path.join(root, STATE_DIRECTORY), 'not a directory', 'utf8');

  const result = inspectWorkspace(root);

  assert.equal(result.kind, 'invalid');
  assert.equal(result.reason, 'vault-not-directory');
});

test('a symlinked workspace is stored under its canonical path', () => {
  const real = tempDir('yanxu-real-vault-');
  const link = path.join(tempDir('yanxu-link-parent-'), 'chosen');
  fs.symlinkSync(real, link, process.platform === 'win32' ? 'junction' : 'dir');

  const result = inspectWorkspace(link);

  assert.equal(result.kind, 'ok');
  assert.equal(result.root, fs.realpathSync(real));
  assert.deepEqual(fs.readdirSync(real), []);
});

test('a writable root with unwritable story storage is refused', (t) => {
  const root = tempDir();
  const marker = path.join(root, STATE_DIRECTORY);
  fs.mkdirSync(marker);
  const access = fs.accessSync;
  t.mock.method(fs, 'accessSync', (file, flags) => {
    if (file === fs.realpathSync(marker)) throw Object.assign(new Error('denied'), { code: 'EACCES' });
    return access(file, flags);
  });
  assert.equal(inspectWorkspace(root).reason, 'not-writable');
  assert.deepEqual(fs.readdirSync(marker), []);
});
