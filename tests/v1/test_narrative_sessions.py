"""Generation sessions bind card and context snapshots to safe decisions."""

from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def _session_setup(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "Direction", "pov": "A", "body": "opening"}).json["chapter"]
    card_set = api_request(
        session,
        "POST",
        "/api/v1/card-sets",
        {"chapter_id": chapter["id"], "expected_revision_id": chapter["current_revision_id"], "count": 3, "seed": 3},
    ).json["card_set"]
    return session, chapter, card_set


def test_generation_session_captures_context_and_card_fingerprints(tmp_path: Path):
    session, chapter, card_set = _session_setup(tmp_path)
    response = api_request(session, "POST", "/api/v1/narrative/sessions", {"chapter_id": chapter["id"], "card_set_id": card_set["id"]})

    assert response.status == 201
    data = response.json["session"]
    assert data["chapter_revision_id"] == chapter["current_revision_id"]
    assert data["context_fingerprint"]
    assert data["input_fingerprint"]
    assert data["card_set_fingerprint"] == card_set["input_fingerprint"]


def test_edit_after_session_makes_old_session_stale(tmp_path: Path):
    session, chapter, card_set = _session_setup(tmp_path)
    created = api_request(session, "POST", "/api/v1/narrative/sessions", {"chapter_id": chapter["id"], "card_set_id": card_set["id"]}).json["session"]
    option = api_request(
        session,
        "POST",
        f"/api/v1/narrative/sessions/{created['id']}/directions",
        {"options": [{"title": "Escalate", "logline": "A", "beats": [], "character_impacts": [], "thread_impacts": [], "risks": [], "canon_proposals": [], "next_hook": "B"}]},
    )
    assert option.status == 200
    direction_id = option.json["directions"][0]["id"]
    api_request(session, "PUT", f"/api/v1/chapters/{chapter['id']}", {"expected_revision_id": chapter["current_revision_id"], "body": "author edit"})

    decision = api_request(session, "POST", f"/api/v1/narrative/sessions/{created['id']}/decision", {"selected_ids": [direction_id], "locked_beats": [], "merged_payload": None})

    assert decision.status == 409
    assert decision.json["error"]["code"] == "generation_stale"


def test_direction_decision_is_idempotent_for_the_same_payload(tmp_path: Path):
    session, chapter, card_set = _session_setup(tmp_path)
    created = api_request(session, "POST", "/api/v1/narrative/sessions", {"chapter_id": chapter["id"], "card_set_id": card_set["id"]}).json["session"]
    direction = api_request(session, "POST", f"/api/v1/narrative/sessions/{created['id']}/directions", {"options": [{"title": "Hold", "logline": "A", "beats": [], "character_impacts": [], "thread_impacts": [], "risks": [], "canon_proposals": [], "next_hook": "B"}]}).json["directions"][0]
    payload = {"selected_ids": [direction["id"]], "locked_beats": [], "merged_payload": None}

    first = api_request(session, "POST", f"/api/v1/narrative/sessions/{created['id']}/decision", payload)
    second = api_request(session, "POST", f"/api/v1/narrative/sessions/{created['id']}/decision", payload)

    assert first.status == second.status == 200
    assert first.json["decision"]["decision_fingerprint"] == second.json["decision"]["decision_fingerprint"]
