"""Narrative generation enqueueing and draft application stay author-controlled."""

from pathlib import Path

from storyos_v1.ai.narrative import save_draft_run
from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def _setup(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "Apply", "body": "old"}).json["chapter"]
    card_set = api_request(
        session,
        "POST",
        "/api/v1/card-sets",
        {"chapter_id": chapter["id"], "expected_revision_id": chapter["current_revision_id"], "count": 1, "seed": 4},
    ).json["card_set"]
    generation = api_request(
        session,
        "POST",
        "/api/v1/narrative/sessions",
        {"chapter_id": chapter["id"], "card_set_id": card_set["id"]},
    ).json["session"]
    return session, chapter, generation


def test_direction_generation_returns_idempotent_job_with_snapshot(tmp_path: Path):
    session, _, generation = _setup(tmp_path)

    first = api_request(session, "POST", f"/api/v1/narrative/sessions/{generation['id']}/directions", {"idempotency_key": "direction-1"})
    second = api_request(session, "POST", f"/api/v1/narrative/sessions/{generation['id']}/directions", {"idempotency_key": "direction-1"})

    assert first.status == second.status == 202
    assert first.json["job"]["task"] == "chapter.direction.generate"
    assert first.json["job"]["id"] == second.json["job"]["id"]
    assert first.json["job"]["input"]["generation_id"] == generation["id"]


def test_apply_draft_creates_revision_and_keeps_proposals_pending(tmp_path: Path):
    session, chapter, generation = _setup(tmp_path)
    draft = save_draft_run(
        session,
        generation["id"],
        kind="draft",
        input_fingerprint="draft-input-1",
        result="new staged draft",
        model_call_id=None,
    )
    proposal = api_request(
        session,
        "POST",
        "/api/v1/proposals",
        {"proposal_type": "fact", "payload": {"subject": "hero", "predicate": "knows", "object": "truth"}, "input_revision": chapter["current_revision_id"]},
    ).json["proposal"]

    applied = api_request(
        session,
        "POST",
        f"/api/v1/narrative/drafts/{draft['id']}/apply",
        {"expected_revision_id": chapter["current_revision_id"], "idempotency_key": "draft-apply-1"},
    )
    replay = api_request(
        session,
        "POST",
        f"/api/v1/narrative/drafts/{draft['id']}/apply",
        {"expected_revision_id": chapter["current_revision_id"], "idempotency_key": "draft-apply-1"},
    )

    assert applied.status == replay.status == 201
    assert applied.json["revision"]["id"] != chapter["current_revision_id"]
    assert replay.json["revision"]["id"] == applied.json["revision"]["id"]
    assert next(item for item in applied.json["proposals"] if item["id"] == proposal["id"])["status"] == "pending"


def test_stale_generation_cannot_apply_draft_after_author_edit(tmp_path: Path):
    session, chapter, generation = _setup(tmp_path)
    draft = save_draft_run(
        session,
        generation["id"],
        kind="draft",
        input_fingerprint="draft-input-stale",
        result="stale staged draft",
        model_call_id=None,
    )
    api_request(session, "PUT", f"/api/v1/chapters/{chapter['id']}", {"expected_revision_id": chapter["current_revision_id"], "body": "author edit"})

    stale = api_request(
        session,
        "POST",
        f"/api/v1/narrative/drafts/{draft['id']}/apply",
        {"expected_revision_id": chapter["current_revision_id"], "idempotency_key": "draft-stale-1"},
    )

    assert stale.status == 409
    assert stale.json["error"]["code"] == "generation_stale"
