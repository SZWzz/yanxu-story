import { useEffect, useRef } from 'react';
import type { ChangeSet } from '@codemirror/state';

import {
  beginWrite,
  initialSaveState,
  planSubmit,
  planWriteResult,
  setQueued,
  type PendingWrite,
  type SaveMachineState,
  type WriteOutcome,
  type WriteResult,
} from '../domain/autosave';
import { planPromotionSettlement } from '../domain/markerInsertions';
import { promotionFor, type ReceiptPhase } from '../domain/storySyncReceipt';
import {
  fetchDocumentOperation,
  fetchDocumentVersion,
  fetchStoryReceipt,
  newOperationId,
  saveDocument,
  type ReceiptResult,
} from '../services/documents';
import { invalidateChapterReadByPath } from '../state/chapterReadVersions';
import { useDocumentsStore, type SaveState } from '../state/documents';
import { useStorySyncNoticeStore } from '../state/storySync';

/**
 * The autosave executor (T12): timers and fetches live here, every decision comes
 * from `domain/autosave`. That split is what makes the two properties testable —
 * at most one write per document in flight, and a late response can never mark
 * newer input as saved.
 *
 * Plan B Task 5 Step 6 adds one more responsibility: a successful save's `story_receipt`
 * is settled here, *before* the save machine is allowed to call anything clean, and the
 * manual Save button / Ctrl+S go through this same executor so one document can never
 * have two writes on the wire.
 */

export interface AutosaveOptions {
  projectId: string;
  /** Idle time before a draft goes out; from `GET /api/config` (`autosaveDelayMs`). */
  delayMs: number;
  /** Paused while the author resolves a conflict, so the machine cannot race them. */
  enabled?: boolean;
  /** Triggered immediately on HTTP 409 so remote state is pulled without waiting for polling. */
  onConflict?: (documentId: string) => void;
}

/**
 * 一次已被证明落盘的正文写入会移动该章的服务端状态，章节面板必须重读。
 * 未登记路径时 `invalidateChapterReadByPath` 明确 no-op —— 不在猜章节。
 */
function noteChapterBodySaved(projectId: string, documentId: string): void {
  const path = useDocumentsStore.getDraft(documentId)?.path;
  if (path) invalidateChapterReadByPath(projectId, path);
}

/** What one manual save actually did, in the author's terms. */
export type ManualSaveOutcome =
  | { kind: 'saved'; replayed: boolean; receiptPhase: ReceiptPhase }
  | { kind: 'queued' }
  | { kind: 'no-changes' }
  | { kind: 'blocked'; reason: string }
  | { kind: 'conflict' }
  | { kind: 'unknown' }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export type PumpOutcome =
  | { kind: 'idle' }
  | { kind: 'queued' }
  | { kind: 'blocked'; reason: string }
  | { kind: 'settled'; outcome: WriteOutcome };

/**
 * 「重新查询」能得出的三种结论（B02）。未结算就绝不假装成功：
 * `held` 是可以再查的待处理，`conflict` 需要作者裁决。
 */
export type SyncHoldResolution =
  | { kind: 'resolved'; reason: string }
  | { kind: 'held'; reason: string }
  | { kind: 'conflict'; reason: string };

interface ExecutorHandle {
  saveNow: (documentId: string) => Promise<ManualSaveOutcome>;
  isInFlight: (documentId: string) => boolean;
  resolveHold: (documentId: string) => Promise<SyncHoldResolution>;
}

/**
 * The single registration point for the live executor, so `DocumentDock`'s Save button and
 * Ctrl+S reach the *same* machine the debounce uses instead of minting a second write.
 * Kept behind a getter rather than exported state: only one dock renders `useAutosave`, and
 * a manual save with no executor is an honest failure, not a silent direct write.
 */
let activeExecutor: ExecutorHandle | null = null;

export function manualSave(documentId: string): Promise<ManualSaveOutcome> {
  if (!activeExecutor) return Promise.resolve({ kind: 'failed', detail: 'no-executor' });
  return activeExecutor.saveNow(documentId);
}

/**
 * 作者点「重新查询」时唯一允许的同步恢复入口：只读回执，经同一个 promotion 规划器结算
 * 一次（B02）。它**不**发新写入；没有 executor（没有打开的文稿）时明确返回 held。
 */
export async function resolveDocumentSyncHold(documentId: string): Promise<SyncHoldResolution> {
  if (!activeExecutor) return { kind: 'held', reason: 'no-executor' };
  return activeExecutor.resolveHold(documentId);
}

/** Test seam: forget the registered executor (a real unmount already does this). */
export function forgetSaveExecutor() {
  activeExecutor = null;
}

export function useAutosave({ projectId, delayMs, enabled = true, onConflict }: AutosaveOptions) {
  // The hook subscribes rather than accepting a snapshot: a stale `documents` array
  // is how an autosave silently stops following the author's typing.
  const documents = useDocumentsStore((state) => state.openDocuments);
  const conflictsById = useDocumentsStore((state) => state.conflictsById);
  const conflictFor = useDocumentsStore((state) => state.conflictFor);
  const machines = useRef(new Map<string, SaveMachineState>());
  const conflictBaseRef = useRef(new Map<string, string | null>());
  const prevConflictsRef = useRef(new Set<string>());
  const boundProjects = useRef(new Map<string, string>());
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  const armed = useRef(new Map<string, { text: string; at: number }>());
  const config = useRef({ projectId, delayMs, enabled, onConflict: undefined as AutosaveOptions['onConflict'] });
  config.current = { projectId, delayMs, enabled, onConflict };

  function clearResolvedConflict(documentId: string): boolean {
    const state = machines.current.get(documentId);
    if (!state || state.status !== 'conflict') return false;
    const draft = useDocumentsStore.getDraft(documentId);
    if (!draft) {
      machines.current.delete(documentId);
      conflictBaseRef.current.delete(documentId);
      return true;
    }
    const hadConflictBase = conflictBaseRef.current.has(documentId);
    const conflictBase = conflictBaseRef.current.get(documentId);
    const snapshot = store();
    const stillConflicted = Boolean(snapshot.conflictsById[documentId]) || snapshot.conflictFor === documentId;
    const conflictCleared = prevConflictsRef.current.has(documentId) && !stillConflicted;
    const baseChanged = hadConflictBase && draft.baseFingerprint !== conflictBase;
    if (conflictCleared || baseChanged) {
      machines.current.delete(documentId);
      conflictBaseRef.current.delete(documentId);
      if (snapshot.saveStates[documentId]?.phase === 'conflict') {
        snapshot.setSaveState(documentId, { phase: 'idle', detail: null });
      }
      return true;
    }
    return false;
  }

  // An accepted operation keeps its project even while the visible workspace changes.
  function projectFor(documentId: string): string {
    return useDocumentsStore.getDraft(documentId)?.projectId ?? boundProjects.current.get(documentId) ?? config.current.projectId;
  }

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
  async function dispatch(
    documentId: string,
    pending: Pick<PendingWrite, 'content' | 'baseFingerprint'> & { operationId?: string | null },
  ): Promise<{ outcome: WriteOutcome; result: WriteResult | null }> {
    const writeProjectId = projectFor(documentId);
    boundProjects.current.set(documentId, writeProjectId);
    const write: PendingWrite = {
      documentId,
      content: pending.content,
      baseFingerprint: pending.baseFingerprint,
      operationId: pending.operationId ?? newOperationId(),
    };
    // Bind the write to the exact buffer generation it carries *before* the request goes
    // out: a response may only be merged into the snapshot it was computed from.
    store().captureSentSnapshot(documentId, write.content);
    const state = beginWrite(machineFor(documentId), write);
    machines.current.set(documentId, state);
    setPhase(documentId, state);

    let outcome: WriteOutcome;
    try {
      outcome = outcomeOf(
        await saveDocument(writeProjectId, {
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
    return { outcome, result: settle(documentId, outcome, write) };
  }

  /**
   * §1.4 的第一步：保存成功之后，**先**把回执里的 promotion 结算掉，再让保存状态机说话。
   * 顺序反了就会出现"已保存但正文里还没有 marker"的窗口。
   */
  function promote(
    documentId: string,
    outcome: WriteOutcome,
    sent: PendingWrite,
  ):
    | { kind: 'none' }
    | { kind: 'settled'; draft: string; fingerprint: string }
    | { kind: 'held'; promotionId: string; codes: string[]; authorFingerprint: string; sentContent: string } {
    if (outcome.kind !== 'ok' || !outcome.storySync) return { kind: 'none' };
    const promotion = promotionFor(outcome.storySync, documentId);
    if (!promotion) return { kind: 'none' };
    const draft = useDocumentsStore.getDraft(documentId);
    if (!draft) return { kind: 'none' };

    const settlement = planPromotionSettlement({
      receipt: promotion,
      sentContent: sent.content,
      currentDraft: draft.draft,
      localChanges: draft.localChanges,
      // The plan was computed against the author's own saved snapshot, so that is the
      // hash it has to be checked against — never the promoted one.
      expectedSourceFingerprint: outcome.authorFingerprint,
      appliedPromotionIds: store().appliedPromotionIds[documentId],
    });

    if (settlement.kind === 'noop') return { kind: 'none' };
    if (settlement.kind === 'hold') {
      return {
        kind: 'held',
        promotionId: settlement.promotionId,
        codes: settlement.problems.map((problem) => problem.code),
        authorFingerprint: outcome.authorFingerprint,
        sentContent: sent.content,
      };
    }

    store().applySyncSettlement(documentId, {
      sentContent: sent.content,
      promotedContent: settlement.promotedContent,
      draft: settlement.draft,
      fingerprint: settlement.fingerprint,
      promotionId: settlement.promotionId,
      editorChanges: settlement.editorChanges as ChangeSet | null,
    });
    return { kind: 'settled', draft: settlement.draft, fingerprint: settlement.fingerprint };
  }

  /**
   * "后端报了字段"不等于作者看得见（§0）：把这份回执的同步状态放进按 project/document
   * 键的有界通知里。`held` 由**客户端**判定（服务端说 synced，但本机合并不进去），
   * 所以它必须能盖过回执自己的相位。
   */
  function noteReceipt(documentId: string, outcome: WriteOutcome, held: boolean) {
    if (outcome.kind !== 'ok') return;
    const draft = useDocumentsStore.getDraft(documentId);
    if (!draft) return;
    const notices = useStorySyncNoticeStore.getState();
    const projectId = projectFor(documentId);
    if (!held && (outcome.receiptPhase === 'none' || outcome.receiptPhase === 'synced')) {
      notices.dismissStorySync(projectId, documentId);
      return;
    }
    const promotion = promotionFor(outcome.storySync, documentId);
    notices.noteStorySync({
      projectId,
      documentId,
      path: draft.path,
      operationId: outcome.storySync?.authorOperationId ?? '',
      promotionId: promotion?.promotionId ?? null,
      phase: held ? 'held' : outcome.receiptPhase,
      status: outcome.storySync?.status ?? '',
      needsDecision: outcome.storySync?.needsDecision ?? [],
      warnings: outcome.storySync?.warnings ?? [],
      blockedDependency: outcome.storySync?.blockedDependency ?? null,
      promotionStatus: promotion?.status ?? null,
      savedOk: true,
    });
  }

  function settle(documentId: string, outcome: WriteOutcome, sent?: PendingWrite): WriteResult | null {
    const current = view(documentId);
    if (!current) {
      // The document closed while the request was out: nothing to report to.
      machines.current.delete(documentId);
      return null;
    }
    const snapshot = sent ?? machineFor(documentId).inFlight ?? undefined;
    const promotion = snapshot
      ? promote(documentId, outcome, snapshot)
      : ({ kind: 'none' } as const);
    noteReceipt(documentId, outcome, promotion.kind === 'held');

    if (promotion.kind === 'held') {
      // The author's write landed; the promotion did not. So the base advances to the
      // *author's* fingerprint — and only when the buffer still holds what was sent, or
      // the newest typing would be given a version that was never written.
      const after = useDocumentsStore.getDraft(documentId);
      if (after && after.draft === promotion.sentContent) {
        store().markSaved(documentId, promotion.authorFingerprint);
      } else {
        store().rebaseVersion(documentId, promotion.authorFingerprint);
      }
      // Last, so the blocked phase is not overwritten by the "saved" state above.
      store().applySyncHold(documentId, {
        promotionId: promotion.promotionId,
        codes: promotion.codes,
        operationId: snapshot?.operationId ?? null,
        projectId: projectFor(documentId),
        documentId,
        sentGeneration: useDocumentsStore.getDraft(documentId)?.revision ?? null,
        sentContent: promotion.sentContent,
      });
      // 作者的正文写入已经落盘（只是 promotion 未结算），章节面板仍需重读正文。
      noteChapterBodySaved(projectFor(documentId), documentId);
      machines.current.set(documentId, {
        ...machineFor(documentId),
        inFlight: null,
        queued: null,
        status: 'idle',
        attempts: 0,
        nextAttemptAt: null,
      });
      return null;
    }

    if (promotion.kind === 'settled') {
      // The atomic settlement already wrote base/draft/fingerprint/save-state; the machine
      // is planned against the merged buffer so a queued write carries it.
      current.draft = promotion.draft;
      current.baseFingerprint = promotion.fingerprint;
    }
    const result = planWriteResult(machineFor(documentId), { ...current, outcome, now: Date.now() });
    machines.current.set(documentId, result.next);
    if (outcome.kind === 'conflict') {
      conflictBaseRef.current.set(documentId, current.baseFingerprint);
      config.current.onConflict?.(documentId);
    } else if (result.next.status !== 'conflict') {
      conflictBaseRef.current.delete(documentId);
    }

    if (promotion.kind === 'settled') {
      // Deliberately no `markSaved`: `baseContent` must stay the server-saved promoted
      // text, and `markSaved` would rewrite it to whatever the buffer holds now.
      noteChapterBodySaved(projectFor(documentId), documentId);
    } else if (result.markSaved) {
      store().markSaved(documentId, result.markSaved.fingerprint);
      noteChapterBodySaved(projectFor(documentId), documentId);
    } else {
      setPhase(documentId, result.next, outcomeNote(outcome));
    }
    if (result.rebasedFingerprint && promotion.kind === 'none') {
      // The file is now at the version our own write produced; the next write has to
      // claim that one or it conflicts with itself.
      store().rebaseVersion(documentId, result.rebasedFingerprint);
    }

    if (result.dispatch) {
      void dispatch(documentId, result.dispatch);
      return result;
    }
    if (result.retryWith) {
      schedule(`${documentId}:retry`, result.next.nextAttemptAt ?? Date.now(), () => {
        const draft = useDocumentsStore.getDraft(documentId);
        if (!draft) return;
        if (sent && draft.draft === sent.content) {
          void dispatch(documentId, sent);
        } else {
          void pump(documentId, projectFor(documentId));
        }
      });
      return result;
    }
    if (result.recheck) {
      schedule(`${documentId}:recheck`, result.recheck.at, () => {
        void reconcile(documentId);
      });
      return result;
    }
    if (result.next.awaitingReconcile) {
      // The write's own outcome is unresolved, so ask the journal once right away.
      // A "still running" answer comes back as `recheck`, which is what keeps this
      // from becoming a hot loop.
      void reconcile(documentId);
      return result;
    }
    // Still dirty and nothing in flight: keep going until the buffer is saved.
    if (!result.markSaved && result.next.status === 'idle' && !result.next.inFlight) {
      const after = useDocumentsStore.getDraft(documentId);
      if (after?.dirty) void pump(documentId, projectFor(documentId));
    }
    return result;
  }

  /**
   * receipt-first 恢复（B02）：先读服务端持久化的回执，再用**同一个** promotion 规划器
   * 结算。只拿 fingerprint 不足以解除冻结；相位不是 synced、身份不符、旧 hold 缺 operation、
   * 或规划器要求作者裁决时，一律保持冻结且零写入。
   */
  async function resolveHold(documentId: string): Promise<SyncHoldResolution> {
    const hold = store().syncHolds[documentId];
    if (!hold) return { kind: 'resolved', reason: 'no-hold' };
    if (
      !hold.operationId
      || hold.projectId !== config.current.projectId
      || hold.documentId !== documentId
    ) {
      // 旧 hold 或身份对不上：只保留与比较，绝不据此提升 base。
      return { kind: 'held', reason: 'hold-identity-unverified' };
    }
    let answer: ReceiptResult;
    try {
      answer = await fetchStoryReceipt(hold.projectId, documentId, hold.operationId);
    } catch {
      return { kind: 'held', reason: 'requery-unreachable' };
    }
    if (answer.kind !== 'ok') return { kind: 'held', reason: `receipt-${answer.kind}` };
    if (answer.phase !== 'synced') return { kind: 'held', reason: `phase-${answer.phase}` };

    const draft = useDocumentsStore.getDraft(documentId);
    if (!draft) return { kind: 'held', reason: 'document-closed' };
    // 没有可证明的本地基础指纹就不能结算：宁可不提升，也不猜一个版本。
    if (draft.baseFingerprint === null) return { kind: 'held', reason: 'base-fingerprint-unknown' };
    const receipt = promotionFor(answer.receipt, documentId);
    if (!receipt) return { kind: 'held', reason: 'no-promotion-for-document' };

    const plan = planPromotionSettlement({
      receipt,
      sentContent: hold.sentContent ?? '',
      currentDraft: draft.draft,
      localChanges: draft.localChanges,
      expectedSourceFingerprint: draft.baseFingerprint,
      appliedPromotionIds: store().appliedPromotionIds[documentId],
    });

    if (plan.kind === 'noop') {
      // 回执重复到达（或本来就已应用）：只解除冻结，不动 base/buffer/dedup。
      store().clearSyncHold(documentId);
      store().setSaveState(documentId, { phase: 'idle', detail: null });
      return { kind: 'resolved', reason: 'already-applied' };
    }
    if (plan.kind === 'hold') {
      const codes = plan.problems.map((problem) => problem.code);
      store().applySyncHold(documentId, { ...hold, codes });
      const needsAuthor = codes.some(
        (code) => code === 'local_chain_mismatch' || code === 'change_mapping_mismatch',
      );
      return { kind: needsAuthor ? 'conflict' : 'held', reason: 'plan-hold' };
    }
    store().applySyncSettlement(documentId, {
      sentContent: hold.sentContent ?? '',
      promotedContent: plan.promotedContent,
      draft: plan.draft,
      fingerprint: plan.fingerprint,
      promotionId: plan.promotionId,
      editorChanges: plan.editorChanges as ChangeSet | null,
    });
    store().clearSyncHold(documentId);
    store().setSaveState(documentId, { phase: 'idle', detail: null });
    return { kind: 'resolved', reason: 'settled' };
  }

  async function reconcile(documentId: string) {
    const operationId = machineFor(documentId).awaitingReconcile;
    if (!operationId) return;
    let answer: Awaited<ReturnType<typeof fetchDocumentOperation>>;
    try {
      answer = await fetchDocumentOperation(projectFor(documentId), operationId);
    } catch {
      // An unreachable journal says nothing about whether the write landed. Hold, and
      // let the backoff ladder schedule the next look.
      settle(documentId, { kind: 'reconciled', status: 'outcome_unknown' });
      return;
    }
    if (answer.kind === 'ok' && answer.status === 'applied') {
      const version = await fetchDocumentVersion(projectFor(documentId), documentId);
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

  async function pump(documentId: string, permittedProject = config.current.projectId): Promise<PumpOutcome> {
    if (projectFor(documentId) !== permittedProject) return { kind: 'blocked', reason: 'project-mismatch' };
    clearResolvedConflict(documentId);
    const fullDraft = useDocumentsStore.getDraft(documentId);
    if (fullDraft?.truncated) {
      store().setSaveState(documentId, { phase: 'blocked', detail: 'truncated' });
      return { kind: 'blocked', reason: 'truncated' };
    }
    const current = view(documentId);
    if (!current) return { kind: 'idle' };
    // A receipt that could not be settled freezes queued dispatch: sending a write from a
    // base the promotion is about to move would be a guess (§1.4).
    const hold = store().syncHolds[documentId];
    if (hold) {
      store().setSaveState(documentId, { phase: 'blocked', detail: 'story-sync-pending' });
      return { kind: 'blocked', reason: 'story-sync-pending' };
    }
    const state = machineFor(documentId);
    if (state.awaitingReconcile) {
      await reconcile(documentId);
      return { kind: 'settled', outcome: { kind: 'reconciled', status: 'outcome_unknown' } };
    }
    const plan = planSubmit({ ...state, ...current }, newOperationId());
    if (plan.kind === 'send') {
      const { outcome } = await dispatch(documentId, plan.write);
      return { kind: 'settled', outcome };
    }
    if (plan.kind === 'coalesce') {
      machines.current.set(documentId, setQueued(state, plan.queued));
      return { kind: 'queued' };
    }
    if (plan.kind === 'blocked') {
      store().setSaveState(documentId, { phase: 'blocked', detail: plan.reason });
      return { kind: 'blocked', reason: plan.reason };
    }
    return { kind: 'idle' };
  }

  /**
   * The manual path (Save button, Ctrl+S). It does **not** write directly: it plans
   * through the same machine, so a document with a write already on the wire joins that
   * one instead of starting a second.
   */
  async function saveNow(documentId: string): Promise<ManualSaveOutcome> {
    const draft = useDocumentsStore.getDraft(documentId);
    if (!draft) return { kind: 'failed', detail: 'not-open' };
    if (draft.truncated) return { kind: 'blocked', reason: 'truncated' };
    if (projectFor(documentId) !== config.current.projectId) return { kind: 'blocked', reason: 'project-mismatch' };
    if (store().syncHolds[documentId]) return { kind: 'blocked', reason: 'story-sync-pending' };
    clearResolvedConflict(documentId);

    const state = machineFor(documentId);
    if (state.awaitingReconcile) return { kind: 'unknown' };
    if (!draft.dirty) {
      // That exact text may still be on its way out.
      if (state.inFlight && state.inFlight.content === draft.draft) return { kind: 'queued' };
      return { kind: 'no-changes' };
    }
    if (draft.baseFingerprint === null || draft.baseFingerprint === '') {
      // §5.1: no version to compare against means no write, not a blind overwrite.
      return { kind: 'blocked', reason: 'no-version' };
    }
    if (state.status === 'conflict' && !state.inFlight) return { kind: 'conflict' };

    const outcome = await pump(documentId);
    // A hold created by *this* save is part of its result, not a separate silent state.
    if (store().syncHolds[documentId]) return { kind: 'blocked', reason: 'story-sync-pending' };
    switch (outcome.kind) {
      case 'queued':
        return { kind: 'queued' };
      case 'idle':
        return { kind: 'no-changes' };
      case 'blocked':
        return { kind: 'blocked', reason: outcome.reason };
      default:
        return manualOutcomeOf(outcome.outcome);
    }
  }

  // The dock's Save button and Ctrl+S reach this instance, and only this one.
  useEffect(() => {
    const handle: ExecutorHandle = {
      saveNow,
      isInFlight: (documentId) => machineFor(documentId).inFlight !== null,
      resolveHold,
    };
    activeExecutor = handle;
    return () => {
      if (activeExecutor === handle) activeExecutor = null;
    };
  });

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
      clearResolvedConflict(documentId);
      const state = machineFor(documentId);
      const entry = armed.current.get(documentId);
      const disarm = () => {
        armed.current.delete(documentId);
        clearTimer(key);
      };

      if (projectFor(documentId) !== projectId) { disarm(); continue; }
      if (draft.truncated) { disarm(); continue; }

      if (!draft.dirty) {
        disarm();
        if (!state.inFlight) machines.current.delete(documentId);
        continue;
      }
      if (
        state.inFlight ||
        state.awaitingReconcile ||
        state.status === 'conflict' ||
        state.status === 'retrying' ||
        store().syncHolds[documentId]
      ) {
        disarm();
        continue;
      }
      if (entry && entry.text === draft.draft) continue;

      armed.current.set(documentId, { text: draft.draft, at: Date.now() + delayMs });
      schedule(key, Date.now() + delayMs, () => {
        armed.current.delete(documentId);
        void pump(documentId, projectFor(documentId));
      });
    }
    const nextConflicts = new Set(Object.keys(conflictsById));
    if (conflictFor) nextConflicts.add(conflictFor);
    prevConflictsRef.current = nextConflicts;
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
      // All four stay: the receipt half of a save is a separate state from the author's
      // own write, and collapsing it to "fingerprint + replayed" loses exactly that.
      return {
        kind: 'ok',
        fingerprint: result.fingerprint,
        authorFingerprint: result.authorFingerprint,
        replayed: result.replayed,
        storySync: result.storySync,
        receiptPhase: result.receiptPhase,
      };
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

function manualOutcomeOf(outcome: WriteOutcome): ManualSaveOutcome {
  switch (outcome.kind) {
    case 'ok':
      return { kind: 'saved', replayed: outcome.replayed, receiptPhase: outcome.receiptPhase };
    case 'conflict':
      return { kind: 'conflict' };
    case 'outcome-unknown':
    case 'reconciled':
      return { kind: 'unknown' };
    case 'unauthorized':
      return { kind: 'unauthorized' };
    default:
      return { kind: 'failed', detail: outcome.detail };
  }
}

function outcomeNote(outcome: WriteOutcome): Partial<SaveState> {
  if (outcome.kind === 'conflict') return { detail: 'conflict' };
  if (outcome.kind === 'failed') return { detail: outcome.detail };
  if (outcome.kind === 'outcome-unknown') return { detail: 'outcome-unknown' };
  if (outcome.kind === 'unauthorized') return { detail: 'unauthorized' };
  return {};
}
