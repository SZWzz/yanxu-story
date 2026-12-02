"""H50-08（AC32）：进入过就按 unknown 占额；只有**明确未派发**才释放。

`DispatchPhaseLog` 是宿主自己的阶段事实（同项目 `agent.sqlite3`），与预算账分离：
预算账回答"花了没"，阶段事实回答"到底进没进 handler"。
"""

from __future__ import annotations

import asyncio

from backend.agent_runtime.dispatch_phases import (
    DispatchPhaseLog,
    release_unless_entered,
    settle_entered_as_unknown,
)
from test_h50_shared_budget import _dispatch, _policy, _scenario
from yanxu_harness.tasks.budgets import BudgetOwnerKind, BudgetOwnerRef


def test_entered_dispatch_is_not_released(tmp_path) -> None:  # noqa: ANN001
    database = tmp_path / "agent.sqlite3"

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(
            kind=BudgetOwnerKind.TASK_ROOT, namespace="alpha", owner_id=claim.task.root_task_id
        )
        await budget.put_budget_policy(_policy(root, limit=5, session_id=claim.task.session_id))
        log = DispatchPhaseLog(database)

        entered = await port.reserve_typed_budget_dispatch(_dispatch(claim, 1))
        log.record(entered.reservation_id, "handler_entered", note="tool ran")
        assert await release_unless_entered(port, log, entered.reservation_id) == "kept_entered"

        # 没有 entered 也不等于"明确没派发"：无证据 → unknown 占额（RR-H50-03）。
        silent = await port.reserve_typed_budget_dispatch(_dispatch(claim, 2))
        assert await release_unless_entered(port, log, silent.reservation_id) == "settled_unknown"

        # 只有显式记下的 not_dispatched 才退款。
        clean = await port.reserve_typed_budget_dispatch(_dispatch(claim, 3))
        log.mark_not_dispatched(clean.reservation_id, note="guard refused before connect")
        assert await release_unless_entered(port, log, clean.reservation_id) == "released"

        # entered 事实幂等：再记一次不会多出一条阶段
        log.record(entered.reservation_id, "handler_entered")
        assert log.phases(entered.reservation_id).count("handler_entered") == 1

    _scenario(tmp_path, body)


def test_an_entered_dispatch_is_recovered_as_unknown(tmp_path) -> None:  # noqa: ANN001
    """进程中断后：entered 事实还在 → 按 unknown 结算，不退款、也不重发。"""

    database = tmp_path / "agent.sqlite3"
    captured: dict = {}

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(
            kind=BudgetOwnerKind.TASK_ROOT, namespace="alpha", owner_id=claim.task.root_task_id
        )
        await budget.put_budget_policy(_policy(root, limit=5, session_id=claim.task.session_id))
        log = DispatchPhaseLog(database)
        reservation = await port.reserve_typed_budget_dispatch(_dispatch(claim, 3))
        log.record(reservation.reservation_id, "provider_entered")

        captured["action"] = await settle_entered_as_unknown(port, log, reservation.reservation_id)
        captured["used"] = getattr(
            await port.read_typed_budget_usage(root, "model_requests"), "used", None
        )
        captured["untouched"] = await settle_entered_as_unknown(
            port, log, "reservation-never-entered"
        )

    _scenario(tmp_path, body)
    assert captured["action"] == "settled_unknown"
    assert captured["used"] == 1
    assert captured["untouched"] == "not_entered"
