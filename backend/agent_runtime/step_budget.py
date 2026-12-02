"""H50-11/07：给一次 Step 派发套上 typed 预算预留——预留失败就**不执行**。

顺序是硬的：`reserve_checked`（先验策略齐备）→ 执行 → 用真实用量结算。

R-H50-03 修的是失败分支：**退款需要证据**。旧写法对任何 `BaseException` 都 `release=True`，
于是"远端已经执行、响应在路上丢了"的请求会被整笔退回（额度可以再用一次，等于白跑一次还退钱）。

RR-H50-03（第二次复验）把"证据"这件事说全了——三态，不是布尔：

* `DISPATCH_STARTED`：持久阶段事实里有 `dispatch_attempted`/`handler_entered`/`provider_entered`
  （由宿主在自己的真实入口记下），或执行入口明确报告已开始。这是**正面**证据，
  任何 `entered()` 回调返回 False 都不能覆盖它；
* `NOT_DISPATCHED`：只有显式记下的 `not_dispatched` 阶段（闸门在开连接前就拒了）才算；
  `entered()` 返回 False、阶段日志为空都**不是**"明确未派发"，只是"没有证据"；
* `UNKNOWN`：其余一切（包括探针自己抛错、证据互相矛盾）。保持 unknown 占额。

"取消"也不退款：取消发生在派发之后，请求可能已经被 Provider 收下。

`phases` 是权威证据来源：传入时必须由真正的外部入口（provider/handler 边界）写
`provider_entered`/`handler_entered`，闸门在开连接之前拒绝时写 `not_dispatched`。
本模块**不**在调用 `execute()` 时自动记 entered——`execute()` 里面可能就有拒绝用的闸门，
自动记账等于把"走进函数"冒充成"发出请求"。
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Awaitable, Callable

from .dispatch_phases import DispatchPhaseLog
from .shared_budget import reserve_checked

__all__ = ["DispatchEvidence", "dispatch_evidence", "run_with_reservation"]


class DispatchEvidence(str, Enum):
    """一次失败之后"到底有没有出去"的三态结论。"""

    #: 已经往外走过（派发开始 / handler / provider）。不能退款。
    DISPATCH_STARTED = "dispatch_started"
    #: 有明确事实证明没有派发（闸门拒绝）。可以释放。
    NOT_DISPATCHED = "not_dispatched"
    #: 没有证据，或证据互相矛盾。按 unknown 占额。
    UNKNOWN = "unknown"


def _ask(probe: Callable[[], bool] | None) -> bool | None:
    """跑一个证据探针：`None` = 没提供；探针自己抛错 = 没有证据（不是"没发生"）。"""

    if probe is None:
        return None
    try:
        return bool(probe())
    except Exception:  # noqa: BLE001 - 探针坏了不等于没派发
        return None


def dispatch_evidence(
    reservation_id: str,
    *,
    entered: Callable[[], bool] | None = None,
    not_dispatched: Callable[[], bool] | None = None,
    phases: DispatchPhaseLog | None = None,
) -> DispatchEvidence:
    """判定一次失败后的派发证据。

    持久正面证据优先：库里已有 entered/attempted 时，过期的 `entered()` 回调不能把它推翻。
    空日志 / False 回调都只说明"没有证据"，不允许退款。
    """

    durable_started = phases is not None and phases.started(reservation_id)
    durable_not_dispatched = phases is not None and phases.not_dispatched(reservation_id)
    if durable_started and durable_not_dispatched:
        # 证据互相矛盾：谁也别信，按未知占额（RR-H50-03 的"矛盾保持 unknown"）。
        return DispatchEvidence.UNKNOWN
    # 1. 持久正面证据（唯一不可被回调推翻的一档）。
    if durable_started:
        return DispatchEvidence.DISPATCH_STARTED
    # 2. 调用方自己的"已开始"探针。
    if _ask(entered) is True:
        return DispatchEvidence.DISPATCH_STARTED
    # 3. 明确的未派发事实：持久阶段优先，其次调用方的显式证明。
    if durable_not_dispatched:
        return DispatchEvidence.NOT_DISPATCHED
    if _ask(not_dispatched) is True:
        return DispatchEvidence.NOT_DISPATCHED
    # 4. 其余（False 回调、空日志、探针抛错）都是"没有证据"。
    return DispatchEvidence.UNKNOWN


async def run_with_reservation(
    store: Any,
    dispatch: Any,
    execute: Callable[[], Awaitable[Any]],
    *,
    actual: int | None = 1,
    actual_from: Callable[[], int] | None = None,
    entered: Callable[[], bool] | None = None,
    not_dispatched: Callable[[], bool] | None = None,
    phases: DispatchPhaseLog | None = None,
) -> Any:
    """预留 → 执行 → 结算；执行抛错时按**证据**决定占额还是释放，然后原样抛出。"""

    reservation = await reserve_checked(store, dispatch)
    reservation_id = getattr(reservation, "reservation_id", "") or getattr(
        reservation, "id", ""
    )
    try:
        result = await execute()
    except BaseException as exc:
        evidence = dispatch_evidence(
            reservation_id, entered=entered, not_dispatched=not_dispatched, phases=phases
        )
        if evidence is DispatchEvidence.NOT_DISPATCHED:
            await store.settle_typed_budget_reservation(
                reservation_id,
                release=True,
                note="an explicit not-dispatched fact proves the request never left the host",
            )
        else:
            await store.settle_typed_budget_reservation(
                reservation_id,
                unknown=f"execution_failed_after_dispatch:{type(exc).__name__}",
                note=(
                    "the request may have reached the provider; the reservation stays charged"
                    if evidence is DispatchEvidence.DISPATCH_STARTED
                    else "no dispatch evidence either way; the reservation stays charged"
                ),
            )
        raise
    # 真实用量优先取计数器（例如 H50-08 的 `TypedDispatchMeter`），而不是固定 1。
    billed = int(actual_from()) if actual_from is not None else actual
    await store.settle_typed_budget_reservation(reservation_id, actual=billed)
    return result
