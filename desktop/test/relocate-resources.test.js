'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { relocateResourceSymlinks } = require('../src/relocate-resources');

test('a packaged Python framework still resolves after the build directory disappears', (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'yanxu-relocate-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const source = path.join(root, 'build', 'sidecar');
  const bundled = path.join(root, 'installed', 'sidecar');
  const target = '_internal/Python.framework/Versions/3.12/Python';
  fs.mkdirSync(path.dirname(path.join(bundled, target)), { recursive: true });
  fs.writeFileSync(path.join(bundled, target), 'bundled Python');
  try {
    fs.symlinkSync(path.join(source, target), path.join(bundled, '_internal/Python'));
  } catch (error) {
    if (process.platform === 'win32' && error.code === 'EPERM') {
      return t.skip('File symlinks require Windows Developer Mode or a symlink privilege');
    }
    throw error;
  }
  relocateResourceSymlinks(source, bundled);
  assert.equal(fs.readlinkSync(path.join(bundled, '_internal/Python')), path.normalize('Python.framework/Versions/3.12/Python'));
  assert.equal(fs.readFileSync(path.join(bundled, '_internal/Python'), 'utf8'), 'bundled Python');
});

test('external and dangling resource symlinks fail packaging', (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'yanxu-relocate-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const bundled = path.join(root, 'bundle');
  fs.mkdirSync(bundled);
  const linkType = process.platform === 'win32' ? 'junction' : 'dir';
  const outside = path.join(root, 'outside');
  fs.mkdirSync(outside);
  fs.symlinkSync(outside, path.join(bundled, 'external'), linkType);
  assert.throws(() => relocateResourceSymlinks(path.join(root, 'source'), bundled), /external resource symlink/);
  fs.unlinkSync(path.join(bundled, 'external'));
  fs.symlinkSync(path.join(bundled, 'missing'), path.join(bundled, 'dangling'), linkType);
  assert.throws(() => relocateResourceSymlinks(path.join(root, 'source'), bundled), /dangling resource symlink/);
});
