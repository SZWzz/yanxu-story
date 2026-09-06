const DEFAULT_WORKSPACE_UI_STATE = Object.freeze({
  leftOpen: true,
  rightOpen: true,
  focusMode: false,
});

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

export function toggleWorkspaceSurface(state, surface) {
  if (surface !== "left" && surface !== "right") return { ...state };
  const key = surface === "left" ? "leftOpen" : "rightOpen";
  const next = { ...state, [key]: !state[key] };
  return next.focusMode ? { ...next, focusMode: false } : next;
}

export function setWorkspaceFocusMode(state, enabled) {
  if (enabled) return { leftOpen: false, rightOpen: false, focusMode: true };
  return { ...DEFAULT_WORKSPACE_UI_STATE };
}
