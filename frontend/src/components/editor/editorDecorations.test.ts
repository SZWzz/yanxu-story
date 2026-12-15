import { describe, expect, it } from 'vitest';

import { activeHeadingIndex, parseHeadings } from './editorDecorations';

function docOf(text: string) {
  const lines = text.split('\n');
  let from = 0;
  const offsets = lines.map((line) => {
    const start = from;
    from += line.length + 1;
    return start;
  });
  return {
    doc: {
      lines: lines.length,
      line: (index: number) => ({ from: offsets[index], text: lines[index] }),
    },
    offsets,
  };
}

describe('文档大纲', () => {
  it('按 # 的层数解析，跳过代码块里的井号', () => {
    const text = [
      '# 第一章 入铺五年',
      '',
      '正文。',
      '## 一、井边的账',
      '```',
      '# 这不是标题',
      '```',
      '### 更细一层',
    ].join('\n');
    const { doc } = docOf(text);

    const headings = parseHeadings(doc);

    expect(headings.map((row) => [row.level, row.text])).toEqual([
      [1, '第一章 入铺五年'],
      [2, '一、井边的账'],
      [3, '更细一层'],
    ]);
  });

  it('跳转用的偏移指向这一行的开头', () => {
    const { doc, offsets } = docOf('# 一\n正文\n## 二');
    const headings = parseHeadings(doc);

    expect(headings[0].from).toBe(offsets[0]);
    expect(headings[1].from).toBe(offsets[2]);
  });

  it('光标在标题之间时，高亮它所属的那一条', () => {
    const { doc, offsets } = docOf('# 一\n正文\n## 二\n正文');
    const headings = parseHeadings(doc);

    expect(activeHeadingIndex(headings, offsets[1])).toBe(0);
    expect(activeHeadingIndex(headings, offsets[3])).toBe(1);
    expect(activeHeadingIndex(headings, 0)).toBe(0);
  });

  it('没有标题时不出大纲', () => {
    const { doc } = docOf('只有正文，没有标题。');
    expect(parseHeadings(doc)).toEqual([]);
  });
});
