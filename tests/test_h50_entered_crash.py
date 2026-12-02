"""H50-08/12（AC32/45）：子进程记录 entered 后被硬杀，父进程据阶段事实按 unknown 收尾。

这条覆盖的是"抢占/崩溃发生在 handler 中间"这一窗口：进程没来得及结算，但 entered 事实已落盘。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from backend.agent_runtime.dispatch_phases import DispatchPhaseLog, settle_entered_as_unknown
from child_process import run_python_child
from test_h50_shared_budget import _dispatch, _policy, _scenario
from yanxu_harness.tasks.budgets import BudgetOwnerKind, BudgetOwnerRef

CHILD = Path(__file__).resolve().parent / "agent_runtime" / "h50_entered_crash_child.py"


def test_a_hard_killed_child_leaves_an_entered_fact_that_blocks_refunds(tmp_path) -> None:  # noqa: ANN001
    captured: dict = {}

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(
            kind=BudgetOwnerKind.TASK_ROOT, namespace="alpha", owner_id=claim.task.root_task_id
        )
        await budget.put_budget_policy(_policy(root, limit=5, session_id=claim.task.session_id))
        reservation = await port.reserve_typed_budget_dispatch(_dispatch(claim, 7))
        captured["database"] = str(port.path)
        captured["reservation"] = reservation.reservation_id
        captured["root"] = claim.task.root_task_id

    _scenario(tmp_path, body)
    database = captured["database"]
    reservation_id = captured["reservation"]

    completed = run_python_child([str(CHILD), database, reservation_id], timeout=60)
    assert completed.returncode == 9, (completed.returncode, completed.stderr[-400:])
    assert "entered" in completed.stdout

    log = DispatchPhaseLog(database)
    assert log.entered(reservation_id) is True

    from backend.agent_control_store import AgentControlStore

    class _Pointer:
        agent_db_path = Path(database)

    control = AgentControlStore(_Pointer(), enable_orchestration=True, enable_typed_budgets=True)
    try:
        action = asyncio.run(
            asyncio.wait_for(
                settle_entered_as_unknown(control._store, log, reservation_id), timeout=20
            )
        )
        used = asyncio.run(
            asyncio.wait_for(
                control._store.read_typed_budget_usage(
                    BudgetOwnerRef(
                        kind=BudgetOwnerKind.TASK_ROOT,
                        namespace="alpha",
                        owner_id=captured["root"],
                    ),
                    "model_requests",
                ),
                timeout=20,
            )
        )
    finally:
        control.close()
    assert action == "settled_unknown"
    assert getattr(used, "used", None) == 1

