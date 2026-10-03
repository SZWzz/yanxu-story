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

    # Genuinely legacy: written by the pre-Task-4 writer (`/api/notes`), whose operation
    # result carries `created` but no receipt protocol declaration.
    legacy = post_note(
        client,
        "/api/notes/人物.md?project_id=receipt-absence",
        json={"content": PEOPLE_ON_DISK, "operation_id": "receipt-absence-legacy"},
    )
    assert legacy.status_code == 200, legacy.text
    assert receipt_code(document_id, "receipt-absence-legacy") == "legacy_receipt_unavailable"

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
