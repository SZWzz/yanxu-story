import { create } from 'zustand';

import { textStats } from '../domain/markdown';

/**
 * The one owner of document editing state (main plan §3.2: 只保留一个编辑器状态所有者，
 * 不为放大再创建一份编辑器). Both the docked and maximized surfaces read from here,
 * so collapsing the panel cannot discard a draft, a selection or a scroll position.
 *
 * Drafts deliberately live outside the server query cache (§5.1): a local edit is
 * not a fetched resource and must not be evicted by a refetch.
 */

export interface DocumentDescriptor {
  documentId: string;
  path: string;
  content: string;
  fingerprint: string;
}

export interface EvidenceSelection {
  start: number;
  end: number;
  quote: string;
  /** SHA-256 content fingerprint of the chapter revision that owns this evidence. */
  expectedFingerprint?: string;
}

export interface OpenPathRequest {
  path: string;
  token: number;
  selection?: EvidenceSelection;
}

export interface EditorSelectionRequest {
  documentId: string;
  start: number;
  end: number;
  token: number;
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

interface DocumentsState {
  openDocuments: DocumentDraft[];
  activeDocumentId: string | null;
  saveStates: Record<string, SaveState>;
  /** A server version parked for comparison; null once the author decides. */
  remoteVersions: Record<string, RemoteVersion | null>;
  conflictFor: string | null;
  /** A pending "show me this path" ask from another panel; the token makes a repeat fire again. */
  openRequest: OpenPathRequest | null;
  openRequestSequence: number;
  editorSelectionRequest: EditorSelectionRequest | null;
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
  requestOpenPath: (path: string, selection?: EvidenceSelection) => void;
  clearOpenRequest: (token: number) => void;
  requestEditorSelection: (documentId: string, range: { start: number; end: number }, token: number) => void;
  clearEditorSelectionRequest: (documentId: string, token: number) => void;
  setActive: (documentId: string) => void;
  updateDraft: (documentId: string, draft: string) => void;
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
  acceptRemoteVersion: () => void;
  keepLocalVersion: () => void;
  setSaveState: (documentId: string, patch: SaveStatePatch) => void;
  /** Our own write moved the file: re-point the fork without touching the buffer. */
  rebaseVersion: (documentId: string, fingerprint: string) => void;
  proposeRecovery: (documentId: string, draft: string, savedAt: string) => void;
  acceptRecovery: () => void;
  dismissRecovery: () => void;
}

function isDirty(draft: string, baseContent: string): boolean {
  return draft !== baseContent;
}

const base = create<DocumentsState>()((set, get) => ({
  openDocuments: [],
  activeDocumentId: null,
  recoveryPrompt: null,
  saveStates: {},
  remoteVersions: {},
  conflictFor: null,
  openRequest: null,
  openRequestSequence: 0,
  editorSelectionRequest: null,

  reset: () =>
    set({
      openDocuments: [],
      activeDocumentId: null,
      recoveryPrompt: null,
      saveStates: {},
      remoteVersions: {},
      conflictFor: null,
      openRequest: null,
      openRequestSequence: 0,
      editorSelectionRequest: null,
    }),

  requestOpenPath: (path, selection) =>
    set((state) => {
      const token = state.openRequestSequence + 1;
      return {
        openRequestSequence: token,
        openRequest: { path, token, ...(selection ? { selection } : {}) },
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
      selection: null,
      scrollTop: 0,
    };
    set({ openDocuments: [...get().openDocuments, draft], activeDocumentId: descriptor.documentId });
  },

  setActive: (documentId) => {
    if (!get().openDocuments.some((document) => document.documentId === documentId)) return;
    set({ activeDocumentId: documentId });
  },

  updateDraft: (documentId, draft) =>
    set({
      openDocuments: get().openDocuments.map((document) =>
        document.documentId === documentId
          ? { ...document, draft, dirty: isDirty(draft, document.baseContent) }
          : document,
      ),
    }),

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
    set({
      saveStates,
      remoteVersions,
      conflictFor: get().conflictFor === documentId ? null : get().conflictFor,
    });
    const remaining = get().openDocuments.filter(
      (document) => document.documentId !== documentId,
    );
    const activeDocumentId =
      get().activeDocumentId === documentId
        ? (remaining[remaining.length - 1]?.documentId ?? null)
        : get().activeDocumentId;
    set({ openDocuments: remaining, activeDocumentId });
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

  noteRemoteVersion: (documentId, remote) => {
    const outcome = get().applyServerVersion(documentId, remote.content, remote.fingerprint);
    if (outcome === 'applied') {
      set({
        remoteVersions: { ...get().remoteVersions, [documentId]: null },
        conflictFor: get().conflictFor === documentId ? null : get().conflictFor,
      });
      return 'applied';
    }
    // Dirty: the author's text wins until they say otherwise (§5.1).
    set({
      remoteVersions: { ...get().remoteVersions, [documentId]: remote },
      conflictFor: documentId,
    });
    return 'conflict';
  },

  acceptRemoteVersion: () => {
    const documentId = get().conflictFor;
    const remote = documentId ? get().remoteVersions[documentId] : null;
    if (!documentId || !remote) return;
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
            }
          : document,
      ),
      remoteVersions: { ...get().remoteVersions, [documentId]: null },
      conflictFor: null,
    });
  },

  keepLocalVersion: () => {
    const documentId = get().conflictFor;
    if (!documentId) return;
    set({
      // The local text stays, and the version it may be written against is now
      // unknown on purpose: the next save has to be preceded by a fresh read.
      openDocuments: get().openDocuments.map((document) =>
        document.documentId === documentId ? { ...document, baseFingerprint: null } : document,
      ),
      remoteVersions: { ...get().remoteVersions, [documentId]: null },
      conflictFor: null,
    });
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
