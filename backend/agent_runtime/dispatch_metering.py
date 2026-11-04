"""H50-08（第一片）：把"一次真实模型派发"接成一份 typed reservation。

方案 §3.5 的计量规则落成三个可测动作：

* `reserve(dispatch_identity=…, request_instance=…)`：每次**真实**派发一个新且稳定的
  dispatch identity；同一 identity 再来一次是重放，**不授权**第二次调用；
* `settle(reservation, actual=1)`：请求确实发出去了才记账；
* `unknown(reason)`：请求发出去了但结果不可证（超时/断连/进程退出）→ 继续占额；
* `release(note)`：**没有派发**（闸门拒绝/预算不足）才释放。

R-H50-02 修的正是"重放不授权"这一条：控制存储对同一身份返回原预留属于**幂等读回**，
不是新的执行权。判据因此有两层，缺一不可：

1. **持久状态**：读回的预留只有仍处于 `RESERVED` 才可能被派发。`SETTLED`/`UNKNOWN`/
   `RELEASED` 都只说明那一笔已经发生过（或已经作废），再来一次只能阻塞；
2. **持久派发权（CAS）**：`dispatch_phase_facts(reservation_id, 'dispatch_authorized')`
   的主键插入是原子的，两个计量器/两个进程同时读回同一条 `RESERVED` 时只有一次插入成功，
   另一个拿到拒绝。内存里的 `_seen` 只是同实例的快速路径，不能当成执行围栏。

调用方只拿 reservation id；owner/额度都不由模型决定。child grant 与旧账映射仍待（H50-07 剩余）。
"""

from __future__ import annotations

import hashlib
from typing import Any

from yanxu_harness.tasks.budgets import BudgetRefused
from yanxu_harness.tasks.typed_budget_store import TypedBudgetDispatch, TypedBudgetReservation

from .dispatch_phases import DispatchPhaseLog, claim_log_for, reservation_state
from .execution_binding import DeploymentFacts
from .shared_budget import reserve_checked

__all__ = ["TypedDispatchMeter"]

#: 只有这个状态的读回才可能是"本次派发"；其余状态的重放一律不授权。
_RESERVED = "reserved"


def _reservation_state(reservation: Any) -> str:
    return reservation_state(reservation)


def _claim_log_for(store: Any) -> DispatchPhaseLog | None:
    return claim_log_for(store)


class TypedDispatchMeter:
    """一个 execution Task 上的一次派发计量器。"""

    def __init__(
        self,
        store: Any,
        *,
        task_id: str,
        run_id: str,
        unit: str = "model_requests",
        amount: int = 1,
        claims: Any = None,
    ) -> None:
        self._store = store
        self._task_id = task_id
        self._run_id = run_id
        self._unit = unit
        self._amount = amount
        self._seen: set[str] = set()
        self._claims = claims if claims is not None else _claim_log_for(store)

    @staticmethod
    def identity(parts: str) -> str:
        """稳定的 dispatch identity：同一逻辑派发在任何进程都得同一个值。"""

        return hashlib.sha256(parts.encode("utf-8")).hexdigest()[:32]

    def _authorizes(self, reservation: TypedBudgetReservation) -> bool:
        """这条读回的预留是否授权**本次**真实派发。"""

        if _reservation_state(reservation) != _RESERVED:
            # 幂等读回：SETTLED / UNKNOWN / RELEASED 都是"已经发生过"的事实。
            return False
        if self._claims is None:
            # 内存存储没有跨实例判据：此时只剩实例内去重，不能声称跨进程围栏。
            return True
        return bool(self._claims.claim(reservation.reservation_id))

    async def reserve(
        self, *, dispatch_identity: str, request_instance: str
    ) -> TypedBudgetReservation | None:
        """预留一次派发并取得派发权；重放/已结算/已被别人抢到都返回 `None`。"""

        if dispatch_identity in self._seen:
            return None
        reservation = await reserve_checked(
            self._store,
            TypedBudgetDispatch(
                task_id=self._task_id,
                run_id=self._run_id,
                dispatch_identity=dispatch_identity,
                request_instance=request_instance,
                unit=self._unit,
                amount=self._amount,
            ),
        )
        if not self._authorizes(reservation):
            # 注意：这里**不**释放。那条预留属于已经取得派发权的执行者，
            # 释放它等于替别人退款（R-H50-03 的同类错误）。
            return None
        self._seen.add(dispatch_identity)
        return reservation

    async def settle(self, reservation: TypedBudgetReservation, *, actual: int | None = None) -> None:
        await self._store.settle_typed_budget_reservation(
            reservation.reservation_id, actual=self._amount if actual is None else actual
        )

    async def unknown(self, reservation: TypedBudgetReservation, reason: str) -> None:
        await self._store.settle_typed_budget_reservation(
            reservation.reservation_id, unknown=reason or "outcome_unknown"
        )

    async def release(self, reservation: TypedBudgetReservation, *, note: str = "") -> None:
        await self._store.settle_typed_budget_reservation(
            reservation.reservation_id, release=True, note=note
        )

    # -- 便捷读法（诊断用） ---------------------------------------------------------

    def facts(self, deployment_facts: DeploymentFacts) -> dict[str, Any]:
        return {
            "task_id": self._task_id,
            "run_id": self._run_id,
            "unit": self._unit,
            "amount": self._amount,
            "deployment": deployment_facts.tool_visibility_fingerprint(),
        }


def refusal_code(exc: BaseException) -> str:
    """把预算拒绝摊成稳定机器码（派发闸门要回 `代码: 人话`）。"""

    if isinstance(exc, BudgetRefused):
        return "budget_refused"
    return getattr(exc, "code", "") or type(exc).__name__
