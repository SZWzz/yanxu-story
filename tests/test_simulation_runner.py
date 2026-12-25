"""Tests for Phase 1 SimulationRunner built on yanxu_harness 0.8.0a1."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Mapping

from yanxu_harness.evals.multi_agent import (
    check_handoff_context_integrity,
    compare_multi_agent_replay,
    detect_deadlock_or_ping_pong,
    run_scope_leak_probe,
)

from backend.agent_simulation_runner import SimulationRunner
from backend.agent_simulations import SimulationStore
from backend.story_simulation_rules import SimulationCastMember


def _make_cast() -> tuple[SimulationCastMember, ...]:
    return (
        SimulationCastMember(actor_id="director", role_kind="director", name="导演", persona_prompt="控场"),
        SimulationCastMember(actor_id="lin", role_kind="character", name="林渊", entity_id="ent_lin", persona_prompt="冷静试探"),
        SimulationCastMember(actor_id="zhou", role_kind="character", name="周沉", entity_id="ent_zhou", persona_prompt="多疑防御"),
    )


def test_simulation_runner_enforces_pov_isolation_and_passes_leak_probe(tmp_path: Path) -> None:
    seen_prompts: dict[str, list[dict[str, Any]]] = {}

    async def fake_invoker(actor: SimulationCastMember, messages: list[dict[str, Any]], context: Mapping[str, Any]) -> dict[str, Any]:
        seen_prompts.setdefault(actor.actor_id, []).extend(messages)
        if actor.actor_id == "lin":
            return {
                "public_text": "茶凉了，周兄还是说说今晚的码头吧。",
                "private_monologue": "SECRET_LIN_TOKEN_42 绝不能现在说出口。",
            }
        if actor.actor_id == "zhou":
            return {
                "public_text": "码头风大，林兄倒是有兴致。",
                "private_monologue": "SECRET_ZHOU_TOKEN_99 我的人已埋伏在后门。",
            }
        return {"public_text": "烛火微晃，两人目光交锋。", "next_actors": ["lin"], "converge": False}

    async def _run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=fake_invoker)
            room = await runner.create_room(
                project_id="proj-1",
                title="码头茶楼",
                topology_kind="round_robin",
                max_rounds=2,
                scene_goal="互相试探",
                cast=_make_cast(),
                initial_secrets={
                    "lin": "SECRET_LIN_TOKEN_42",
                    "zhou": "SECRET_ZHOU_TOKEN_99",
                },
            )
            group_id = room["group_id"]

            # Execute 3 steps: director -> lin -> zhou
            await runner.step(project_id="proj-1", group_id=group_id)
            await runner.step(project_id="proj-1", group_id=group_id)
            await runner.step(project_id="proj-1", group_id=group_id)

            lin_bb = await store.blackboard.list_entries(
                namespace="proj-1", group_id=group_id, reader_actor_id="lin"
            )
            zhou_bb = await store.blackboard.list_entries(
                namespace="proj-1", group_id=group_id, reader_actor_id="zhou"
            )
            report = run_scope_leak_probe(
                [
                    ("lin", [e.value for e in lin_bb] + seen_prompts.get("lin", []), False),
                    ("zhou", [e.value for e in zhou_bb] + seen_prompts.get("zhou", []), False),
                ],
                sentinels={
                    "SECRET_LIN_TOKEN_42": "lin",
                    "SECRET_ZHOU_TOKEN_99": "zhou",
                },
            )
            assert report.clean, f"POV leak detected: {report.findings}"

            snapshot = await store.groups.read_snapshot("proj-1", group_id)
            assert snapshot is not None
            assert detect_deadlock_or_ping_pong(
                snapshot, registered_actor_ids=("director", "lin", "zhou")
            ) == ()
        finally:
            store.close()

    asyncio.run(_run())


def test_simulation_runner_supports_pause_interject_resume_and_rewind(tmp_path: Path) -> None:
    async def fake_invoker(actor: SimulationCastMember, messages: list[dict[str, Any]], context: Mapping[str, Any]) -> dict[str, Any]:
        return {"public_text": f"{actor.name}回应", "converge": False}

    async def _run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=fake_invoker)
            room = await runner.create_room(
                project_id="proj-1",
                title="干预测试",
                topology_kind="round_robin",
                max_rounds=4,
                cast=_make_cast(),
            )
            gid = room["group_id"]
            await runner.step(project_id="proj-1", group_id=gid)
            await runner.step(project_id="proj-1", group_id=gid)

            paused = await runner.pause_actor(project_id="proj-1", group_id=gid, actor_id="lin", reason="作者暂停")
            assert paused["actor_id"] == "lin"
            resumed = await runner.resume_actor(project_id="proj-1", group_id=gid, actor_id="lin", reason="作者恢复")
            assert resumed["actor_id"] == "lin"

            injected = await runner.inject_moderator_message(
                project_id="proj-1",
                group_id=gid,
                text="此时门外传来急促的马蹄声！",
                to_actor_ids=["lin", "zhou"],
            )
            assert injected["message_id"]

            rewound = await runner.rewind_to_turn(project_id="proj-1", group_id=gid, target_turn_seq=1)
            assert rewound["turn_seq"] == 1
        finally:
            store.close()

    asyncio.run(_run())


def test_simulation_runner_reports_explicit_failure_without_fabricating_output(tmp_path: Path) -> None:
    async def failing_invoker(actor: SimulationCastMember, messages: list[dict[str, Any]], context: Mapping[str, Any]) -> dict[str, Any]:
        raise RuntimeError("provider_timeout")

    async def _run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=failing_invoker)
            room = await runner.create_room(
                project_id="proj-1",
                title="失败态测试",
                topology_kind="router",
                max_rounds=2,
                cast=_make_cast(),
            )
            result = await runner.step(project_id="proj-1", group_id=room["group_id"])
            assert result["status"] == "failed"
            assert "provider_timeout" in result["error"]
            assert result["public_text"] == ""
            binding = store.get_binding("proj-1", room["group_id"])
            assert binding is not None and binding["status"] == "failed"
        finally:
            store.close()

    asyncio.run(_run())


def test_simulation_runner_tracks_handoff_integrity_and_replay_determinism(tmp_path: Path) -> None:
    async def fake_invoker(actor: SimulationCastMember, messages: list[dict[str, Any]], context: Mapping[str, Any]) -> dict[str, Any]:
        if actor.actor_id == "lin":
            return {"public_text": "交给周兄接话", "handoff_to": "zhou", "handoff_reason": "转移焦点"}
        return {"public_text": "我接下了话茬", "converge": True}

    async def _run() -> None:
        traces = []
        for idx in range(2):
            store = SimulationStore(tmp_path / f"sim_{idx}.sqlite3")
            try:
                runner = SimulationRunner(store, actor_invoker=fake_invoker)
                room = await runner.create_room(
                    project_id="proj-1",
                    title="移交测试",
                    topology_kind="handoff",
                    max_rounds=2,
                    cast=_make_cast(),
                )
                gid = room["group_id"]
                await runner.step(project_id="proj-1", group_id=gid)
                receipts = await store.groups.read_handoffs("proj-1", gid)
                assert len(receipts) == 1
                integrity = check_handoff_context_integrity(
                    receipts[0], expected_context_digest=receipts[0].context_digest
                )
                assert integrity.intact
                turns = await store.groups.read_turns("proj-1", gid)
                traces.append([{"actor_ids": list(t.actor_ids), "status": t.topology_status} for t in turns])
            finally:
                store.close()
        cmp = compare_multi_agent_replay(traces[0], traces[1])
        assert cmp.matched, cmp.differences

    asyncio.run(_run())
