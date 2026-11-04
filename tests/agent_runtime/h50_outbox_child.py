"""H50-12 的子进程一侧：在**另一个进程**里投递某个计划的 pending 通知。

用法：`python h50_outbox_child.py <agent.sqlite3> <plan_id>`
输出一行 JSON：`{"delivered": int, "failed": int, "remaining": int}`。
只写该库的 outbox 状态；不联网、不读作者配置。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


async def main(argv: list[str]) -> int:
    database, plan_id = argv
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from backend.agent_control_store import AgentControlStore
    from backend.agent_runtime.plan_outbox import deliver_pending

    class _Pointer:
        agent_db_path = Path(database)

    control = AgentControlStore(_Pointer(), enable_orchestration=True, enable_typed_budgets=True)
    try:
        port = control.require_orchestration()
        result = await deliver_pending(port, "alpha", plan_id=plan_id)
        print(json.dumps(result))
        return 0
    finally:
        control.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
