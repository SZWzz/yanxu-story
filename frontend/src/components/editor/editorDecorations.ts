import { syntaxTree } from '@codemirror/language';
import { Decoration, ViewPlugin, type DecorationSet, type EditorView, type ViewUpdate } from '@codemirror/view';

/**
 * 行级装饰：标题层级、正文段（首行缩进用）、以及"哪一行是标题"这个事实的单一来源。
 *
 * 为什么要装饰而不是只用 `HighlightStyle`：字号不变的规范下，标题与正文的差别只剩
 * **字重和上间距**，而间距是行级属性（`HighlightStyle` 只能改文字）。更实际的一点：
 * 作者看稿时要能一眼分出 H1/H2，`#` 和 `##` 现在都是 16px 粗体，读起来像源码。
 */

const HEADING_CLASS: Record<number, string> = {
  1: 'cm-heading-line cm-heading-1',
  2: 'cm-heading-line cm-heading-2',
  3: 'cm-heading-line cm-heading-3',
  4: 'cm-heading-line cm-heading-4',
  5: 'cm-heading-line cm-heading-5',
  6: 'cm-heading-line cm-heading-6',
};

/** 这些行不是"正文段"：标题、列表、引用、代码围栏都不该吃首行缩进。 */
const NON_PROSE_LINE = /^\s*(?:#{1,6}\s|[-*+]\s|\d+[.)]\s|>|```|~~~|\|)/;

export interface HeadingLine {
  /** 1–6。 */
  level: number;
  /** 标题文字（去掉 `#` 与首尾空白）。 */
  text: string;
  /** 这一行在文档里的起点（字符偏移），跳转用。 */
  from: number;
  /** 文档行号（0 起）。 */
  line: number;
}

function headingLevelOf(name: string): number {
  if (!name.startsWith('ATXHeading')) return 0;
  const level = Number(name.slice('ATXHeading'.length));
  return Number.isInteger(level) && level >= 1 && level <= 6 ? level : 0;
}

/** 解析整篇的标题，给大纲面板用。代码块里的 `#` 不算标题。 */
export function parseHeadings(doc: { lines: number; line: (line: number) => { from: number; text: string } }): HeadingLine[] {
  const headings: HeadingLine[] = [];
  let inFence = false;
  for (let line = 0; line < doc.lines; line += 1) {
    const current = doc.line(line);
    const text = current.text;
    if (/^\s*(?:```|~~~)/.test(text)) {
      inFence = !inFence;
      continue;
    }
    if (inFence) continue;
    const match = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(text);
    if (!match) continue;
    headings.push({
      level: match[1].length,
      text: match[2].trim(),
      from: current.from,
      line,
    });
  }
  return headings;
}

/** 从纯文本解析标题（大纲面板没有 EditorState，用这个适配一下）。 */
export function parseHeadingsFromText(text: string): HeadingLine[] {
  const lines = (text ?? '').split('\n');
  let offset = 0;
  const starts = lines.map((line) => {
    const start = offset;
    offset += line.length + 1;
    return start;
  });
  return parseHeadings({
    lines: lines.length,
    line: (index) => ({ from: starts[index] ?? 0, text: lines[index] ?? '' }),
  });
}

/** 光标在 offset 处时，它属于哪一条标题（大纲高亮用）。 */
export function activeHeadingIndex(headings: HeadingLine[], offset: number): number {
  let index = -1;
  for (let position = 0; position < headings.length; position += 1) {
    if (headings[position].from <= offset) index = position;
    else break;
  }
  return index;
}

function collectDecorations(view: EditorView): { from: number; to: number; value: Decoration }[] {
  const state = view.state;
  const ranges: { from: number; to: number; value: Decoration }[] = [];
  const headingLines = new Set<number>();
  for (const { from, to } of view.visibleRanges) {
    syntaxTree(state).iterate({
      from,
      to,
      enter: (node) => {
        const level = headingLevelOf(node.name);
        if (!level) return;
        const line = state.doc.lineAt(node.from);
        if (headingLines.has(line.from)) return;
        headingLines.add(line.from);
        ranges.push({ from: line.from, to: line.from, value: Decoration.line({ class: HEADING_CLASS[level] }) });
      },
    });
  }
  const proseLine = Decoration.line({ class: 'cm-prose-line' });
  for (const { from, to } of view.visibleRanges) {
    let line = state.doc.lineAt(from);
    for (;;) {
      if (!headingLines.has(line.from) && line.text.trim() !== '' && !NON_PROSE_LINE.test(line.text)) {
        ranges.push({ from: line.from, to: line.from, value: proseLine });
      }
      if (line.to >= state.doc.length || line.to >= to) break;
      line = state.doc.lineAt(line.to + 1);
    }
  }
  ranges.sort((left, right) => left.from - right.from || left.to - right.to);
  return ranges;
}

const headingPlugin = ViewPlugin.fromClass(class {
  decorations: DecorationSet;

  constructor(view: EditorView) {
    this.decorations = Decoration.set(collectDecorations(view), true);
  }

  update(update: ViewUpdate) {
    if (update.docChanged || update.viewportChanged || update.selectionSet) {
      this.decorations = Decoration.set(collectDecorations(update.view), true);
    }
  }
}, {
  decorations: (value) => value.decorations,
});

export const headingDecorations = headingPlugin;
