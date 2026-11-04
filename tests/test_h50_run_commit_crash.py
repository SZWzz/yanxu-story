"""H50-12（AC45）：run 已提交、Task 未结算时进程被杀 → 恢复判定是 `settle_task`，不是重发。"""

from __future__ import annotations

import asyncio
from pathlib import Path

from backend.agent_runtime.step_recovery import inspect_step
from child_process import run_python_child
from test_h50_step_run import _scene

CHILD = Path(__file__).resolve().parent / "agent_runtime" / "h50_run_commit_crash_child.py"


def test_a_run_committed_before_the_crash_is_not_redispatched(tmp_path) -> None:  # noqa: ANN001
    captured: dict = {}

    async def flow(control, service, claim, plan_id) -> None:  # noqa: ANN001
        captured["database"] = str(control.path)
        captured["run_id"] = claim.binding.run_id
        captured["namespace"] = claim.binding.namespace
        captured["session_id"] = claim.task.session_id
        captured["binding"] = claim.binding

    _scene(tmp_path, flow)

    completed = run_python_child(
        [
            str(CHILD),
            captured["database"],
            captured["run_id"],
            captured["namespace"],
            captured["session_id"],
        ],
        timeout=60,
    )
    assert completed.returncode == 9, (completed.returncode, completed.stderr[-400:])

    from backend.agent_control_store import AgentControlStore

    class _Pointer:
        agent_db_path = Path(captured["database"])

    control = AgentControlStore(_Pointer(), enable_orchestration=True, enable_typed_budgets=True)
    try:
        observed = asyncio.run(
            asyncio.wait_for(inspect_step(control._store, captured["binding"]), timeout=20)
        )
    finally:
        control.close()
    assert observed["run_status"] == "completed"
    assert observed["action"] == "settle_task", observed
