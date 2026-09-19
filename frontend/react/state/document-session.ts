export type DocumentSessionStatus =
  | "idle"
  | "loading"
  | "ready"
  | "unsaved"
  | "saving"
  | "saved"
  | "conflict"
  | "error"
  | "unknown";

export type DocumentModel = {
  projectId: string;
  path: string;
  content: string;
  revisionId: string | null;
  metadata?: Record<string, unknown>;
};

export type DocumentRemoteSnapshot = {
  content: string;
  revisionId: string | null;
  metadata?: Record<string, unknown>;
};

export type DocumentSessionState = {
  key: string;
  projectId: string;
  path: string;
  draft: string;
  savedContent: string;
  sourceRevision: string | null;
  editVersion: number;
  savedVersion: number;
  dirty: boolean;
  status: DocumentSessionStatus;
  error: string;
  remote: DocumentRemoteSnapshot | null;
  metadata: Record<string, unknown>;
};

export type DocumentSaveRequest = {
  key: string;
  projectId: string;
  path: string;
  editVersion: number;
  content: string;
  sourceRevision: string | null;
};

export type DocumentSaveResult = {
  revisionId?: string | null;
  content?: string;
};

function keyFor(projectId: string, path: string) {
  return `${String(projectId).trim()}::${String(path).trim()}`;
}

export function createDocumentSession(document: DocumentModel): DocumentSessionState {
  const projectId = String(document.projectId || "").trim();
  const path = String(document.path || "").trim();
  if (!projectId || !path) throw new Error("DocumentSession requires a projectId and path");
  const content = String(document.content ?? "");
  return {
    key: keyFor(projectId, path),
    projectId,
    path,
    draft: content,
    savedContent: content,
    sourceRevision: document.revisionId || null,
    editVersion: 0,
    savedVersion: 0,
    dirty: false,
    status: "ready",
    error: "",
    remote: null,
    metadata: { ...(document.metadata || {}) },
  };
}

export function replaceDocument(
  state: DocumentSessionState,
  document: Pick<DocumentModel, "content" | "revisionId"> & { metadata?: Record<string, unknown> },
): DocumentSessionState {
  const content = String(document.content ?? "");
  return {
    ...state,
    draft: content,
    savedContent: content,
    sourceRevision: document.revisionId || null,
    editVersion: 0,
    savedVersion: 0,
    dirty: false,
    status: "ready",
    error: "",
    remote: null,
    metadata: { ...state.metadata, ...(document.metadata || {}) },
  };
}

export function editDocument(state: DocumentSessionState, content: string): DocumentSessionState {
  const draft = String(content ?? "");
  return {
    ...state,
    draft,
    editVersion: state.editVersion + 1,
    dirty: draft !== state.savedContent,
    status: draft !== state.savedContent ? "unsaved" : "ready",
    error: "",
    remote: null,
  };
}

export function beginDocumentSave(state: DocumentSessionState): {
  state: DocumentSessionState;
  request: DocumentSaveRequest;
} {
  return {
    state: { ...state, status: "saving", error: "" },
    request: {
      key: state.key,
      projectId: state.projectId,
      path: state.path,
      editVersion: state.editVersion,
      content: state.draft,
      sourceRevision: state.sourceRevision,
    },
  };
}

export function completeDocumentSave(
  state: DocumentSessionState,
  request: DocumentSaveRequest,
  result: DocumentSaveResult = {},
): DocumentSessionState {
  // A late response must never overwrite a newer author draft or another project.
  if (
    request.key !== state.key
    || request.projectId !== state.projectId
    || request.path !== state.path
    || request.editVersion !== state.editVersion
  ) return state;

  const savedContent = String(result.content ?? request.content);
  return {
    ...state,
    savedContent,
    sourceRevision: result.revisionId === undefined ? state.sourceRevision : result.revisionId || null,
    savedVersion: request.editVersion,
    dirty: state.draft !== savedContent,
    status: state.draft === savedContent ? "saved" : "unsaved",
    error: "",
    remote: null,
  };
}

export function failDocumentSave(state: DocumentSessionState, error: unknown, status: "error" | "unknown" = "error") {
  return {
    ...state,
    status,
    error: error instanceof Error ? error.message : String(error || "文档保存结果未知"),
  };
}

export function markDocumentConflict(state: DocumentSessionState, remote: DocumentRemoteSnapshot) {
  return {
    ...state,
    status: "conflict" as const,
    dirty: true,
    error: "文档已在其他位置更新，请比较后决定保留哪一版。",
    remote: {
      content: String(remote.content ?? ""),
      revisionId: remote.revisionId || null,
      metadata: { ...(remote.metadata || {}) },
    },
  };
}

export function createDocumentSessionStore() {
  const sessions = new Map<string, DocumentSessionState>();
  const listeners = new Set<() => void>();
  const publish = () => listeners.forEach((listener) => listener());
  return {
    get(key: string) { return sessions.get(key) || null; },
    open(document: DocumentModel) {
      const key = keyFor(document.projectId, document.path);
      const existing = sessions.get(key);
      if (existing) return existing;
      const state = createDocumentSession(document);
      sessions.set(key, state);
      publish();
      return state;
    },
    set(state: DocumentSessionState) {
      sessions.set(state.key, state);
      publish();
      return state;
    },
    remove(key: string) {
      const removed = sessions.delete(key);
      if (removed) publish();
      return removed;
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}
