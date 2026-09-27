"""子进程 worker：领 job → 模拟一点工作 → 结算，把每一步的结果按 JSON 行打到 stdout。

给 `tests/test_job_late_result.py` 的**跨进程**并发判据用（同进程起线程共用不到跨进程的那道文件锁视野）。
只用 stdio 报结果，不写任何文件，方便父端一次读全。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.story_jobs import DurableJobService, JobError  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402


def main(vault: str, worker: str, hold_seconds: float, rounds: int, start_file: str = "") -> int:
    service = DurableJobService(StoryStateStore(vault, project_id="alpha"))
    if start_file:
        # 跨进程没有 threading.Barrier：都用"等同一个门文件出现"来对齐起跑线。
        # 不起在同一条 job 的 SELECT 上，这条判据就只是"看起来测了并发"。
        gate = Path(start_file)
        deadline = time.monotonic() + 30.0
        while not gate.exists() and time.monotonic() < deadline:
            time.sleep(0.002)
    for _ in range(rounds):
        try:
            claimed = service.claim(worker_id=worker)
        except JobError as exc:
            print(json.dumps({"event": "claim_refused", "worker": worker, "error": str(exc)}, ensure_ascii=False))
            continue
        if claimed is None:
            break
        row, token = claimed
        # 先报"我领到了"：跨进程的双领最直接的形状就是两条进程各自打印同一条 job
        print(json.dumps({"event": "claimed", "worker": worker, "job_id": row["id"]}, ensure_ascii=False))
        # 领到之后"干活"：这一段就是两条 worker 会重叠的窗口，故意留着
        time.sleep(hold_seconds)
        try:
            settled = service.finish(row["id"], token, result={"worker": worker})
            print(json.dumps(
                {"event": "settled", "worker": worker, "job_id": row["id"], "status": settled["status"]},
                ensure_ascii=False,
            ))
        except JobError as exc:
            print(json.dumps(
                {"event": "settle_refused", "worker": worker, "job_id": row["id"], "error": str(exc)},
                ensure_ascii=False,
            ))
    print(json.dumps({"event": "done", "worker": worker}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) not in (4, 5):
        print("usage: claim_jobs_child.py <vault> <worker> <hold_seconds> <rounds> [start_file]", file=sys.stderr)
        raise SystemExit(2)
    vault, worker, hold, rounds = args[0], args[1], float(args[2]), int(args[3])
    start_file = args[4] if len(args) > 4 else ""
    raise SystemExit(main(vault, worker, hold, rounds, start_file))
