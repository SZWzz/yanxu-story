"""H50-07（第一片）：唯一 typed 预算权威 —— 一份 reservation 覆盖 Plan + Task-root。

用真实控制库（项目自己的 `agent.sqlite3`）+ 真实 Plan 准入跑：

* 预留的 coverage **同时**含 `plan` 与 `task_root` 两个 owner：一次真实请求只扣一份；
* 额度耗尽时整笔拒绝（`BudgetRefused`），usage 不因失败预留而变；
* 缺 policy 的 owner 不被当成"无限额"；
* 结算后 `actual` 记账、`reserved` 释放；`unknown` 保持未知，不被终态文字改成 0。

尚未做（H50-07/08 剩余）：child grant 不创造根额度、旧 `agent_v2_root_budgets` /
`charge_child_request` 的精确映射、策略 CAS（在读取 policy 到预留之间改策略必须被拒）、
真实模型/工具/摘要/retry 的入口计量。这些仍待验收。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from backend.agent_control_store import AgentControlStore, ControlStoreDisabled
from backend.agent_runtime.shared_budget import BudgetPolicyMissing, reserve_checked
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore
from yanxu_harness.tasks.budgets import BudgetLimit, BudgetOwnerRef, BudgetPolicySnapshot, BudgetRefused
from yanxu_harness.tasks.typed_budget_store import TypedBudgetDispatch
from yanxu_harness.plans.types import PlanApprovalRequest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_h50_control_store import _plan_definition  # noqa: E402


def _world(tmp_path: Path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    AgentStore(story)
    return story


def _scenario(tmp_path: Path, body):
    story = _world(tmp_path)
    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)

    async def run() -> object:
        port = control.require_orchestration()
        budget = control.require_typed_budgets()
        plan = await port.create_plan(_plan_definition(), request_id="req-plan", principal="author:alpha")
        reviewing = await port.request_plan_review(
            "alpha", plan.plan_id, expected_control_version=plan.control_version,
            request_id="req-review", principal="author:alpha",
        )
        approved = await port.decide_plan_approval(
            "alpha",
            plan.plan_id,
            PlanApprovalRequest(decision_id="d1", decision="approved", approval_policy_version="1"),
            expected_control_version=reviewing.control_version,
            request_id="req-approve",
            principal="author:alpha",
        )
        page = await port.read_ready_steps("alpha")
        claim = await port.claim_plan_step(
            page.candidates[0],
            expected_control_version=approved.control_version,
            request_id="req-claim",
            principal="author:alpha",
            holder="worker-1",
            ttl_seconds=30.0,
        )
        try:
            return await body(port, budget, claim, approved, story)
        finally:
            pass

    try:
        return asyncio.run(asyncio.wait_for(run(), timeout=20))
    finally:
        control.close()


def _policy(owner: BudgetOwnerRef, *, limit: int, session_id: str = "session-1") -> BudgetPolicySnapshot:
    return BudgetPolicySnapshot(
        owner=owner,
        session_id=session_id,
        policy_version="v1",
        limits=(BudgetLimit(unit="model_requests", limit=limit, mode="hard"),),
    )


def _dispatch(claim, index: int) -> TypedBudgetDispatch:
    return TypedBudgetDispatch(
        task_id=claim.task.task_id,
        run_id=claim.task.run_id,
        dispatch_identity=f"dispatch-{index}",
        request_instance=f"request-{index}",
        unit="model_requests",
        amount=1,
    )


def test_one_reservation_covers_both_the_plan_and_the_task_root(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story):
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        await budget.put_budget_policy(_policy(root, limit=2, session_id=claim.task.session_id))
        await budget.put_budget_policy(_policy(plan, limit=2, session_id=claim.task.session_id))

        reservation = await budget.reserve_typed_budget_dispatch(_dispatch(claim, 1))
        kinds = sorted(coverage.owner.kind.value for coverage in reservation.coverage)
        return reservation, kinds, root

    reservation, kinds, root = _scenario(tmp_path, body)
    assert kinds == ["plan", "task_root"], f"一份预留必须同时覆盖 plan 与 task_root，实际 {kinds}"
    assert reservation.state.value == "reserved"


def test_exhausting_the_limit_refuses_the_whole_reservation_without_writing_usage(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story):
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        await budget.put_budget_policy(_policy(root, limit=2, session_id=claim.task.session_id))
        await budget.put_budget_policy(_policy(plan, limit=2, session_id=claim.task.session_id))
        await budget.reserve_typed_budget_dispatch(_dispatch(claim, 1))
        await budget.reserve_typed_budget_dispatch(_dispatch(claim, 2))
        before = await budget.read_typed_budget_usage(root, "model_requests")
        with pytest.raises(BudgetRefused):
            await budget.reserve_typed_budget_dispatch(_dispatch(claim, 3))
        after = await budget.read_typed_budget_usage(root, "model_requests")
        return before, after

    before, after = _scenario(tmp_path, body)
    assert before.reserved == 2 and before.actual == 0
    assert after == before, "被拒的预留改了 usage（要么扣了额度，要么清了已占用）"


def test_a_missing_policy_is_not_silently_unlimited(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story):
        # 只给 root 策略，plan 没有策略：必须整笔拒绝，而不是"没写就算无限"。
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.task_id)
        await budget.put_budget_policy(_policy(root, limit=5, session_id=claim.task.session_id))
        # 裸 reserve 不会拒绝（实测：包只对写了 policy 的 owner 生效）——
        # 所以宿主入口 `reserve_checked` 必须自己要求每个派生 scope 都有策略。
        plain = await budget.reserve_typed_budget_dispatch(_dispatch(claim, 1))
        await budget.settle_typed_budget_reservation(plain.reservation_id, release=True)
        with pytest.raises(BudgetPolicyMissing) as refusal:
            await reserve_checked(budget, _dispatch(claim, 2))
        assert "plan/alpha/plan-h50" in str(refusal.value)
        usage = await budget.read_typed_budget_usage(root, "model_requests")
        assert usage.reserved == 0, "被拒的请求不许留下占用"
        return True

    assert _scenario(tmp_path, body) is True


def test_settlement_records_the_actual_and_releases_the_reservation(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story):
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        await budget.put_budget_policy(_policy(root, limit=2, session_id=claim.task.session_id))
        await budget.put_budget_policy(_policy(plan, limit=2, session_id=claim.task.session_id))
        reservation = await budget.reserve_typed_budget_dispatch(_dispatch(claim, 1))
        settled = await budget.settle_typed_budget_reservation(
            reservation.reservation_id, actual=1
        )
        usage = await budget.read_typed_budget_usage(root, "model_requests")
        return settled, usage

    settled, usage = _scenario(tmp_path, body)
    assert settled.state.value == "settled"
    assert usage.actual == 1 and usage.reserved == 0


def test_an_unknown_outcome_stays_unknown_instead_of_becoming_zero(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story):
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        await budget.put_budget_policy(_policy(root, limit=2, session_id=claim.task.session_id))
        await budget.put_budget_policy(_policy(plan, limit=2, session_id=claim.task.session_id))
        reservation = await budget.reserve_typed_budget_dispatch(_dispatch(claim, 1))
        unknown = await budget.settle_typed_budget_reservation(
            reservation.reservation_id, unknown="provider outcome not observable"
        )
        usage = await budget.read_typed_budget_usage(root, "model_requests")
        return unknown, usage

    unknown, usage = _scenario(tmp_path, body)
    assert unknown.state.value == "unknown"
    assert usage.unknown == 1, "未知消耗必须继续占额，不能被写成 0"
    assert usage.actual == 0


def test_typed_budgets_stay_off_until_the_capability_is_enabled(tmp_path: Path) -> None:
    story = _world(tmp_path)
    control = AgentControlStore(story, enable_orchestration=True)
    try:
        with pytest.raises(ControlStoreDisabled):
            control.require_typed_budgets()
    finally:
        control.close()


def test_a_dispatch_meter_reserves_once_and_never_authorizes_a_replay(tmp_path: Path) -> None:
    """同一 dispatch identity 只授权一次真实调用；重放不新增预留。"""

    from backend.agent_runtime.dispatch_metering import TypedDispatchMeter

    async def body(port, budget, claim, approved, story):
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        await budget.put_budget_policy(_policy(root, limit=5, session_id=claim.task.session_id))
        await budget.put_budget_policy(_policy(plan, limit=5, session_id=claim.task.session_id))
        meter = TypedDispatchMeter(budget, task_id=claim.task.task_id, run_id=claim.task.run_id)
        identity = TypedDispatchMeter.identity(f"{claim.task.task_id}|turn-1|model")
        first = await meter.reserve(dispatch_identity=identity, request_instance="instance-1")
        replay = await meter.reserve(dispatch_identity=identity, request_instance="instance-1")
        usage = await budget.read_typed_budget_usage(root, "model_requests")
        await meter.settle(first)
        settled = await budget.read_typed_budget_usage(root, "model_requests")
        return first, replay, usage, settled

    first, replay, before, after = _scenario(tmp_path, body)
    assert first is not None and replay is None, "重放不许再授权一次真实派发"
    assert before.reserved == 1, f"重放多扣了额度：{before}"
    assert after.actual == 1 and after.reserved == 0


def test_a_dispatch_meter_keeps_an_unknown_dispatch_charged(tmp_path: Path) -> None:
    from backend.agent_runtime.dispatch_metering import TypedDispatchMeter

    async def body(port, budget, claim, approved, story):
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        await budget.put_budget_policy(_policy(root, limit=5, session_id=claim.task.session_id))
        await budget.put_budget_policy(_policy(plan, limit=5, session_id=claim.task.session_id))
        meter = TypedDispatchMeter(budget, task_id=claim.task.task_id, run_id=claim.task.run_id)
        reservation = await meter.reserve(dispatch_identity="d-unknown", request_instance="i-1")
        await meter.unknown(reservation, "provider outcome not observable")
        return await budget.read_typed_budget_usage(root, "model_requests")

    usage = _scenario(tmp_path, body)
    assert usage.unknown == 1 and usage.actual == 0
    assert usage.reserved == 0, "unknown 结算后不再算 reserved，但仍以 unknown 占额"


def test_a_dispatch_meter_releases_when_no_request_was_sent(tmp_path: Path) -> None:
    from backend.agent_runtime.dispatch_metering import TypedDispatchMeter

    async def body(port, budget, claim, approved, story):
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        await budget.put_budget_policy(_policy(root, limit=5, session_id=claim.task.session_id))
        await budget.put_budget_policy(_policy(plan, limit=5, session_id=claim.task.session_id))
        meter = TypedDispatchMeter(budget, task_id=claim.task.task_id, run_id=claim.task.run_id)
        reservation = await meter.reserve(dispatch_identity="d-released", request_instance="i-1")
        await meter.release(reservation, note="dispatch guard refused before the request")
        return await budget.read_typed_budget_usage(root, "model_requests")

    usage = _scenario(tmp_path, body)
    assert usage.reserved == 0 and usage.actual == 0 and usage.unknown == 0
