// Records a content digest of src/ outside dist/, so the browser gate can prove
// `dist` was built from *this* source without shipping source hashes in the bundle.
// mtime is not that proof: a content-free rewrite (git checkout, or a falsification
// run writing the original bytes back) advances mtime while the bundle stays correct
// — that false positive is what this replaces.
import { createHash } from 'node:crypto';
import { readdirSync, readFileSync, writeFileSync, rmSync, existsSync } from 'node:fs';
import { join, relative } from 'node:path';

const ROOT = process.cwd();
const SRC = join(ROOT, 'src');
const DIST = join(ROOT, 'dist');

function walk(dir) {
  const out = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) out.push(...walk(path));
    else if (/\.(ts|tsx|css|svg|png|json)$/.test(entry.name)) out.push(path);
  }
  return out;
}

const files = {};
for (const path of walk(SRC)) {
  files[relative(ROOT, path)] = createHash('sha256').update(readFileSync(path)).digest('hex');
}
const stale = join(DIST, '.src-digest.json');
if (existsSync(stale)) rmSync(stale, { force: true });

const target = join(ROOT, '.src-digest.json');
writeFileSync(target, JSON.stringify({ written_at: new Date().toISOString(), files }, null, 2) + '\n');
console.log(`src 摘要写入 ${relative(ROOT, target)}（${Object.keys(files).length} 个文件）`);
