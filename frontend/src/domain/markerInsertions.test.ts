import { describe, expect, it } from 'vitest';
import { ChangeSet, Text } from '@codemirror/state';

import { planPromotionSettlement, planServerEdits, serverChangeSet, type PromotionReceipt } from './markerInsertions';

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

/** Python `str.splitlines()` 的最小复刻，只用来证明行号契约两侧对得上。 */
function pythonSplitlines(text: string): string[] {
  if (text === '') return [];
  const parts = text.split(/\r\n|[\n\r\v\f\u001c\u001d\u001e\u0085\u2028\u2029]/);
  // A trailing break does not produce a final empty line in python; a blank line does.
  if (parts[parts.length - 1] === '') parts.pop();
  return parts;
}

/** The same content lines as LF-only scanning sees (a trailing break adds no line). */
function lfLines(text: string): string[] {
  const parts = text.split('\n');
  if (parts.length > 1 && parts[parts.length - 1] === '') parts.pop();
  return parts;
}

/*
 * Step 2：从原正文算出**一次构建**的 CodeMirror ChangeSet。
 *
 * 这里最容易错的不是"能不能算出 offset"，而是**相对谁**算：插入完第一笔之后行号就变了，
 * 若从变动后的正文重新读行号，第二笔就会插进上一笔的块里。所以下面既断言"相对原正文"，
 * 也断言"变了之后确实会错"，并顺手钉住 Python splitlines 与只认 LF 的那条契约。
 */
describe('serverChangeSet (Plan B Task 5 Step 2)', () => {
  it('builds one CodeMirror ChangeSet that reproduces the plan exactly', () => {
    const plan = planServerEdits(receipt([EDIT_A, EDIT_B]), SOURCE, {
      expectedSourceFingerprint: 'fp-source',
    });
    if (plan.kind !== 'apply') throw new Error(`expected apply, got ${plan.kind}`);

    const changes = serverChangeSet(SOURCE, plan.changes);
    const source = Text.of(SOURCE.split('\n'));

    expect(changes.length).toBe(source.length);
    expect(changes.apply(source).toString()).toBe(plan.text);
    // Two insertions, one ChangeSet: applying it must not be a per-edit loop over the
    // mutated text (that is exactly what re-derived line numbers look like).
    expect(changes.empty).toBe(false);
  });

  it('computes every offset against the original text, never against the text it just edited', () => {
    const plan = planServerEdits(receipt([EDIT_A, EDIT_B]), SOURCE, {
      expectedSourceFingerprint: 'fp-source',
    });
    if (plan.kind !== 'apply') throw new Error(`expected apply, got ${plan.kind}`);

    const second = plan.changes[1];
    expect(second.from).toBe(SOURCE.indexOf('### 乙'));
    // The offset points at 乙 *in the original*. Re-deriving it from the already-edited
    // text would give `SOURCE.indexOf('### 乙') + EDIT_A.text.length` — 31 characters too
    // far right, i.e. the second marker would land inside 甲's block.
    expect(SOURCE.slice(second.from, second.from + '### 乙'.length)).toBe('### 乙');
    expect(plan.text.indexOf('### 乙')).not.toBe(second.from);
    expect(plan.text.indexOf('### 乙')).toBe(second.from + EDIT_A.text.length + EDIT_B.text.length);
    expect(
      plan.text.slice(second.from + EDIT_A.text.length, second.from + EDIT_A.text.length + EDIT_B.text.length),
    ).toBe(EDIT_B.text);
  });

  it('agrees with python splitlines on the same snapshot, and refuses where it cannot', () => {
    for (const text of [SOURCE, SOURCE.replace(/\n/g, '\r\n')]) {
      // Same number of content lines on both sides: the 1-based line numbers the server
      // sent therefore name the same lines the editor can find.
      expect(pythonSplitlines(text).length).toBe(lfLines(text).length);
      expect(planServerEdits(receipt([EDIT_A]), text, { expectedSourceFingerprint: 'fp-source' }).kind).toBe(
        'apply',
      );
    }

    // U+2028 is a line break in python and a plain character to LF scanning: the two
    // sides would number every following line differently, so no plan may be produced.
    const lone = SOURCE.replace('### 甲', '\u2028### 甲');
    expect(pythonSplitlines(lone).length).not.toBe(lfLines(lone).length);
    expect(planServerEdits(receipt([EDIT_A]), lone, { expectedSourceFingerprint: 'fp-source' }).kind).toBe(
      'rejected',
    );
  });

  it('treats an empty ChangeSpec list as no change at all', () => {
    expect(serverChangeSet(SOURCE, []).apply(Text.of(SOURCE.split('\n'))).toString()).toBe(SOURCE);
    expect(serverChangeSet('', [])).toEqual(ChangeSet.empty(0));
  });
});

/*
 * Step 4：变换并自检（Plan B Task 5 Step 4）。
 *
 * "能映射"必须是**证明出来的**，不是算出来的：本地链要能把发送快照变成当前草稿，服务端
 * ChangeSet 要能变成回执说的 promoted 正文，两个方向的映射要一致，而且服务端的**目标行**
 * 不能被本地链改过。少任何一条就返回 `conflict` —— 绝不静默丢掉插入。
 */
describe('planPromotionSettlement (Plan B Task 5 Step 4)', () => {
  const DOC = '# 人物设定\n\n## 人物\n\n### 甲\n- 类型：character\n\n### 乙\n- 类型：character\n';
  const MARKER_A = '<!-- storyide:entity:ent_a -->\n';
  const MARKER_B = '<!-- storyide:entity:ent_b -->\n';
  const LINE_A = 5;
  const LINE_B = 8;

  function receiptFor(edits: PromotionReceipt['edits'], overrides: Partial<PromotionReceipt> = {}) {
    return receipt(edits, { sourceFingerprint: 'fp-sent', fingerprint: 'fp-promoted', ...overrides });
  }

  /** One local transaction over `before`, as the editor would report it. */
  function localEdit(before: string, from: number, to: number, insert: string) {
    const changes = ChangeSet.of({ from, to, insert }, before.length);
    return { changes, after: changes.apply(Text.of(before.split('\n'))).toString() };
  }

  function settle(input: {
    sent?: string;
    draft: string;
    local: ChangeSet | null;
    receipt?: PromotionReceipt;
    appliedPromotionIds?: string[];
  }) {
    return planPromotionSettlement({
      receipt: input.receipt ?? receiptFor([
        { line: LINE_A, text: MARKER_A },
        { line: LINE_B, text: MARKER_B },
      ]),
      sentContent: input.sent ?? DOC,
      currentDraft: input.draft,
      localChanges: input.local,
      expectedSourceFingerprint: 'fp-sent',
      appliedPromotionIds: input.appliedPromotionIds,
    });
  }

  it('settles the buffer straight onto the promoted text when nothing was typed meanwhile', () => {
    const outcome = settle({ draft: DOC, local: ChangeSet.empty(DOC.length) });

    if (outcome.kind !== 'settled') throw new Error(`expected settled, got ${outcome.kind}`);
    // baseContent must be the text the server actually saved, never "the newest draft".
    expect(outcome.promotedContent).toBe(DOC.replace('### 甲', `${MARKER_A}### 甲`).replace('### 乙', `${MARKER_B}### 乙`));
    expect(outcome.draft).toBe(outcome.promotedContent);
    expect(outcome.fingerprint).toBe('fp-promoted');
    expect(outcome.dirty).toBe(false);
    expect(outcome.editorChanges).not.toBeNull();
  });

  it('merges the markers into a draft the author kept typing into, and keeps it dirty', () => {
    const typed = localEdit(DOC, DOC.length, DOC.length, '尾注\n');
    const outcome = settle({ draft: typed.after, local: typed.changes });

    if (outcome.kind !== 'settled') throw new Error(`expected settled, got ${outcome.kind}`);
    expect(outcome.promotedContent).not.toContain('尾注');
    expect(outcome.draft).toContain(MARKER_A);
    expect(outcome.draft).toContain(MARKER_B);
    expect(outcome.draft.endsWith('尾注\n')).toBe(true);
    // The merged draft is ahead of what the server saved, so it must stay dirty.
    expect(outcome.dirty).toBe(true);
  });

  it('refuses to place a marker on a line the author rewrote, instead of dropping the insertion', () => {
    const heading = DOC.indexOf('### 甲');
    const renamed = localEdit(DOC, heading, heading + '### 甲'.length, '### 甲改');
    const outcome = settle({ draft: renamed.after, local: renamed.changes });

    expect(outcome.kind).toBe('hold');
    if (outcome.kind !== 'hold') return;
    expect(outcome.problems.map((problem) => problem.code)).toContain('target_line_changed');
    // Nothing was applied and the author's rewrite is still there.
    expect(outcome.promotionId).toBe('story-marker:abc');
  });

  it('holds when there is no provable local chain at all', () => {
    const outcome = settle({ draft: '完全不同的正文', local: null });

    expect(outcome.kind).toBe('hold');
    if (outcome.kind !== 'hold') return;
    expect(outcome.problems.map((problem) => problem.code)).toContain('local_chain_unverified');
  });

  it('holds when the local chain does not actually reproduce the current draft', () => {
    const typed = localEdit(DOC, DOC.length, DOC.length, '尾注\n');
    // The chain says "尾注"; the buffer says something else.
    const outcome = settle({ draft: '它不匹配', local: typed.changes });

    expect(outcome.kind).toBe('hold');
    if (outcome.kind !== 'hold') return;
    expect(outcome.problems.map((problem) => problem.code)).toContain('local_chain_mismatch');
  });

  it('holds on a source fingerprint that is not this snapshot', () => {
    const outcome = planPromotionSettlement({
      receipt: receiptFor([{ line: LINE_A, text: MARKER_A }]),
      sentContent: DOC,
      currentDraft: DOC,
      localChanges: ChangeSet.empty(DOC.length),
      expectedSourceFingerprint: 'fp-other',
    });

    expect(outcome.kind).toBe('hold');
    if (outcome.kind !== 'hold') return;
    expect(outcome.problems.map((problem) => problem.code)).toContain('source_mismatch');
  });

  it('is a no-op for a promotion it has already applied', () => {
    const outcome = settle({
      draft: DOC,
      local: ChangeSet.empty(DOC.length),
      appliedPromotionIds: ['story-marker:abc'],
    });

    expect(outcome).toEqual({ kind: 'noop', promotionId: 'story-marker:abc', reason: 'duplicate' });
  });

  it('is a no-op when the receipt has no edits to apply', () => {
    const outcome = settle({ draft: DOC, local: ChangeSet.empty(DOC.length), receipt: receiptFor([]) });

    expect(outcome).toEqual({ kind: 'noop', promotionId: 'story-marker:abc', reason: 'empty' });
  });

  it('holds rather than replacing a borrowed marker the author has since deleted', () => {
    // The plan replaces an existing marker line. `removeText` is checked against the
    // *sent* snapshot (that is the text the server computed the plan from, so it does
    // match there) — the author's deletion is caught by the target-line guard, which is
    // the check that stops a marker landing on a line that no longer says what the plan
    // assumed. Either way the answer is `hold`, never a silently dropped insertion.
    const withMarker = DOC.replace('### 甲', `<!-- storyide:entity:ent_borrowed -->\n### 甲`);
    const deleted = localEdit(
      withMarker,
      withMarker.indexOf('<!-- storyide:entity:ent_borrowed -->'),
      withMarker.indexOf('### 甲'),
      '',
    );
    const outcome = planPromotionSettlement({
      receipt: receiptFor([
        {
          line: LINE_A,
          removeText: '<!-- storyide:entity:ent_borrowed -->',
          text: MARKER_A,
        },
      ]),
      sentContent: withMarker,
      currentDraft: deleted.after,
      localChanges: deleted.changes,
      expectedSourceFingerprint: 'fp-sent',
    });

    expect(outcome.kind).toBe('hold');
    if (outcome.kind !== 'hold') return;
    expect(outcome.problems.map((problem) => problem.code)).toContain('target_line_changed');
    expect(deleted.after).not.toContain('ent_borrowed');
  });
});
