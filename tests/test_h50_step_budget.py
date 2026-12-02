"""H50-07/11：Step 派发的预算门——预留失败不执行，成功才计用量，失败不自动退款。

失败分支的合同（R-H50-03）：**退款需要"未派发"的证据**。执行抛错但没有任何证据说明
请求没出去时，预留保持 `unknown` 占额；只有调用方明确证明没派发（`entered() is False`）
才释放。曾经的 "执行失败就退款" 与远端合同相反（远端可能已经收到请求）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.agent_runtime.step_budget import run_with_reservation
from test_h50_shared_budget import _dispatch, _policy, _scenario
from yanxu_harness.tasks.budgets import BudgetOwnerKind, BudgetOwnerRef


def _owners(claim):
    root = BudgetOwnerRef(kind=BudgetOwnerKind.TASK_ROOT, namespace="alpha", owner_id=claim.task.root_task_id)
    plan = BudgetOwnerRef(kind=BudgetOwnerKind.PLAN, namespace="alpha", owner_id="plan-h50")
    return root, plan


def test_a_successful_step_counts_one_dispatch(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root, plan = _owners(claim)
        await budget.put_budget_policy(_policy(root, limit=2, session_id=claim.task.session_id))
        await budget.put_budget_policy(_policy(plan, limit=2, session_id=claim.task.session_id))
        calls: list[int] = []

        async def execute() -> str:
            calls.append(1)
            return "done"

        result = await run_with_reservation(port, _dispatch(claim, 1), execute, actual=1)
        assert result == "done"
        assert len(calls) == 1
        usage = await port.read_typed_budget_usage(root, "model_requests")
        assert getattr(usage, "used", None) in {1, None}

    _scenario(tmp_path, body)


def test_a_failing_step_without_dispatch_evidence_keeps_the_charge(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root, plan = _owners(claim)
        await budget.put_budget_policy(_policy(root, limit=2, session_id=claim.task.session_id))
        await budget.put_budget_policy(_policy(plan, limit=2, session_id=claim.task.session_id))

        async def explode() -> None:
            raise RuntimeError("provider down")

        with pytest.raises(RuntimeError):
            await run_with_reservation(port, _dispatch(claim, 2), explode)
        open_reservations = await port.read_typed_budget_reservations_for_owner(root)
        usage = await port.read_typed_budget_usage(root, "model_requests")
        return open_reservations, usage

    open_reservations, usage = _scenario(tmp_path, body)
    assert all(str(getattr(item, "state", "")) != "reserved" for item in open_reservations)
    assert usage.unknown == 1 and usage.used == 1, "没有未派发证据就不许退款"


def test_a_failing_step_proved_undispatched_releases_its_reservation(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root, plan = _owners(claim)
        await budget.put_budget_policy(_policy(root, limit=2, session_id=claim.task.session_id))
        await budget.put_budget_policy(_policy(plan, limit=2, session_id=claim.task.session_id))
        dispatched: list[str] = []

        async def refused_before_the_model() -> None:
            raise RuntimeError("dispatch guard refused")

        with pytest.raises(RuntimeError):
            await run_with_reservation(
                port,
                _dispatch(claim, 4),
                refused_before_the_model,
                not_dispatched=lambda: True,  # 明确的未派发事实，不是"entered 探针说 False"
            )
        return await port.read_typed_budget_usage(root, "model_requests")

    usage = _scenario(tmp_path, body)
    assert usage.reserved == 0 and usage.unknown == 0 and usage.actual == 0, usage
    assert usage.used == 0, "明确没派发才允许释放"


def test_actual_usage_can_come_from_a_real_counter(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root, plan = _owners(claim)
        await budget.put_budget_policy(_policy(root, limit=5, session_id=claim.task.session_id))
        await budget.put_budget_policy(_policy(plan, limit=5, session_id=claim.task.session_id))
        counted = {"requests": 0}

        async def execute() -> str:
            counted["requests"] += 3  # 例如：一次 turn 里三次模型请求
            return "ok"

        await run_with_reservation(
            port, _dispatch(claim, 3), execute, actual_from=lambda: counted["requests"]
        )
        reservations = await port.read_typed_budget_reservations_for_owner(root)
        ours = [
            item
            for item in reservations
            if str(getattr(getattr(item, "dispatch", None), "dispatch_identity", "")) == "dispatch-3"
        ]
        assert ours, "这一笔预留应在账上"
        # 结算写入的是计数器给出的真实用量（3），不是固定 1。
        assert getattr(ours[0], "settled_actual", None) == 3

    _scenario(tmp_path, body)
