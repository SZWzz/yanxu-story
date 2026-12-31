"""Phase 2 (Step B: Items 6-8) focused regression tests for subagent lifecycle."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from backend.agent_child_policy import (
    CHILD_PROFILE_READONLY,
    DELEGATION_TOOLS,
    normalize_child_options,
)
from backend.agent_child_runner import ReadonlyChildRunner
from backend.agent_child_scope import build_scope_fact
from backend.agent_contracts import public_child_run
from backend.agent_core.types import (
    AssistantMessage,
    Model,
    StopReason,
    SystemMessage,
    TextContent,
    ToolCall,
    ToolResultMessage,
    Usage,
    UserMessage,
    message_to_json,
)
from backend.agent_harness import canonical_instructions_for_fingerprint
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tool_routing import ROUTING_CAPABILITIES, validate_routing_catalog
from backend.agent_tool_schemas import (
    ContinueChildRunArgs,
    DelegateReadonlyAnalysisArgs,
    DelegateStagedTaskArgs,
    ManageSubagentsArgs,
    SendSubagentMessageArgs,
)
from backend.agent_tools import (
    AgentToolContext,
    ToolDeferred,
    ToolRejected,
    build_story_tool_registry,
)
from backend.licensing_gate import TOOL_FEATURES
from backend.story_state import StoryStateStore


def _run(coro: Any) -> Any:
    return asyncio.run(asyncio.wait_for(coro, timeout=15))


class _FakeEventStream:
    def __init__(self, message: AssistantMessage) -> None:
        self._message = message

    def __aiter__(self):
        async def _gen():
            yield {"type": "done", "reason": self._message.stop_reason, "message": self._message}

        return _gen()

    async def result(self) -> AssistantMessage:
        return self._message


def _assistant_text(text: str) -> AssistantMessage:
    return AssistantMessage(
        content=[TextContent(text=text)],
        api="openai-completions",
        provider="fixture",
        model="fixture-model",
        usage=Usage(input=10, output=10, total_tokens=20),
        stop_reason=StopReason.STOP,
    )


def _assistant_tool_call(call_id: str, name: str, args: dict[str, Any]) -> AssistantMessage:
    return AssistantMessage(
        content=[ToolCall(id=call_id, name=name, arguments=args)],
        api="openai-completions",
        provider="fixture",
        model="fixture-model",
        usage=Usage(input=10, output=10, total_tokens=20),
        stop_reason=StopReason.TOOL_USE,
    )


def _tool_result(call_id: str, name: str, text: str) -> ToolResultMessage:
    return ToolResultMessage(
        tool_call_id=call_id,
        tool_name=name,
        content=[TextContent(text=text)],
        is_error=False,
    )


def _seed_env(tmp_path: Path, *, stream_fn_factory: Any = None):
    vault = tmp_path / "vault"
    notes = tmp_path / "notes"
    vault.mkdir(parents=True, exist_ok=True)
    notes.mkdir(parents=True, exist_ok=True)
    story = StoryStateStore(vault, project_id="alpha")
    journal = AgentStore(story)
    service = AgentService(
        lambda _pid: story,
        lambda _pid: notes,
        stream_fn_factory=stream_fn_factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    return story, journal, service, notes


def _seed_turn(journal: AgentStore, *, request_id: str = "req-1", scope_context: dict[str, Any] | None = None):
    ctx = dict(scope_context or {"scope": "author"})
    session = journal.create_session(title="Step B Test", context=ctx)
    turn = journal.create_turn(
        session["id"],
        request_id=request_id,
        prompt="Parent prompt",
        context=ctx,
        provider="fixture",
        model="fixture-model",
        reasoning_effort="none",
        config={"provider": "fixture", "model": "fixture-model", "reasoning_effort": "none"},
    )
    attempt = journal.get_attempt(str(turn["current_attempt_id"]))
    assert attempt is not None
    return session, turn, attempt


def _make_author_context(
    story: StoryStateStore,
    journal: AgentStore,
    notes: Path,
    session: dict[str, Any],
    turn: dict[str, Any],
    attempt: dict[str, Any],
    *,
    tool_call_id: str = "call-1",
    model_action_id: str = "act-1",
    child_delegator: Any = None,
    scope_context: dict[str, Any] | None = None,
) -> AgentToolContext:
    return AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=str(attempt["run_id"]),
        attempt_id=str(attempt["id"]),
        store=story,
        agent_store=journal,
        notes_root=notes,
        workspace_root=notes,
        authorization_mode="auto",
        context_snapshot=dict(scope_context or {"scope": "author"}),
        tool_call_id=tool_call_id,
        model_action_id=model_action_id,
        child_delegator=child_delegator,
    )


def _archive_messages(
    journal: AgentStore,
    child_run_id: str,
    attempt_id: str,
    worker_id: str,
    lease_token: str,
    messages: list[Any],
) -> None:
    import hashlib
    import json

    entries = []
    for idx, msg in enumerate(messages):
        payload = message_to_json(msg)
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        entries.append(
            {
                "entry_id": f"childmsg:{idx}:{digest[:20]}",
                "sequence": idx + 1,
                "role": str(payload.get("role") or ""),
                "tool_call_id": str(payload.get("tool_call_id") or ""),
                "message": payload,
                "payload_bytes": raw,
                "payload_sha256": digest,
            }
        )
    journal.append_child_transcript_entries(
        child_run_id,
        attempt_id=attempt_id,
        worker_id=worker_id,
        lease_token=lease_token,
        entries=entries,
        complete=True,
    )


def test_step_b_tools_registered_gated_and_routed():
    assert "send_subagent_message" in DELEGATION_TOOLS
    assert "manage_subagents" in DELEGATION_TOOLS
    assert TOOL_FEATURES["send_subagent_message"] == "agent.child_runs"
    assert TOOL_FEATURES["manage_subagents"] == "agent.child_runs"
    delegation_cap = next(c for c in ROUTING_CAPABILITIES if c.id == "agent.delegation")
    assert "send_subagent_message" in delegation_cap.tool_names
    assert "manage_subagents" in delegation_cap.tool_names
    validate_routing_catalog()

    registry = build_story_tool_registry()
    defs = {d.name: d for d in registry.definitions()}
    for name in ("send_subagent_message", "manage_subagents"):
        assert name in defs
        assert defs[name].access == "read"
        assert defs[name].category == "agent.delegation"
        assert defs[name].sequential is True

    # Default wait=True preserves backward compatibility
    assert DelegateReadonlyAnalysisArgs(instruction="check").wait is True
    assert DelegateStagedTaskArgs(instruction="draft").wait is True
    assert ContinueChildRunArgs(child_run_id="c1", instruction="more").wait is True
    assert SendSubagentMessageArgs(child_run_id="c1", message="hi").wait is False
    with pytest.raises(ValueError):
        ManageSubagentsArgs(action="cancel", child_run_ids=[])


@pytest.mark.parametrize("parent_seconds", [None, 600])
def test_late_delegation_and_followup_get_their_own_clock_without_extending_parent_or_replay(
    tmp_path: Path, monkeypatch, parent_seconds: int | None,
):
    from backend import agent_service_children

    story, journal, service, notes = _seed_env(tmp_path)
    service.agent_run_deadline_seconds = parent_seconds
    service.child_deadline_seconds = 300
    session, turn, attempt = _seed_turn(journal)
    started = datetime.fromisoformat(attempt["created_at"]).astimezone(timezone.utc)
    now = started

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(agent_service_children, "datetime", Clock)
    delegator = service._child_delegator_for_run(
        project_id="alpha",
        session_id=session["id"],
        store=journal,
        context=_make_author_context(story, journal, notes, session, turn, attempt),
        registry=build_story_tool_registry(),
        settings={},
        provider="fixture",
    )
    # Prepare the delegate before the parent begins, but only call it after a long analysis.
    now += timedelta(seconds=500)
    request = {"instruction": "核对", "call_id": "check", "model_action_id": "step-1"}
    child_id = _run(delegator.start(request))["child_run_id"]
    deadline = started + timedelta(seconds=parent_seconds or 800)
    assert datetime.fromisoformat(journal.get_child_run(child_id)["deadline_at"]) == deadline

    now += timedelta(seconds=30)
    assert _run(delegator.start(request))["child_run_id"] == child_id
    assert datetime.fromisoformat(journal.get_child_run(child_id)["deadline_at"]) == deadline
    journal.update_child_run(child_id, status="succeeded", result={"findings": "结论", "sources": []})
    followup = _run(delegator.continue_from({
        "child_run_id": child_id, "instruction": "再核对", "call_id": "again", "model_action_id": "step-2",
    }))
    followup_deadline = journal.get_child_run(followup["child_run_id"])["deadline_at"]
    assert datetime.fromisoformat(followup_deadline) == started + timedelta(seconds=parent_seconds or 830)


def test_load_continuation_messages_sanitizes_tool_pairs_and_caps(tmp_path: Path):
    story, journal, service, notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    ctx = _make_author_context(story, journal, notes, session, turn, attempt)
    runner = service._child_delegator_for_run(
        project_id="alpha",
        session_id=session["id"],
        store=journal,
        context=ctx,
        registry=build_story_tool_registry(),
        settings={},
        provider="fixture",
    )

    started = _run(
        runner.start(
            {
                "profile": CHILD_PROFILE_READONLY,
                "instruction": "initial task",
                "budget": 6,
                "call_id": "call-orig",
                "model_action_id": "act-orig",
            }
        )
    )
    cid = started["child_run_id"]
    claimed = journal.claim_child_attempt(cid, worker_id="w1")
    assert claimed is not None
    att = claimed["attempt"]

    # Include: system (dropped), user, dangling toolResult (dropped),
    # valid assistant toolCall + matching toolResult (kept),
    # trailing incomplete assistant toolCall (dropped).
    _archive_messages(
        journal,
        cid,
        att["attempt_id"],
        "w1",
        att["lease_token"],
        [
            SystemMessage(content="old system"),
            UserMessage(content="First task"),
            _tool_result("orphan-call", "get_story_rules", "should be dropped"),
            _assistant_tool_call("pair-1", "get_story_rules", {"modules": []}),
            _tool_result("pair-1", "get_story_rules", "rule body"),
            _assistant_text("First conclusion"),
            _assistant_tool_call("trailing-orphan", "list_chapters", {}),
        ],
    )

    replayed = runner._load_continuation_messages(cid)
    roles = [getattr(m, "role", None) for m in replayed]
    assert roles == ["user", "assistant", "toolResult", "assistant"]
    assert replayed[0].content == "First task"
    assert replayed[2].tool_call_id == "pair-1"
    assert replayed[3].content[0].text == "First conclusion"

    # Capping preserves first user message and never starts tail on a toolResult
    journal.update_child_run(cid, status="succeeded", result={"findings": "ok", "sources": []})
    long_history: list[Any] = [UserMessage(content="Root question")]
    for i in range(10):
        long_history.append(_assistant_tool_call(f"tc-{i}", "get_story_rules", {"i": i}))
        long_history.append(_tool_result(f"tc-{i}", "get_story_rules", f"res-{i}"))
    # Archive a second attempt with long history
    cid2 = _run(
        runner.start(
            {
                "profile": CHILD_PROFILE_READONLY,
                "instruction": "long task",
                "budget": 6,
                "call_id": "call-long",
                "model_action_id": "act-long",
            }
        )
    )["child_run_id"]
    claimed2 = journal.claim_child_attempt(cid2, worker_id="w2")
    assert claimed2 is not None
    att2 = claimed2["attempt"]
    _archive_messages(journal, cid2, att2["attempt_id"], "w2", att2["lease_token"], long_history)
    capped = runner._load_continuation_messages(cid2, max_messages=6)
    assert len(capped) <= 6
    assert capped[0].role == "user"
    assert capped[0].content == "Root question"
    assert capped[1].role != "toolResult"


def test_continuation_replays_native_messages_and_falls_back_when_archive_empty(tmp_path: Path):
    captured_calls: list[list[Any]] = []

    def _stub_stream(model, context, options=None):
        captured_calls.append(list(getattr(context, "messages", ()) or ()))
        return _FakeEventStream(
            _assistant_text('{"completion":"complete","summary":"follow-up done"}\nFollow-up findings')
        )

    story, journal, service, notes = _seed_env(
        tmp_path, stream_fn_factory=lambda *args, **kwargs: _stub_stream
    )
    session, turn, attempt = _seed_turn(journal)
    ctx = _make_author_context(story, journal, notes, session, turn, attempt)
    registry = build_story_tool_registry()
    delegator = service._child_delegator_for_run(
        project_id="alpha",
        session_id=session["id"],
        store=journal,
        context=ctx,
        registry=registry,
        settings={},
        provider="fixture",
    )

    # First child with RB01 archive
    c1 = _run(
        delegator.start(
            {
                "profile": CHILD_PROFILE_READONLY,
                "instruction": "Original analysis",
                "budget": 4,
                "call_id": "call-c1",
                "model_action_id": "act-c1",
            }
        )
    )["child_run_id"]
    claimed = journal.claim_child_attempt(c1, worker_id="w1")
    assert claimed is not None
    att1 = claimed["attempt"]
    _archive_messages(
        journal,
        c1,
        att1["attempt_id"],
        "w1",
        att1["lease_token"],
        [
            SystemMessage(content="sys"),
            UserMessage(content="Original analysis"),
            _assistant_tool_call("tc-orig", "get_story_rules", {}),
            _tool_result("tc-orig", "get_story_rules", "PRIOR_TOOL_SENTINEL"),
            _assistant_text("Original conclusion"),
        ],
    )
    journal.complete_child_attempt(
        att1["attempt_id"],
        worker_id="w1",
        lease_token=att1["lease_token"],
        status="succeeded",
        result={"findings": "Original conclusion", "sources": []},
    )

    # Continue c1 -> should replay native AssistantMessage/ToolResultMessage, NOT flattened dump
    c2 = _run(
        delegator.continue_from(
            {
                "child_run_id": c1,
                "instruction": "Follow up question",
                "budget": 4,
                "call_id": "call-c2",
                "model_action_id": "act-c2",
            }
        )
    )["child_run_id"]
    _run(service.run_pending_child_runs("alpha"))

    assert len(captured_calls) == 1
    msgs = captured_calls[0]
    assert any(getattr(m, "role", None) == "toolResult" and getattr(m, "tool_call_id", "") == "tc-orig" for m in msgs)
    last_user = [m for m in msgs if getattr(m, "role", None) == "user"][-1]
    assert "此前子任务 RB01 归档摘录" not in str(last_user.content)
    assert "Follow up question" in str(last_user.content)

    # Second child WITHOUT RB01 archive (legacy fallback)
    c3 = _run(
        delegator.start(
            {
                "profile": CHILD_PROFILE_READONLY,
                "instruction": "Legacy analysis",
                "budget": 4,
                "call_id": "call-c3",
                "model_action_id": "act-c3",
            }
        )
    )["child_run_id"]
    journal.update_child_run(
        c3, status="succeeded", result={"findings": "LEGACY_SUMMARY_TEXT", "sources": []}
    )
    _run(
        delegator.continue_from(
            {
                "child_run_id": c3,
                "instruction": "Follow up legacy",
                "budget": 4,
                "call_id": "call-c4",
                "model_action_id": "act-c4",
            }
        )
    )
    _run(service.run_pending_child_runs("alpha"))
    assert len(captured_calls) == 2
    legacy_user = [m for m in captured_calls[1] if getattr(m, "role", None) == "user"][-1]
    assert "LEGACY_SUMMARY_TEXT" in str(legacy_user.content)


def test_continuation_chain_does_not_burn_sibling_slots_but_has_safety_cap(tmp_path: Path):
    story, journal, _service, _notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal)

    # Root 1 & Root 2 fill max_children=2
    for i in (1, 2):
        row, created, refused, _ = journal.register_child_run_admitted(
            child_run_id=f"root_{i}",
            parent_turn_id=turn["id"],
            parent_attempt_id=attempt["id"],
            parent_run_id=attempt["run_id"],
            parent_task_id=turn["id"],
            spawn_identity=f"spawn-root-{i}",
            call_id=f"call-root-{i}",
            instruction=f"root {i}",
            max_children=2,
            budget_reserved=2,
            budget_requested=2,
        )
        assert created is True and refused == "" and row["child_run_id"] == f"root_{i}"

    # Root 3 is refused because sibling slots are full
    _, created, refused, _ = journal.register_child_run_admitted(
        child_run_id="root_3",
        parent_turn_id=turn["id"],
        parent_attempt_id=attempt["id"],
        parent_run_id=attempt["run_id"],
        parent_task_id=turn["id"],
        spawn_identity="spawn-root-3",
        call_id="call-root-3",
        instruction="root 3",
        max_children=2,
        budget_reserved=2,
        budget_requested=2,
    )
    assert created is False and refused == "too-many-children-for-parent"

    # Continuations allowed up to max_children * 3 = 6 total rows (4 continuations on top of 2 roots)
    for i in range(1, 5):
        row, created, refused, _ = journal.register_child_run_admitted(
            child_run_id=f"cont_{i}",
            parent_turn_id=turn["id"],
            parent_attempt_id=attempt["id"],
            parent_run_id=attempt["run_id"],
            parent_task_id=turn["id"],
            spawn_identity=f"spawn-cont-{i}",
            call_id=f"call-cont-{i}",
            instruction=f"cont {i}",
            options={"continued_from_child_run_id": "root_1"},
            max_children=2,
            budget_reserved=2,
            budget_requested=2,
        )
        assert created is True and refused == "", f"cont_{i} unexpectedly refused: {refused}"

    # 7th total row (5th continuation) hits safety cap max_children * 3 = 6
    _, created, refused, _ = journal.register_child_run_admitted(
        child_run_id="cont_5",
        parent_turn_id=turn["id"],
        parent_attempt_id=attempt["id"],
        parent_run_id=attempt["run_id"],
        parent_task_id=turn["id"],
        spawn_identity="spawn-cont-5",
        call_id="call-cont-5",
        instruction="cont 5",
        options={"continued_from_child_run_id": "root_1"},
        max_children=2,
        budget_reserved=2,
        budget_requested=2,
    )
    assert created is False and refused == "too-many-children-for-parent"


def test_inbox_atomic_steering_and_send_subagent_message_tool(tmp_path: Path):
    story, journal, service, notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    other_session, other_turn, other_attempt = _seed_turn(journal, request_id="req-other")
    registry = build_story_tool_registry()

    row, _, _, _ = journal.register_child_run_admitted(
        child_run_id="child_active",
        parent_turn_id=turn["id"],
        parent_attempt_id=attempt["id"],
        parent_run_id=attempt["run_id"],
        parent_task_id=turn["id"],
        spawn_identity="spawn-active",
        call_id="call-active",
        instruction="initial",
        budget_reserved=4,
        budget_requested=4,
        scope_fact={"scope": "author", "fingerprint": "fp-author"},
    )
    assert row["child_run_id"] == "child_active"

    # Enqueue steering message; replay of exact same spawn identity must NOT conflict
    delivered = journal.enqueue_child_message("child_active", "Focus on chapter 2", sender="parent")
    assert delivered["status"] == "delivered"
    assert delivered["mode"] == "mid_run_steering"
    replay_row, replay_created, replay_refused, _ = journal.register_child_run_admitted(
        child_run_id="child_active_dup",
        parent_turn_id=turn["id"],
        parent_attempt_id=attempt["id"],
        parent_run_id=attempt["run_id"],
        parent_task_id=turn["id"],
        spawn_identity="spawn-active",
        call_id="call-active",
        instruction="initial",
        budget_reserved=4,
        budget_requested=4,
        scope_fact={"scope": "author", "fingerprint": "fp-author"},
    )
    assert replay_created is False and replay_refused == ""
    assert replay_row["child_run_id"] == "child_active"

    # Consume once returns message; second consume returns []
    consumed = journal.consume_child_messages("child_active")
    assert len(consumed) == 1 and consumed[0]["content"] == "Focus on chapter 2"
    assert journal.consume_child_messages("child_active") == []

    # Full cap refusal (16 max)
    for i in range(15):
        res = journal.enqueue_child_message("child_active", f"msg-{i}")
        assert res["status"] == "delivered"
    overflow = journal.enqueue_child_message("child_active", "msg-overflow")
    assert overflow["status"] == "refused" and overflow["code"] == "child-inbox-full"

    # send_subagent_message tool handler checks
    ctx = _make_author_context(story, journal, notes, session, turn, attempt)
    delegator = service._child_delegator_for_run(
        project_id="alpha",
        session_id=session["id"],
        store=journal,
        context=ctx,
        registry=registry,
        settings={},
        provider="fixture",
    )
    ctx_with_delegator = _make_author_context(
        story, journal, notes, session, turn, attempt, child_delegator=delegator, tool_call_id="call-send"
    )
    send_handler = registry.get("send_subagent_message").handler

    # Cross-session child refused
    journal.register_child_run_admitted(
        child_run_id="child_other_session",
        parent_turn_id=other_turn["id"],
        parent_attempt_id=other_attempt["id"],
        parent_run_id=other_attempt["run_id"],
        parent_task_id=other_turn["id"],
        spawn_identity="spawn-other",
        call_id="call-other",
        instruction="other",
        budget_reserved=2,
        budget_requested=2,
    )
    with pytest.raises(ToolRejected):
        _run(send_handler(ctx_with_delegator, SendSubagentMessageArgs(child_run_id="child_other_session", message="hi")))

    # Inside child run refused (max_depth=1)
    child_ctx = _make_author_context(
        story, journal, notes, session, turn, attempt,
        scope_context={"scope": "author", "_child_artifact_scope": {"child_run_id": "x"}},
    )
    with pytest.raises(ToolRejected):
        _run(send_handler(child_ctx, SendSubagentMessageArgs(child_run_id="child_active", message="hi")))

    # Cancelled child refused
    journal.cancel_child_run("child_active", error_code="author_cancelled")
    with pytest.raises(ToolRejected):
        _run(send_handler(ctx_with_delegator, SendSubagentMessageArgs(child_run_id="child_active", message="wake?")))

    # Active child receives mid_run_steering immediately (no ToolDeferred)
    c_steer = _run(
        delegator.start(
            {
                "profile": CHILD_PROFILE_READONLY,
                "instruction": "steer target",
                "budget": 4,
                "call_id": "call-steer",
                "model_action_id": "act-steer",
            }
        )
    )["child_run_id"]
    sent_active = _run(
        send_handler(ctx_with_delegator, SendSubagentMessageArgs(child_run_id=c_steer, message="check dates too"))
    )
    assert sent_active["status"] == "delivered"
    assert sent_active["mode"] == "mid_run_steering"
    assert sent_active["child_run_id"] == c_steer

    # Terminal child (succeeded) seamlessly continues (wait=False -> background dispatched, wait=True -> ToolDeferred)
    journal.update_child_run(c_steer, status="succeeded", result={"findings": "done", "sources": []})
    bg_cont = _run(
        send_handler(
            ctx_with_delegator,
            SendSubagentMessageArgs(child_run_id=c_steer, message="dig deeper", wait=False),
        )
    )
    assert bg_cont["status"] == "dispatched"
    assert bg_cont["execution_mode"] == "background"
    assert bg_cont["continued_from_child_run_id"] == c_steer

    ctx_sync = _make_author_context(
        story, journal, notes, session, turn, attempt, child_delegator=delegator, tool_call_id="call-send-sync"
    )
    with pytest.raises(ToolDeferred):
        _run(
            send_handler(
                ctx_sync,
                SendSubagentMessageArgs(child_run_id=c_steer, message="dig deeper sync", wait=True),
            )
        )


def test_mid_run_steering_injected_into_next_model_turn(tmp_path: Path):
    turn_messages: list[list[Any]] = []
    progress_events: list[dict[str, Any]] = []
    child_id_holder: dict[str, str] = {}

    story, journal, service, notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal)

    def _steering_stream(model, context, options=None):
        msgs = list(getattr(context, "messages", ()) or ())
        turn_messages.append(msgs)
        if len(turn_messages) == 1:
            # Enqueue steering message during turn 1 (before turn_hook runs!)
            journal.enqueue_child_message(child_id_holder["id"], "Also verify protagonist age")
            return _FakeEventStream(_assistant_tool_call("tc-1", "get_story_rules", {"modules": []}))
        return _FakeEventStream(
            _assistant_text('{"completion":"complete","summary":"checked both"}\nDone with age check')
        )

    ctx = _make_author_context(story, journal, notes, session, turn, attempt)
    registry = build_story_tool_registry()
    runner = ReadonlyChildRunner(
        registry=registry,
        journal=journal,
        story_store=story,
        notes_root=notes,
        stream_fn=_steering_stream,
        model=Model(id="fixture-model", provider="fixture", context_window=64_000, max_output_tokens=2048),
        parent_context=ctx,
        scope_fact=build_scope_fact({"scope": "author"}),
        scope_refs=(),
        parent_remaining_budget=10.0,
        visible_tool_names=("get_story_rules",),
        child_run_id_factory=lambda: "child_steer_live",
        call_id="call-live",
        model_action_id="act-live",
        on_progress=lambda payload: progress_events.append(dict(payload)),
    )
    started = _run(
        runner.start(
            {
                "profile": CHILD_PROFILE_READONLY,
                "instruction": "Check chapter continuity",
                "tools": ["get_story_rules"],
                "budget": 4,
            }
        )
    )
    child_id_holder["id"] = started["child_run_id"]
    result = _run(runner.execute(started["child_run_id"]))
    assert result["status"] == "succeeded"
    assert len(turn_messages) >= 2
    assert any(
        getattr(m, "role", None) == "user" and "[父代理补充指令]" in str(getattr(m, "content", ""))
        and "Also verify protagonist age" in str(getattr(m, "content", ""))
        for m in turn_messages[1]
    )
    assert any(ev.get("activity") == "协作助手已收到主任务的补充说明。" for ev in progress_events)


def test_manage_subagents_list_cancel_cancel_all_and_isolation(tmp_path: Path):
    story, journal, service, notes = _seed_env(tmp_path)
    service.schedule_child_driver = lambda _pid: None
    session, turn, attempt = _seed_turn(journal, request_id="req-a")
    other_session, other_turn, other_attempt = _seed_turn(journal, request_id="req-b")
    registry = build_story_tool_registry()
    ctx = _make_author_context(story, journal, notes, session, turn, attempt)
    delegator = service._child_delegator_for_run(
        project_id="alpha",
        session_id=session["id"],
        store=journal,
        context=ctx,
        registry=registry,
        settings={},
        provider="fixture",
    )
    ctx_a = _make_author_context(
        story, journal, notes, session, turn, attempt, child_delegator=delegator
    )
    manage_handler = registry.get("manage_subagents").handler

    c1 = _run(delegator.start({"profile": CHILD_PROFILE_READONLY, "instruction": "a1", "budget": 4, "call_id": "ca1", "model_action_id": "ma1"}))["child_run_id"]
    c2 = _run(delegator.start({"profile": CHILD_PROFILE_READONLY, "instruction": "a2", "budget": 4, "call_id": "ca2", "model_action_id": "ma2"}))["child_run_id"]
    c_done = _run(delegator.start({"profile": CHILD_PROFILE_READONLY, "instruction": "a3", "budget": 4, "call_id": "ca3", "model_action_id": "ma3"}))["child_run_id"]
    journal.update_child_run(c_done, status="succeeded", result={"findings": "ok", "sources": []})

    # Child in another session
    journal.register_child_run_admitted(
        child_run_id="child_b_only",
        parent_turn_id=other_turn["id"],
        parent_attempt_id=other_attempt["id"],
        parent_run_id=other_attempt["run_id"],
        parent_task_id=other_turn["id"],
        spawn_identity="spawn-b",
        call_id="cb1",
        instruction="b1",
        budget_reserved=2,
        budget_requested=2,
    )

    listed = _run(manage_handler(ctx_a, ManageSubagentsArgs(action="list")))
    listed_ids = {item["child_run_id"] for item in listed["subagents"]}
    assert listed_ids == {c1, c2, c_done}
    assert "child_b_only" not in listed_ids
    for item in listed["subagents"]:
        assert "spawn_identity" not in item
        assert "parent_run_id" not in item
        assert "run_id" not in item

    # cancel specific: active -> cancelled, terminal -> already_terminal, cross-session -> not_found
    cancelled = _run(
        manage_handler(
            ctx_a,
            ManageSubagentsArgs(action="cancel", child_run_ids=[c1, c_done, "child_b_only", "nonexistent"]),
        )
    )
    by_id = {r["child_run_id"]: r["outcome"] for r in cancelled["results"]}
    assert by_id == {
        c1: "cancelled",
        c_done: "already_terminal",
        "child_b_only": "not_found",
        "nonexistent": "not_found",
    }
    assert journal.get_child_run("child_b_only")["status"] == "planned"

    # cancel_all cancels remaining active in THIS session only
    cancelled_all = _run(manage_handler(ctx_a, ManageSubagentsArgs(action="cancel_all")))
    assert cancelled_all["cancelled_count"] == 1
    assert journal.get_child_run(c2)["status"] == "cancelled"
    assert journal.get_child_run("child_b_only")["status"] == "planned"

    # Refused inside child run
    child_ctx = _make_author_context(
        story, journal, notes, session, turn, attempt,
        scope_context={"scope": "author", "_child_artifact_scope": {"child_run_id": c1}},
    )
    with pytest.raises(ToolRejected):
        _run(manage_handler(child_ctx, ManageSubagentsArgs(action="list")))


def test_async_background_dispatch_and_idempotent_reactive_wakeup(tmp_path: Path):
    def _stub_stream(model, context, options=None):
        return _FakeEventStream(
            _assistant_text('{"completion":"complete","summary":"bg ok"}\nBACKGROUND_RESULT_BODY')
        )

    story, journal, service, notes = _seed_env(
        tmp_path, stream_fn_factory=lambda *args, **kwargs: _stub_stream
    )
    viewer = story.create_entity(kind="character", name="视角甲")["id"]
    chapter = story.create_chapter(title="第1章", note_path="c1.md", pov_entity_id=viewer)
    pos = story.create_position(label="开场", chapter_id=chapter["id"], ordinal=1)
    pov_scope = {
        "scope": "pov",
        "viewer_entity_id": viewer,
        "story_position_id": pos["id"],
        "reader_position_id": pos["id"],
        "chapter_id": chapter["id"],
    }
    session, turn, attempt = _seed_turn(journal, scope_context=pov_scope)
    registry = build_story_tool_registry()
    ctx = _make_author_context(story, journal, notes, session, turn, attempt, scope_context=pov_scope)
    delegator = service._child_delegator_for_run(
        project_id="alpha",
        session_id=session["id"],
        store=journal,
        context=ctx,
        registry=registry,
        settings={},
        provider="fixture",
    )
    scheduled: list[str] = []
    delegator.on_schedule_background = lambda: scheduled.append("scheduled")
    ctx_bg = _make_author_context(
        story, journal, notes, session, turn, attempt,
        child_delegator=delegator, scope_context=pov_scope, tool_call_id="call-bg-1",
    )
    delegate_handler = registry.get("delegate_readonly_analysis").handler

    # wait=False returns immediately without ToolDeferred
    dispatched = _run(
        delegate_handler(
            ctx_bg,
            DelegateReadonlyAnalysisArgs(
                instruction="Background scan",
                role="背景扫描员",
                subagent_type="",
                budget=4,
                wait=False,
            ),
        )
    )
    assert dispatched["status"] == "dispatched"
    assert dispatched["execution_mode"] == "background"
    assert scheduled == ["scheduled"]
    cid = dispatched["child_run_id"]

    # Public projection includes execution_mode & subagent_type without leaking internals
    row = journal.get_child_run(cid)
    pub = public_child_run({**row, "options": {**(row.get("options") or {}), "subagent_type": "auditor"}, "spawn_identity": "SECRET"})
    assert pub["execution_mode"] == "background"
    assert pub["subagent_type"] == "auditor"
    assert "spawn_identity" not in pub

    # Run pending child -> completes and wakes session once with preserved POV scope
    reports = _run(service.run_pending_child_runs("alpha"))
    assert len(reports) == 1
    assert reports[0]["parent"]["woke"] is True
    assert reports[0]["parent"]["mode"] == "background_wakeup"
    wakeup_turn_id = reports[0]["parent"]["wakeup_turn_id"]
    wakeup_turn = journal.get_turn(wakeup_turn_id)
    assert wakeup_turn is not None
    assert wakeup_turn["request_id"] == f"child-wakeup:{cid}"
    assert "[子代理完成通知]" in wakeup_turn["prompt"]
    assert "BACKGROUND_RESULT_BODY" in wakeup_turn["prompt"]
    assert wakeup_turn["context"]["trigger"] == "subagent_wakeup"
    assert wakeup_turn["context"]["scope"] == "pov"
    assert wakeup_turn["context"]["viewer_entity_id"] == viewer
    assert wakeup_turn["context"]["story_position_id"] == pos["id"]

    # Durable child_result event emitted on parent turn
    events = journal.list_events(session["id"])
    assert any(
        ev.get("type") == "child_result" and (ev.get("payload") or {}).get("child_run_id") == cid
        for ev in events
    )

    # list_unsettled_terminal_child_runs must NOT loop on background children
    assert journal.list_unsettled_terminal_child_runs() == []

    # Duplicate settlement is idempotent (no second wakeup turn)
    second = _run(service._settle_child_wait("alpha", journal, journal.get_child_run(cid), reports[0]["payload"]))
    assert second["woke"] is False
    assert second["idempotent"] is True

    # Author-cancelled background child must NOT wake session
    ctx_bg2 = _make_author_context(
        story, journal, notes, session, turn, attempt,
        child_delegator=delegator, scope_context=pov_scope, tool_call_id="call-bg-2",
    )
    dispatched2 = _run(
        delegate_handler(
            ctx_bg2,
            DelegateReadonlyAnalysisArgs(instruction="Cancel me", budget=4, wait=False),
        )
    )
    cid2 = dispatched2["child_run_id"]
    manage_handler = registry.get("manage_subagents").handler
    _run(manage_handler(ctx_bg2, ManageSubagentsArgs(action="cancel", child_run_ids=[cid2])))
    assert journal.find_turn_by_request(session["id"], f"child-wakeup:{cid2}") is None


def test_normalize_child_options_execution_mode():
    assert "execution_mode" not in normalize_child_options({"execution_mode": "sync"})
    assert normalize_child_options({"execution_mode": "background"})["execution_mode"] == "background"
    assert "execution_mode" not in normalize_child_options({"execution_mode": "bogus"})
    # Verify instructions fingerprint helper still callable
    assert isinstance(canonical_instructions_for_fingerprint({}), str)
