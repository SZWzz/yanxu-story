"""AM22 作者接口：候选预览 / 逐项采用 / 待采用列表。

只打临时 vault（`material_api_client`）+ 直接读同一份 SQLite 的 store，不碰真实 vault。
"""

from __future__ import annotations

from backend.story_material_candidates import stage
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
