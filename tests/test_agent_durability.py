"""Durable Agent v2 attempt, interaction, and workspace safety contracts."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import zipfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import BaseModel
from pydantic_ai import CancellationToken
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.test import TestModel

from backend.agent_service import AgentService
from backend.agent_store import AgentConflict, AgentExpired, AgentStore
from backend.agent_tools import (
    AgentToolContext,
    AgentToolRegistry,
    ToolDefinition,
    _tool_args_hash,
    build_story_tool_registry,
)
from backend.story_backup import create_story_backup
from backend.story_state import StoryStateStore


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
        model_factory=lambda _request: TestModel(call_tools=[], custom_output_text="重启后回答"),
        registry_factory=lambda: AgentToolRegistry(),
    )
    session = first.create_session("alpha")
    queued = first._store("alpha").create_turn(
        session["id"], request_id="restart-queued", prompt="继续", provider="fake"
    )

    second = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        model_factory=lambda _request: TestModel(call_tools=[], custom_output_text="重启后回答"),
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
    async def mutate(_context, args: _MutationArgs):
        calls.append(args.value)
        return {"applied": True, "value": args.value}

    return AgentToolRegistry(
        [
            ToolDefinition(
                name="mutate_story",
                description="Make one reviewable test mutation.",
                args_model=_MutationArgs,
                category="test.mutate",
                access="mutate",
                requires_approval=True,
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
        model_factory=lambda _request: TestModel(call_tools=["mutate_story"], custom_output_text="已完成"),
        registry_factory=factory,
    )
    session = first.create_session("alpha")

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

    second = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        model_factory=lambda _request: TestModel(call_tools=["mutate_story"], custom_output_text="已完成"),
        registry_factory=factory,
    )
    persisted = second.timeline("alpha", session["id"])["turns"][0]
    assert persisted["pending_interaction"]["items"][0]["tool_call_id"] == item["tool_call_id"]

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
    assert calls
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
        model_factory=lambda _request: TestModel(call_tools=[], custom_output_text="已恢复继续"),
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
    with pytest.raises(AgentConflict):
        _run(service.retry("alpha", session["id"], turn["id"]))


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
    with story_store._connect() as connection:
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


def test_history_trimming_keeps_complete_tool_call_groups(monkeypatch):
    import backend.agent_service as agent_service

    monkeypatch.setattr(agent_service, "MAX_SESSION_HISTORY_MESSAGES", 8)
    history = [
        ModelRequest(parts=[UserPromptPart(content="prompt-0")]),
        ModelResponse(parts=[ToolCallPart(tool_name="search_story", args={}, tool_call_id="call-0")]),
        ModelRequest(parts=[ToolReturnPart(tool_name="search_story", content={"index": 0}, tool_call_id="call-0")]),
        ModelResponse(parts=[TextPart(content="answer-0")]),
        ModelRequest(parts=[UserPromptPart(content="prompt-1")]),
        ModelResponse(parts=[ToolCallPart(tool_name="search_story", args={}, tool_call_id="call-1a")]),
        ModelRequest(parts=[ToolReturnPart(tool_name="search_story", content={"index": 1}, tool_call_id="call-1a")]),
        ModelResponse(parts=[ToolCallPart(tool_name="search_story", args={}, tool_call_id="call-1b")]),
        ModelRequest(parts=[ToolReturnPart(tool_name="search_story", content={"index": 1}, tool_call_id="call-1b")]),
        ModelResponse(parts=[TextPart(content="answer-1")]),
        ModelRequest(parts=[UserPromptPart(content="prompt-2")]),
        ModelResponse(parts=[ToolCallPart(tool_name="search_story", args={}, tool_call_id="call-2")]),
        ModelRequest(parts=[ToolReturnPart(tool_name="search_story", content={"index": 2}, tool_call_id="call-2")]),
        ModelResponse(parts=[TextPart(content="answer-2")]),
    ]

    trimmed = AgentService._bounded_history(history)
    assert trimmed
    assert getattr(trimmed[0], "parts", [])[0].part_kind == "user-prompt"
    dumped = json.dumps(AgentService._history_json(trimmed), ensure_ascii=False)
    assert "call-0" not in dumped
    assert "call-1a" not in dumped
    assert "call-1b" not in dumped
    assert "call-2" in dumped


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
        f"cat {outside}",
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
    tool = next(item for item in registry.model_tools() if item.name == "write_file")
    with pytest.raises(Exception, match="hash|changed|preview"):
        _run(tool.function(SimpleNamespace(deps=bound_context, tool_call_id="call-write"), **raw_args))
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
    )
    registry = build_story_tool_registry()
    raw_args = {"path": "draft.md", "content": "after"}
    preview = {**registry.preview_call("write_file", context, raw_args, operation_id="unknown-result"), "after_hash": "stale"}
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
    tool = next(item for item in registry.model_tools() if item.name == "write_file")
    with pytest.raises(Exception, match="result does not match"):
        _run(tool.function(SimpleNamespace(deps=bound_context, tool_call_id="call-write"), **raw_args))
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

    tool = next(item for item in registry.model_tools() if item.name == "stage_entity_change")
    result = _run(
        tool.function(SimpleNamespace(deps=bound_context, tool_call_id="call-entity"), **raw_args)
    )

    assert result["status"] == "committed"
    assert story_store.get_entity(entity["id"])["summary"] == "灯塔守望者"
    assert story_store.list_proposals()[0]["status"] == "committed"
    assert story_store.list_commits()[0]["author"] == "agent-authorized"


def test_agent_v2_rows_are_backed_up_and_removed_with_the_project(tmp_path):
    catalog = StoryStateStore(tmp_path, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id="alpha", name="Alpha story")
    project_store = StoryStateStore(tmp_path, project_id="alpha")
    agent_store = AgentStore(project_store)
    session = agent_store.create_session()
    agent_store.create_turn(session["id"], request_id="backup-agent", prompt="保留会话")

    artifact = create_story_backup(project_store, tmp_path, tmp_path / "agent-backup.zip")
    with zipfile.ZipFile(artifact) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["counts"]["agent_v2_sessions"] == 1
    assert manifest["counts"]["agent_v2_turns"] == 1

    deleted = catalog.delete_project("alpha")
    assert deleted["deleted_rows"]["agent_v2_sessions"] == 1
    with sqlite3.connect(project_store.db_path) as connection:
        for table in ("agent_v2_sessions", "agent_v2_turns", "agent_v2_attempts"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table} WHERE project_id = 'alpha'").fetchone()[0] == 0
