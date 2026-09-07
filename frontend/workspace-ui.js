const DEFAULT_WORKSPACE_UI_STATE = Object.freeze({
  leftOpen: true,
  rightOpen: false,
  focusMode: false,
});

const DEFAULT_INSPECTOR_SECTION_STATE = Object.freeze({
  graph: true,
  insights: false,
  threads: false,
  findings: true,
});

export function createDocumentRef({ id, kind, label, chapterId = null, entityId = null, closable = true } = {}) {
  if (!id || !kind) throw new Error("DocumentRef requires an id and kind");
  return {
    id: String(id),
    kind: String(kind),
    label: String(label || id),
    chapterId: chapterId || null,
    entityId: entityId || null,
    closable: closable !== false,
    active: false,
  };
}

export function upsertDocumentRef(documents, raw) {
  const next = Array.isArray(documents) ? documents.map((document) => ({ ...document })) : [];
  const ref = createDocumentRef(raw);
  const index = next.findIndex((document) => document.id === ref.id);
  if (index === -1) next.push(ref);
  else next[index] = { ...next[index], ...ref, active: next[index].active === true };
  return next;
}

export function activateDocumentRef(documents, id) {
  return (Array.isArray(documents) ? documents : []).map((document) => ({
    ...document,
    active: document.id === id,
  }));
}

export function closeDocumentRef(documents, id) {
  const source = Array.isArray(documents) ? documents : [];
  const index = source.findIndex((document) => document.id === id);
  if (index === -1 || source[index].closable === false) {
    return { documents: source.map((document) => ({ ...document })), activeId: source.find((document) => document.active)?.id || null };
  }
  const next = source.filter((document) => document.id !== id).map((document) => ({ ...document, active: false }));
  const fallback = source[index - 1] || source[index + 1] || next[0];
  if (fallback) {
    const replacement = next.find((document) => document.id === fallback.id);
    if (replacement) replacement.active = true;
  }
  return { documents: next, activeId: replacementId(next) };
}

function replacementId(documents) {
  return documents.find((document) => document.active)?.id || null;
}

export const INSPECTOR_SECTION_IDS = Object.freeze(Object.keys(DEFAULT_INSPECTOR_SECTION_STATE));

export function createWorkspaceUiState(raw = {}) {
  const source = raw && typeof raw === "object" ? raw : {};
  const desktopLeftOpen = source.desktopLeftOpen === undefined ? source.leftOpen !== false : source.desktopLeftOpen === true;
  const desktopRightOpen = source.desktopRightOpen === undefined ? source.rightOpen === true : source.desktopRightOpen === true;
  const state = {
    leftOpen: source.leftOpen !== false,
    rightOpen: source.rightOpen === true,
    focusMode: source.focusMode === true,
    desktopLeftOpen,
    desktopRightOpen,
    narrowSurface: ["left", "right"].includes(source.narrowSurface) ? source.narrowSurface : null,
    focusRestore: source.focusRestore && typeof source.focusRestore === "object"
      ? { leftOpen: source.focusRestore.leftOpen !== false, rightOpen: source.focusRestore.rightOpen === true }
      : null,
  };
  if (state.focusMode) {
    state.leftOpen = false;
    state.rightOpen = false;
  }
  return state;
}

export function normalizeWorkspaceUiState(state, options = {}) {
  const next = createWorkspaceUiState(state);
  if (options.narrow) {
    if (next.focusMode) {
      next.leftOpen = false;
      next.rightOpen = false;
    } else {
      next.leftOpen = next.narrowSurface === "left";
      next.rightOpen = next.narrowSurface === "right";
    }
  } else if (!next.focusMode) {
    next.leftOpen = next.desktopLeftOpen;
    next.rightOpen = next.desktopRightOpen;
    next.narrowSurface = null;
  }
  return next;
}

export function toggleWorkspaceSurface(state, surface, options = {}) {
  if (surface !== "left" && surface !== "right") return { ...state };
  const key = surface === "left" ? "leftOpen" : "rightOpen";
  const next = { ...state, [key]: !state[key] };
  if (options.narrow || options.exclusive) {
    if (next[key]) {
      next.narrowSurface = surface;
      next[surface === "left" ? "rightOpen" : "leftOpen"] = false;
    } else if (options.narrow) {
      next.narrowSurface = null;
    }
  }
  if (!options.narrow) {
    next.desktopLeftOpen = next.leftOpen;
    next.desktopRightOpen = next.rightOpen;
  }
  return next.focusMode ? { ...next, focusMode: false } : next;
}

export function setWorkspaceFocusMode(state, enabled) {
  if (enabled) {
    return {
      ...state,
      leftOpen: false,
      rightOpen: false,
      focusMode: true,
      focusRestore: {
        leftOpen: state.desktopLeftOpen === undefined ? state.leftOpen !== false : state.desktopLeftOpen,
        rightOpen: state.desktopRightOpen === undefined ? state.rightOpen === true : state.desktopRightOpen,
      },
    };
  }
  const restore = state.focusRestore || {
    leftOpen: state.desktopLeftOpen === undefined ? true : state.desktopLeftOpen,
    rightOpen: state.desktopRightOpen === undefined ? false : state.desktopRightOpen,
  };
  return {
    ...state,
    leftOpen: restore.leftOpen,
    rightOpen: restore.rightOpen,
    desktopLeftOpen: restore.leftOpen,
    desktopRightOpen: restore.rightOpen,
    focusMode: false,
    focusRestore: null,
  };
}

export function createInspectorSectionState(raw = {}) {
  const source = raw && typeof raw === "object" ? raw : {};
  return Object.fromEntries(INSPECTOR_SECTION_IDS.map((id) => [
    id,
    source[id] === undefined ? DEFAULT_INSPECTOR_SECTION_STATE[id] : source[id] === true,
  ]));
}

export function setInspectorSectionExpanded(state, section, expanded) {
  if (!INSPECTOR_SECTION_IDS.includes(section)) return { ...state };
  return { ...state, [section]: expanded === true };
}
