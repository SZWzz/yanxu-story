import { useEffect, useRef } from 'react';

import {
  beginWrite,
  initialSaveState,
  planSubmit,
  planWriteResult,
  setQueued,
  type Dispatch,
  type PendingWrite,
  type SaveMachineState,
  type WriteOutcome,
} from '../domain/autosave';
import {
  fetchDocumentOperation,
  fetchDocumentVersion,
  newOperationId,
  saveDocument,
} from '../services/documents';
import { useDocumentsStore, type SaveState } from '../state/documents';

/**
 * The autosave executor (T12): timers and fetches live here, every decision comes
 * from `domain/autosave`. That split is what makes the two properties testable —
 * at most one write per document in flight, and a late response can never mark
 * newer input as saved.
 */

export interface AutosaveOptions {
  projectId: string;
  /** Idle time before a draft goes out; from `GET /api/config` (`autosaveDelayMs`). */
  delayMs: number;
  /** Paused while the author resolves a conflict, so the machine cannot race them. */
  enabled?: boolean;
}

export function useAutosave({ projectId, delayMs, enabled = true }: AutosaveOptions) {
  // The hook subscribes rather than accepting a snapshot: a stale `documents` array
  // is how an autosave silently stops following the author's typing.
  const documents = useDocumentsStore((state) => state.openDocuments);
  const machines = useRef(new Map<string, SaveMachineState>());
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  const armed = useRef(new Map<string, { text: string; at: number }>());
  const config = useRef({ projectId, delayMs, enabled });
  config.current = { projectId, delayMs, enabled };

  function machineFor(documentId: string): SaveMachineState {
    return machines.current.get(documentId) ?? initialSaveState(documentId);
  }

  function store() {
    return useDocumentsStore.getState();
  }

  function view(documentId: string) {
    // getDraft is on the store object, not inside the state (see state/documents.ts).
    const draft = useDocumentsStore.getDraft(documentId);
    if (!draft) return null;
    return { draft: draft.draft, baseFingerprint: draft.baseFingerprint };
  }

  function setPhase(documentId: string, state: SaveMachineState, extra: Partial<SaveState> = {}) {
    const phase: SaveState['phase'] =
      state.status === 'saving'
        ? 'saving'
        : state.status === 'retrying'
          ? 'retrying'
          : state.status === 'conflict'
            ? 'conflict'
            : state.status === 'unknown'
              ? 'unknown'
              : 'idle';
    store().setSaveState(documentId, { phase, attempt: state.attempts, ...extra });
  }

  function clearTimer(key: string) {
    const existing = timers.current.get(key);
    if (existing) clearTimeout(existing);
    timers.current.delete(key);
  }

  function schedule(key: string, at: number, run: () => void) {
    clearTimer(key);
    timers.current.set(
      key,
      setTimeout(
        () => {
          timers.current.delete(key);
          run();
        },
        Math.max(0, at - Date.now()),
      ),
    );
  }

  /** Sends one write. `dispatch` carries no id yet: every attempt mints its own. */
  async function dispatch(documentId: string, pending: Dispatch | PendingWrite) {
    const write: PendingWrite = {
      documentId,
      content: pending.content,
      baseFingerprint: pending.baseFingerprint,
      operationId: pending.operationId ?? newOperationId(),
    };
    const state = beginWrite(machineFor(documentId), write);
    machines.current.set(documentId, state);
    setPhase(documentId, state);

    let outcome: WriteOutcome;
    try {
      outcome = outcomeOf(
        await saveDocument(config.current.projectId, {
          documentId: write.documentId,
          content: write.content,
          expectedFingerprint: write.baseFingerprint,
          operationId: write.operationId,
        }),
      );
    } catch (error) {
      // fetch() rejects on a dropped connection; that is a retryable outcome, not a
      // crash. Losing it here is how an autosave silently stops saving.
      outcome = { kind: 'failed', detail: (error as Error)?.name || 'network' };
    }
    settle(documentId, outcome, write);
  }

  function settle(documentId: string, outcome: WriteOutcome, sent?: PendingWrite) {
    const current = view(documentId);
    if (!current) {
      // The document closed while the request was out: nothing to report to.
      machines.current.delete(documentId);
      return;
    }
    const result = planWriteResult(machineFor(documentId), { ...current, outcome, now: Date.now() });
    machines.current.set(documentId, result.next);

    if (result.markSaved) store().markSaved(documentId, result.markSaved.fingerprint);
    else setPhase(documentId, result.next, outcomeNote(outcome));
    if (result.rebasedFingerprint) {
      // The file is now at the version our own write produced; the next write has to
      // claim that one or it conflicts with itself.
      store().rebaseVersion(documentId, result.rebasedFingerprint);
    }

    if (result.dispatch) {
      void dispatch(documentId, result.dispatch);
      return;
    }
    if (result.retryWith) {
      schedule(`${documentId}:retry`, result.next.nextAttemptAt ?? Date.now(), () => {
        const draft = useDocumentsStore.getDraft(documentId);
        if (!draft) return;
        if (sent && draft.draft === sent.content) {
          void dispatch(documentId, sent);
        } else {
          void pump(documentId);
        }
      });
      return;
    }
    if (result.recheck) {
      schedule(`${documentId}:recheck`, result.recheck.at, () => {
        void reconcile(documentId);
      });
      return;
    }
    if (result.next.awaitingReconcile) {
      // The write's own outcome is unresolved, so ask the journal once right away.
      // A "still running" answer comes back as `recheck`, which is what keeps this
      // from becoming a hot loop.
      void reconcile(documentId);
      return;
    }
    // Still dirty and nothing in flight: keep going until the buffer is saved.
    if (!result.markSaved && result.next.status === 'idle' && !result.next.inFlight) {
      const after = useDocumentsStore.getDraft(documentId);
      if (after?.dirty) void pump(documentId);
    }
  }

  async function reconcile(documentId: string) {
    const operationId = machineFor(documentId).awaitingReconcile;
    if (!operationId) return;
    let answer: Awaited<ReturnType<typeof fetchDocumentOperation>>;
    try {
      answer = await fetchDocumentOperation(config.current.projectId, operationId);
    } catch {
      // An unreachable journal says nothing about whether the write landed. Hold, and
      // let the backoff ladder schedule the next look.
      settle(documentId, { kind: 'reconciled', status: 'outcome_unknown' });
      return;
    }
    if (answer.kind === 'ok' && answer.status === 'applied') {
      const version = await fetchDocumentVersion(config.current.projectId, documentId);
      settle(documentId, {
        kind: 'reconciled',
        status: 'applied',
        fingerprint: version.kind === 'ok' ? version.fingerprint ?? undefined : undefined,
      });
      return;
    }
    if (answer.kind === 'ok' && answer.status === 'failed') {
      settle(documentId, { kind: 'reconciled', status: 'failed' });
      return;
    }
    // Running, still unknown, unreachable or gone: hold. A second write would be a
    // guess about whether the first one landed.
    settle(documentId, { kind: 'reconciled', status: 'outcome_unknown' });
  }

  async function pump(documentId: string) {
    const current = view(documentId);
    if (!current) return;
    const state = machineFor(documentId);
    if (state.awaitingReconcile) {
      await reconcile(documentId);
      return;
    }
    const plan = planSubmit({ ...state, ...current }, newOperationId());
    if (plan.kind === 'send') {
      await dispatch(documentId, plan.write);
      return;
    }
    if (plan.kind === 'coalesce') {
      machines.current.set(documentId, setQueued(state, plan.queued));
      return;
    }
    if (plan.kind === 'blocked') {
      store().setSaveState(documentId, { phase: 'blocked', detail: plan.reason });
    }
  }

  // The debounce is armed per document and only re-armed when *that* document's
  // text changes. A cleanup that cleared every timer would let one document's
  // response — or any caret movement, which writes selection into the store — cancel
  // another document's pending save.
  useEffect(() => {
    if (!enabled) {
      // Disarm, do not merely stop arming: a debounce that was already running has
      // to be cancelled, or a pause only takes effect after it fires.
      for (const documentId of [...armed.current.keys()]) {
        armed.current.delete(documentId);
        clearTimer(`${documentId}:debounce`);
      }
      return;
    }
    for (const draft of documents) {
      const documentId = draft.documentId;
      const key = `${documentId}:debounce`;
      const state = machineFor(documentId);
      const entry = armed.current.get(documentId);
      const disarm = () => {
        armed.current.delete(documentId);
        clearTimer(key);
      };

      if (!draft.dirty) {
        disarm();
        if (!state.inFlight) machines.current.delete(documentId);
        continue;
      }
      if (
        state.inFlight ||
        state.awaitingReconcile ||
        state.status === 'conflict' ||
        state.status === 'retrying'
      ) {
        disarm();
        continue;
      }
      if (entry && entry.text === draft.draft) continue;

      armed.current.set(documentId, { text: draft.draft, at: Date.now() + delayMs });
      schedule(key, Date.now() + delayMs, () => {
        armed.current.delete(documentId);
        void pump(documentId);
      });
    }
  });

  useEffect(
    () => () => {
      for (const key of [...timers.current.keys()]) clearTimer(key);
      machines.current.clear();
    },
    [],
  );
}

function outcomeOf(result: Awaited<ReturnType<typeof saveDocument>>): WriteOutcome {
  switch (result.kind) {
    case 'ok':
      return { kind: 'ok', fingerprint: result.fingerprint, replayed: result.replayed };
    case 'conflict':
      return { kind: 'conflict', message: result.message };
    case 'outcome-unknown':
      return { kind: 'outcome-unknown', operationId: result.operationId, message: result.message };
    case 'unauthorized':
      return { kind: 'unauthorized' };
    default:
      return { kind: 'failed', detail: result.detail };
  }
}

function outcomeNote(outcome: WriteOutcome): Partial<SaveState> {
  if (outcome.kind === 'conflict') return { detail: 'conflict' };
  if (outcome.kind === 'failed') return { detail: outcome.detail };
  if (outcome.kind === 'outcome-unknown') return { detail: 'outcome-unknown' };
  if (outcome.kind === 'unauthorized') return { detail: 'unauthorized' };
  return {};
}
