import pytest
from fastapi import HTTPException

from backend.http.routers import story_records
from backend.story_state import StoryStateStore


def _complete_sync_coroutine(coroutine):
    """Drive a no-await route handler without opening a Windows event loop."""
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("route handler unexpectedly awaited an async dependency")


def test_relation_type_http_routes_are_registered_for_project_scoped_crud(tmp_path, monkeypatch):
    routes = {
        (route.path, method)
        for route in story_records.api_router.routes
        for method in getattr(route, "methods", set())
    }
    assert ("/story/relation-types", "GET") in routes
    assert ("/story/relation-types", "POST") in routes
    assert ("/story/relation-types/{relation_type_id}", "PATCH") in routes
    assert ("/story/relation-types/{relation_type_id}", "DELETE") in routes

    stores = {
        "alpha": StoryStateStore(tmp_path, project_id="alpha"),
        "beta": StoryStateStore(tmp_path, project_id="beta"),
    }
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: stores[project_id])

    created = _complete_sync_coroutine(
        story_records.create_story_relation_type(
            {
                "label": "互相守约",
                "aliases": ["守约关系"],
                "direction": "symmetric",
                "source_kinds": ["character"],
                "target_kinds": ["organization"],
            },
            project_id="alpha",
        )
    )
    alpha_types = _complete_sync_coroutine(story_records.list_story_relation_types(project_id="alpha"))
    beta_types = _complete_sync_coroutine(story_records.list_story_relation_types(project_id="beta"))
    assert created["custom"] is True
    assert any(item["id"] == created["id"] for item in alpha_types["relation_types"])
    assert all(item["id"] != created["id"] for item in beta_types["relation_types"])

    updated = _complete_sync_coroutine(
        story_records.update_story_relation_type(
            created["id"],
            {
                "label": "约定同盟",
                "expected_revision_id": created["revision_id"],
            },
            project_id="alpha",
        )
    )
    assert updated["label"] == "约定同盟"
    deleted = _complete_sync_coroutine(
        story_records.delete_story_relation_type(
            created["id"],
            {"expected_revision_id": updated["revision_id"]},
            project_id="alpha",
        )
    )
    assert deleted == {"deleted": True}


@pytest.mark.parametrize("field", ["aliases", "source_kinds", "target_kinds"])
def test_relation_type_create_rejects_non_list_fields_as_bad_request(tmp_path, monkeypatch, field):
    store = StoryStateStore(tmp_path, project_id="alpha")
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: store)
    payload = {
        "label": "盟约",
        "aliases": [],
        "direction": "symmetric",
        "source_kinds": [],
        "target_kinds": [],
    }
    payload[field] = 1

    with pytest.raises(HTTPException) as error:
        _complete_sync_coroutine(
            story_records.create_story_relation_type(payload, project_id="alpha")
        )

    assert error.value.status_code == 400
