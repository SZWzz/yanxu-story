import { describe, expect, it } from 'vitest';

import { applyUnavailable, composeParagraphSelection, lineDiff, mergeRows, paragraphDiff } from './diff';

describe('line diff', () => {
  it('marks the untouched lines and the two changed ones', () => {
    const diff = lineDiff('第一行\n第二行\n第三行', '第一行\n第二行改了\n第三行');
    expect(diff.stats).toEqual({ added: 1, removed: 1 });
    expect(diff.rows.map((row) => [row.kind, row.text])).toEqual([
      ['same', '第一行'],
      ['del', '第二行'],
      ['add', '第二行改了'],
      ['same', '第三行'],
    ]);
  });

  it('collapses a long untouched body into one row instead of thousands', () => {
    const before = Array.from({ length: 300 }, (_, index) => `行 ${index}`).join('\n');
    const diff = lineDiff(before, `${before}\n补一行`);
    expect(diff.coarse).toBe(false);
    expect(diff.rows.filter((row) => row.kind === 'same')).toHaveLength(1);
    expect(diff.rows[0].count).toBe(300);
    expect(diff.stats).toEqual({ added: 1, removed: 0 });
  });

  it('treats an empty side as a whole-document change', () => {
    expect(lineDiff('', '新写的一行').stats).toEqual({ added: 1, removed: 0 });
    expect(lineDiff('原有内容', '').stats).toEqual({ added: 0, removed: 1 });
    // 空文档不是「没有变化」：那会让 UI 把整篇新增显示成空白。
    expect(lineDiff('', '').stats).toEqual({ added: 0, removed: 0 });
  });

  it('keeps insertion order stable for equal-length edits', () => {
    const diff = lineDiff('a\nb\nc', 'a\nX\nc');
    expect(diff.rows.map((row) => row.kind)).toEqual(['same', 'del', 'add', 'same']);
  });

  it('refuses to diff something huge and says so instead of hanging', () => {
    const lines = Array.from({ length: 2_500 }, (_, index) => `行 ${index}`);
    const before = lines.join('\n');
    // 反转后既没有公共前缀也没有公共后缀，逐行比对会退化成一百万级的二维表。
    const after = [...lines].reverse().join('\n');
    const diff = lineDiff(before, after);
    // 超规模时不静默截断：明确标为 coarse，UI 只能显示「整篇替换」而不能假装逐行核对过。
    expect(diff.coarse).toBe(true);
    expect(diff.rows).toEqual([]);
    expect(applyUnavailable(diff)).toBe('这份成果与目标差异过大，只显示摘要。');
  });

  it('groups consecutive same-kind rows so a long run collapses', () => {
    const rows = [
      { kind: 'same' as const, text: 'a' },
      { kind: 'same' as const, text: 'b' },
      { kind: 'add' as const, text: 'c' },
    ];
    expect(mergeRows(rows)).toEqual([
      { kind: 'same', texts: ['a', 'b'] },
      { kind: 'add', texts: ['c'] },
    ]);
  });
});

describe('paragraph review diff', () => {
  it('keeps untouched Markdown bytes and composes one accepted paragraph change exactly', () => {
    const before = '# 章节  \n\n原段落。\n\n末尾  \n';
    const draft = '# 章节  \n\n修订段落。\n\n末尾  \n';
    const diff = paragraphDiff(before, draft);

    expect(diff.coarse).toBe(false);
    expect(diff.changes).toHaveLength(1);
    expect(composeParagraphSelection(diff, new Set())).toBe(before);
    expect(composeParagraphSelection(diff, new Set([diff.changes[0].id]))).toBe(draft);
  });

  it('treats a paragraph split or merge as one atomic author choice', () => {
    const split = paragraphDiff('前言\n\n完整的一段。\n\n结尾', '前言\n\n第一段。\n\n第二段。\n\n结尾');
    const merge = paragraphDiff('前言\n\n第一段。\n\n第二段。\n\n结尾', '前言\n\n合并后的段落。\n\n结尾');

    expect(split.changes).toHaveLength(1);
    expect(split.changes[0].kind).toBe('split');
    expect(merge.changes).toHaveLength(1);
    expect(merge.changes[0].kind).toBe('merge');
    expect(composeParagraphSelection(split, new Set([split.changes[0].id]))).toBe('前言\n\n第一段。\n\n第二段。\n\n结尾');
    expect(composeParagraphSelection(merge, new Set())).toBe('前言\n\n第一段。\n\n第二段。\n\n结尾');
  });

  it('pairs only a unique moved paragraph and leaves repeated text as ordinary changes', () => {
    const moved = paragraphDiff('甲\n\n乙\n\n丙\n\n丁', '甲\n\n丙\n\n丁\n\n乙');
    const repeated = paragraphDiff('甲\n\n重复\n\n重复\n\n尾', '甲\n\n重复\n\n尾\n\n重复');
    const move = moved.changes.find((change) => change.kind === 'move');

    expect(move).toBeDefined();
    expect(composeParagraphSelection(moved, new Set([move!.id]))).toBe('甲\n\n丙\n\n丁\n\n乙');
    expect(composeParagraphSelection(moved, new Set())).toBe('甲\n\n乙\n\n丙\n\n丁');
    expect(repeated.changes.some((change) => change.kind === 'move')).toBe(false);
  });

  it('lets the author accept adjacent paragraph changes independently and keeps empty and CJK bodies exact', () => {
    const before = '甲\n\n旧乙\n\n旧丙\n\n尾';
    const draft = '甲\n\n新乙\n\n新丙\n\n尾';
    const diff = paragraphDiff(before, draft);
    const empty = paragraphDiff('', '新写的一段。');
    const longBefore = '旧'.repeat(40_000);
    const longDraft = '新'.repeat(40_000);
    const long = paragraphDiff(longBefore, longDraft);

    expect(diff.changes).toHaveLength(2);
    expect(composeParagraphSelection(diff, new Set([diff.changes[0].id])))
      .toBe('甲\n\n新乙\n\n旧丙\n\n尾');
    expect(empty.changes[0].kind).toBe('insert');
    expect(composeParagraphSelection(empty, new Set())).toBe('');
    expect(composeParagraphSelection(empty, new Set([empty.changes[0].id]))).toBe('新写的一段。');
    expect(long.coarse).toBe(false);
    expect(composeParagraphSelection(long, new Set([long.changes[0].id]))).toBe(longDraft);
  });

  it('keeps blank lines inside fenced Markdown code as part of one block', () => {
    const before = '前言\n\n```md\n第一行\n\n第二行\n```\n\n结尾';
    const draft = '前言\n\n```md\n第一行\n\n改过的第二行\n```\n\n结尾';
    const diff = paragraphDiff(before, draft);

    expect(diff.changes).toHaveLength(1);
    expect(diff.changes[0].originalText).toContain('第一行\n\n第二行');
    expect(composeParagraphSelection(diff, new Set([diff.changes[0].id]))).toBe(draft);
  });

  it('does not treat a fence marker with a suffix as a closing fence', () => {
    const before = '前言\n\n```md\n第一行\n```not-close\n\n第二行\n```\n\n结尾';
    const draft = '前言\n\n```md\n第一行\n```not-close\n\n改过的第二行\n```\n\n结尾';
    const diff = paragraphDiff(before, draft);

    expect(diff.changes).toHaveLength(1);
    expect(diff.changes[0].originalText).toContain('```not-close\n\n第二行');
    expect(composeParagraphSelection(diff, new Set([diff.changes[0].id]))).toBe(draft);
  });

  it('reports an explicit coarse result beyond the comparison work cap', () => {
    const before = Array.from({ length: 2_100 }, (_, index) => `原段 ${index}`).join('\n\n');
    const draft = [...before.split('\n\n')].reverse().join('\n\n');
    const diff = paragraphDiff(before, draft);

    expect(diff.coarse).toBe(true);
    expect(diff.changes).toEqual([]);
    expect(composeParagraphSelection(diff, new Set())).toBe(before);
  });
});
