import { describe, expect, it } from 'vitest';
import { outlineBlocks, moveOutline, mergeOutline, splitOutline, groupByThread, outlinePassage, markOutline } from './outlineText';

describe('大纲原文', () => {
  it('先记一句、粘贴章名和 Markdown、夹进灵感均无需先建章', () => {
    const text = '  她又坐了回去。\n\n第一卷 归乡\n第一章 晚饭\n谁都没提过去。 #父女 #旧事\n### 添饭\n要不要点破？\n\n> 给明天的信 #旧事';
    const blocks = outlineBlocks(text);
    expect(blocks.map(b => b.kind)).toEqual(['note', 'volume', 'chapter', 'scene', 'idea']);
    for (const b of blocks) expect(text.slice(b.start, b.end)).toEqual(b.raw);
    expect(outlinePassage(text, blocks, 2)).toBe('第一章 晚饭\n谁都没提过去。 #父女 #旧事\n### 添饭\n要不要点破？');
    expect(groupByThread(blocks).get('旧事')?.map(b => b.kind)).toEqual(['chapter', 'idea']);
    expect(groupByThread(blocks).get('父女')?.[0]).toBe(blocks[2]);
    expect(outlineBlocks('')).toEqual([]);
  });

  it('移动章节时带着其下所有场景，撤回来时保留原句与空行', () => {
    const text = '# 一卷\n\n## 甲\n甲的内容\n### 甲一\n甲一内容\n\n## 乙\n乙的内容\n\n> 未定';
    const moved = moveOutline(text, 1, 3);
    expect(moved).toBe('# 一卷\n\n## 乙\n乙的内容\n\n## 甲\n甲的内容\n### 甲一\n甲一内容\n\n> 未定');
    expect(moveOutline(moved, 2, 1)).toBe(text);
    expect(moveOutline(text, 1, 2)).toBe(text);
    expect(moveOutline('一\n\n二\n\n三', 0, 2)).toBe('二\n\n三\n\n一');
    expect(moveOutline(text, -1, 6)).toBe(text);
  });

  it('按光标拆分或合并，不丢字、不把标签当标题、不拆开 emoji', () => {
    expect(splitOutline('晚饭之后', 2)).toBe('晚饭\n\n之后');
    expect(splitOutline('雨🌧夜', 2)).toBe('雨🌧夜');
    expect(mergeOutline('晚饭\n\n之后', 1)).toBe('晚饭\n之后');
    expect(mergeOutline('## 晚饭\n### 回家\n门半掩。', 1)).toBe('## 晚饭\n回家\n门半掩。');
    expect(outlineBlocks('信 #往事 #往事')[0].tags).toEqual(['往事']);
    expect(outlineBlocks('第一个冬天\n那年他不在。')[0].kind).toBe('note');
  });

  it('移动限于同级，章与卷带走子项，不把第一场移到章外或最后一场并到下一章', () => {
    const text = '# 卷\n## 甲\n### 起\n### 转\n## 乙\n### 尾\n# 续';
    for (const [from, to] of [[2, 1], [3, 4], [3, 5], [1, 5], [4, 6], [1, 0]]) {
      expect(moveOutline(text, from, to)).toBe(text);
    }
    expect(moveOutline(text, 1, 4)).toBe('# 卷\n## 乙\n### 尾\n## 甲\n### 起\n### 转\n# 续');
    expect(moveOutline(text, 3, 2)).toBe('# 卷\n## 甲\n### 转\n### 起\n## 乙\n### 尾\n# 续');
  });

  it('夹在两场之间的灵感不会切断整章，最后一条独立灵感仍可移动', () => {
    const text = '## 甲\n### 起\n> 想法\n### 转\n## 乙\n> 未定';
    const blocks = outlineBlocks(text);
    expect(outlinePassage(text, blocks, 0)).toBe('## 甲\n### 起\n> 想法\n### 转');
    expect(outlinePassage(text, blocks, 4)).toBe('## 乙');
    expect(moveOutline(text, 0, 4)).toBe('## 乙\n## 甲\n### 起\n> 想法\n### 转\n> 未定');
    expect(moveOutline(text, 4, 5)).toBe('## 甲\n### 起\n> 想法\n### 转\n> 未定\n## 乙');
  });

  it('合并空标题后保留正文，回车换行、缩进和原有文字都能保留', () => {
    expect(mergeOutline('甲\n\n### \n乙', 1)).toBe('甲\n乙');
    expect(mergeOutline('甲\r\n\r\n  >  乙', 1)).toBe('甲\r\n   乙');
    expect(mergeOutline('甲\n\n## 第一章 月色', 1)).toBe('甲　第一章 月色');
    expect(splitOutline('甲\r\n乙丙', 4)).toBe('甲\r\n乙\r\n\r\n丙');
    expect(splitOutline('甲\n乙', 2)).toBe('甲\n\n乙');
    expect(splitOutline('### 夜色', 1)).toBe('### 夜色');
  });

  it('在章名开头或句中点故事线标记时，写在行末，不会改成场景或把原句后半截当成标签', () => {
    const text = '## 暮色\r\n她还在等。';
    for (const pos of [0, 1, 4]) {
      const next = markOutline(text, pos, pos, '#');
      expect(next).toEqual({ text: '## 暮色 #\r\n她还在等。', start: 7, end: 7 });
    }
    expect(markOutline(text, 8, 9, '#').text).toBe(text + ' #');
  });
});
