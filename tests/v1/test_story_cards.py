"""Replayable story card sets are bound to the chapter revision."""

from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def test_draw_cards_is_bound_to_revision_and_seed(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "抽卡", "body": "正文"}).json["chapter"]
    payload = {
        "chapter_id": chapter["id"],
        "expected_revision_id": chapter["current_revision_id"],
        "count": 3,
        "seed": 7,
    }

    first = api_request(session, "POST", "/api/v1/card-sets", payload)
    second = api_request(session, "POST", "/api/v1/card-sets", payload)

    assert first.status == second.status == 201
    assert first.json["card_set"]["input_fingerprint"] == second.json["card_set"]["input_fingerprint"]
    assert [card["type"] for card in first.json["card_set"]["cards"]] == [
        card["type"] for card in second.json["card_set"]["cards"]
    ]


def test_card_replace_preserves_locked_cards_and_rejects_stale_revision(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "锁卡", "body": "正文"}).json["chapter"]
    created = api_request(
        session,
        "POST",
        "/api/v1/card-sets",
        {
            "chapter_id": chapter["id"],
            "expected_revision_id": chapter["current_revision_id"],
            "count": 3,
            "seed": 9,
        },
    ).json["card_set"]
    locked_id = created["cards"][0]["id"]
    replace_id = created["cards"][1]["id"]

    assert api_request(
        session,
        "POST",
        f"/api/v1/card-sets/{created['id']}/cards/{locked_id}/lock",
        {"locked": True},
    ).status == 200
    replaced = api_request(
        session,
        "POST",
        f"/api/v1/card-sets/{created['id']}/cards/{replace_id}/replace",
        {"seed": 10},
    )
    assert replaced.status == 200
    assert next(card for card in replaced.json["card_set"]["cards"] if card["id"] == locked_id)["locked"] is True

    updated = api_request(
        session,
        "PUT",
        f"/api/v1/chapters/{chapter['id']}",
        {"expected_revision_id": chapter["current_revision_id"], "body": "新正文"},
    )
    assert updated.status == 200
    stale = api_request(
        session,
        "POST",
        f"/api/v1/card-sets/{created['id']}/cards/{replace_id}/replace",
        {"seed": 11},
    )
    assert stale.status == 409
    assert stale.json["error"]["code"] == "card_stale"


def test_card_set_rejects_invalid_count_and_is_project_scoped(tmp_path: Path):
    first = open_project(tmp_path / "first")
    second = open_project(tmp_path / "second")
    chapter = api_request(first, "POST", "/api/v1/chapters", {"title": "边界", "body": "正文"}).json["chapter"]

    invalid = api_request(
        first,
        "POST",
        "/api/v1/card-sets",
        {"chapter_id": chapter["id"], "expected_revision_id": chapter["current_revision_id"], "count": 6},
    )
    assert invalid.status == 422
    assert api_request(second, "GET", "/api/v1/card-sets/card-set-does-not-belong").status == 404
