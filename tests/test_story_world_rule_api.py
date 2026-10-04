from importlib import import_module, util

from backend import story_record_markdown
from backend.http.routers import story_records
from backend.story_state import StoryStateStore


def _finish_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("story world-owner route unexpectedly awaited an async dependency")


def test_world_rule_owner_routes_are_project_scoped_and_use_the_owner_service(tmp_path, monkeypatch):
    routes = {
        (route.path, method)
        for route in story_records.api_router.routes
        for method in getattr(route, "methods", set())
    }
    route_path = "/story/entities/{entity_id}/world-owner"
    assert (route_path, "GET") in routes
    assert (route_path, "PATCH") in routes

    stores = {
        "alpha": StoryStateStore(tmp_path / "vault", project_id="alpha"),
        "beta": StoryStateStore(tmp_path / "vault", project_id="beta"),
    }
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: stores[project_id])
    monkeypatch.setattr(story_records, "get_project_notes_dir", lambda project_id=None, create=False: str(tmp_path / "notes"))

    world = stores["alpha"].create_entity(kind="world", name="示例世界")
    rule = stores["alpha"].create_entity(kind="world_rule", name="灵气")
    saved = _finish_route(story_records.update_story_world_rule_owner(
        rule["id"],
        {"owner_world_id": world["id"], "expected_revision_id": rule["revision_id"]},
        project_id="alpha",
    ))
    owner = _finish_route(story_records.get_story_world_rule_owner(rule["id"], project_id="alpha"))

    assert saved["owner_world_id"] == world["id"]
    assert owner["owner_world"]["name"] == "示例世界"
    assert owner["revision_id"] == saved["revision_id"]


def test_world_owner_route_delegates_markdown_sync_to_its_domain_module(tmp_path, monkeypatch):
    spec = util.find_spec("backend.story_world_rule_sync")
    assert spec is not None, "world-owner document sync needs a dedicated module"
    sync_module = import_module("backend.story_world_rule_sync")
    assert not hasattr(story_record_markdown, "update_story_world_rule_owner_record")

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    world = store.create_entity(kind="world", name="示例世界")
    rule = store.create_entity(kind="world_rule", name="灵气")
    sentinel = {"delegated": True}
    monkeypatch.setattr(
        sync_module,
        "update_story_world_rule_owner_record",
        lambda *args, **kwargs: sentinel,
    )
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: store)
    monkeypatch.setattr(
        story_records,
        "get_project_notes_dir",
        lambda project_id=None, create=False: str(tmp_path / "notes"),
    )

    result = _finish_route(
        story_records.update_story_world_rule_owner(
            rule["id"],
            {"owner_world_id": world["id"], "expected_revision_id": rule["revision_id"]},
            project_id="alpha",
        )
    )

    assert result is sentinel


def test_world_rules_list_route_returns_bound_rules_for_the_requested_project(tmp_path, monkeypatch):
    routes = {
        (route.path, method)
        for route in story_records.api_router.routes
        for method in getattr(route, "methods", set())
    }
    assert ("/story/worlds/{world_id}/rules", "GET") in routes

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: store)
    world = store.create_entity(kind="world", name="示例世界")
    rule = store.create_entity(kind="world_rule", name="灵气")
    store.set_world_rule_owner(rule["id"], world["id"], expected_revision_id=rule["revision_id"])

    result = _finish_route(story_records.list_story_world_rules(world["id"], project_id="alpha"))

    assert result["world_id"] == world["id"]
    assert result["rules"] == [{"id": rule["id"], "name": "灵气", "summary": ""}]
    assert result["has_more"] is False
