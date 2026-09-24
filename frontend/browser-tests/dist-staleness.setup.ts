// Playwright serves `frontend/dist`, not `src` — a run after an unbuilt source edit
// reports green for a bundle that no longer matches the tree. The check is a content
// digest (written by `npm run build` → scripts/record-src-digest.mjs), deliberately
// not mtime: a content-free rewrite (git checkout, or a falsification run writing the
// original bytes back) moves mtime while the bundle is still correct.
import { readdirSync, readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { join, relative } from 'node:path';

const ROOT = process.cwd();

function currentDigest(): Record<string, string> {
  const walk = (dir: string): string[] => {
    const out: string[] = [];
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const path = join(dir, entry.name);
      if (entry.isDirectory()) out.push(...walk(path));
      else if (/\.(ts|tsx|css|svg|png|json)$/.test(entry.name)) out.push(path);
    }
    return out;
  };
  const files: Record<string, string> = {};
  for (const path of walk(join(ROOT, 'src'))) {
    files[relative(ROOT, path)] = createHash('sha256').update(readFileSync(path)).digest('hex');
  }
  return files;
}

export default function guard(): void {
  const target = join(ROOT, 'dist', '.src-digest.json');
  let recorded: { files?: Record<string, string> };
  try {
    recorded = JSON.parse(readFileSync(target, 'utf8'));
  } catch {
    throw new Error(
      'frontend/dist 里没有 .src-digest.json —— 这条门禁量的是打包产物，' +
        '先跑 npm --prefix frontend run build（它会写下 src 内容摘要）。',
    );
  }
  const built = recorded.files ?? {};
  const now = currentDigest();
  const changed = Object.keys(now).filter((key) => built[key] && built[key] !== now[key]);
  const added = Object.keys(now).filter((key) => !(key in built));
  const removed = Object.keys(built).filter((key) => !(key in now));
  if (changed.length || added.length || removed.length) {
    const describe = (list: string[], mark: string) => list.map((f) => `    ${mark} ${f}`).join('\n');
    throw new Error(
      `frontend/dist 不是由当前 src 构建的（改了 ${changed.length} / 新增 ${added.length} / 删了 ${removed.length}）。\n` +
        `${describe(changed, '~')}${describe(added, '+')}${describe(removed, '-')}\n` +
        '先跑 npm --prefix frontend run build 再跑 test:browser，否则通过的是旧 bundle。',
    );
  }
}
