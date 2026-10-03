from fastapi import HTTPException
import pytest

from backend.http.routers import story_records
from backend.story_state import StoryStateStore


def _finish_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("story timeline route unexpectedly awaited an async dependency")


def test_entity_timeline_route_uses_the_requested_project_store(tmp_path, monkeypatch):
    routes = {
        (route.path, method)
        for route in story_records.api_router.routes
        for method in getattr(route, "methods", set())
    }
    route_path = "/story/entities/{entity_id}/timeline"
    assert (route_path, "GET") in routes

    stores = {
        "alpha": StoryStateStore(tmp_path / "vault", project_id="alpha"),
        "beta": StoryStateStore(tmp_path / "vault", project_id="beta"),
    }
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: stores[project_id])
    person = stores["alpha"].create_entity(kind="character", name="示例人物")
    position = stores["alpha"].create_position(label="初见", ordinal=10)
    stores["alpha"].create_event(title="初见苏荷", position_id=position["id"])

    result = _finish_route(story_records.get_story_entity_timeline(
        person["id"], project_id="alpha", position_id=position["id"]
    ))
    assert result["entity"]["id"] == person["id"]
    assert result["position"]["id"] == position["id"]
    assert result["events"] == []

    with pytest.raises(HTTPException) as failure:
        _finish_route(story_records.get_story_entity_timeline(
            person["id"], project_id="beta", position_id=position["id"]
        ))
    assert failure.value.status_code == 400
