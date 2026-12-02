"""H50-08 的子进程一侧：记录 entered 阶段事实后**硬退出**（模拟进程被杀）。

用法：`python h50_entered_crash_child.py <agent.sqlite3> <reservation_id>`
只写阶段事实表，然后 `os._exit(9)`；不联网、不读配置。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    database, reservation_id = argv
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from backend.agent_runtime.dispatch_phases import DispatchPhaseLog

    log = DispatchPhaseLog(database)
    log.record(reservation_id, "handler_entered", note="child ran the handler")
    sys.stdout.write("entered\n")
    sys.stdout.flush()
    os._exit(9)  # 模拟被信号杀死：不结算、不释放
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
