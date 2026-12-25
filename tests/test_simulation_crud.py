"""CRUD tests for custom agents, editable/deletable simulation presets, and room deletion."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.agent_simulations import SimulationStore
import backend.http.routers.simulations as sim_router


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    from backend.bootstrap.config import ConfigSnapshot
    from backend.bootstrap.runtime import AppRuntime, bind_runtime, reset_runtime
    from backend.story_state import StoryStateStore
    vault = tmp_path / "vault"
    catalog = StoryStateStore(vault, project_id="default")
    catalog.get_project()
    for project_id in ("book-a", "book-b"):
        catalog.create_project(project_id=project_id, name=project_id)
    snapshot = ConfigSnapshot(
        _values={"storage": {"notes_dir": str(vault), "plugins_dir": str(tmp_path / "plugins")}},
        config_path=tmp_path / "config.yaml", version_path=None, project_id="default", demo_mode=False, options={},
    )
    runtime = AppRuntime(snapshot)
    store = SimulationStore(vault / ".storyide" / "simulations.sqlite3")
    runtime.simulation_store = store
    monkeypatch.setattr(sim_router, "current_runtime", lambda: runtime)
    monkeypatch.setattr(sim_router, "simulation_store_for_runtime", lambda runtime=None: store)
    monkeypatch.setattr(sim_router, "get_story_store", lambda pid: StoryStateStore(vault, project_id=pid))
    token = bind_runtime(runtime)
    app = FastAPI()
    app.include_router(sim_router.simulations_api_router, prefix="/api")
    try:
        yield TestClient(app)
    finally:
        reset_runtime(token)
        store.close()


def test_custom_agent_crud_and_project_isolation(client: TestClient) -> None:
    # Empty initially
    assert client.get("/api/projects/book-a/simulations/agents").json()["agents"] == []

    # Create
    created = client.post(
        "/api/projects/book-a/simulations/agents",
        json={
            "name": "世界观考据员",
            "role_kind": "analyst",
            "persona_prompt": "只核查历法、官职与地理事实。",
            "model": "deepseek-chat",
            "max_requests": 6,
        },
    )
    assert created.status_code == 201
    agent = created.json()
    aid = agent["agent_id"]
    assert agent["name"] == "世界观考据员"
    assert agent["max_requests"] == 6

    # Project isolation
    assert client.get("/api/projects/book-b/simulations/agents").json()["agents"] == []

    # Update
    updated = client.patch(
        f"/api/projects/book-a/simulations/agents/{aid}",
        json={"name": "高级考据员", "max_requests": 10},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "高级考据员"
    assert updated.json()["max_requests"] == 10

    # Delete
    deleted = client.delete(f"/api/projects/book-a/simulations/agents/{aid}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert client.get("/api/projects/book-a/simulations/agents").json()["agents"] == []
    assert client.delete(f"/api/projects/book-a/simulations/agents/{aid}").status_code == 404


def test_preset_seed_once_delete_persists_create_and_reset(client: TestClient) -> None:
    # Initial load seeds default presets into SQLite
    initial = client.get("/api/projects/book-a/simulations/presets").json()["presets"]
    assert len(initial) >= 2
    first_id = initial[0]["preset_id"]

    # Delete a starter preset and ensure it does NOT resurrect on reload
    assert client.delete(f"/api/projects/book-a/simulations/presets/{first_id}").status_code == 200
    after_delete = client.get("/api/projects/book-a/simulations/presets").json()["presets"]
    assert all(p["preset_id"] != first_id for p in after_delete)

    # Create custom preset
    created = client.post(
        "/api/projects/book-a/simulations/presets",
        json={
            "title": "三方密谈",
            "description": "三人轮流试探",
            "topology_kind": "round_robin",
            "max_rounds": 3,
            "recommended_roles": [
                {"actor_id": "director", "role_kind": "director", "name": "主持"},
                {"actor_id": "a", "role_kind": "character", "name": "甲", "entity_id": "ent_a"},
            ],
        },
    )
    assert created.status_code == 201
    custom_id = created.json()["preset_id"]
    assert created.json()["is_builtin"] is False

    # Reset restores missing starter preset without removing custom preset
    reset_res = client.post("/api/projects/book-a/simulations/presets/reset")
    assert reset_res.status_code == 200
    ids = {p["preset_id"] for p in reset_res.json()["presets"]}
    assert first_id in ids
    assert custom_id in ids


def test_room_create_and_delete(client: TestClient) -> None:
    created = client.post(
        "/api/projects/book-a/simulations",
        json={
            "title": "码头暗战",
            "topology_kind": "router",
            "max_rounds": 4,
            "cast": [
                {"actor_id": "director", "role_kind": "director", "name": "导演"},
                {"actor_id": "shen", "role_kind": "character", "name": "沈砚", "entity_id": "ent_shen"},
            ],
        },
    )
    assert created.status_code == 201
    gid = created.json()["group_id"]

    assert len(client.get("/api/projects/book-a/simulations").json()["rooms"]) == 1
    assert client.delete(f"/api/projects/book-a/simulations/{gid}").status_code == 200
    assert client.get("/api/projects/book-a/simulations").json()["rooms"] == []
    assert client.get(f"/api/projects/book-a/simulations/{gid}").status_code == 404
    assert client.delete(f"/api/projects/book-a/simulations/{gid}").status_code == 404


def test_agent_extended_profile_capabilities_and_collaboration_mode(client: TestClient) -> None:
    caps = client.get("/api/projects/book-a/simulations/capabilities")
    assert caps.status_code == 200
    assert any(tool["id"] == "read_chapters" for tool in caps.json()["tools"])

    created = client.post(
        "/api/projects/book-a/simulations/agents",
        json={
            "name": "逻辑评审官",
            "role_kind": "analyst",
            "avatar_color": "green",
            "response_style": "critical",
            "approval_mode": "ask",
            "allowed_tools": ["read_chapters", "check_continuity"],
            "enabled_skills": ["continuity-check"],
            "max_requests": 12,
            "max_output_tokens": 1024,
            "max_consecutive_turns": 2,
            "verifier_id": "strict_v1",
        },
    )
    assert created.status_code == 201
    agent = created.json()
    assert agent["avatar_color"] == "green"
    assert agent["response_style"] == "critical"
    assert agent["approval_mode"] == "ask"
    assert agent["allowed_tools"] == ["read_chapters", "check_continuity"]
    assert agent["enabled_skills"] == ["continuity-check"]
    assert agent["max_output_tokens"] == 1024
    assert agent["max_consecutive_turns"] == 2
    assert agent["verifier_id"] == "strict_v1"

    patched = client.patch(
        f"/api/projects/book-a/simulations/agents/{agent['agent_id']}",
        json={"clear_max_output_tokens": True, "response_style": "concise"},
    )
    assert patched.status_code == 200
    assert patched.json()["max_output_tokens"] is None
    assert patched.json()["response_style"] == "concise"

    collab = client.post(
        "/api/projects/book-a/simulations",
        json={
            "title": "大纲评审会",
            "room_mode": "collaboration",
            "topology_kind": "round_robin",
            "max_rounds": 3,
            "cast": [
                {"actor_id": "director", "role_kind": "director", "name": "主控"},
                {"actor_id": agent["agent_id"], "role_kind": "analyst", "name": "逻辑评审官"},
            ],
        },
    )
    assert collab.status_code == 201
    room = collab.json()
    assert room["room_mode"] == "collaboration"

    conv = client.post(f"/api/projects/book-a/simulations/{room['group_id']}/converge")
    assert conv.status_code == 200
    assert conv.json()["draft"]["mode"] == "collaboration"
    assert "action_items" in conv.json()["draft"]

