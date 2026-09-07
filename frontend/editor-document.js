function clone(value) {
  if (typeof globalThis.structuredClone === "function") return globalThis.structuredClone(value);
  return JSON.parse(JSON.stringify(value));
}

function normalizeViewState(viewState = {}) {
  return {
    selectionStart: Number.isFinite(viewState.selectionStart) ? Math.max(0, viewState.selectionStart) : 0,
    selectionEnd: Number.isFinite(viewState.selectionEnd) ? Math.max(0, viewState.selectionEnd) : 0,
    scrollTop: Number.isFinite(viewState.scrollTop) ? Math.max(0, viewState.scrollTop) : 0,
  };
}

function snapshotsEqual(left, right) {
  return JSON.stringify(left) === JSON.stringify(right);
}

export function createEditorDocument({
  documentRefId,
  chapterId,
  snapshot = {},
  sourceRevision = null,
  viewState = {},
} = {}) {
  if (!documentRefId || !chapterId) throw new Error("EditorDocument requires a documentRefId and chapterId");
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

export function updateEditorDocument(documentState, nextSnapshot, viewState = {}, options = {}) {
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

export function replaceEditorDocument(documentState, nextSnapshot, {
  sourceRevision = documentState.sourceRevision,
  viewState = documentState.viewState,
} = {}) {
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

export function setEditorDocumentViewState(documentState, viewState = {}) {
  return {
    ...documentState,
    viewState: normalizeViewState({ ...documentState.viewState, ...viewState }),
  };
}

export function beginEditorDocumentSave(documentState) {
  return {
    state: { ...documentState, saving: true, saveError: null },
    request: {
      documentRefId: documentState.documentRefId,
      editVersion: documentState.editVersion,
      snapshot: clone(documentState.snapshot),
    },
  };
}

export function completeEditorDocumentSave(documentState, request, sourceRevision = documentState.sourceRevision) {
  // A save result is only authoritative for the exact draft it captured.
  if (
    request?.documentRefId !== documentState.documentRefId ||
    request?.editVersion !== documentState.editVersion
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

export function failEditorDocumentSave(documentState, error) {
  return {
    ...documentState,
    saving: false,
    saveError: error || new Error("保存失败"),
  };
}

export function createEditorDocumentStore() {
  const documents = new Map();

  return {
    get(documentRefId) {
      return documents.get(documentRefId) || null;
    },

    has(documentRefId) {
      return documents.has(documentRefId);
    },

    open(options) {
      const existing = documents.get(options.documentRefId);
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

/**
 * Small DOM adapter used by the current shell. It keeps DOM details out of
 * navigation and persistence code, while leaving room for a richer adapter.
 */
export function createTextEditorAdapter(element, handlers = {}) {
  if (!element) throw new Error("Text editor element is required");
  let suppress = false;

  function viewState() {
    return normalizeViewState({
      selectionStart: element.selectionStart,
      selectionEnd: element.selectionEnd,
      scrollTop: element.scrollTop,
    });
  }

  function emitChange() {
    if (suppress) return;
    handlers.onChange?.({ text: element.value, viewState: viewState() });
  }

  function emitViewState() {
    if (suppress) return;
    handlers.onViewState?.(viewState());
  }

  const listeners = [
    ["input", emitChange],
    ["select", emitViewState],
    ["click", emitViewState],
    ["keyup", emitViewState],
    ["scroll", emitViewState],
    ["compositionstart", () => handlers.onComposition?.(true)],
    ["compositionend", () => {
      handlers.onComposition?.(false);
      emitChange();
    }],
  ];
  listeners.forEach(([event, listener]) => element.addEventListener(event, listener));

  return {
    getText() {
      return element.value;
    },

    getViewState: viewState,

    setDocument(snapshot = {}, nextViewState = {}) {
      suppress = true;
      try {
        const text = String(snapshot.body ?? "");
        if (element.value !== text) element.value = text;
        const next = normalizeViewState(nextViewState);
        const max = text.length;
        element.setSelectionRange(Math.min(next.selectionStart, max), Math.min(next.selectionEnd, max));
        element.scrollTop = next.scrollTop;
      } finally {
        suppress = false;
      }
    },

    replaceText(text) {
      suppress = true;
      try {
        element.value = String(text ?? "");
      } finally {
        suppress = false;
      }
      emitChange();
    },

    appendText(text) {
      const current = element.value;
      const addition = String(text ?? "");
      const prefix = current ? "\n\n" : "";
      element.setRangeText(`${prefix}${addition}`, element.selectionStart, element.selectionEnd, "end");
      emitChange();
    },

    focus() {
      element.focus();
    },

    setDisabled(disabled) {
      element.disabled = disabled === true;
    },

    destroy() {
      listeners.forEach(([event, listener]) => element.removeEventListener(event, listener));
    },
  };
}
