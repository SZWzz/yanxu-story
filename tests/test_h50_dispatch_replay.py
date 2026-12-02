"""H50-08（AC33）：同一派发身份重放不会二次计数。

实测语义：`reserve_typed_budget_dispatch` 对同一 `(task, run, dispatch_identity, request_instance)`
返回**同一条**预留（`reservation_id` 相同、状态已是 SETTLED），用量保持 1——
所以"重放/重算"在账本层就是幂等，不靠调用方去重。
"""

from __future__ import annotations

from pathlib import Path

from test_h50_shared_budget import _dispatch, _policy, _scenario
from yanxu_harness.tasks.budgets import BudgetOwnerKind, BudgetOwnerRef


def test_replaying_one_dispatch_identity_does_not_double_count(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(
            kind=BudgetOwnerKind.TASK_ROOT, namespace="alpha", owner_id=claim.task.root_task_id
        )
        await budget.put_budget_policy(_policy(root, limit=9, session_id=claim.task.session_id))

        first = await port.reserve_typed_budget_dispatch(_dispatch(claim, 1))
        await port.settle_typed_budget_reservation(first.reservation_id, actual=1)
        before = await port.read_typed_budget_usage(root, "model_requests")
        assert getattr(before, "used", None) == 1

        replay = await port.reserve_typed_budget_dispatch(_dispatch(claim, 1))
        after = await port.read_typed_budget_usage(root, "model_requests")

        assert replay.reservation_id == first.reservation_id
        assert str(getattr(replay, "state", "")) in {"settled", "ReservationState.SETTLED"}
        assert getattr(after, "used", None) == 1, "重放不能二次计数"

    _scenario(tmp_path, body)
