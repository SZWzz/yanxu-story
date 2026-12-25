import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const SRC = join(process.cwd(), 'src');
const css = readFileSync(join(SRC, 'design/globals.css'), 'utf8');
const entityDetail = readFileSync(join(SRC, 'features/story/EntityDetailPanel.tsx'), 'utf8');
const entityTitleTag = entityDetail.match(/<h2\b(?=[^>]*title=\{entity\.name\})[^>]*>/)?.[0] ?? '';
const relationSummary = entityDetail.split('data-testid="entity-relations-summary"')[1]?.split('</section>')[0] ?? '';

function firstFontFamily(token: 'sans' | 'mono'): string {
  const declaration = css.match(new RegExp(`--font-${token}\\s*:\\s*([\\s\\S]*?);`))?.[1];
  if (!declaration) throw new Error(`Missing --font-${token} declaration`);
  return declaration.split(',')[0].trim().replace(/^['"]|['"]$/g, '');
}

describe('Figma typography', () => {
  it('uses Noto Sans SC before platform fallbacks for interface text', () => {
    expect(firstFontFamily('sans')).toBe('Noto Sans SC');
  });

  it('uses JetBrains Mono before platform fallbacks for code text', () => {
    expect(firstFontFamily('mono')).toBe('JetBrains Mono');
  });

  it('故事资料详情的主标题走 display 档（24px / 600）', () => {
    // 契约变更（2026-10-06，U02）：旧断言钉的是 `text-[17px] font-bold`（早先的 Figma 帧）。
    // 设计规范 §2.1/§2.2 把卡内主标题定在 display 24，且字重只留 400/500/600 —— 不再有 bold。
    expect(entityTitleTag).toMatch(/text-display\s+font-semibold/);
    expect(entityTitleTag).not.toMatch(/font-bold/);
  });

  it('关联摘要的标签与取值都不用字重，取值走 UI 阅读档', () => {
    // 当前草图 16:1218 的关联值使用 13px；四行摘要保持可读正文层级。
    expect(relationSummary.match(/<dt className="w-16 shrink-0 text-ink-2 md:w-30">/g)).toHaveLength(4);
    expect(relationSummary.match(/<dd className="[^"]*text-ui[^"]*text-ink">/g)).toHaveLength(4);
    expect(relationSummary).not.toMatch(/<(?:dt|dd)\b[^>]*font-(?:bold|semibold)/);
  });
});
