import { describe, expect, it } from 'vitest';

import {
  AUTOSAVE_BACKOFF_MS,
  initialSaveState,
  backoffFor,
  nextAttemptAt,
  planSubmit,
  planWriteResult,
  type PendingWrite,
  type SaveMachineState,
  type WriteOutcome,
} from './autosave';

/**
 * A successful plain-document save: no story receipt, so the promoted fingerprint and the
 * author's own fingerprint are the same one and there is nothing to merge.
 */
function okOutcome(
  fingerprint: string,
  overrides: Partial<Extract<WriteOutcome, { kind: 'ok' }>> = {},
): WriteOutcome {
  return {
    kind: 'ok',
    fingerprint,
    authorFingerprint: fingerprint,
    replayed: false,
    storySync: null,
    receiptPhase: 'none',
    ...overrides,
  };
}

function pending(overrides: Partial<PendingWrite> = {}): PendingWrite {
  return {
    documentId: 'd1',
    content: '第二版',
    baseFingerprint: 'fp_1',
    operationId: 'op_2',
    ...overrides,
  };
}

function running(snapshot: PendingWrite = pending()): SaveMachineState {
  return { ...initialSaveState(snapshot.documentId), inFlight: snapshot };
}

describe('autosave submission plan', () => {
  it('sends the newest draft when nothing is in flight', () => {
    expect(planSubmit({ ...initialSaveState('d1'), draft: '第二版', baseFingerprint: 'fp_1' }, 'op_2')).toEqual({
      kind: 'send',
      write: pending(),
    });
  });

  it('never runs two writes for one document at a time — the newest draft waits', () => {
    const state = running(pending({ content: '第一版', operationId: 'op_1' }));
    expect(planSubmit({ ...state, draft: '第二版', baseFingerprint: 'fp_1' }, 'op_2')).toEqual({
      kind: 'coalesce',
      queued: pending(),
    });
  });

  it('drops an intermediate draft in favour of the latest one', () => {
    const state = running(pending({ content: '第一版', operationId: 'op_1' }));
    const queued: PendingWrite = { ...pending(), content: '中间版' };
    const plan = planSubmit({ ...state, queued, draft: '最新版', baseFingerprint: 'fp_1' }, 'op_3');
    expect(plan.kind).toBe('coalesce');
    if (plan.kind === 'coalesce') {
      expect(plan.queued).toMatchObject({ content: '最新版', operationId: 'op_3' });
    }
  });

  it('does not queue a second write for text that is already in flight', () => {
    const state = running(pending());
    expect(planSubmit({ ...state, draft: '第二版', baseFingerprint: 'fp_1' }, 'op_9')).toEqual({
      kind: 'idle',
    });
  });

  it('refuses to write without a version to compare against (§5.1 无版本信息不能强行保存)', () => {
    expect(
      planSubmit(
        { ...initialSaveState('d1'), draft: '新内容', baseFingerprint: null },
        'op_1',
      ),
    ).toEqual({ kind: 'blocked', reason: 'no-version' });
  });

  it('refuses to invent a second write while an unknown outcome is unreconciled', () => {
    const state: SaveMachineState = { ...initialSaveState('d1'), awaitingReconcile: 'op_1' };
    expect(planSubmit({ ...state, draft: '新内容', baseFingerprint: 'fp_1' }, 'op_2')).toEqual({
      kind: 'blocked',
      reason: 'awaiting-reconcile',
      operationId: 'op_1',
    });
  });
});

describe('autosave result handling', () => {
  it('marks saved only while the buffer still holds what was sent', () => {
    const state = running();
    const result = planWriteResult(state, {
      draft: '第二版',
      baseFingerprint: 'fp_1',
      outcome: okOutcome('fp_2'),
    });
    expect(result.markSaved).toEqual({ fingerprint: 'fp_2', content: '第二版' });
    expect(result.next.inFlight).toBeNull();
    expect(result.dispatch).toBeNull();
  });

  it('a late response must not mark newer input as saved', () => {
    const state = running(pending({ content: '第二版' }));
    const result = planWriteResult(
      { ...state, queued: pending({ content: '第三版', operationId: 'op_3' }) },
      {
        draft: '第三版又改了一下',
        baseFingerprint: 'fp_2',
        outcome: okOutcome('fp_2'),
      },
    );
    expect(result.markSaved).toBeNull();
    // The queued write is rebound to the *current* text and version, not the stale pair.
    expect(result.dispatch).toMatchObject({
      content: '第三版又改了一下',
      baseFingerprint: 'fp_2',
    });
    expect(result.dispatch!.operationId).not.toBe('op_3');
  });

  it('replays count as saved without pretending a second write happened', () => {
    const result = planWriteResult(running(), {
      draft: '第二版',
      baseFingerprint: 'fp_1',
      outcome: okOutcome('fp_9', { replayed: true }),
    });
    expect(result.markSaved).toEqual({ fingerprint: 'fp_9', content: '第二版' });
    expect(result.note).toBe('replayed');
  });

  it('a fingerprint conflict stops the loop and asks the author', () => {
    const result = planWriteResult(
      { ...running(), queued: pending({ content: '排队稿', operationId: 'op_3' }), attempts: 2, nextAttemptAt: 5_000 },
      {
        draft: '第二版',
        baseFingerprint: 'fp_1',
        outcome: { kind: 'conflict', message: '服务器上已有新版本' },
      },
    );
    expect(result.next.status).toBe('conflict');
    expect(result.next.inFlight).toBeNull();
    expect(result.next.queued).toBeNull();
    expect(result.next.attempts).toBe(0);
    expect(result.next.nextAttemptAt).toBeNull();
    expect(result.stop).toBe(true);
    expect(result.dispatch).toBeNull();
  });

  it('a network failure keeps the draft and backs off before retrying', () => {
    const result = planWriteResult(running(), {
      draft: '第二版',
      baseFingerprint: 'fp_1',
      outcome: { kind: 'failed', detail: 'network' },
      now: 1_000,
    });
    expect(result.next.status).toBe('retrying');
    expect(result.retryWith).toEqual(pending());
    expect(nextAttemptAt(result.next)).toBe(1_000 + AUTOSAVE_BACKOFF_MS[0]);
    expect(result.draftKept).toBe(true);
  });

  it('treats an expired session like a dropped connection: keep the draft, retry the same operation', () => {
    const result = planWriteResult(running(), {
      draft: '第二版',
      baseFingerprint: 'fp_1',
      outcome: { kind: 'unauthorized' },
      now: 500,
    });
    expect(result.next.status).toBe('retrying');
    expect(result.retryWith).toEqual(pending());
    expect(result.markSaved).toBeNull();
  });

  it('backoff grows and then holds at its ceiling instead of hammering the server', () => {
    let state: SaveMachineState = { ...running(), attempts: 0 };
    const seen: number[] = [];
    for (let attempt = 0; attempt < 5; attempt += 1) {
      const result = planWriteResult(state, {
        draft: '第二版',
        baseFingerprint: 'fp_1',
        outcome: { kind: 'failed', detail: 'network' },
        now: attempt * 1_000,
      });
      seen.push(backoffFor(result.next.attempts));
      state = result.next;
    }
    expect(seen).toEqual([1_000, 2_000, 4_000, 15_000, 15_000]);
  });

  it('an unknown outcome waits for the journal answer', () => {
    const result = planWriteResult(running(), {
      draft: '第二版',
      baseFingerprint: 'fp_1',
      outcome: { kind: 'outcome-unknown', operationId: 'op_2', message: '结果未知' },
    });
    expect(result.next.status).toBe('unknown');
    expect(result.next.awaitingReconcile).toBe('op_2');
    expect(result.dispatch).toBeNull();
  });

  it('the journal answering “applied” resolves the unknown without a new write', () => {
    // The hold comes out of a real lost response, snapshot included.
    const held = planWriteResult(running(), {
      draft: '第二版',
      baseFingerprint: 'fp_1',
      outcome: { kind: 'outcome-unknown', operationId: 'op_2', message: '结果未知' },
    }).next;
    expect(held.awaitingReconcile).toBe('op_2');

    const result = planWriteResult(held, {
      draft: '第二版',
      baseFingerprint: 'fp_1',
      outcome: { kind: 'reconciled', status: 'applied', fingerprint: 'fp_2' },
    });
    expect(result.markSaved).toEqual({ fingerprint: 'fp_2', content: '第二版' });
    expect(result.next.awaitingReconcile).toBeNull();
  });

  it('the journal answering “applied” rebases fingerprint when the draft moved on', () => {
    const held = planWriteResult(running(), {
      draft: '第二版',
      baseFingerprint: 'fp_1',
      outcome: { kind: 'outcome-unknown', operationId: 'op_2', message: '结果未知' },
    }).next;

    const result = planWriteResult(held, {
      draft: '第二版后又继续写',
      baseFingerprint: 'fp_1',
      outcome: { kind: 'reconciled', status: 'applied', fingerprint: 'fp_2' },
    });
    expect(result.markSaved).toBeNull();
    expect(result.rebasedFingerprint).toBe('fp_2');
  });

  it('the journal answering “failed” releases the hold so the next edit can write', () => {
    const held: SaveMachineState = {
      ...planWriteResult(running(), {
        draft: '第二版',
        baseFingerprint: 'fp_1',
        outcome: { kind: 'outcome-unknown', operationId: 'op_2', message: '结果未知' },
      }).next,
      queued: pending({ content: '第四版', operationId: 'op_4' }),
    };
    const result = planWriteResult(held, {
      draft: '第二版',
      baseFingerprint: 'fp_1',
      outcome: { kind: 'reconciled', status: 'failed' },
    });
    expect(result.next.status).toBe('idle');
    expect(result.next.awaitingReconcile).toBeNull();
    // The machine never mints ids; the executor assigns one before sending.
    expect(result.dispatch).toMatchObject({ content: '第二版', baseFingerprint: 'fp_1', operationId: null });
  });

  it('an in doubt journal entry keeps the hold and re-asks on the backoff, not at once', () => {
    const held = planWriteResult(running(), {
      draft: '第二版',
      baseFingerprint: 'fp_1',
      outcome: { kind: 'outcome-unknown', operationId: 'op_2', message: '结果未知' },
    }).next;
    const result = planWriteResult(held, {
      draft: '第二版',
      baseFingerprint: 'fp_1',
      now: 10_000,
      outcome: { kind: 'reconciled', status: 'outcome_unknown' },
    });
    expect(result.next.awaitingReconcile).toBe('op_2');
    expect(result.markSaved).toBeNull();
    // Asking again immediately is a hot loop: the journal said "still running", so
    // the only sane next step is to wait, and the wait has to follow the backoff.
    expect(result.recheck).toEqual({ operationId: 'op_2', at: 10_000 + AUTOSAVE_BACKOFF_MS[0] });
    expect(result.stop).toBe(true);
    expect(result.next.nextAttemptAt).toBe(10_000 + AUTOSAVE_BACKOFF_MS[0]);
  });

  it('each unreconciled re-ask backs off further instead of pinning the API', () => {
    let state = planWriteResult(running(), {
      draft: '第二版',
      baseFingerprint: 'fp_1',
      outcome: { kind: 'outcome-unknown', operationId: 'op_2', message: '结果未知' },
    }).next;
    const times: number[] = [];
    for (const now of [10_000, 20_000, 30_000, 40_000, 50_000]) {
      const result = planWriteResult(state, {
        draft: '第二版',
        baseFingerprint: 'fp_1',
        now,
        outcome: { kind: 'reconciled', status: 'outcome_unknown' },
      });
      times.push(result.recheck!.at - now);
      state = result.next;
    }
    // 1s → 2s → 4s → 15s, then it stays at the ceiling instead of growing forever.
    expect(times).toEqual([1_000, 2_000, 4_000, 15_000, 15_000]);
  });
});
