from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def test_candidate_batch_is_bound_to_revision_and_applies_one_draft(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "候选", "body": "旧稿"}).json["chapter"]
    batch = api_request(session, "POST", "/api/v1/candidates", {"chapter_id": chapter["id"], "expected_revision_id": chapter["current_revision_id"], "candidates": [{"label": "A", "body": "新稿 A"}, {"label": "B", "body": "新稿 B"}]})
    assert batch.status == 201 and len(batch.json["batch"]["candidates"]) == 2
    candidate_id = batch.json["batch"]["candidates"][0]["id"]
    applied = api_request(session, "POST", f"/api/v1/candidates/{candidate_id}/apply", {"expected_revision_id": chapter["current_revision_id"], "selection": {}, "idempotency_key": "apply-a"})
    assert applied.status == 200 and applied.json["revision"]["body"] == "新稿 A"
    again = api_request(session, "POST", f"/api/v1/candidates/{candidate_id}/apply", {"expected_revision_id": chapter["current_revision_id"], "selection": {}, "idempotency_key": "apply-a"})
    assert again.status == 200 and again.json["revision_id"] == applied.json["revision"]["id"]


def test_candidate_batch_rejects_stale_base(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "候选", "body": "旧稿"}).json["chapter"]
    api_request(session, "PUT", f"/api/v1/chapters/{chapter['id']}", {"expected_revision_id": chapter["current_revision_id"], "body": "已更新"})
    stale = api_request(session, "POST", "/api/v1/candidates", {"chapter_id": chapter["id"], "expected_revision_id": chapter["current_revision_id"], "candidates": [{"body": "不能覆盖"}]})
    assert stale.status == 409 and stale.json["error"]["code"] == "candidate_stale"


def test_candidate_reject_keeps_payload_and_marks_status(tmp_path: Path):
    session = open_project(tmp_path / "reject")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "候选", "body": "旧稿"}).json["chapter"]
    batch = api_request(session, "POST", "/api/v1/candidates", {"chapter_id": chapter["id"], "expected_revision_id": chapter["current_revision_id"], "candidates": [{"body": "新稿"}]})
    candidate_id = batch.json["batch"]["candidates"][0]["id"]

    rejected = api_request(session, "POST", f"/api/v1/candidates/{candidate_id}/reject", {"reason": "不符合本章节奏"})

    assert rejected.status == 200
    assert rejected.json["candidate"]["status"] == "rejected"
    listed = api_request(session, "GET", f"/api/v1/candidates?chapter_id={chapter['id']}")
    assert listed.json["candidates"][0]["payload"]["body"] == "新稿"
    assert listed.json["candidates"][0]["status"] == "rejected"
