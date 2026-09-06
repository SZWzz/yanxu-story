const DEFAULT_WORKSPACE_UI_STATE = Object.freeze({
  leftOpen: true,
  rightOpen: true,
  focusMode: false,
});

const DEFAULT_INSPECTOR_SECTION_STATE = Object.freeze({
  graph: true,
  insights: false,
  threads: false,
  findings: true,
});

export const INSPECTOR_SECTION_IDS = Object.freeze(Object.keys(DEFAULT_INSPECTOR_SECTION_STATE));

export function createWorkspaceUiState(raw = {}) {
  const state = {
    leftOpen: raw.leftOpen !== false,
    rightOpen: raw.rightOpen !== false,
    focusMode: raw.focusMode === true,
  };
  if (state.focusMode) {
    state.leftOpen = false;
    state.rightOpen = false;
  }
  return state;
}

export function normalizeWorkspaceUiState(state, options = {}) {
  const next = createWorkspaceUiState(state);
  if (options.narrow && next.leftOpen && next.rightOpen) next.rightOpen = false;
  return next;
}

export function toggleWorkspaceSurface(state, surface, options = {}) {
  if (surface !== "left" && surface !== "right") return { ...state };
  const key = surface === "left" ? "leftOpen" : "rightOpen";
  const next = { ...state, [key]: !state[key] };
  if (options.exclusive && next[key]) {
    next[surface === "left" ? "rightOpen" : "leftOpen"] = false;
  }
  return next.focusMode ? { ...next, focusMode: false } : next;
}

export function setWorkspaceFocusMode(state, enabled) {
  if (enabled) return { leftOpen: false, rightOpen: false, focusMode: true };
  return { ...DEFAULT_WORKSPACE_UI_STATE };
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
