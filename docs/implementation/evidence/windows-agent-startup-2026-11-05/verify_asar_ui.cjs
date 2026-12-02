'use strict';
const assert = require('node:assert/strict');
const { createRequire } = require('node:module');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const r = createRequire(require.resolve('@electron/packager', { paths: [path.resolve('desktop')] }));
const asar = r('@electron/asar');
const digest = (bytes) => createHash('sha256').update(bytes).digest('hex');
const [archive, sourceRoot, platform] = process.argv.slice(2);
const files = ['ui/boot.html', 'ui/boot.css', 'ui/boot.js', 'src/main.js', 'assets/icon.png'];
const checks = files.map((file) => {
  let actual = asar.extractFile(archive, file);
  const expected = fs.readFileSync(path.join(sourceRoot, 'desktop', file));
  const exact = digest(actual) === digest(expected);
  if (!exact && platform === 'win32' && /\.(js|html|css)$/.test(file)) {
    actual = Buffer.from(actual.toString('utf8').replace(/\r\n/g, '\n'));
  }
  assert.equal(digest(actual), digest(expected), `Packaged ${file} must match the frozen source`);
  return { file, sha256: digest(actual), match: exact ? 'byte-exact' : 'Windows CRLF normalized' };
});
console.log(JSON.stringify({ ok: true, checks }));
