from __future__ import annotations

from fastapi import HTTPException
import pytest

from backend.http.routers import story_records
from backend.story_review import ReviewService
from backend.story_state import StoryStateStore


def _finish_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("story engine route unexpectedly awaited an async dependency")


def test_story_engine_http_stages_validates_and_adopts_through_review(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: store)
    monkeypatch.setattr(
        story_records,
        "get_project_notes_dir",
        lambda project_id=None, create=False: str(notes_root),
    )
    monkeypatch.setattr(
        story_records,
        "get_story_review",
        lambda project_id=None: ReviewService(store, notes_root=notes_root),
    )

    person = store.create_entity(kind="character", name="示例人物", summary="旧简介")
    action = {
        "action_id": "update-summary",
        "type": "set_material_fields",
        "entity_id": person["id"],
        "core": {"summary": "渡口受伤"},
    }
    paths = {
        (route.path, method)
        for route in story_records.api_router.routes
        for method in getattr(route, "methods", set())
    }
    assert ("/story/changesets", "POST") in paths
    assert ("/story/proposals/{proposal_id}/validate", "POST") in paths

    staged = _finish_route(
        story_records.stage_story_changeset(
            {"actions": [action]}, project_id="alpha", idempotency_key="http-test-1"
        )
    )
    proposal = store.get_proposal(staged["proposal_id"])
    assert staged["message"] == "已暂存设定提案。请先审阅，采用后才会更新设定并留下修改记录。"
    assert proposal["kind"] == "story_changeset"
    assert proposal["payload"]["intent_category"] == "candidate"
    assert proposal["payload"]["scope"]["mode"] == "author"
    assert store.get_entity(person["id"])["summary"] == "旧简介"

    validation = _finish_route(
        story_records.validate_story_changeset(staged["proposal_id"], project_id="alpha")
    )
    assert validation["status"] == "valid"
    assert validation["actions"][0]["after"]["core"]["summary"] == "渡口受伤"

    adopted = _finish_route(
        story_records.update_story_proposal(
            staged["proposal_id"], {"status": "accepted"}, project_id="alpha"
        )
    )
    assert adopted["proposal"]["status"] == "committed"
    assert adopted["document_sync"]["sync_status"] == "not_required"
    assert store.get_entity(person["id"])["summary"] == "渡口受伤"
    assert len(store.list_commits()) == 1

    with pytest.raises(HTTPException) as failure:
        _finish_route(
            story_records.stage_story_changeset(
                {"actions": [action], "intent_category": "explicit_write"},
                project_id="alpha",
                idempotency_key="http-test-2",
            )
        )
    assert failure.value.status_code == 422


def test_story_changeset_proposal_detail_is_project_scoped(tmp_path, monkeypatch):
    database = tmp_path / "vault"
    store = StoryStateStore(database, project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    proposal = store.create_proposal(
        kind="story_changeset",
        payload={"schema_version": "story-engine.v1", "actions": [{"action_id": "a1"}]},
        source_revision="source-1",
    )
    other_project = StoryStateStore(database, project_id="beta")
    other_project.create_project(project_id="beta", name="beta")

    monkeypatch.setattr(
        story_records,
        "get_story_store",
        lambda project_id=None: store if project_id == "alpha" else other_project,
    )

    detail = _finish_route(story_records.get_story_proposal(proposal["id"], project_id="alpha"))
    assert detail["id"] == proposal["id"]
    assert detail["payload"]["actions"][0]["action_id"] == "a1"

    with pytest.raises(HTTPException) as failure:
        _finish_route(story_records.get_story_proposal(proposal["id"], project_id="beta"))
    assert failure.value.status_code == 404
    assert failure.value.detail == {"code": "proposal_not_found", "message": "在当前项目中找不到这份提案。"}


def test_story_changeset_rejection_is_author_scoped_and_only_applies_while_pending(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    pending = store.create_proposal(
        kind="story_changeset", payload={"actions": []}, source_revision="source-pending"
    )
    committed = store.create_proposal(
        kind="story_changeset", payload={"actions": []}, source_revision="source-committed"
    )
    store.set_proposal_status(committed["id"], "committed")
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: store)

    rejected = _finish_route(
        story_records.update_story_proposal(
            pending["id"], {"status": "rejected"}, project_id="alpha"
        )
    )
    assert rejected["status"] == "rejected"
    assert store.get_proposal(committed["id"])["status"] == "committed"
    assert store.list_commits() == []

    with pytest.raises(HTTPException) as failure:
        _finish_route(
            story_records.update_story_proposal(
                committed["id"], {"status": "rejected"}, project_id="alpha"
            )
        )
    assert failure.value.status_code == 409
    assert failure.value.detail == {"code": "proposal_stale", "message": "这份设定提案已处理，无法再拒绝。"}
