"""H50-07（AC27）：旧根额度迁移到 typed 账本时**幂等**，不双扣。

旧账（`budgets` 表，`reserve_budget` 写入）→ `migrate_legacy_budget_reservations(root_task_id)`：
第一次产生迁移条目，第二次不再产生（同一条源预留只会被导入一次）。
"""

from __future__ import annotations

from test_h50_shared_budget import _scenario
from yanxu_harness.tasks.budgets import (
    BudgetOwnerKind,
    BudgetOwnerRef,
    BudgetReservation,
    BudgetUnit,
)


def test_legacy_reservations_migrate_once(tmp_path) -> None:  # noqa: ANN001
    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root_id = claim.task.root_task_id
        legacy = BudgetReservation(
            root_task_id=root_id,
            task_id=claim.task.task_id,
            unit=BudgetUnit.MODEL_REQUESTS,
            amount=1,
            reservation_id="legacy-reservation-1",
            dispatch_identity="legacy-dispatch-1",
        )
        await port.reserve_budget(
            root_task_id=root_id,
            task_id=claim.task.task_id,
            reservation=legacy,
            limit=5,
        )

        first = await port.migrate_legacy_budget_reservations(root_id)
        assert len(first.entries) == 1, first

        second = await port.migrate_legacy_budget_reservations(root_id)
        # 实测：第二次仍**报告**同一条映射（同一个 typed_reservation_id），这是"可重放"而不是"再扣一次"。
        assert len(second.entries) == 1
        assert second.entries[0].typed_reservation_id == first.entries[0].typed_reservation_id
        assert second.entries[0].source_reservation_id_digest == first.entries[0].source_reservation_id_digest

        owner = BudgetOwnerRef(
            kind=BudgetOwnerKind.TASK_ROOT, namespace="alpha", owner_id=root_id
        )
        typed = await port.read_typed_budget_reservations_for_owner(owner)
        mapped = first.entries[0].typed_reservation_id
        assert len([item for item in typed if item.reservation_id == mapped]) == 1, "账本里只能有一条"

    _scenario(tmp_path, body)
