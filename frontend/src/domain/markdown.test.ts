import { describe, expect, it } from 'vitest';

import { nextListLine, textStats } from './markdown';

describe('nextListLine', () => {
  it('continues a bullet with the same marker and indent', () => {
    expect(nextListLine('- 第一章草稿')).toEqual({ insert: '\n- ', trim: 0 });
    expect(nextListLine('  * 缩进两格')).toEqual({ insert: '\n  * ', trim: 0 });
    expect(nextListLine('\t+ 制表符缩进')).toEqual({ insert: '\n\t+ ', trim: 0 });
  });

  it('increments an ordered marker and keeps its delimiter', () => {
    expect(nextListLine('1. 第一步')).toEqual({ insert: '\n2. ', trim: 0 });
    expect(nextListLine('9. 第九步')).toEqual({ insert: '\n10. ', trim: 0 });
    expect(nextListLine('  3) 括号式序号')).toEqual({ insert: '\n  4) ', trim: 0 });
  });

  it('keeps a task item unchecked on the next line, even after a done one', () => {
    expect(nextListLine('- [ ] 待办')).toEqual({ insert: '\n- [ ] ', trim: 0 });
    expect(nextListLine('- [x] 已完成')).toEqual({ insert: '\n- [ ] ', trim: 0 });
    expect(nextListLine('- [X] 大写完成')).toEqual({ insert: '\n- [ ] ', trim: 0 });
  });

  it('carries a blockquote prefix through', () => {
    expect(nextListLine('> - 引用里的列表')).toEqual({ insert: '\n> - ', trim: 0 });
  });

  it('ends the list instead of adding an empty item, and keeps the indent', () => {
    // The marker is deleted and the caret stays on the line: one more Enter leaves.
    expect(nextListLine('- ')).toEqual({ insert: '', trim: 2 });
    expect(nextListLine('    1. ')).toEqual({ insert: '', trim: 3 });
    expect(nextListLine('- [ ]')).toEqual({ insert: '', trim: 5 });
    expect(nextListLine('  -   ')).toEqual({ insert: '', trim: 4 });
  });

  it('continues an item whose body is only punctuation', () => {
    expect(nextListLine('- …')).toEqual({ insert: '\n- ', trim: 0 });
    expect(nextListLine('  - 只有空格之后还有内容')).toEqual({ insert: '\n  - ', trim: 0 });
  });

  it('leaves ordinary prose alone so Enter keeps its default behaviour', () => {
    expect(nextListLine('一段正文')).toBeNull();
    expect(nextListLine('# 标题')).toBeNull();
    expect(nextListLine('| 表格 | 行 |')).toBeNull();
    expect(nextListLine('-没有空格不是列表项')).toBeNull();
    expect(nextListLine('2.5 倍速播放')).toBeNull();
    expect(nextListLine('')).toBeNull();
    expect(nextListLine('   ')).toBeNull();
  });
});

describe('textStats', () => {
  it('counts non-space code points and treats CJK characters as words', () => {
    // 她的 + story + 与 + chapter = 15 typed characters; 2 CJK + 2 latin runs = 5 words.
    expect(textStats('她的 story 与 chapter')).toEqual({ characters: 15, words: 5 });
  });

  it('counts nothing for an empty document', () => {
    expect(textStats('')).toEqual({ characters: 0, words: 0 });
  });

  it('counts code points, not UTF-16 units', () => {
    // 𐍀 is one character and one word even though it is a surrogate pair.
    expect(textStats('𐍀')).toEqual({ characters: 1, words: 1 });
  });

  it('treats punctuation as a separator, never as a word', () => {
    expect(textStats('第一章（上）第二章')).toEqual({ characters: 9, words: 7 });
    expect(textStats('one, two; three')).toEqual({ characters: 13, words: 3 });
  });

  it('ignores markdown syntax markers so prose count stays accurate', () => {
    expect(textStats('- 列表项')).toEqual({ characters: 4, words: 3 });
    expect(textStats('**加粗**')).toEqual({ characters: 2, words: 2 });
    expect(textStats('# 标题\n\n> 引用 `代码` ~~删除~~ *斜体* _强调_')).toEqual({ characters: 12, words: 12 });
  });

  it('strips YAML frontmatter, HTML sync comments, and markdown link URLs before counting', () => {
    const doc = [
      '---',
      'title: 测试章节',
      'tags: [a, b]',
      '---',
      '<!-- storyide:chapter id="ch_1" rev="3" -->',
      '她走到[渡口](https://example.com/very/long/path)停下来。',
    ].join('\n');
    expect(textStats(doc)).toEqual({ characters: 9, words: 8 });
  });
});
