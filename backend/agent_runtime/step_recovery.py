"""H50-12（AC45/48）：崩溃窗口里的下一步该做什么——只读判定，不动状态。

窗口与判定（全部来自控制事实）：

| run | Task | 验收 | 结论 |
| --- | --- | --- | --- |
| 无 | 任意 | 任意 | `dispatch`（还没跑过，可以重新派发） |
| 有，非 completed | 任意 | 任意 | `wait`（在飞/未知，不能重发）；若 `phase_log.entered(run_id)` 为真，结果里 `entered=True` |
| 有，completed | 非终态 | 任意 | `settle_task`（run 已写完，把 Task 推进到终态） |
| 有，completed | completed | 无 | `accept`（可以读证据做验收） |
| 有，completed | completed | 有 | `done` |

调用方（调度/恢复）据此选动作；本模块不写库、不派发。
"""

from __future__ import annotations

from typing import Any


async def inspect_step(store: Any, binding: Any, *, phase_log: Any = None) -> dict[str, Any]:
    run = await store.load_run(str(getattr(binding, "run_id", "")))
    task = await store.read_task(str(getattr(binding, "task_id", "")))
    acceptances = await store.read_plan_acceptances(
        binding.namespace,
        binding.plan_id,
        revision=getattr(binding, "revision", None),
        binding_id=getattr(binding, "binding_id", ""),
    )
    run_status = ""
    if run is not None:
        state = getattr(run, "state", {}) or {}
        run_status = str(state.get("status", ""))

    if run is None:
        action = "dispatch"
    elif run_status != "completed":
        action = "wait"
    elif task is None or not bool(getattr(task, "is_terminal", False)):
        action = "settle_task"
    elif not tuple(acceptances):
        action = "accept"
    else:
        action = "done"

    entered = bool(phase_log.entered(str(getattr(binding, "run_id", "")))) if phase_log is not None else None
    return {
        "action": action,
        "entered": entered,
        "run_id": str(getattr(binding, "run_id", "")),
        "run_status": run_status,
        "task_status": str(getattr(getattr(task, "status", None), "value", "")),
        "acceptances": len(tuple(acceptances)),
    }


__all__ = ["inspect_step"]
