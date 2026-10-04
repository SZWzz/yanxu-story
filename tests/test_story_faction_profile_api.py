from fastapi import HTTPException
import pytest

from backend.http.routers import story_records
from backend.story_state import StoryStateStore


def _finish_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("faction profile route unexpectedly awaited an async dependency")


def test_faction_profile_routes_are_project_scoped(tmp_path, monkeypatch):
    routes = {
        (route.path, method)
        for route in story_records.api_router.routes
        for method in getattr(route, "methods", set())
    }
    route_path = "/story/entities/{entity_id}/faction-profile"
    assert (route_path, "GET") in routes
    assert (route_path, "PATCH") in routes
    stores = {
        "alpha": StoryStateStore(tmp_path / "vault", project_id="alpha"),
        "beta": StoryStateStore(tmp_path / "vault", project_id="beta"),
    }
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: stores[project_id])
    monkeypatch.setattr(story_records, "get_project_notes_dir", lambda project_id=None, create=False: str(tmp_path / "notes"))
    faction = stores["alpha"].create_entity(kind="faction", name="逐日盟")
    saved = _finish_route(story_records.update_story_faction_profile(
        faction["id"],
        {"profile": {"stance": "反对灵脉垄断"}, "expected_revision_id": faction["revision_id"]},
        project_id="alpha",
    ))
    assert saved["profile"] == {"stance": "反对灵脉垄断"}
    assert _finish_route(story_records.get_story_faction_profile(faction["id"], project_id="alpha"))["profile"] == saved["profile"]
    with pytest.raises(HTTPException) as failure:
        _finish_route(story_records.get_story_faction_profile(faction["id"], project_id="beta"))
    assert failure.value.status_code == 400
