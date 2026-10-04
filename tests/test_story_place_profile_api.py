from fastapi import HTTPException
import pytest

from backend.http.routers import story_records
from backend.story_state import StoryStateStore


def _finish_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("place profile route unexpectedly awaited an async dependency")


def test_place_profile_routes_accept_place_and_legacy_location_kinds(tmp_path, monkeypatch):
    routes = {
        (route.path, method)
        for route in story_records.api_router.routes
        for method in getattr(route, "methods", set())
    }
    route_path = "/story/entities/{entity_id}/place-profile"
    assert (route_path, "GET") in routes
    assert (route_path, "PATCH") in routes
    stores = {
        "alpha": StoryStateStore(tmp_path / "vault", project_id="alpha"),
        "beta": StoryStateStore(tmp_path / "vault", project_id="beta"),
    }
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: stores[project_id])
    monkeypatch.setattr(story_records, "get_project_notes_dir", lambda project_id=None, create=False: str(tmp_path / "notes"))
    place = stores["alpha"].create_entity(kind="place", name="雾港")
    location = stores["alpha"].create_entity(kind="location", name="旧灯塔")

    for entity, field in ((place, "place_type"), (location, "access_limits")):
        result = _finish_route(story_records.update_story_place_profile(
            entity["id"],
            {"profile": {field: "已有设定"}, "expected_revision_id": entity["revision_id"]},
            project_id="alpha",
        ))
        assert result["profile"] == {field: "已有设定"}
    with pytest.raises(HTTPException) as failure:
        _finish_route(story_records.get_story_place_profile(place["id"], project_id="beta"))
    assert failure.value.status_code == 400
