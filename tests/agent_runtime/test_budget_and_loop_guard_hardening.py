"""Tests for dispatch-budget decoupling, full-path loop guard, and controlled finalization."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_core"))

from backend.agent_child_policy import (
    CHILD_POLICY_VERSION,
    DEFAULT_CHILD_POLICY,
    DEFAULT_ROOT_DISPATCH_LIMIT,
    DEFAULT_ROOT_REQUEST_LIMIT,
    ChildRequest,
)
from backend.agent_core.types import StopReason, SystemMessage, TextContent, ToolCall, ToolResultMessage
from backend.agent_environment import DEFAULT_AGENT_ENV_ID, AgentEnvironment
from backend.agent_harness import DEFAULT_REQUEST_LIMIT
from backend.agent_runtime.plan_service_runtime import _owner_policies
from backend.agent_runtime.runner import MAX_AUTOMATIC_OUTPUT_CONTINUATIONS, CoreHarness
from backend.agent_runtime.typed_budget import ToolDispatchMeter, TypedBudgetLedger
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import (
    AgentLoopCircuitOpen,
    AgentToolContext,
    AgentToolRegistry,
    ToolDefinition,
    ToolLoopGuard,
    build_story_tool_registry,
)
from backend.story_state import StoryStateStore
from loop_helpers import assistant, stepping, tool_call
from yanxu_harness.tasks import BudgetUnit


class _NoEvents:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def __call__(self, event: Any) -> None:
        self.events.append(event)

    def of(self, event_type: str) -> list[Any]:
        return [e for e in self.events if getattr(e, "type", None) == event_type]


class _AnyArgs(BaseModel):
    key: str = "a"


def _make_context(tmp_path: Path, *, loop_guard: ToolLoopGuard | None = None, meter: Any = None) -> AgentToolContext:
    notes = tmp_path / "notes"
    notes.mkdir(exist_ok=True)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    return AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=story,
        notes_root=notes,
        workspace_root=notes,
        context_snapshot={"scope": "author"},
        authorization_mode="auto",
        loop_guard=loop_guard,
        dispatch_meter=meter,
    )


def _assistant_call_msg(*calls: tuple[str, str, dict[str, Any]]) -> Any:
    return assistant(
        *(tool_call(call_id, name, args) for call_id, name, args in calls),
        stop=StopReason.TOOL_USE,
    )


def _tool_res(
    call_id: str,
    name: str,
    text: str,
    *,
    is_error: bool = False,
    details: dict[str, Any] | None = None,
) -> ToolResultMessage:
    return ToolResultMessage(
        tool_call_id=call_id,
        tool_name=name,
        content=[TextContent(text=text)],
        details=details or {},
        is_error=is_error,
    )


# ---------------------------------------------------------------------------
# 1. Quota constants & decoupling
# ---------------------------------------------------------------------------


def test_default_quota_constants_are_aligned_and_decoupled(tmp_path: Path) -> None:
    assert DEFAULT_REQUEST_LIMIT == 64
    assert DEFAULT_ROOT_REQUEST_LIMIT == 1000.0
    assert DEFAULT_ROOT_DISPATCH_LIMIT == 256
    assert DEFAULT_CHILD_POLICY.budget_units[BudgetUnit.MODEL_REQUESTS.value] == 64.0
    assert ChildRequest(instruction="核对").budget_amount == 48.0
    assert CHILD_POLICY_VERSION == "child-policy-v5"
    assert MAX_AUTOMATIC_OUTPUT_CONTINUATIONS == 6

    default_env = AgentEnvironment(tmp_path, DEFAULT_AGENT_ENV_ID)
    custom_env = AgentEnvironment(tmp_path, "agent_custom")
    assert default_env.default_profile_payload()["max_requests"] == 64
    assert custom_env.default_profile_payload()["max_requests"] == 32

    root_policy, plan_policy = _owner_policies(
        namespace="alpha", plan_id="plan-1", task_id="task-1", session_id="s-1", limit=64, dispatch_limit=256
    )
    assert root_policy.limit_for("model_requests").limit == 64
    assert root_policy.limit_for("dispatches").limit == 256
    assert plan_policy.limit_for("model_requests").limit == 64
    assert plan_policy.limit_for("dispatches").limit == 256


def test_typed_ledger_decouples_dispatches_and_supports_more_than_50_parallel_calls(tmp_path: Path) -> None:
    from backend.agent_control_store import AgentControlStore

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    AgentStore(story)
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path,
        registry_factory=build_story_tool_registry,
    )
    assert service.agent_root_request_limit == 1000.0
    assert service.agent_root_dispatch_limit == 4000

    control = AgentControlStore(story, enable_typed_budgets=True)
    try:
        ledger = TypedBudgetLedger(control.require_typed_budgets(), namespace="alpha")

        async def scenario() -> tuple[int, dict[str, Any], dict[str, Any], bool]:
            await ledger.ensure_root(
                root_task_id="turn-parallel",
                session_id="s-1",
                limit=64,
                dispatch_limit=256,
            )
            meter = ToolDispatchMeter(ledger, root_task_id="turn-parallel", limit=256)
            granted = 0
            for idx in range(60):
                res = await meter.reserve(
                    dispatch_identity=f"tool:op-{idx}:attempt-1",
                    request_instance=f"op-{idx}",
                )
                assert res is not None, f"call {idx} should not be budget_refused"
                await meter.settle(res)
                granted += 1
            snap = await meter.refresh_balance()
            model_bal = await ledger.balance(root_task_id="turn-parallel", limit=64, unit="model_requests")
            return granted, snap, model_bal, meter.exhausted

        granted, snap, model_bal, exhausted = asyncio.run(scenario())
        assert granted == 60
        assert snap["limit"] == 256
        assert snap["used"] == 60
        assert snap["available"] == 196
        assert model_bal["limit"] == 64
        assert exhausted is False
    finally:
        control.close()


def test_typed_ledger_defaults_dispatch_limit_to_request_limit_for_backward_compat(tmp_path: Path) -> None:
    from backend.agent_control_store import AgentControlStore

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    AgentStore(story)
    control = AgentControlStore(story, enable_typed_budgets=True)
    try:
        ledger = TypedBudgetLedger(control.require_typed_budgets(), namespace="alpha")

        async def scenario() -> tuple[dict[str, Any], dict[str, Any], bool]:
            await ledger.ensure_root(root_task_id="turn-compat", session_id="s-1", limit=2)
            meter = ToolDispatchMeter(ledger, root_task_id="turn-compat")
            r1 = await meter.reserve(dispatch_identity="t1")
            assert r1 is not None
            await meter.settle(r1)
            r2 = await meter.reserve(dispatch_identity="t2")
            assert r2 is not None
            await meter.settle(r2)
            r3 = await meter.reserve(dispatch_identity="t3")
            assert r3 is None
            exhausted_flag = meter.exhausted
            snap = await meter.refresh_balance()
            # Re-reserving an already-seen id must NOT look like budget exhaustion on a fresh meter
            model_bal = await ledger.balance(root_task_id="turn-compat", limit=2, unit="model_requests")
            return snap, model_bal, exhausted_flag

        snap, model_bal, exhausted_flag = asyncio.run(scenario())
        assert exhausted_flag is True
        assert snap["limit"] == 2 and snap["available"] == 0
        assert model_bal["limit"] == 2
    finally:
        control.close()


# ---------------------------------------------------------------------------
# 2. Controlled finalization (Plan A) & single soft warning
# ---------------------------------------------------------------------------


def test_dispatch_budget_exhaustion_triggers_toolless_finalization_plan_a(tmp_path: Path) -> None:
    from backend.agent_control_store import AgentControlStore

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    AgentStore(story)
    control = AgentControlStore(story, enable_typed_budgets=True)
    try:
        ledger = TypedBudgetLedger(control.require_typed_budgets(), namespace="alpha")
        asyncio.run(
            ledger.ensure_root(
                root_task_id="turn-1",
                session_id="session-1",
                limit=10,
                dispatch_limit=1,
            )
        )
        meter = ToolDispatchMeter(ledger, root_task_id="turn-1", limit=1)

        registry = AgentToolRegistry()
        executed: list[str] = []

        async def ok_read(_ctx: Any, args: _AnyArgs) -> dict[str, Any]:
            executed.append(args.key)
            return {"value": f"content-{args.key}"}

        registry.register(
            ToolDefinition(
                name="inspect_item",
                description="Read one item",
                args_model=_AnyArgs,
                category="test",
                access="read",
                handler=ok_read,
            )
        )

        seen_tools_per_call: list[list[str]] = []
        seen_system_texts: list[list[str]] = []

        async def scripted_stream(_model: Any, ctx: Any, _options: Any = None) -> Any:
            from backend.agent_core.messages import get_current_tools

            current_tools = [t.name for t in get_current_tools(list(ctx.messages))]
            seen_tools_per_call.append(current_tools)
            seen_system_texts.append(
                [str(m.content) for m in ctx.messages if isinstance(m, SystemMessage)]
            )
            if len(seen_tools_per_call) == 1:
                return await stepping(
                    assistant(tool_call("c1", "inspect_item", {"key": "k1"}), stop=StopReason.TOOL_USE)
                )(_model, ctx, _options)
            return await stepping(assistant(TextContent(text="已完成 k1 的核查，k2 待下一回合继续。")))(
                _model, ctx, _options
            )

        context = _make_context(tmp_path, loop_guard=ToolLoopGuard(), meter=meter)
        sink = _NoEvents()
        outcome = asyncio.run(
            CoreHarness(registry, stream_fn=scripted_stream, max_turns=6).run(
                prompt="核查 k1 和 k2", context=context, on_event=sink
            )
        )

        assert executed == ["k1"]
        assert len(seen_tools_per_call) == 2
        assert "inspect_item" in seen_tools_per_call[0]
        assert seen_tools_per_call[1] == [], f"收尾轮必须清空工具声明: {seen_tools_per_call[1]}"
        assert any("工具调用配额已用尽" in t for t in seen_system_texts[1])
        assert outcome.status == "completed", outcome.detail
        assert "已达到工具调用额度上限" in (outcome.output or "")
        assert "继续" in (outcome.output or "")
        assert sink.of("budget_notice"), "应发出 budget_notice 事件留痕"
    finally:
        control.close()


def test_soft_budget_warning_is_injected_only_once_below_20_percent(tmp_path: Path) -> None:
    from backend.agent_control_store import AgentControlStore

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    AgentStore(story)
    control = AgentControlStore(story, enable_typed_budgets=True)
    try:
        ledger = TypedBudgetLedger(control.require_typed_budgets(), namespace="alpha")
        asyncio.run(
            ledger.ensure_root(
                root_task_id="turn-1",
                session_id="session-1",
                limit=10,
                dispatch_limit=10,
            )
        )
        meter = ToolDispatchMeter(ledger, root_task_id="turn-1", limit=10)
        # Pre-consume 8 dispatches so 2/10 (20%) remain after refresh_balance
        for idx in range(7):
            res = asyncio.run(meter.reserve(dispatch_identity=f"pre-{idx}"))
            assert res is not None
            asyncio.run(meter.settle(res))

        registry = AgentToolRegistry()

        async def ok_read(_ctx: Any, args: _AnyArgs) -> dict[str, Any]:
            return {"value": f"v-{args.key}"}

        registry.register(
            ToolDefinition(
                name="inspect_item",
                description="Read one item",
                args_model=_AnyArgs,
                category="test",
                access="read",
                handler=ok_read,
            )
        )

        warning_counts: list[int] = []

        async def scripted_stream(_model: Any, ctx: Any, _options: Any = None) -> Any:
            warn_count = sum(
                1 for m in ctx.messages if isinstance(m, SystemMessage) and "工具配额提醒" in str(m.content)
            )
            warning_counts.append(warn_count)
            step = len(warning_counts)
            if step <= 2:
                return await stepping(
                    assistant(tool_call(f"c{step}", "inspect_item", {"key": f"k{step}"}), stop=StopReason.TOOL_USE)
                )(_model, ctx, _options)
            return await stepping(assistant(TextContent(text="收尾完成。")))(_model, ctx, _options)

        context = _make_context(tmp_path, loop_guard=ToolLoopGuard(), meter=meter)
        outcome = asyncio.run(
            CoreHarness(registry, stream_fn=scripted_stream, max_turns=6).run(
                prompt="读两项", context=context, on_event=_NoEvents()
            )
        )

        assert outcome.status == "completed", outcome.detail
        # Call 1: 0 warnings; Call 2 (2/10 left): 1 warning; Call 3 (1/10 left): still 1 warning (injected once!)
        assert warning_counts == [0, 1, 1], warning_counts
    finally:
        control.close()


# ---------------------------------------------------------------------------
# 3. Full-path ToolLoopGuard circuit breaker rules & anti-false-positive rules
# ---------------------------------------------------------------------------


def test_loop_guard_r4_tool_not_found_three_times_opens_circuit() -> None:
    guard = ToolLoopGuard()
    for idx in range(2):
        name = f"ghost_tool_{idx}"
        guard.observe_batch(
            _assistant_call_msg((f"c{idx}", name, {"x": idx})),
            [_tool_res(f"c{idx}", name, f"Tool {name} not found", is_error=True)],
        )
    with pytest.raises(AgentLoopCircuitOpen) as excinfo:
        guard.observe_batch(
            _assistant_call_msg(("c2", "ghost_tool_2", {"x": 2})),
            [_tool_res("c2", "ghost_tool_2", "Tool ghost_tool_2 not found", is_error=True)],
        )
    assert excinfo.value.reason == "repeated_tool_error"


def test_loop_guard_r1_five_consecutive_errors_opens_circuit_and_success_resets() -> None:
    guard = ToolLoopGuard()
    # 4 failures across different tools in one batch
    calls = [(f"c{i}", f"tool_{i}", {"i": i}) for i in range(4)]
    results = [_tool_res(f"c{i}", f"tool_{i}", f"Invalid arg {i}", is_error=True) for i in range(4)]
    guard.observe_batch(_assistant_call_msg(*calls), results)

    # 1 success resets consecutive count
    guard.observe_batch(
        _assistant_call_msg(("ok", "tool_ok", {"i": 99})),
        [_tool_res("ok", "tool_ok", "ok", is_error=False)],
    )

    # Now 4 more errors must NOT trip yet
    calls2 = [(f"d{i}", f"tool_b_{i}", {"i": i}) for i in range(4)]
    results2 = [_tool_res(f"d{i}", f"tool_b_{i}", f"Boom {i}", is_error=True) for i in range(4)]
    guard.observe_batch(_assistant_call_msg(*calls2), results2)

    # Wait: 5th error in same streak trips R1 (use 2nd batch of 1 error to avoid R2 which is 3 failed turns)
    with pytest.raises(AgentLoopCircuitOpen) as excinfo:
        guard.observe_batch(
            _assistant_call_msg(("d4", "tool_b_4", {"i": 4})),
            [_tool_res("d4", "tool_b_4", "Boom 4", is_error=True)],
        )
    assert excinfo.value.reason == "repeated_tool_error"


def test_loop_guard_r2_three_consecutive_all_failed_turns_opens_circuit() -> None:
    guard = ToolLoopGuard()
    for turn in range(2):
        guard.observe_batch(
            _assistant_call_msg((f"c{turn}", f"tool_{turn}", {"t": turn})),
            [_tool_res(f"c{turn}", f"tool_{turn}", f"Error {turn}", is_error=True)],
        )
    with pytest.raises(AgentLoopCircuitOpen) as excinfo:
        guard.observe_batch(
            _assistant_call_msg(("c2", "tool_2", {"t": 2})),
            [_tool_res("c2", "tool_2", "Error 2", is_error=True)],
        )
    assert excinfo.value.reason == "repeated_tool_error"


def test_loop_guard_r3_same_tool_tweaked_args_four_failures_opens_circuit() -> None:
    guard = ToolLoopGuard()
    calls = [(f"c{i}", "write_chapter", {"chapter_id": f"ch-{i}"}) for i in range(3)]
    results = [_tool_res(f"c{i}", "write_chapter", f"Rejected {i}", is_error=True) for i in range(3)]
    guard.observe_batch(_assistant_call_msg(*calls), results)

    with pytest.raises(AgentLoopCircuitOpen) as excinfo:
        guard.observe_batch(
            _assistant_call_msg(("c3", "write_chapter", {"chapter_id": "ch-3"})),
            [_tool_res("c3", "write_chapter", "Rejected 3", is_error=True)],
        )
    assert excinfo.value.reason == "repeated_tool_error"


def test_loop_guard_r4_identical_error_twice_opens_circuit() -> None:
    guard = ToolLoopGuard()
    guard.observe_batch(
        _assistant_call_msg(("c1", "write_chapter", {"chapter_id": "ch-1"})),
        [_tool_res("c1", "write_chapter", "Rejected", is_error=True)],
    )
    with pytest.raises(AgentLoopCircuitOpen) as excinfo:
        guard.observe_batch(
            _assistant_call_msg(("c2", "write_chapter", {"chapter_id": "ch-1"})),
            [_tool_res("c2", "write_chapter", "Rejected", is_error=True)],
        )
    assert excinfo.value.reason == "duplicate_tool_call"


def test_loop_guard_r5_sliding_window_catches_abc_readonly_loop_and_write_resets() -> None:
    guard = ToolLoopGuard()
    pattern = [("A", {"q": 1}), ("B", {"q": 2}), ("C", {"q": 3})]
    # A B C A B C -> each appears 2 times (allowed)
    for round_idx in range(2):
        for idx, (name, args) in enumerate(pattern):
            cid = f"r{round_idx}-{idx}"
            guard.observe_batch(
                _assistant_call_msg((cid, f"read_{name}", args)),
                [_tool_res(cid, f"read_{name}", f"data-{name}-{round_idx}", is_error=False)],
                tool_access_resolver=lambda _n: "read",
            )
    # 3rd A trips sliding window
    with pytest.raises(AgentLoopCircuitOpen) as excinfo:
        guard.observe_batch(
            _assistant_call_msg(("r2-0", "read_A", {"q": 1})),
            [_tool_res("r2-0", "read_A", "data-A-2", is_error=False)],
            tool_access_resolver=lambda _n: "read",
        )
    assert excinfo.value.reason == "duplicate_tool_call"

    # Anti-false-positive: successful write clears readonly window (read -> write -> read -> write -> read)
    guard2 = ToolLoopGuard()
    for step in range(3):
        guard2.observe_batch(
            _assistant_call_msg((f"r{step}", "read_A", {"q": 1})),
            [_tool_res(f"r{step}", "read_A", f"v-{step}", is_error=False)],
            tool_access_resolver=lambda _n: "read",
        )
        guard2.observe_batch(
            _assistant_call_msg((f"w{step}", "write_A", {"content": f"c-{step}"})),
            [_tool_res(f"w{step}", "write_A", f"written-{step}", is_error=False)],
            tool_access_resolver=lambda _n: "write",
        )


def test_loop_guard_ignores_deferred_budget_refused_and_capability_requests() -> None:
    guard = ToolLoopGuard()
    for idx in range(5):
        guard.observe_batch(
            _assistant_call_msg((f"d{idx}", "ask_user", {"q": "same"})),
            [_tool_res(f"d{idx}", "ask_user", "waiting", is_error=False, details={"storyide_suspend": {"kind": "question"}})],
        )
        guard.observe_batch(
            _assistant_call_msg((f"b{idx}", "read_item", {"k": "same"})),
            [_tool_res(f"b{idx}", "read_item", "budget_refused: exhausted", is_error=True)],
        )
        guard.observe_batch(
            _assistant_call_msg((f"cap{idx}", "request_tool_capabilities", {"groups": ["story.write"]})),
            [_tool_res(f"cap{idx}", "request_tool_capabilities", "queued", is_error=False)],
        )


def test_core_harness_batch_circuit_stops_on_repeated_tool_not_found(tmp_path: Path) -> None:
    registry = AgentToolRegistry()
    stream = stepping(
        assistant(tool_call("c1", "missing_alpha", {"x": 1}), stop=StopReason.TOOL_USE),
        assistant(tool_call("c2", "missing_beta", {"x": 2}), stop=StopReason.TOOL_USE),
        assistant(tool_call("c3", "missing_gamma", {"x": 3}), stop=StopReason.TOOL_USE),
        assistant(TextContent(text="should never reach here")),
    )
    outcome = asyncio.run(
        CoreHarness(registry, stream_fn=stream, max_turns=6).run(
            prompt="试三次不存在的工具",
            context=_make_context(tmp_path, loop_guard=ToolLoopGuard()),
            on_event=_NoEvents(),
        )
    )
    assert outcome.status == "failed", outcome
    assert outcome.detail["code"] == "agent_loop_circuit_open", outcome.detail
    assert outcome.detail["reason"] == "repeated_tool_error", outcome.detail
    assert len(stream.calls) == 3
