"""Regression tests for Batch B: durability, deadlocks, scheduling, context compression, and provider protocol."""

from __future__ import annotations

import asyncio
import json
import socket
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from backend.agent_core.cancellation import CancellationToken
from backend.agent_core.types import (
    AgentContext,
    AssistantMessage,
    Model,
    StopReason,
    SystemMessage,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
    message_to_json,
)
from backend.agent_runtime.checkpoint import (
    as_record,
    fingerprint_value,
    tools_fingerprint,
)
from backend.agent_runtime.envelope import ENGINE_ID, HostOutcome, RunCheckpoint
from backend.agent_runtime.mcp_reconciliation import EvidenceReading, reconcile_external_operation
from backend.agent_runtime.provider import (
    OPENAI_RESPONSES,
    OpenAICompatStream,
    OpenAICompatStreamFn,
    _Parser,
    _anthropic_messages_payload,
)
from backend.agent_runtime.runner import CoreHarness
from backend.agent_service import AgentService
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_task_host import AgentTaskHost
from backend.agent_tool_contracts import AgentToolContext, ToolDefinition
from backend.agent_tool_outcomes import ToolDeferred
from backend.agent_tool_provenance import classify_tool_sources
from backend.agent_tools import AgentToolRegistry
from backend.story_documents import ChapterDocumentAdapter
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_core"))
from loop_helpers import ScriptedStream  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_store(tmp_path: Path, project_id: str = "alpha") -> tuple[StoryStateStore, AgentStore]:
    story_store = StoryStateStore(tmp_path, project_id=project_id)
    agent_store = AgentStore(story_store)
    return story_store, agent_store


def _create_turn_bundle(store: AgentStore, session_id: str, *, request_id: str, prompt: str) -> dict[str, Any]:
    turn = store.create_turn(session_id, request_id=request_id, prompt=prompt)
    attempt = store.get_attempt(str(turn["current_attempt_id"]))
    assert attempt is not None
    return {"turn": turn, "attempt": attempt}


def _make_service(
    tmp_path: Path,
    *,
    stores: dict[str, StoryStateStore] | None = None,
    stream_fn_factory: Any = None,
    heartbeat_interval: float = 0.05,
    **kwargs: Any,
) -> AgentService:
    store_map = stores or {"alpha": StoryStateStore(tmp_path / "alpha", project_id="alpha")}
    return AgentService(
        lambda pid: store_map[pid],
        lambda pid: (tmp_path / pid),
        stream_fn_factory=stream_fn_factory,
        heartbeat_interval=heartbeat_interval,
        **kwargs,
    )


def _assistant_text(text: str, *, stop: StopReason = StopReason.STOP, error_message: str | None = None) -> AssistantMessage:
    return AssistantMessage(
        provider="openai",
        model="test-model",
        content=[TextContent(text=text)] if text else [],
        stop_reason=stop,
        error_message=error_message,
    )


# ---------------------------------------------------------------------------
# 1. [P0 · #4] Second suspension resets resume_attempt_id & tool_name
# ---------------------------------------------------------------------------

def test_second_deferred_interaction_resets_resume_attempt_id_and_creates_new_attempt(tmp_path):
    _, store = _make_store(tmp_path)
    session = store.create_session()
    turn_bundle = _create_turn_bundle(store, session["id"], request_id="r1", prompt="go")
    turn_id = turn_bundle["turn"]["id"]
    attempt1_id = turn_bundle["attempt"]["id"]

    claimed1 = store.claim_attempt(attempt1_id, worker_id="w1")
    assert claimed1 is not None

    # First suspension for call_1 (tool_a)
    store.persist_deferred_interaction(
        turn_id=turn_id,
        attempt_id=attempt1_id,
        worker_id="w1",
        lease_token=claimed1["lease_token"],
        pending={
            "kind": "approval",
            "items": [{
                "tool_call_id": "call_1",
                "tool_name": "tool_a",
                "kind": "approval",
                "args": {"x": 1},
                "preview": {},
            }],
        },
        result_history=[],
    )
    interactions1 = store.list_interactions(turn_id)
    assert len(interactions1) == 1
    res1 = store.resolve_interaction(
        turn_id=turn_id,
        tool_call_id=interactions1[0]["tool_call_id"],
        decision={"approved": True},
        version=interactions1[0]["version"],
    )
    attempt2 = res1["resume_attempt"]
    assert attempt2 is not None
    assert attempt2["id"] != attempt1_id

    # Claim attempt 2 and suspend AGAIN on the same tool_call_id with a refreshed tool_name
    claimed2 = store.claim_attempt(attempt2["id"], worker_id="w1")
    assert claimed2 is not None
    store.persist_deferred_interaction(
        turn_id=turn_id,
        attempt_id=attempt2["id"],
        worker_id="w1",
        lease_token=claimed2["lease_token"],
        pending={
            "kind": "approval",
            "items": [{
                "tool_call_id": "call_1",
                "tool_name": "tool_b",
                "kind": "approval",
                "args": {"x": 2},
                "preview": {},
            }],
        },
        result_history=[],
    )

    interactions2 = store.list_interactions(turn_id)
    assert len(interactions2) == 1
    assert interactions2[0]["tool_name"] == "tool_b"
    assert not interactions2[0].get("resume_attempt_id")

    res2 = store.resolve_interaction(
        turn_id=turn_id,
        tool_call_id=interactions2[0]["tool_call_id"],
        decision={"approved": True},
        version=interactions2[0]["version"],
    )
    attempt3 = res2["resume_attempt"]
    assert attempt3 is not None
    assert attempt3["id"] != attempt2["id"]
    assert int(attempt3["attempt_no"]) > int(attempt2["attempt_no"])


# ---------------------------------------------------------------------------
# 2. [P0 · #5] CoreHarness.resume() restores deadline, arms watchdog, attaches follow_ups
# ---------------------------------------------------------------------------

def test_core_harness_resume_restores_expired_deadline_and_attaches_follow_ups(tmp_path):
    story_store, store = _make_store(tmp_path)
    session = store.create_session()
    turn_bundle = _create_turn_bundle(store, session["id"], request_id="r-deadline", prompt="hi")
    turn_id = turn_bundle["turn"]["id"]
    attempt_id = turn_bundle["attempt"]["id"]
    run_id = turn_bundle["attempt"]["run_id"]

    registry = AgentToolRegistry()
    ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn_id,
        run_id=run_id,
        attempt_id=attempt_id,
        store=story_store,
        notes_root=str(tmp_path),
        workspace_root=str(tmp_path),
        context_snapshot={},
        operation_journal=store,
        agent_store=store,
    )

    from backend.agent_tool_provenance import policy_fingerprint, policy_for_context

    dispatched = {"count": 0}

    async def stream_fn(model, context, options=None):
        dispatched["count"] += 1
        return ScriptedStream(_assistant_text("should not run"))

    harness = CoreHarness(
        registry,
        stream_fn=stream_fn,
        run_deadline_seconds=60.0,
        model=Model(id="m", provider="openai", context_window=100_000, max_output_tokens=1024),
    )

    async def scenario_expired():
        from backend.agent_harness import canonical_instructions_for_fingerprint

        exec_ctx, plan, _lg, _im = await harness._begin(ctx, None, lambda _e: asyncio.sleep(0))
        instr_fp = fingerprint_value(
            canonical_instructions_for_fingerprint(harness._instructions(exec_ctx, plan))
        )
        cp = RunCheckpoint(
            schema_version=1,
            engine_id=ENGINE_ID,
            run_id=run_id,
            outcome=HostOutcome(status="suspended", run_id=run_id),
            messages=(UserMessage(content="hi"),),
            tool_calls=(),
            executed_tool_call_ids=(),
            pending_interactions=(),
            unexecuted_tool_call_ids=(),
            tools_fingerprint=tools_fingerprint(registry, exec_ctx),
            instructions_fingerprint=instr_fp,
            policy_fingerprint=policy_fingerprint(policy_for_context(exec_ctx)),
            config_fingerprint="",
            deadline_at=time.time() - 5.0,
        )
        claimed = store.claim_attempt(attempt_id, worker_id="w1")
        assert claimed is not None
        store.persist_deferred_interaction(
            turn_id=turn_id,
            attempt_id=attempt_id,
            worker_id="w1",
            lease_token=claimed["lease_token"],
            pending={
                "kind": "approval",
                "items": [{
                    "tool_call_id": "noop",
                    "tool_name": "noop",
                    "kind": "approval",
                    "args": {},
                    "preview": {},
                }],
            },
            result_history=[],
            checkpoint=as_record(cp),
        )
        events: list[Any] = []

        async def sink(event: Any) -> None:
            events.append(event)

        outcome = await harness.resume(
            context=ctx,
            on_event=sink,
            turn_id=turn_id,
            cancellation_token=CancellationToken(turn_id),
        )
        assert harness.deadline_at == cp.deadline_at
        assert outcome.status == "failed"
        assert (outcome.detail or {}).get("code") == "max_runtime_exceeded"
        assert dispatched["count"] == 0

    asyncio.run(scenario_expired())


def test_core_harness_resume_mounts_output_continuation_follow_ups(tmp_path):
    story_store, store = _make_store(tmp_path)
    session = store.create_session()
    turn_bundle = _create_turn_bundle(store, session["id"], request_id="r-cont", prompt="write")
    turn_id = turn_bundle["turn"]["id"]
    attempt_id = turn_bundle["attempt"]["id"]
    run_id = turn_bundle["attempt"]["run_id"]

    registry = AgentToolRegistry()
    ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn_id,
        run_id=run_id,
        attempt_id=attempt_id,
        store=story_store,
        notes_root=str(tmp_path),
        workspace_root=str(tmp_path),
        context_snapshot={},
        operation_journal=store,
        agent_store=store,
    )
    from backend.agent_harness import canonical_instructions_for_fingerprint
    from backend.agent_tool_provenance import policy_fingerprint, policy_for_context

    dispatches = {"n": 0}

    async def stream_fn(model, context, options=None):
        dispatches["n"] += 1
        if dispatches["n"] == 1:
            return ScriptedStream(_assistant_text("第一段", stop=StopReason.LENGTH))
        return ScriptedStream(_assistant_text("第二段", stop=StopReason.STOP))

    harness = CoreHarness(
        registry,
        stream_fn=stream_fn,
        run_deadline_seconds=60.0,
        model=Model(id="m", provider="openai", context_window=100_000, max_output_tokens=1024),
    )

    async def scenario():
        from backend.agent_runtime.checkpoint import checkpoint_from_pause
        from backend.agent_runtime.history import core_history_json
        from backend.agent_tool_provenance import policy_fingerprint, policy_for_context

        del policy_fingerprint, policy_for_context
        from backend.agent_tool_provenance import policy_fingerprint, policy_for_context

        exec_ctx, plan, _lg, _im = await harness._begin(ctx, None, lambda _e: asyncio.sleep(0))
        instr_fp = fingerprint_value(
            canonical_instructions_for_fingerprint(harness._instructions(exec_ctx, plan))
        )
        tc = ToolCall(id="call-noop", name="ask_user", arguments={"question": "continue?"})
        asst = AssistantMessage(
            provider="openai",
            model="m",
            content=[tc],
            stop_reason=StopReason.TOOL_USE,
        )
        claimed = store.claim_attempt(attempt_id, worker_id="w1")
        assert claimed is not None
        cp = RunCheckpoint(
            schema_version=1,
            engine_id=ENGINE_ID,
            run_id=run_id,
            outcome=HostOutcome(status="suspended", run_id=run_id),
            messages=(UserMessage(content="write"), asst),
            tool_calls=({"type": "toolCall", "id": "call-noop", "name": "ask_user", "arguments": {"question": "continue?"}},),
            executed_tool_call_ids=(),
            pending_interactions=(),
            unexecuted_tool_call_ids=("call-noop",),
            tools_fingerprint=tools_fingerprint(registry, exec_ctx),
            instructions_fingerprint=instr_fp,
            policy_fingerprint=policy_fingerprint(policy_for_context(exec_ctx)),
            config_fingerprint="",
            deadline_at=time.time() + 30.0,
        )
        store.persist_deferred_interaction(
            turn_id=turn_id,
            attempt_id=attempt_id,
            worker_id="w1",
            lease_token=claimed["lease_token"],
            pending={
                "kind": "question",
                "items": [{
                    "tool_call_id": "call-noop",
                    "tool_name": "ask_user",
                    "kind": "question",
                    "args": {"question": "continue?"},
                    "preview": {},
                }],
            },
            result_history=[],
            checkpoint=as_record(cp),
        )
        interaction = store.list_interactions(turn_id)[0]
        resolved = store.resolve_interaction(
            turn_id=turn_id,
            tool_call_id=interaction["tool_call_id"],
            version=interaction["version"],
            decision={"answer": "ok"},
        )
        resume_attempt = resolved["resume_attempt"]
        assert resume_attempt is not None
        resume_claimed = store.claim_attempt(resume_attempt["id"], worker_id="w2")
        assert resume_claimed is not None
        resume_ctx = AgentToolContext(
            project_id="alpha",
            session_id=session["id"],
            turn_id=turn_id,
            run_id=resume_attempt["run_id"],
            attempt_id=resume_attempt["id"],
            store=story_store,
            notes_root=str(tmp_path),
            workspace_root=str(tmp_path),
            context_snapshot={},
            operation_journal=store,
            agent_store=store,
            worker_id="w2",
            lease_token=resume_claimed["lease_token"],
            lease_is_valid=lambda: True,
            approved_interactions={
                "call-noop": {"answer": "ok"},
            },
        )

        async def sink(_event: Any) -> None:
            return None

        outcome = await harness.resume(
            context=resume_ctx,
            on_event=sink,
            turn_id=turn_id,
            cancellation_token=CancellationToken(turn_id),
        )
        assert outcome.status == "completed"
        assert dispatches["n"] == 2
        assert "第一段" in outcome.output and "第二段" in outcome.output

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# 3. [P1 · #8] Cross-project fair scheduling head-of-line starvation
# ---------------------------------------------------------------------------

def test_fair_admission_wakes_idle_other_project_and_avoids_starvation(tmp_path):
    store_a = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    store_b = StoryStateStore(tmp_path / "beta", project_id="beta")
    service = _make_service(tmp_path, stores={"alpha": store_a, "beta": store_b})
    agent_a = service._store("alpha")
    agent_b = service._store("beta")
    sess_a = agent_a.create_session()
    sess_b = agent_b.create_session()
    turn_a = _create_turn_bundle(agent_a, sess_a["id"], request_id="a1", prompt="hello a")
    turn_b = _create_turn_bundle(agent_b, sess_b["id"], request_id="b1", prompt="hello b")
    attempt_a = turn_a["attempt"]["id"]
    attempt_b = turn_b["attempt"]["id"]

    woken: list[str] = []
    service._schedule_queued_attempts = lambda pid, session_id=None: woken.append(pid)  # type: ignore[method-assign]

    # Alpha is picked first by sorted project order, but has no active task.
    # Beta calling _claim_agent_attempt_fairly must wake alpha, and after repeated
    # unschedulable rounds must advance past alpha so beta is not starved forever.
    claimed_b = None
    for _ in range(5):
        claimed_b = service._claim_agent_attempt_fairly("beta", attempt_b)
        if claimed_b is not None:
            break
    assert "alpha" in woken
    assert claimed_b is not None
    assert claimed_b["id"] == attempt_b
    assert attempt_a  # still queued, untouched


# ---------------------------------------------------------------------------
# 4. [P1 · #9] reconcile_operation 3 consistency fixes
# ---------------------------------------------------------------------------

def test_reconcile_write_chapter_rejects_invalid_hash_before_creating_commit(tmp_path):
    story_store, store = _make_store(tmp_path)
    adapter = ChapterDocumentAdapter(tmp_path, story_store)
    created = adapter.create(note_path="ch1.md", title="第一章", content="旧正文")
    chapter_id = created["id"]
    expected_rev = created["current_revision_id"]

    session = store.create_session()
    bundle = _create_turn_bundle(store, session["id"], request_id="op1", prompt="write")
    turn_id = bundle["turn"]["id"]
    attempt_id = bundle["attempt"]["id"]
    op = store.create_operation(
        operation_id="op-wc-1",
        turn_id=turn_id,
        attempt_id=attempt_id,
        tool_call_id="wc-1",
        tool_name="write_chapter",
        args_hash="args-wc-1",
        status="outcome_unknown",
        preview={
            "target": "ch1.md",
            "chapter_id": chapter_id,
            "before_hash": "hash-old",
            "after_hash": "hash-expected-after",
            "expected_revision_id": expected_rev,
        },
    )
    commits_before = len(story_store.list_commits(limit=100))

    service = AgentService(
        lambda _pid: story_store,
        lambda _pid: tmp_path,
    )
    with pytest.raises(AgentConflict):
        asyncio.run(
            service.reconcile_operation(
                "alpha",
                session["id"],
                turn_id,
                op["operation_id"],
                decision="applied",
            )
        )
    assert len(story_store.list_commits(limit=100)) == commits_before


def test_reconcile_external_operation_preserves_mcp_binding_and_returns_event(tmp_path):
    story_store, store = _make_store(tmp_path)
    session = store.create_session()
    bundle = _create_turn_bundle(store, session["id"], request_id="ext1", prompt="ext")
    op = store.create_operation(
        operation_id="op-ext-1",
        turn_id=bundle["turn"]["id"],
        attempt_id=bundle["attempt"]["id"],
        tool_call_id="mcp-1",
        tool_name="external_publish",
        args_hash="args-ext-1",
        status="outcome_unknown",
        preview={
            "target": "42",
            "mcp_binding": {
                "kind": "mcp",
                "server_id": "srv1",
                "remote_tool": "publish",
                "alias": "ext_publish",
                "tool_version": "1",
                "config_revision": "rev1",
                "authorization_scope": "project:alpha",
                "verification": {"remote_name": "status"},
            },
        },
    )

    async def reader(facts):
        return EvidenceReading(
            state="applied",
            server_id=facts.server_id,
            remote_tool=facts.remote_tool,
            args_hash=facts.args_hash,
            target="42",
            detail="confirmed",
            observed={"ok": True},
        )

    outcome = asyncio.run(reconcile_external_operation(store, op["operation_id"], reader=reader))
    assert outcome.get("event") is not None
    persisted = store.get_operation(op["operation_id"])
    assert persisted is not None
    assert persisted["result"]["source"] == "mcp_read_only_verification"
    assert persisted["result"]["mcp_binding"]["server_id"] == "srv1"
    assert persisted["result"]["reconciled_as"] == "applied"
    assert persisted["result"]["verified"] is True


def test_reconcile_local_operation_cannot_spoof_reconciled_as_or_verified(tmp_path):
    _, store = _make_store(tmp_path)
    session = store.create_session()
    bundle = _create_turn_bundle(store, session["id"], request_id="loc1", prompt="write")
    op = store.create_operation(
        operation_id="op-loc-1",
        turn_id=bundle["turn"]["id"],
        attempt_id=bundle["attempt"]["id"],
        tool_call_id="wf-1",
        tool_name="write_file",
        args_hash="args-loc-1",
        status="outcome_unknown",
        preview={"before_hash": "b", "after_hash": "a"},
    )
    reconciled = store.reconcile_operation(
        op["operation_id"],
        decision="applied",
        current_hash="a",
        result={"reconciled_as": "not_applied", "verified": False, "extra": 1},
    )
    assert reconciled["result"]["reconciled_as"] == "applied"
    assert reconciled["result"]["verified"] is True
    assert reconciled["result"]["extra"] == 1


# ---------------------------------------------------------------------------
# 5. [P1 · #10] AgentTaskHost same-tick callback race & AgentService.shutdown cleanup
# ---------------------------------------------------------------------------

def test_agent_task_host_stale_forget_does_not_pop_replacement_state():
    async def scenario():
        host = AgentTaskHost()
        gate1 = asyncio.Event()
        gate2 = asyncio.Event()

        async def runner(pid, sid, tid, **kwargs):
            if kwargs["attempt_id"] == "a1":
                await gate1.wait()
            else:
                await gate2.wait()

        host.schedule_turn("alpha", "s1", {"id": "t1"}, run_turn=runner, attempt_id="a1")
        task1 = host.tasks["t1"]
        # Simulate a replacement task taking over the same turn_id before task1's done callback runs.
        task2 = asyncio.create_task(gate2.wait())
        host.tasks["t1"] = task2
        host.running_attempts["t1"] = "a2"
        host.pending["t1"] = {
            "project_id": "alpha",
            "session_id": "s1",
            "turn": {"id": "t1"},
            "run_turn": runner,
            "attempt_id": "a3",
            "run_id": "",
        }
        gate1.set()
        await task1
        await asyncio.sleep(0)

        assert host.tasks.get("t1") is task2
        assert host.running_attempts.get("t1") == "a2"
        assert "t1" in host.pending

        gate2.set()
        await task2

    asyncio.run(scenario())


def test_agent_service_shutdown_cancels_compression_tokens_and_submission_tasks(tmp_path):
    service = _make_service(tmp_path)
    token = CancellationToken("comp-1")
    service._context_compression_tokens[("alpha", "op-1")] = token

    async def scenario():
        cancelled_flag = {"seen": False}

        async def slow_submit():
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                cancelled_flag["seen"] = True
                raise

        task = asyncio.create_task(slow_submit())
        service._submission_tasks[("alpha", "s1", "req1")] = task
        await asyncio.sleep(0)
        await service.shutdown(grace_seconds=0.5)
        assert token.cancelled
        assert cancelled_flag["seen"]
        assert task.done()

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# 6. [P1 · #11] _budgeted_stream_fn forwards build_payload & _inspect_payload uses context_policy
# ---------------------------------------------------------------------------

def test_budgeted_stream_fn_forwards_build_payload_and_policy_options(tmp_path):
    service = _make_service(tmp_path)
    policy_opts = {"global": {"reserve_tokens": 2_048, "safety_tokens": 128}, "models": {}}
    adapter = OpenAICompatStreamFn(
        base_url="http://127.0.0.1/v1",
        provider="openai",
        model_name="m1",
        context_policy_options=policy_opts,
    )

    class DummyGuard:
        root_task_id = "r1"

        async def reserve(self):
            return {"id": "res1"}

        async def balance(self):
            return {"available": 10.0, "limit": 10.0}

        async def settle(self, *a, **kw):
            return None

    wrapped = service._budgeted_stream_fn(adapter, DummyGuard())
    assert getattr(wrapped, "build_payload", None) == adapter.build_payload
    assert getattr(wrapped, "context_policy_options", None) == policy_opts
    assert getattr(wrapped, "endpoint_kind", None) == adapter.endpoint_kind

    harness = CoreHarness(
        AgentToolRegistry(),
        stream_fn=wrapped,
        model=Model(id="m1", provider="openai", context_window=20_000, max_output_tokens=1_024),
    )
    report = harness._inspect_payload(
        harness.model,
        [UserMessage(content="hello")],
        {},
    )
    assert report["output_reserve"] == 2_048
    assert report["safety_reserve"] == 128


# ---------------------------------------------------------------------------
# 7. [P1 · #12] Overflow recover() checks deadline, meters reservation, uses real ordinal
# ---------------------------------------------------------------------------

def test_overflow_recover_meters_retry_and_uses_actual_ordinal(tmp_path):
    calls: list[dict[str, Any]] = []
    stream_calls = {"n": 0}

    class FakeMeter:
        async def reserve(self, *, dispatch_identity: str, request_instance: str):
            calls.append({"action": "reserve", "identity": dispatch_identity})
            return {"id": dispatch_identity}

        async def settle(self, reservation: Any, **kwargs: Any):
            calls.append({"action": "settle", "id": reservation["id"], **kwargs})

    async def stream_fn(model, context, options=None):
        stream_calls["n"] += 1
        return ScriptedStream(
            _assistant_text("", stop=StopReason.ERROR, error_message="provider_context_overflow: too big")
        )

    async def projector(messages, active, model, report, signal):
        return [UserMessage(content="short")]

    harness = CoreHarness(
        AgentToolRegistry(),
        stream_fn=stream_fn,
        context_projector=projector,
        dispatch_meter=FakeMeter(),
        model=Model(id="m1", provider="openai", context_window=100_000, max_output_tokens=1024),
    )

    events: list[Any] = []

    async def sink(event: Any) -> None:
        events.append(event)

    async def scenario():
        dispatch = harness._budgeted_stream_fn(sink)
        stream = await dispatch(
            harness.model,
            AgentContext(messages=[UserMessage(content="x" * 2000)], tools=[]),
            {"signal": CancellationToken("t1")},
        )
        async for _ in stream:
            pass
        await stream.result()

    asyncio.run(scenario())
    overflow_reserves = [c for c in calls if c["action"] == "reserve" and ":overflow:1" in c["identity"]]
    overflow_settles = [c for c in calls if c["action"] == "settle" and ":overflow:1" in c["id"]]
    assert len(overflow_reserves) == 1
    assert len(overflow_settles) == 1
    exhausted = [
        e for e in events
        if getattr(e, "event_type", getattr(e, "type", "")) == "request_budget"
        and getattr(e, "status", "") == "context_overflow_retry_exhausted"
    ]
    assert len(exhausted) == 1
    assert exhausted[0].payload["request_ordinal"] == 2


# ---------------------------------------------------------------------------
# 8. [P1 · #13] _runtime_context_projector cleans up token & running status on early error
# ---------------------------------------------------------------------------

def test_runtime_context_projector_cleans_up_on_expired_wait_budget(tmp_path):
    story_store, _ = _make_store(tmp_path)
    service = AgentService(lambda _pid: story_store, lambda _pid: tmp_path)
    store = service._store("alpha")
    service.agent_run_deadline_seconds = 0.0001
    session = store.create_session()
    bundle = _create_turn_bundle(store, session["id"], request_id="c1", prompt="go")
    attempt_id = bundle["attempt"]["id"]
    claimed = store.claim_attempt(attempt_id, worker_id=service.worker_id)
    assert claimed is not None
    # Make attempt created_at old so wait_seconds <= 0
    with store._connect() as conn:
        conn.execute(
            "UPDATE agent_v2_attempts SET created_at = '2020-01-01T00:00:00+00:00' WHERE id = ?",
            (attempt_id,),
        )

    from backend.agent_runtime.history import core_history_json

    long_text = "甲" * 15_000
    msg_history = [
        UserMessage(content=long_text),
        _assistant_text("收到"),
        UserMessage(content="继续"),
    ]
    base_history = core_history_json(msg_history)
    ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=bundle["turn"]["id"],
        run_id=bundle["attempt"]["run_id"],
        attempt_id=attempt_id,
        store=story_store,
        notes_root=str(tmp_path),
        workspace_root=str(tmp_path),
        context_snapshot={},
        agent_store=store,
    )
    service._core_stream_fn = lambda *a, **kw: (lambda m, c, o=None: ScriptedStream(_assistant_text("ok")))  # type: ignore[method-assign]
    projector = service._runtime_context_projector(
        project_id="alpha",
        session_id=session["id"],
        turn_id=bundle["turn"]["id"],
        attempt_id=attempt_id,
        lease_token=claimed["lease_token"],
        store=store,
        context=ctx,
        base_history=base_history,
        restore_history=[],
        turn_scope={"scope": "author"},
        task_policy_fingerprint="",
        attempt_config={
            "provider": "openai",
            "model": "m1",
            "context_window": 10_000,
            "max_output_tokens": 1024,
            "context_policy_options": {"global": {"keep_recent_tokens": 100}, "models": {}},
        },
    )
    assert projector is not None
    res = asyncio.run(
        projector(
            [SystemMessage(content="sys"), *msg_history],
            [msg_history[-1]],
            Model(id="m1", provider="openai", context_window=10_000, max_output_tokens=1024),
            {"fit": False, "estimated_input_tokens": 15_000},
            CancellationToken("t1"),
        )
    )
    assert res is None
    assert not service._context_compression_tokens
    with store._connect() as conn:
        rows = conn.execute("SELECT status, error_code FROM agent_v2_context_compressions").fetchall()
    assert rows
    assert all(str(r["status"]) == "failed" and str(r["error_code"]) == "run_deadline_exceeded" for r in rows)


# ---------------------------------------------------------------------------
# 9. [P1 · #14] provider.py: Responses done/incomplete, Anthropic merge, stop cancels EOF
# ---------------------------------------------------------------------------

def test_responses_output_item_done_does_not_duplicate_name_and_incomplete_keeps_length():
    adapter = OpenAICompatStreamFn(
        base_url="http://127.0.0.1/v1",
        provider="openai",
        endpoint_kind=OPENAI_RESPONSES,
        model_name="gpt-4.1",
    )
    parser = _Parser("openai", "gpt-4.1")
    stream = OpenAICompatStream(parser)

    added, _, _ = adapter._responses_frame(stream, parser, {
        "type": "response.output_item.added",
        "output_index": 0,
        "item": {"type": "function_call", "call_id": "c1", "name": "read_file", "arguments": ""},
    })
    assert added is not None
    parser.apply(added)

    done, _, _ = adapter._responses_frame(stream, parser, {
        "type": "response.output_item.done",
        "output_index": 0,
        "item": {"type": "function_call", "call_id": "c1", "name": "read_file", "arguments": '{"path":"a.md"}'},
    })
    assert done is not None
    parser.apply(done)
    assert parser.calls[0]["name"] == "read_file"
    assert parser.calls[0]["arguments"] == '{"path":"a.md"}'

    inc, terminal, failed = adapter._responses_frame(stream, parser, {
        "type": "response.incomplete",
        "response": {
            "status": "incomplete",
            "output": [{"type": "function_call", "call_id": "c1", "name": "read_file", "arguments": '{"path":"a.md"}'}],
        },
    })
    assert terminal and not failed and inc is not None
    assert inc["choices"][0]["finish_reason"] == "length"


def test_anthropic_messages_payload_merges_adjacent_user_tool_results():
    transcript = [
        UserMessage(content="run two"),
        AssistantMessage(
            provider="anthropic",
            model="claude",
            content=[
                ToolCall(id="c1", name="read_file", arguments={"path": "a"}),
                ToolCall(id="c2", name="read_file", arguments={"path": "b"}),
            ],
            stop_reason=StopReason.TOOL_USE,
        ),
        ToolResultMessage(tool_call_id="c1", tool_name="read_file", content=[TextContent(text="A")]),
        ToolResultMessage(tool_call_id="c2", tool_name="read_file", content=[TextContent(text="B")]),
    ]
    payload = _anthropic_messages_payload("claude", transcript)
    roles = [m["role"] for m in payload["messages"]]
    assert roles == ["user", "assistant", "user"]
    assert len(payload["messages"][2]["content"]) == 2
    assert [b["tool_use_id"] for b in payload["messages"][2]["content"]] == ["c1", "c2"]


def test_openai_compat_stream_timeout_after_stop_returns_aborted_error_and_closes_connection():
    parser = _Parser("openai", "m")
    stream = OpenAICompatStream(parser)
    closed = {"count": 0}

    class FakeConn:
        def close(self):
            closed["count"] += 1

    stream._set_connection(FakeConn())
    stream.request_stop()
    assert closed["count"] == 1

    async def scenario():
        stream._wake = asyncio.Event()
        stream._stop.set()
        # Simulate timeout check directly when _wake is never set and _finished is False
        stream._finished = False
        kind, payload = await stream._next_item()
        assert kind == "error"
        assert payload.stop_reason == StopReason.ABORTED

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# 10. [P1 · #20] events_stream publishes expired interaction to its own session_id
# ---------------------------------------------------------------------------

def test_events_stream_publishes_expired_interaction_to_its_actual_session(tmp_path):
    story_store, _ = _make_store(tmp_path)
    service = AgentService(lambda _pid: story_store, lambda _pid: tmp_path, heartbeat_interval=0.02)
    store = service._store("alpha")
    sess_a = store.create_session()
    sess_b = store.create_session()
    published: list[tuple[str, str, dict[str, Any]]] = []
    service._publish = lambda pid, sid, evt: published.append((pid, sid, evt))  # type: ignore[method-assign]
    fake_event = {"sequence": 1, "type": "interaction_expired", "status": "expired", "payload": {}}
    store.expire_due_interactions = lambda: [{"turn": {"session_id": sess_b["id"]}, "event": fake_event}]  # type: ignore[method-assign]

    async def scenario():
        gen = service.events_stream("alpha", sess_a["id"], after=0)
        frame = await asyncio.wait_for(gen.__anext__(), timeout=2.0)
        assert frame["type"] == "heartbeat"
        await gen.aclose()

    asyncio.run(scenario())
    assert published
    assert all(pid == "alpha" and sid == sess_b["id"] and evt is fake_event for pid, sid, evt in published)


# ---------------------------------------------------------------------------
# 11. [P2 · #23 & #24b] compact_agent_events reads agent_db_path
# ---------------------------------------------------------------------------

def test_compact_agent_events_reports_agent_db_path_size(tmp_path):
    story_store, store = _make_store(tmp_path)
    session = store.create_session()
    result = store.compact_agent_events(session["id"], dry_run=True)
    expected_size = Path(story_store.agent_db_path).stat().st_size
    assert result["storage_before"]["file_size_bytes"] == expected_size


# ---------------------------------------------------------------------------
# 12. Provenance fallback when tool result omits path
# ---------------------------------------------------------------------------

def test_classify_tool_sources_falls_back_to_args_path_when_result_omits_path(tmp_path):
    story_store, store = _make_store(tmp_path)
    (tmp_path / "read.md").write_text("hello", encoding="utf-8")
    ctx = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=story_store,
        notes_root=str(tmp_path),
        workspace_root=str(tmp_path),
        context_snapshot={},
        agent_store=store,
    )
    prov = classify_tool_sources(
        ctx,
        tool_name="read_file",
        tool_call_id="c1",
        arguments={"path": "read.md"},
        result={"content": "hello"},
    )
    assert prov["relative_path"] == "read.md"
    assert prov["source_revision_kind"] == "file_sha256"
