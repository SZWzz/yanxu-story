"""A group member has one request budget across tool and text dispatches."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest

from backend.agent_simulation_runner import SimulationRunner
from backend.agent_simulations import SimulationStore
from tests.test_group_chat import _cast


@pytest.mark.parametrize(("limit", "scenario", "expected_status", "expected_requests"), [
    (1, "fallback", "failed", 1),
    (2, "fallback", "completed", 2),
    (2, "overflow", "failed", 2),
    (3, "overflow", "completed", 3),
    (3, "unknown", "failed", 2),
    (3, "cancel", "cancelled", 1),
])
def test_fallback_and_compaction_share_the_group_member_budget(
    tmp_path, monkeypatch, limit, scenario, expected_status, expected_requests,
):
    from backend.http.routers import simulations as router

    store = SimulationStore(tmp_path / "room.sqlite3")
    dispatches = []

    async def unsupported(**kwargs):
        dispatches.append("tools")
        return {"failed": True, "unsupported_tools": True, "model_requests_used": 1}

    class Provider:
        def __init__(self, **kwargs):
            pass

        def generate(self, request):
            dispatches.append("text")
            if scenario == "unknown":
                raise RuntimeError("outcome_unknown")
            if scenario == "overflow" and len(dispatches) == 2:
                raise RuntimeError("provider_context_overflow")
            return SimpleNamespace(text="先核对这一章。")

    monkeypatch.setattr(router, "simulation_store_for_runtime", lambda: store)
    monkeypatch.setattr(router, "get_story_store", lambda _: SimpleNamespace(vault_root=tmp_path))
    monkeypatch.setattr(router, "build_readonly_project_snapshot", lambda *a, **kw: "")
    monkeypatch.setattr(router, "resolve_endpoint_for_agent", lambda *a, **kw: {
        "provider": "fixture", "model": "fixture", "base_url": "https://fixture.invalid",
        "api_key": "", "endpoint_kind": "", "timeout_seconds": 5, "context_window": 32000,
    })
    monkeypatch.setattr(router, "_run_group_chat_harness", unsupported)
    monkeypatch.setattr(router, "OpenAICompatibleProvider", Provider)
    monkeypatch.setattr(router, "_REAL_OPENAI_PROVIDER", Provider)

    async def run():
        host, reader, critic = _cast()
        reader = replace(reader, allowed_tools=("read_chapters",), max_requests=limit)
        invoke = router._default_actor_invoker("proj-1", reader)

        async def with_history(member, messages, context):
            if scenario == "cancel":
                context = {**context, "is_cancelled": lambda: bool(dispatches)}
            return await invoke(member, [
                {"role": "user", "content": "讨论第三章。"},
                {"role": "assistant", "content": "先查人物。"},
                *messages,
            ], context)

        runner = SimulationRunner(store, actor_invoker=with_history)
        room = await runner.create_room(
            project_id="proj-1", title="第三章", room_mode="group_chat", topology_kind="router",
            max_rounds=4, scene_goal="核对人物", cast=(host, reader, critic),
        )
        gid = room["group_id"]
        response = await runner.send_message(
            project_id="proj-1", group_id=gid, text="继续。", mention_actor_ids=[reader.actor_id],
        )
        assert dispatches == ["tools"] + ["text"] * (expected_requests - 1)
        assert response["status"] == expected_status
        events = await runner.read_stage_events(project_id="proj-1", group_id=gid)
        if scenario == "cancel":
            assert all(e["value"].get("event_type") != "actor_message" for e in events)
            return
        if scenario == "unknown":
            assert "outcome_unknown" in response["error"]
        event, = [e["value"] for e in events if e["value"].get("event_type") in {"actor_message", "run_failed"}]
        assert event["requests_used"] == expected_requests

    try:
        asyncio.run(run())
    finally:
        store.close()
