import test from "node:test";
import assert from "node:assert/strict";

const {
  createDocumentSession,
  editDocument,
  beginDocumentSave,
  completeDocumentSave,
  markDocumentConflict,
} = await import("./document-session.ts");

test("document session keeps a newer draft when an older save returns late", () => {
  let state = createDocumentSession({ projectId: "alpha", path: "chapter.md", content: "draft 1", revisionId: "rev-1" });
  state = editDocument(state, "draft 2");
  const firstSave = beginDocumentSave(state);
  state = editDocument(firstSave.state, "draft 3");

  const late = completeDocumentSave(state, firstSave.request, { revisionId: "rev-2" });
  assert.equal(late.draft, "draft 3");
  assert.equal(late.savedContent, "draft 1");
  assert.equal(late.status, "unsaved");
  assert.equal(late.dirty, true);
});

test("document session exposes conflict and unknown outcomes without fabricating success", () => {
  const state = editDocument(
    createDocumentSession({ projectId: "alpha", path: "chapter.md", content: "local", revisionId: "rev-1" }),
    "local change",
  );
  const saving = beginDocumentSave(state).state;
  const conflict = markDocumentConflict(saving, { content: "remote change", revisionId: "rev-2" });
  assert.equal(conflict.status, "conflict");
  assert.equal(conflict.dirty, true);
  assert.equal(conflict.remote?.content, "remote change");
  assert.equal(conflict.sourceRevision, "rev-1");
});
