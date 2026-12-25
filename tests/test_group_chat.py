"""Author-driven group chat on the shared harness stores (Hermes Desktop parity)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Mapping

import pytest

from backend.agent_simulation_runner import SimulationRunner
from backend.agent_simulations import SimulationStore
from backend.story_simulation_rules import SimulationCastMember


def _cast() -> tuple[SimulationCastMember, ...]:
    return (
        SimulationCastMember(actor_id="host", role_kind="director", name="主持汇总", persona_prompt="汇总分歧"),
        SimulationCastMember(actor_id="continuity", role_kind="analyst", name="连续性审校", persona_prompt="核查设定"),
        SimulationCastMember(actor_id="pacing", role_kind="critic", name="节奏编辑", persona_prompt="检查钩子节奏"),
    )


async def _make_room(store: SimulationStore, runner: SimulationRunner, *, mode: str = "group_chat") -> str:
    room = await runner.create_room(
        project_id="proj-1",
        title="第三章诊断",
        room_mode=mode,
        topology_kind="router",
        max_rounds=4,
        scene_goal="找出第三章卡文的真正原因",
        cast=_cast(),
    )
    return room["group_id"]


def test_group_chat_author_mentions_drive_only_targeted_member(tmp_path: Path) -> None:
    calls: list[tuple[str, list[dict[str, Any]], Mapping[str, Any]]] = []

    async def invoker(actor, messages, context):
        calls.append((actor.actor_id, messages, context))
        return {"public_text": f"{actor.name}：建议先收紧第二幕的重复信息。"}

    async def run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoker)
            gid = await _make_room(store, runner)
            result = await runner.send_message(
                project_id="proj-1",
                group_id=gid,
                text="@连续性审校 帮我查一下第三章的信息重复。",
                mention_actor_ids=["continuity"],
                client_message_id="author-1",
            )
            assert result["status"] == "completed"
            # Explicit mention scopes the first round. With Decision 2A, no
            # follow-up @ or handoff_to means the run stops cleanly after 1 round.
            assert [actor_id for actor_id, _, _ in calls] == ["continuity"]
            assert result["rounds"] == 1
            first = calls[0]
            assert first[0] == "continuity"
            assert first[2]["room_mode"] == "group_chat"
            assert any("帮我查一下" in str(m.get("content")) for m in first[1])
            events = await runner.read_stage_events(project_id="proj-1", group_id=gid)
            authors = [e for e in events if e["value"].get("event_type") == "author_message"]
            assert len(authors) == 1
            assert authors[0]["value"]["author_kind"] == "author"
            replies = [e for e in events if e["value"].get("event_type") == "actor_message"]
            assert replies and {e["value"]["actor_id"] for e in replies} <= {"continuity", "pacing"}
        finally:
            store.close()

    asyncio.run(run())


def test_group_chat_three_rounds_ten_members_and_a_full_silent_round_go_quiet(tmp_path: Path) -> None:
    calls: list[str] = []

    async def invoker(actor, messages, context):
        calls.append(actor.actor_id)
        return {"public_text": "继续补充一个具体事实。"}

    silent_calls: list[str] = []

    async def silent_invoker(actor, messages, context):
        silent_calls.append(actor.actor_id)
        return {"public_text": "", "skip": True}

    async def run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoker)
            gid = await _make_room(store, runner)
            result = await runner.send_message(project_id="proj-1", group_id=gid, text="先盘一下第三章的问题")
            # Decision 2A: without explicit @, all non-mention_only members take
            # one round (including host/director), and with no handoff the run stops.
            assert calls == ["host", "continuity", "pacing"]
            assert result["rounds"] == 1
            assert result["status"] == "completed"
            assert result["quiet"] is False

            runner.actor_invoker = silent_invoker
            result2 = await runner.send_message(project_id="proj-1", group_id=gid, text="还有别的意见吗？")
            assert result2["status"] == "completed"
            assert result2["quiet"] is True
            assert result2["rounds"] == 1
            assert len(silent_calls) == 3
            events = await runner.read_stage_events(project_id="proj-1", group_id=gid)
            skips = [e for e in events if e["value"].get("event_type") == "member_skipped"]
            assert len(skips) == 3
            assert all(not (e["value"].get("public_text") or "") for e in events
                       if e["value"].get("run_id") == result2["run_id"]
                       and e["value"].get("event_type") == "actor_message")
        finally:
            store.close()

    asyncio.run(run())


def test_group_chat_is_idempotent_project_scoped_and_accepts_legacy_collaboration(tmp_path: Path) -> None:
    calls: list[str] = []

    async def invoker(actor, messages, context):
        calls.append(actor.actor_id)
        return {"public_text": "收到。", "skip": True}

    async def run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoker)
            gid = await _make_room(store, runner)
            first = await runner.send_message(
                project_id="proj-1", group_id=gid, text="同一句话", client_message_id="same-key",
            )
            calls_after_first = len(calls)
            second = await runner.send_message(
                project_id="proj-1", group_id=gid, text="同一句话", client_message_id="same-key",
            )
            assert first["message_id"] == second["message_id"]
            assert len(calls) == calls_after_first
            events = await runner.read_stage_events(project_id="proj-1", group_id=gid)
            authors = [e for e in events if e["value"].get("event_type") == "author_message"]
            assert len(authors) == 1

            with pytest.raises(KeyError):
                await runner.send_message(project_id="proj-2", group_id=gid, text="跨项目")
            assert await runner.read_stage_events(project_id="proj-2", group_id=gid) == []

            legacy = await _make_room(store, runner, mode="collaboration")
            legacy_result = await runner.send_message(project_id="proj-1", group_id=legacy, text="旧协作群也继续聊")
            assert legacy_result["status"] == "completed"
        finally:
            store.close()

    asyncio.run(run())


def test_group_chat_failure_is_explicit_and_retry_does_not_repeat_done_members(tmp_path: Path) -> None:
    calls: list[str] = []
    fail_once = {"continuity": True}

    async def invoker(actor, messages, context):
        calls.append(actor.actor_id)
        if actor.actor_id == "continuity" and fail_once["continuity"]:
            fail_once["continuity"] = False
            raise RuntimeError("provider_timeout")
        return {"public_text": f"{actor.name}完成了。"}

    async def run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoker)
            gid = await _make_room(store, runner)
            failed = await runner.send_message(project_id="proj-1", group_id=gid, text="请讨论")
            assert failed["status"] == "failed"
            assert "provider_timeout" in failed["error"]
            assert failed["pending_actor_ids"]
            assert calls == ["host", "continuity"]
            assert failed["public_text"] == ""
            binding = store.get_binding("proj-1", gid)
            assert binding is not None and binding["status"] == "failed"

            retried = await runner.retry_message(project_id="proj-1", group_id=gid)
            assert retried["status"] == "completed"
            assert retried["run_id"] == failed["run_id"]
            assert calls == ["host", "continuity", "continuity", "pacing"]
            # Retrying finishes only pending members; host is never re-called.
            events = await runner.read_stage_events(project_id="proj-1", group_id=gid)
            replies = [e for e in events if e["value"].get("event_type") == "actor_message"]
            keyed = [(e["value"]["round_index"], e["value"]["actor_id"]) for e in replies]
            assert len(keyed) == len(set(keyed))
            assert len([e for e in events if e["value"].get("event_type") == "run_failed"]) == 1

            with pytest.raises(Exception):
                await runner.retry_message(project_id="proj-1", group_id=gid)
        finally:
            store.close()

    asyncio.run(run())


def test_group_chat_stop_cancels_current_run_and_keeps_author_message(tmp_path: Path) -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    async def invoker(actor, messages, context):
        started.set()
        try:
            # A provider thread may not observe cancellation promptly; the room
            # must not persist its late text after Stop was requested.
            await asyncio.wait_for(release.wait(), timeout=1.2)
        except asyncio.TimeoutError:
            pass
        return {"public_text": "迟到的回复不应入库"}

    async def run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoker)
            gid = await _make_room(store, runner)
            send_task = asyncio.create_task(
                runner.send_message(project_id="proj-1", group_id=gid, text="开始讨论")
            )
            await asyncio.wait_for(started.wait(), timeout=1)
            stopping = await runner.stop_chat(project_id="proj-1", group_id=gid)
            assert stopping["cancelled"] == 1
            result = await asyncio.wait_for(send_task, timeout=1)
            assert result["status"] == "cancelled"
            events = await runner.read_stage_events(project_id="proj-1", group_id=gid)
            assert any(e["value"].get("event_type") == "run_cancelled" for e in events)
            assert any(e["value"].get("event_type") == "author_message" for e in events)
            assert not any(e["value"].get("event_type") == "actor_message" for e in events)
            release.set()
        finally:
            store.close()

    asyncio.run(run())


def test_group_chat_rename_updates_room_without_touching_history(tmp_path: Path) -> None:
    async def invoker(actor, messages, context):
        return {"public_text": "", "skip": True}

    async def run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoker)
            gid = await _make_room(store, runner)
            await runner.send_message(project_id="proj-1", group_id=gid, text="一句话", client_message_id="rename-test")
            before = await runner.read_stage_events(project_id="proj-1", group_id=gid)
            updated = await runner.update_room(
                project_id="proj-1", group_id=gid, title="第三章诊断 · 修订", scene_goal="删掉重复信息",
            )
            assert updated["group_id"] == gid
            assert updated["title"] == "第三章诊断 · 修订"
            assert updated["scene_goal"] == "删掉重复信息"
            after = await runner.read_stage_events(project_id="proj-1", group_id=gid)
            assert [e["key"] for e in after] == [e["key"] for e in before]
        finally:
            store.close()

    asyncio.run(run())


def test_group_chat_idempotent_replay_and_failure_retry_survive_process_restart(tmp_path: Path) -> None:
    """A retried browser send never duplicates an earlier run after a server restart."""
    from backend import agent_simulation_runner as runner_module

    calls: list[str] = []
    should_fail = {"continuity": True}

    async def invoker(actor, messages, context):
        calls.append(actor.actor_id)
        if actor.actor_id == "continuity" and should_fail["continuity"]:
            should_fail["continuity"] = False
            raise RuntimeError("provider_timeout")
        return {"public_text": f"{actor.name}：新的答复。", "skip": False}

    async def run() -> None:
        path = tmp_path / "sim.sqlite3"
        store = SimulationStore(path)
        try:
            runner = SimulationRunner(store, actor_invoker=invoker)
            gid = await _make_room(store, runner)
            failed = await runner.send_message(
                project_id="proj-1", group_id=gid, text="两轮讨论", client_message_id="persist-key",
            )
            assert failed["status"] == "failed"
            before = len(calls)
            # A replay right after restart must return the recorded result and
            # never call the provider again (including the successful member).
            replayed = await runner.send_message(
                project_id="proj-1", group_id=gid, text="两轮讨论", client_message_id="persist-key",
            )
            assert replayed["status"] == "failed"
            assert replayed["run_id"] == failed["run_id"]
            assert len(calls) == before
        finally:
            store.close()

        # The caches are in-process accelerators only. Clear them so this test
        # really crosses the process boundary and exercises the durable rows.
        for cache in (
            runner_module._SHARED_ACTIVE_RUNS,
            runner_module._SHARED_CHAT_RESULTS,
            runner_module._SHARED_FAILED_RUNS,
        ):
            cache.clear()
        restarted_store = SimulationStore(path)
        try:
            restarted = SimulationRunner(restarted_store, actor_invoker=invoker)
            retried = await restarted.retry_message(project_id="proj-1", group_id=gid)
            assert retried["status"] == "completed"
            assert retried["run_id"] == failed["run_id"]
            events = await restarted.read_stage_events(project_id="proj-1", group_id=gid)
            # One run has only one reply per member and round, including the
            # member that had succeeded before the crash.
            keyed = [
                (e["value"].get("round_index"), e["value"].get("actor_id"))
                for e in events
                if e["value"].get("event_type") == "actor_message"
            ]
            assert len(keyed) == len(set(keyed))
            # The restarted runner knows which run it may retry (from durable
            # rows), so another retry is refused rather than run afresh.
            with pytest.raises(Exception):
                await restarted.retry_message(project_id="proj-1", group_id=gid)
        finally:
            restarted_store.close()

    asyncio.run(run())


def test_group_chat_rejects_automatic_simulation_drive_of_ordinary_room(tmp_path: Path) -> None:
    """Only an explicit author send may run group chat turns."""

    async def invoker(actor, messages, context):
        raise AssertionError("automatic simulation step must not invoke the provider")

    async def run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoker)
            gid = await _make_room(store, runner)
            with pytest.raises(Exception):
                await runner.step(project_id="proj-1", group_id=gid)
            with pytest.raises(Exception):
                await runner.run(project_id="proj-1", group_id=gid)
        finally:
            store.close()

    asyncio.run(run())


def test_group_chat_repeated_failed_retry_is_recorded_without_colliding_rows(tmp_path: Path) -> None:
    async def invoker(actor, messages, context):
        raise RuntimeError("provider_timeout")

    async def run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoker)
            gid = await _make_room(store, runner)
            first = await runner.send_message(project_id="proj-1", group_id=gid, text="开始讨论")
            assert first["status"] == "failed"
            for attempt in range(2):
                retried = await runner.retry_message(project_id="proj-1", group_id=gid)
                assert retried["status"] == "failed"
                assert "provider_timeout" in retried["error"]
                assert retried["run_id"] == first["run_id"]
            events = await runner.read_stage_events(project_id="proj-1", group_id=gid)
            failures = [e for e in events if e["value"].get("event_type") == "run_failed"]
            assert len(failures) == 3
            assert not any(e["value"].get("event_type") == "actor_message" for e in events)
        finally:
            store.close()

    asyncio.run(run())


def test_group_chat_orders_readers_first_and_relays_structured_handoff(tmp_path: Path) -> None:
    seen: list[tuple[str, list[dict[str, Any]], Mapping[str, Any]]] = []
    cast = (
        SimulationCastMember(
            actor_id="ag_yi",
            role_kind="analyst",
            name="小艺",
            persona_prompt="核查代价与漏洞",
            allowed_tools=(),
        ),
        SimulationCastMember(
            actor_id="default",
            role_kind="director",
            name="小砚",
            persona_prompt="读取章节与故事资料并整理事实",
            allowed_tools=("read_chapters", "read_story_entities", "blackboard_post"),
        ),
    )

    async def invoker(actor, messages, context):
        seen.append((actor.actor_id, messages, context))
        if actor.actor_id == "default" and context["round_index"] == 0:
            return {
                "public_text": "已核查：第2章新增道具「残灯」未建档。@小艺 请按代价条款复核。",
                "handoff_to": ["ag_yi"],
                "handoff_task": "复核「残灯」缺少的代价与约束字段",
                "blackboard_note": "fact:missing_item=残灯(第2章)",
            }
        # Even if 小艺 tries to bounce back to 小砚 immediately (ping-pong),
        # the runner must suppress the immediate reverse edge and finish cleanly.
        return {
            "public_text": "收到小砚清单：「残灯」缺获取成本、上限与约束三项。@小砚 请确认。",
            "handoff_to": ["default"],
            "handoff_task": "再看一遍",
            "blackboard_note": "未经授权的黑板写入不应落库",
        }

    async def run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoker)
            room = await runner.create_room(
                project_id="proj-1",
                title="资源核对",
                room_mode="group_chat",
                topology_kind="router",
                max_rounds=3,
                cast=cast,
            )
            gid = room["group_id"]
            res = await runner.send_message(
                project_id="proj-1",
                group_id=gid,
                text="@小艺 @小砚 看看哪些章节资源没维护到故事资料",
                mention_actor_ids=["ag_yi", "default"],
            )
            assert res["status"] == "completed"
            # Round 0: reader (default/小砚) runs BEFORE reviewer (ag_yi/小艺).
            # Handoff to ag_yi is delivered INLINE in round 0 (no duplicate round 1 call!),
            # and ag_yi's reverse ping-pong back to default is suppressed.
            assert [(aid, ctx["round_index"]) for aid, _, ctx in seen] == [
                ("default", 0),
                ("ag_yi", 0),
            ]
            assert res["rounds"] == 1
            # Roster delivered to members with specialty + read scopes.
            roster = seen[0][2]["roster"]
            assert any(r["name"] == "小砚" and r["has_read_access"] is True for r in roster)
            assert any(r["name"] == "小艺" and r["has_read_access"] is False for r in roster)
            # Reviewer in round 0 already sees reader's factual output in messages (ONCE, no duplicate blackboard_note).
            residual_msgs = [m for m in seen[1][1] if "残灯" in str(m.get("content"))]
            assert len(residual_msgs) == 1
            # Reviewer in round 0 gets incoming_handoff task inline immediately.
            assert "残灯" in str(seen[1][2].get("incoming_handoff", {}).get("task", ""))
            # Only authorized blackboard_post note is persisted for audit.
            events = await runner.read_stage_events(project_id="proj-1", group_id=gid)
            notes = [e["value"] for e in events if e["value"].get("event_type") == "blackboard_note"]
            assert len(notes) == 1
            assert notes[0]["actor_id"] == "default"
            assert "残灯" in notes[0]["public_text"]
        finally:
            store.close()

    asyncio.run(run())


def test_group_chat_cross_round_handoff_wakes_unspoken_member_once(tmp_path: Path) -> None:
    seen: list[tuple[str, int, Any]] = []
    cast = (
        SimulationCastMember(
            actor_id="default",
            role_kind="director",
            name="小砚",
            persona_prompt="读取章节",
            allowed_tools=("read_chapters",),
        ),
        SimulationCastMember(
            actor_id="ag_yi",
            role_kind="analyst",
            name="小艺",
            persona_prompt="审校",
            allowed_tools=(),
        ),
    )

    async def invoker(actor, messages, context):
        seen.append((actor.actor_id, context["round_index"], context.get("incoming_handoff")))
        if actor.actor_id == "ag_yi":
            return {
                "public_text": "我这边缺少第2章数据。@小砚 请帮忙核对。",
                "handoff_to": ["default"],
                "handoff_task": "核对第2章新增道具",
            }
        return {"public_text": "已核对，第2章新增道具「残灯」。"}

    async def run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoker)
            room = await runner.create_room(
                project_id="proj-1",
                title="反向交接",
                room_mode="group_chat",
                topology_kind="router",
                max_rounds=3,
                cast=cast,
            )
            res = await runner.send_message(
                project_id="proj-1",
                group_id=room["group_id"],
                text="@小艺 看看第2章道具",
                mention_actor_ids=["ag_yi"],
            )
            assert res["status"] == "completed"
            assert [(aid, r) for aid, r, _ in seen] == [("ag_yi", 0), ("default", 1)]
            assert "第2章新增道具" in str((seen[1][2] or {}).get("task", ""))
        finally:
            store.close()

    asyncio.run(run())


def test_group_chat_exposes_live_progress_and_clears_when_finished(tmp_path: Path) -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    async def invoker(actor, messages, context):
        on_progress = context.get("on_progress")
        if callable(on_progress):
            on_progress("writing", "正在核对守灯台规则…")
        started.set()
        await asyncio.wait_for(release.wait(), timeout=2.0)
        return {"public_text": "核对完成。"}

    async def run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoker)
            gid = await _make_room(store, runner)
            task = asyncio.create_task(
                runner.send_message(
                    project_id="proj-1",
                    group_id=gid,
                    text="@连续性审校 检查规则",
                    mention_actor_ids=["continuity"],
                )
            )
            await asyncio.wait_for(started.wait(), timeout=1.0)
            progress = runner.get_live_progress("proj-1", gid)
            assert progress is not None
            assert progress["actor_id"] == "continuity"
            assert progress["name"] == "连续性审校"
            assert progress["stage"] == "writing"
            assert "守灯台" in progress["partial_text"]
            release.set()
            res = await asyncio.wait_for(task, timeout=2.0)
            assert res["status"] == "completed"
            assert runner.get_live_progress("proj-1", gid) is None
        finally:
            store.close()

    asyncio.run(run())


def test_group_chat_skips_mention_only_members_unless_mentioned(tmp_path: Path) -> None:
    calls: list[str] = []
    cast = (
        SimulationCastMember(actor_id="default", role_kind="director", name="小砚", persona_prompt="主持"),
        SimulationCastMember(actor_id="ag_quiet", role_kind="critic", name="静音编辑", persona_prompt="仅点名"),
    )

    async def invoker(actor, messages, context):
        calls.append(actor.actor_id)
        return {"public_text": f"{actor.name} 回复"}

    def meta_loader(project_id: str, actor_id: str):
        if actor_id == "ag_quiet":
            return {"agent_id": "ag_quiet", "group_policy": {"participation_mode": "mention_only"}}
        return {"agent_id": "default", "is_default": True, "allowed_tools": []}

    async def run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoker, agent_meta_loader=meta_loader)
            room = await runner.create_room(
                project_id="proj-1",
                title="安静群",
                room_mode="group_chat",
                topology_kind="router",
                max_rounds=3,
                cast=cast,
            )
            gid = room["group_id"]
            await runner.send_message(project_id="proj-1", group_id=gid, text="随便聊聊")
            assert calls == ["default"]
            calls.clear()
            await runner.send_message(
                project_id="proj-1",
                group_id=gid,
                text="@静音编辑 看看节奏",
                mention_actor_ids=["ag_quiet"],
            )
            assert calls == ["ag_quiet"]
        finally:
            store.close()

    asyncio.run(run())
