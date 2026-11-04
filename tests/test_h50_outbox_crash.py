"""H50-12（AC45）：投递前崩溃 → pending 仍在；父进程重投恰好一次。

"崩溃前没投"与"投了但没记"的区别就是这张表：通知还 pending，说明可以安全重投。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from child_process import run_python_child
from test_h50_plan_outbox import _approved, _control
from backend.agent_runtime.plan_outbox import deliver_pending, read_pending

CHILD = Path(__file__).resolve().parent / "agent_runtime" / "h50_outbox_crash_child.py"


def test_a_crash_before_delivery_leaves_the_notice_pending(tmp_path) -> None:  # noqa: ANN001
    control, service = _control(tmp_path)
    try:
        plan_id = _approved(service)
        pending = asyncio.run(
            asyncio.wait_for(read_pending(control._store, "alpha", plan_id=plan_id), timeout=20)
        )
        assert pending, "批准应留下 pending 通知"
        database = str(control.path)
        before = len(pending)
    finally:
        control.close()

    completed = run_python_child([str(CHILD), database, plan_id], timeout=60)
    assert completed.returncode == 9, (completed.returncode, completed.stderr[-400:])
    assert f"pending={before}" in completed.stdout

    # 父进程重投：恰好一次，之后没有 pending。
    control2, _service2 = _control(tmp_path)
    try:
        result = asyncio.run(
            asyncio.wait_for(deliver_pending(control2._store, "alpha", plan_id=plan_id), timeout=20)
        )
        assert result["delivered"] == before
        assert result["remaining"] == 0
    finally:
        control2.close()
