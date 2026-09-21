import { describe, expect, it } from 'vitest';

import { applyUnavailable, lineDiff, mergeRows } from './diff';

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
