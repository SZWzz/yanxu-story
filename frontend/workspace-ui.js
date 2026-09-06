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
  const source = raw && typeof raw === "object" ? raw : {};
  const desktopLeftOpen = source.desktopLeftOpen === undefined ? source.leftOpen !== false : source.desktopLeftOpen === true;
  const desktopRightOpen = source.desktopRightOpen === undefined ? source.rightOpen !== false : source.desktopRightOpen === true;
  const state = {
    leftOpen: source.leftOpen !== false,
    rightOpen: source.rightOpen !== false,
    focusMode: source.focusMode === true,
    desktopLeftOpen,
    desktopRightOpen,
    narrowSurface: ["left", "right"].includes(source.narrowSurface) ? source.narrowSurface : null,
    focusRestore: source.focusRestore && typeof source.focusRestore === "object"
      ? { leftOpen: source.focusRestore.leftOpen !== false, rightOpen: source.focusRestore.rightOpen !== false }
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
        rightOpen: state.desktopRightOpen === undefined ? state.rightOpen !== false : state.desktopRightOpen,
      },
    };
  }
  const restore = state.focusRestore || {
    leftOpen: state.desktopLeftOpen === undefined ? true : state.desktopLeftOpen,
    rightOpen: state.desktopRightOpen === undefined ? true : state.desktopRightOpen,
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
