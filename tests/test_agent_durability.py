"""Durable Agent v2 attempt, interaction, and workspace safety contracts."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import sys
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from backend.agent_runtime.history import bounded_core_history  # noqa: E402
from backend.agent_core.types import AssistantMessage, StopReason, TextContent  # noqa: E402
from backend.agent_service import (  # noqa: E402
    AgentService,
    AgentContextPreviewConflict,
    _artifact_spec,
    _incomplete_artifact_spec,
)
from backend.agent_capability_status import stable_capability_request_id  # noqa: E402
from backend.agent_store import AgentConflict, AgentExpired, AgentStore  # noqa: E402
from backend.execution_admission import AdmissionError  # noqa: E402
from backend.agent_tool_outcomes import ToolRejected  # noqa: E402
from backend.document_service import DocumentService  # noqa: E402
from backend.agent_tools import (  # noqa: E402
    AgentToolContext,
    AgentToolRegistry,
    ToolDefinition,
    _freeze_approval_baseline,
    _tool_args_hash,
    build_story_tool_registry,
)
from backend.ai import ProviderUnavailable, update_model_settings  # noqa: E402
from backend.story_backup import create_story_backup, restore_story_backup  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from core_script import core_script  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


def _context(tmp_path: Path, *, turn_id: str = "turn-1", attempt_id: str = "attempt-1") -> AgentToolContext:
    root = tmp_path / "workspace"
    root.mkdir(exist_ok=True)
    return AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id=turn_id,
        run_id="run-1",
        attempt_id=attempt_id,
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=root,
        workspace_root=root,
    )


def test_queued_attempt_is_claimed_after_service_restart(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    first = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="重启后回答"),
        registry_factory=lambda: AgentToolRegistry(),
    )
    session = first.create_session("alpha")
    queued = first._store("alpha").create_turn(
        session["id"], request_id="restart-queued", prompt="继续", provider="fake",
        context={"context_version": 2, "knowledge_mode": "author", "work_scope": "project"},
    )

    second = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="重启后回答"),
        registry_factory=lambda: AgentToolRegistry(),
    )

    async def exercise():
        # The first post-restart read is the supervisor wake-up point.
        second.timeline("alpha", session["id"])
        for _ in range(200):
            turn = second.timeline("alpha", session["id"])["turns"][0]
            if turn["status"] == "succeeded":
                return turn
            await asyncio.sleep(0.01)
        raise AssertionError("queued attempt was not claimed after restart")

    result = _run(exercise())
    assert result["id"] == queued["id"]
    assert result["assistant_text"] == "重启后回答"
    attempts = second._store("alpha").list_attempts(queued["id"])
    assert [attempt["status"] for attempt in attempts] == ["succeeded"]


class _MutationArgs(BaseModel):
    value: str = "approved"


def _approval_registry(calls: list[str]) -> AgentToolRegistry:
    def fingerprint(values: list[str]) -> str:
        return hashlib.sha256(json.dumps(values).encode("utf-8")).hexdigest()

    def preview(_context, args: _MutationArgs):
        return {
            "operation": "mutate_story", "target": "fixture.calls",
            "before_hash": fingerprint(calls), "after_hash": fingerprint([*calls, args.value]),
        }

    async def mutate(_context, args: _MutationArgs):
        calls.append(args.value)
        return {"applied": True, "value": args.value, "after_hash": fingerprint(calls)}

    return AgentToolRegistry(
        [
            ToolDefinition(
                name="mutate_story",
                description="Make one reviewable test mutation.",
                args_model=_MutationArgs,
                category="test.mutate",
                access="mutate",
                requires_approval=True,
                side_effects=("canon_write",),
                preview=preview,
                handler=mutate,
            )
        ]
    )


def test_approval_decision_and_deferred_results_survive_restart(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    calls: list[str] = []
    factory = lambda: _approval_registry(calls)
    first = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(call_tools=["mutate_story"], output_text="已完成"),
        registry_factory=factory,
    )
    session = first.create_session("alpha", authorization_mode="ask")
    historic_message = {"role": "user", "content": "界" * 500_100}
    store = first._store("alpha")
    store.update_session_history(session["id"], [historic_message])
    # Recreate a pre-transcript session: legacy history exists before the
    # one-time archive migration, so the first submitted turn must archive it.
    with store._connect() as connection:  # noqa: SLF001
        connection.execute(
            "UPDATE agent_v2_sessions SET transcript_legacy_migrated = 0 WHERE id = ? AND project_id = ?",
            (session["id"], store.project_id),
        )

    async def submit():
        submission = await first.submit_message(
            "alpha", session["id"], request_id="approval-restart", content="请执行"
        )
        for _ in range(200):
            turn = first.timeline("alpha", session["id"])["turns"][0]
            if turn["status"] == "waiting_user":
                return submission, turn
            await asyncio.sleep(0.01)
        raise AssertionError("approval was not persisted")

    submission, waiting = _run(submit())
    item = waiting["pending_interaction"]["items"][0]
    assert not calls, "批准前不能发生写入"

    second = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(call_tools=["mutate_story"], output_text="已完成"),
        registry_factory=factory,
    )
    persisted = second.timeline("alpha", session["id"])["turns"][0]
    assert persisted["pending_interaction"]["items"][0]["tool_call_id"] == item["tool_call_id"]
    restored_checkpoint = second._store("alpha").load_checkpoint_record(submission.turn["id"])
    assert restored_checkpoint is not None
    transcript_ref = restored_checkpoint["payload"]["transcript_ref"]
    assert transcript_ref["snapshot_message_count"] > transcript_ref["message_count"]
    assert len(transcript_ref["message_indexes"]) == len(restored_checkpoint["payload"]["messages"])
    assert any(
        message.get("role") == "user"
        and message.get("content") == historic_message["content"]
        for message in restored_checkpoint["payload"]["messages"]
    )
    interaction = second._store("alpha").get_interaction(item["interaction_id"])
    assert restored_checkpoint["payload"]["pending_interactions"][0]["args_hash"] == interaction["args_hash"]

    async def resume():
        resumed = await second.resolve_interaction(
            "alpha",
            session["id"],
            submission.turn["id"],
            approved=True,
            interaction_id=item["interaction_id"],
            version=item["version"],
        )
        for _ in range(200):
            current = second.timeline("alpha", session["id"])["turns"][0]
            if current["status"] == "succeeded":
                return resumed, current
            await asyncio.sleep(0.01)
        raise AssertionError("approval resume was not recovered")

    resumed, current = _run(resume())
    assert resumed["status"] == "queued"
    assert current["assistant_text"] == "已完成"
    assert calls == ["approved"], "跨重启批准只能执行一次写操作"
    attempts = second._store("alpha").list_attempts(submission.turn["id"])
    assert [attempt["trigger"] for attempt in attempts] == ["submit", "approval_resume"]
    assert attempts[-1]["deferred_results"]


def test_duplicate_and_conflicting_approval_decisions_use_cas(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="approval-cas", prompt="审批")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        pending={
            "kind": "approval",
            "items": [{"tool_call_id": "call-1", "tool_name": "write_file", "args": {"path": "a"}, "preview": {}}],
        },
        result_history=[],
    )
    item = waiting["pending_interaction"]["items"][0]
    first = store.resolve_interaction(
        turn_id=turn["id"],
        interaction_id=item["interaction_id"],
        version=item["version"],
        decision={"approved": True},
    )
    duplicate = store.resolve_interaction(
        turn_id=turn["id"],
        interaction_id=item["interaction_id"],
        version=item["version"],
        decision={"approved": True},
    )
    assert first["resume_attempt"]["trigger"] == "approval_resume"
    assert duplicate["idempotent"] is True
    with pytest.raises(AgentConflict):
        store.resolve_interaction(
            turn_id=turn["id"],
            interaction_id=item["interaction_id"],
            decision={"approved": False},
        )


def _deferred_author_action(tmp_path, *, kind="approval", deadline=None):
    story = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _pid: story, lambda _pid: tmp_path)
    service._schedule_turn = lambda *_args, **_kwargs: None
    store = service._store("alpha")
    session_id = store.create_session()["id"]
    turn = store.create_turn(session_id, request_id="act", prompt="继续")
    assert store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        pending={
            "kind": kind,
            "items": [{"tool_call_id": "current", "tool_name": "write_file" if kind == "approval" else "wait"}],
        },
        result_history=[],
        checkpoint=None if deadline is None else {
            "schema_version": 1, "engine_id": "core", "outcome_status": "suspended",
            "payload": {"deadline_at": deadline.timestamp()},
        },
    )
    return service, store, session_id, turn["id"], waiting["pending_interaction"]["items"][0]


@pytest.mark.parametrize("kind", ["approval", "question"])
def test_author_interaction_cannot_outlive_the_original_run(tmp_path, monkeypatch, kind):
    deadline = datetime.now(timezone.utc) + timedelta(seconds=75)
    _, store, _, turn_id, item = _deferred_author_action(tmp_path, kind=kind, deadline=deadline)
    expected = deadline.isoformat(timespec="microseconds")
    assert store.get_turn(turn_id)["pending_interaction"]["expires_at"] == expected
    assert item["expires_at"] == expected
    assert store.get_interaction(item["interaction_id"])["expires_at"] == expected
    monkeypatch.setattr(store, "_store_now", lambda: expected)
    with pytest.raises(AgentExpired):
        store.resolve_interaction(
            turn_id=turn_id,
            interaction_id=item["interaction_id"],
            decision={"approved": True} if kind == "approval" else {"answer": "继续"},
        )
    assert store.get_turn(turn_id)["status"] == "expired"
    assert len(store.list_attempts(turn_id)) == 1


def test_long_run_does_not_extend_author_ttl_or_expire_server_owned_child_wait(tmp_path):
    deadline = datetime.now(timezone.utc) + timedelta(hours=2)
    _, _, _, _, approval = _deferred_author_action(tmp_path / "author", deadline=deadline)
    left = datetime.fromisoformat(approval["expires_at"]) - datetime.now(timezone.utc)
    assert 1700 < left.total_seconds() <= 1800
    _, _, _, _, child = _deferred_author_action(tmp_path / "child", kind="child_wait", deadline=deadline)
    assert child["expires_at"] is None


@pytest.mark.parametrize("with_id", [False, True])
def test_wrong_tool_call_cannot_approve_the_only_pending_item(tmp_path, with_id):
    service, store, session_id, turn_id, item = _deferred_author_action(tmp_path)
    with pytest.raises((ValueError, KeyError)):
        _run(service.resolve_interaction(
            "alpha", session_id, turn_id, approved=True, version=item["version"],
            interaction_id=item["interaction_id"] if with_id else None, tool_call_id="previous",
        ))
    assert store.get_interaction(item["interaction_id"])["status"] == "pending"
    assert store.get_turn(turn_id)["status"] == "waiting_user"
    assert len(store.list_attempts(turn_id)) == 1


def test_store_requires_both_interaction_identifiers_to_match(tmp_path):
    _, store, _, turn_id, item = _deferred_author_action(tmp_path)
    with pytest.raises(KeyError):
        store.resolve_interaction(
            turn_id=turn_id, interaction_id=item["interaction_id"], tool_call_id="another-call",
            decision={"approved": True},
        )
    assert store.get_interaction(item["interaction_id"])["status"] == "pending"


def test_author_answer_cannot_settle_a_server_owned_child_wait(tmp_path):
    service, store, session_id, turn_id, item = _deferred_author_action(tmp_path, kind="child_wait")
    with pytest.raises(ValueError):
        _run(service.resolve_interaction(
            "alpha", session_id, turn_id, interaction_id=item["interaction_id"], answer="已完成",
        ))
    assert store.get_interaction(item["interaction_id"])["status"] == "pending"
    assert len(store.list_attempts(turn_id)) == 1


@pytest.mark.parametrize("wrong", ["session", "call"])
def test_approval_replay_must_match_the_original_turn_and_call(tmp_path, wrong):
    service, store, session_id, turn_id, item = _deferred_author_action(tmp_path)
    decision = dict(interaction_id=item["interaction_id"], tool_call_id="current", approved=True)
    _run(service.resolve_interaction("alpha", session_id, turn_id, **decision))
    replay = _run(service.resolve_interaction("alpha", session_id, turn_id, **decision))
    assert replay["status"] == "queued" and len(store.list_attempts(turn_id)) == 2
    if wrong == "session":
        session_id = store.create_session()["id"]
        turn_id = store.create_turn(session_id, request_id="other", prompt="另一条")["id"]
    else:
        decision["tool_call_id"] = "other"
    with pytest.raises((KeyError, ValueError)):
        _run(service.resolve_interaction("alpha", session_id, turn_id, **decision))


def test_sequential_deferred_interactions_create_a_fresh_resume_attempt(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="sequential-interactions", prompt="继续执行")
    first_attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert first_attempt is not None
    first_waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=first_attempt["id"],
        pending={
            "kind": "question",
            "items": [{"tool_call_id": "question-1", "tool_name": "ask_user_question", "args": {}}],
        },
        result_history=[],
    )
    first_item = first_waiting["pending_interaction"]["items"][0]
    first_resumed = store.resolve_interaction(
        turn_id=turn["id"],
        interaction_id=first_item["interaction_id"],
        version=first_item["version"],
        decision={"answer": "继续"},
    )
    assert first_resumed["resume_attempt"]["trigger"] == "approval_resume"

    second_attempt = store.claim_attempt(first_resumed["resume_attempt"]["id"], worker_id="worker")
    assert second_attempt is not None
    second_waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=second_attempt["id"],
        pending={
            "kind": "approval",
            "items": [{"tool_call_id": "approval-2", "tool_name": "write_file", "args": {}}],
        },
        result_history=[],
    )
    second_item = second_waiting["pending_interaction"]["items"][0]
    second_resumed = store.resolve_interaction(
        turn_id=turn["id"],
        interaction_id=second_item["interaction_id"],
        version=second_item["version"],
        decision={"approved": True},
    )

    assert second_resumed["idempotent"] is False
    assert second_resumed["resume_attempt"]["id"] != first_resumed["resume_attempt"]["id"]
    assert second_resumed["resume_attempt"]["deferred_results"] == {"approval-2": {"approved": True}}
    assert [attempt["trigger"] for attempt in store.list_attempts(turn["id"])] == [
        "submit",
        "approval_resume",
        "approval_resume",
    ]


def test_resolved_interaction_without_resume_is_recovered_and_scheduled(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="已恢复继续"),
        registry_factory=lambda: AgentToolRegistry(),
    )
    session = service.create_session("alpha")
    store = service._store("alpha")
    turn = store.create_turn(session["id"], request_id="recover-resolved", prompt="继续", provider="fake")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=claimed["id"],
        pending={
            "kind": "approval",
            "items": [{"tool_call_id": "approval-recover", "tool_name": "write_file", "args": {}}],
        },
        result_history=[],
    )
    item = waiting["pending_interaction"]["items"][0]

    # Reproduce the old bug's durable state: the CAS decision was stored, but
    # the turn was left waiting and no resume attempt was linked.
    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_interactions SET status = 'resolved', decision_json = ?, version = version + 1, resolved_at = ? WHERE id = ?",
            (json.dumps({"approved": True, "reason": ""}, separators=(",", ":")), "2026-01-01T00:00:00+00:00", item["interaction_id"]),
        )

    scheduled: list[dict[str, object]] = []

    def capture_schedule(*_args, **kwargs):
        scheduled.append(kwargs)

    service._schedule_turn = capture_schedule  # type: ignore[method-assign]

    async def recover():
        resumed = await service.resolve_interaction(
            "alpha",
            session["id"],
            turn["id"],
            approved=True,
            interaction_id=item["interaction_id"],
            version=item["version"],
        )
        return resumed, service.timeline("alpha", session["id"])["turns"][0]

    resumed, current = _run(recover())
    assert resumed["status"] == "queued"
    assert current["status"] == "queued"
    assert scheduled and scheduled[0]["attempt_id"] == store.get_turn(turn["id"])["current_attempt_id"]


def test_retry_preserves_only_the_latest_deferred_batch(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="retry-deferred", prompt="重试")
    first_attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert first_attempt is not None
    first_waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=first_attempt["id"],
        pending={
            "kind": "question",
            "items": [{"tool_call_id": "question-retry", "tool_name": "ask_user_question", "args": {}}],
        },
        result_history=[],
    )
    first_item = first_waiting["pending_interaction"]["items"][0]
    first_resumed = store.resolve_interaction(
        turn_id=turn["id"],
        interaction_id=first_item["interaction_id"],
        version=first_item["version"],
        decision={"answer": "继续"},
    )
    second_attempt = store.claim_attempt(first_resumed["resume_attempt"]["id"], worker_id="worker")
    assert second_attempt is not None
    second_waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=second_attempt["id"],
        pending={
            "kind": "approval",
            "items": [{"tool_call_id": "approval-retry", "tool_name": "write_file", "args": {}}],
        },
        result_history=[],
    )
    second_item = second_waiting["pending_interaction"]["items"][0]
    second_resumed = store.resolve_interaction(
        turn_id=turn["id"],
        interaction_id=second_item["interaction_id"],
        version=second_item["version"],
        decision={"approved": True},
    )
    retry_source = store.claim_attempt(second_resumed["resume_attempt"]["id"], worker_id="worker")
    assert retry_source is not None
    store.finalize_terminal(
        attempt_id=retry_source["id"],
        status="failed",
        error_code="provider_failed",
        error_message="测试失败",
        worker_id="worker",
        lease_token=retry_source["lease_token"],
    )

    retry = store.create_retry_attempt(turn["id"])

    assert retry["deferred_results"] == {"approval-retry": {"approved": True}}


def test_retry_uses_the_session_authorization_mode_for_the_new_attempt(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session(authorization_mode="ask")
    turn = store.create_turn(
        session["id"],
        request_id="retry-authorization",
        prompt="用当前授权重试",
        config={"authorization_mode": "ask", "provider": "offline"},
    )
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    store.finalize_terminal(
        attempt_id=claimed["id"],
        status="failed",
        error_code="provider_failed",
        error_message="测试失败",
        worker_id="worker",
        lease_token=claimed["lease_token"],
    )
    store.update_session_authorization_mode(session["id"], "full")

    retry = store.create_retry_attempt(turn["id"])

    assert retry["config"]["authorization_mode"] == "full"


def test_regular_retry_discards_the_prior_attempt_exposure_manifest(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)
    service._schedule_turn = lambda *_args, **_kwargs: None
    session = service.create_session("alpha")
    store = service._store("alpha")
    turn = store.create_turn(session["id"], request_id="retry-routing", prompt="read again")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    store.finalize_terminal(
        attempt_id=attempt["id"],
        status="failed",
        error_code="provider_failed",
        error_message="temporary",
        worker_id="worker",
        lease_token=attempt["lease_token"],
    )
    store.update_turn(
        turn["id"],
        context={
            "visible_setting": "preserved",
            "_agent_tool_exposure_manifest": {"routing_trace": {"attempt_id": attempt["id"]}},
        },
    )

    _run(service.retry("alpha", session["id"], turn["id"]))

    retried = store.get_turn(turn["id"])
    assert retried["context"]["visible_setting"] == "preserved"
    assert "_agent_tool_exposure_manifest" not in retried["context"]


def test_retry_preserves_per_attempt_usage_and_aggregate_ignores_duplicate_events(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="usage-retry", prompt="重试用量")
    first = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert first is not None
    first_usage = {
        "requests": 1, "tool_calls": 2, "input_tokens": 11, "max_input_tokens": None, "output_tokens": 4,
        "cache_read_tokens": None, "total_tokens": 15, "cost": None, "price_version": None, "duration_ms": 23,
    }
    store.finalize_terminal(
        attempt_id=first["id"], status="failed", error_code="provider_failed",
        error_message="合成失败", usage=first_usage, worker_id="worker", lease_token=first["lease_token"],
    )

    retry = store.create_retry_attempt(turn["id"])

    assert retry["retry_of_attempt_id"] == first["id"]
    assert store.get_attempt(first["id"])["usage"] == first_usage
    second = store.claim_attempt(retry["id"], worker_id="worker")
    assert second is not None
    second_usage = {
        "requests": 1, "tool_calls": 0, "input_tokens": 7, "max_input_tokens": None, "output_tokens": 3,
        "cache_read_tokens": None, "total_tokens": 10, "cost": None, "price_version": None, "duration_ms": 19,
    }
    store.finalize_success(
        attempt_id=second["id"], assistant_text="完成", result_history=[], usage=second_usage,
        worker_id="worker", lease_token=second["lease_token"],
    )
    for duplicate in range(2):
        store.append_event(
            session["id"], turn_id=turn["id"], run_id=second["run_id"], attempt_id=second["id"],
            event_type="run_usage", status="reported", payload=second_usage,
        )

    attempts = store.list_attempts(turn["id"])
    assert [attempt["usage"] for attempt in attempts] == [first_usage, second_usage]
    assert store.aggregate_usage_for_turn(turn["id"]) == {
        "state": "partial", "attempts": 2, "reported_attempts": 2,
        "requests": 2, "tool_calls": 2, "input_tokens": 18, "cache_read_tokens": None, "output_tokens": 7,
        "total_tokens": 25, "cost": None, "price_version": None,
    }


def test_a_fresh_approval_is_not_poisoned_by_an_expired_row_of_an_earlier_attempt(tmp_path):
    """上一 attempt 留下的过期行，不许把**这一 attempt** 的合法批准一起否掉。

    屏幕上的那条路（专项进度 §46 缺陷 ①）：卡片挂到过期 → 作者点重试 → 系统重新弹出**一张新鲜的卡**
    → 作者按「批准」拿到 410。批准确实落库了（那一行变成 resolved），可批次收尾时按
    「这一回合里有没有 expired 行」判死 —— 那行 expired 属于**已经被取代的上一个 attempt**，
    于是刚做出的决定被扔掉、恢复 attempt 也没建，作者面对一张按不动的卡。
    """
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session(authorization_mode="ask")
    turn = store.create_turn(session["id"], request_id="expired-then-fresh", prompt="记一条记忆")
    first = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert first is not None
    store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=first["id"],
        pending={"kind": "approval", "items": [{"tool_call_id": "call_a", "tool_name": "propose_agent_memory", "args": {}}]},
        result_history=[],
    )
    with store._connect() as connection:  # noqa: SLF001 - 夹具里拨那颗一次性时钟
        connection.execute(
            "UPDATE agent_v2_interactions SET expires_at = '2020-01-01T00:00:00+00:00' WHERE status = 'pending'"
        )
    assert len(store.expire_due_interactions()) == 1
    assert store.get_turn(turn["id"])["status"] == "expired"

    retry_attempt = store.create_retry_attempt(turn["id"])
    second = store.claim_attempt(retry_attempt["id"], worker_id="worker")
    assert second is not None
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=second["id"],
        pending={"kind": "approval", "items": [{"tool_call_id": "call_b", "tool_name": "propose_agent_memory", "args": {}}]},
        result_history=[],
    )
    fresh = waiting["pending_interaction"]["items"][0]
    assert fresh["tool_call_id"] == "call_b"

    resolved = store.resolve_interaction(
        turn_id=turn["id"],
        interaction_id=fresh["interaction_id"],
        version=fresh["version"],
        decision={"approved": True, "reason": ""},
    )

    assert resolved["resume_attempt"] is not None, "作者在这一次 attempt 上做的决定被上一个 attempt 的过期行否掉了"
    assert {row["tool_call_id"]: row["status"] for row in store.list_interactions(turn["id"])} == {
        "call_a": "expired",
        "call_b": "resolved",
    }
    # 恢复那一跑必须把已经批准的一笔执行掉，而不是再去问一次作者。
    assert [row["tool_call_id"] for row in store.list_interactions(turn["id"]) if row["status"] == "pending"] == []


def test_retry_does_not_replay_an_unanswered_approval_as_an_answer(tmp_path):
    """作者没回答过的那一笔，不许以「已回答」的形状进入重试那一跑。

    挂起时写进历史的占位（`等待作者回答后继续。`）是给批准续跑当锚点用的；可这张卡如果
    根本没被回答就过期了，占位还留在历史里，重试那一跑就会认为那一笔已经有结果 ——
    于是不问作者、也不执行任何东西，直接把回合报成成功（专项进度 §46 缺陷 ②）。
    历史里那句占位于是变成一条假记录：它说「等作者回答后继续」，而作者永远不会回答。
    """
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session(authorization_mode="ask")
    placeholder = {
        "role": "toolResult",
        "tool_call_id": "call_a",
        "tool_name": "propose_agent_memory",
        "content": [{"type": "text", "text": "等待作者回答后继续。"}],
        "is_error": False,
    }
    turn = store.create_turn(session["id"], request_id="unanswered-replay", prompt="记一条记忆")
    first = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert first is not None
    store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=first["id"],
        pending={"kind": "approval", "items": [{"tool_call_id": "call_a", "tool_name": "propose_agent_memory", "args": {}}]},
        result_history=[],
    )
    with store._connect() as connection:  # noqa: SLF001
        connection.execute(
            "UPDATE agent_v2_turns SET message_history_json = ? WHERE id = ? AND project_id = ?",
            (json.dumps([placeholder], ensure_ascii=False), turn["id"], store.project_id),
        )
        connection.execute(
            "UPDATE agent_v2_interactions SET expires_at = '2020-01-01T00:00:00+00:00' WHERE status = 'pending'"
        )
    assert len(store.expire_due_interactions()) == 1

    retry_attempt = store.create_retry_attempt(turn["id"])

    carried = json.dumps(retry_attempt["base_history"], ensure_ascii=False)
    assert "等待作者回答后继续。" not in carried, "重试那一跑的历史里，作者没给过的回答被当成已回答带过去了"
    answers = [item for item in retry_attempt["base_history"] if item.get("tool_call_id") == "call_a"]
    assert answers, "未答复的那一笔不许直接从历史里消失（模型会以为工具调用永远不会回来）"
    assert "没有执行" in json.dumps(answers, ensure_ascii=False), answers
    # 与之对照：作者**已经**回答过的那一笔，续跑历史原样带着，不受这条改写影响。


def test_retry_keeps_a_real_author_decision_in_the_replayed_history(tmp_path):
    """改写只针对没答复的那一笔；作者真批准过的，历史得原样带着那句话。"""
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session(authorization_mode="ask")
    turn = store.create_turn(session["id"], request_id="answered-replay", prompt="记一条记忆")
    first = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert first is not None
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=first["id"],
        pending={"kind": "approval", "items": [{"tool_call_id": "call_keep", "tool_name": "propose_agent_memory", "args": {}}]},
        result_history=[],
    )
    item = waiting["pending_interaction"]["items"][0]
    resolved = store.resolve_interaction(
        turn_id=turn["id"],
        interaction_id=item["interaction_id"],
        version=item["version"],
        decision={"approved": True, "reason": ""},
    )
    resumed = store.claim_attempt(resolved["resume_attempt"]["id"], worker_id="worker")
    assert resumed is not None
    store.finalize_terminal(
        attempt_id=resumed["id"],
        status="failed",
        error_code="provider_failed",
        error_message="测试失败",
        worker_id="worker",
        lease_token=resumed["lease_token"],
    )
    with store._connect() as connection:  # noqa: SLF001
        connection.execute(
            "UPDATE agent_v2_turns SET message_history_json = ? WHERE id = ? AND project_id = ?",
            (
                json.dumps(
                    [{
                        "role": "toolResult",
                        "tool_call_id": "call_keep",
                        "content": [{"type": "text", "text": "已记入候选"}],
                        "is_error": False,
                    }],
                    ensure_ascii=False,
                ),
                turn["id"],
                store.project_id,
            ),
        )

    retry_attempt = store.create_retry_attempt(turn["id"])

    assert json.dumps(retry_attempt["base_history"], ensure_ascii=False).count("已记入候选") == 1


def test_a_fresh_approval_is_not_poisoned_by_a_canceled_row_of_an_earlier_attempt(tmp_path):
    """§47 只实测了 `expired` 那一支；`canceled` 走的是同一条批次账，也得各钉一次。

    序列全是作者动作：卡片挂着 → 按「取消」（这一批 pending 行成批变 `canceled`、回合进 canceled）
    → 按「重试」→ 系统重新要一次批准 → 按「批准」。修之前那一按拿到的是
    「agent interaction batch cannot resume after a canceled or stale item」——
    被否掉的又是上一个 attempt 的尸体，不是这一批的欠账。
    """
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session(authorization_mode="ask")
    turn = store.create_turn(session["id"], request_id="cancel-then-fresh", prompt="记一条记忆")
    first = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert first is not None
    store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=first["id"],
        pending={"kind": "approval", "items": [{"tool_call_id": "call_a", "tool_name": "propose_agent_memory", "args": {}}]},
        result_history=[],
    )
    store.cancel_attempt(first["id"], reason="作者取消")
    assert {row["tool_call_id"]: row["status"] for row in store.list_interactions(turn["id"])} == {"call_a": "canceled"}
    assert store.get_turn(turn["id"])["status"] == "canceled"

    retry_attempt = store.create_retry_attempt(turn["id"])
    second = store.claim_attempt(retry_attempt["id"], worker_id="worker")
    assert second is not None
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=second["id"],
        pending={"kind": "approval", "items": [{"tool_call_id": "call_b", "tool_name": "propose_agent_memory", "args": {}}]},
        result_history=[],
    )
    fresh = waiting["pending_interaction"]["items"][0]

    resolved = store.resolve_interaction(
        turn_id=turn["id"],
        interaction_id=fresh["interaction_id"],
        version=fresh["version"],
        decision={"approved": True, "reason": ""},
    )

    assert resolved["resume_attempt"] is not None, "上一 attempt 的取消行把这一 attempt 的批准挡掉了"
    assert store.get_turn(turn["id"])["status"] == "queued"


def test_a_fresh_approval_is_not_poisoned_by_a_stale_row_of_an_earlier_attempt(tmp_path):
    """`stale` 那一支同理：预览过期是**那一次**批准的欠账，不是新的一次批准的欠账。

    走的也是产品路径：作者批准 → 恢复那一跑发现目标文稿变了（`approval_stale`）→ 回合失败
    → 作者重试 → 系统带着新的预览再要一次批准 → 这一按必须算数。
    """
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session(authorization_mode="ask")
    turn = store.create_turn(session["id"], request_id="stale-then-fresh", prompt="记一条记忆")
    first = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert first is not None
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=first["id"],
        pending={"kind": "approval", "items": [{"tool_call_id": "call_a", "tool_name": "propose_agent_memory", "args": {}}]},
        result_history=[],
    )
    item = waiting["pending_interaction"]["items"][0]
    approved = store.resolve_interaction(
        turn_id=turn["id"],
        interaction_id=item["interaction_id"],
        version=item["version"],
        decision={"approved": True, "reason": ""},
    )
    resume = store.claim_attempt(approved["resume_attempt"]["id"], worker_id="worker")
    assert resume is not None
    store.mark_interaction_stale(turn_id=turn["id"], tool_call_id="call_a")
    store.finalize_terminal(
        attempt_id=resume["id"],
        status="failed",
        error_code="approval_stale",
        error_message="审批预览已过期，目标内容发生变化，请重新审批。",
        worker_id="worker",
        lease_token=resume["lease_token"],
    )
    assert {row["tool_call_id"]: row["status"] for row in store.list_interactions(turn["id"])} == {"call_a": "stale"}

    retry_attempt = store.create_retry_attempt(turn["id"])
    second = store.claim_attempt(retry_attempt["id"], worker_id="worker")
    assert second is not None
    waiting_again = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=second["id"],
        pending={"kind": "approval", "items": [{"tool_call_id": "call_b", "tool_name": "propose_agent_memory", "args": {}}]},
        result_history=[],
    )
    fresh = waiting_again["pending_interaction"]["items"][0]

    resolved = store.resolve_interaction(
        turn_id=turn["id"],
        interaction_id=fresh["interaction_id"],
        version=fresh["version"],
        decision={"approved": True, "reason": ""},
    )

    assert resolved["resume_attempt"] is not None, "上一 attempt 的 stale 行把这一 attempt 的批准挡掉了"
    # 那一支 stale 的旧行原样留着：它是历史事实，不该被新的批次改写。
    assert store.get_interaction(item["interaction_id"])["status"] == "stale"


def test_retry_after_a_changed_provider_configuration_dials_the_current_one(tmp_path):
    """作者把端点修好之后点「重试」，重试那一跑必须拨**修好之后**的地址。

    量的是 `_core_stream_fn` 每次拿到的 `settings`：生产路径上这份 dict 正是
    `ai.resolve_agent_endpoint(story_store, settings)` 的入参，配置漂移那道闸
    （`_refuse_if_provider_config_drifted`）读的就是它。今天重试把失败回合的旧快照
    原样带到新 attempt，于是这道闸每次重试都把自己拒成「配置已变更，请重试」——
    一条重试永远满足不了的指令。
    """
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    story = stores["alpha"]
    update_model_settings(
        story, provider="openai", base_url="https://old.invalid/v1", model="gpt-5-mini", api_key="old-key"
    )
    dialed: list[dict] = []
    run_models: list[str] = []

    def factory(**kwargs):
        settings = dict(kwargs["settings"] or {})
        dialed.append(settings)
        run_models.append(str(kwargs["model"] or ""))
        if len(dialed) == 1:
            raise ProviderUnavailable("模型服务连不上")
        return core_script(output_text="换好端点之后的回答")

    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=factory,
        registry_factory=lambda: AgentToolRegistry(),
    )
    session = service.create_session("alpha")

    async def author_flow():
        submitted = await service.submit_message("alpha", session["id"], request_id="retry-dial", content="再说一遍")
        turn_id = str(submitted.turn["id"])
        current = service.timeline("alpha", session["id"])["turns"][0]
        for _ in range(200):
            current = service.timeline("alpha", session["id"])["turns"][0]
            if current["status"] in {"failed", "canceled", "outcome_unknown"}:
                break
            await asyncio.sleep(0.01)
        assert current["status"] == "failed", current
        assert current["error_code"] == "provider_unavailable", current

        update_model_settings(
            story, provider="openai", base_url="https://new.invalid/v1", model="stub-writer", api_key="new-key"
        )
        await service.retry("alpha", session["id"], turn_id)
        for _ in range(200):
            current = service.timeline("alpha", session["id"])["turns"][0]
            if current["status"] in {"succeeded", "failed", "outcome_unknown"}:
                return current
            await asyncio.sleep(0.01)
        return current

    current = _run(author_flow())
    assert [settings["base_url"] for settings in dialed] == ["https://old.invalid/v1", "https://new.invalid/v1"]
    assert [settings["model"] for settings in dialed] == ["gpt-5-mini", "stub-writer"]
    # 运行参数那一半：`_schedule_turn` 从回合行读 provider/model 递给运行时，
    # 只换 attempt 的 config 会留下「设置按新、运行参数按旧」的分裂。
    assert run_models == ["gpt-5-mini", "stub-writer"]
    assert service._store("alpha").get_turn(current["id"])["model"] == "stub-writer"  # noqa: SLF001
    assert current["status"] == "succeeded", current
    assert current["assistant_text"] == "换好端点之后的回答"


def test_expired_approval_cannot_resume(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="approval-expiry", prompt="审批")
    assert store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        pending={"kind": "approval", "items": [{"tool_call_id": "call-expired", "tool_name": "write_file", "args": {}}]},
        result_history=[],
        expires_in_seconds=1,
    )
    item = waiting["pending_interaction"]["items"][0]
    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_interactions SET expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (item["interaction_id"],),
        )
    with pytest.raises(AgentExpired):
        store.resolve_interaction(
            turn_id=turn["id"],
            interaction_id=item["interaction_id"],
            version=item["version"],
            decision={"approved": True},
        )
    assert store.get_interaction(item["interaction_id"])["status"] == "expired"


def test_terminal_finalize_rolls_back_history_and_events_together(tmp_path, monkeypatch):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="atomic", prompt="原子")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    original = store._append_event_connection

    def fail(*_args, **_kwargs):
        raise RuntimeError("simulated crash")

    monkeypatch.setattr(store, "_append_event_connection", fail)
    with pytest.raises(RuntimeError):
        store.finalize_success(
            attempt_id=claimed["id"],
            assistant_text="不应提交",
            result_history=[],
            worker_id="worker",
            lease_token=claimed["lease_token"],
        )
    assert store.get_turn(turn["id"])["status"] == "running"
    assert store.get_attempt(claimed["id"])["status"] == "running"
    assert store.get_session(session["id"])["message_history"] == []
    assert store.list_events(session["id"]) == []

    monkeypatch.setattr(store, "_append_event_connection", original)
    result = store.finalize_success(
        attempt_id=claimed["id"],
        assistant_text="已提交",
        result_history=[],
        worker_id="worker",
        lease_token=claimed["lease_token"],
    )
    assert result["turn"]["status"] == "succeeded"
    assert [event["type"] for event in store.list_events(session["id"])] == ["run_finished"]


def test_new_turn_after_failed_turn_inherits_sanitized_progress_history(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    t1 = store.create_turn(session["id"], request_id="t1", prompt="开始")
    c1 = store.claim_attempt(t1["current_attempt_id"], worker_id="w1")
    assert c1 is not None
    t1_history = [
        {"role": "user", "content": "开始"},
        {"role": "assistant", "content": [{"type": "text", "text": "好的"}]},
    ]
    store.finalize_success(
        attempt_id=c1["id"],
        assistant_text="好的",
        result_history=t1_history,
        worker_id="w1",
        lease_token=c1["lease_token"],
    )

    # T2 makes progress (creates chapters), pauses on ask_user_question, user answers,
    # and resume attempt fails BEFORE running the model (empty result_history).
    t2 = store.create_turn(session["id"], request_id="t2", prompt="建五章")
    c2 = store.claim_attempt(t2["current_attempt_id"], worker_id="w1")
    assert c2 is not None
    t2_paused_history = [
        *t1_history,
        {"role": "user", "content": "建五章"},
        {"role": "assistant", "content": [{"type": "toolCall", "id": "call-ch", "name": "manage_chapter", "arguments": {}}]},
        {"role": "toolResult", "tool_call_id": "call-ch", "tool_name": "manage_chapter", "content": [{"type": "text", "text": "{\"status\":\"committed\"}"}]},
        {"role": "assistant", "content": [{"type": "toolCall", "id": "call-q", "name": "ask_user_question", "arguments": {"question": "接下来？"}}]},
        {
            "role": "toolResult",
            "tool_call_id": "call-q",
            "tool_name": "ask_user_question",
            "content": [{"type": "text", "text": "等待作者回答后继续。"}],
            "details": {"storyide_suspend": True},
        },
    ]
    store.persist_deferred_interaction(
        turn_id=t2["id"],
        attempt_id=c2["id"],
        pending={"items": [{
            "interaction_id": "int-q",
            "tool_call_id": "call-q",
            "tool_name": "ask_user_question",
            "kind": "question",
            "args": {"question": "接下来？"},
            "args_hash": "hash-q",
        }]},
        result_history=t2_paused_history,
        worker_id="w1",
        lease_token=c2["lease_token"],
    )
    resolved = store.resolve_interaction(
        turn_id=t2["id"],
        interaction_id="int-q",
        version=1,
        decision={"answer": "先补主角陆行止的资料"},
    )
    c2_resume = store.claim_attempt(resolved["resume_attempt"]["id"], worker_id="w1")
    assert c2_resume is not None
    store.finalize_terminal(
        attempt_id=c2_resume["id"],
        status="failed",
        error_code="agent_state_conflict",
        error_message="指令指纹变化",
        worker_id="w1",
        lease_token=c2_resume["lease_token"],
        result_history=[],
    )

    # session.message_history remains at the last succeeded turn (T1).
    assert store.get_session(session["id"])["message_history"] == t1_history

    # A new submit turn ("继续") inherits T2's committed tool result AND the resolved answer!
    t3 = store.create_turn(session["id"], request_id="t3", prompt="继续")
    t3_attempt = store.get_attempt(t3["current_attempt_id"])
    assert t3_attempt is not None
    base = t3_attempt["base_history"]
    assert any(m.get("tool_call_id") == "call-ch" for m in base)
    q_result = next(m for m in base if m.get("tool_call_id") == "call-q")
    assert "先补主角陆行止的资料" in str(q_result["content"])
    assert not (q_result.get("details") or {}).get("storyide_suspend")


def test_failed_turn_strips_orphaned_trailing_user_frame(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    t1 = store.create_turn(session["id"], request_id="t1", prompt="第一轮")
    c1 = store.claim_attempt(t1["current_attempt_id"], worker_id="w1")
    assert c1 is not None
    t1_history = [
        {"role": "user", "content": "第一轮"},
        {"role": "assistant", "content": [{"type": "text", "text": "完成"}]},
    ]
    store.finalize_success(
        attempt_id=c1["id"],
        assistant_text="完成",
        result_history=t1_history,
        worker_id="w1",
        lease_token=c1["lease_token"],
    )

    t2 = store.create_turn(session["id"], request_id="t2", prompt="第二轮失败")
    c2 = store.claim_attempt(t2["current_attempt_id"], worker_id="w1")
    assert c2 is not None
    failed_history = [
        *t1_history,
        {"role": "user", "content": "第二轮失败"},
        {"role": "assistant", "stop_reason": "error", "content": [{"type": "text", "text": "boom"}]},
    ]
    store.finalize_terminal(
        attempt_id=c2["id"],
        status="failed",
        error_code="provider_unavailable",
        error_message="boom",
        worker_id="w1",
        lease_token=c2["lease_token"],
        result_history=failed_history,
    )

    t3 = store.create_turn(session["id"], request_id="t3", prompt="第三轮重试")
    t3_attempt = store.get_attempt(t3["current_attempt_id"])
    assert t3_attempt is not None
    assert t3_attempt["base_history"] == t1_history
    assert t3_attempt["base_history"][-1]["role"] == "assistant"


def test_new_turn_after_outcome_unknown_inherits_durable_runtime_tool_batches(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    claim1, _ = store.begin_submission(
        session["id"],
        request_id="u1",
        request_hash="a" * 64,
        worker_id="w1",
    )
    t1 = store.create_turn(
        session["id"],
        request_id="u1",
        prompt="你好呀，评审下项目整体情况呢",
        submission_id=claim1["submission_id"],
        submission_lease_token=claim1["lease_token"],
    )
    c1 = store.claim_attempt(t1["current_attempt_id"], worker_id="w1")
    assert c1 is not None
    store.append_runtime_tool_batch(
        c1["id"],
        [
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "toolCall",
                        "id": "call-cap-1",
                        "name": "request_tool_capabilities",
                        "arguments": {"groups": ["story.context"]},
                    }
                ],
            },
            {
                "role": "toolResult",
                "tool_call_id": "call-cap-1",
                "tool_name": "request_tool_capabilities",
                "content": [{"type": "text", "text": "{\"granted\":[\"story.context\"]}"}],
            },
        ],
        worker_id="w1",
        lease_token=c1["lease_token"],
    )
    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = '2000-01-01T00:00:00Z' WHERE id = ? AND project_id = ?",
            (c1["id"], "alpha"),
        )
    recovered = store.recover_incomplete_turns(current_worker_id="w1")
    assert len(recovered) == 1
    assert recovered[0]["status"] == "outcome_unknown"

    claim2, _ = store.begin_submission(
        session["id"],
        request_id="u2",
        request_hash="b" * 64,
        worker_id="w1",
    )
    t2 = store.create_turn(
        session["id"],
        request_id="u2",
        prompt="继续",
        submission_id=claim2["submission_id"],
        submission_lease_token=claim2["lease_token"],
    )
    t2_attempt = store.get_attempt(t2["current_attempt_id"])
    assert t2_attempt is not None
    base = t2_attempt["base_history"]
    assert [m.get("role") for m in base] == ["user", "assistant", "toolResult"]
    assert base[0]["content"] == "你好呀，评审下项目整体情况呢"
    assert base[2]["tool_call_id"] == "call-cap-1"


def test_multi_turn_outcome_unknown_preserves_prior_succeeded_and_mid_turn_batches(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    t1 = store.create_turn(session["id"], request_id="m1", prompt="先看第一章")
    c1 = store.claim_attempt(t1["current_attempt_id"], worker_id="w1")
    assert c1 is not None
    t1_history = [
        {"role": "user", "content": "先看第一章"},
        {"role": "assistant", "content": [{"type": "text", "text": "第一章结构清晰。"}]},
    ]
    store.finalize_success(
        attempt_id=c1["id"],
        assistant_text="第一章结构清晰。",
        result_history=t1_history,
        worker_id="w1",
        lease_token=c1["lease_token"],
    )

    claim2, _ = store.begin_submission(
        session["id"], request_id="m2", request_hash="c" * 64, worker_id="w1"
    )
    t2 = store.create_turn(
        session["id"],
        request_id="m2",
        prompt="再评审整体情况",
        submission_id=claim2["submission_id"],
        submission_lease_token=claim2["lease_token"],
    )
    c2 = store.claim_attempt(t2["current_attempt_id"], worker_id="w1")
    assert c2 is not None
    store.append_runtime_tool_batch(
        c2["id"],
        [
            {
                "role": "assistant",
                "content": [{"type": "toolCall", "id": "call-m2", "name": "list_story_diagnostics", "arguments": {}}],
            },
            {
                "role": "toolResult",
                "tool_call_id": "call-m2",
                "tool_name": "list_story_diagnostics",
                "content": [{"type": "text", "text": "{\"diagnostics\":[]}"}],
            },
        ],
        worker_id="w1",
        lease_token=c2["lease_token"],
    )
    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = '2000-01-01T00:00:00Z' WHERE id = ? AND project_id = ?",
            (c2["id"], "alpha"),
        )
    assert len(store.recover_incomplete_turns(current_worker_id="w1")) == 1

    claim3, _ = store.begin_submission(
        session["id"], request_id="m3", request_hash="d" * 64, worker_id="w1"
    )
    t3 = store.create_turn(
        session["id"],
        request_id="m3",
        prompt="继续",
        submission_id=claim3["submission_id"],
        submission_lease_token=claim3["lease_token"],
    )
    t3_attempt = store.get_attempt(t3["current_attempt_id"])
    assert t3_attempt is not None
    base = t3_attempt["base_history"]
    assert base[:2] == t1_history
    assert [m.get("role") for m in base[2:]] == ["user", "assistant", "toolResult"]
    assert base[2]["content"] == "再评审整体情况"
    assert base[4]["tool_call_id"] == "call-m2"


def test_confirmed_compression_after_failed_turn_preserves_checkpoint_prefix(tmp_path):
    import hashlib

    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    t1 = store.create_turn(session["id"], request_id="t1", prompt="开始")
    c1 = store.claim_attempt(t1["current_attempt_id"], worker_id="w1")
    assert c1 is not None
    t1_history = [
        {"role": "user", "content": "开始"},
        {"role": "assistant", "content": [{"type": "text", "text": "收到"}]},
    ]
    store.finalize_success(
        attempt_id=c1["id"],
        assistant_text="收到",
        result_history=t1_history,
        worker_id="w1",
        lease_token=c1["lease_token"],
    )

    # Record a failed turn whose saved history has a drifted prefix relative to session.message_history
    # (simulating a pre-fix mismatch before compression is confirmed on session.message_history).
    t2 = store.create_turn(session["id"], request_id="t2", prompt="失败回合")
    c2 = store.claim_attempt(t2["current_attempt_id"], worker_id="w1")
    assert c2 is not None
    store.finalize_terminal(
        attempt_id=c2["id"],
        status="failed",
        error_code="provider_error",
        error_message="err",
        worker_id="w1",
        lease_token=c2["lease_token"],
        result_history=[
            {"role": "user", "content": "已漂移的前缀"},
            {"role": "assistant", "content": [{"type": "toolCall", "id": "c-x", "name": "read_file", "arguments": {}}]},
            {"role": "toolResult", "tool_call_id": "c-x", "tool_name": "read_file", "content": [{"type": "text", "text": "ok"}]},
        ],
    )

    raw_session_history = json.dumps(t1_history, ensure_ascii=False, separators=(",", ":"))
    with store._connect() as connection:
        row = connection.execute(
            "SELECT message_history_json FROM agent_v2_sessions WHERE id = ?",
            (session["id"],),
        ).fetchone()
    source_fp = hashlib.sha256(str(row[0]).encode("utf-8")).hexdigest()
    covered_fp = hashlib.sha256(raw_session_history.encode("utf-8")).hexdigest()
    op, _created = store.create_context_compression_operation(
        session["id"],
        operation_id="op-after-fail",
        request_hash="req-after-fail",
        expected_checkpoint_version=0,
        source_history_fingerprint=source_fp,
        covered_history_fingerprint=covered_fp,
        covered_message_count=2,
        scope_fingerprint="scope-1",
    )
    store.complete_context_compression(
        op["operation_id"],
        summary="压缩摘要",
        summary_usage={},
        stable_receipts=[],
    )
    store.confirm_context_compression(
        op["operation_id"],
        expected_checkpoint_version=0,
        source_history_fingerprint=source_fp,
        scope_fingerprint="scope-1",
    )

    t3 = store.create_turn(session["id"], request_id="t3", prompt="压缩后继续")
    t3_attempt = store.get_attempt(t3["current_attempt_id"])
    assert t3_attempt is not None
    assert t3_attempt["base_history"][:2] == t1_history


def test_event_batch_rolls_back_atomically_and_assigns_consecutive_sequences(tmp_path, monkeypatch):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="event-batch", prompt="原子事件")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    specs = [
        {
            "turn_id": turn["id"],
            "run_id": claimed["run_id"],
            "attempt_id": claimed["id"],
            "event_type": event_type,
            "status": "running",
            "payload": {"attempt": 1},
        }
        for event_type in ("run_started", "model_started")
    ]
    original = store._append_event_connection
    call_count = 0

    def fail_on_second(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise RuntimeError("simulated second event failure")
        return original(*args, **kwargs)

    monkeypatch.setattr(store, "_append_event_connection", fail_on_second)
    with pytest.raises(RuntimeError, match="simulated second event failure"):
        store.append_event_batch(
            session["id"],
            specs,
            worker_id="worker",
            lease_token=claimed["lease_token"],
        )
    assert store.list_events(session["id"]) == []

    monkeypatch.setattr(store, "_append_event_connection", original)
    events = store.append_event_batch(
        session["id"],
        specs,
        worker_id="worker",
        lease_token=claimed["lease_token"],
    )
    assert [event["type"] for event in events] == ["run_started", "model_started"]
    assert [event["sequence"] for event in events] == [1, 2]
    assert [event["sequence"] for event in store.list_events(session["id"])] == [1, 2]


def test_capability_status_and_tool_result_commit_atomically_and_project_a_snapshot(tmp_path, monkeypatch):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="capability-atomic", prompt="申请能力")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    request_id = stable_capability_request_id(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        tool_call_id="call-1",
        capability="materials.apply",
    )
    status = {
        "status_schema_version": 1,
        "request_id": request_id,
        "source_tool_call_id": "call-1",
        "capability": "materials.apply",
        "declaration_state": "queued",
        "reason_code": "awaiting_batch_boundary",
        "approval_requirement": "none_by_mode",
        "next_action": "wait_batch",
        "exposure_version": 2,
    }
    related_event = {
        "event_type": "tool_finished",
        "status": "succeeded",
        "payload": {"tool_name": "request_tool_capabilities", "tool_call_id": "call-1", "outcome": "success", "result": {}},
    }

    original = store._append_event_connection
    calls = 0

    def fail_on_status_event(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("simulated crash between the tool result and queued receipt")
        return original(*args, **kwargs)

    monkeypatch.setattr(store, "_append_event_connection", fail_on_status_event)
    with pytest.raises(RuntimeError, match="simulated crash"):
        store.persist_capability_statuses(
            session["id"],
            turn_id=turn["id"],
            run_id=claimed["run_id"],
            attempt_id=claimed["id"],
            statuses=[status],
            related_event=related_event,
            worker_id="worker",
            lease_token=claimed["lease_token"],
        )
    assert store.get_turn(turn["id"])["context"].get("_agent_capability_status_v1") is None
    assert store.list_events(session["id"]) == []

    monkeypatch.setattr(store, "_append_event_connection", original)
    persisted = store.persist_capability_statuses(
        session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        statuses=[status],
        related_event=related_event,
        worker_id="worker",
        lease_token=claimed["lease_token"],
    )
    row = store.get_turn(turn["id"])
    public = store.public_turn(row)
    events = store.list_events(session["id"], public=False)
    assert [event["type"] for event in events] == ["tool_finished", "capability_status_changed"]
    assert row["context"]["_agent_capability_status_v1"][0]["status_sequence"] == events[-1]["sequence"]
    assert public["capability_statuses"][0]["request_id"] == request_id
    assert public["capability_statuses"][0]["declaration_state"] == "queued"
    assert "_agent_capability_status_v1" not in public["context"]
    assert [event["sequence"] for event in persisted["events"]] == [1, 2]

    duplicate = store.persist_capability_statuses(
        session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        statuses=[status],
        related_event=related_event,
        worker_id="worker",
        lease_token=claimed["lease_token"],
    )
    assert duplicate["changed"] == []
    assert len([event for event in store.list_events(session["id"]) if event["type"] == "capability_status_changed"]) == 1


def test_capability_event_append_crash_rolls_back_before_snapshot_and_reopen(tmp_path, monkeypatch):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="capability-crash-window", prompt="申请能力")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    request_id = stable_capability_request_id(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        tool_call_id="crash-window-call",
        capability="materials.apply",
    )
    status = {
        "status_schema_version": 1,
        "request_id": request_id,
        "source_tool_call_id": "crash-window-call",
        "capability": "materials.apply",
        "declaration_state": "queued",
        "reason_code": "awaiting_batch_boundary",
        "approval_requirement": "none_by_mode",
        "next_action": "wait_batch",
        "exposure_version": 0,
    }
    related_event = {
        "event_type": "tool_finished",
        "status": "succeeded",
        "payload": {
            "tool_name": "request_tool_capabilities",
            "tool_call_id": "crash-window-call",
            "outcome": "success",
            "result": {},
        },
    }
    original_append = store._append_event_connection
    append_count = 0

    def append_then_crash_after_capability_event(*args, **kwargs):
        nonlocal append_count
        appended = original_append(*args, **kwargs)
        append_count += 1
        if append_count == 2:
            raise RuntimeError("simulated crash after capability event append")
        return appended

    monkeypatch.setattr(store, "_append_event_connection", append_then_crash_after_capability_event)
    with pytest.raises(RuntimeError, match="after capability event append"):
        store.persist_capability_statuses(
            session["id"],
            turn_id=turn["id"],
            run_id=claimed["run_id"],
            attempt_id=claimed["id"],
            statuses=[status],
            related_event=related_event,
            worker_id="worker",
            lease_token=claimed["lease_token"],
        )

    reopened = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    recovered_turn = reopened.get_turn(turn["id"])
    assert recovered_turn["context"].get("_agent_capability_status_v1") is None
    assert reopened.list_events(session["id"]) == []

    monkeypatch.setattr(store, "_append_event_connection", original_append)
    committed = store.persist_capability_statuses(
        session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        statuses=[status],
        related_event=related_event,
        worker_id="worker",
        lease_token=claimed["lease_token"],
    )
    reopened_after_commit = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    durable_turn = reopened_after_commit.get_turn(turn["id"])
    durable_events = reopened_after_commit.list_events(session["id"])
    assert [event["type"] for event in durable_events] == ["tool_finished", "capability_status_changed"]
    assert [event["sequence"] for event in durable_events] == [1, 2]
    assert durable_turn["context"]["_agent_capability_status_v1"][0]["status_sequence"] == 2
    assert durable_turn["context"]["_agent_capability_status_v1"][0]["request_id"] == request_id
    assert [event["sequence"] for event in committed["events"]] == [1, 2]


@pytest.mark.parametrize(
    ("terminal_status", "expected_state", "expected_reason"),
    [
        ("succeeded", "closed", "run_ended_before_activation"),
        ("failed", "closed", "run_ended_before_activation"),
        ("canceled", "closed", "run_canceled"),
        ("outcome_unknown", "unknown", "activation_unconfirmed"),
    ],
)
def test_terminal_finalize_settles_pending_capability_status_atomically(
    tmp_path, terminal_status, expected_state, expected_reason
):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id=f"capability-{terminal_status}", prompt="申请能力")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    source_call_id = "call-terminal"
    status = {
        "status_schema_version": 1,
        "request_id": stable_capability_request_id(
            project_id="alpha",
            session_id=session["id"],
            turn_id=turn["id"],
            tool_call_id=source_call_id,
            capability="materials.apply",
        ),
        "source_tool_call_id": source_call_id,
        "capability": "materials.apply",
        "declaration_state": "queued",
        "reason_code": "awaiting_batch_boundary",
        "approval_requirement": "none_by_mode",
        "next_action": "wait_batch",
        "exposure_version": 0,
    }
    store.persist_capability_statuses(
        session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        statuses=[status],
        worker_id="worker",
        lease_token=claimed["lease_token"],
    )

    if terminal_status == "succeeded":
        store.finalize_success(
            attempt_id=claimed["id"],
            assistant_text="已结束",
            result_history=[],
            worker_id="worker",
            lease_token=claimed["lease_token"],
        )
    else:
        store.finalize_terminal(
            attempt_id=claimed["id"],
            status=terminal_status,
            error_code=terminal_status,
            error_message="结束",
            worker_id="worker",
            lease_token=claimed["lease_token"],
        )

    persisted = store.get_turn(turn["id"])["context"]["_agent_capability_status_v1"][0]
    assert persisted["declaration_state"] == expected_state
    assert persisted["reason_code"] == expected_reason
    status_events = [
        event for event in store.list_events(session["id"], public=False)
        if event["type"] == "capability_status_changed"
    ]
    assert [event["payload"]["declaration_state"] for event in status_events] == ["queued", expected_state]


def test_expired_run_recovery_marks_queued_capability_unknown_in_the_same_transaction(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="capability-recovery", prompt="申请能力")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    source_call_id = "call-recovery"
    status = {
        "status_schema_version": 1,
        "request_id": stable_capability_request_id(
            project_id="alpha",
            session_id=session["id"],
            turn_id=turn["id"],
            tool_call_id=source_call_id,
            capability="materials.apply",
        ),
        "source_tool_call_id": source_call_id,
        "capability": "materials.apply",
        "declaration_state": "queued",
        "reason_code": "awaiting_batch_boundary",
        "approval_requirement": "none_by_mode",
        "next_action": "wait_batch",
        "exposure_version": 0,
    }
    store.persist_capability_statuses(
        session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        statuses=[status],
        worker_id="worker",
        lease_token=claimed["lease_token"],
    )
    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (claimed["id"],),
        )

    recovered = store.recover_incomplete_turns()

    status = store.get_turn(turn["id"])["context"]["_agent_capability_status_v1"][0]
    assert recovered[0]["status"] == "outcome_unknown"
    assert status["declaration_state"] == "unknown"
    assert status["reason_code"] == "activation_unconfirmed"
    events = store.list_events(session["id"], public=False)
    capability_event = next(event for event in events if event["type"] == "capability_status_changed" and event["status"] == "unknown")
    run_event = next(event for event in events if event["type"] == "run_unknown")
    assert capability_event["sequence"] < run_event["sequence"]
    with pytest.raises(AgentConflict):
        store.persist_capability_statuses(
            session["id"],
            turn_id=turn["id"],
            run_id=claimed["run_id"],
            attempt_id=claimed["id"],
            statuses=[{**status, "declaration_state": "active", "reason_code": "declarations_activated", "next_action": "continue"}],
            worker_id="worker",
            lease_token=claimed["lease_token"],
        )
    assert store.get_turn(turn["id"])["context"]["_agent_capability_status_v1"][0]["declaration_state"] == "unknown"


def test_retry_rebinds_recovered_capability_and_rejects_old_worker_late_status(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="capability-late-worker", prompt="申请能力")
    old_claim = store.claim_attempt(turn["current_attempt_id"], worker_id="worker-old")
    assert old_claim is not None
    source_call_id = "call-late-worker"
    queued = {
        "status_schema_version": 1,
        "request_id": stable_capability_request_id(
            project_id="alpha",
            session_id=session["id"],
            turn_id=turn["id"],
            tool_call_id=source_call_id,
            capability="materials.apply",
        ),
        "source_tool_call_id": source_call_id,
        "capability": "materials.apply",
        "declaration_state": "queued",
        "reason_code": "awaiting_batch_boundary",
        "approval_requirement": "none_by_mode",
        "next_action": "wait_batch",
        "exposure_version": 0,
    }
    store.persist_capability_statuses(
        session["id"],
        turn_id=turn["id"],
        run_id=old_claim["run_id"],
        attempt_id=old_claim["id"],
        statuses=[queued],
        worker_id="worker-old",
        lease_token=old_claim["lease_token"],
    )
    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (old_claim["id"],),
        )

    recovered = store.recover_incomplete_turns()
    assert recovered[0]["status"] == "outcome_unknown"
    unknown = store.get_turn(turn["id"])["context"]["_agent_capability_status_v1"][0]
    assert unknown["declaration_state"] == "unknown"

    retry = store.create_retry_attempt(turn["id"], trigger="retry")
    assert retry["id"] != old_claim["id"]
    assert retry["run_id"] != old_claim["run_id"]
    new_claim = store.claim_attempt(retry["id"], worker_id="worker-new")
    assert new_claim is not None
    active = {
        **queued,
        "declaration_state": "active",
        "reason_code": "declarations_activated",
        "next_action": "continue",
        "exposure_version": 1,
    }
    store.persist_capability_statuses(
        session["id"],
        turn_id=turn["id"],
        run_id=new_claim["run_id"],
        attempt_id=new_claim["id"],
        statuses=[active],
        worker_id="worker-new",
        lease_token=new_claim["lease_token"],
    )

    with pytest.raises(AgentConflict):
        store.persist_capability_statuses(
            session["id"],
            turn_id=turn["id"],
            run_id=old_claim["run_id"],
            attempt_id=old_claim["id"],
            statuses=[active],
            worker_id="worker-old",
            lease_token=old_claim["lease_token"],
        )

    rows = store.get_turn(turn["id"])["context"]["_agent_capability_status_v1"]
    assert len(rows) == 1
    assert rows[0]["request_id"] == queued["request_id"]
    assert rows[0]["declaration_state"] == "active"
    assert rows[0]["accepted_run_id"] == old_claim["run_id"]
    assert rows[0]["settled_run_id"] == new_claim["run_id"]
    status_events = [
        event
        for event in store.list_events(session["id"], public=False)
        if event["type"] == "capability_status_changed"
        and event["payload"].get("request_id") == queued["request_id"]
    ]
    assert [event["status"] for event in status_events] == ["queued", "unknown", "active"]
    assert status_events[-1]["run_id"] == new_claim["run_id"]


def test_late_attempt_cannot_overwrite_outcome_unknown(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="late", prompt="迟到")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (claimed["id"],),
        )
    recovered = store.recover_incomplete_turns()
    assert recovered[0]["status"] == "outcome_unknown"
    with pytest.raises(AgentConflict):
        store.finalize_success(
            attempt_id=claimed["id"],
            assistant_text="迟到回答",
            result_history=[],
            worker_id="worker",
            lease_token=claimed["lease_token"],
        )
    assert store.get_turn(turn["id"])["status"] == "outcome_unknown"


def test_restart_stages_persisted_visible_text_as_one_project_scoped_candidate(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    session = store.create_session()
    turn = store.create_turn(
        session["id"], request_id="restart-partial", prompt="续写", chapter_id="chapter-1",
        context={"workflow": "continue_chapter"},
    )
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    visible_text = "作者已经看到的半句，必须原样留下。  "
    store.update_turn(
        turn["id"], assistant_text=visible_text, attempt_id=claimed["id"],
        worker_id="worker", lease_token=claimed["lease_token"],
    )
    source_snapshot = {
        "chapter_id": "chapter-1",
        "chapter_revision_id": "chapter-rev-at-start",
        "target_document_id": "document-1",
        "base_fingerprint": "sha256-at-start",
        "source_versions_fingerprint": "blueprint-and-draft-versions-hash",
        "artifact_spec": {
            "kind": "chapter_continuation",
            "target_chapter_id": "chapter-1",
            "target_document_id": "document-1",
            "base_fingerprint": "sha256-at-start",
            "source_manifest": {"source": "chapter"},
        },
    }
    with story_store._agent_connect() as connection:
        connection.execute(
            "UPDATE agent_v2_turns SET context_json = ? WHERE id = ? AND project_id = ?",
            (json.dumps({"workflow": "continue_chapter", "recovery_source_snapshot": source_snapshot}),
             turn["id"], "alpha"),
        )
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (claimed["id"],),
        )

    recovered = store.recover_incomplete_turns()
    assert recovered[0]["status"] == "outcome_unknown"
    public_turn = store.public_turn(store.get_turn(turn["id"]))
    assert public_turn is not None
    assert "recovery_source_snapshot" not in public_turn["context"]
    assert "recovery_artifact_spec" not in public_turn["context"]
    artifacts = store.list_artifacts(session["id"])["artifacts"]
    assert len(artifacts) == 1, "恢复事务应只为这次已过期 attempt 建立一个候选"
    summary = artifacts[0]
    assert summary["project_id"] == "alpha"
    assert summary["turn_id"] == turn["id"]
    assert summary["attempt_id"] == claimed["id"]
    assert summary["incomplete"] is True
    assert summary["target_chapter_id"] == "chapter-1"
    assert summary["target_document_id"] == "document-1"
    assert summary["base_fingerprint"] == "sha256-at-start"
    candidate = store.get_artifact(summary["artifact_id"], session_id=session["id"])
    assert candidate is not None
    assert candidate["content"] == visible_text, "持久化的可见正文不能 strip 或混入隐藏推理"
    assert candidate["content_sha256"] == hashlib.sha256(visible_text.encode("utf-8")).hexdigest()
    assert candidate["source_manifest"]["recovery"]["failure_code"] == "service_restarted"
    assert candidate["source_manifest"]["recovery"]["source_snapshot"]["chapter_revision_id"] == "chapter-rev-at-start"
    assert visible_text not in json.dumps(candidate["source_manifest"], ensure_ascii=False)

    assert store.recover_incomplete_turns() == []
    assert len(store.list_artifacts(session["id"])["artifacts"]) == 1
    with pytest.raises(AgentConflict):
        store.finalize_success(
            attempt_id=claimed["id"], assistant_text="迟到回答", result_history=[],
            worker_id="worker", lease_token=claimed["lease_token"],
        )
    assert AgentStore(StoryStateStore(tmp_path, project_id="beta")).get_artifact(summary["artifact_id"]) is None


def _stage_recovery_candidate(
    service: AgentService,
    story_store: StoryStateStore,
    notes_root: Path,
    session: dict,
    *,
    request_id: str,
    prompt: str,
    partial: str,
    chapter_id: str | None = None,
) -> tuple[dict, dict]:
    store = service._store("alpha")
    turn = store.create_turn(
        session["id"],
        request_id=request_id,
        prompt=prompt,
        chapter_id=chapter_id,
        context={
            "chapter_id": chapter_id,
            "workflow": "continue_chapter",
        },
    )
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="recovery-test")
    assert claimed is not None
    bundle = service._context_bundle_for(
        "alpha",
        notes_root,
        story_store,
        session,
        turn["context"],
        context_window=None,
        max_output_tokens=None,
        prompt=prompt,
        include_agent_memory_sources=True,
    )
    target = service._chapter_target("alpha", turn)
    spec = _artifact_spec(turn, target=target)
    snapshot = service._recovery_source_snapshot(
        store,
        turn,
        SimpleNamespace(context_snapshot={"prepared_context_bundle": bundle}),
        spec,
    )
    durable_context = dict(turn["context"])
    durable_context["recovery_source_snapshot"] = snapshot
    durable_context["recovery_artifact_spec"] = spec
    store.update_turn(
        turn["id"],
        assistant_text=partial,
        context=durable_context,
        attempt_id=claimed["id"],
        worker_id="recovery-test",
        lease_token=claimed["lease_token"],
    )
    finalized = store.finalize_terminal(
        attempt_id=claimed["id"],
        status="failed",
        error_code="provider_failed",
        error_message="模型服务中断",
        worker_id="recovery-test",
        lease_token=claimed["lease_token"],
        incomplete_artifact=_incomplete_artifact_spec(
            spec,
            content=partial,
            failure_code="provider_failed",
            source_snapshot=snapshot,
        ),
        assistant_text="",
    )
    return turn, finalized["artifact"]


def test_recovery_candidate_continuation_is_candidate_bound_and_idempotent(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    service._schedule_turn = lambda *_args, **_kwargs: None
    session = service.create_session("alpha")
    original, candidate = _stage_recovery_candidate(
        service, story_store, tmp_path, session,
        request_id="recovery-parent", prompt="继续写这一章", partial="她推开门，\n",
    )

    continued = _run(service.continue_recovery_candidate(
        "alpha", session["id"], candidate["artifact_id"]
    ))
    replayed = _run(service.continue_recovery_candidate(
        "alpha", session["id"], candidate["artifact_id"]
    ))

    assert continued.created is True
    assert replayed.created is False
    assert continued.turn["id"] == replayed.turn["id"]
    durable = service._store("alpha").get_turn(continued.turn["id"])
    assert durable["status"] == "queued"
    assert "她推开门，\n" in durable["prompt"]
    assert durable["context"]["recovery_continuation"]["artifact_id"] == candidate["artifact_id"]
    assert "recovery_continuation" not in continued.turn["context"]
    assert service._store("alpha").get_turn(original["id"])["status"] == "failed"
    assert service._store("alpha").get_artifact(candidate["artifact_id"])["content"] == "她推开门，\n"
    resolution = service._store("alpha").get_artifact(candidate["artifact_id"])["source_manifest"]["recovery"]
    assert resolution["resolution_state"] == "continued"
    assert resolution["continued_turn_id"] == continued.turn["id"]


def test_concurrent_recovery_continuations_create_one_bound_follow_up(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    service._schedule_turn = lambda *_args, **_kwargs: None

    async def no_notify(*_args, **_kwargs):
        return None

    service._notify_session = no_notify
    session = service.create_session("alpha")
    _original, candidate = _stage_recovery_candidate(
        service, story_store, tmp_path, session,
        request_id="recovery-concurrent-parent", prompt="续写", partial="同一份可见残稿",
    )
    original_check = service._require_recovery_sources_unchanged
    barrier = threading.Barrier(2)

    def simultaneous_source_check(*args, **kwargs):
        original_check(*args, **kwargs)
        barrier.wait(timeout=5)

    service._require_recovery_sources_unchanged = simultaneous_source_check

    def continue_once():
        return _run(service.continue_recovery_candidate(
            "alpha", session["id"], candidate["artifact_id"]
        ))

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _index: continue_once(), range(2)))

    assert sorted(outcome.created for outcome in outcomes) == [False, True]
    assert len({outcome.turn["id"] for outcome in outcomes}) == 1
    assert len(service._store("alpha").list_turns(session["id"])) == 2
    assert sum(
        event["type"] == "recovery_candidate_continued"
        for event in service._store("alpha").list_events(session["id"])
    ) == 1


def test_recovery_continuation_rejects_an_unbound_turn_using_its_reserved_request_id(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    service._schedule_turn = lambda *_args, **_kwargs: None
    session = service.create_session("alpha")
    _original, candidate = _stage_recovery_candidate(
        service, story_store, tmp_path, session,
        request_id="recovery-key-parent", prompt="原任务", partial="已展示的尾句",
    )
    request_id = service._recovery_continuation_request_id(
        "alpha", session["id"], candidate["artifact_id"]
    )
    request_prompt = (
        "原任务：原任务\n\n"
        "上次运行失败，下面是已经展示给作者的残稿。请把它视为现有结尾，从最后一句之后继续；"
        "不要重写、复述或自动写入原文。只生成仍待作者审阅的后续正文。\n"
        "-----已显示正文开始-----\n"
        "已展示的尾句\n"
        "-----已显示正文结束-----\n"
    )
    service._store("alpha").create_turn(
        session["id"], request_id=request_id, prompt=request_prompt
    )

    with pytest.raises(AgentConflict, match="already bound to another turn"):
        _run(service.continue_recovery_candidate(
            "alpha", session["id"], candidate["artifact_id"]
        ))

    assert service._store("alpha").get_artifact(candidate["artifact_id"])["source_manifest"]["recovery"]["resolution_state"] == "open"


def test_recovery_candidate_continue_rejects_changed_chapter_sources(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    documents = DocumentService(store=story_store, notes_root=notes_root)
    initial = documents.save_path(
        "chapter.md", "# 第一章\n旧来源\n", expected_fingerprint=None,
        if_absent=True, operation_id="seed-recovery-stale",
    )
    chapter = story_store.create_chapter(
        note_path="chapter.md", title="第一章", status="drafting",
        content_hash=initial["content_fingerprint"], content_length=11,
    )
    service = AgentService(lambda _project_id: story_store, lambda _project_id: notes_root)
    service._schedule_turn = lambda *_args, **_kwargs: None
    session = service.create_session("alpha", chapter_id=chapter["id"])
    _original, candidate = _stage_recovery_candidate(
        service, story_store, notes_root, session,
        request_id="recovery-stale-parent", prompt="续写", partial="可见残稿",
        chapter_id=chapter["id"],
    )
    documents.save_path(
        "chapter.md", "# 第一章\n作者已经修改来源\n",
        expected_fingerprint=initial["content_fingerprint"],
        operation_id="edit-recovery-source",
    )

    with pytest.raises(AgentContextPreviewConflict) as caught:
        _run(service.continue_recovery_candidate(
            "alpha", session["id"], candidate["artifact_id"]
        ))

    assert caught.value.code == "recovery_source_stale"
    assert len(service._store("alpha").list_turns(session["id"])) == 1
    assert service._store("alpha").get_artifact(candidate["artifact_id"])["source_manifest"]["recovery"]["resolution_state"] == "open"


def test_recovery_continuation_rechecks_sources_before_provider_start(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    documents = DocumentService(store=story_store, notes_root=notes_root)
    initial = documents.save_path(
        "chapter.md", "# 第一章\n开始时的正文\n", expected_fingerprint=None,
        if_absent=True, operation_id="seed-recovery-worker-guard",
    )
    chapter = story_store.create_chapter(
        note_path="chapter.md", title="第一章", status="drafting",
        content_hash=initial["content_fingerprint"], content_length=15,
    )
    provider_calls = []

    def stream_factory(**_kwargs):
        provider_calls.append(True)
        return core_script(output_text="不应到达模型")

    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: notes_root,
        stream_fn_factory=stream_factory,
        registry_factory=lambda: AgentToolRegistry(),
    )
    schedule_turn = service._schedule_turn
    service._schedule_turn = lambda *_args, **_kwargs: None
    session = service.create_session("alpha", chapter_id=chapter["id"])
    _original, candidate = _stage_recovery_candidate(
        service, story_store, notes_root, session,
        request_id="recovery-worker-parent", prompt="续写", partial="中断前的尾句。",
        chapter_id=chapter["id"],
    )

    async def exercise():
        submission = await service.continue_recovery_candidate(
            "alpha", session["id"], candidate["artifact_id"]
        )
        documents.save_path(
            "chapter.md", "# 第一章\n点击后更新的正文\n",
            expected_fingerprint=initial["content_fingerprint"],
            operation_id="edit-recovery-after-click",
        )
        current = service._store("alpha").get_turn(submission.turn["id"])
        schedule_turn(
            "alpha", session["id"], current,
            attempt_id=str(current["current_attempt_id"]),
        )
        await asyncio.wait_for(service._tasks["alpha", submission.turn["id"]], timeout=5)
        return service._store("alpha").get_turn(submission.turn["id"])

    follow_up = _run(exercise())

    assert follow_up["status"] == "failed"
    assert follow_up["error_code"] == "recovery_source_stale"
    assert provider_calls == []


def test_checked_recovery_continuation_completes_as_a_separate_staged_artifact(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: core_script(output_text="从残稿结尾接上的新正文。"),
        registry_factory=lambda: AgentToolRegistry(),
    )
    session = service.create_session("alpha")
    original, candidate = _stage_recovery_candidate(
        service, story_store, tmp_path, session,
        request_id="recovery-success-parent", prompt="续写故事", partial="她向门内望去。",
    )

    async def exercise():
        submission = await service.continue_recovery_candidate(
            "alpha", session["id"], candidate["artifact_id"]
        )
        await asyncio.wait_for(service._tasks["alpha", submission.turn["id"]], timeout=5)
        return submission.turn["id"]

    follow_up_id = _run(exercise())

    assert service._store("alpha").get_turn(original["id"])["status"] == "failed"
    assert service._store("alpha").get_turn(follow_up_id)["status"] == "succeeded"
    assert service._store("alpha").get_artifact(candidate["artifact_id"])["incomplete"] is True
    artifacts = service.list_artifacts("alpha", session["id"])["artifacts"]
    assert len(artifacts) == 2
    completed = next(row for row in artifacts if row["turn_id"] == follow_up_id)
    assert service.get_artifact("alpha", session["id"], completed["artifact_id"])["content"] == "从残稿结尾接上的新正文。"
    assert completed["applicable"] is False


def test_open_recovery_reservation_blocks_new_turns_but_can_be_consumed_by_continuation(tmp_path, monkeypatch):
    import backend.agent_store as agent_store_module

    monkeypatch.setattr(agent_store_module, "MAX_ACTIVE_RECOVERY_WORK", 1, raising=False)
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    service._schedule_turn = lambda *_args, **_kwargs: None
    session = service.create_session("alpha")
    store = service._store("alpha")
    retry_turn = store.create_turn(
        session["id"], request_id="retry-cap-parent", prompt="等待稍后重试"
    )
    retry_attempt = store.claim_attempt(retry_turn["current_attempt_id"], worker_id="worker")
    assert retry_attempt is not None
    store.finalize_terminal(
        attempt_id=retry_attempt["id"], status="failed", error_code="provider_failed",
        error_message="中断", worker_id="worker", lease_token=retry_attempt["lease_token"],
    )
    recovery_turn, candidate = _stage_recovery_candidate(
        service, story_store, tmp_path, session,
        request_id="recovery-cap-parent", prompt="续写", partial="已显示残稿",
    )

    with pytest.raises(AdmissionError, match="recovery work capacity"):
        store.create_retry_attempt(recovery_turn["id"])
    with pytest.raises(AdmissionError, match="recovery work capacity"):
        _run(service.submit_message(
            "alpha", session["id"], request_id="ordinary-at-cap", content="新任务"
        ))

    continued = _run(service.continue_recovery_candidate(
        "alpha", session["id"], candidate["artifact_id"]
    ))
    assert continued.created is True
    with pytest.raises(AdmissionError, match="recovery work capacity"):
        service._store("alpha").create_turn(
            session["id"], request_id="extra-at-cap", prompt="多一个任务"
        )

def test_cancelled_partial_run_keeps_exact_candidate_bound_to_starting_source(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir()
    documents = DocumentService(store=story_store, notes_root=root)
    original = documents.save_path(
        "chapter.md", "# 第一章\n原文版本一。\n", expected_fingerprint=None,
        if_absent=True, operation_id="seed-cancel-source",
    )
    chapter = story_store.create_chapter(
        note_path="chapter.md", title="第一章", status="drafting",
        content_hash=original["content_fingerprint"], content_length=20,
    )
    partial = "她听见门外的脚步声，"

    class PartialThenAbort:
        def __init__(self, signal):
            self.signal = signal
            self.index = 0
            self.final = None

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self.index == 0:
                self.index += 1
                return {
                    "type": "start",
                    "partial": AssistantMessage(content=[], stop_reason=StopReason.PENDING),
                }
            if self.index == 1:
                self.index += 1
                return {
                    "type": "text_delta",
                    "text_delta": partial,
                    "partial": AssistantMessage(
                        content=[TextContent(text=partial)], stop_reason=StopReason.PENDING,
                    ),
                }
            if self.index == 2:
                self.index += 1
                await self.signal.wait_cancelled()
                self.final = AssistantMessage(
                    content=[TextContent(text=partial)], stop_reason=StopReason.ABORTED,
                    error_message="作者已停止",
                )
                return {"type": "done", "partial": self.final}
            raise StopAsyncIteration

        async def result(self):
            if self.final is None:
                raise RuntimeError("stream did not finish")
            return self.final

    async def stream_fn(_model, _context, options=None):
        return PartialThenAbort(options["signal"])

    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: root,
        stream_fn_factory=lambda **_kwargs: stream_fn,
        registry_factory=lambda: AgentToolRegistry(),
        heartbeat_interval=0.02,
    )

    async def exercise():
        session = service.create_session("alpha", chapter_id=chapter["id"])
        from plot_support import reviewed_chapter

        graph = await reviewed_chapter(service, "alpha", session["id"], chapter["id"])
        turn_id = graph["turn_id"]
        for _ in range(500):
            current = service._store("alpha").get_turn(turn_id)
            if current and current["assistant_text"] == partial:
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("可见增量没有先持久化")

        changed = documents.save_path(
            "chapter.md", "# 第一章\n作者已经改过来源。\n",
            expected_fingerprint=original["content_fingerprint"],
            operation_id="edit-source-during-run",
        )
        assert changed["content_fingerprint"] != original["content_fingerprint"]
        await service.cancel("alpha", session["id"], turn_id)
        task = service._tasks["alpha", turn_id]
        await asyncio.wait_for(task, timeout=5)
        return session["id"], service.timeline("alpha", session["id"])["turns"][0]

    session_id, ended = _run(exercise())
    assert ended["status"] == "canceled"
    assert ended["error_code"] == "canceled"
    assert not ended["assistant_text"], "失败回合正文列不能冒充完成答复"
    summaries = service.list_artifacts("alpha", session_id)["artifacts"]
    assert len(summaries) == 1
    candidate = service.get_artifact("alpha", session_id, summaries[0]["artifact_id"])
    assert candidate is not None
    assert candidate["content"] == partial
    assert candidate["incomplete"] is True
    assert candidate["applicable"] is False
    assert candidate["base_fingerprint"] == original["content_fingerprint"]
    recovery = candidate["source_manifest"]["recovery"]
    assert recovery["failure_code"] == "canceled"
    assert recovery["source_snapshot"]["chapter_id"] == chapter["id"]
    assert recovery["source_snapshot"]["chapter_revision_id"] == chapter["current_revision_id"]
    assert recovery["source_snapshot"]["base_fingerprint"] == original["content_fingerprint"]
    assert documents.current_fingerprint(original["document_id"]) != candidate["base_fingerprint"]
    preview = service.preview_artifact_apply(
        "alpha", session_id, candidate["artifact_id"], artifact_version=candidate["artifact_version"],
        target_version=documents.current_fingerprint(original["document_id"]),
    )
    assert preview["status"] == "incomplete", "来源变化后的恢复候选没有直接继续/应用入口"


def test_unknown_mutating_operation_is_not_automatically_retried(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(lambda project_id: stores[project_id], lambda _project_id: tmp_path)
    session = service.create_session("alpha")
    store = service._store("alpha")
    turn = store.create_turn(session["id"], request_id="unknown-op", prompt="未知副作用")
    store.update_turn(turn["id"], status="outcome_unknown")
    store.create_operation(
        operation_id="op-unknown",
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        tool_call_id="call-unknown",
        tool_name="run_bash",
        args_hash="hash",
        status="outcome_unknown",
    )
    attempts_before = store.list_attempts(turn["id"])
    public_operations_before = service.list_operations("alpha", session["id"], turn["id"])
    assert public_operations_before[0]["status"] == "outcome_unknown"
    with pytest.raises(AgentConflict):
        _run(service.retry("alpha", session["id"], turn["id"]))
    assert store.get_turn(turn["id"])["status"] == "outcome_unknown"
    assert store.list_operations(turn["id"])[0]["status"] == "outcome_unknown"
    assert service.list_operations("alpha", session["id"], turn["id"]) == public_operations_before
    assert store.list_attempts(turn["id"]) == attempts_before


def test_failed_turn_with_unknown_mutating_operation_is_not_retried(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(lambda project_id: stores[project_id], lambda _project_id: tmp_path)
    session = service.create_session("alpha")
    store = service._store("alpha")
    turn = store.create_turn(session["id"], request_id="failed-unknown-op", prompt="未知副作用")
    store.update_turn(turn["id"], status="failed")
    store.create_operation(
        operation_id="op-failed-unknown",
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        tool_call_id="call-failed-unknown",
        tool_name="write_file",
        args_hash="hash",
        status="outcome_unknown",
    )
    with pytest.raises(AgentConflict, match="reconcile before retry"):
        _run(service.retry("alpha", session["id"], turn["id"]))
    assert store.get_turn(turn["id"])["current_attempt_id"] == turn["current_attempt_id"]


def test_concurrent_duplicate_failure_finalizers_stage_only_one_recovery_candidate(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    first = AgentStore(story_store)
    second = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = first.create_session()
    turn = first.create_turn(session["id"], request_id="duplicate-finalize", prompt="并发失败回调")
    claimed = first.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    visible_text = "只应保存一份的可见残稿。"
    first.update_turn(
        turn["id"], assistant_text=visible_text, attempt_id=claimed["id"],
        worker_id="worker", lease_token=claimed["lease_token"],
    )
    spec = {
        "kind": "draft",
        "content": visible_text,
        "source_manifest": {
            "source": "recovery",
            "recovery": {"failure_code": "provider_failed", "resolution_state": "open"},
        },
    }
    barrier = threading.Barrier(2)

    def finalize(store):
        barrier.wait(timeout=5)
        try:
            return store.finalize_terminal(
                attempt_id=claimed["id"], status="failed", error_code="provider_failed",
                incomplete_artifact=spec, assistant_text="", worker_id="worker",
                lease_token=claimed["lease_token"],
            )
        except AgentConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(finalize, store) for store in (first, second)]
        outcomes = [future.result(timeout=10) for future in futures]

    winners = [outcome for outcome in outcomes if outcome is not None]
    assert len(winners) == 1
    assert first.get_turn(turn["id"])["status"] == "failed"
    assert first.get_turn(turn["id"])["assistant_text"] == ""
    artifacts = first.list_artifacts(session["id"])["artifacts"]
    assert len(artifacts) == 1
    stored = first.get_artifact(artifacts[0]["artifact_id"], session_id=session["id"])
    assert stored["content"] == visible_text
    assert sum(event["type"] == "run_failed" for event in first.list_events(session["id"])) == 1


def test_recovery_marks_inflight_operation_unknown_before_retry(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="recovery-operation", prompt="恢复副作用")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    store.create_operation(
        operation_id="recovery-operation-journal",
        turn_id=turn["id"],
        attempt_id=claimed["id"],
        tool_call_id="call-recovery",
        tool_name="write_file",
        args_hash="hash",
        status="running",
    )
    with story_store._agent_connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (claimed["id"],),
        )
    store.recover_incomplete_turns()
    assert store.create_operation(
        operation_id="recovery-operation-journal",
        turn_id=turn["id"],
        attempt_id=claimed["id"],
        tool_call_id="call-recovery",
        tool_name="write_file",
        args_hash="hash",
        status="planned",
    )["status"] == "outcome_unknown"
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    with pytest.raises(AgentConflict):
        _run(service.retry("alpha", session["id"], turn["id"]))


def test_cancel_waiting_interaction_closes_pending_calls(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(lambda project_id: stores[project_id], lambda _project_id: tmp_path)
    session = service.create_session("alpha")
    store = service._store("alpha")
    turn = store.create_turn(session["id"], request_id="cancel-waiting", prompt="取消")
    assert store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        pending={"kind": "approval", "items": [{"tool_call_id": "call-cancel", "tool_name": "write_file", "args": {}}]},
        result_history=[],
    )
    canceled = _run(service.cancel("alpha", session["id"], turn["id"]))
    assert canceled["status"] == "canceled"
    assert store.list_interactions(turn["id"], include_resolved=False) == []
    assert store.get_interaction(waiting["pending_interaction"]["items"][0]["interaction_id"])["status"] == "canceled"


def test_multiple_deferred_questions_resolve_by_tool_call_id(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="questions", prompt="问题")
    assert store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        pending={
            "kind": "question",
            "items": [
                {"tool_call_id": "question-a", "tool_name": "ask_user_question", "args": {"question": "A"}},
                {"tool_call_id": "question-b", "tool_name": "ask_user_question", "args": {"question": "B"}},
            ],
        },
        result_history=[],
    )
    item_a, item_b = waiting["pending_interaction"]["items"]
    partial = store.resolve_interaction(
        turn_id=turn["id"], tool_call_id="question-b", version=item_b["version"], decision={"answer": "B answer"}
    )
    assert partial["resume_attempt"] is None
    partial_items = store.get_turn(turn["id"])["pending_interaction"]["items"]
    assert {item["tool_call_id"]: item.get("status") for item in partial_items} == {
        "question-a": "pending",
        "question-b": "resolved",
    }
    complete = store.resolve_interaction(
        turn_id=turn["id"], tool_call_id="question-a", version=item_a["version"], decision={"answer": "A answer"}
    )
    assert complete["resume_attempt"]["deferred_results"] == {
        "question-a": {"answer": "A answer"},
        "question-b": {"answer": "B answer"},
    }


def test_mixed_deferred_items_keep_their_individual_kinds_across_resume(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="mixed-interactions", prompt="混合问题")
    assert store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        pending={
            "kind": "mixed",
            "items": [
                {"kind": "approval", "tool_call_id": "write-a", "tool_name": "write_file", "args": {}},
                {"kind": "question", "tool_call_id": "question-a", "tool_name": "ask_user_question", "args": {}},
            ],
        },
        result_history=[],
    )
    approval, question = waiting["pending_interaction"]["items"]
    assert store.get_interaction(approval["interaction_id"])["kind"] == "approval"
    assert store.get_interaction(question["interaction_id"])["kind"] == "question"
    store.resolve_interaction(
        turn_id=turn["id"],
        interaction_id=approval["interaction_id"],
        version=approval["version"],
        decision={"approved": True},
    )
    complete = store.resolve_interaction(
        turn_id=turn["id"],
        interaction_id=question["interaction_id"],
        version=question["version"],
        decision={"answer": "回答"},
    )
    assert complete["resume_attempt"]["deferred_results"] == {
        "write-a": {"approved": True},
        "question-a": {"answer": "回答"},
    }


def _tool_round(index: int, *, call_ids: tuple[str, ...] | None = None) -> list[dict]:
    """一轮完整的中立 transcript：user → assistant(toolCall…) → toolResult… → assistant(text)。

    形状取自 `tests/agent_runtime/test_history_store.py` 与 envelope 的产出（`role`/
    `content`/`stop_reason` 蛇形），不是旧引擎的 wire JSON —— 裁剪器现在只认这一种。
    一轮里可以有两笔调用（`call-1a`/`call-1b`）：整批调用必须整批留下或整批走掉。
    """
    ids = call_ids or (f"call-{index}",)
    return [
        {"role": "user", "content": f"prompt-{index}"},
        {
            "role": "assistant",
            "content": [
                {"type": "toolCall", "id": call_id, "name": "search_story", "arguments": {}}
                for call_id in ids
            ],
            "stop_reason": "toolUse",
        },
        *[
            {
                "role": "toolResult",
                "tool_call_id": call_id,
                "tool_name": "search_story",
                "content": [{"type": "text", "text": json.dumps({"index": index})}],
                "is_error": False,
            }
            for call_id in ids
        ],
        {"role": "assistant", "content": [{"type": "text", "text": f"answer-{index}"}], "stop_reason": "stop"},
    ]


def test_history_trimming_keeps_complete_tool_call_groups(monkeypatch):
    """裁历史的**消息数**上限：旧引擎那一份钉的是字符预算，本构建里数字这一半还没人管过。

    同一条产品规则不变：只能整轮切。裁完不许留下没有配对的 toolCall / toolResult ——
    provider 会把那一份当坏请求拒收，一次「裁短」就把整回合变成不可发送。
    """
    import backend.agent_runtime.history as history_module

    history = [
        *_tool_round(0),
        *_tool_round(1, call_ids=("call-1a", "call-1b")),
        *_tool_round(2),
        *_tool_round(3),
    ]
    assert len(history) == 17

    # 控制组：字符预算给到一百万、默认上限之上，一个字都不该被裁 —— 下面裁掉的只能是消息数。
    assert bounded_core_history(history, max_chars=1_000_000) == [dict(item) for item in history]
    monkeypatch.setattr(history_module, "MAX_CORE_HISTORY_MESSAGES", 8)

    trimmed = bounded_core_history(history, max_chars=1_000_000)

    assert trimmed
    assert len(trimmed) == 8, "超出消息数上限的那几整轮才是被裁掉的量"
    assert trimmed[0]["role"] == "user"
    dumped = json.dumps(trimmed, ensure_ascii=False)
    assert "call-0" not in dumped
    assert "call-1a" not in dumped
    assert "call-1b" not in dumped
    assert "call-2" in dumped
    assert "call-3" in dumped
    calls = {
        block["id"]
        for item in trimmed
        for block in (item["content"] if isinstance(item["content"], list) else [])
        if isinstance(block, dict) and block.get("type") == "toolCall"
    }
    results = {item["tool_call_id"] for item in trimmed if item["role"] == "toolResult"}
    assert calls == results == {"call-2", "call-3"}, "留下悬空的调用或结果，等于交出一份发不出去的历史"


def test_bash_cannot_escape_workspace_or_spawn_child_interpreters(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=root,
        workspace_root=root,
    )
    definition = build_story_tool_registry().get("run_bash")

    for command in (
        f"cat {outside.as_posix()}",
        "printf escaped > ../outside.txt",
        "python3 -c 'print(1)'",
        "printf safe\ncat ../outside.txt",
        "printf safe & cat ../outside.txt",
        "printf safe\npwd",
        "printf safe & true",
        "git -C . reset --hard",
        "git -C . clean -d -f",
    ):
        args = definition.args_model.model_validate({"command": command})
        with pytest.raises(Exception, match="blocked|workspace|policy|interpreter"):
            _run(definition.handler(context, args))


def test_approved_file_write_requires_current_preview_hash(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "draft.md"
    target.write_text("before", encoding="utf-8")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=root,
        workspace_root=root,
    )
    definition = build_story_tool_registry().get("write_file")
    args = definition.args_model.model_validate({"path": "draft.md", "content": "after"})
    target.write_text("changed", encoding="utf-8")
    with pytest.raises(Exception, match="hash"):
        _run(definition.handler(context, args))


def test_approval_executes_only_the_exact_previewed_args_and_target(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "draft.md"
    target.write_text("before", encoding="utf-8")
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="preview-binding", prompt="写入")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=story_store,
        notes_root=root,
        workspace_root=root,
        authorization_mode="ask",
    )
    registry = build_story_tool_registry()
    raw_args = {"path": "draft.md", "content": "after"}
    preview = registry.preview_call(
        "write_file",
        context,
        raw_args,
        operation_id="preview-binding-operation",
    )
    bound_context = replace(
        context,
        approved_interactions={
            "call-write": {
                "status": "resolved",
                "args_hash": _tool_args_hash(raw_args),
                "preview": preview,
            }
        },
        operation_journal=store,
    )

    # A changed target is rejected even though the browser never supplied a
    # new expected_hash; the server injects the hash from its saved preview.
    target.write_text("changed after approval", encoding="utf-8")
    assert "write_file" in {definition.name for definition in registry.visible_definitions()}
    with pytest.raises(ToolRejected, match="hash|changed|preview"):
        _run(registry.invoke_tool_neutral("write_file", bound_context, "call-write", raw_args))
    assert store.create_operation(
        operation_id="preview-binding-operation",
        turn_id=turn["id"],
        attempt_id=claimed["id"],
        tool_call_id="call-write",
        tool_name="write_file",
        args_hash=_tool_args_hash(raw_args),
        status="planned",
    )["status"] == "stale"
    operation = store.update_operation("preview-binding-operation", status="failed")
    assert operation["status"] == "failed"
    assert target.read_text(encoding="utf-8") == "changed after approval"


def test_operation_after_hash_mismatch_remains_outcome_unknown(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "draft.md"
    target.write_text("before", encoding="utf-8")
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="preview-result", prompt="写入")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=story_store,
        notes_root=root,
        workspace_root=root,
        authorization_mode="ask",
    )
    registry = build_story_tool_registry()
    raw_args = {"path": "draft.md", "content": "after"}
    preview = _freeze_approval_baseline(
        {
            **registry.preview_call("write_file", context, raw_args, operation_id="unknown-result"),
            "after_hash": "stale",
        },
        raw_args,
    )
    bound_context = replace(
        context,
        approved_interactions={
            "call-write": {
                "status": "resolved",
                "args_hash": _tool_args_hash(raw_args),
                "preview": preview,
            }
        },
        operation_journal=store,
    )
    assert "write_file" in {definition.name for definition in registry.visible_definitions()}
    with pytest.raises(ToolRejected, match="result does not match"):
        _run(registry.invoke_tool_neutral("write_file", bound_context, "call-write", raw_args))
    operation = store.create_operation(
        operation_id="unknown-result",
        turn_id=turn["id"],
        attempt_id=claimed["id"],
        tool_call_id="call-write",
        tool_name="write_file",
        args_hash=_tool_args_hash(raw_args),
        status="planned",
    )
    assert operation["status"] == "outcome_unknown"
    assert target.read_text(encoding="utf-8") == "after"


def test_author_approved_entity_tool_applies_canon_without_review_queue(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    entity = story_store.create_entity(kind="character", name="顾宁")
    original_summary = story_store.get_entity(entity["id"])["summary"]
    store = AgentStore(story_store)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="approved-entity", prompt="更新顾宁")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=story_store,
        notes_root=root,
        workspace_root=root,
    )
    registry = build_story_tool_registry()
    raw_args = {
        "action": "update",
        "entity_id": entity["id"],
        "summary": "灯塔守望者",
        "commit_message": "补充顾宁人物摘要",
    }
    preview = registry.preview_call(
        "stage_entity_change", context, raw_args, operation_id="approved-entity-operation"
    )
    bound_context = replace(
        context,
        approved_interactions={
            "call-entity": {
                "status": "resolved",
                "args_hash": _tool_args_hash(raw_args),
                "preview": preview,
            }
        },
        operation_journal=store,
    )

    assert "stage_entity_change" in {definition.name for definition in registry.visible_definitions()}
    result = _run(registry.invoke_tool_neutral("stage_entity_change", bound_context, "call-entity", raw_args))

    assert result["status"] == "pending"
    assert story_store.get_entity(entity["id"])["summary"] == original_summary
    assert story_store.list_proposals()[0]["status"] == "pending"
    assert story_store.list_commits() == []


def test_agent_v2_rows_are_backed_up_and_removed_with_the_project(tmp_path):
    catalog = StoryStateStore(tmp_path, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id="alpha", name="Alpha story")
    project_store = StoryStateStore(tmp_path, project_id="alpha")
    agent_store = AgentStore(project_store)
    session = agent_store.create_session()
    turn = agent_store.create_turn(session["id"], request_id="backup-agent", prompt="保留会话")
    claimed = agent_store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    failed = agent_store.finalize_terminal(
        attempt_id=claimed["id"],
        status="failed",
        error_code="provider_failed",
        error_message="模型服务中断",
        worker_id="worker",
        lease_token=claimed["lease_token"],
        incomplete_artifact={
            "kind": "assistant_answer",
            "content": "备份应保留的可见残稿。",
            "source_manifest": {
                "source": "recovery",
                "recovery": {
                    "failure_code": "provider_failed",
                    "resolution_state": "open",
                    "source_snapshot": {"availability": "captured", "base_fingerprint": "source-at-start"},
                },
            },
        },
    )
    artifact_id = failed["artifact"]["artifact_id"]
    agent_store.bind_session_engine(session["id"], engine="storyide-agent-core")
    agent_store.save_history_envelope(
        session_id=session["id"],
        schema_version=1,
        source_engine="pydantic-ai",
        engine_id="storyide-agent-core",
        status="migrated",
        reason="",
        payload={"messages": [{"role": "user", "content": "保留会话"}]},
    )

    # 两张**不在** `deletion_priority` 里的新表（HA05/HA03 加的）：项目清扫必须靠「把没登记的表
    # 也补进 ordered_tables」这一步才数得到它们 —— 少这一步，行会被外键级联带走，但删除报告里
    # 一个字都看不到（K11 描述的正是这种「报告漏账」）。
    agent_store.register_child_run(
        child_run_id="child-deletion-proof",
        parent_turn_id=turn["id"],
        parent_attempt_id=claimed["id"],
        parent_run_id=str(claimed["run_id"]),
        parent_task_id=turn["id"],
        spawn_identity="spawn-deletion-proof",
        call_id="call-deletion-proof",
        instruction="删除证明用的只读分析",
        budget_reserved=1.0,
    )
    from backend.agent_chapter_drafts import stage_chapter_draft_segment as _stage_segment

    _stage_segment(
        agent_store,
        project_id="alpha",
        session_id=session["id"],
        draft_id="draft-deletion-proof",
        chapter_id="chapter-deletion-proof",
        segment_index=1,
        content="删除证明用的分段。",
        current_revision_id="revision-deletion-proof",
        base_content_fingerprint="fingerprint-deletion-proof",
    )

    artifact = create_story_backup(project_store, tmp_path, tmp_path / "agent-backup.zip")
    with zipfile.ZipFile(artifact) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["counts"]["agent_v2_sessions"] == 1
    assert manifest["counts"]["agent_v2_turns"] == 1
    assert manifest["counts"]["agent_v2_artifacts"] == 1
    # 备份清单必须**数得出**这张表：少一行 envelope，恢复后的会话会静默换引擎。
    assert manifest["counts"]["agent_v2_history_envelopes"] == 1

    restored_root = tmp_path / "restored-alpha"
    restore_story_backup(artifact, restored_root, project_id="alpha")
    restored_store = AgentStore(StoryStateStore(restored_root, project_id="alpha"))
    restored_candidate = restored_store.get_artifact(artifact_id)
    assert restored_candidate is not None
    assert restored_candidate["content"] == "备份应保留的可见残稿。"
    assert restored_candidate["incomplete"] is True
    assert restored_candidate["applicable"] is False
    assert restored_candidate["source_manifest"]["recovery"]["source_snapshot"]["base_fingerprint"] == "source-at-start"

    from backend.project_context import ProjectContextRegistry
    from backend.project_service import delete_project

    runtime = SimpleNamespace(
        project_id="default",
        config={"storage": {"notes_dir": str(tmp_path)}},
        project_contexts=ProjectContextRegistry(default_project_id="default"),
    )
    deleted = delete_project(runtime, "alpha", {"confirm": True})
    assert deleted["deleted_rows"]["agent_v2_sessions"] == 1
    assert deleted["deleted_rows"]["agent_v2_artifacts"] == 1
    # 独立 Agent 数据库逐表清理，历史信封的直接删除数也进入总账。
    assert deleted["deleted_rows"]["agent_v2_history_envelopes"] == 1
    # 未登记进 `deletion_priority` 的表也要进总账（否则「删了多少」这份报告会静默漏账）。
    assert deleted["deleted_rows"]["agent_v2_child_runs"] == 1
    assert deleted["deleted_rows"]["agent_v2_chapter_draft_segments"] == 1
    with sqlite3.connect(project_store.agent_db_path) as connection:
        for table in ("agent_v2_sessions", "agent_v2_turns", "agent_v2_attempts", "agent_v2_artifacts", "agent_v2_history_envelopes"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table} WHERE project_id = 'alpha'").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM agent_v2_history_envelopes").fetchone()[0] == 0
