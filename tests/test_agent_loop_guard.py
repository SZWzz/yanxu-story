"""Harness loop-safety contracts.

0.6.0 P10：模型循环换成 Python core，`ToolLoopGuard` 那套判据一个字没动，动的是「信号从哪
里出去」。这些用例因此分两层钉：

* 网关那一层 —— core 每次工具调用都经过 `AgentToolRegistry.invoke_tool_neutral`，熔断抛的
  异常类型与措辞在那里原样可见；
* 引擎那一层 —— 被熔断的那一笔不许落到处理器，模型必须收到那句原话，且「模型停不下来」
  这一跑最终必须有一个显式终态而不是假装跑完。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "agent_core"))

from backend.agent_core.types import StopReason, TextContent, ToolResultMessage
from backend.agent_runtime.runner import CoreHarness
from backend.agent_tools import (
    AgentLoopCircuitOpen,
    AgentToolContext,
    AgentToolRegistry,
    ToolDefinition,
    ToolLoopGuard,
)
from backend.story_state import StoryStateStore
from core_script import core_script
from loop_helpers import assistant, stepping, tool_call


class _NoEvents:
    """宿主面的 `on_event` 是被 await 的；这些用例只关心终态，收下来丢弃。"""

    async def __call__(self, _event) -> None:
        return None


class _NoArgs(BaseModel):
    query: str = "same"


def test_duplicate_tool_arguments_open_the_circuit_on_second_attempt():
    guard = ToolLoopGuard()

    guard.before_call("search_story_context", {"query": "时间"})
    with pytest.raises(AgentLoopCircuitOpen, match="重复"):
        guard.before_call("search_story_context", {"query": "时间"})


def test_three_consecutive_empty_results_open_the_circuit():
    guard = ToolLoopGuard()

    for index in range(3):
        guard.before_call("search_story_context", {"query": f"q-{index}"})
        if index < 2:
            guard.observe_result({})
        else:
            with pytest.raises(AgentLoopCircuitOpen, match="空结果"):
                guard.observe_result([])


def test_repeated_non_empty_state_opens_the_circuit_before_the_hard_limit():
    # Isolate result convergence from the stricter exact-call guard.
    guard = ToolLoopGuard(max_identical_consecutive=3, max_identical_state_consecutive=2)

    guard.before_call("list_story_entities", {})
    guard.observe_result({"entities": [{"id": "ent-1"}]}, read_only=True)
    guard.before_call("list_story_entities", {})
    with pytest.raises(AgentLoopCircuitOpen, match="无进展|状态"):
        guard.observe_result({"entities": [{"id": "ent-1"}]}, read_only=True)


def test_successful_mutation_breaks_repeated_read_state_sequence():
    guard = ToolLoopGuard(max_identical_state_consecutive=2)
    current = {"scope_key": "chapter:ch-1", "content_hash": "same"}

    guard.before_call("read_blueprint", {"scope_key": "chapter:ch-1"})
    guard.observe_result(current, tool_name="read_blueprint", read_only=True)
    guard.before_call("stage_blueprint_proposal", {"content": {"kind": "chapter"}})
    guard.observe_result(
        {"scope_key": "chapter:ch-1", "proposal": {"id": "draft-1", "status": "proposed"}},
        tool_name="stage_blueprint_proposal",
        read_only=False,
    )

    # Staging intentionally leaves the adopted blueprint unchanged. Its
    # unchanged readback is not a repeated no-progress read across the write.
    guard.before_call("read_blueprint", {"scope_key": "chapter:ch-1"})
    guard.observe_result(current, tool_name="read_blueprint", read_only=True)


def test_blueprint_stale_rejection_allows_one_refresh_read_without_tripping_circuit(tmp_path):
    from backend.agent_tool_outcomes import ToolRejected

    registry = AgentToolRegistry()

    class _ReadArgs(BaseModel):
        scope_key: str

    class _StageArgs(BaseModel):
        scope_key: str

    async def read_bp(_context, args):
        return {"scope_key": args.scope_key, "content_hash": "same-hash"}

    async def stage_bp(_context, _args):
        raise ToolRejected("blueprint_stale: 缺少 expected_book_revision_id")

    registry.register(ToolDefinition(
        name="read_blueprint", description="Read bp", args_model=_ReadArgs,
        category="test", access="read", handler=read_bp,
    ))
    registry.register(ToolDefinition(
        name="stage_blueprint_proposal", description="Stage bp", args_model=_StageArgs,
        category="test", access="write", handler=stage_bp,
    ))
    context = _context(tmp_path, loop_guard=ToolLoopGuard())

    async def run():
        first = await registry.invoke_tool_neutral("read_blueprint", context, "c1", {"scope_key": "book"})
        with pytest.raises(ToolRejected, match="blueprint_stale"):
            await registry.invoke_tool_neutral("stage_blueprint_proposal", context, "c2", {"scope_key": "book"})
        second = await registry.invoke_tool_neutral("read_blueprint", context, "c3", {"scope_key": "book"})
        return first, second

    first, second = asyncio.run(run())
    assert first == second


def test_repeated_error_payloads_do_not_count_as_converged_read_state():
    guard = ToolLoopGuard(max_identical_state_consecutive=2)
    error_result = {"error": "payload_too_large", "limit": 20_000}

    guard.before_call("get_current_context", {})
    guard.observe_result(error_result, read_only=True)
    guard.before_call("get_story_rules", {})
    guard.observe_result(error_result, read_only=True)


def test_alternating_states_are_treated_as_oscillation():
    guard = ToolLoopGuard(max_identical_state_consecutive=3)

    for index, state in enumerate(("a", "b", "a", "b")):
        guard.before_call("read_story", {"index": index % 2})
        if state == "b" and index == 3:
            with pytest.raises(AgentLoopCircuitOpen, match="振荡"):
                guard.observe_result({"state": state}, read_only=True)
        else:
            guard.observe_result({"state": state}, read_only=True)


def _registry_that_counts_runs(calls: list[int], *, empty_result: bool = True) -> AgentToolRegistry:
    """`empty_result=False` 让「连续空结果」那一格熔断不参与 —— 只留重复调用或轮数上限。"""
    registry = AgentToolRegistry()

    async def empty_tool(_context, args):
        calls.append(1)
        if not empty_result:
            # 守卫看的是「同一状态被反复拿到」，所以结果必须随参数变，
            # 否则这一格测到的是进展守卫而不是轮数上限。
            return {"results": [f"第 {args.query} 条"]}
        return {"results": []}

    registry.register(
        ToolDefinition(
            name="empty_search",
            description="Return an empty result.",
            args_model=_NoArgs,
            category="test",
            access="read",
            handler=empty_tool,
        )
    )
    return registry


def _context(tmp_path, *, loop_guard: ToolLoopGuard | None) -> AgentToolContext:
    return AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        loop_guard=loop_guard,
    )


class _EntityReadArgs(BaseModel):
    entity_id: str


@pytest.mark.parametrize("parallel", [False, True])
def test_distinct_entities_with_identical_empty_relationships_are_valid_reads(tmp_path, parallel):
    registry = AgentToolRegistry()
    seen = []

    async def read_relationships(_context, args):
        seen.append(args.entity_id)
        # All before_call hooks run before any result when calls are parallel.
        await asyncio.sleep(0)
        return {"project_id": "alpha", "relationships": [], "scope": {"scope": "author"}, "withheld": []}

    registry.register(ToolDefinition(
        name="list_story_relationships", description="Read relationships", args_model=_EntityReadArgs,
        category="test", access="read", handler=read_relationships,
    ))
    context = _context(tmp_path, loop_guard=ToolLoopGuard())

    async def run():
        if parallel:
            return await asyncio.gather(*[
                registry.invoke_tool_neutral("list_story_relationships", context, f"call-{i}", {"entity_id": f"ent-{i}"})
                for i in range(4)
            ])
        return [await registry.invoke_tool_neutral("list_story_relationships", context, f"call-{i}", {"entity_id": f"ent-{i}"}) for i in range(4)]

    results = asyncio.run(run())
    assert len(results) == 4
    assert seen == [f"ent-{i}" for i in range(4)]
    assert all(result["relationships"] == [] for result in results)


def test_equal_status_from_different_tools_is_not_the_same_read_state():
    guard = ToolLoopGuard()
    for tool in ("get_entity_status", "get_chapter_status"):
        guard.before_call(tool, {"id": "one"})
        guard.observe_result({"found": False}, tool_name=tool, read_only=True)


def test_different_read_windows_with_equal_content_are_not_a_loop():
    guard = ToolLoopGuard()
    for offset in range(4):
        guard.before_call("artifact.read", {"ref": "sha256:one", "offset": offset})
        guard.observe_result({"text": "a"}, tool_name="artifact.read", read_only=True)


def test_core_can_finish_after_comparing_two_entities_with_no_relationships(tmp_path):
    registry = AgentToolRegistry()

    async def read_relationships(_context, _args):
        return {"project_id": "alpha", "relationships": [], "withheld": []}

    registry.register(ToolDefinition(
        name="list_story_relationships", description="Read relationships", args_model=_EntityReadArgs,
        category="test", access="read", handler=read_relationships,
    ))
    stream = stepping(
        assistant(tool_call("read-a", "list_story_relationships", {"entity_id": "a"}),
                  tool_call("read-b", "list_story_relationships", {"entity_id": "b"}), stop=StopReason.TOOL_USE),
        assistant(TextContent(text="两个实体都还没有关系记录。")),
    )
    outcome = asyncio.run(CoreHarness(registry, stream_fn=stream).run(
        prompt="对比两人的关系", context=_context(tmp_path, loop_guard=ToolLoopGuard()), on_event=_NoEvents(),
    ))
    assert outcome.status == "completed", outcome.detail
    assert len(stream.calls) == 2
    assert outcome.output == "两个实体都还没有关系记录。"


def test_harness_propagates_duplicate_circuit_as_terminal_signal(tmp_path):
    calls: list[int] = []
    registry = _registry_that_counts_runs(calls)

    # 第一层：引擎每次工具调用都经过的那座网关 —— 熔断原样抛出，类型与措辞与旧引擎同一句。
    guard_context = _context(tmp_path, loop_guard=ToolLoopGuard())

    async def gateway_twice():
        await registry.invoke_tool_neutral("empty_search", guard_context, "call-1", {})
        await registry.invoke_tool_neutral("empty_search", guard_context, "call-2", {})

    with pytest.raises(AgentLoopCircuitOpen, match="重复"):
        asyncio.run(gateway_twice())
    assert calls == [1], "熔断之后的第二笔不许落到处理器"

    # 第二层：同一条脚本过真引擎 —— 被熔断的那一笔仍然不落，且模型看得见那句原话。
    script = core_script(call_tools=["empty_search", "empty_search"], output_text="done")
    outcome = asyncio.run(
        CoreHarness(registry, stream_fn=script).run(
            prompt="重复检索",
            context=_context(tmp_path, loop_guard=ToolLoopGuard()),
            on_event=_NoEvents(),
        )
    )

    assert calls == [1, 1], "引擎侧只许多落一笔：第二笔一模一样的调用必须被熔断挡掉"
    assert outcome.pending is None
    # 熔断是「停下整跑」的信号，不是模型可以再试一次的失败结果。
    assert outcome.status == "failed", outcome
    assert outcome.detail["code"] == "agent_loop_circuit_open", outcome.detail
    assert "重复" in outcome.detail["message"], outcome.detail
    assert len(script.calls) <= 2, f"熔断之后还在问模型：{len(script.calls)} 次"
    assert outcome.output is None, "熔断的一跑不许带正文"


def test_a_runaway_loop_is_stopped_by_the_turn_cap(tmp_path):
    """熔断之外的那一格兜底：一直发工具调用的循环必须被轮数上限砍断，并有显式终态。

    这里刻意不带 `loop_guard`（重复调用的那一格由上一条用例管），只问「轮数上限到底递没递进
    `AgentLoopConfig.max_turns`」。旧引擎是 `UsageLimits(request=48)`；服务层递进去的就是
    `DEFAULT_REQUEST_LIMIT`（同一格的服务侧用例：
    `tests/agent_runtime/test_core_service_flow.py::test_a_run_that_hits_the_turn_cap_fails_as_usage_limit_exceeded`）。
    """

    calls: list[int] = []
    registry = _registry_that_counts_runs(calls, empty_result=False)
    # 参数每轮都不同：重复调用那一格由上一条用例管（熔断现在会停下整跑），
    # 这里要单独问的是「轮数上限到底递没递进 `AgentLoopConfig.max_turns`」。
    stream = stepping(
        *[
            assistant(
                tool_call(f"call-loop-{index}", "empty_search", {"query": f"第 {index} 次"}),
                stop=StopReason.TOOL_USE,
            )
            for index in range(8)
        ]
    )

    outcome = asyncio.run(
        CoreHarness(registry, stream_fn=stream, max_turns=4).run(
            prompt="重复检索",
            context=_context(tmp_path, loop_guard=None),
            on_event=_NoEvents(),
        )
    )

    # 精确的轮数由 core 的回合计数决定（服务侧那条用例钉的是「正好跑到上限那一格」）；
    # 这里钉的是「有界」：脚本给了 8 轮，上限 4，就必须在这里停住。
    assert 1 < len(stream.calls) < 8, f"轮数上限没递进去：模型被问了 {len(stream.calls)} 次"
    assert outcome.status == "failed", outcome.status
    assert outcome.output is None, "被砍断的一跑没有正文"
    assert outcome.detail["code"] == "usage_limit_exceeded", outcome.detail


def test_parallel_not_found_calls_in_single_batch_count_once_before_model_sees_error():
    guard = ToolLoopGuard()
    not_found_msg = (
        "Tool 'delegate_readonly_analysis' not found in active tools for this turn; "
        "it belongs to capability group 'agent.delegation' — call "
        "request_tool_capabilities(groups=['agent.delegation']) first."
    )

    def _batch(round_idx: int) -> tuple[dict, list[dict]]:
        calls = [
            {
                "type": "toolCall",
                "id": f"call-r{round_idx}-{i}",
                "name": "delegate_readonly_analysis",
                "arguments": {"instruction": f"r{round_idx}-batch {i}"},
            }
            for i in range(4)
        ]
        results = [
            {
                "tool_call_id": f"call-r{round_idx}-{i}",
                "tool_name": "delegate_readonly_analysis",
                "is_error": True,
                "content": not_found_msg,
            }
            for i in range(4)
        ]
        return {"content": calls}, results

    # Round 1: 4 parallel calls in a single turn must NOT trip the circuit before the model sees feedback.
    msg1, res1 = _batch(1)
    guard.observe_batch(msg1, res1)

    # Round 2: model still ignores feedback -> 2nd consecutive round, still below default threshold 3.
    msg2, res2 = _batch(2)
    guard.observe_batch(msg2, res2)

    # Round 3: 3rd consecutive round ignoring feedback -> circuit opens cleanly.
    msg3, res3 = _batch(3)
    with pytest.raises(AgentLoopCircuitOpen, match="不存在的工具"):
        guard.observe_batch(msg3, res3)


def test_parallel_same_tool_errors_in_single_batch_do_not_open_circuit_on_first_turn():
    guard = ToolLoopGuard()

    def _batch(round_idx: int) -> tuple[dict, list[dict]]:
        calls = [
            {
                "type": "toolCall",
                "id": f"err-r{round_idx}-{i}",
                "name": "run_chapter_settlement",
                "arguments": {"chapter_id": f"ch-{round_idx}-{i}"},
            }
            for i in range(6)
        ]
        results = [
            {
                "tool_call_id": f"err-r{round_idx}-{i}",
                "tool_name": "run_chapter_settlement",
                "is_error": True,
                "content": f"settlement failed for ch-{round_idx}-{i}",
            }
            for i in range(6)
        ]
        return {"content": calls}, results

    # Round 1: 6 parallel errors in a single batch must NOT trip before model sees feedback.
    msg1, res1 = _batch(1)
    guard.observe_batch(msg1, res1)
    # Round 2: model ignores feedback and fails again -> circuit opens cleanly on R3/R1.
    msg2, res2 = _batch(2)
    with pytest.raises(AgentLoopCircuitOpen, match="连续失败|全失败"):
        guard.observe_batch(msg2, res2)


def test_transient_provider_failure_allows_one_retry_then_guards_third_call():
    guard = ToolLoopGuard()
    args = {"chapter_id": "ch-5"}
    transient_err = {
        "status": "failed",
        "error_code": "provider_failed",
        "error_message": "模型服务返回 HTTP 503",
    }

    # Attempt 1 fails with a transient upstream 503.
    guard.before_call("run_chapter_settlement", args)
    guard.observe_result(transient_err, tool_name="run_chapter_settlement", read_only=False, raw_args=args)

    # Attempt 2 (exact same tool+args) MUST be permitted as a single retry.
    guard.before_call("run_chapter_settlement", args)
    guard.observe_result(transient_err, tool_name="run_chapter_settlement", read_only=False, raw_args=args)

    # Attempt 3 (exact same tool+args again after retry also failed) MUST still open circuit.
    with pytest.raises(AgentLoopCircuitOpen, match="重复"):
        guard.before_call("run_chapter_settlement", args)

    # Deterministic (non-transient) failures still block immediate identical retries.
    guard2 = ToolLoopGuard()
    guard2.before_call("run_chapter_settlement", args)
    guard2.observe_result(
        {"status": "failed", "error_code": "chapter_not_found", "error_message": "章节不存在"},
        tool_name="run_chapter_settlement",
        read_only=False,
        raw_args=args,
    )
    with pytest.raises(AgentLoopCircuitOpen, match="重复"):
        guard2.before_call("run_chapter_settlement", args)
