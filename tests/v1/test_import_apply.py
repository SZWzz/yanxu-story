from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def test_text_import_preview_can_be_applied_idempotently(tmp_path: Path):
    session = open_project(tmp_path / "book")
    preview = api_request(
        session,
        "POST",
        "/api/v1/imports/preview",
        {"content": "# One\nalpha\n# Two\nbeta"},
    )

    assert preview.status == 200
    import_id = preview.json["import_id"]
    assert len(preview.json["preview"]["chunks"]) == 2
    persisted = api_request(session, "GET", f"/api/v1/imports/{import_id}")
    assert persisted.status == 200
    assert persisted.json["status"] == "preview"
    assert persisted.json["preview"]["source_sha256"] == preview.json["preview"]["source_sha256"]

    applied = api_request(
        session,
        "POST",
        f"/api/v1/imports/{import_id}/apply",
        {"selected_ordinals": [1, 2], "idempotency_key": "import-once"},
    )
    again = api_request(
        session,
        "POST",
        f"/api/v1/imports/{import_id}/apply",
        {"selected_ordinals": [1, 2], "idempotency_key": "import-once"},
    )

    assert applied.status == 201
    assert again.status == 201
    assert applied.json["result"]["chapter_ids"] == again.json["result"]["chapter_ids"]
    reordered = api_request(
        session,
        "POST",
        f"/api/v1/imports/{import_id}/apply",
        {"selected_ordinals": [2, 1], "idempotency_key": "import-reordered"},
    )
    assert reordered.status == 201
    assert reordered.json["result"]["chapter_ids"] == applied.json["result"]["chapter_ids"]
    chapters = api_request(session, "GET", "/api/v1/chapters").json["chapters"]
    assert [chapter["title"] for chapter in chapters] == ["One", "Two"]


def test_text_import_apply_rejects_changed_idempotency_payload(tmp_path: Path):
    session = open_project(tmp_path / "book")
    import_id = api_request(session, "POST", "/api/v1/imports/preview", {"content": "# One\nalpha"}).json["import_id"]
    first = api_request(session, "POST", f"/api/v1/imports/{import_id}/apply", {"selected_ordinals": [1], "idempotency_key": "same"})
    second = api_request(session, "POST", f"/api/v1/imports/{import_id}/apply", {"selected_ordinals": [], "idempotency_key": "same"})

    assert first.status == 201
    assert second.status == 409
    assert second.json["error"]["code"] == "revision_conflict"
