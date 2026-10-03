import { describe, expect, it } from 'vitest';

import { planServerEdits, type PromotionReceipt } from './markerInsertions';

/**
 * Plan B Task 5 的纯逻辑：回执校验、行号→ChangeSet、行契约与去重。
 *
 * 这一层不问网络、不碰 store：它只回答"这份回执能不能安全地套到这份正文本地上"。
 */

const SOURCE = '# 人物设定\n\n## 人物\n\n### 甲\n- 类型：character\n\n### 乙\n- 类型：character\n';

function receipt(edits: PromotionReceipt['edits'], overrides: Partial<PromotionReceipt> = {}): PromotionReceipt {
  return {
    documentId: 'doc_1',
    authorOperationId: 'op_1',
    promotionId: 'story-marker:abc',
    sourceFingerprint: 'fp-source',
    fingerprint: 'fp-after',
    edits,
    ...overrides,
  };
}

const EDIT_A = { line: 5, text: '<!-- storyide:entity:ent_a -->\n' };
const EDIT_B = { line: 8, text: '<!-- storyide:entity:ent_b -->\n' };

describe('planServerEdits', () => {
  it('turns insertions into one change set computed against the original text', () => {
    const plan = planServerEdits(receipt([EDIT_A, EDIT_B]), SOURCE, {
      expectedSourceFingerprint: 'fp-source',
    });

    if (plan.kind !== 'apply') throw new Error(`expected apply, got ${plan.kind}`);
    // offsets 一律相对原正文：第 5 行行首 = "### 甲" 之前，第 8 行行首同理。
    const starts = [SOURCE.indexOf('### 甲'), SOURCE.indexOf('### 乙')];
    expect(plan.changes).toEqual([
      { from: starts[0], to: starts[0], insert: EDIT_A.text },
      { from: starts[1], to: starts[1], insert: EDIT_B.text },
    ]);
    expect(plan.text).toBe(
      SOURCE.replace('### 甲', `${EDIT_A.text}### 甲`).replace('### 乙', `${EDIT_B.text}### 乙`),
    );
    expect(plan.fingerprint).toBe('fp-after');
  });

  it('replaces a borrowed marker line instead of inserting a second one', () => {
    const text = SOURCE.replace('### 甲', '<!-- storyide:entity:ent_original -->\n### 甲');
    const edit = {
      line: 5,
      removeText: '<!-- storyide:entity:ent_original -->',
      text: '<!-- storyide:entity:ent_copy -->\n',
    };

    const plan = planServerEdits(receipt([edit]), text, { expectedSourceFingerprint: 'fp-source' });

    if (plan.kind !== 'apply') throw new Error(`expected apply, got ${plan.kind}`);
    expect(plan.text).not.toContain('ent_original');
    expect(plan.text).toContain('<!-- storyide:entity:ent_copy -->\n### 甲');
  });

  it('keeps CRLF documents consistent because only LF starts a new line', () => {
    const crlf = SOURCE.replace(/\n/g, '\r\n');

    const plan = planServerEdits(receipt([EDIT_A]), crlf, { expectedSourceFingerprint: 'fp-source' });

    if (plan.kind !== 'apply') throw new Error(`expected apply, got ${plan.kind}`);
    expect(plan.text).toContain(`<!-- storyide:entity:ent_a -->\r\n### 甲`);
  });

  it('rejects a document whose breaks python splitlines would count differently', () => {
    const odd = SOURCE.replace('### 甲', '\u000b### 甲');

    const plan = planServerEdits(receipt([EDIT_A]), odd, { expectedSourceFingerprint: 'fp-source' });

    expect(plan.kind).toBe('rejected');
    if (plan.kind !== 'rejected') return;
    expect(plan.problems.map((item) => item.code)).toContain('line_contract_violation');
  });

  it('counts offsets in UTF-16 code units so non-BMP names cannot shift a line', () => {
    const text = '# 人物设定\n\n## 人物\n\n### 𠮷甲\n- 类型：character\n';

    const plan = planServerEdits(receipt([EDIT_A]), text, { expectedSourceFingerprint: 'fp-source' });

    if (plan.kind !== 'apply') throw new Error(`expected apply, got ${plan.kind}`);
    const start = text.indexOf('### 𠮷甲');
    expect(plan.changes[0].from).toBe(start);
    expect(plan.text.slice(0, start + EDIT_A.text.length)).toBe(`${plan.text.slice(0, start)}${EDIT_A.text}`);
  });

  it('is a no-op for a receipt it has already applied', () => {
    const plan = planServerEdits(receipt([EDIT_A]), SOURCE, {
      expectedSourceFingerprint: 'fp-source',
      appliedPromotionIds: ['story-marker:abc'],
    });

    expect(plan).toEqual({ kind: 'duplicate', promotionId: 'story-marker:abc' });
  });

  it('rejects when the local text is not the snapshot the plan was computed from', () => {
    const plan = planServerEdits(receipt([EDIT_A]), SOURCE, { expectedSourceFingerprint: 'fp-other' });

    expect(plan.kind).toBe('rejected');
    if (plan.kind !== 'rejected') return;
    expect(plan.problems[0].code).toBe('source_mismatch');
  });

  it.each([
    ['non-integer line', { line: 5.5, text: EDIT_A.text }, 'invalid_line'],
    ['NaN line', { line: Number.NaN, text: EDIT_A.text }, 'invalid_line'],
    ['line below one', { line: 0, text: EDIT_A.text }, 'invalid_line'],
    ['line past the end', { line: 99, text: EDIT_A.text }, 'invalid_line'],
    ['text without a newline', { line: 5, text: '<!-- storyide:entity:ent_a -->' }, 'invalid_marker'],
    ['text that is not a marker', { line: 5, text: '### 打错的行\n' }, 'invalid_marker'],
    ['wrong marker kind', { line: 5, text: '<!-- storyide:nonsense:ent_a -->\n' }, 'invalid_marker'],
    ['removeText that is not a marker line', { line: 5, removeText: '### 甲', text: EDIT_A.text }, 'invalid_marker'],
  ])('rejects %s', (_label, edit, code) => {
    const plan = planServerEdits(receipt([edit as PromotionReceipt['edits'][number]]), SOURCE, {
      expectedSourceFingerprint: 'fp-source',
    });

    expect(plan.kind).toBe('rejected');
    if (plan.kind !== 'rejected') return;
    expect(plan.problems.map((item) => item.code)).toContain(code);
  });

  it('rejects two edits on the same line', () => {
    const plan = planServerEdits(receipt([EDIT_A, EDIT_A]), SOURCE, { expectedSourceFingerprint: 'fp-source' });

    expect(plan.kind).toBe('rejected');
    if (plan.kind !== 'rejected') return;
    expect(plan.problems.map((item) => item.code)).toContain('duplicate_line');
  });

  it('rejects a removeText that is not the marker line it claims to replace', () => {
    const plan = planServerEdits(
      receipt([{ line: 5, removeText: '<!-- storyide:entity:ent_other -->', text: EDIT_A.text }]),
      SOURCE,
      { expectedSourceFingerprint: 'fp-source' },
    );

    expect(plan.kind).toBe('rejected');
    if (plan.kind !== 'rejected') return;
    expect(plan.problems.map((item) => item.code)).toContain('remove_text_mismatch');
  });

  it('rejects a receipt that exceeds the public budget instead of truncating it', () => {
    const plan = planServerEdits(receipt([EDIT_A]), SOURCE, {
      expectedSourceFingerprint: 'fp-source',
      budgetBytes: 16,
    });

    expect(plan.kind).toBe('rejected');
    if (plan.kind !== 'rejected') return;
    expect(plan.problems.map((item) => item.code)).toContain('receipt_too_large');
  });

  it('treats an empty plan as a no-op rather than an error', () => {
    const plan = planServerEdits(receipt([]), SOURCE, { expectedSourceFingerprint: 'fp-source' });

    expect(plan.kind).toBe('empty');
  });

  it('rejects malformed receipts without throwing', () => {
    const plan = planServerEdits(
      { ...receipt([EDIT_A]), edits: undefined as unknown as PromotionReceipt['edits'] },
      SOURCE,
      { expectedSourceFingerprint: 'fp-source' },
    );

    expect(plan.kind).toBe('rejected');
    if (plan.kind !== 'rejected') return;
    expect(plan.problems[0].code).toBe('malformed_receipt');
  });
});
