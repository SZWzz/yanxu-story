from fastapi import HTTPException
import pytest

from backend.http.routers import story_records
from backend.story_state import StoryStateStore


def _finish_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("world profile route unexpectedly awaited an async dependency")


def test_world_profile_routes_are_project_scoped_and_use_profile_service(tmp_path, monkeypatch):
    routes = {
        (route.path, method)
        for route in story_records.api_router.routes
        for method in getattr(route, "methods", set())
    }
    route_path = "/story/entities/{entity_id}/world-profile"
    assert (route_path, "GET") in routes
    assert (route_path, "PATCH") in routes

    stores = {
        "alpha": StoryStateStore(tmp_path / "vault", project_id="alpha"),
        "beta": StoryStateStore(tmp_path / "vault", project_id="beta"),
    }
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: stores[project_id])
    monkeypatch.setattr(
        story_records,
        "get_project_notes_dir",
        lambda project_id=None, create=False: str(tmp_path / "notes"),
    )

    world = stores["alpha"].create_entity(kind="world", name="示例世界")
    saved = _finish_route(story_records.update_story_world_profile(
        world["id"],
        {"profile": {"era_context": "灵气衰退时期"}, "expected_revision_id": world["revision_id"]},
        project_id="alpha",
    ))
    loaded = _finish_route(story_records.get_story_world_profile(world["id"], project_id="alpha"))

    assert saved["profile"] == {"era_context": "灵气衰退时期"}
    assert loaded == {key: saved[key] for key in ("entity_id", "profile", "revision_id")}

    with pytest.raises(HTTPException) as failure:
        _finish_route(story_records.get_story_world_profile(world["id"], project_id="beta"))
    assert failure.value.status_code == 400


def test_world_profile_route_rejects_caller_revision_and_unknown_request_keys(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: store)
    world = store.create_entity(kind="world", name="示例世界")

    with pytest.raises(HTTPException):
        _finish_route(story_records.update_story_world_profile(
            world["id"],
            {"profile": {}, "expected_revision_id": world["revision_id"], "revision_id": "caller"},
            project_id="alpha",
        ))
    with pytest.raises(HTTPException):
        _finish_route(story_records.update_story_world_profile(
            world["id"],
            {"profile": {}, "expected_revision_id": world["revision_id"], "force": True},
            project_id="alpha",
        ))
