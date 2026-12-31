"""Final P0-P2 polish round (Items 1-5 backend) regression tests."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from backend.agent_child_policy import CHILD_PROFILE_READONLY
from backend.agent_child_runner import (
    READONLY_CHILD_INSTRUCTIONS,
    STAGED_CHILD_INSTRUCTIONS,
    ReadonlyChildRunner,
    child_result_inline_chars,
)
from backend.agent_contracts import public_child_run
from backend.agent_core.types import (
    AssistantMessage,
    Model,
    StopReason,
    SystemMessage,
    TextContent,
    ThinkingContent,
    ToolCall,
    ToolResultMessage,
    Usage,
    UserMessage,
    message_to_json,
)
from backend.agent_harness import canonical_instructions_for_fingerprint, instructions_for
from backend.agent_runtime.resume_messages import assemble_resume_messages
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolContext, build_story_tool_registry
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


def _seed_turn(
    journal: AgentStore,
    *,
    request_id: str = "req-1",
    scope_context: dict[str, Any] | None = None,
):
    ctx = dict(scope_context or {"scope": "author"})
    session = journal.create_session(title="Final Polish Test", context=ctx)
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


def _register_child(
    service: AgentService,
    story: StoryStateStore,
    journal: AgentStore,
    notes: Path,
    session: dict[str, Any],
    turn: dict[str, Any],
    attempt: dict[str, Any],
    *,
    call_id: str,
    instruction: str,
    role: str = "",
    execution_mode: str = "background",
) -> str:
    ctx = _make_author_context(
        story, journal, notes, session, turn, attempt, tool_call_id=call_id, model_action_id=f"act-{call_id}"
    )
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
                "instruction": instruction,
                "budget": 6,
                "call_id": call_id,
                "model_action_id": f"act-{call_id}",
                "role": role,
                "execution_mode": execution_mode,
            }
        )
    )
    assert started["status"] == "waiting", started
    return str(started["child_run_id"])


def _archive_messages(
    journal: AgentStore,
    child_run_id: str,
    attempt_id: str,
    worker_id: str,
    lease_token: str,
    messages: list[Any],
) -> None:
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


# ---------------------------------------------------------------------------
# Item 1 (P0): Wakeup coalescing for concurrent background children
# ---------------------------------------------------------------------------


def test_background_wakeup_coalesces_concurrent_children_and_respects_idempotency(tmp_path: Path):
    story, journal, service, notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal, scope_context={"scope": "pov", "pov_character_id": "char-1"})

    scheduled: list[str] = []
    service._schedule_turn = lambda _pid, _sid, t, **_kw: scheduled.append(str(t["id"]))  # type: ignore[method-assign]

    c1 = _register_child(service, story, journal, notes, session, turn, attempt, call_id="c1", instruction="Check A", role="A")
    c2 = _register_child(service, story, journal, notes, session, turn, attempt, call_id="c2", instruction="Check B", role="B")
    c3 = _register_child(service, story, journal, notes, session, turn, attempt, call_id="c3", instruction="Check C", role="C")

    row1 = journal.get_child_run(c1)
    row2 = journal.get_child_run(c2)
    row3 = journal.get_child_run(c3)
    assert row1 and row2 and row3

    res1 = _run(
        service._wake_session_for_background_child(
            "alpha",
            journal,
            row1,
            {"status": "succeeded", "completion": "complete", "findings": "Finding alpha"},
        )
    )
    assert res1["woke"] is True
    assert res1["coalesced"] is False
    assert res1["idempotent"] is False
    tid1 = res1["wakeup_turn_id"]
    assert len(scheduled) == 1

    # Second child arrives while wakeup turn is still queued -> MUST coalesce!
    res2 = _run(
        service._wake_session_for_background_child(
            "alpha",
            journal,
            row2,
            {"status": "succeeded", "completion": "complete", "findings": "Finding beta"},
        )
    )
    assert res2["woke"] is True
    assert res2["coalesced"] is True
    assert res2["idempotent"] is False
    assert res2["wakeup_turn_id"] == tid1
    assert len(scheduled) == 1  # not re-scheduled

    coalesced_turn = journal.get_turn(tid1)
    assert coalesced_turn is not None
    assert "Finding alpha" in coalesced_turn["prompt"]
    assert "Finding beta" in coalesced_turn["prompt"]
    ctx = coalesced_turn["context"]
    assert ctx["trigger"] == "subagent_wakeup"
    assert ctx["child_run_ids"] == [c1, c2]
    assert ctx["child_count"] == 2
    assert len(ctx["child_summaries"]) == 2
    assert ctx["scope"] == "pov"
    assert ctx["pov_character_id"] == "char-1"

    # Re-delivering c1 or c2 is strictly idempotent
    for cid, row in ((c1, row1), (c2, row2)):
        dup = _run(
            service._wake_session_for_background_child(
                "alpha",
                journal,
                row,
                {"status": "succeeded", "completion": "complete", "findings": "Duplicate"},
            )
        )
        assert dup["woke"] is False
        assert dup["idempotent"] is True
        assert dup["wakeup_turn_id"] == tid1

    # Parent turn received child_result events for both c1 and c2 (not duplicates)
    events = journal.list_events(session["id"])
    child_result_ids = [
        e["payload"]["child_run_id"]
        for e in events
        if e.get("type") == "child_result" and e.get("turn_id") == turn["id"]
    ]
    assert child_result_ids == [c1, c2]

    # Once the wakeup turn's attempt starts running, c3 MUST NOT mutate it
    attempt_id = str(coalesced_turn["current_attempt_id"])
    with journal._lock, journal._connect() as conn:
        conn.execute(
            "UPDATE agent_v2_attempts SET status = 'running' WHERE id = ? AND project_id = ?",
            (attempt_id, "alpha"),
        )
    res3 = _run(
        service._wake_session_for_background_child(
            "alpha",
            journal,
            row3,
            {"status": "succeeded", "completion": "complete", "findings": "Finding gamma"},
        )
    )
    assert res3["woke"] is True
    assert res3["coalesced"] is False
    assert res3["wakeup_turn_id"] != tid1
    assert len(scheduled) == 2

    # First wakeup turn was NOT mutated
    after_t1 = journal.get_turn(tid1)
    assert after_t1 is not None
    assert "Finding gamma" not in after_t1["prompt"]
    assert after_t1["context"]["child_run_ids"] == [c1, c2]


# ---------------------------------------------------------------------------
# Item 2 (P1): Persist <defined-subagents> visibility across turns/compaction
# ---------------------------------------------------------------------------


def test_defined_subagents_injected_and_stripped_from_fingerprint(tmp_path: Path):
    story, journal, _service, notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal)

    base_ctx = _make_author_context(story, journal, notes, session, turn, attempt)
    base_inst = instructions_for(base_ctx)
    assert "<defined-subagents>" not in base_inst

    defined_list = [
        {
            "name": f"reviewer-{i}",
            "description": f"Reviews aspect {i}",
            "system_prompt": "SECRET_INTERNAL_SYSTEM_PROMPT",
            "profile": "readonly-analysis",
            "model_tier": "fast",
            "tools": ["search_story_materials"],
        }
        for i in range(18)
    ]
    ctx_with_defs = _make_author_context(
        story,
        journal,
        notes,
        session,
        turn,
        attempt,
        scope_context={
            "scope": "author",
            "_team_collaboration_licensed": True,
            "_defined_subagents": defined_list,
        },
    )
    inst_with_defs = instructions_for(ctx_with_defs)
    assert "<defined-subagents>" in inst_with_defs
    assert "SECRET_INTERNAL_SYSTEM_PROMPT" not in inst_with_defs
    assert "reviewer-0" in inst_with_defs
    assert "reviewer-15" in inst_with_defs
    assert "reviewer-16" not in inst_with_defs  # capped at 16

    assert canonical_instructions_for_fingerprint(inst_with_defs) == canonical_instructions_for_fingerprint(base_inst)


# ---------------------------------------------------------------------------
# Item 3 (P1): Transcript endpoint + live progress in manage_subagents(list)
# ---------------------------------------------------------------------------


def test_read_child_transcript_projects_safe_steps_and_enforces_ownership(tmp_path: Path):
    story, journal, service, notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    child_id = _register_child(service, story, journal, notes, session, turn, attempt, call_id="tr-1", instruction="Audit ch1")

    claimed = journal.claim_child_attempt(child_id, worker_id="w1")
    assert claimed is not None
    c_attempt = claimed["attempt"]

    messages = [
        SystemMessage(content="TOP_SECRET_SYSTEM_INSTRUCTIONS"),
        UserMessage(content="Check chapter 1 for continuity."),
        AssistantMessage(
            content=[
                TextContent(text="I will search materials first."),
                ToolCall(id="tc-1", name="search_story_materials", arguments={"query": "lighthouse"}),
            ],
            api="openai-completions",
            provider="fixture",
            model="fixture-model",
            usage=Usage(input=5, output=5, total_tokens=10),
            stop_reason=StopReason.TOOL_USE,
        ),
        ToolResultMessage(
            tool_call_id="tc-1",
            tool_name="search_story_materials",
            content=[TextContent(text="Found lighthouse entry.")],
            details={"bounded_output": {"artifact_id": "sha256:abc123", "original_chars": 9000}},
            is_error=False,
        ),
        UserMessage(content="[父代理补充指令] Please also verify tide times."),
        _assistant_text("Verified continuity and tide times."),
    ]
    _archive_messages(journal, child_id, str(c_attempt["attempt_id"]), "w1", str(c_attempt["lease_token"]), messages)

    transcript = _run(service.read_child_transcript("alpha", session["id"], turn["id"], child_id, limit=50))
    assert transcript["child_run_id"] == child_id
    assert transcript["complete"] is True
    assert transcript["entry_count"] == len(messages)
    serialized = json.dumps(transcript, ensure_ascii=False)
    assert "TOP_SECRET_SYSTEM_INSTRUCTIONS" not in serialized

    kinds = [step["kind"] for step in transcript["steps"]]
    assert kinds == ["task", "assistant", "tool_call", "tool_result", "steering", "assistant"]
    assert transcript["thinking_count"] == 0
    assert transcript["tool_call_count"] == 1
    tool_call_step = transcript["steps"][2]
    assert tool_call_step["call_id"] == "tc-1"
    tool_res_step = transcript["steps"][3]
    assert tool_res_step["tool_name"] == "search_story_materials"
    assert tool_res_step["call_id"] == "tc-1"
    assert tool_res_step["is_error"] is False
    assert tool_res_step["artifact_ref"] == "sha256:abc123"

    # Limit cap enforced
    limited = _run(service.read_child_transcript("alpha", session["id"], turn["id"], child_id, limit=2))
    assert len(limited["steps"]) == 2

    # Ownership mismatch raises KeyError
    with pytest.raises(KeyError):
        _run(service.read_child_transcript("alpha", "wrong-session", turn["id"], child_id))
    with pytest.raises(KeyError):
        _run(service.read_child_transcript("alpha", session["id"], "wrong-turn", child_id))


def test_read_child_transcript_projects_thinking_trace_and_strips_signature(tmp_path: Path):
    story, journal, service, notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    child_id = _register_child(
        service, story, journal, notes, session, turn, attempt, call_id="tr-think", instruction="Analyze ch2"
    )
    claimed = journal.claim_child_attempt(child_id, worker_id="w1")
    assert claimed is not None
    c_attempt = claimed["attempt"]

    long_thinking = "A" * 2400
    long_assistant = "B" * 1500
    messages = [
        UserMessage(content="Analyze chapter 2 timeline."),
        AssistantMessage(
            content=[
                ThinkingContent(
                    thinking=long_thinking,
                    thinking_signature="TOP_SECRET_SIG_ALPHA",
                ),
                ToolCall(id="tc-think-1", name="search_story_materials", arguments={"query": "timeline"}),
            ],
            api="anthropic-messages",
            provider="fixture",
            model="fixture-model",
            usage=Usage(input=5, output=5, total_tokens=10),
            stop_reason=StopReason.TOOL_USE,
        ),
        ToolResultMessage(
            tool_call_id="tc-think-1",
            tool_name="search_story_materials",
            content=[TextContent(text="Chapter 2 takes place at dawn.")],
            is_error=False,
        ),
        AssistantMessage(
            content=[
                ThinkingContent(
                    thinking="",
                    thinking_signature="TOP_SECRET_SIG_REDACTED",
                    redacted=True,
                ),
                TextContent(text="Part 1. "),
                TextContent(text=long_assistant),
            ],
            api="anthropic-messages",
            provider="fixture",
            model="fixture-model",
            usage=Usage(input=5, output=5, total_tokens=10),
            stop_reason=StopReason.STOP,
        ),
    ]
    _archive_messages(journal, child_id, str(c_attempt["attempt_id"]), "w1", str(c_attempt["lease_token"]), messages)

    transcript = _run(service.read_child_transcript("alpha", session["id"], turn["id"], child_id, limit=50))
    serialized = json.dumps(transcript, ensure_ascii=False)
    assert "thinking_signature" not in serialized
    assert "TOP_SECRET_SIG_ALPHA" not in serialized
    assert "TOP_SECRET_SIG_REDACTED" not in serialized

    assert transcript["thinking_count"] == 2
    assert transcript["tool_call_count"] == 1
    assert [step["kind"] for step in transcript["steps"]] == [
        "task",
        "thinking",
        "tool_call",
        "tool_result",
        "thinking",
        "assistant",
    ]
    assert [step["index"] for step in transcript["steps"]] == [0, 1, 2, 3, 4, 5]

    first_thinking = transcript["steps"][1]
    assert len(first_thinking["summary"]) == 2000
    assert "redacted" not in first_thinking

    tool_call_step = transcript["steps"][2]
    tool_res_step = transcript["steps"][3]
    assert tool_call_step["call_id"] == "tc-think-1"
    assert tool_res_step["call_id"] == "tc-think-1"

    redacted_thinking = transcript["steps"][4]
    assert redacted_thinking["summary"] == "（模型思考过程已由服务商隐藏）"
    assert redacted_thinking["redacted"] is True

    final_assistant = transcript["steps"][5]
    assert final_assistant["summary"].startswith("Part 1. ")
    assert len(final_assistant["summary"]) == 1200


def test_child_progress_emits_throttled_thinking_activity(tmp_path: Path):
    from backend.agent_child_scope import build_scope_fact
    from backend.agent_runtime.artifact_read_tool import ARTIFACT_READ_TOOL_NAME

    story, journal, _service, notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    progress_events: list[dict[str, Any]] = []

    async def on_progress(payload: dict[str, Any]) -> None:
        progress_events.append(dict(payload))

    first_msg = AssistantMessage(
        content=[
            ThinkingContent(thinking="Checking continuity step by step."),
            ToolCall(id="tc-prog-1", name="get_story_fact", arguments={"key": "timeline"}),
        ],
        api="openai-completions",
        provider="fixture",
        model="fixture-model",
        usage=Usage(input=10, output=10, total_tokens=20),
        stop_reason=StopReason.TOOL_USE,
    )
    final_msg = _assistant_text("完成：已核对 get_story_fact。")

    class _ThinkingEventStream:
        def __init__(self, message: AssistantMessage, deltas: tuple[str, ...]) -> None:
            self._message = message
            self._deltas = deltas

        def __aiter__(self):
            async def _gen():
                for chunk in self._deltas:
                    yield {"type": "thinking_delta", "thinking_delta": chunk}
                yield {"type": "done", "reason": self._message.stop_reason, "message": self._message}

            return _gen()

        async def result(self) -> AssistantMessage:
            return self._message

    calls = {"n": 0}

    async def stream_fn(_model: Any, _ctx: Any, _opts: Any = None) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            return _ThinkingEventStream(first_msg, ("Checking ", "continuity ", "step by step."))
        return _FakeEventStream(final_msg)

    ctx = _make_author_context(story, journal, notes, session, turn, attempt)
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=journal,
        story_store=story,
        notes_root=notes,
        stream_fn=stream_fn,
        model=Model(id="fixture-model", provider="fixture", context_window=64_000, max_output_tokens=2_048),
        parent_context=ctx,
        scope_fact=build_scope_fact({"scope": "author"}),
        scope_refs=(),
        parent_remaining_budget=16.0,
        visible_tool_names=("get_story_fact", ARTIFACT_READ_TOOL_NAME),
        child_run_id_factory=lambda: "child-think-prog-1",
        call_id="call-think-prog-1",
        model_action_id="action-think-1",
        on_progress=on_progress,
        progress_throttle_seconds=60.0,
    )
    started = _run(runner.start({"instruction": "思考测试", "tools": ["get_story_fact"], "budget": 4.0}))
    assert started["status"] == "waiting", started
    payload = _run(runner.execute("child-think-prog-1"))
    assert payload["status"] == "succeeded", payload

    thinking_events = [ev for ev in progress_events if ev.get("activity") == "协作助手正在思考。"]
    assert len(thinking_events) == 1, progress_events
    assert thinking_events[0].get("current_tool") == ""


def test_http_child_transcript_endpoint_and_404(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import backend.http.routers.agent as agent_router

    story, journal, service, notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    child_id = _register_child(service, story, journal, notes, session, turn, attempt, call_id="http-tr", instruction="Audit")
    claimed = journal.claim_child_attempt(child_id, worker_id="w1")
    assert claimed is not None
    c_attempt = claimed["attempt"]
    _archive_messages(
        journal,
        child_id,
        str(c_attempt["attempt_id"]),
        "w1",
        str(c_attempt["lease_token"]),
        [UserMessage(content="Audit task"), _assistant_text("Done.")],
    )

    monkeypatch.setattr(agent_router, "get_story_agent_service", lambda: service)
    monkeypatch.setattr(agent_router, "_agent_project_id", lambda pid: pid or "alpha")

    app = FastAPI()
    app.include_router(agent_router.api_router, prefix="/api")
    client = TestClient(app)

    ok = client.get(f"/api/agent/sessions/{session['id']}/turns/{turn['id']}/child-runs/{child_id}/transcript")
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["child_run_id"] == child_id
    assert body["steps"][0]["kind"] == "task"

    missing = client.get(f"/api/agent/sessions/wrong/turns/{turn['id']}/child-runs/{child_id}/transcript")
    assert missing.status_code == 404


def test_manage_subagents_list_attaches_live_progress_and_clears_on_cancel(tmp_path: Path):
    story, journal, service, notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    child_id = _register_child(service, story, journal, notes, session, turn, attempt, call_id="lp-1", instruction="Scan")
    claimed = journal.claim_child_attempt(child_id, worker_id="w1")
    assert claimed is not None
    running_row = claimed["run"]

    service._emit_child_progress(
        "alpha",
        running_row,
        current_tool="search_story_materials",
        activity="Searching chapter 3",
        extra={"charged": 2.0, "granted": 6.0},
    )
    assert (story.project_id, child_id) in service._live_child_progress

    ctx = _make_author_context(story, journal, notes, session, turn, attempt)
    delegator = service._child_delegator_for_run(
        project_id="alpha",
        session_id=session["id"],
        store=journal,
        context=ctx,
        registry=build_story_tool_registry(),
        settings={},
        provider="fixture",
    )
    ctx = AgentToolContext(
        **{**ctx.__dict__, "child_delegator": delegator},
    )
    from backend.agent_tool_schemas import ManageSubagentsArgs
    from backend.agent_tools import _manage_subagents

    listed = _run(_manage_subagents(ctx, ManageSubagentsArgs(action="list")))
    entry = next(item for item in listed["subagents"] if item["child_run_id"] == child_id)
    assert entry["progress"] == {
        "charged": 2.0,
        "granted": 6.0,
        "current_tool": "search_story_materials",
        "activity": "Searching chapter 3",
    }

    _run(service.cancel_child_run("alpha", session["id"], turn["id"], child_id))
    assert (story.project_id, child_id) not in service._live_child_progress


# ---------------------------------------------------------------------------
# Item 4 (P1): Structured blocked / clarification escalation
# ---------------------------------------------------------------------------


def test_blocked_clarification_end_to_end_sync_and_background(tmp_path: Path):
    assert "blocked" in READONLY_CHILD_INSTRUCTIONS
    assert "blocked" in STAGED_CHILD_INSTRUCTIONS

    from backend.agent_child_runner import (
        COMPLETION_BLOCKED,
        STOP_NEEDS_PARENT_INPUT,
        _declared_clarification,
        _declared_completion,
    )

    sample = 'Need decision.\n{"completion": "blocked", "question": "Which timeline applies?", "options": ["Draft A", "Canon B"]}'
    assert _declared_completion(sample) == COMPLETION_BLOCKED
    assert _declared_clarification(sample) == {
        "question": "Which timeline applies?",
        "options": ["Draft A", "Canon B"],
    }

    story, journal, service, notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    child_id = _register_child(
        service,
        story,
        journal,
        notes,
        session,
        turn,
        attempt,
        call_id="blk-1",
        instruction="Verify timeline",
        execution_mode="background",
    )

    ctx = _make_author_context(story, journal, notes, session, turn, attempt, tool_call_id="blk-1", model_action_id="act-blk-1")
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=journal,
        story_store=story,
        notes_root=notes,
        stream_fn=lambda _m, _c, _o: _FakeEventStream(_assistant_text(sample)),
        model=Model(id="fixture-model", provider="fixture"),
        parent_context=ctx,
        scope_fact={"scope": "author", "mode": "author"},
        scope_refs=(),
        parent_remaining_budget=6.0,
        visible_tool_names=(),
        child_run_id_factory=lambda: child_id,
        call_id="blk-1",
        model_action_id="act-blk-1",
    )
    payload = _run(runner.execute(child_id))
    assert payload["status"] == "failed"
    assert payload["completion"] == COMPLETION_BLOCKED
    assert payload["stop_reason"] == STOP_NEEDS_PARENT_INPUT
    assert payload["code"] == "child_needs_parent_input"
    assert payload["delivery_state"] == "blocked_needs_input"
    assert payload["clarification"] == {
        "question": "Which timeline applies?",
        "options": ["Draft A", "Canon B"],
    }

    pub = public_child_run(journal.get_child_run(child_id))
    assert pub is not None
    assert pub["clarification"] == payload["clarification"]
    assert pub["delivery_state"] == "blocked_needs_input"

    # Sync resume message includes clarification
    class _Ckpt:
        tool_calls = (ToolCall(id="blk-1", name="delegate_readonly_analysis", arguments={}),)
        messages = ()
        executed_tool_call_ids = ()

    resumed = assemble_resume_messages(
        checkpoint=_Ckpt(),
        operations=(),
        interactions=(
            {
                "tool_call_id": "blk-1",
                "interaction_id": "int-1",
                "kind": "child_wait",
                "status": "resolved",
                "decision": {
                    "child_status": "failed",
                    "code": "child_needs_parent_input",
                    "reason": "Need decision.",
                    "result": {
                        "findings": "Need decision.",
                        "completion": "blocked",
                        "stop_reason": "child_needs_parent_input",
                        "clarification": payload["clarification"],
                    },
                },
            },
        ),
    )
    assert not resumed.blocked_reasons
    tool_msg_payload = json.loads(resumed.terminal_results[0].content[0].text)
    assert tool_msg_payload["clarification"] == payload["clarification"]

    # Background wakeup prompt surfaces clarification + continuation guidance
    scheduled: list[str] = []
    service._schedule_turn = lambda _pid, _sid, t, **_kw: scheduled.append(str(t["id"]))  # type: ignore[method-assign]
    woke = _run(service._wake_session_for_background_child("alpha", journal, journal.get_child_run(child_id) or {}, payload))
    assert woke["woke"] is True
    w_turn = journal.get_turn(woke["wakeup_turn_id"])
    assert w_turn is not None
    assert "Which timeline applies?" in w_turn["prompt"]
    assert "Draft A" in w_turn["prompt"]
    assert "send_subagent_message" in w_turn["prompt"]


# ---------------------------------------------------------------------------
# Item 5 (P2): Batch fan-in parent context budget sharing
# ---------------------------------------------------------------------------


def test_batch_child_inline_chars_and_resume_batch_sharing(tmp_path: Path):
    from backend.agent_child_runner import batch_child_inline_chars

    single = child_result_inline_chars(128_000)
    assert batch_child_inline_chars(128_000, sibling_count=1) == single
    assert batch_child_inline_chars(128_000, sibling_count=4) == max(2_000, min(single, min(48_000, max(8_000, single * 2)) // 4))
    assert batch_child_inline_chars(128_000, sibling_count=40) == 2_000

    # Single child_wait result > 48_000 is untouched
    big = "X" * 52_000

    class _SingleCkpt:
        tool_calls = (ToolCall(id="s1", name="delegate_readonly_analysis", arguments={}),)
        messages = ()
        executed_tool_call_ids = ()

    single_res = assemble_resume_messages(
        checkpoint=_SingleCkpt(),
        operations=(),
        interactions=(
            {
                "tool_call_id": "s1",
                "interaction_id": "i1",
                "kind": "child_wait",
                "status": "resolved",
                "decision": {
                    "child_status": "succeeded",
                    "result": {"findings": big, "completion": "complete", "result_ref": "sha256:single"},
                },
            },
        ),
    )
    single_payload = json.loads(single_res.terminal_results[0].content[0].text)
    assert len(single_payload["findings"]) == 52_000

    # Two child_wait results totaling 60_000 are proportionally bounded to <= 48_000
    class _BatchCkpt:
        tool_calls = (
            ToolCall(id="b1", name="delegate_readonly_analysis", arguments={}),
            ToolCall(id="b2", name="delegate_readonly_analysis", arguments={}),
        )
        messages = ()
        executed_tool_call_ids = ()

    batch_res = assemble_resume_messages(
        checkpoint=_BatchCkpt(),
        operations=(),
        interactions=(
            {
                "tool_call_id": "b1",
                "interaction_id": "i1",
                "kind": "child_wait",
                "status": "resolved",
                "decision": {
                    "child_status": "succeeded",
                    "result": {"findings": "A" * 30_000, "completion": "complete", "result_ref": "sha256:r1"},
                },
            },
            {
                "tool_call_id": "b2",
                "interaction_id": "i2",
                "kind": "child_wait",
                "status": "resolved",
                "decision": {
                    "child_status": "succeeded",
                    "result": {"findings": "B" * 30_000, "completion": "complete", "result_ref": "sha256:r2"},
                },
            },
        ),
    )
    p1 = json.loads(batch_res.terminal_results[0].content[0].text)
    p2 = json.loads(batch_res.terminal_results[1].content[0].text)
    assert len(p1["findings"]) + len(p2["findings"]) <= 48_000
    assert p1["truncated"] is True and p1["result_ref"] == "sha256:r1"
    assert p2["truncated"] is True and p2["result_ref"] == "sha256:r2"
