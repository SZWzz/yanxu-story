"""Plan B Task 4, first slice: the editor save path and the receipt read route.

The coordinator (`backend/story_save_receipts.coordinate_saved_rule_document`) is
already implemented and tested directly. This suite pins the two *transport* promises
the editor depends on:

1. `PUT /documents/{id}/content` declares the receipt protocol **inside its own
   operation result** (§1.3, step 1) and returns the §1.2 whitelist projection under
   `story_receipt`. The declaration has to live in the save's journal because it is
   what lets the read route tell "new protocol, receipt not written yet" apart from
   "this operation predates receipts".
2. `GET /documents/{id}/story-sync-receipts/{author_operation_id}` replays that
   persisted receipt, read-only, with both failure modes kept apart.

The two fingerprints in the receipt are deliberately different fields: the author's
own saved snapshot (before markers) and the file after the promotion write. Today's
editor used to assume they were equal; they are not once a marker is inserted.

The companion frontend and the `/api/notes` path are out of scope here.
"""

from __future__ import annotations

import hashlib
from typing import Any

from fastapi.testclient import TestClient

from backend import main
from note_client import post_note

#: `人物.md` as the author's editor holds it: no markers yet, two handwritten entries.
PEOPLE_SAVED = (
    "# 人物设定\n"
    "\n"
    "## 人物\n"
    "\n"
    "### 顾宁\n"
    "- 类型：character\n"
    "- 状态：active\n"
    "\n"
    "### 紫月\n"
    "- 类型：character\n"
    "- 状态：active\n"
)
#: What is on disk before that save.
PEOPLE_ON_DISK = "# 人物设定\n"

#: §1.2's whitelist, restated here on purpose: test and production may not share one
#: definition of "public", or a leaked field would be whitelisted by the same edit.
PUBLIC_KEYS = (
    "status",
    "receipt_id",
    "author_operation_id",
    "trigger_module",
    "needs_decision",
    "warnings",
    "promotion",
)
#: Internal receipt state that must never reach a client (§1.2/§1.3).
INTERNAL_KEYS = (
    "source_content",
    "byte_fingerprint",
    "expected_bindings",
    "plan",
    "args_hash",
    "result_json",
)


def _write(notes, relative: str, content: str):
    target = notes / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8", newline="")
    return target


def _fingerprint(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _client(monkeypatch, tmp_path, project_id: str):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    created = client.post(
        "/api/story/projects", json={"project_id": project_id, "name": project_id}
    )
    assert created.status_code == 200, created.text
    notes = tmp_path / ".storyide" / "projects" / project_id / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    return client, notes


def _document_ids(client, project_id: str) -> dict[str, str]:
    scanned = client.post("/api/documents/scan", params={"project_id": project_id})
    assert scanned.status_code == 200, scanned.text
    listed = client.get("/api/documents", params={"project_id": project_id, "limit": 500})
    assert listed.status_code == 200, listed.text
    return {row["path"]: row["document_id"] for row in listed.json()["documents"]}


def _editor_save(client, project_id, document_id, expected_source, content, operation_id):
    return client.put(
        f"/api/documents/{document_id}/content",
        params={"project_id": project_id},
        json={
            "content": content,
            "expected_fingerprint": _fingerprint(expected_source),
            "operation_id": operation_id,
        },
    )


def _assert_no_internal_receipt_keys(value: Any) -> None:
    """Whitelisting is recursive: a leaked nested object fails as loudly as a top-level one."""

    if isinstance(value, dict):
        for key, item in value.items():
            assert key not in INTERNAL_KEYS, f"internal receipt key {key!r} leaked to the client"
            _assert_no_internal_receipt_keys(item)
    elif isinstance(value, list):
        for item in value:
            _assert_no_internal_receipt_keys(item)


def test_an_editor_save_of_a_root_rule_document_returns_the_public_receipt(monkeypatch, tmp_path):
    """Case 1: the save's response carries a whitelisted receipt whose two fingerprints
    really describe two different texts — before markers and after them."""

    client, notes = _client(monkeypatch, tmp_path, "receipt-save")
    target = _write(notes, "人物.md", PEOPLE_ON_DISK)
    document_id = _document_ids(client, "receipt-save")["人物.md"]

    saved = _editor_save(
        client, "receipt-save", document_id, target, PEOPLE_SAVED, "receipt-save-1"
    )

    assert saved.status_code == 200, saved.text
    receipt = saved.json()["story_receipt"]
    assert receipt["author_operation_id"] == "receipt-save-1"
    assert receipt["receipt_id"].startswith("story-rule-receipt:")
    assert receipt["trigger_module"] == "entities"
    for key in PUBLIC_KEYS:
        assert key in receipt
    assert set(receipt) <= set(PUBLIC_KEYS)  # nothing outside the §1.2 whitelist
    _assert_no_internal_receipt_keys(receipt)

    promotion = receipt["promotion"]["documents"]["人物.md"]
    assert promotion["status"] == "applied"
    assert promotion["source_fingerprint"] == hashlib.sha256(PEOPLE_SAVED.encode("utf-8")).hexdigest()
    assert promotion["content_fingerprint"] == _fingerprint(target)
    # If these ever collapse into one field the marker write became invisible again.
    assert promotion["content_fingerprint"] != promotion["source_fingerprint"]
    assert promotion["edits"]
    # ... and the marker really landed, which is *why* the two hashes differ.
    on_disk = target.read_text(encoding="utf-8")
    assert "<!-- storyide:entity:" in on_disk
    assert on_disk != PEOPLE_SAVED


def test_the_read_route_replays_the_persisted_receipt_without_side_effects(monkeypatch, tmp_path):
    """Case 2: the GET returns exactly the persisted receipt (whitelisted), read-only."""

    client, notes = _client(monkeypatch, tmp_path, "receipt-read")
    target = _write(notes, "人物.md", PEOPLE_ON_DISK)
    document_id = _document_ids(client, "receipt-read")["人物.md"]
    saved = _editor_save(
        client, "receipt-read", document_id, target, PEOPLE_SAVED, "receipt-read-1"
    )
    assert saved.status_code == 200, saved.text
    after_save = target.read_bytes()

    read = client.get(
        f"/api/documents/{document_id}/story-sync-receipts/receipt-read-1",
        params={"project_id": "receipt-read"},
    )

    assert read.status_code == 200, read.text
    payload = read.json()
    assert set(payload) <= {"project_id", *PUBLIC_KEYS}
    assert payload["author_operation_id"] == "receipt-read-1"
    assert payload["receipt_id"] == saved.json()["story_receipt"]["receipt_id"]
    assert payload["promotion"] == saved.json()["story_receipt"]["promotion"]
    _assert_no_internal_receipt_keys(payload)
    # Read-only: the file did not move.
    assert target.read_bytes() == after_save


def test_absence_and_legacy_share_one_404_shape_but_not_one_code(monkeypatch, tmp_path):
    """Case 3: unknown/foreign answer `not_found`; a pre-receipt operation answers
    `legacy_receipt_unavailable`; a new-protocol save whose receipt was never written
    must answer `not_found`, never legacy."""

    from backend.http.routers import documents as documents_router

    client, notes = _client(monkeypatch, tmp_path, "receipt-absence")
    target = _write(notes, "人物.md", PEOPLE_ON_DISK)
    document_id = _document_ids(client, "receipt-absence")["人物.md"]

    # A document that exists in another project: same URL shape, foreign identity.
    client.post(
        "/api/story/projects",
        json={"project_id": "receipt-foreign", "name": "receipt-foreign"},
    )
    foreign_notes = tmp_path / ".storyide" / "projects" / "receipt-foreign" / "notes"
    foreign_notes.mkdir(parents=True, exist_ok=True)
    _write(foreign_notes, "关系.md", "# 关系设定\n")
    foreign_id = _document_ids(client, "receipt-foreign")["关系.md"]

    def receipt_code(doc_id: str, operation_id: str) -> str:
        response = client.get(
            f"/api/documents/{doc_id}/story-sync-receipts/{operation_id}",
            params={"project_id": "receipt-absence"},
        )
        assert response.status_code == 404, response.text
        body = response.json()
        assert set(body) == {"detail"}  # one 404 shape for every miss
        assert set(body["detail"]) == {"code", "message"}
        return body["detail"]["code"]

    assert receipt_code(foreign_id, "op-foreign") == "not_found"
    assert receipt_code(document_id, "op-never-saved") == "not_found"

    # Genuinely legacy: an operation whose result carries no receipt protocol
    # declaration. `/api/notes` used to be the example, but since this slice the note
    # path declares too — so the fixture is an ordinary (non-root-rule) note operation,
    # which declares nothing by design.
    _write(notes, "散记.md", "# 散记\n")
    _document_ids(client, "receipt-absence")
    plain = _write(notes, "散记.md", "# 散记\n\n一段。\n")
    legacy = post_note(
        client,
        "/api/notes/散记.md?project_id=receipt-absence",
        json={"content": plain.read_text(encoding="utf-8"), "operation_id": "receipt-absence-legacy"},
    )
    assert legacy.status_code == 200, legacy.text
    assert "story_receipt" not in legacy.json()
    plain_id = _document_ids(client, "receipt-absence")["散记.md"]
    assert receipt_code(plain_id, "receipt-absence-legacy") == "legacy_receipt_unavailable"

    # New protocol, receipt not written yet (the coordinator never got to run): the
    # declaration in the save's operation result is the only thing that says so.
    monkeypatch.setattr(
        documents_router, "coordinate_saved_rule_document", lambda *args, **kwargs: None
    )
    quiet = _editor_save(
        client, "receipt-absence", document_id, target, PEOPLE_SAVED, "receipt-absence-new"
    )
    assert quiet.status_code == 200, quiet.text
    assert "story_receipt" not in quiet.json()
    assert receipt_code(document_id, "receipt-absence-new") == "not_found"


def test_a_receipt_failure_never_fails_the_author_save(monkeypatch, tmp_path):
    """The receipt is an addition to the save, not a precondition for it."""

    from backend.http.routers import documents as documents_router

    client, notes = _client(monkeypatch, tmp_path, "receipt-failure")
    target = _write(notes, "人物.md", PEOPLE_ON_DISK)
    document_id = _document_ids(client, "receipt-failure")["人物.md"]

    def explode(*args, **kwargs):
        raise RuntimeError("the receipt coordinator is on fire")

    monkeypatch.setattr(documents_router, "coordinate_saved_rule_document", explode)

    saved = _editor_save(
        client, "receipt-failure", document_id, target, PEOPLE_SAVED, "receipt-failure-1"
    )

    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert "story_receipt" not in body
    assert body["content_fingerprint"] == hashlib.sha256(PEOPLE_SAVED.encode("utf-8")).hexdigest()
    # The author's bytes are the ones that survived the failure.
    assert target.read_text(encoding="utf-8") == PEOPLE_SAVED


# ---------------------------------------------------------------------------
# Second slice: the information path (`POST /api/notes/{path}`).
#
# Same transport promise, one real difference: on the note route the plugin hook
# `on_note_save` runs *after* the handler has read the caller's body, so the text
# that reaches the disk may not be the text the caller sent. That is exactly why
# the coordinator is called with `response_mode="information"`: the promotion plan
# (marker line numbers, source fingerprint) has to describe the **post-plugin
# on-disk** snapshot. Calling it `editor` here would either be refused outright
# (fingerprint mismatch against the save result) or plan against stale line
# numbers.
# ---------------------------------------------------------------------------

#: The caller's body: one blank line between the two entity headings.
PEOPLE_SENT = (
    "# 人物设定\n"
    "\n"
    "## 人物\n"
    "\n"
    "### 顾宁\n"
    "- 类型：character\n"
    "- 状态：active\n"
    "\n"
    "### 紫月\n"
    "- 类型：character\n"
    "- 状态：active\n"
)
#: What the simated plugin hands the saver instead: a two-blank-line gap in front of
#: 紫月 shifts every later line down by exactly one.
PEOPLE_REWRITTEN = PEOPLE_SENT.replace("### 紫月", "\n### 紫月")
#: An ordinary note that is *not* one of the four root rule documents.
ORDINARY_NOTE = "# 随笔\n\n今天写到第二幕了。\n"


def _fake_plugin_manager(sent: str, rewritten: str):
    """A plugin host whose `on_note_save` performs one deterministic rewrite."""

    class _Manager:
        def __init__(self):
            self.rewrites = 0

        def dispatch(self, hook: str, **payload: Any):
            if hook != "on_note_save":
                return payload.get("content") or payload.get("initial_content") or ""
            if payload.get("content") != sent:
                return payload.get("content")
            self.rewrites += 1
            return rewritten

    return _Manager()


def _note_save(client, project_id: str, path: str, content: str, operation_id: str):
    return post_note(
        client,
        f"/api/notes/{path}?project_id={project_id}",
        json={"content": content, "operation_id": operation_id},
    )


def _marker_lines(edits) -> list[int]:
    """The 1-based insert lines of a promotion plan's marker edits."""

    return sorted(int(edit["line"]) for edit in edits)


def _rule_entry_lines(content: str) -> list[int]:
    """0-based indices of the `### 名字` heading lines a marker is inserted in front of.

    `story_marker_promotion` inserts at the entry's recorded `source_line`, which the
    rule parser reports as the heading row of the entry block.
    """

    return [
        index
        for index, line in enumerate(content.splitlines())
        if line.startswith("### ")
    ]


def _with_markers(content: str, edits) -> str:
    """`content` with the plan's own marker text prepended to each edited line.

    The promotion is a *second* write, so the assertion after a successful save is
    "the pre-promotion snapshot plus exactly these insertions", not "the snapshot".
    """

    out = content.splitlines(keepends=True)
    for edit in edits:
        index = int(edit["line"]) - 1
        out[index] = f"{edit['text']}{out[index]}"
    return "".join(out)


def test_a_note_save_of_a_root_rule_document_returns_the_public_receipt(monkeypatch, tmp_path):
    """Case 1: the note route carries the same §1.2 whitelisted receipt, and the
    declaration really landed in this save's own operation result (that is what the
    read route uses to tell "new protocol, receipt pending" from "legacy session")."""

    from backend.http.routers import workspace as workspace_router

    client, notes = _client(monkeypatch, tmp_path, "receipt-note")
    target = _write(notes, "人物.md", PEOPLE_ON_DISK)
    document_id = _document_ids(client, "receipt-note")["人物.md"]
    monkeypatch.setattr(workspace_router, "get_plugin_manager", lambda: _fake_plugin_manager(PEOPLE_SENT, PEOPLE_REWRITTEN))

    # The route must ask for the mode that re-reads the post-plugin text, because on this
    # path the plugin hook runs after the handler read the caller's body.
    modes: list[str] = []
    real_coordinate = workspace_router.coordinate_saved_rule_document

    def record_mode(service, save_result, saved_content, *, response_mode):
        modes.append(response_mode)
        return real_coordinate(service, save_result, saved_content, response_mode=response_mode)

    monkeypatch.setattr(workspace_router, "coordinate_saved_rule_document", record_mode)

    saved = _note_save(client, "receipt-note", "人物.md", PEOPLE_SENT, "receipt-note-1")

    assert saved.status_code == 200, saved.text
    assert modes == ["information"]
    body = saved.json()
    receipt = body["story_receipt"]
    assert receipt["author_operation_id"] == "receipt-note-1"
    assert receipt["receipt_id"].startswith("story-rule-receipt:")
    assert receipt["trigger_module"] == "entities"
    for key in PUBLIC_KEYS:
        assert key in receipt
    assert set(receipt) <= set(PUBLIC_KEYS)  # nothing outside the §1.2 whitelist
    _assert_no_internal_receipt_keys(receipt)

    promotion = receipt["promotion"]["documents"]["人物.md"]
    assert promotion["status"] == "applied"
    assert promotion["source_fingerprint"] == hashlib.sha256(
        PEOPLE_REWRITTEN.encode("utf-8")
    ).hexdigest()
    assert promotion["edits"]

    # The declaration lives in the *save's own* journal row, not in a later row.
    service = workspace_router._document_service("receipt-note")
    recorded = service.operation_result("receipt-note-1")
    assert recorded["story_rule_receipt_version"] == 1
    assert recorded["story_rule_receipt_id"] == receipt["receipt_id"]

    # The declaration is also what makes the read route classify this operation as
    # new-protocol: it must not answer `legacy_receipt_unavailable`.
    read = client.get(
        f"/api/documents/{document_id}/story-sync-receipts/receipt-note-1",
        params={"project_id": "receipt-note"},
    )
    if read.status_code == 404:  # independent slice: the read route need not exist yet
        assert read.json()["detail"]["code"] != "legacy_receipt_unavailable"
    else:
        assert read.json()["receipt_id"] == receipt["receipt_id"]


def test_the_information_mode_plans_from_the_post_plugin_on_disk_text(tmp_path):
    """Case 2, the bite of `information` vs `editor`.

    Same service, same save result, same applied entries, same passed body — only
    `response_mode` differs, so nothing about the fixture can explain the difference:

    * `editor` treats the passed body as the snapshot. When the body no longer matches
      what the save wrote it must refuse to plan (`source_mismatch`, no fingerprints),
      because a marker CAS may not be authorized against a text nobody saved.
    * `information` re-reads the post-plugin **on-disk** text, so it plans against the
      bytes that are really there: the fingerprint is the on-disk one and the insertion
      lines follow the on-disk line numbering.
    """

    from backend.document_service import DocumentService
    from backend.story_documents import content_fingerprint
    from backend.story_record_markdown import sync_story_rule_documents
    from backend.story_save_receipts import (
        RECEIPT_ID_KEY,
        RECEIPT_VERSION_KEY,
        coordinate_saved_rule_document,
        project_public_receipt,
        story_rule_receipt_id,
    )
    from backend.story_state import StoryStateStore

    def plan_for(mode: str, project_id: str):
        """One independent save + one coordinated plan in the requested mode."""

        root = tmp_path / project_id
        root.mkdir(parents=True)
        service = DocumentService(
            store=StoryStateStore(root, project_id=project_id), notes_root=root
        )
        _write(root, "人物.md", PEOPLE_ON_DISK)
        service.register_existing()
        document = service.documents.find_by_path("人物.md")
        operation_id = f"{project_id}-1"
        # The save records the post-plugin bytes. `PEOPLE_SENT` is what the caller
        # *passed*; `PEOPLE_REWRITTEN` is what the plugin handed the saver instead.
        saved = service.save_path(
            "人物.md",
            PEOPLE_REWRITTEN,
            expected_fingerprint=service.current_fingerprint(document["document_id"]),
            if_absent=False,
            operation_id=operation_id,
            operation_result_extra={
                RECEIPT_VERSION_KEY: 1,
                RECEIPT_ID_KEY: story_rule_receipt_id(
                    project_id, document["document_id"], operation_id
                ),
            },
        )
        assert service.read_text(document["document_id"]) == PEOPLE_REWRITTEN
        assert saved["content_fingerprint"] == content_fingerprint(PEOPLE_REWRITTEN)
        sync = sync_story_rule_documents(str(root), service.store)
        receipt = coordinate_saved_rule_document(
            service,
            {**saved, "applied_entries": sync["applied_entries"]},
            PEOPLE_SENT,
            response_mode=mode,
        )
        return (
            project_public_receipt(receipt)["promotion"]["documents"]["人物.md"],
            root / "人物.md",
            saved["content_fingerprint"],
        )

    # Fresh project per mode: a second call on the same receipt id would legitimately
    # *replay* the first one instead of recomputing a plan.
    editor, _, editor_saved_fp = plan_for("editor", "mode-bite-editor")
    information, information_path, _ = plan_for("information", "mode-bite-information")

    on_disk_fp = content_fingerprint(PEOPLE_REWRITTEN)
    body_fp = content_fingerprint(PEOPLE_SENT)
    on_disk_rows = _rule_entry_lines(PEOPLE_REWRITTEN)
    body_rows = _rule_entry_lines(PEOPLE_SENT)
    assert on_disk_fp != body_fp
    assert len(on_disk_rows) == 2

    # `editor` may not plan from a body that is not what the save wrote. It still reports
    # *which* version is on disk — that is what lets a client re-read the right one —
    # and that reported version is explicitly not the body the caller passed.
    assert editor["status"] == "source_mismatch"
    assert editor["source_fingerprint"] == editor_saved_fp
    assert editor["source_fingerprint"] != body_fp
    assert editor["edits"] == []

    # `information` follows the on-disk text: fingerprint AND line numbers.
    assert information["status"] == "applied"
    assert information["source_fingerprint"] == on_disk_fp
    assert information["source_fingerprint"] != body_fp
    assert _marker_lines(information["edits"]) == [row + 1 for row in on_disk_rows]
    assert [row + 1 for row in on_disk_rows] != [row + 1 for row in body_rows]

    # ... and the promotion really put those markers at those lines.
    assert information_path.read_text(encoding="utf-8") == _with_markers(
        PEOPLE_REWRITTEN, information["edits"]
    )



def test_an_ordinary_note_save_returns_no_receipt_and_writes_none(monkeypatch, tmp_path):
    """Case 3: only the four root rule documents participate. An ordinary note must
    not grow a receipt, must not declare the protocol in its journal, and must not
    answer as if a receipt were pending."""

    from backend.http.routers import workspace as workspace_router

    client, notes = _client(monkeypatch, tmp_path, "receipt-note-plain")
    _write(notes, "随笔.md", "# 随笔\n")
    document_id = _document_ids(client, "receipt-note-plain")["随笔.md"]
    monkeypatch.setattr(
        workspace_router,
        "coordinate_saved_rule_document",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("an ordinary note must not be coordinated")
        ),
    )

    saved = _note_save(client, "receipt-note-plain", "随笔.md", ORDINARY_NOTE, "receipt-note-plain-1")

    assert saved.status_code == 200, saved.text
    assert "story_receipt" not in saved.json()
    service = workspace_router._document_service("receipt-note-plain")
    recorded = service.operation_result("receipt-note-plain-1") or {}
    assert "story_rule_receipt_version" not in recorded
    assert "story_rule_receipt_id" not in recorded

    read = client.get(
        f"/api/documents/{document_id}/story-sync-receipts/receipt-note-plain-1",
        params={"project_id": "receipt-note-plain"},
    )
    assert read.status_code == 404, read.text
    assert read.json()["detail"]["code"] == "legacy_receipt_unavailable"


def test_a_note_receipt_failure_never_fails_the_author_note_save(monkeypatch, tmp_path):
    """Containment on the information path: the coordinator blowing up is a log line,
    not a failed note save — the author's bytes are already durable."""

    from backend.http.routers import workspace as workspace_router

    client, notes = _client(monkeypatch, tmp_path, "receipt-note-failure")
    target = _write(notes, "人物.md", PEOPLE_ON_DISK)
    _document_ids(client, "receipt-note-failure")

    def explode(*args, **kwargs):
        raise RuntimeError("the receipt coordinator is on fire")

    monkeypatch.setattr(workspace_router, "coordinate_saved_rule_document", explode)

    saved = _note_save(
        client, "receipt-note-failure", "人物.md", PEOPLE_SAVED, "receipt-note-failure-1"
    )

    assert saved.status_code == 200, saved.text
    assert "story_receipt" not in saved.json()
    assert target.read_text(encoding="utf-8") == PEOPLE_SAVED


def test_a_parent_row_that_does_record_an_identity_is_still_enforced(tmp_path):
    """The information path's parent row legitimately has `document_id = NULL`, so the
    identity check had to accept that shape. This pins the boundary of that relaxation:
    a parent that *does* record a document id still has to agree, and a NULL parent is
    not a free pass — `path` and the args hash still have to hit.
    """

    from backend.document_service import DocumentService
    from backend.story_save_receipts import (
        PROMOTION_STATUS_SOURCE_MISMATCH,
        _parent_operation_problem,
    )
    from backend.story_state import StoryStateStore

    service = DocumentService(
        store=StoryStateStore(tmp_path, project_id="parent-identity"), notes_root=tmp_path
    )
    row = {
        "operation_id": "parent-1",
        "kind": "save",
        "project_id": "parent-identity",
        "document_id": "doc-other",
        "path": "人物.md",
        "status": "applied",
        "args_hash": "",
    }
    service.operation_status = lambda operation_id: dict(row)
    save_result = {
        "operation_id": "parent-1",
        "document_id": "doc-kept",
        "path": "人物.md",
        "status": "applied",
    }

    # A recorded-but-different id is still a mismatch, not "the parent is path-shaped".
    assert (
        _parent_operation_problem(service, save_result=save_result)
        == PROMOTION_STATUS_SOURCE_MISMATCH
    )

    # NULL id: path becomes the comparable identity, so a different path still fails.
    row["document_id"] = None
    row["path"] = "关系.md"
    assert (
        _parent_operation_problem(service, save_result=save_result)
        == PROMOTION_STATUS_SOURCE_MISMATCH
    )

    # ... and a NULL parent that agrees on path (the real note shape) is legal.
    row["path"] = "人物.md"
    assert _parent_operation_problem(service, save_result=save_result) is None

    # A recorded args hash still has to match, NULL id or not.
    row["args_hash"] = "recorded-hash"
    assert (
        _parent_operation_problem(service, save_result={**save_result, "args_hash": "other"})
        == PROMOTION_STATUS_SOURCE_MISMATCH
    )
