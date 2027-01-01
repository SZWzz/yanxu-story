from fastapi import HTTPException
import pytest

from backend.http.routers import story_records
from backend.story_state import StoryStateStore


def _finish_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("character-profile route unexpectedly awaited an async dependency")


def test_character_profile_routes_use_the_project_store_and_profile_service(tmp_path, monkeypatch):
    routes = {
        (route.path, method)
        for route in story_records.api_router.routes
        for method in getattr(route, "methods", set())
    }
    route_path = "/story/entities/{entity_id}/profile"
    assert (route_path, "GET") in routes
    assert (route_path, "PATCH") in routes

    stores = {
        "alpha": StoryStateStore(tmp_path / "vault", project_id="alpha"),
        "beta": StoryStateStore(tmp_path / "vault", project_id="beta"),
    }
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: stores[project_id])
    monkeypatch.setattr(story_records, "get_project_notes_dir", lambda project_id=None, create=False: str(tmp_path / "notes"))

    person = stores["alpha"].create_entity(kind="character", name="示例人物")
    saved = _finish_route(story_records.update_story_character_profile(
        person["id"],
        {"profile": {"gender": "男", "goals": "登顶"}, "expected_revision_id": person["revision_id"]},
        project_id="alpha",
    ))
    loaded = _finish_route(story_records.get_story_character_profile(person["id"], project_id="alpha"))

    assert saved["profile"] == {"gender": "男", "goals": "登顶"}
    assert saved["voice_available"] is True
    assert loaded == {key: saved[key] for key in ("entity_id", "profile", "revision_id", "voice_available")}
    stores["alpha"].update_entity(person["id"], expected_revision_id=saved["revision_id"], status="archived")
    archived = _finish_route(story_records.get_story_character_profile(person["id"], project_id="alpha"))
    assert archived["voice_available"] is False
    assert archived["profile"] == loaded["profile"]

    with pytest.raises(HTTPException) as failure:
        _finish_route(story_records.get_story_character_profile(person["id"], project_id="beta"))
    assert failure.value.status_code == 400
