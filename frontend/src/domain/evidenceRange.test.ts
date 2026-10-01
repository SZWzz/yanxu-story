import { describe, expect, it } from 'vitest';

import { codePointOffsetToUtf16, evidenceMatchesSourceRevision, locateEvidenceRange } from './evidenceRange';

describe('review evidence offsets', () => {
  it('converts server code-point offsets before supplementary-plane characters', () => {
    const text = '🙂她拆开密信内容';
    const range = locateEvidenceRange(text, { start: 4, end: 8, quote: '密信内容' });

    expect(range).toEqual({ start: 5, end: 9 });
    expect(text.slice(range!.start, range!.end)).toBe('密信内容');
    expect(codePointOffsetToUtf16(text, 2)).toBe(3);
  });

  it('refuses to locate a quote when its source text no longer matches', () => {
    expect(locateEvidenceRange('她拆开旧信', { start: 3, end: 7, quote: '密信内容' })).toBeNull();
    expect(codePointOffsetToUtf16('短文', 4)).toBeNull();
  });
});

describe('review evidence revision', () => {
  const evidence = { start: 3, end: 7, quote: '密信内容', expectedFingerprint: 'body-v1' };

  it('requires the read file and clean editor draft to match the reviewed revision', () => {
    expect(evidenceMatchesSourceRevision(evidence, 'body-v1', { baseFingerprint: 'body-v1', dirty: false })).toBe(true);
    expect(evidenceMatchesSourceRevision(evidence, 'body-v2', { baseFingerprint: 'body-v2', dirty: false })).toBe(false);
    expect(evidenceMatchesSourceRevision(evidence, 'body-v1', { baseFingerprint: 'body-v1', dirty: true })).toBe(false);
    expect(evidenceMatchesSourceRevision(evidence, 'body-v1', { baseFingerprint: 'body-v2', dirty: false })).toBe(false);
  });

  it('keeps generic path-opening selections compatible when no revision is attached', () => {
    expect(evidenceMatchesSourceRevision({ start: 0, end: 1, quote: 'x' }, 'body-v2', undefined)).toBe(true);
  });

  it('rejects an explicitly attached but empty source fingerprint', () => {
    expect(evidenceMatchesSourceRevision(
      { start: 0, end: 1, quote: 'x', expectedFingerprint: '' },
      'body-v2',
      { baseFingerprint: 'body-v2', dirty: false },
    )).toBe(false);
  });
});
