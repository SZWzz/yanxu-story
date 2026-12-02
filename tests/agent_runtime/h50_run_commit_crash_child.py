"""H50-12 的子进程一侧：写完 run（completed）后**硬退出**，不给 Task 结算。

用法：`python h50_run_commit_crash_child.py <agent.sqlite3> <run_id> <namespace> <session_id>`
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path


async def main(argv: list[str]) -> int:
    database, run_id, namespace, session_id = argv
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from backend.agent_control_store import AgentControlStore

    class _Pointer:
        agent_db_path = Path(database)

    control = AgentControlStore(_Pointer(), enable_orchestration=True, enable_typed_budgets=True)
    try:
        await control._store.save_run(
            run_id,
            {
                "run_id": run_id,
                "namespace": namespace,
                "session_id": session_id,
                "status": "completed",
            },
            expected_version=None,
        )
    finally:
        control.close()
    sys.stdout.write("run_committed\n")
    sys.stdout.flush()
    os._exit(9)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
