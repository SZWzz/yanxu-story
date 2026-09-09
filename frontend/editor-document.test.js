import assert from "node:assert/strict";
import test from "node:test";

import {
  beginEditorDocumentSave,
  completeEditorDocumentSave,
  createEditorDocument,
  updateEditorDocument,
} from "./editor-document.js";

test("editor document keeps an author draft separate from the saved revision", () => {
  const initial = createEditorDocument({
    documentRefId: "note:第一章.md",
    chapterId: "chapter-1",
    snapshot: { body: "初稿" },
    sourceRevision: "rev-1",
  });
  const changed = updateEditorDocument(initial, { body: "修改中" }, { selectionStart: 2 });
  const { state: saving, request } = beginEditorDocumentSave(changed);
  const newer = updateEditorDocument(saving, { body: "更新后的修改" });

  const ignored = completeEditorDocumentSave(newer, request, "rev-2");
  assert.equal(ignored.dirty, true);
  assert.equal(ignored.snapshot.body, "更新后的修改");

  const completed = completeEditorDocumentSave(saving, request, "rev-2");
  assert.equal(completed.dirty, false);
  assert.equal(completed.sourceRevision, "rev-2");
  assert.equal(completed.committedSnapshot.body, "修改中");
});
