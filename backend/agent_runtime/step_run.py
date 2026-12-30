"""H50-11（执行单元的宿主侧骨架）：记录一次 Step 的 run，并结算绑定。

包里 `save_run(run_id, state, expected_version=...)` 是**乐观版本化的 JSON 快照**（不校验 state 形状），
`settle_plan_binding` 则要一份 `QuiescenceProof`：它把"Task 终态 + run 终态 + run 版本 + 快照摘要"
作为"这一格确实静止了"的证据。两者合起来就是验收与取消收尾的前置条件（前面两次探针撞到的都是这个缺口）。

本模块只做记录与结算，不调用模型：真正执行（模型/工具派发）由 runner 完成后把结果交给这里。
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from yanxu_harness.plans.types import QuiescenceProof
from yanxu_harness.tasks.types import TaskStatus


def _digest(state: dict[str, Any]) -> str:
    payload = json.dumps(state, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


async def record_run(store: Any, *, run_id: str, state: dict[str, Any]) -> int:
    """新 run 一次写入；返回存储版本（后续更新必须带 `expected_version`）。"""

    return await store.save_run(run_id, state, expected_version=None)


async def complete_task(store: Any, task_id: str, *, reason: str, attempt_id: str = "") -> Any:
    """把 Task 推到 `completed`；已经终态的任务原样返回（幂等）。"""

    task = await store.read_task(task_id)
    if task is None:
        raise LookupError(f"no task {task_id}")
    if task.is_terminal:
        return task
    return await store.save_task(
        task.transition(
            TaskStatus.COMPLETED,
            reason=reason,
            at=time.time(),
            attempt_id=attempt_id or task.current_attempt_id or "",
        )
    )


async def settle_after_run(
    store: Any,
    binding: Any,
    *,
    run_id: str,
    run_state: dict[str, Any],
    run_version: int,
    expected_control_version: int,
    request_id: str,
    principal: str,
    task_status: str | None = None,
) -> Any:
    """用 run 事实构造成静止证明并结算绑定。"""

    proof = QuiescenceProof(
        namespace=binding.namespace,
        plan_id=binding.plan_id,
        revision=binding.revision,
        step_id=binding.step_id,
        binding_id=binding.binding_id,
        task_id=str(getattr(binding, "task_id", "") or ""),
        run_id=run_id,
        task_status=str(task_status or TaskStatus.COMPLETED.value),
        run_status=str(run_state.get("status") or ""),
        run_version=int(run_version),
        source_snapshot_digest=_digest(run_state),
        unresolved_operations=tuple(run_state.get("unresolved_operations") or ()),
    )
    return await store.settle_plan_binding(
        proof,
        expected_control_version=expected_control_version,
        request_id=request_id,
        principal=principal,
    )


__all__ = ["complete_task", "record_run", "settle_after_run"]
