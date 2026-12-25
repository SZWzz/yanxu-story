import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * 颜色类名守卫（F 计划 §F02 / U09）。
 *
 * 存在的理由不是「风格统一」，而是**静默失效**：`bg-panel`、`border-hair`、`text-danger` 这一类
 * 写出来不报错、TypeScript 不管、构建也照过 —— Tailwind 生成不出对应规则，于是那一格样式
 * 根本没被应用，界面只是"看起来差点意思"，谁也不会想到是一个不存在的类名。
 * F01 数出来的这种类名有 57 处，散在 5 个文件里。
 *
 * 所以这里不列举「我这次看见的坏名字」，而是反过来：**色板只有一处真相**
 * （`design/globals.css` 的 `--color-*`），任何颜色前缀类名的后缀都必须在那张表里。
 */

const SRC = join(process.cwd(), 'src');
const CSS_PATH = join(SRC, 'design/globals.css');
const css = readFileSync(CSS_PATH, 'utf8');

/** 唯一真相：@theme 里声明出来的调色板，以及自定义阴影。 */
const definedColors = new Set([...css.matchAll(/--color-([a-z0-9-]+)\s*:/g)].map((m) => m[1]));
const definedShadows = new Set([...css.matchAll(/--shadow-([a-z0-9-]+)\s*:/g)].map((m) => m[1]));
/**
 * 字号也占 `text-*` 前缀（`text-ui` = 14px 与 `text-ink` = 颜色同前缀）。
 * 这里把 `--text-*` 命名空间一并认下来 —— 和下面 shadow 那一条同一个写法，
 * 好处是以后新增一档字号只需改 `@theme`，不用回来维护一张白名单。
 * 刻度的取值本身由 `design/scale-guard.test.ts` 守。
 */
const definedTextScale = new Set([...css.matchAll(/--text-([a-z0-9-]+)\s*:/g)].map((m) => m[1]));

/** Tailwind 自带的非调色板颜色，实测会生成规则（`.text-white{color:var(--color-white)}`）。 */
const BUILTIN_COLORS = new Set(['white', 'black', 'transparent', 'current', 'inherit']);

/** 这些前缀后面跟的不一定是颜色，先把 Tailwind 自带的尺寸/方向/工具类让开。 */
const NOT_A_COLOR: Record<string, Set<string>> = {
  bg: new Set(['gradient-to-l', 'gradient-to-r', 'gradient-to-t', 'gradient-to-b', 'gradient-to-tr', 'gradient-to-tl', 'gradient-to-br', 'gradient-to-bl']),
  border: new Set(['t', 'r', 'b', 'l', 's', 'e', 'x', 'y', 'none', 'solid', 'dashed', 'dotted', 'double', 'hidden', 'collapse', 'separate']),
  text: new Set(['xs', 'sm', 'base', 'lg', 'xl', '2xl', '3xl', '4xl', '5xl', 'left', 'center', 'right', 'justify', 'start', 'end', 'truncate', 'wrap', 'nowrap', 'pre', 'pre-line', 'break-all', 'break-words', 'uppercase', 'lowercase', 'capitalize', 'italic', 'bold', 'bolder', 'semibold', 'medium', 'normal', 'balance', 'pretty']),
  shadow: new Set(['none', 'sm', 'md', 'lg', 'xl', '2xl', 'inner']),
  ring: new Set(['none', '0', '1', '2', '4', '8']),
  outline: new Set(['none', '0', '1', '2', '4', '8', 'hidden']),
  divide: new Set(['none', '0', '2', '4', 'x', 'y', 'x-0', 'x-2', 'x-4', 'y-0', 'y-2', 'y-4', 'reverse']),
  accent: new Set(['auto', 'none']),
  caret: new Set(['auto', 'invert']),
  decoration: new Set(['solid', 'double', 'dotted', 'dashed', 'wavy', 'auto', '0', '1', '2', '4', '8', 'from-font', 'underline-offset-0', 'underline-offset-1', 'underline-offset-2', 'underline-offset-4', 'underline-offset-8']),
  fill: new Set(['none']),
  stroke: new Set(['none', '0', '1', '2', 'dashoffset']),
};

/** 数字宽度与方向组合：`border-b-2`、`ring-1`、`text-2xl` 之类。 */
const STRUCTURAL = /^(?:[trblxyse]-)?\d+(?:\/\d+)?$/;

const COLOR_PREFIXES = [
  'ring-offset', 'bg', 'text', 'border', 'ring', 'fill', 'stroke', 'outline', 'shadow',
  'decoration', 'accent', 'caret', 'divide', 'placeholder',
];

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) return sourceFiles(full);
    if (entry === 'token-guard.test.ts') return [];
    return /\.(ts|tsx)$/.test(entry) && !/\.test\.tsx?$/.test(entry) ? [full] : [];
  });
}

/** 从字符串字面量里取类名：变体（`hover:`、`focus-visible:`）只留最后一段。 */
function classTokens(source: string): string[] {
  const out: string[] = [];
  for (const literal of source.matchAll(/["'`]([^"'`\n]*)["'`]/g)) {
    for (const token of literal[1].trim().split(/\s+/)) {
      if (token) out.push(token.split(':').pop() as string);
    }
  }
  return out;
}

function offendingClasses(file: string): string[] {
  const text = readFileSync(file, 'utf8');
  const bad: string[] = [];
  for (const raw of classTokens(text)) {
    const base = raw.split('/')[0];
    if (base.startsWith('outline-offset-')) continue;
    const prefix = COLOR_PREFIXES.find((candidate) => base.startsWith(`${candidate}-`));
    if (!prefix) continue;
    const suffix = base.slice(prefix.length + 1).replace(/!$/, '');
    if (!suffix || suffix.startsWith('[')) continue; // 任意值 `bg-[#fff]` 不在这张表里
    if (definedColors.has(suffix)) continue;
    if (BUILTIN_COLORS.has(suffix)) continue;
    if (STRUCTURAL.test(suffix)) continue;
    if (NOT_A_COLOR[prefix]?.has(suffix)) continue;
    if (prefix === 'shadow' && definedShadows.has(suffix)) continue;
    if (prefix === 'text' && definedTextScale.has(suffix)) continue;
    bad.push(raw);
  }
  return [...new Set(bad)].sort();
}

describe('颜色类名必须来自那一张色板', () => {
  const files = sourceFiles(SRC);

  it('globals.css 真的声明了调色板（否则这条守卫是空的）', () => {
    expect(definedColors.size).toBeGreaterThan(10);
    expect(definedColors.has('ink')).toBe(true);
    expect(definedColors.has('canvas')).toBe(true);
  });

  it('扫描至少覆盖到这些文件（守卫别在空语料上假装通过）', () => {
    expect(files.length).toBeGreaterThan(30);
  });

  it('没有任何用了但色板里没有的颜色类名', () => {
    const report = files
      .map((file) => [relative(SRC, file).replace(/\\/g, '/'), offendingClasses(file)] as const)
      .filter(([, list]) => list.length > 0);
    expect(report.map(([path, list]) => `${path}: ${list.join(', ')}`)).toEqual([]);
  });
});
