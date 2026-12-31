"""RB03：请求额度的持久事实、最后一次收尾与部分结果。

三个缺口里的第二个（见 `docs/implementation/reviews/2026-10-19-child-budget-and-age-audit.md`）：
孩子申请 3 次、消耗 3 次，第三个请求还在开新读取，终态 `usage_limit_exceeded` 且没有任何
可交付的缺项/部分结论。合同（计划 §2.2）：

* 额度单位始终是**模型请求次数**，`requested / granted / charged / remaining` 是四个分开的持久事实；
* N=0 准入拒绝；N≥1 保留**原额度内的最后一次**给收尾 —— 不是 `N+1`，也不是「再发一次解释拒绝」；
* 最后一次请求要真的收紧可声明工具（声明、manifest、网关与 wire 一致），并要求交付缺项；
* 完成度（complete/partial/none）与执行终态（succeeded/failed/cancelled/outcome_unknown）分开。

这一组用真 `ReadonlyChildRunner` + 真账本 + 脚本流跑，不调真实 Provider。
"""

from __future__ import annotations

import asyncio
import itertools
import sys
from pathlib import Path
from typing import Any

import pytest

from backend.agent_child_runner import ReadonlyChildRunner
from backend.agent_store import AgentStore
from backend.agent_core.types import StopReason
from backend.agent_tools import AgentToolContext, AgentToolRegistry, build_story_tool_registry
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import core_script  # noqa: E402
from subagent_readback_fixtures import (  # noqa: E402
    ARTIFACT_READ_TOOL,
    SIX_CHILD_BUSINESS_TOOLS,
    declared_tool_names,
    tool_result_messages,
    write_readback_rules,
)

_CHILD_IDS = itertools.count(1)

#: 收尾请求允许的声明集（服务端在最后一次请求上钉死的那个集合）。
FINALIZATION_ONLY_TOOLS = ()


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=60))


def _setup(tmp_path: Path):
    notes = tmp_path / "notes"
    write_readback_rules(notes)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="budget", prompt="核对年龄口径")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=notes,
        workspace_root=notes,
        operation_journal=journal,
        worker_id="worker",
        lease_token=attempt["lease_token"],
        authorization_mode="auto",
        context_snapshot={"scope": "author"},
    )
    return story, journal, turn, context


def _runner(journal, context, stream, **overrides):
    kwargs = {
        "registry": build_story_tool_registry(),
        "journal": journal,
        "story_store": context.store,
        "notes_root": context.notes_root,
        "stream_fn": stream,
        "model": None,
        "parent_context": context,
        "scope_refs": (),
        "parent_remaining_budget": 8.0,
        "visible_tool_names": SIX_CHILD_BUSINESS_TOOLS,
        "child_run_id_factory": lambda: f"child-budget-{next(_CHILD_IDS)}",
        "material_reader": lambda ref: None,
        "call_id": "call-budget-1",
        "model_action_id": "action-budget-1",
    }
    kwargs.update(overrides)
    return ReadonlyChildRunner(**kwargs)


class _ExplorationScript:
    """每一轮只开**一个新**读取、从不主动收尾 —— 用来把额度放到最后一格（收尾请求）。

    收尾请求里它仍然再要一个工具：那是"被明确拒绝的探索"，宿主必须记下证据，
    而不是多发一次请求去解释拒绝（AC10/12）。
    """

    def __init__(self, *, tools=("get_story_rules", "list_story_entities"), answer: str = "") -> None:
        self.tools = tuple(str(name) for name in tools)
        self.answer = str(answer)
        self.calls: list[Any] = []

    async def __call__(self, model: Any, context: Any, options: Any = None) -> Any:
        from subagent_readback_fixtures import text_stream, tool_call_stream

        await asyncio.sleep(0)
        self.calls.append(context)
        done = len(tool_result_messages(context))
        if done < len(self.tools):
            return tool_call_stream(self.tools[done], {}, call_id=f"explore-{done + 1}")
        if self.tools and not self.answer:
            # 给了答案就在收尾轮交付；没给答案的变体（AC12）在收尾轮再要一次探索 ——
            # 服务端已经把声明收成空集，那次调用会被明确拒绝并留下证据。
            return tool_call_stream(self.tools[0], {}, call_id="finalize-explore")
        return text_stream(self.answer)


def _request(**overrides):
    payload = {
        "instruction": "核对顾宁的年龄口径。",
        "material_refs": (),
        "tools": SIX_CHILD_BUSINESS_TOOLS,
        "budget": 3.0,
    }
    payload.update(overrides)
    return payload


def test_a_zero_request_grant_is_refused_before_any_dispatch(tmp_path):
    """RB-AC08：N=0 在准入就被拒，不派发、不建孩子、也不"赠送"一次。"""

    _story, journal, turn, context = _setup(tmp_path)
    stream = core_script(output_text="不该跑到这里")
    runner = _runner(journal, context, stream)
    payload = _run(runner.delegate(_request(budget=0)))

    assert payload["status"] == "refused", payload
    assert payload["code"] == "parent-budget-insufficient"
    assert stream.calls == [], "0 次额度也发出了一次模型请求"
    assert journal.list_child_runs(turn["id"]) == []


def test_a_three_request_scenario_that_fits_delivers_a_complete_result(tmp_path):
    """RB-AC11：3 次额度够用的固定场景给出带来源的完整结论。

    场景：第 1、2 次取证（各一次读取），第 3 次是收尾请求 —— 它交出**指名了已读来源**的正文，
    于是完成度是 complete（不是 partial）。这正是「3 次足够」与「3 次不够」的分界。
    """

    _story, journal, _turn, context = _setup(tmp_path)
    stream = _ExplorationScript(
        tools=("get_story_rules", "list_story_entities"),
        answer="结论：第 1 条与第 2 条一致（get_story_rules、list_story_entities 都已核）。",
    )
    runner = _runner(journal, context, stream)
    payload = _run(runner.delegate(_request()))

    assert payload["status"] == "succeeded", payload
    assert payload["completion"] == "complete", payload
    assert payload["findings"].startswith("结论：第 1 条与第 2 条一致")
    assert payload["checked"], "完整结论必须能指出实际读到了什么（来源证据）"
    assert payload["budget"] == {
        "requested": 3.0,
        "granted": 3.0,
        "charged": 3.0,
        "remaining": 0.0,
        "unit": "model_requests",
        "limited_by_cap": False,
        "finalization_used": True,
    }, payload["budget"]
    assert len(stream.calls) == 3


def test_the_last_granted_request_is_a_finalization_turn_with_tightened_tools(tmp_path):
    """RB-AC09/10：额度用尽前的那一次是收尾请求，声明被收紧，且不多发请求。"""

    _story, journal, _turn, context = _setup(tmp_path)
    # 每一轮都开新读取、从不收尾：额度内最后一次必须是收尾，随后按未完成交付。
    stream = _ExplorationScript(tools=("get_story_rules", "list_story_entities"), answer="")
    runner = _runner(journal, context, stream)
    payload = _run(runner.delegate(_request()))

    assert len(stream.calls) == 3, f"实际派发 {len(stream.calls)} 次，不是获批的 3 次"
    final_declared = declared_tool_names(stream.calls[-1])
    assert final_declared == set(FINALIZATION_ONLY_TOOLS), (
        f"最后一次请求还在声明探索工具：{sorted(final_declared)}"
    )
    assert not (set(SIX_CHILD_BUSINESS_TOOLS) & final_declared), "最后一次请求仍可继续探索"
    assert payload["status"] == "failed", payload
    assert payload["completion"] in {"partial", "none"}, payload
    assert payload["stop_reason"] == "child_request_budget_exhausted", payload
    assert payload["budget"]["charged"] == 3.0 and payload["budget"]["remaining"] == 0.0, payload["budget"]
    # 收尾请求里模型又要探索：这是被明确拒绝的探索，要留证据，且不因此多发一次。
    assert payload["budget_violations"], "收尾时的新探索没有被记下来"
    assert any("整理最终结论时不能再使用工具" in item for item in payload["unverified"])
    assert journal.child_charged_requests(str(payload["source"]["child_run_id"])) == 3.0


def test_a_child_that_stops_early_still_reports_the_remaining_grant(tmp_path):
    """RB-AC07/13：请求/获批/已用/剩余是四个分开的事实，策略 cap 如实显示。"""

    story, journal, _turn, context = _setup(tmp_path)
    entity = StoryStateStore(story.root, project_id="alpha") if False else None
    # 绑一份资料："完整交付必须能指出读到了什么"是 RB03 的结构校验，所以这一例给得出证据。
    entity_id = story.create_entity(kind="character", name="顾宁", summary="十三岁入铺")["id"]
    stream = core_script(output_text=f"只跑一次就收尾：{entity_id} 已核。")
    runner = _runner(
        journal,
        context,
        stream,
        scope_refs=(entity_id,),
        material_reader=lambda ref: story.get_entity(ref),
    )
    payload = _run(runner.delegate(_request(material_refs=(entity_id,), budget=3.0)))

    assert payload["status"] == "succeeded", payload
    assert payload["budget"]["requested"] == 3.0
    assert payload["budget"]["granted"] == 3.0
    assert payload["budget"]["charged"] == 1.0
    assert payload["budget"]["remaining"] == 2.0
    assert payload["completion"] == "complete"

    # 申请 80、策略上限 64：获批要如实显示 64，而不是把申请值当成获批值。
    # 换一个 call id / 动作批次 = 另一次委派（同一个 spawn 身份是「同一次委派」的幂等键）。
    capped_stream = core_script(output_text=f"换一个任务：{entity_id} 已核。")
    capped_runner = _runner(
        journal,
        context,
        capped_stream,
        scope_refs=(entity_id,),
        material_reader=lambda ref: story.get_entity(ref),
        parent_remaining_budget=80.0,
        call_id="call-budget-2",
        model_action_id="action-budget-2",
    )
    capped = _run(capped_runner.delegate(_request(material_refs=(entity_id,), budget=80.0, instruction="换一个任务")))
    assert capped["status"] == "succeeded", capped
    assert capped["budget"]["requested"] == 80.0, capped["budget"]
    assert capped["budget"]["granted"] == 64.0, capped["budget"]
    assert capped["budget"]["limited_by_cap"] is True, capped["budget"]


def test_a_context_overflow_retry_passes_the_same_budget_gate(tmp_path):
    """RB-AC14：重发不是免费线路 —— 它必须与首次派发过同一道预算闸门。

    这里直接用真 `CoreHarness` + 同一个 `dispatch_guard` 口（孩子的逐次占用就装在这个口上）：
    第一次派发溢出、宿主尝试压缩后重发 —— 闸门允许时重发才真的发生，拒绝时一次也不发。
    """

    from tests.agent_runtime.test_core_runner import (
        _ProviderFrameStream,
        _SequencedProvider,
        _Sink,
        _said,
        _setup as _core_setup,
        _text,
        run,
    )
    from backend.agent_core.types import Model, SystemMessage, UserMessage
    from backend.agent_runtime.runner import CoreHarness

    _store, _journal, _chapter, tool_context = _core_setup(tmp_path)
    overflow = _ProviderFrameStream(
        _said(stop=StopReason.ERROR, error="provider_context_overflow: context window exceeded"),
        [{"type": "error"}],
    )
    retry = _ProviderFrameStream(_said(_text("压缩后继续完成。")))
    stream = _SequencedProvider(overflow, retry)

    async def project(messages, active_messages, _model, _report, _signal):
        systems = [message for message in messages if isinstance(message, SystemMessage)]
        current = [message for message in active_messages if isinstance(message, UserMessage)]
        return [*systems, UserMessage(content="旧对话摘要"), *current]

    allowed: list[float] = []

    def guard() -> str:
        # 前两次放行（首次 + 重发），第三次起拒绝：模拟「额度两格，一格一次」。
        if len(allowed) >= 2:
            return "child-budget-exhausted: 额度已经用尽"
        allowed.append(1.0)
        return ""

    outcome = run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=stream,
            model=Model(id="fixture", provider="fixture", context_window=1_000_000, max_output_tokens=256),
            context_projector=project,
            dispatch_guard=guard,
        ).run(prompt="继续当前章节", context=tool_context, on_event=_Sink())
    )
    assert outcome.status == "completed", outcome.detail
    assert len(allowed) == 2, f"首次与重发共应占用 2 格，实际 {len(allowed)}"

    # 闸门在重发前拒绝：这一次重发**一次也不发**出去（stub 只被调用一次）。
    retried: list[int] = []

    def refusing_guard() -> str:
        retried.append(1)
        return "child-budget-exhausted: 额度已经用尽" if len(retried) > 1 else ""

    blocked = run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=_SequencedProvider(
                _ProviderFrameStream(
                    _said(stop=StopReason.ERROR, error="provider_context_overflow: again"),
                    [{"type": "error"}],
                ),
                _ProviderFrameStream(_said(_text("不该发生。"))),
            ),
            model=Model(id="fixture", provider="fixture", context_window=1_000_000, max_output_tokens=256),
            context_projector=project,
            dispatch_guard=refusing_guard,
        ).run(prompt="继续当前章节", context=tool_context, on_event=_Sink())
    )
    assert blocked.status == "failed", blocked.status
    assert len(retried) == 2, "闸门只该被问两次（首次 + 重发前）"


@pytest.mark.parametrize("budget", [1, 3])
def test_a_provider_failure_is_not_reported_as_a_budget_stop(tmp_path, budget):
    """RB-AC13：Provider 故障、取消与额度耗尽各自保留，不混成一种。"""

    _story, journal, _turn, context = _setup(tmp_path)
    stream = core_script(error="provider_unavailable: 上游连接失败")
    runner = _runner(journal, context, stream)
    payload = _run(runner.delegate(_request(budget=budget)))

    assert payload["status"] == "failed", payload
    assert payload["completion"] == "none", payload
    assert str(payload["stop_reason"]).startswith("provider"), payload
    assert payload["stop_reason"] != "child_request_budget_exhausted"


def test_the_readback_dependency_does_not_invent_an_extra_request(tmp_path):
    """RB-AC14：读回闭包只影响声明，不会自己多花一次请求。"""

    _story, journal, _turn, context = _setup(tmp_path)
    stream = core_script(call_tools=["get_story_rules"], output_text="结论：读回依赖没有多吃额度。")
    runner = _runner(journal, context, stream)
    payload = _run(runner.delegate(_request()))

    assert payload["status"] == "succeeded", payload
    assert len(stream.calls) == 2, "读回依赖改变了实际派发次数"
    assert payload["budget"]["charged"] == 2.0
    tools = tuple(payload["authorization"]["tools"])
    assert ARTIFACT_READ_TOOL in tools


def test_one_request_is_the_finalization_slot_and_explains_the_gap(tmp_path):
    """RB-AC08：1 次额度可解释缺证据 —— 它就是收尾请求，没有免费第二次。"""

    _story, journal, _turn, context = _setup(tmp_path)
    stream = core_script(call_tools=["get_story_rules"], output_text="不该跑到这里。")
    runner = _runner(journal, context, stream)
    payload = _run(runner.delegate(_request(budget=1.0)))

    assert len(stream.calls) == 1, "N=1 的额度发了不止一次请求"
    declared = declared_tool_names(stream.calls[0])
    assert declared == set(FINALIZATION_ONLY_TOOLS), (
        f"N=1 时第一次请求就是收尾请求，不能先探索：{sorted(declared)}"
    )
    assert payload["status"] == "failed", payload
    assert payload["completion"] in {"partial", "none"}, payload
    assert payload["stop_reason"] == "child_request_budget_exhausted", payload
    assert payload["budget"]["charged"] == 1.0 and payload["budget"]["granted"] == 1.0, payload["budget"]
    assert journal.child_charged_requests(str(payload["source"]["child_run_id"])) == 1.0
    assert any("最后一次请求" in str(item) for item in payload["unverified"]), payload["unverified"]


def test_an_explicit_eight_request_policy_is_honored_and_the_last_slot_finalizes(tmp_path):
    """RB-AC09：显式配置的策略 N=8 真的给 8 次；最后一次仍是收尾（不是第 9 次）。"""

    import dataclasses as _dc

    from backend.agent_child_policy import DEFAULT_CHILD_POLICY
    from yanxu_harness.tasks import BudgetUnit

    policy = _dc.replace(
        DEFAULT_CHILD_POLICY,
        budget_units={BudgetUnit.MODEL_REQUESTS.value: 8.0},
    )
    _story, journal, _turn, context = _setup(tmp_path)
    stream = _ExplorationScript(
        tools=tuple(tuple(SIX_CHILD_BUSINESS_TOOLS)[index % 6] for index in range(8)),
        answer="",
    )
    runner = _runner(journal, context, stream, policy=policy)
    payload = _run(runner.delegate(_request(budget=8.0)))

    assert len(stream.calls) == 8, f"获批 8 次，实际派发 {len(stream.calls)} 次"
    assert payload["budget"]["requested"] == 8.0
    assert payload["budget"]["granted"] == 8.0, payload["budget"]
    assert payload["budget"]["charged"] == 8.0
    assert declared_tool_names(stream.calls[-1]) == set(FINALIZATION_ONLY_TOOLS)
    assert declared_tool_names(stream.calls[-2]) != set(FINALIZATION_ONLY_TOOLS), (
        "倒数第二次就该被收紧，说明收尾窗口提前了一格"
    )
    assert journal.child_charged_requests(str(payload["source"]["child_run_id"])) == 8.0


def test_a_lost_attempt_does_not_re_grant_the_finalization_slot(tmp_path):
    """RB-AC15：孤儿恢复按**持久占用**算剩余额度 —— 收尾那一格不会重新长出来。"""

    _story, journal, _turn, context = _setup(tmp_path)
    stream = core_script(output_text="不该跑到这里。")
    runner = _runner(journal, context, stream)
    started = _run(runner.start(_request(budget=3.0)))
    child_run_id = str(started["child_run_id"])

    # 失联的第一跑：领了 attempt、真的派发过两次，然后进程消失（不写终态）。
    lost = journal.claim_child_attempt(child_run_id, worker_id="lost-worker", lease_seconds=0.001)
    assert lost is not None
    for _ in range(2):
        charged = journal.charge_child_request(
            child_run_id, attempt_id=str(lost["attempt"]["attempt_id"])
        )
        assert charged["charged"] is True, charged

    # 新 worker 重领：按 lease 证据接管，剩下的额度只有一格，而且那一格是**收尾**。
    payload = _run(runner.execute(child_run_id, worker_id="new-worker"))
    assert payload["status"] == "failed", payload
    assert len(stream.calls) == 1, f"重领之后只应还能发一次，实际 {len(stream.calls)}"
    assert declared_tool_names(stream.calls[0]) == set(FINALIZATION_ONLY_TOOLS), (
        "重领把收尾窗口也算丢了：最后一次请求仍可探索"
    )
    assert journal.child_charged_requests(child_run_id) == 3.0
    assert payload["budget"]["charged"] == 3.0 and payload["budget"]["remaining"] == 0.0, payload["budget"]


def test_the_parent_receives_the_partial_result_with_its_gaps(tmp_path):
    """RB-AC12/13（父任务面）：孩子的部分结论与缺项要回到父任务那一笔的结果里，
    且这一笔仍然是**失败** —— 不能把"有文字"读成整项成功。"""

    from backend.agent_core.messages import get_current_tools
    from backend.agent_core.types import AssistantMessage, StopReason, ToolCall, ToolResultMessage
    from tests.agent_runtime.test_child_delegation_tool import _DelegateThenAnswer
    from tests.agent_runtime.test_child_fault_windows import _seed, _service

    class _ChildNeverFinishes(_DelegateThenAnswer):
        """父任务那一跑照旧委派；孩子那一跑每一轮都开新读取、从不给结论（额度用尽）。"""

        TOOLS = ("get_story_rules", "list_story_entities")

        def _next_message(self, context):
            declared = {
                str(getattr(item, "name", ""))
                for item in get_current_tools(list(getattr(context, "messages", []) or ()))
            }
            if self.DELEGATION_TOOL in declared:
                return super()._next_message(context)
            done = len([item for item in context.messages if isinstance(item, ToolResultMessage)])
            name = self.TOOLS[min(done, len(self.TOOLS) - 1)]
            return AssistantMessage(
                content=[ToolCall(id=f"child-explore-{done + 1}", name=name, arguments={})],
                stop_reason=StopReason.TOOL_USE,
            )

    entity_id = _seed(tmp_path)
    stream = _ChildNeverFinishes(entity_id)
    service = _service(tmp_path, StoryStateStore(tmp_path / "vault", project_id="alpha"), stream)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")

    async def run():
        submitted = await service.submit_message(
            "alpha", session["id"], request_id="partial-parent", content="整理这条资料的冲突点"
        )
        turn_id = submitted.turn["id"]
        for _ in range(900):
            turn = journal.get_turn(turn_id)
            if turn["status"] in {"succeeded", "failed", "cancelled"}:
                return turn_id, turn
            await asyncio.sleep(0.01)
        raise AssertionError("turn did not settle")

    turn_id, turn = _run(run())
    assert turn["status"] == "succeeded", turn
    rows = journal.list_child_runs(turn_id)
    assert len(rows) == 1, rows
    child = rows[0]
    assert child["status"] == "failed", child
    result = dict(child["result"] or {})
    assert result.get("completion") in {"partial", "none"}, result
    assert result.get("stop_reason") == "child_request_budget_exhausted", result
    assert result.get("unverified"), "额度用尽的孩子没有留下任何缺项"
    assert result.get("budget", {}).get("charged") == 2.0, result.get("budget")
    # 父任务那一笔的交互决定里带着同一份完成度/缺项/额度（父模型据此指出不足）。
    interaction = journal.find_child_wait_interaction(turn_id, child_run_id=str(child["child_run_id"]))
    assert interaction is not None, "父任务没有那一条等待中的交互记录"
    decision = dict(interaction.get("decision") or {})
    assert decision.get("child_status") == "failed", decision
    assert dict(decision.get("result") or {}).get("unverified"), decision
    assert dict(decision.get("result") or {}).get("budget", {}).get("charged") == 2.0, decision


def test_a_requested_but_unread_source_downgrades_complete_to_partial(tmp_path):
    """AC25：请求里要读、却没读到的那一份 —— 缺项进 `unverified`，完成度**降级**。"""

    story, journal, _turn, context = _setup(tmp_path)
    missing = "ent-not-here"
    stream = core_script(call_tools=["get_story_rules"], output_text="结论：世界规则写的是入铺第五年。")
    runner = _runner(
        journal,
        context,
        stream,
        scope_refs=(missing,),
        material_reader=lambda ref: None,  # 读不到
    )
    payload = _run(runner.delegate(_request(material_refs=(missing,), budget=3.0)))

    assert payload["completion"] == "partial", payload
    assert "requested_material_unreadable" in payload["completion_downgrades"], payload
    assert any(missing in str(item) for item in payload["unverified"]), payload["unverified"]
    assert payload["status"] == "failed", payload
