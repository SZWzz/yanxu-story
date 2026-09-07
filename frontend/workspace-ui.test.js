import test from "node:test";
import assert from "node:assert/strict";
import {
  createWorkspaceUiState,
  normalizeWorkspaceUiState,
  setWorkspaceFocusMode,
  toggleWorkspaceSurface,
  activateDocumentRef,
  closeDocumentRef,
  createDocumentRef,
  upsertDocumentRef,
} from "./workspace-ui.js";

test("document refs keep separate chapter identities and active state", () => {
  let documents = [createDocumentRef({ id: "home", kind: "home", label: "故事空间" })];
  documents = upsertDocumentRef(documents, { id: "chapter:ch-001", kind: "chapter", label: "第一章", chapterId: "ch-001" });
  documents = upsertDocumentRef(documents, { id: "chapter:ch-002", kind: "chapter", label: "第二章", chapterId: "ch-002" });
  documents = activateDocumentRef(documents, "chapter:ch-002");

  assert.deepEqual(documents.map((document) => document.id), ["home", "chapter:ch-001", "chapter:ch-002"]);
  assert.equal(documents.find((document) => document.id === "chapter:ch-001").chapterId, "ch-001");
  assert.equal(documents.find((document) => document.id === "chapter:ch-002").active, true);
  assert.equal(documents.find((document) => document.id === "chapter:ch-001").active, false);

  const closed = closeDocumentRef(documents, "chapter:ch-002");
  assert.equal(closed.documents.some((document) => document.id === "chapter:ch-002"), false);
  assert.equal(closed.activeId, "chapter:ch-001");
});

test("workspace rails can close independently without reviving a closed track", () => {
  let state = createWorkspaceUiState({ leftOpen: true, rightOpen: true });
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

test("fresh workspace keeps secondary context collapsed", () => {
  const state = createWorkspaceUiState();

  assert.equal(state.rightOpen, false);
  assert.equal(state.desktopRightOpen, false);
});
