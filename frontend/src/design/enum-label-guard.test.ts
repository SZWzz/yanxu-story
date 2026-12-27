import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * 枚举中文只许有一份真相（2026-11-23 审计 P1-1）。
 *
 * 图谱面曾经自己维护 `KIND_LABEL` / `STATUS_LABEL`，与 `storyLabels.ts` 漂移后
 * `world_rule` / `faction` / `planned` / `completed` 都原样显示成英文 ——
 * 同一份数据在故事资料面显示「世界规则」，在图谱面显示 `world_rule`。
 *
 * 这条守卫钉三件事：
 *   1. 图谱面不得自己定义 `KIND_LABEL` / `STATUS_LABEL`，必须走规范函数；
 *   2. 章节状态只有一份（`storyChapterStatusLabel`），交付面也用它；
 *   3. 图谱面渲染出来的类型/状态里不出现原始枚举 ID。
 *
 * **刻意不做的**：全库「禁止第二份枚举中文表」。试过，会误伤五个文件 ——
 * `SidebarNav` 的归档筛选（active/archived/all）、`Artifacts` 的产物状态
 * （queued/running/succeeded）、`ChapterReviewReport` 的审稿状态、
 * `Composer` 的上下文种类、`EntityEditorFields` 的占位提示 —— 它们是**不同词汇表**，
 * 只是恰好复用了同名字符串。把守卫写成「谁都不许有表」只会逼人加例外注释。
 */

const SRC = join(process.cwd(), 'src');

/** 后端枚举里会出现在界面上的那些值。 */
const ENUM_VALUES = [
  'character', 'place', 'location', 'organization', 'faction', 'world', 'worldview',
  'world_rule', 'object', 'item', 'term', 'event', 'thread', 'fact',
  'active', 'archived', 'stale', 'draft', 'open', 'ended', 'unknown', 'disputed',
  'planned', 'drafting', 'completed', 'dormant', 'resolved', 'rumored', 'secret', 'superseded',
];

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) return sourceFiles(full);
    return /\.(ts|tsx)$/.test(entry) && !/\.test\.(ts|tsx)$/.test(entry) ? [full] : [];
  });
}

/** 一个文件里「枚举值 → 中文字面量」的映射条数。 */
function enumLabelMapCount(source: string): number {
  let count = 0;
  for (const value of ENUM_VALUES) {
    // `value: '中文'` —— 键是裸标识符或带引号都算。
    const pattern = new RegExp(`(?:^|[{,\\s])['"]?${value}['"]?\\s*:\\s*'[^']*[\\u4e00-\\u9fff][^']*'`, 'm');
    if (pattern.test(source)) count += 1;
  }
  return count;
}

describe('枚举中文的唯一真相', () => {
  it('图谱面渲染的类型与状态里不出现原始枚举 ID', () => {
    const graph = readFileSync(join(SRC, 'features', 'graph', 'StoryGraphWorkspace.tsx'), 'utf8');
    // 图谱面只允许出现 `TYPE_LABEL`（资料/章节/故事线，是节点种类不是后端枚举）。
    const offenders: string[] = [];
    for (const file of sourceFiles(join(SRC, 'features', 'graph'))) {
      const source = readFileSync(file, 'utf8');
      const count = enumLabelMapCount(source);
      if (count >= 3) offenders.push(`${relative(SRC, file)}（${count} 条）`);
    }
    expect(offenders).toEqual([]);
    expect(graph).toContain('TYPE_LABEL');
  });

  it('图谱面走规范函数，不再自己定义 KIND_LABEL / STATUS_LABEL', () => {
    const graph = readFileSync(join(SRC, 'features', 'graph', 'StoryGraphWorkspace.tsx'), 'utf8');
    expect(graph).not.toMatch(/const\s+KIND_LABEL\b/);
    expect(graph).not.toMatch(/const\s+STATUS_LABEL\b/);
    expect(graph).toContain('storyEntityKindLabel');
    expect(graph).toContain('storyGraphStatusLabel');
  });

  it('章节状态只有一份，交付面也用它', () => {
    const delivery = readFileSync(join(SRC, 'features', 'delivery', 'DeliveryPanel.tsx'), 'utf8');
    expect(delivery).not.toMatch(/const\s+CHAPTER_STATUS_TEXT\b/);
    expect(delivery).toContain('storyChapterStatusLabel');
  });

  it('作者面向的常见内部枚举统一经由 lib/authorLabels.ts 翻译', () => {
    const labels = readFileSync(join(SRC, 'lib', 'authorLabels.ts'), 'utf8');
    for (const key of ['close_third', 'action_short', 'strict', 'preference', 'workflow', 'lesson', 'constraint', 'summary']) {
      expect(labels).toContain(key);
    }
    for (const rel of [
      'features/story/MemoryPanel.tsx',
      'features/blueprint/BlueprintContentView.tsx',
      'features/blueprint/ChapterWorkflowPanel.tsx',
      'features/agent/plan/PlanPanel.tsx',
    ]) {
      expect(readFileSync(join(SRC, rel), 'utf8')).toContain('authorLabels');
    }
  });
});
