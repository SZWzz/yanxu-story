import { create } from 'zustand';
import { ChangeSet } from '@codemirror/state';

import { textStats } from '../domain/markdown';
import { useLayoutStore } from './layout';

/**
 * The one owner of document editing state (main plan §3.2: 只保留一个编辑器状态所有者，
 * 不为放大再创建一份编辑器). Both the docked and maximized surfaces read from here,
 * so collapsing the panel cannot discard a draft, a selection or a scroll position.
 *
 * Drafts deliberately live outside the server query cache (§5.1): a local edit is
 * not a fetched resource and must not be evicted by a refetch.
 */

export interface DocumentDescriptor {
  /** Set by the document reader; optional for older in-memory buffers. Never infer from a path. */
  projectId?: string;
  documentId: string;
  path: string;
  content: string;
  fingerprint: string;
  /** True when the backend truncated content at the 2MB safety cap. */
  truncated?: boolean;
}

export interface EvidenceSelection {
  start: number;
  end: number;
  quote: string;
  /** SHA-256 content fingerprint of the chapter revision that owns this evidence. */
  expectedFingerprint?: string;
}

export interface OpenPathRequest {
  /** The same relative path can denote unrelated manuscripts in different projects. */
  projectId?: string;
  path: string;
  token: number;
  selection?: EvidenceSelection;
  /** Target 1-based line number when jumping from search results. */
  line?: number;
}

export interface EditorSelectionRequest {
  documentId: string;
  start: number;
  end: number;
  line?: number;
  token: number;
}

/**
 * One real editor transaction (Plan B Task 5 Step 3). `changes` is CodeMirror's own
 * ChangeSet from `update.changes`; `beforeText`/`afterText` are the document on both
 * sides of it. `programmatic` marks a whole-document replacement the app made itself
 * (an Agent result, an accepted server version) — there is no author transaction there,
 * so a local→server merge must not pretend it can map through it.
 */
export interface DocumentEdit {
  changes: ChangeSet;
  beforeText: string;
  afterText: string;
  programmatic: boolean;
}

/** The snapshot a write was sent from, with the buffer generation it belonged to. */
export interface SentSnapshot {
  content: string;
  revision: number;
}

export interface DocumentDraft extends DocumentDescriptor {
  draft: string;
  baseContent: string;
  /**
   * The server version this draft forks from. Null means "unknown": after the
   * author keeps a local copy over a newer server one, nothing may be written
   * until a fresh version is fetched (§5.1 无版本信息不能强行保存).
   */
  baseFingerprint: string | null;
  dirty: boolean;
  selection: { start: number; end: number } | null;
  scrollTop: number;
  /**
   * Monotonic per-document generation of the buffer. A response may only settle the
   * generation it actually saw; anything newer must go through the merge.
   */
  revision: number;
  /**
   * The proven `sentContent → draft` mapping, or `null` when no such mapping exists.
   * `null` is not a failure: it is the honest answer for a programmatic whole-document
   * replacement, and it is what forces the promotion path into `conflict` instead of
   * guessing by text similarity.
   */
  localChanges: ChangeSet | null;
  /** The exact text and generation the last write went out with. */
  sentSnapshot: SentSnapshot | null;
}

/** What the save machine currently knows about one document (UI projection). */
export interface SaveState {
  phase: 'idle' | 'saving' | 'retrying' | 'conflict' | 'unknown' | 'blocked';
  detail: string | null;
  attempt: number;
  savedAt: string | null;
}

export type SaveStatePatch = Partial<Omit<SaveState, 'phase'>> & { phase: SaveState['phase'] };

export interface RemoteVersion {
  content: string;
  fingerprint: string;
}

export interface RemoteConflict {
  documentId: string;
  path: string;
  remote: RemoteVersion;
}

/**
 * The minimal change the editor should apply for a settled promotion. The component only
 * applies it when the document still equals `beforeText`, confirms silently when it
 * already equals `afterText`, and reports a conflict otherwise (Plan B Task 7 Step 1).
 */
export interface EditorEditRequest {
  documentId: string;
  token: number;
  beforeText: string;
  afterText: string;
  changes: ChangeSet;
}

/** Everything a settled promotion changes, applied by the store in one `set`. */
export interface SyncSettlementPayload {
  /** The exact text this save sent — the source of the server change set. */
  sentContent: string;
  /** The text the server actually saved after the promotion; the next base. */
  promotedContent: string;
  /** What the buffer should hold afterwards (equal to promotedSent when nothing changed). */
  draft: string;
  /** The promoted fingerprint: the version the next conditional write must claim. */
  fingerprint: string;
  promotionId: string;
  /** Null when the whole-document write-back is the only way to get there. */
  editorChanges: ChangeSet | null;
}

/**
 * A receipt that could not be settled: the buffer and the base both stay untouched, no
 * further write may go out for this document, and the author is shown why.
 *
 * B02：除了稳定 code，还保留被冻结那次写入的**身份**，供只读回执查询核对。
 * 旧 hold 可以缺这些字段：缺了就只能显示与比较，不得据此提升 base，也不得新发写入。
 */
export interface SyncHold {
  promotionId: string;
  codes: string[];
  /** 该写入的 operation id；作者操作号，也是重查键。 */
  operationId?: string | null;
  projectId?: string | null;
  documentId?: string | null;
  /** 该写入携带的缓冲区 generation（诊断与比较用，不作为提升依据）。 */
  sentGeneration?: number | null;
  /** 该写入发出的正文；重新规划 promotion 时的 sentContent。 */
  sentContent?: string | null;
}

interface DocumentsState {
  openDocuments: DocumentDraft[];
  activeDocumentId: string | null;
  saveStates: Record<string, SaveState>;
  /** A server version parked for comparison; null once the author decides. */
  remoteVersions: Record<string, RemoteVersion | null>;
  /** Per-document conflicts so switching tabs never leaks another tab's alert. */
  conflictsById: Record<string, RemoteConflict>;
  /** Derived backward-compatible selector for single-conflict consumers. */
  conflictFor: string | null;
  /** A pending "show me this path" ask from another panel; the token makes a repeat fire again. */
  openRequest: OpenPathRequest | null;
  openRequestSequence: number;
  editorSelectionRequest: EditorSelectionRequest | null;
  /** Per-document minimal-change request produced by a settled promotion. */
  editorEditRequests: Record<string, EditorEditRequest>;
  editorRequestSequence: number;
  /** Promotion ids already applied per document: a re-delivered receipt is a no-op. */
  appliedPromotionIds: Record<string, string[]>;
  /** Receipts that could not be settled; while one exists, no write may go out. */
  syncHolds: Record<string, SyncHold>;
  /**
   * A locally recovered draft the author has not accepted yet. It is never
   * applied on its own: the server version may have moved on while the browser
   * was closed (§5.1 不覆盖人工未保存内容 works in both directions).
   */
  recoveryPrompt: { documentId: string; draft: string; savedAt: string } | null;

  reset: () => void;
  openDocument: (descriptor: DocumentDescriptor) => void;
  /**
   * Another panel asks the document workspace to show a path (T18: the story face's
   * "open the document that holds this setting"). Only the dock consumes it — opening a
   * document has one owner, so a request cannot grow a second load/recovery path.
   */
  requestOpenPath: (path: string, target?: EvidenceSelection | { line: number }, projectId?: string) => void;
  clearOpenRequest: (token: number) => void;
  requestEditorSelection: (documentId: string, range: { start: number; end: number; line?: number }, token: number) => void;
  clearEditorSelectionRequest: (documentId: string, token: number) => void;
  setActive: (documentId: string) => void;
  /**
   * Records a buffer change. Pass the editor's real transaction when there is one so the
   * local chain stays provable; omit it (or mark it `programmatic`) for a whole-document
   * replacement, which deliberately drops the chain.
   */
  updateDraft: (documentId: string, draft: string, edit?: DocumentEdit) => void;
  /**
   * Binds a write to the exact buffer generation it carried and rebases the local chain
   * on it. Returns null when the buffer no longer holds `content` — the caller must not
   * pretend that write's response can be merged into something it never saw.
   */
  captureSentSnapshot: (documentId: string, content: string) => SentSnapshot | null;
  /**
   * Settles one promotion **atomically**: baseContent, draft, baseFingerprint, the editor
   * request and the receipt dedup list all move in a single `set`. Two writes here would
   * leave a window where the store already says "promoted" while the editor has not
   * received the minimal change yet, and the whole-document effect would win that race.
   */
  applySyncSettlement: (documentId: string, settlement: SyncSettlementPayload) => void;
  /** Records a receipt that must not be applied; freezes further writes for the document. */
  applySyncHold: (documentId: string, hold: SyncHold) => void;
  /** The author re-queried and the server answered; the freeze can be lifted. */
  clearSyncHold: (documentId: string) => void;
  /** The editor consumed (or refused) the promotion request; drop it so it cannot replay. */
  clearEditorEditRequest: (documentId: string, token: number) => void;
  setSelection: (documentId: string, selection: { start: number; end: number } | null) => void;
  setScrollTop: (documentId: string, scrollTop: number) => void;
  markSaved: (documentId: string, fingerprint: string) => void;
  requestClose: (documentId: string, options?: { discard?: boolean }) => 'closed' | 'needs-confirmation';
  applyServerVersion: (
    documentId: string,
    content: string,
    fingerprint: string,
    expectedBaseFingerprint?: string | null,
  ) => 'applied' | 'conflict';
  recoverDraft: (documentId: string, draft: string) => void;
  noteRemoteVersion: (
    documentId: string,
    remote: RemoteVersion,
  ) => 'applied' | 'conflict';
  acceptRemoteVersion: (documentId?: string) => void;
  keepLocalVersion: (documentId?: string) => void;
  /** Syncs a renamed/moved file or folder prefix into already-open tabs. */
  syncPathChange: (oldPath: string, newPath: string) => void;
  /** Marks any open tab matching a trashed file or folder prefix as blocked. */
  markRemoteDeleted: (path: string) => void;
  setSaveState: (documentId: string, patch: SaveStatePatch) => void;
  /** Our own write moved the file: re-point the fork without touching the buffer. */
  rebaseVersion: (documentId: string, fingerprint: string) => void;
  proposeRecovery: (documentId: string, draft: string, savedAt: string) => void;
  acceptRecovery: () => void;
  dismissRecovery: () => void;
  /** Inserts text into the active writable document's draft buffer (never auto-saves). */
  insertTextIntoActiveDocument: (text: string) => { kind: 'inserted'; path: string } | { kind: 'no-document' | 'read-only' };
}

function isDirty(draft: string, baseContent: string): boolean {
  return draft !== baseContent;
}

/** How many promotion ids one document remembers. Re-delivery is rare; unbounded growth is not. */
const APPLIED_PROMOTION_LIMIT = 20;

/** An empty chain that is exactly "this text, unchanged". */
function emptyChain(text: string): ChangeSet {
  return ChangeSet.empty(text.length);
}

/** A record without one key, without mutating the original. */
function withoutKey<T>(record: Record<string, T>, key: string): Record<string, T> {
  if (!(key in record)) return record;
  const next = { ...record };
  delete next[key];
  return next;
}

/**
 * The next generation of one draft after a buffer change.
 *
 * The chain is only extended when the editor's own report agrees with what the store
 * held (`beforeText`) and with what it is being told now (`afterText`). Any other
 * arrival — a plain `updateDraft(id, text)` from a non-editor caller, a whole-document
 * replacement, a stale transaction — makes the mapping unprovable, so it becomes `null`.
 */
function withDraftChange(document: DocumentDraft, draft: string, edit?: DocumentEdit): DocumentDraft {
  const revision = document.revision + 1;
  const provable =
    edit !== undefined
    && !edit.programmatic
    && edit.beforeText === document.draft
    && edit.afterText === draft
    && document.localChanges !== null;
  return {
    ...document,
    draft,
    revision,
    dirty: isDirty(draft, document.baseContent),
    localChanges: provable ? document.localChanges!.compose(edit!.changes) : null,
  };
}

function nextConflictFor(
  conflictsById: Record<string, RemoteConflict>,
  activeDocumentId: string | null,
): string | null {
  if (activeDocumentId && conflictsById[activeDocumentId]) return activeDocumentId;
  const ids = Object.keys(conflictsById);
  return ids.length ? ids[0] : null;
}

function rewritePathPrefix(path: string, oldPath: string, newPath: string): string | null {
  if (path === oldPath) return newPath;
  const prefix = oldPath.endsWith('/') ? oldPath : `${oldPath}/`;
  if (path.startsWith(prefix)) {
    const base = newPath.endsWith('/') ? newPath : `${newPath}/`;
    return `${base}${path.slice(prefix.length)}`;
  }
  return null;
}

const base = create<DocumentsState>()((set, get) => ({
  openDocuments: [],
  activeDocumentId: null,
  recoveryPrompt: null,
  saveStates: {},
  remoteVersions: {},
  conflictsById: {},
  conflictFor: null,
  openRequest: null,
  openRequestSequence: 0,
  editorSelectionRequest: null,
  editorEditRequests: {},
  editorRequestSequence: 0,
  appliedPromotionIds: {},
  syncHolds: {},

  reset: () =>
    set({
      openDocuments: [],
      activeDocumentId: null,
      recoveryPrompt: null,
      saveStates: {},
      remoteVersions: {},
      conflictsById: {},
      conflictFor: null,
      openRequest: null,
      openRequestSequence: 0,
      editorSelectionRequest: null,
      editorEditRequests: {},
      editorRequestSequence: 0,
      appliedPromotionIds: {},
      syncHolds: {},
    }),

  // Older search/quote links don't pass a project. Capture it before a lazy dock can mount elsewhere.
  requestOpenPath: (path, target, projectId = useLayoutStore.getState().activeProjectId ?? undefined) =>
    set((state) => {
      const token = state.openRequestSequence + 1;
      const line = target && 'line' in target ? target.line : undefined;
      const selection = target && !('line' in target) ? target : undefined;
      return {
        openRequestSequence: token,
        openRequest: {
          path,
          token,
          ...(projectId !== undefined ? { projectId } : {}),
          ...(selection ? { selection } : {}),
          ...(line !== undefined ? { line } : {}),
        },
      };
    }),

  clearOpenRequest: (token) => {
    if (get().openRequest?.token === token) set({ openRequest: null });
  },

  requestEditorSelection: (documentId, range, token) =>
    set({ editorSelectionRequest: { documentId, ...range, token } }),

  clearEditorSelectionRequest: (documentId, token) => {
    const request = get().editorSelectionRequest;
    if (request?.documentId === documentId && request.token === token) {
      set({ editorSelectionRequest: null });
    }
  },

  openDocument: (descriptor) => {
    const existing = get().openDocuments.find(
      (document) => document.documentId === descriptor.documentId,
    );
    // Reopening focuses the existing draft; it never reloads over unsaved work.
    if (existing) {
      set({ activeDocumentId: descriptor.documentId });
      return;
    }
    const draft: DocumentDraft = {
      ...descriptor,
      draft: descriptor.content,
      baseContent: descriptor.content,
      baseFingerprint: descriptor.fingerprint,
      dirty: false,
      truncated: descriptor.truncated === true,
      selection: null,
      scrollTop: 0,
      revision: 0,
      // The chain starts empty and relative to what was just read: the buffer equals the
      // snapshot, so an empty ChangeSet of that length is the exact truth.
      localChanges: emptyChain(descriptor.content),
      sentSnapshot: null,
    };
    set({ openDocuments: [...get().openDocuments, draft], activeDocumentId: descriptor.documentId });
  },

  setActive: (documentId) => {
    if (!get().openDocuments.some((document) => document.documentId === documentId)) return;
    set({
      activeDocumentId: documentId,
      conflictFor: nextConflictFor(get().conflictsById, documentId),
    });
  },

  updateDraft: (documentId, draft, edit) =>
    set({
      openDocuments: get().openDocuments.map((document) =>
        document.documentId === documentId ? withDraftChange(document, draft, edit) : document,
      ),
    }),

  captureSentSnapshot: (documentId, content) => {
    const target = get().openDocuments.find((document) => document.documentId === documentId);
    // The caller plans a write from a snapshot it read a moment ago; if the buffer has
    // moved since, this write's response can never be merged and must not be recorded as
    // if it could.
    if (!target || target.draft !== content) return null;
    const snapshot: SentSnapshot = { content, revision: target.revision };
    set({
      openDocuments: get().openDocuments.map((document) =>
        document.documentId === documentId
          ? { ...document, sentSnapshot: snapshot, localChanges: emptyChain(content) }
          : document,
      ),
    });
    return snapshot;
  },

  applySyncSettlement: (documentId, settlement) => {
    const openDocuments = get().openDocuments.map((document) =>
      document.documentId === documentId
        ? {
            ...document,
            // The base is what the server saved after the promotion — never the newest
            // draft. The newest draft is `settlement.draft`, and the dirty flag is the
            // difference between the two.
            baseContent: settlement.promotedContent,
            draft: settlement.draft,
            baseFingerprint: settlement.fingerprint,
            dirty: isDirty(settlement.draft, settlement.promotedContent),
            revision: document.revision + 1,
            // Rebase the local chain on the text the buffer now holds: everything up to
            // here is accounted for by the server's own promoted snapshot.
            localChanges: emptyChain(settlement.draft),
            sentSnapshot: null,
          }
        : document,
    );
    const applied = get().appliedPromotionIds[documentId] ?? [];
    set({
      openDocuments,
      editorEditRequests: settlement.editorChanges
        ? {
            ...get().editorEditRequests,
            [documentId]: {
              documentId,
              token: get().editorRequestSequence + 1,
              beforeText: settlement.sentContent,
              afterText: settlement.draft,
              changes: settlement.editorChanges,
            },
          }
        : get().editorEditRequests,
      editorRequestSequence: settlement.editorChanges
        ? get().editorRequestSequence + 1
        : get().editorRequestSequence,
      appliedPromotionIds: {
        ...get().appliedPromotionIds,
        [documentId]: [...applied, settlement.promotionId].slice(-APPLIED_PROMOTION_LIMIT),
      },
      // The "saved at" state belongs to the same single write as the text: the save
      // machine must not have to fire a second `set` to say so.
      saveStates: {
        ...get().saveStates,
        [documentId]: {
          phase: 'idle',
          detail: null,
          attempt: 0,
          savedAt: new Date().toISOString(),
        },
      },
      syncHolds: withoutKey(get().syncHolds, documentId),
    });
  },

  applySyncHold: (documentId, hold) => {
    if (!get().openDocuments.some((document) => document.documentId === documentId)) return;
    const saveStates = {
      ...get().saveStates,
      [documentId]: { phase: 'blocked' as const, detail: 'story-sync-pending', attempt: 0, savedAt: null },
    };
    set({
      syncHolds: { ...get().syncHolds, [documentId]: hold },
      saveStates,
    });
  },

  clearSyncHold: (documentId) => set({ syncHolds: withoutKey(get().syncHolds, documentId) }),

  clearEditorEditRequest: (documentId, token) => {
    if (get().editorEditRequests[documentId]?.token !== token) return;
    set({ editorEditRequests: withoutKey(get().editorEditRequests, documentId) });
  },

  setSelection: (documentId, selection) =>
    set({
      openDocuments: get().openDocuments.map((document) =>
        document.documentId === documentId ? { ...document, selection } : document,
      ),
    }),

  setScrollTop: (documentId, scrollTop) =>
    set({
      openDocuments: get().openDocuments.map((document) =>
        document.documentId === documentId ? { ...document, scrollTop } : document,
      ),
    }),

  markSaved: (documentId, fingerprint) => {
    set({
      openDocuments: get().openDocuments.map((document) =>
        document.documentId === documentId
          ? {
              ...document,
              baseContent: document.draft,
              baseFingerprint: fingerprint,
              dirty: false,
            }
          : document,
      ),
    });
    get().setSaveState(documentId, { phase: 'idle', savedAt: new Date().toISOString() });
  },

  requestClose: (documentId, options = {}) => {
    const target = get().openDocuments.find((document) => document.documentId === documentId);
    if (!target) return 'closed';
    if (target.dirty && !options.discard) return 'needs-confirmation';

    const saveStates = { ...get().saveStates };
    delete saveStates[documentId];
    const remoteVersions = { ...get().remoteVersions };
    delete remoteVersions[documentId];
    const conflictsById = withoutKey(get().conflictsById, documentId);
    const remaining = get().openDocuments.filter(
      (document) => document.documentId !== documentId,
    );
    const activeDocumentId =
      get().activeDocumentId === documentId
        ? (remaining[remaining.length - 1]?.documentId ?? null)
        : get().activeDocumentId;
    set({
      saveStates,
      remoteVersions,
      conflictsById,
      editorEditRequests: withoutKey(get().editorEditRequests, documentId),
      appliedPromotionIds: withoutKey(get().appliedPromotionIds, documentId),
      syncHolds: withoutKey(get().syncHolds, documentId),
      conflictFor: nextConflictFor(conflictsById, activeDocumentId),
      openDocuments: remaining,
      activeDocumentId,
    });
    if (get().recoveryPrompt?.documentId === documentId) set({ recoveryPrompt: null });
    return 'closed';
  },

  applyServerVersion: (documentId, content, fingerprint, expectedBaseFingerprint) => {
    const target = get().openDocuments.find((document) => document.documentId === documentId);
    if (!target) return 'applied';
    // A dirty local draft wins until the author resolves it (§5.1).
    if (target.dirty) return 'conflict';
    // A read can finish after a save or remote refresh has already advanced this tab.
    // Do not let the older response roll the clean editor back over that newer base.
    if (expectedBaseFingerprint !== undefined && target.baseFingerprint !== expectedBaseFingerprint) {
      return 'conflict';
    }
    set({
      openDocuments: get().openDocuments.map((document) =>
        document.documentId === documentId
          ? {
              ...document,
              content,
              draft: content,
              baseContent: content,
              baseFingerprint: fingerprint,
              dirty: false,
              // A wholesale replacement: whatever chain there was does not describe the
              // text now in the buffer, and pretending it does is how a marker insertion
              // lands in the wrong paragraph.
              revision: document.revision + 1,
              localChanges: emptyChain(content),
            }
          : document,
      ),
    });
    return 'applied';
  },

  recoverDraft: (documentId, draft) => {
    if (!get().openDocuments.some((document) => document.documentId === documentId)) return;
    // Safe because the caller proved baseFingerprint still matches the server:
    // the local text is the newer version, so it becomes the working draft.
    get().updateDraft(documentId, draft);
    set({ recoveryPrompt: null });
  },

  proposeRecovery: (documentId, draft, savedAt) => {
    if (!get().openDocuments.some((document) => document.documentId === documentId)) return;
    set({ recoveryPrompt: { documentId, draft, savedAt } });
  },

  acceptRecovery: () => {
    const prompt = get().recoveryPrompt;
    if (!prompt) return;
    get().recoverDraft(prompt.documentId, prompt.draft);
  },

  dismissRecovery: () => set({ recoveryPrompt: null }),

  insertTextIntoActiveDocument: (text) => {
    const activeId = get().activeDocumentId;
    const doc = activeId ? get().openDocuments.find((item) => item.documentId === activeId) : undefined;
    if (!doc) return { kind: 'no-document' };
    if (doc.truncated) return { kind: 'read-only' };
    const selection = doc.selection;
    let nextDraft: string;
    let nextCursor: number;
    if (selection && selection.end >= selection.start && selection.end <= doc.draft.length) {
      nextDraft = doc.draft.slice(0, selection.start) + text + doc.draft.slice(selection.end);
      nextCursor = selection.start + text.length;
    } else {
      const separator = doc.draft.length === 0 || doc.draft.endsWith('\n\n') ? '' : doc.draft.endsWith('\n') ? '\n' : '\n\n';
      nextDraft = `${doc.draft}${separator}${text}`;
      nextCursor = nextDraft.length;
    }
    set({
      openDocuments: get().openDocuments.map((item) =>
        item.documentId === doc.documentId
          ? { ...withDraftChange(item, nextDraft), selection: { start: nextCursor, end: nextCursor } }
          : item,
      ),
    });
    return { kind: 'inserted', path: doc.path };
  },

  noteRemoteVersion: (documentId, remote) => {
    const outcome = get().applyServerVersion(documentId, remote.content, remote.fingerprint);
    if (outcome === 'applied') {
      const conflictsById = withoutKey(get().conflictsById, documentId);
      set({
        remoteVersions: { ...get().remoteVersions, [documentId]: null },
        conflictsById,
        conflictFor: nextConflictFor(conflictsById, get().activeDocumentId),
      });
      return 'applied';
    }
    const target = get().openDocuments.find((document) => document.documentId === documentId);
    const conflictsById: Record<string, RemoteConflict> = {
      ...get().conflictsById,
      [documentId]: {
        documentId,
        path: target?.path ?? documentId,
        remote,
      },
    };
    // Dirty: the author's text wins until they say otherwise (§5.1).
    set({
      remoteVersions: { ...get().remoteVersions, [documentId]: remote },
      conflictsById,
      conflictFor: documentId,
    });
    return 'conflict';
  },

  acceptRemoteVersion: (targetDocumentId) => {
    const documentId = targetDocumentId ?? get().conflictFor;
    const remote = documentId
      ? get().conflictsById[documentId]?.remote ?? get().remoteVersions[documentId]
      : null;
    if (!documentId || !remote) return;
    const conflictsById = withoutKey(get().conflictsById, documentId);
    set({
      openDocuments: get().openDocuments.map((document) =>
        document.documentId === documentId
          ? {
              ...document,
              content: remote.content,
              draft: remote.content,
              baseContent: remote.content,
              baseFingerprint: remote.fingerprint,
              dirty: false,
              revision: document.revision + 1,
              localChanges: emptyChain(remote.content),
            }
          : document,
      ),
      remoteVersions: { ...get().remoteVersions, [documentId]: null },
      conflictsById,
      conflictFor: nextConflictFor(conflictsById, get().activeDocumentId),
    });
  },

  keepLocalVersion: (targetDocumentId) => {
    const documentId = targetDocumentId ?? get().conflictFor;
    if (!documentId) return;
    const conflictsById = withoutKey(get().conflictsById, documentId);
    set({
      // The local text stays, and the version it may be written against is now
      // unknown on purpose: the next save has to be preceded by a fresh read.
      openDocuments: get().openDocuments.map((document) =>
        document.documentId === documentId ? { ...document, baseFingerprint: null } : document,
      ),
      remoteVersions: { ...get().remoteVersions, [documentId]: null },
      conflictsById,
      conflictFor: nextConflictFor(conflictsById, get().activeDocumentId),
    });
  },

  syncPathChange: (oldPath, newPath) => {
    if (!oldPath || oldPath === newPath) return;
    let changed = false;
    const openDocuments = get().openDocuments.map((document) => {
      const nextPath = rewritePathPrefix(document.path, oldPath, newPath);
      if (nextPath === null) return document;
      changed = true;
      return { ...document, path: nextPath };
    });
    if (!changed) return;
    const conflictsById: Record<string, RemoteConflict> = {};
    for (const [id, entry] of Object.entries(get().conflictsById)) {
      const nextPath = rewritePathPrefix(entry.path, oldPath, newPath);
      conflictsById[id] = nextPath !== null ? { ...entry, path: nextPath } : entry;
    }
    set({ openDocuments, conflictsById });
  },

  markRemoteDeleted: (targetPath) => {
    if (!targetPath) return;
    const nextSaveStates = { ...get().saveStates };
    let changed = false;
    for (const document of get().openDocuments) {
      if (rewritePathPrefix(document.path, targetPath, targetPath) === null) continue;
      nextSaveStates[document.documentId] = {
        phase: 'blocked',
        detail: 'remote-trashed',
        attempt: 0,
        savedAt: null,
      };
      changed = true;
    }
    if (changed) set({ saveStates: nextSaveStates });
  },

  rebaseVersion: (documentId, fingerprint) => {
    set({
      openDocuments: get().openDocuments.map((document) =>
        document.documentId === documentId ? { ...document, baseFingerprint: fingerprint } : document,
      ),
    });
  },

  setSaveState: (documentId, patch) => {
    set({
      saveStates: {
        ...get().saveStates,
        [documentId]: {
          phase: patch.phase,
          detail: patch.detail ?? null,
          attempt: patch.attempt ?? 0,
          savedAt: patch.savedAt ?? null,
        },
      },
    });
  },
}));

export const useDocumentsStore = Object.assign(base, {
  /** Non-hook accessor for tests and imperative call sites. */
  getDraft: (documentId: string): DocumentDraft | undefined =>
    base.getState().openDocuments.find((document) => document.documentId === documentId),
});

/**
 * What the composer quotes (main plan §5 选段上下文): the selected text plus the
 * identity and the version the author was looking at. T14 sends all of it so the
 * server can refuse a stale range instead of re-reading a moved document.
 */
export interface SelectionContext {
  documentId: string;
  path: string;
  /** Null when the draft has no known server version to quote against. */
  fingerprint: string | null;
  dirty: boolean;
  start: number;
  end: number;
  text: string;
  words: number;
  characters: number;
}

export function selectionContext(documentId: string): SelectionContext | null {
  const draft = base.getState().openDocuments.find((document) => document.documentId === documentId);
  const selection = draft?.selection;
  if (!draft || !selection || selection.end <= selection.start) return null;
  const text = draft.draft.slice(selection.start, selection.end);
  const { words, characters } = textStats(text);
  return {
    documentId: draft.documentId,
    path: draft.path,
    fingerprint: draft.baseFingerprint,
    dirty: draft.dirty,
    start: selection.start,
    end: selection.end,
    text,
    words,
    characters,
  };
}
