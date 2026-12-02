"""H50-12 的子进程一侧：打开控制库看一眼 pending 就**硬退出**（投递前崩溃）。

用法：`python h50_outbox_crash_child.py <agent.sqlite3> <plan_id>`；输出 pending 数量后 `os._exit(9)`。
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path


async def main(argv: list[str]) -> int:
    database, plan_id = argv
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from backend.agent_control_store import AgentControlStore
    from backend.agent_runtime.plan_outbox import read_pending

    class _Pointer:
        agent_db_path = Path(database)

    control = AgentControlStore(_Pointer(), enable_orchestration=True, enable_typed_budgets=True)
    try:
        pending = await read_pending(control._store, "alpha", plan_id=plan_id)
    finally:
        control.close()
    sys.stdout.write(f"pending={len(pending)}\n")
    sys.stdout.flush()
    os._exit(9)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
