import { describe, expect, it } from 'vitest';

import { presentEvidence, presentEvidenceList } from './evidencePresentation';

describe('timeline evidence presentation', () => {
  it('keeps source, locator and quote without treating opaque ids as paths', () => {
    expect(presentEvidence({ source: 'chapter:3', locator: '第2段', quote: '灯光熄灭' })).toEqual({
      source: 'chapter:3', locator: '第2段', quote: '灯光熄灭',
      display: 'chapter:3 · 第2段 · 灯光熄灭', openPath: null,
    });
  });

  it('offers only path-like sources to the existing open-source callback', () => {
    const rows = presentEvidenceList([
      { source: 'chapters/chapter-3.md', locator: '第2段', quote: '灯光熄灭' },
      { source: 'author', locator: '', quote: '' },
      null,
    ]);
    expect(rows).toHaveLength(2);
    expect(rows[0].openPath).toBe('chapters/chapter-3.md');
    expect(rows[1].display).toBe('author');
    expect(rows[1].openPath).toBeNull();
  });
});
