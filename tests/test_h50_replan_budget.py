"""H50-12（AC47/48）：重规划**不刷新**额度。

场景：已有一次已结算的 typed 预算用量（1 次 model_requests）→ 请求重规划 →
用量必须保持 1（不是被重置），否则重规划等于"白送额度"。
"""

from __future__ import annotations

from pathlib import Path

from test_h50_shared_budget import _dispatch, _policy
from test_h50_step_run import _scene
from yanxu_harness.tasks.budgets import BudgetOwnerKind, BudgetOwnerRef


def test_a_replan_does_not_reset_typed_budget_usage(tmp_path: Path) -> None:
    async def flow(control, service, claim, plan_id) -> None:  # noqa: ANN001
        store = control._store
        plan = BudgetOwnerRef(kind=BudgetOwnerKind.PLAN, namespace="alpha", owner_id=plan_id)
        await store.put_budget_policy(_policy(plan, limit=5, session_id=claim.task.session_id))

        reservation = await store.reserve_typed_budget_dispatch(
            _dispatch(claim, 1)
        )
        await store.settle_typed_budget_reservation(
            getattr(reservation, "reservation_id", ""), actual=1
        )
        before = await store.read_typed_budget_usage(plan, "model_requests")
        used_before = getattr(before, "used", None)

        current = await service.read(plan_id)
        await store.request_replan(
            "alpha",
            plan_id,
            reason="作者要求重排",
            expected_control_version=current.record.control_version,
            request_id="req-replan",
            principal="author:alpha",
        )

        after = await store.read_typed_budget_usage(plan, "model_requests")
        assert getattr(after, "used", None) == used_before
        assert used_before == 1

    _scene(tmp_path, flow)
