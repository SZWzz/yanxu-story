'use strict';

const fs = require('node:fs');
const path = require('node:path');

function within(root, target) {
  const relative = path.relative(root, target);
  return relative !== '..' && !relative.startsWith(`..${path.sep}`) && !path.isAbsolute(relative);
}

// Electron's resource copier may turn a relative framework link into an absolute
// link to the build runner. Rebase those links before signing the copied bundle.
function relocateResourceSymlinks(sourceRoot, bundledRoot) {
  sourceRoot = path.resolve(sourceRoot);
  bundledRoot = fs.realpathSync(bundledRoot);
  const links = [];
  function walk(directory) {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const file = path.join(directory, entry.name);
      if (entry.isDirectory()) walk(file);
      else if (entry.isSymbolicLink()) links.push(file);
    }
  }
  walk(bundledRoot);
  for (const file of links) {
    const target = fs.readlinkSync(file);
    let resolved = path.resolve(path.dirname(file), target);
    if (path.isAbsolute(target) && within(sourceRoot, resolved)) {
      resolved = path.join(bundledRoot, path.relative(sourceRoot, resolved));
    }
    if (!within(bundledRoot, resolved)) throw new Error(`external resource symlink: ${file}`);
    if (path.isAbsolute(target)) {
      // An intermediate link may itself still need rebasing. A genuinely
      // missing target must be rejected before unlinking the original.
      if (!fs.existsSync(resolved) && !links.some((link) => within(link, resolved))) {
        throw new Error(`dangling resource symlink: ${file}`);
      }
      fs.unlinkSync(file);
      fs.symlinkSync(path.relative(path.dirname(file), resolved), file);
    }
  }
  for (const file of links) {
    if (!fs.existsSync(file)) throw new Error(`dangling resource symlink: ${file}`);
    if (!within(bundledRoot, fs.realpathSync(file))) throw new Error(`external resource symlink: ${file}`);
  }
}

module.exports = { relocateResourceSymlinks };
