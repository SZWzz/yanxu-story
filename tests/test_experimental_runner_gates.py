"""Regression gates for real failure, cancellation, visibility and concurrency."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.agent_simulation_runner import (
    GroupChatBusy,
    SimulationRunner,
    parse_actor_mentions,
)
from backend.agent_simulations import SimulationStore
from backend.group_chat_context import effective_group_chat_tools
from backend.story_simulation_rules import SimulationCastMember


def _cast() -> list[dict]:
    return [
        {"actor_id": "director", "role_kind": "director", "name": "导演"},
        {"actor_id": "analyst", "role_kind": "analyst", "name": "审校"},
    ]


async def _room(runner: SimulationRunner, *, mode="simulation", topology="fanout_gather", secret=False, max_rounds=1):
    return await runner.create_room(
        project_id="alpha", title="gate", room_mode=mode, topology_kind=topology,
        max_rounds=max_rounds, cast=_cast(), initial_secrets={"analyst": "PRIVATE_SECRET"} if secret else {},
    )


def test_run_exhaustion_reports_incomplete_not_completed(tmp_path: Path) -> None:
    async def invoke(actor, messages, context):
        return {"public_text": "reply", "converge": False, "handoff_to": "analyst", "next_actors": ["analyst"]}

    async def test():
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoke)
            room = await _room(runner, max_rounds=10)
            room = await runner.update_room(project_id="alpha", group_id=room["group_id"], title="gate")
            gid = room["group_id"]
            result = await runner.run(project_id="alpha", group_id=gid, max_steps=4)
            assert result["status"] == "incomplete"
            assert result["error"] == "simulation_step_limit"
            assert result["steps_executed"] == 4
            binding = store.get_binding("alpha", gid)
            assert binding["status"] == "paused"
            assert binding["last_error"] == "simulation_step_limit"
        finally:
            store.close()

    asyncio.run(test())


def test_stop_during_model_call_does_not_persist_late_simulation_reply(tmp_path: Path) -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    async def invoke(actor, messages, context):
        if not started.is_set():
            started.set()
            await release.wait()
        return {"public_text": "LATE AFTER STOP", "converge": True}

    async def test():
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoke)
            gid = (await _room(runner))["group_id"]
            task = asyncio.create_task(runner.run(project_id="alpha", group_id=gid, max_steps=1))
            await asyncio.wait_for(started.wait(), 1.0)
            stopped = await runner.stop_chat(project_id="alpha", group_id=gid)
            assert stopped["cancelled"] == 1
            release.set()
            result = await asyncio.wait_for(task, 1.0)
            assert result["status"] == "cancelled"
            assert store.get_binding("alpha", gid)["status"] == "cancelled"
            events = await runner.read_stage_events(project_id="alpha", group_id=gid)
            assert not any(e["value"].get("public_text") == "LATE AFTER STOP" for e in events)
        finally:
            store.close()

    asyncio.run(test())


def test_public_stage_events_never_return_private_or_director_content(tmp_path: Path) -> None:
    async def test():
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=lambda a, m, c: _reply("ok"))

            async def _reply(name):
                return {"public_text": "only_public", "skip": False}
            room = await _room(runner, mode="group_chat", topology="round_robin", secret=True)
            gid = room["group_id"]
            assert await runner.read_stage_events(project_id="alpha", group_id=gid, include_private=True, reader_actor_id="analyst") == []
            result = await runner.send_message(project_id="alpha", group_id=gid, text="hello", mention_actor_ids=["analyst"])
            assert result["status"] == "completed"
            leaked = await runner.read_stage_events(project_id="alpha", group_id=gid, include_private=True, reader_actor_id="analyst")
            assert all(e["visibility"] == "public" for e in leaked)
            assert all("PRIVATE_SECRET" not in str(e) for e in leaked)
            assert any(e["value"].get("public_text") for e in leaked)
        finally:
            store.close()

    asyncio.run(test())
    assert "PRIVATE_SECRET"


def test_concurrent_duplicate_author_message_starts_one_model_sequence(tmp_path: Path) -> None:
    calls = 0

    async def invoke(actor, messages, context):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return {"public_text": "reply", "skip": False}

    async def test():
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoke)
            gid = (await _room(runner, mode="group_chat", topology="round_robin"))["group_id"]
            results = await asyncio.gather(
                runner.send_message(project_id="alpha", group_id=gid, text="hello", mention_actor_ids=["analyst"], client_message_id="req-1"),
                runner.send_message(project_id="alpha", group_id=gid, text="hello", mention_actor_ids=["analyst"], client_message_id="req-1"),
                return_exceptions=True,
            )
            successes = [r for r in results if isinstance(r, dict)]
            busy = [r for r in results if isinstance(r, GroupChatBusy)]
            assert len(successes) == 1 and len(busy) == 1
            assert calls == 1
            retry = await runner.send_message(project_id="alpha", group_id=gid, text="hello", mention_actor_ids=["analyst"], client_message_id="req-1")
            assert retry["duplicate"] is True and retry["status"] == "completed"
            assert calls == 1
        finally:
            store.close()

    asyncio.run(test())


def test_cleared_permissions_do_not_fall_back_to_old_cast_authority() -> None:
    assert effective_group_chat_tools(["propose_story_changes"], {"allowed_tools": []}, is_default=False) == []
    assert effective_group_chat_tools(["propose_story_changes"], {}, is_default=False) == ["propose_story_changes"]


def test_mention_must_match_a_full_handle_not_a_prefix() -> None:
    cast = (SimulationCastMember(actor_id="lin", role_kind="analyst", name="林"), SimulationCastMember(actor_id="lin2", role_kind="analyst", name="林渊"))
    assert parse_actor_mentions("@林间小路 请查", cast) == []
    assert parse_actor_mentions("@林 请查", cast) == ["lin"]
    assert parse_actor_mentions("@林渊，请查", cast) == ["lin2"]
