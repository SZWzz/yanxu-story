from fastapi import HTTPException
import pytest

from backend.http.routers import story_records
from backend.story_state import StoryStateStore


def _finish_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("organization profile route unexpectedly awaited an async dependency")


def test_organization_profile_routes_are_project_scoped(tmp_path, monkeypatch):
    routes = {
        (route.path, method)
        for route in story_records.api_router.routes
        for method in getattr(route, "methods", set())
    }
    route_path = "/story/entities/{entity_id}/organization-profile"
    assert (route_path, "GET") in routes
    assert (route_path, "PATCH") in routes

    stores = {
        "alpha": StoryStateStore(tmp_path / "vault", project_id="alpha"),
        "beta": StoryStateStore(tmp_path / "vault", project_id="beta"),
    }
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: stores[project_id])
    monkeypatch.setattr(story_records, "get_project_notes_dir", lambda project_id=None, create=False: str(tmp_path / "notes"))
    organization = stores["alpha"].create_entity(kind="organization", name="巡夜司")

    saved = _finish_route(story_records.update_story_organization_profile(
        organization["id"],
        {"profile": {"purpose": "守护王城"}, "expected_revision_id": organization["revision_id"]},
        project_id="alpha",
    ))
    loaded = _finish_route(story_records.get_story_organization_profile(organization["id"], project_id="alpha"))
    assert saved["profile"] == {"purpose": "守护王城"}
    assert loaded == {key: saved[key] for key in ("entity_id", "profile", "revision_id")}
    with pytest.raises(HTTPException) as failure:
        _finish_route(story_records.get_story_organization_profile(organization["id"], project_id="beta"))
    assert failure.value.status_code == 400


def test_organization_profile_route_rejects_unknown_request_keys(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: store)
    monkeypatch.setattr(story_records, "get_project_notes_dir", lambda project_id=None, create=False: str(tmp_path / "notes"))
    organization = store.create_entity(kind="organization", name="巡夜司")
    with pytest.raises(HTTPException):
        _finish_route(story_records.update_story_organization_profile(
            organization["id"],
            {"profile": {}, "expected_revision_id": organization["revision_id"], "force": True},
            project_id="alpha",
        ))
