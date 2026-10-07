"""AM22 作者接口：候选预览 / 逐项采用 / 待采用列表。

只打临时 vault（`material_api_client`）+ 直接读同一份 SQLite 的 store，不碰真实 vault。
"""

from __future__ import annotations

from pathlib import Path

from backend.story_material_candidates import stage
from backend.story_knowledge import sync_story_record
from material_fixtures import (
    create_material_project,
    material_api_client,
    open_material_store,
)

__all__ = ["material_api_client"]


def _candidate(tmp_path, *, summary: str = "候选简介", name: str | None = None):
    store = open_material_store(tmp_path)
    entity = store.create_entity(kind="character", name="林默", summary="旧简介")
    changes: dict[str, str] = {"summary": summary}
    if name:
        changes["name"] = name
    proposal = stage(store, entity["id"], None, changes, reason="整理")
    return store, entity, proposal


def test_candidate_preview_route_returns_the_comparison(tmp_path, material_api_client):
    create_material_project(material_api_client)
    _store, entity, proposal = _candidate(tmp_path, name="苏砚")

    response = material_api_client.get(
        f"/api/story/materials/candidates/{proposal['id']}/preview",
        params={"project_id": "alpha", "selected_paths": "summary"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["selected_paths"] == ["summary"]
    assert body["available_paths"] == ["name", "summary"]
    assert body["fields"][0]["path"] == "name"
    assert body["preview_hash"]
    assert body["entity_revision"]
    assert body["applyable"] is True
    assert entity["id"] == proposal["payload"]["entity_id"]


def test_candidate_preview_route_returns_404_for_an_unknown_candidate(material_api_client):
    create_material_project(material_api_client)

    response = material_api_client.get(
        "/api/story/materials/candidates/proposal_missing/preview",
        params={"project_id": "alpha"},
    )

    assert response.status_code == 404


def test_candidate_apply_route_commits_the_author_selection(tmp_path, material_api_client):
    create_material_project(material_api_client)
    store, entity, proposal = _candidate(tmp_path, name="苏砚")
    preview = material_api_client.get(
        f"/api/story/materials/candidates/{proposal['id']}/preview",
        params={"project_id": "alpha", "selected_paths": "summary"},
    ).json()

    payload = {
        "selected_paths": ["summary"],
        "entity_revision": preview["entity_revision"],
        "preview_hash": preview["preview_hash"],
        "operation_id": "op-http-1",
    }
    response = material_api_client.post(
        f"/api/story/materials/candidates/{proposal['id']}/apply",
        json=payload,
        params={"project_id": "alpha"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["story_commit_id"]
    assert body["applied_paths"] == ["summary"]
    current = store.get_entity(entity["id"])
    assert current["summary"] == "候选简介"
    assert current["name"] == "林默"

    # 同一 operation_id 再来一次：回原 commit，不重复应用。
    replay = material_api_client.post(
        f"/api/story/materials/candidates/{proposal['id']}/apply",
        json=payload,
        params={"project_id": "alpha"},
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["replayed"] is True
    assert replay.json()["story_commit_id"] == body["story_commit_id"]
    assert len(store.list_commits()) == 1


def test_candidate_apply_route_refuses_a_stale_revision_without_writing(tmp_path, material_api_client):
    create_material_project(material_api_client)
    store, entity, proposal = _candidate(tmp_path)
    preview = material_api_client.get(
        f"/api/story/materials/candidates/{proposal['id']}/preview",
        params={"project_id": "alpha"},
    ).json()

    store.update_entity(
        entity["id"], expected_revision_id=preview["entity_revision"], summary="作者后改的"
    )
    response = material_api_client.post(
        f"/api/story/materials/candidates/{proposal['id']}/apply",
        json={
            "selected_paths": ["summary"],
            "entity_revision": preview["entity_revision"],
            "preview_hash": preview["preview_hash"],
            "operation_id": "op-http-stale",
        },
        params={"project_id": "alpha"},
    )

    # 过期是冲突（409），客户端据此走“重新预览再采用”。
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "candidate_stale"
    assert store.get_entity(entity["id"])["summary"] == "作者后改的"
    assert store.list_commits() == []
    assert store.get_proposal(proposal["id"])["status"] == "pending"


def test_candidate_preview_and_apply_are_bound_to_the_source_document(
    tmp_path, material_api_client
):
    create_material_project(material_api_client)
    store, entity, proposal = _candidate(tmp_path)
    notes = Path(tmp_path) / "vault" / ".storyide" / "projects" / "alpha" / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    sync_story_record(notes, store, "entity", store.get_entity(entity["id"]))
    rule_document = notes / "人物.md"
    preview = material_api_client.get(
        f"/api/story/materials/candidates/{proposal['id']}/preview",
        params={"project_id": "alpha", "selected_paths": "summary"},
    ).json()

    assert preview["source_fingerprint"]
    assert preview["approval_baseline"]["entity_revision"] == preview["entity_revision"]
    original = rule_document.read_text(encoding="utf-8")
    authored = original.replace("- 简介：旧简介", "- 简介：作者文件后来修改")
    rule_document.write_text(authored, encoding="utf-8")
    response = material_api_client.post(
        f"/api/story/materials/candidates/{proposal['id']}/apply",
        json={
            "selected_paths": preview["selected_paths"],
            "entity_revision": preview["entity_revision"],
            "preview_hash": preview["preview_hash"],
            "operation_id": "op-source-stale",
        },
        params={"project_id": "alpha"},
    )

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "candidate_stale"
    assert store.get_entity(entity["id"])["summary"] == "旧简介"
    assert rule_document.read_text(encoding="utf-8") == authored
    assert store.list_commits() == []


def test_candidate_list_route_filters_by_entity(tmp_path, material_api_client):
    create_material_project(material_api_client)
    store = open_material_store(tmp_path)
    first = store.create_entity(kind="character", name="林默", summary="旧简介")
    second = store.create_entity(kind="character", name="顾遥")
    mine = stage(store, first["id"], None, {"summary": "候选简介"})
    stage(store, second["id"], None, {"summary": "别人的候选"})

    response = material_api_client.get(
        "/api/story/materials/candidates",
        params={"project_id": "alpha", "entity_id": first["id"]},
    )

    assert response.status_code == 200, response.text
    rows = response.json()["candidates"]
    assert [row["proposal_id"] for row in rows] == [mine["id"]]
    assert rows[0]["changed_fields"] == ["summary"]
    assert "旧简介" not in response.text


def test_candidate_list_infers_profile_field_for_author_created_proposal(tmp_path, material_api_client):
    create_material_project(material_api_client)
    store = open_material_store(tmp_path)
    entity = store.create_entity(kind="character", name="林默")
    proposal = store.create_proposal(
        kind="material_update",
        payload={
            "entity_id": entity["id"],
            "changes": {"profile": {"builtin:appearance": "候选外貌"}},
            "reason": "补全档案",
            "expected_revision_id": entity["revision_id"],
        },
        source_revision=entity["revision_id"],
    )

    response = material_api_client.get(
        "/api/story/materials/candidates",
        params={"project_id": "alpha", "entity_id": entity["id"]},
    )

    assert response.status_code == 200, response.text
    rows = response.json()["candidates"]
    assert rows[0]["proposal_id"] == proposal["id"]
    assert rows[0]["changed_fields"] == ["builtin:appearance"]
    assert "候选外貌" not in response.text
