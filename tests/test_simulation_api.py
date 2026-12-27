"""API tests for /api/projects/{project_id}/simulations (Phases 1, 2 & 4)."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.agent_simulations import SimulationStore
from backend.http.routers import simulations as sim_router

_BOUND_TOKENS: list = []


import pytest


@pytest.fixture(autouse=True)
def _unwind_bound_runtimes():
    yield
    from backend.bootstrap.runtime import reset_runtime

    while _BOUND_TOKENS:
        reset_runtime(_BOUND_TOKENS.pop())


def _build_client(tmp_path: Path, monkeypatch) -> TestClient:
    from backend.bootstrap.config import ConfigSnapshot
    from backend.bootstrap.runtime import AppRuntime, bind_runtime
    from backend.story_state import StoryStateStore

    vault = tmp_path / "vault"
    catalog = StoryStateStore(vault, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id="proj-1", name="Project one")
    catalog.create_project(project_id="proj-2", name="Project two")
    snapshot = ConfigSnapshot(
        _values={"storage": {"notes_dir": str(vault), "plugins_dir": str(tmp_path / "plugins")}},
        config_path=tmp_path / "config.yaml", version_path=None, project_id="default", demo_mode=False, options={},
    )
    runtime = AppRuntime(snapshot)
    store = SimulationStore(vault / ".storyide" / "simulations.sqlite3")
    runtime.simulation_store = store
    monkeypatch.setattr(sim_router, "current_runtime", lambda: runtime)
    monkeypatch.setattr(sim_router, "get_story_store", lambda pid: catalog if pid == "default" else StoryStateStore(vault, project_id=pid))
    monkeypatch.setattr(sim_router, "simulation_store_for_runtime", lambda runtime=None: store)
    monkeypatch.setattr(sim_router, "_build_context_manifest", lambda project_id, chapter_id: None)
    monkeypatch.setattr(sim_router, "_build_book_blueprint", lambda project_id: {})
    # The test router itself owns this binding; unwind it at test teardown so
    # subsequent tests in the same process never inherit the throwaway runtime.
    import pytest as _pytest

    token = bind_runtime(runtime)
    _BOUND_TOKENS.append(token)

    async def fake_invoker(actor, messages, context):
        return {"public_text": f"{actor.name}：推进剧情。", "private_monologue": f"{actor.actor_id} 暗想"}

    monkeypatch.setattr(sim_router, "_default_actor_invoker", lambda project_id, actor: fake_invoker)

    app = FastAPI()
    app.include_router(sim_router.simulations_api_router, prefix="/api")
    return TestClient(app)


def test_simulation_api_lifecycle_presets_step_interject_converge(tmp_path: Path, monkeypatch) -> None:
    client = _build_client(tmp_path, monkeypatch)

    presets = client.get("/api/projects/proj-1/simulations/presets")
    assert presets.status_code == 200
    assert any(p["preset_id"] == "duel" for p in presets.json()["presets"])

    created = client.post(
        "/api/projects/proj-1/simulations",
        json={
            "title": "城头对峙",
            "chapter_id": "ch-1",
            "topology_kind": "round_robin",
            "max_rounds": 3,
            "scene_goal": "争抢虎符",
            "cast": [
                {"actor_id": "director", "role_kind": "director", "name": "导演"},
                {"actor_id": "a", "role_kind": "character", "name": "陆沉", "entity_id": "ent_a"},
                {"actor_id": "critic", "role_kind": "critic", "name": "节奏编辑"},
            ],
        },
    )
    assert created.status_code == 201, created.text
    gid = created.json()["group_id"]

    # Isolated across projects
    assert client.get("/api/projects/proj-2/simulations").json()["rooms"] == []
    assert client.get(f"/api/projects/proj-2/simulations/{gid}").status_code == 404

    step1 = client.post(f"/api/projects/proj-1/simulations/{gid}/step")
    assert step1.status_code == 200, step1.text
    assert step1.json()["status"] == "completed"

    interject = client.post(
        f"/api/projects/proj-1/simulations/{gid}/interject",
        json={"text": "城下突然点燃烽火！"},
    )
    assert interject.status_code == 200, interject.text

    converge = client.post(f"/api/projects/proj-1/simulations/{gid}/converge")
    assert converge.status_code == 200, converge.text
    body = converge.json()
    assert body["draft"]["status"] == "staged_draft"
    assert len(body["draft"]["scene_beats"]) >= 1
    assert "文学化重构" in body["prose_prompt"]

    events = client.get(f"/api/projects/proj-1/simulations/{gid}/events")
    assert events.status_code == 200
    assert any(e["visibility"] == "public" for e in events.json()["events"])

    # SSE stream returns stage_event payloads and terminates cleanly.
    sse = client.get(f"/api/projects/proj-1/simulations/{gid}/events/stream?max_events=5&poll_seconds=0")
    assert sse.status_code == 200
    assert sse.headers["content-type"].startswith("text/event-stream")
    assert "event: stage_event" in sse.text
    assert "event: end" in sse.text

    # Run and cancel endpoints exist and return explicit status.
    run_resp = client.post(f"/api/projects/proj-1/simulations/{gid}/run", json={"max_steps": 1})
    assert run_resp.status_code == 200, run_resp.text
    assert run_resp.json()["steps_executed"] == 1
    cancel_resp = client.post(f"/api/projects/proj-1/simulations/{gid}/cancel")
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["cancelled"] == 0

    # Room rename preserves existing events.
    renamed = client.patch(
        f"/api/projects/proj-1/simulations/{gid}",
        json={"title": "城头对峙 · 修订版", "scene_goal": "确认虎符真伪"},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["title"] == "城头对峙 · 修订版"
    assert renamed.json()["scene_goal"] == "确认虎符真伪"


def test_group_chat_api_and_narrative_guards(tmp_path: Path, monkeypatch) -> None:
    from backend.agent_simulation_runner import SimulationRunner
    from backend.story_state import StoryStateStore

    story_dir = tmp_path / "story"
    story_dir.mkdir()
    story = StoryStateStore(story_dir, project_id="proj-g")
    story.create_project(project_id="proj-g", name="护栏测试")
    ch = story.create_chapter(note_path="ch1.md", title="第一章", content="夜色压城。", status="drafting")
    ent = story.create_entity(kind="character", name="陆沉")
    story.record_resource_delta(
        entity_id=ent["id"],
        chapter_id=ch["id"],
        name="旧药丸",
        category="consumable",
        value_after="0",
        status_badge="depleted",
        note="已在战前用尽",
    )
    ch2 = story.create_chapter(
        note_path="ch2.md",
        title="第二章",
        content="再入城关。",
        status="drafting",
        participant_entity_ids=[ent["id"]],
    )

    sim_store = SimulationStore(tmp_path / "sim.sqlite3")
    captured_contexts: list[dict] = []

    async def fake_invoker(actor, messages, context):
        captured_contexts.append(dict(context))
        return {"public_text": "陆沉伸手摸向旧药丸。", "skip": False}

    monkeypatch.setattr(sim_router, "simulation_store_for_runtime", lambda runtime=None: sim_store)
    monkeypatch.setattr(sim_router, "_build_context_manifest", lambda project_id, chapter_id: None)
    monkeypatch.setattr(sim_router, "_default_actor_invoker", lambda project_id, actor: fake_invoker)
    monkeypatch.setattr(sim_router, "get_story_store", lambda project_id: story)

    app = FastAPI()
    app.include_router(sim_router.simulations_api_router, prefix="/api")
    client = TestClient(app)

    room = client.post(
        "/api/projects/proj-g/simulations",
        json={
            "title": "群聊诊断",
            "room_mode": "group_chat",
            "cast": [
                {"actor_id": "host", "role_kind": "director", "name": "主持"},
                {"actor_id": "editor", "role_kind": "analyst", "name": "审校"},
            ],
        },
    )
    assert room.status_code == 201, room.text
    gid = room.json()["group_id"]
    sent = client.post(
        f"/api/projects/proj-g/simulations/{gid}/messages",
        json={"text": "@审校 帮我看下节奏", "client_message_id": "m1"},
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["status"] == "completed"
    assert sent.json()["rounds"] >= 1
    assert captured_contexts[0]["scope_fact"]["scope"] == "pov"
    stop = client.post(f"/api/projects/proj-g/simulations/{gid}/stop")
    assert stop.status_code == 200 and stop.json()["cancelled"] == 0

    # Verify project_entity_resources + build_scope_fact + compute_onstage_cognition_gaps
    # run inside SimulationRunner.step against the real StoryStateStore.
    import asyncio

    async def _run_sim_step():
        runner = SimulationRunner(
            sim_store,
            actor_invoker=fake_invoker,
            story_store_loader=lambda pid: story,
        )
        sim_room = await runner.create_room(
            project_id="proj-g",
            title="资源校验",
            room_mode="simulation",
            chapter_id=ch2["id"],
            topology_kind="round_robin",
            max_rounds=2,
            cast=[
                {"actor_id": "director", "role_kind": "director", "name": "导演"},
                {"actor_id": "lu", "role_kind": "character", "name": "陆沉", "entity_id": ent["id"]},
            ],
        )
        await runner.step(project_id="proj-g", group_id=sim_room["group_id"])  # director
        res = await runner.step(project_id="proj-g", group_id=sim_room["group_id"])  # lu
        assert res["scope_facts"]["lu"]["scope"] == "pov"
        assert res["scope_facts"]["lu"]["viewer_entity_id"] == ent["id"]
        assert any("旧药丸" in w for w in res["resource_warnings"])
        assert "cognition_gap_count" in res

    asyncio.run(_run_sim_step())
    sim_store.close()


def test_simulation_paused_actors_stream_run_and_propose_blueprint(tmp_path: Path, monkeypatch) -> None:
    from backend.story_state import StoryStateStore

    client = _build_client(tmp_path, monkeypatch)
    vault = tmp_path / "vault"
    story = StoryStateStore(vault, project_id="proj-1")
    chapter = story.create_chapter(note_path="chapters/ch1.md", title="第一章 暗夜", content="夜色压城。", status="drafting")
    ent = story.create_entity(kind="character", name="林渊")

    created = client.post(
        "/api/projects/proj-1/simulations",
        json={
            "title": "暗夜密谈",
            "chapter_id": chapter["id"],
            "topology_kind": "round_robin",
            "max_rounds": 2,
            "scene_goal": "交换情报",
            "cast": [
                {"actor_id": "director", "role_kind": "director", "name": "导演"},
                {"actor_id": "lin", "role_kind": "character", "name": "林渊", "entity_id": ent["id"]},
            ],
        },
    )
    assert created.status_code == 201, created.text
    gid = created.json()["group_id"]

    # Pause actor and verify GET room hydrates paused_actors
    paused = client.post(f"/api/projects/proj-1/simulations/{gid}/pause", json={"actor_id": "lin"})
    assert paused.status_code == 200, paused.text
    room_detail = client.get(f"/api/projects/proj-1/simulations/{gid}")
    assert room_detail.status_code == 200, room_detail.text
    assert "lin" in room_detail.json()["paused_actors"]

    # Stream run executes incrementally over SSE
    stream_res = client.post(
        f"/api/projects/proj-1/simulations/{gid}/run/stream",
        json={"max_steps": 1},
    )
    assert stream_res.status_code == 200
    assert stream_res.headers["content-type"].startswith("text/event-stream")
    assert "event: step" in stream_res.text
    assert "event: done" in stream_res.text

    # Converge and stage beats as status='proposed' chapter blueprint proposal
    proposed = client.post(f"/api/projects/proj-1/simulations/{gid}/converge/propose-blueprint", json={})
    assert proposed.status_code == 200, proposed.text
    body = proposed.json()
    assert body["chapter_id"] == chapter["id"]
    assert body["proposal"]["status"] == "proposed"
    assert body["scene_beats_added"] >= 1
    pending = story.blueprint_service().drafts(f"chapter:{chapter['id']}")
    assert any(row["id"] == body["proposal"]["id"] for row in pending["items"])
