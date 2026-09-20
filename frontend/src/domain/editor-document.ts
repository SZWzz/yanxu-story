/**
 * 文档编辑状态机——**逐字搬运**自冻结的 `frontend/editor-document.js:1-182`。
 *
 * 搬运纪律（设计 §4「只搬运、不重构」）：逻辑不改，只加类型标注；
 * `createTextEditorAdapter`（`:185-271`）**不搬**——设计 §6.4 用 CodeMirror 6 取代它，
 * 它是本文件唯一被设计显式剔除的导出。
 *
 * 本模块**没有**任何运行期消费者以外的依赖：不 import React、不 import 任何 service、
 * 不碰 DOM。它是纯 reducer + 一个内存 store 工厂，因此可以脱离浏览器直接单测。
 *
 * 为什么这份状态机是承重的：设计 §8.2 记录的丢字缺陷（保存 → revision 变化 → 重新拉取
 * → 覆盖缓冲区）在这里被**两条**机制挡住——
 * 1. 草稿（`snapshot`）与已提交版本（`committedSnapshot`）是两份独立副本；
 * 2. `completeEditorDocumentSave` 的 CAS：只有「捕获了这份草稿的那次保存」的响应才被承认，
 *    其余（迟到的、其它文档的）**原样返回**，一个字都不改。
 */

export type EditorSnapshot = { body?: string } & Record<string, unknown>;

export type EditorViewState = {
  selectionStart: number;
  selectionEnd: number;
  scrollTop: number;
};

export type EditorDocumentState = {
  documentRefId: string;
  chapterId: string;
  /** 作者**当前**缓冲区。 */
  snapshot: EditorSnapshot;
  /** 服务端已确认的版本；`dirty` 由它与 `snapshot` 的比较得出。 */
  committedSnapshot: EditorSnapshot;
  sourceRevision: string | null;
  /** 草稿被动过的次数（每次 `updateEditorDocument` +1），与「是否脏」无关。 */
  editVersion: number;
  /** 最后一次被承认的保存所捕获的 `editVersion`。 */
  savedVersion: number;
  dirty: boolean;
  saving: boolean;
  saveError: Error | null;
  viewState: EditorViewState;
  /** 输入法合成中：合成期间不做语义/高亮刷新（旧版 `editorCompositionStart/End` 的对应物）。 */
  compositionActive: boolean;
};

/** 一次保存的捕获物：CAS 的凭据。 */
export type EditorDocumentRequest = {
  documentRefId: string;
  editVersion: number;
  snapshot: EditorSnapshot;
};

export type CreateEditorDocumentInput = {
  documentRefId?: string;
  chapterId?: string;
  snapshot?: EditorSnapshot;
  sourceRevision?: string | null;
  viewState?: Partial<EditorViewState>;
};

function clone<T>(value: T): T {
  if (typeof globalThis.structuredClone === "function") return globalThis.structuredClone(value);
  return JSON.parse(JSON.stringify(value)) as T;
}

function normalizeViewState(viewState: Partial<EditorViewState> = {}): EditorViewState {
  return {
    selectionStart: Number.isFinite(viewState.selectionStart) ? Math.max(0, viewState.selectionStart as number) : 0,
    selectionEnd: Number.isFinite(viewState.selectionEnd) ? Math.max(0, viewState.selectionEnd as number) : 0,
    scrollTop: Number.isFinite(viewState.scrollTop) ? Math.max(0, viewState.scrollTop as number) : 0,
  };
}

function snapshotsEqual(left: EditorSnapshot, right: EditorSnapshot): boolean {
  return JSON.stringify(left) === JSON.stringify(right);
}

export function createEditorDocument({
  documentRefId,
  chapterId,
  snapshot = {},
  sourceRevision = null,
  viewState = {},
}: CreateEditorDocumentInput = {}): EditorDocumentState {
  if (!documentRefId || !chapterId) {
    throw new Error("EditorDocument requires a documentRefId and chapterId");
  }
  const initial = clone(snapshot);
  return {
    documentRefId: String(documentRefId),
    chapterId: String(chapterId),
    snapshot: initial,
    committedSnapshot: clone(initial),
    sourceRevision: sourceRevision || null,
    editVersion: 0,
    savedVersion: 0,
    dirty: false,
    saving: false,
    saveError: null,
    viewState: normalizeViewState(viewState),
    compositionActive: false,
  };
}

export function updateEditorDocument(
  documentState: EditorDocumentState,
  nextSnapshot: EditorSnapshot,
  viewState: Partial<EditorViewState> = {},
  options: { compositionActive?: boolean } = {},
): EditorDocumentState {
  const snapshot = clone(nextSnapshot);
  const editVersion = documentState.editVersion + 1;
  return {
    ...documentState,
    snapshot,
    editVersion,
    dirty: !snapshotsEqual(snapshot, documentState.committedSnapshot),
    saveError: null,
    viewState: normalizeViewState({ ...documentState.viewState, ...viewState }),
    compositionActive: options.compositionActive === true,
  };
}

export function replaceEditorDocument(
  documentState: EditorDocumentState,
  nextSnapshot: EditorSnapshot,
  {
    sourceRevision = documentState.sourceRevision,
    viewState = documentState.viewState,
  }: { sourceRevision?: string | null; viewState?: Partial<EditorViewState> } = {},
): EditorDocumentState {
  const snapshot = clone(nextSnapshot);
  return {
    ...documentState,
    snapshot,
    committedSnapshot: clone(snapshot),
    sourceRevision: sourceRevision || null,
    editVersion: 0,
    savedVersion: 0,
    dirty: false,
    saving: false,
    saveError: null,
    viewState: normalizeViewState(viewState),
    compositionActive: false,
  };
}

export function setEditorDocumentViewState(
  documentState: EditorDocumentState,
  viewState: Partial<EditorViewState> = {},
): EditorDocumentState {
  return {
    ...documentState,
    viewState: normalizeViewState({ ...documentState.viewState, ...viewState }),
  };
}

export function beginEditorDocumentSave(documentState: EditorDocumentState): {
  state: EditorDocumentState;
  request: EditorDocumentRequest;
} {
  return {
    state: { ...documentState, saving: true, saveError: null },
    request: {
      documentRefId: documentState.documentRefId,
      editVersion: documentState.editVersion,
      snapshot: clone(documentState.snapshot),
    },
  };
}

export function completeEditorDocumentSave(
  documentState: EditorDocumentState,
  request: EditorDocumentRequest | null | undefined,
  sourceRevision: string | null = documentState.sourceRevision,
): EditorDocumentState {
  // A save result is authoritative only for the exact draft it captured.
  if (
    request?.documentRefId !== documentState.documentRefId
    || request?.editVersion !== documentState.editVersion
  ) {
    return documentState;
  }
  return {
    ...documentState,
    committedSnapshot: clone(request.snapshot),
    sourceRevision: sourceRevision || null,
    savedVersion: request.editVersion,
    dirty: false,
    saving: false,
    saveError: null,
  };
}

export function failEditorDocumentSave(
  documentState: EditorDocumentState,
  error: unknown,
): EditorDocumentState {
  return {
    ...documentState,
    saving: false,
    saveError: (error as Error) || new Error("保存失败"),
  };
}

export type EditorDocumentStore = {
  get: (documentRefId: string) => EditorDocumentState | null;
  has: (documentRefId: string) => boolean;
  open: (options: CreateEditorDocumentInput) => EditorDocumentState;
  replace: (
    documentRefId: string,
    snapshot: EditorSnapshot,
    options?: { sourceRevision?: string | null; viewState?: Partial<EditorViewState> },
  ) => EditorDocumentState;
  update: (
    documentRefId: string,
    snapshot: EditorSnapshot,
    viewState?: Partial<EditorViewState>,
    options?: { compositionActive?: boolean },
  ) => EditorDocumentState;
  setViewState: (documentRefId: string, viewState?: Partial<EditorViewState>) => EditorDocumentState | null;
  set: (documentRefId: string, next: EditorDocumentState | null) => EditorDocumentState | null;
  remove: (documentRefId: string) => boolean;
  values: () => EditorDocumentState[];
};

/**
 * 按 `documentRefId` 分档的文档池。
 *
 * **本切片没有运行期使用者**，仍然搬（搬运清单由设计显式给出，剔除项只有
 * `createTextEditorAdapter`）：它是旧版「同一会话内切回同一篇文档不丢稿」的承载物，
 * 而 `state/document-session.ts` 的 Map 是它的等价物 + 项目作用域隔离。
 * 若评审认为它属于死代码，应连同设计一起修订，而不是在实现里静默裁掉。
 */
export function createEditorDocumentStore(): EditorDocumentStore {
  const documents = new Map<string, EditorDocumentState>();

  return {
    get(documentRefId) {
      return documents.get(documentRefId) || null;
    },

    has(documentRefId) {
      return documents.has(documentRefId);
    },

    open(options) {
      const existing = documents.get(options.documentRefId as string);
      if (existing) return existing;
      const created = createEditorDocument(options);
      documents.set(created.documentRefId, created);
      return created;
    },

    replace(documentRefId, snapshot, options = {}) {
      const current = documents.get(documentRefId);
      if (!current) throw new Error(`Unknown editor document: ${documentRefId}`);
      const next = replaceEditorDocument(current, snapshot, options);
      documents.set(documentRefId, next);
      return next;
    },

    update(documentRefId, snapshot, viewState = {}, options = {}) {
      const current = documents.get(documentRefId);
      if (!current) throw new Error(`Unknown editor document: ${documentRefId}`);
      const next = updateEditorDocument(current, snapshot, viewState, options);
      documents.set(documentRefId, next);
      return next;
    },

    setViewState(documentRefId, viewState = {}) {
      const current = documents.get(documentRefId);
      if (!current) return null;
      const next = setEditorDocumentViewState(current, viewState);
      documents.set(documentRefId, next);
      return next;
    },

    set(documentRefId, next) {
      if (!next) return null;
      documents.set(documentRefId, next);
      return next;
    },

    remove(documentRefId) {
      return documents.delete(documentRefId);
    },

    values() {
      return [...documents.values()];
    },
  };
}
