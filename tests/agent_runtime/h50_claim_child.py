"""H50-04 的子进程一侧：从**另一个进程**打开同一个控制库并尝试领取一步。

用法：`python h50_claim_child.py <agent.sqlite3> <plan_id> <step_id> <holder> <request_id>`
输出一行 JSON：`{"claimed": bool, "refusal": str, "task_id": str, "fencing_token": int}`。
只读参数、只写该库；不联网、不读作者配置。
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
    database, plan_id, step_id, holder, request_id = argv
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from backend.agent_control_store import AgentControlStore
    from backend.story_state import StoryStateStore

    # 只借 `agent_db_path` 这一条事实：不乱造项目目录。
    class _Pointer:
        agent_db_path = Path(database)

    control = AgentControlStore(_Pointer(), enable_orchestration=True)
    try:
        port = control.require_orchestration()
        page = await port.read_ready_steps("alpha")
        candidate = next((item for item in page.candidates if item.step_id == step_id), None)
        if candidate is None:
            print(json.dumps({"claimed": False, "refusal": "not_ready", "task_id": "", "fencing_token": 0}))
            return 0
        try:
            claim = await port.claim_plan_step(
                candidate,
                expected_control_version=candidate.control_version,
                request_id=request_id,
                principal="author:alpha",
                holder=holder,
                ttl_seconds=30.0,
            )
        except Exception as exc:  # noqa: BLE001 - 拒绝类型以实际为准，作为数据带回去
            print(
                json.dumps(
                    {"claimed": False, "refusal": type(exc).__name__, "detail": str(exc)[:200],
                     "task_id": "", "fencing_token": 0}
                )
            )
            return 0
        print(
            json.dumps(
                {
                    "claimed": True,
                    "refusal": "",
                    "task_id": claim.task.task_id,
                    "fencing_token": claim.claim.fencing_token,
                }
            )
        )
        return 0
    finally:
        control.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
