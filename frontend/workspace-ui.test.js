import test from "node:test";
import assert from "node:assert/strict";
import {
  createWorkspaceUiState,
  normalizeWorkspaceUiState,
  setWorkspaceFocusMode,
  toggleWorkspaceSurface,
} from "./workspace-ui.js";

test("workspace rails can close independently without reviving a closed track", () => {
  let state = createWorkspaceUiState();
  state = toggleWorkspaceSurface(state, "left");
  state = toggleWorkspaceSurface(state, "right");
  assert.equal(state.leftOpen, false);
  assert.equal(state.rightOpen, false);
  assert.equal(normalizeWorkspaceUiState(state, { narrow: false }).leftOpen, false);
  assert.equal(normalizeWorkspaceUiState(state, { narrow: false }).rightOpen, false);
});

test("focus mode restores the exact desktop preference", () => {
  let state = createWorkspaceUiState({ leftOpen: false, rightOpen: true });
  state = setWorkspaceFocusMode(state, true);
  assert.equal(state.leftOpen, false);
  assert.equal(state.rightOpen, false);
  state = setWorkspaceFocusMode(state, false);
  assert.deepEqual(
    { leftOpen: state.leftOpen, rightOpen: state.rightOpen },
    { leftOpen: false, rightOpen: true },
  );
});

test("narrow mode starts with closed temporary drawers and opens one at a time", () => {
  let state = normalizeWorkspaceUiState(createWorkspaceUiState(), { narrow: true });
  assert.equal(state.leftOpen, false);
  assert.equal(state.rightOpen, false);
  state = toggleWorkspaceSurface(state, "left", { narrow: true });
  assert.equal(state.leftOpen, true);
  assert.equal(state.rightOpen, false);
  state = toggleWorkspaceSurface(state, "right", { narrow: true });
  assert.equal(state.leftOpen, false);
  assert.equal(state.rightOpen, true);
});
