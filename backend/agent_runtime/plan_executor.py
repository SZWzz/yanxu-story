"""H50-11（AC44）：按 ready 顺序推进一个计划的步骤。

它只做**顺序与终止条件**，不做业务：每一步交给注入的 `run_one(candidate)`（生产里由调度器接
claim → manifest → 执行 → 验收），因此预算、工具、provider 都留在各自的层里。

终止条件三条，缺一不可：

* 没有 ready 候选（依赖未满足或计划已终态）；
* `run_one` 返回 `None`（调用方决定不再推进，例如预算拒绝）；
* 达到 `max_steps`（防跑飞：一个计划一次最多推进这么多步）。
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

Runner = Callable[[Any], Awaitable[Any]]


async def execute_ready_steps(
    store: Any,
    *,
    namespace: str,
    plan_id: str,
    run_one: Runner,
    max_steps: int = 8,
    page_limit: int = 64,
) -> list[Any]:
    completed: list[Any] = []
    for _ in range(max(1, int(max_steps))):
        page = await store.read_ready_steps(namespace, limit=page_limit)
        candidate = next(
            (item for item in page.candidates if item.plan_id == plan_id), None
        )
        if candidate is None:
            break
        result = await run_one(candidate)
        if result is None:
            break
        completed.append(result)
    return completed


__all__ = ["execute_ready_steps"]
