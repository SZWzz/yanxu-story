import { readFileSync, readdirSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * 展开/收起按钮必须成对给出 `aria-controls`（PRODUCT.md 的无障碍要求）。
 *
 * 为什么要在意：`aria-expanded` 只说"我展开了"，读屏用户不知道**展开了什么**。
 * 2026-11-22 审计数到 50 处 `aria-expanded`、只有 27 处 `aria-controls` ——
 * 技术诊断、读取全文、章节面板这些都在缺的那一半里。
 *
 * 这条守卫只钉**已经修好的那几处**（具名清单），不是"全库必须成对"：
 * 菜单类触发器（`aria-haspopup`）由 React Aria 自己管 id，不该被这条误伤。
 */

const SRC = join(process.cwd(), 'src');

interface Pair {
  what: string;
  file: string;
  /** 触发按钮上必须出现的属性 */
  trigger: string;
  /** 被展开内容上必须出现的 id 绑定 */
  target: string;
}

const PAIRS: Pair[] = [
  {
    what: '技术诊断',
    file: 'features/agent/Timeline.tsx',
    trigger: 'aria-controls={diagnosticsId}',
    target: 'id={diagnosticsId}',
  },
  {
    what: '审批参数完整正文',
    file: 'features/agent/timeline/argLine.tsx',
    trigger: 'aria-controls={bodyId}',
    target: 'id={bodyId}',
  },
  {
    what: '审批完整预览',
    file: 'features/agent/timeline/ApprovalCard.tsx',
    trigger: 'aria-controls={previewId}',
    target: 'id={previewId}',
  },
  {
    what: '子任务读取全文',
    file: 'features/agent/ChildRuns.tsx',
    trigger: 'aria-controls={fullTextId}',
    target: 'id={fullTextId}',
  },
  {
    what: '子任务列表',
    file: 'features/agent/ChildRuns.tsx',
    trigger: 'aria-controls={listId}',
    target: 'id={listId}',
  },
  {
    what: '本章任务面板',
    file: 'features/agent/ChapterTaskPanel.tsx',
    trigger: 'aria-controls="chapter-task-panel"',
    target: 'id="chapter-task-panel"',
  },
];

describe('展开按钮的 aria-controls', () => {
  for (const pair of PAIRS) {
    it(`${pair.what}：触发器与被展开内容成对`, () => {
      const source = readFileSync(join(SRC, pair.file), 'utf8');
      expect(source, `${pair.file} 里找不到 ${pair.trigger}`).toContain(pair.trigger);
      expect(source, `${pair.file} 里找不到 ${pair.target}`).toContain(pair.target);
    });
  }

  it('每个 aria-controls 指向的 id 在同一个文件里真的存在', () => {
    const files = readdirSync(join(SRC, 'features', 'agent'))
      .filter((name) => name.endsWith('.tsx'))
      .map((name) => join(SRC, 'features', 'agent', name));
    const missing: string[] = [];
    for (const file of files) {
      const source = readFileSync(file, 'utf8');
      // 只查**字面量** id（`aria-controls="foo"`）。变量形式（`aria-controls={id}`）
      // 由上面那条具名清单负责 —— 用正则去猜变量名会把 `helpOpen` 这种状态名当成 id。
      for (const match of source.matchAll(/aria-controls="([a-z][\w-]*)"/g)) {
        const id = match[1];
        if (!source.includes(`id="${id}"`)) {
          missing.push(`${relative(SRC, file)}: aria-controls="${id}" 找不到对应 id`);
        }
      }
    }
    expect(missing).toEqual([]);
  });
});
