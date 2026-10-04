import { describe, expect, it } from 'vitest';

import { chapterFileStem, chapterNotePath, chapterTitleFromInput, newOperationId } from './chapterPreparation';

describe('chapter preparation rules', () => {
  it('normalizes a title and falls back instead of producing an empty name', () => {
    expect(chapterTitleFromInput('  灯塔   初见  ')).toBe('灯塔 初见');
    expect(chapterTitleFromInput('')).toBe('未命名章节');
    expect(chapterTitleFromInput('   ')).toBe('未命名章节');
    expect(chapterTitleFromInput('x'.repeat(400)).length).toBe(120);
  });

  it('strips path separators and unsafe characters from the file stem', () => {
    expect(chapterFileStem('第一章/序章')).toBe('第一章序章');
    expect(chapterFileStem('a\\b:c*d?e"f<g>h|i')).toBe('abcdefghi');
    expect(chapterFileStem('../逃逸')).toBe('逃逸');
    expect(chapterFileStem('...')).toBe('未命名章节');
    expect(chapterFileStem('   ')).toBe('未命名章节');
  });

  it('never lets two chapters claim the same Markdown path', () => {
    expect(chapterNotePath('灯塔初见', [])).toBe('章节/灯塔初见.md');
    expect(chapterNotePath('灯塔初见', ['章节/灯塔初见.md'])).toBe('章节/灯塔初见-2.md');
    expect(chapterNotePath('灯塔初见', ['章节/灯塔初见.md', '章节/灯塔初见-2.md']))
      .toBe('章节/灯塔初见-3.md');
    // 反斜杠路径也要认成同一个（旧数据可能是 Windows 写法）。
    expect(chapterNotePath('灯塔初见', ['章节\\灯塔初见.md'])).toBe('章节/灯塔初见-2.md');
  });

  it('always produces a project-relative path inside the chapter folder', () => {
    const path = chapterNotePath('../../etc/passwd', []);
    expect(path.startsWith('章节/')).toBe(true);
    expect(path).not.toContain('..');
    expect(path.endsWith('.md')).toBe(true);
  });

  it('mints an operation id for the creation request', () => {
    expect(newOperationId().length).toBeGreaterThan(12);
    expect(newOperationId()).not.toBe(newOperationId());
  });
});
