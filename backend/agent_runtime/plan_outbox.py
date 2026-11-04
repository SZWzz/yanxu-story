"""H50-12（第一片）：计划 outbox 的投递与重投。

控制库在计划状态推进时把"要通知谁"写进 outbox（同一事务），但**投递**是宿主的事：读 pending →
交给宿主处理器（例如 SSE/事件总线）→ 标记 delivered；处理器失败则 `fail_plan_outbox` 记错，
下次还能再投（不丢、不重复生效：`deliver_plan_outbox` 返回假表示别人已经投过）。

这里只做"读—投—记"的骨架，不做业务判定；重投次数与退避留给调用方。
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

Handler = Callable[[Any], Awaitable[None]]


async def read_pending(
    store: Any, namespace: str, *, plan_id: str | None = None, limit: int = 100
) -> list[Any]:
    entries = await store.read_plan_outbox(
        pending_only=True, limit=limit, namespace=namespace, plan_id=plan_id
    )
    return list(entries)


async def deliver_pending(
    store: Any,
    namespace: str,
    *,
    plan_id: str | None = None,
    handler: Handler | None = None,
    limit: int = 100,
) -> dict[str, int]:
    """投递一次；处理器抛错只记失败标记（不把异常内容写进库）。"""

    delivered = 0
    failed = 0
    for entry in await read_pending(store, namespace, plan_id=plan_id, limit=limit):
        outbox_id = str(getattr(entry, "outbox_id", "") or "")
        if not outbox_id:
            continue
        try:
            if handler is not None:
                await handler(entry)
        except Exception as exc:  # noqa: BLE001 - 失败要留在库里等重投
            await store.fail_plan_outbox(outbox_id, error=type(exc).__name__)
            failed += 1
            continue
        if await store.deliver_plan_outbox(outbox_id):
            delivered += 1
    remaining = len(await read_pending(store, namespace, plan_id=plan_id, limit=limit))
    return {"delivered": delivered, "failed": failed, "remaining": remaining}


__all__ = ["deliver_pending", "read_pending"]
