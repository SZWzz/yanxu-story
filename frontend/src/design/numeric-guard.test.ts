import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * 等宽数字守卫（设计规范 `docs/design/storyide-ui-spec.md` §4）。
 *
 * 为什么要在意：读数（时间、字数、次数、版本号、计数、序号、章节号、字节数）
 * 如果走比例字体，**多行之间对不齐** —— 列表纵向扫读立刻变慢，而且这种"差点意思"
 * 没人会想到是字体宽度问题。规范因此要求读数走等宽（`font-mono`）；
 * 若某处必须留在无衬线字体里，就给 `numeric`（`font-variant-numeric: tabular-nums`）。
 *
 * 这条守卫钉的是**具名读数**，不是"所有数字"：具名才有可复核的对象。
 * 新增读数时在下面表里加一行。
 */

const SRC = join(process.cwd(), 'src');

interface Readout {
  /** 人读的名字，失败时报出来 */
  what: string;
  file: string;
  /** 在文件里定位这个读数的那段源码（要有唯一性） */
  anchor: string;
}

const READOUTS: Readout[] = [
  {
    what: '当前对话面板 · 对话计数',
    file: 'components/ui/ConversationPanel.tsx',
    anchor: 'data-testid="conversation-count"',
  },
  {
    what: '当前对话面板 · 主执笔与自定义智能体的任务时间和状态',
    file: 'components/ui/ConversationPanel.tsx',
    anchor: 'data-testid="sidebar-task-meta"',
  },
  {
    what: '轨道 · 对话计数',
    file: 'components/ui/SidebarNav.tsx',
    anchor: 'data-testid="conversation-count"',
  },
  {
    what: '轨道 · 任务时间与状态（第二行）',
    file: 'components/ui/SidebarNav.tsx',
    // 这一格前面有兄弟元素（状态圆点与词），用属性锚点才不会落到兄弟身上。
    anchor: 'data-testid="sidebar-task-meta"',
  },
  {
    what: '文稿栏 · 状态行（已保存 / 词 / 字 / 选中）',
    file: 'shell/DocumentDock.tsx',
    anchor: '<span>{savePhaseText(active.dirty, saveState)}</span>',
  },
  {
    what: '故事资料 · 分组计数',
    file: 'features/story/material-library/MaterialLibrary.tsx',
    anchor: '{group.rows.length}',
  },
  {
    what: '图谱 · 节点数 / 边数',
    file: 'features/graph/StoryGraphWorkspace.tsx',
    anchor: 'data-testid="graph-summary"',
  },
  {
    what: '交付 · 产物大小',
    file: 'features/delivery/DeliveryHistoryRow.tsx',
    anchor: '{byteSizeLabel(artifact.byteSize)}',
  },
  {
    what: '交付 · 产物时间',
    file: 'features/delivery/DeliveryHistoryRow.tsx',
    anchor: '{timestamp}',
  },
  {
    what: '对话 · 尝试与用量',
    file: 'features/agent/Timeline.tsx',
    anchor: 'data-testid="turn-usage"',
  },
];

/**
 * 取 anchor 所在那个开标签的 className。
 * `className` 可能在 anchor 之前（`<p className=… role="status">`）也可能之后
 * （`<span data-testid=… className=…>`），所以窗口取**整个标签**（anchor 前最近的 `<` → 其后第一个 `>`）；
 * 若该标签自己没 className，就往上一层标签走（读数常在子 span 里，样式在父元素上）。
 */
function classNear(source: string, anchor: string): string | null {
  const at = source.indexOf(anchor);
  if (at < 0) return null;
  let tagStart = source.lastIndexOf('<', at);
  for (let level = 0; level < 4 && tagStart >= 0; level += 1) {
    // anchor 可能在标签的**属性**里（`data-testid=… className=…`），也可能在**元素内容**里
    // （`<span className=…>{读数}</span>`）—— 两种都是「这个元素负责显示它」，
    // 所以不限制 `>` 在 anchor 之后：取 anchor 之前最近的 `<` 到其后第一个 `>` 就是那个标签。
    const tagEnd = source.indexOf('>', tagStart);
    const className = source.slice(tagStart, tagEnd).match(/className="([^"]*)"/)?.[1];
    if (className) return className;
    tagStart = source.lastIndexOf('<', tagStart - 1);
  }
  return null;
}

describe('读数一律等宽', () => {
  for (const { what, file, anchor } of READOUTS) {
    it(`${what} 带 font-mono 或 numeric`, () => {
      const source = readFileSync(join(SRC, file), 'utf8');
      const className = classNear(source, anchor);
      expect(className, `${file} 里找不到锚点 ${anchor}（读数挪走了？那就更新本表）`).not.toBeNull();
      const monospaced =
        /(^|\s)font-mono(\s|$)/.test(className!) || /(^|\s)numeric(\s|$)/.test(className!);
      expect(monospaced, `${what} 的类名是 "${className}" —— 读数必须 font-mono 或 numeric`).toBe(
        true,
      );
    });
  }
});
