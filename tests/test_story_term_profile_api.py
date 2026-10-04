from fastapi import HTTPException
import pytest

from backend.http.routers import story_records
from backend.story_state import StoryStateStore


def _finish_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("term profile route unexpectedly awaited an async dependency")


def test_term_profile_routes_are_project_scoped_and_keep_aliases_structured(tmp_path, monkeypatch):
    routes = {
        (route.path, method)
        for route in story_records.api_router.routes
        for method in getattr(route, "methods", set())
    }
    route_path = "/story/entities/{entity_id}/term-profile"
    assert (route_path, "GET") in routes
    assert (route_path, "PATCH") in routes
    stores = {
        "alpha": StoryStateStore(tmp_path / "vault", project_id="alpha"),
        "beta": StoryStateStore(tmp_path / "vault", project_id="beta"),
    }
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: stores[project_id])
    monkeypatch.setattr(story_records, "get_project_notes_dir", lambda project_id=None, create=False: str(tmp_path / "notes"))
    term = stores["alpha"].create_entity(kind="term", name="灵气")

    result = _finish_route(story_records.update_story_term_profile(
        term["id"],
        {"profile": {"aliases": ["元气", "灵息"]}, "expected_revision_id": term["revision_id"]},
        project_id="alpha",
    ))
    assert result["profile"]["aliases"] == ["元气", "灵息"]
    with pytest.raises(HTTPException) as failure:
        _finish_route(story_records.get_story_term_profile(term["id"], project_id="beta"))
    assert failure.value.status_code == 400
