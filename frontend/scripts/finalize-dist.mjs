import { readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join, relative } from 'node:path';

const ROOT = process.cwd();
const DIST = join(ROOT, 'dist');
const DOMPURIFY = join(DIST, 'vendor', 'dompurify', 'purify.min.js');

// The pinned upstream file carries a dangling source-map annotation. Keep its
// checked-in/vendor-lock bytes intact and sanitize only the publish copy.
const source = readFileSync(DOMPURIFY, 'utf8');
const publishCopy = source.replace(/\r?\n\/\/[#@]\s*sourceMappingURL=[^\r\n]*\s*$/, '\n');
if (publishCopy !== source) writeFileSync(DOMPURIFY, publishCopy);

function walk(dir) {
  const out = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) out.push(...walk(path));
    else out.push(path);
  }
  return out;
}

const files = walk(DIST);
const maps = files.filter((path) => path.endsWith('.map'));
if (maps.length) throw new Error(`Source maps are not allowed in dist: ${maps.map((path) => relative(DIST, path)).join(', ')}`);

const references = files.filter((path) => /\.(?:js|css)$/.test(path)
  && /sourceMappingURL\s*=/.test(readFileSync(path, 'utf8')));
if (references.length) {
  throw new Error(`Source-map references are not allowed in dist: ${references.map((path) => relative(DIST, path)).join(', ')}`);
}

console.log(`生产产物通过 map 检查（${files.length} 个文件；不含 map 文件或引用）。`);
