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
  fs.symlinkSync(path.join(source, target), path.join(bundled, '_internal/Python'));
  relocateResourceSymlinks(source, bundled);
  assert.equal(fs.readlinkSync(path.join(bundled, '_internal/Python')), 'Python.framework/Versions/3.12/Python');
  assert.equal(fs.readFileSync(path.join(bundled, '_internal/Python'), 'utf8'), 'bundled Python');
});

test('external and dangling resource symlinks fail packaging', (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'yanxu-relocate-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const bundled = path.join(root, 'bundle');
  fs.mkdirSync(bundled);
  fs.symlinkSync('/outside/secret', path.join(bundled, 'external'));
  assert.throws(() => relocateResourceSymlinks(path.join(root, 'source'), bundled), /external resource symlink/);
  fs.unlinkSync(path.join(bundled, 'external'));
  fs.symlinkSync('missing', path.join(bundled, 'dangling'));
  assert.throws(() => relocateResourceSymlinks(path.join(root, 'source'), bundled), /dangling resource symlink/);
});
