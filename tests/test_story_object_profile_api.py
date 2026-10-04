from fastapi import HTTPException
import pytest

from backend.http.routers import story_records
from backend.story_state import StoryStateStore


def _finish_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("object profile route unexpectedly awaited an async dependency")


def test_object_profile_routes_accept_object_and_item_without_changing_kind(tmp_path, monkeypatch):
    routes = {
        (route.path, method)
        for route in story_records.api_router.routes
        for method in getattr(route, "methods", set())
    }
    route_path = "/story/entities/{entity_id}/object-profile"
    assert (route_path, "GET") in routes
    assert (route_path, "PATCH") in routes
    stores = {
        "alpha": StoryStateStore(tmp_path / "vault", project_id="alpha"),
        "beta": StoryStateStore(tmp_path / "vault", project_id="beta"),
    }
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: stores[project_id])
    monkeypatch.setattr(story_records, "get_project_notes_dir", lambda project_id=None, create=False: str(tmp_path / "notes"))
    object_entity = stores["alpha"].create_entity(kind="object", name="镇魂铃")
    item_entity = stores["alpha"].create_entity(kind="item", name="旧钥匙")
    world = stores["alpha"].create_entity(kind="world", name="示例世界")

    for entity, field in ((object_entity, "category"), (item_entity, "function")):
        saved = _finish_route(story_records.update_story_object_profile(
            entity["id"],
            {"profile": {field: "已有设定"}, "expected_revision_id": entity["revision_id"]},
            project_id="alpha",
        ))
        assert saved["profile"] == {field: "已有设定"}
        assert _finish_route(story_records.get_story_object_profile(entity["id"], project_id="alpha"))["profile"] == {field: "已有设定"}

    assert stores["alpha"].get_entity(object_entity["id"])["kind"] == "object"
    assert stores["alpha"].get_entity(item_entity["id"])["kind"] == "item"
    with pytest.raises(HTTPException) as foreign:
        _finish_route(story_records.get_story_object_profile(object_entity["id"], project_id="beta"))
    assert foreign.value.status_code == 400
    with pytest.raises(HTTPException) as wrong_kind:
        _finish_route(story_records.get_story_object_profile(world["id"], project_id="alpha"))
    assert wrong_kind.value.status_code == 400
