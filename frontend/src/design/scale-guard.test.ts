import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * 字阶与数值刻度守卫（设计规范 `docs/design/storyide-ui-spec.md` §2 / §3）。
 *
 * 存在的理由和颜色守卫（`token-guard.test.ts`）同源：**字号写错不会报错**。
 * `text-[12px]` 和 `text-[13px]` 都能编译、都能显示，于是全仓长出九档字号
 * （2026-10-06 实测：10/11/12/13/14/15/16/17/19），六档塞在 6px 里，
 * 层级就再也读不出来。这里把「允许的字号」变成一张表，并且让**散值无法通过**。
 *
 * 与颜色守卫的分工：颜色守卫管"类名有没有对应的色板项"，这里管"刻度是不是规范值"。
 */

const SRC = join(process.cwd(), 'src');
const CSS_PATH = join(SRC, 'design/globals.css');
const css = readFileSync(CSS_PATH, 'utf8');

/** 规范 §2.1 的公共五档与手稿专用档。改这里之前先改规范，再改实现。 */
const TEXT_SCALE: Record<string, { size: string; lineHeight: string }> = {
  display: { size: '20px', lineHeight: '1.4' },
  title: { size: '17px', lineHeight: '1.4' },
  body: { size: '15px', lineHeight: '1.75' },
  manuscript: { size: '16px', lineHeight: '1.9' },
  ui: { size: '13px', lineHeight: '1.5' },
  meta: { size: '11px', lineHeight: '1.5' },
};

/** 规范 §3.2 的四档圆角（`rounded-full` 是真圆，不在这张表里）。 */
const RADIUS_SCALE: Record<string, string> = {
  chip: '6px',
  control: '8px',
  card: '10px',
  window: '14px',
};

/**
 * 规范 §2.1 明确退休的散值。U02 迁移完成后**已解封**：源码里现在一个字号字面量都没有，
 * 从这条起，任何新写的 `text-[13px]` 都会当场变红，而不是等到下一次设计复盘才被数出来。
 */
const RETIRED_SIZES = ['10px', '12px', '14px', '16px', '19px'];

/** 二档共用一个数值不算重复：15 是正文档（body）与手稿（manuscript，只差行高）。 */
const SAME_SIZE_ALLOWED = new Set(['15px']);

function declared(name: string): string | undefined {
  return css.match(new RegExp(`--${name}\\s*:\\s*([^;]+);`))?.[1].trim();
}

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) return sourceFiles(full);
    return /\.(ts|tsx)$/.test(entry) && !/\.test\.tsx?$/.test(entry) ? [full] : [];
  });
}

describe('字号刻度', () => {
  for (const [token, expected] of Object.entries(TEXT_SCALE)) {
    it(`--text-${token} 是 ${expected.size} / ${expected.lineHeight}`, () => {
      expect(declared(`text-${token}`)).toBe(expected.size);
      expect(declared(`text-${token}--line-height`)).toBe(expected.lineHeight);
    });
  }

  it('刻度表本身没有重复值（重复意味着两档其实是同一档）', () => {
    const sizes = Object.values(TEXT_SCALE).map((t) => t.size);
    const distinct = sizes.filter((s) => !SAME_SIZE_ALLOWED.has(s));
    expect(new Set(distinct).size).toBe(distinct.length);
  });
});

describe('圆角刻度', () => {
  for (const [token, expected] of Object.entries(RADIUS_SCALE)) {
    it(`--radius-${token} 是 ${expected}`, () => {
      expect(declared(`radius-${token}`)).toBe(expected);
    });
  }
});

describe('等宽数字工具', () => {
  it('globals.css 提供 numeric 工具（tabular-nums）', () => {
    expect(css).toMatch(/@utility\s+numeric\s*\{[^}]*font-variant-numeric:\s*tabular-nums/);
  });
});

describe('元素之间的距离走 4pt 网格', () => {
  const files = sourceFiles(SRC);
  /** 半格（1.5=6px、0.5=2px、2.5=10px、3.5=14px）只允许出现在**控件内衬**里：
   * `px-1.5` / `py-1.5` 这类是胶囊与徽标里的文字到边，不是两个元素之间的距离。
   * 因此这里量的是 `gap-*` / `space-*` / `m*-` 三个前缀。 */
  const OFF_GRID_GAP = /\b(gap(?:-[xy])?|space-[xy]|m[trblxy]?)-(0\.5|1\.5|2\.5|3\.5)\b/g;
  // 当前资料画板的明确例外：16:1252 组内与 16:1258 文字栈均为 2px。
  // 限定文件、类名和出现次数，其他半格仍报错；不放宽全局 4pt 规则。
  const FIGMA_LIST_GAPS: Record<string, number> = {
    'features/story/material-library/MaterialLibrary.tsx: gap-0.5': 2,
    'features/story/material-library/MaterialListRow.tsx: gap-0.5': 1,
    // 蓝图：20:2550 列表 2px；20:2529/2544 与字段 20:2608 均为 6px。
    'features/blueprint/BlueprintWorkspace.tsx: gap-0.5': 1,
    'features/blueprint/BlueprintWorkspace.tsx: gap-1.5': 2,
    'features/blueprint/BlueprintContentView.tsx: gap-1.5': 1,
  };

  it('不存在元素之间的半格间距', () => {
    const offenders: string[] = [];
    const exceptions: Record<string, number> = {};
    for (const file of files) {
      const text = readFileSync(file, 'utf8');
      for (const hit of text.match(OFF_GRID_GAP) ?? []) {
        const key = `${relative(SRC, file).replace(/\\/g, '/')}: ${hit}`;
        if (key in FIGMA_LIST_GAPS) exceptions[key] = (exceptions[key] ?? 0) + 1;
        else offenders.push(key);
      }
    }
    expect([...new Set(offenders)].sort()).toEqual([]);
    expect(exceptions).toEqual(FIGMA_LIST_GAPS);
  });
});

describe('圆角只有四档', () => {
  const files = sourceFiles(SRC);
  /** `rounded-full` 是真圆（点、头像、胶囊），不在这四档里。 */
  const OFF_SCALE_RADIUS = /\brounded-(sm|md|lg|xl|2xl|3xl)\b|rounded-\[\d+px\]|(?<![-\w])rounded(?![\w-])/g;

  it('不存在越档或任意值的圆角', () => {
    const offenders: string[] = [];
    for (const file of files) {
      const text = readFileSync(file, 'utf8');
      for (const hit of text.match(OFF_SCALE_RADIUS) ?? []) {
        offenders.push(`${relative(SRC, file).replace(/\\/g, '/')}: ${hit}`);
      }
    }
    expect([...new Set(offenders)].sort()).toEqual([]);
  });
});

describe('退休的散值（U02 迁移完成后解封）', () => {
  const files = sourceFiles(SRC);

  it(`源码里不存在 ${RETIRED_SIZES.join(' / ')} 的字号`, () => {
    const offenders: string[] = [];
    for (const file of files) {
      const text = readFileSync(file, 'utf8');
      for (const size of RETIRED_SIZES) {
        const hits = text.match(new RegExp(`text-\\[${size}\\]`, 'g'));
        if (hits) offenders.push(`${relative(SRC, file).replace(/\\/g, '/')}: ${size} ×${hits.length}`);
      }
    }
    expect(offenders).toEqual([]);
  });
});
