"""H50-08/12（AC32 的一半）：unknown 之后**不能**当成没发生（不退款）。

顺序：reserve → settle(unknown="provider_timeout") → 再尝试 release：
用量必须保持占用，预留状态不能回到"可再花"的位置。
"""

from __future__ import annotations

from test_h50_shared_budget import _dispatch, _policy, _scenario
from yanxu_harness.tasks.budgets import BudgetOwnerKind, BudgetOwnerRef


def test_an_unknown_outcome_cannot_be_released_as_if_nothing_happened(tmp_path) -> None:  # noqa: ANN001
    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(
            kind=BudgetOwnerKind.TASK_ROOT, namespace="alpha", owner_id=claim.task.root_task_id
        )
        await budget.put_budget_policy(_policy(root, limit=5, session_id=claim.task.session_id))

        reservation = await port.reserve_typed_budget_dispatch(_dispatch(claim, 1))
        await port.settle_typed_budget_reservation(
            reservation.reservation_id, unknown="provider_timeout"
        )
        used_after_unknown = getattr(
            await port.read_typed_budget_usage(root, "model_requests"), "used", None
        )

        outcome = "released"
        try:
            await port.settle_typed_budget_reservation(
                reservation.reservation_id, release=True, note="late-release"
            )
        except Exception as exc:  # noqa: BLE001 - 拒绝也是合法结果
            outcome = type(exc).__name__
        assert outcome in {"released", "PlanRefused", "ContractError", "StorageConflict"}, outcome

        used_after_release = getattr(
            await port.read_typed_budget_usage(root, "model_requests"), "used", None
        )
        assert used_after_release == used_after_unknown, "unknown 之后不能把额度退回去"

    _scenario(tmp_path, body)
