/**
 * The per-document autosave state machine (T12, main plan §5.1: 自动保存按文档串行,
 * 请求绑定发送时的内容快照与版本, 迟到响应不能把随后输入标记为已保存).
 *
 * Pure on purpose: it decides *what may go out and what a response means*, and
 * never touches fetch, timers or the store. That keeps the two properties the task
 * exists to guarantee testable without a browser: at most one write per document,
 * and no old response ever marking newer typing as saved.
 */

import type { ReceiptPhase, StorySyncState } from './storySyncReceipt';

/** 1s → 2s → 4s, then a 15s ceiling: a laptop on a train must not hammer the API. */
export const AUTOSAVE_BACKOFF_MS = [1_000, 2_000, 4_000, 15_000];

export interface PendingWrite {
  documentId: string;
  /** The exact text this write carries — the snapshot the fingerprint belongs to. */
  content: string;
  baseFingerprint: string;
  operationId: string;
}

export interface SaveMachineState {
  documentId: string;
  inFlight: PendingWrite | null;
  /** One slot, always the newest draft: an intermediate version is never worth sending. */
  queued: PendingWrite | null;
  status: 'idle' | 'saving' | 'retrying' | 'conflict' | 'unknown';
  attempts: number;
  nextAttemptAt: number | null;
  /** An operation whose outcome is unresolved: sending another write would guess. */
  awaitingReconcile: string | null;
}

export function initialSaveState(documentId: string): SaveMachineState {
  return {
    documentId,
    inFlight: null,
    queued: null,
    status: 'idle',
    attempts: 0,
    nextAttemptAt: null,
    awaitingReconcile: null,
  };
}

export function nextAttemptAt(state: SaveMachineState): number | null {
  return state.nextAttemptAt;
}

export function backoffFor(attempts: number): number {
  return AUTOSAVE_BACKOFF_MS[Math.min(Math.max(attempts, 1), AUTOSAVE_BACKOFF_MS.length) - 1];
}

export type DraftView = {
  draft: string;
  /** Null when the version the author is looking at is unknown. */
  baseFingerprint: string | null;
};

export type SubmitPlan =
  | { kind: 'send'; write: PendingWrite }
  | { kind: 'coalesce'; queued: PendingWrite }
  | { kind: 'idle' }
  | { kind: 'blocked'; reason: 'no-version' }
  | { kind: 'blocked'; reason: 'awaiting-reconcile'; operationId: string };

export function planSubmit(state: SaveMachineState & DraftView, operationId: string): SubmitPlan {
  if (state.awaitingReconcile) {
    return { kind: 'blocked', reason: 'awaiting-reconcile', operationId: state.awaitingReconcile };
  }
  if (state.baseFingerprint === null || state.baseFingerprint === '') {
    return { kind: 'blocked', reason: 'no-version' };
  }
  const fingerprint = state.baseFingerprint;

  if (state.inFlight && state.inFlight.content === state.draft && !state.queued) {
    // That exact text is already on its way.
    return { kind: 'idle' };
  }
  if (!state.inFlight) {
    return {
      kind: 'send',
      write: {
        documentId: state.documentId,
        content: state.draft,
        baseFingerprint: fingerprint,
        operationId,
      },
    };
  }
  return {
    kind: 'coalesce',
    queued: {
      documentId: state.documentId,
      content: state.draft,
      baseFingerprint: fingerprint,
      operationId,
    },
  };
}

/** Called after a `send` plan: the write is now in flight. */
export function beginWrite(state: SaveMachineState, write: PendingWrite): SaveMachineState {
  return { ...state, inFlight: write, status: 'saving', nextAttemptAt: null };
}

/** Called after a `coalesce` plan. */
export function setQueued(state: SaveMachineState, queued: PendingWrite): SaveMachineState {
  return { ...state, queued };
}

export type WriteOutcome =
  | {
      kind: 'ok';
      /** The final fingerprint on disk (promoted when the save triggered a promotion). */
      fingerprint: string;
      /**
       * This author operation's own fingerprint. The promotion's insert plan was computed
       * against *this* snapshot, so it — not the promoted hash — is what a receipt's
       * `source_fingerprint` has to be checked against.
       */
      authorFingerprint: string;
      replayed: boolean;
      /** The §1.2 whitelist projection in camelCase; null when this save carried none. */
      storySync: StorySyncState | null;
      /** What the client must do about the sync half of this save; never collapsed. */
      receiptPhase: ReceiptPhase;
    }
  | { kind: 'conflict'; message: string }
  | { kind: 'outcome-unknown'; operationId: string; message: string }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string }
  | { kind: 'reconciled'; status: 'applied' | 'failed' | 'outcome_unknown'; fingerprint?: string };

export interface Dispatch {
  documentId: string;
  content: string;
  baseFingerprint: string;
  /** Always null here: ids belong to the executor, so a retry never reuses a stale pair. */
  operationId: null;
}

export interface WriteResult {
  next: SaveMachineState;
  /** Set only when the buffer still holds exactly the text that was sent. */
  markSaved: { fingerprint: string; content: string } | null;
  /** A write the executor should send now, bound to the *current* draft and version. */
  dispatch: Dispatch | null;
  /** A retry of the same operation (same id): the journal dedupes it if it did land. */
  retryWith: PendingWrite | null;
  /**
   * Re-ask the journal about the held operation at `at`. The answer "still running"
   * is not progress, so it has to cost a backoff — asking again at once is a hot
   * loop against the local API.
   */
  recheck: { operationId: string; at: number } | null;
  stop: boolean;
  draftKept: boolean;
  note: string | null;
  /**
   * Our own write changed the version on disk even though the author has typed
   * past it since: the follow-up must be bound to *this* fingerprint, or the next
   * conditional write conflicts with a version we caused.
   */
  rebasedFingerprint: string | null;
}

export function planWriteResult(
  state: SaveMachineState,
  view: DraftView & { outcome: WriteOutcome; now?: number },
): WriteResult {
  const now = view.now ?? 0;
  const base: WriteResult = {
    next: state,
    markSaved: null,
    dispatch: null,
    retryWith: null,
    recheck: null,
    stop: false,
    draftKept: true,
    note: null,
    rebasedFingerprint: null,
  };
  const { outcome } = view;

  /**
   * Whatever the author queued goes out rebound to the *current* buffer and the
   * version they now hold — `version` is the fingerprint of the write that just
   * landed, because that write is what moved the file.
   */
  const drainQueued = (settled: SaveMachineState, version: string | null): WriteResult => {
    if (!settled.queued) return { ...base, next: settled };
    const dispatch: Dispatch = {
      documentId: settled.documentId,
      content: view.draft,
      baseFingerprint: version ?? view.baseFingerprint ?? '',
      operationId: null,
    };
    return { ...base, next: { ...settled, queued: null }, dispatch };
  };

  if (outcome.kind === 'reconciled') {
    if (outcome.status === 'applied') {
      const snapshot = state.inFlight ?? state.queued;
      const cleanMatch = Boolean(snapshot && view.draft === snapshot.content);
      return {
        ...base,
        next: {
          ...state,
          status: 'idle',
          inFlight: null,
          awaitingReconcile: null,
          attempts: 0,
          nextAttemptAt: null,
        },
        markSaved: cleanMatch
          ? { fingerprint: outcome.fingerprint ?? '', content: snapshot!.content }
          : null,
        rebasedFingerprint: !cleanMatch ? (outcome.fingerprint ?? null) : null,
        note: 'reconciled-applied',
      };
    }
    if (outcome.status === 'failed') {
      return drainQueued(
        { ...state, status: 'idle', inFlight: null, awaitingReconcile: null, attempts: 0 },
        view.baseFingerprint,
      );
    }
    // Still genuinely unknown: keep the hold rather than guess a second write, and
    // re-ask on the same backoff ladder the write path uses.
    const attempts = state.attempts + 1;
    const at = now + backoffFor(attempts);
    return {
      ...base,
      next: { ...state, status: 'unknown', attempts, nextAttemptAt: at },
      stop: true,
      recheck: state.awaitingReconcile ? { operationId: state.awaitingReconcile, at } : null,
    };
  }

  if (outcome.kind === 'ok') {
    const snapshot = state.inFlight;
    const settled: SaveMachineState = {
      ...state,
      inFlight: null,
      status: 'idle',
      attempts: 0,
      nextAttemptAt: null,
    };
    if (snapshot && view.draft === snapshot.content) {
      return {
        ...base,
        next: { ...settled, queued: null },
        markSaved: { fingerprint: outcome.fingerprint, content: snapshot.content },
        note: outcome.replayed ? 'replayed' : null,
      };
    }
    const result = drainQueued(settled, outcome.fingerprint);
    return {
      ...result,
      next: settled,
      rebasedFingerprint: outcome.fingerprint,
      note: outcome.replayed ? 'replayed' : result.note,
    };
  }

  if (outcome.kind === 'conflict') {
    // The server holds a version the author has not seen. Nothing may go out until
    // they compare and decide, so the loop stops with the draft intact.
    return {
      ...base,
      next: {
        ...state,
        inFlight: null,
        queued: null,
        status: 'conflict',
        attempts: 0,
        nextAttemptAt: null,
      },
      stop: true,
      note: 'conflict',
    };
  }

  if (outcome.kind === 'outcome-unknown') {
    return {
      ...base,
      // inFlight stays: it is the snapshot the journal answer has to be matched
      // against, and `awaitingReconcile` is what blocks a new write.
      next: { ...state, status: 'unknown', awaitingReconcile: outcome.operationId },
      stop: true,
      note: 'outcome-unknown',
    };
  }

  // Transport failure or an expired session: the draft stays dirty and the *same*
  // operation id retries, so a write that landed after a dropped response replays
  // as a no-op instead of writing twice.
  const attempts = state.attempts + 1;
  const retry = state.inFlight;
  return {
    ...base,
    next: {
      ...state,
      status: 'retrying',
      attempts,
      nextAttemptAt: now + backoffFor(attempts),
    },
    retryWith: retry ?? null,
    note: 'network',
  };
}
