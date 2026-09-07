import test from "node:test";
import assert from "node:assert/strict";

import {
  createEditorDocument,
  createEditorDocumentStore,
  completeEditorDocumentSave,
  updateEditorDocument,
} from "./editor-document.js";

function snapshot(body, title = "章节") {
  return { id: "ch-001", title, body };
}

test("document store keeps independent draft and view state for each document ref", () => {
  const store = createEditorDocumentStore();
  const first = store.open({ documentRefId: "chapter:ch-001", chapterId: "ch-001", snapshot: snapshot("第一章") });
  const second = store.open({ documentRefId: "chapter:ch-002", chapterId: "ch-002", snapshot: snapshot("第二章") });

  store.update(first.documentRefId, snapshot("第一章\n继续写"), {
    selectionStart: 6,
    selectionEnd: 6,
    scrollTop: 120,
  });

  assert.equal(store.get(second.documentRefId).snapshot.body, "第二章");
  assert.equal(store.get(first.documentRefId).snapshot.body, "第一章\n继续写");
  assert.deepEqual(store.get(first.documentRefId).viewState, {
    selectionStart: 6,
    selectionEnd: 6,
    scrollTop: 120,
  });
});

test("a stale save completion cannot clear a newer editor document draft", () => {
  const initial = createEditorDocument({
    documentRefId: "chapter:ch-001",
    chapterId: "ch-001",
    snapshot: snapshot("初稿"),
  });
  const draftA = updateEditorDocument(initial, snapshot("版本 A"));
  const requestA = { documentRefId: draftA.documentRefId, editVersion: draftA.editVersion, snapshot: draftA.snapshot };
  const draftB = updateEditorDocument(draftA, snapshot("版本 B"));
  const stale = completeEditorDocumentSave(draftB, requestA, "rev-a");

  assert.equal(stale.snapshot.body, "版本 B");
  assert.equal(stale.dirty, true);
  assert.equal(stale.sourceRevision, null);

  const requestB = { documentRefId: draftB.documentRefId, editVersion: draftB.editVersion, snapshot: draftB.snapshot };
  const clean = completeEditorDocumentSave(draftB, requestB, "rev-b");
  assert.equal(clean.dirty, false);
  assert.equal(clean.snapshot.body, "版本 B");
  assert.equal(clean.sourceRevision, "rev-b");
});
