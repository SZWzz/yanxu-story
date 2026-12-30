"""AC31/32：宿主根预算的 typed 唯一权威（普通回合、摘要、子任务共用）。

`TypedBudgetLedger` 绑定**一个已打开**的 `SqliteControlStore`（`enable_typed_budgets=True`，
不需要 orchestration）：句柄由 `AgentService` 按项目持有，直到服务关闭，不在每次派发时
open/close/schema-init（见路线决定 §3.3）。所有操作都是短事务，不把写事务跨 await 持有。

语义：

* 根任务在控制库里是一条真实 Task（`admit_task`），policy 按单位合并更新：请求/工具额度
  跟随配置（升降都生效），token 上限只升不降；
* 每次真实派发一份 `model_requests` reservation；拿不到就是零派发；
* 结算/未知/释放都走 typed 账；未知持续占额，不退款；
* `balance()` 从 typed usage 读；`agent_v2_root_budgets` 不再由生产写入。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from yanxu_harness.tasks.budgets import BudgetLimit, BudgetOwnerRef, BudgetPolicySnapshot
from yanxu_harness.tasks.typed_budget_store import TypedBudgetDispatch

from .dispatch_phases import claim_log_for, reservation_state

__all__ = [
    "TypedBudgetLedger",
    "ToolDispatchMeter",
    "root_budget_owner",
    "trusted_token_bounds",
]

UNIT = "model_requests"

#: token 单位是**单调不降**的：同一根任务可能先用大窗口模型、再用小窗口模型
#: （re-generate/压缩后重问），后一次 ensure 不能把已经花掉 1M token 的上限降到 240k。
#: 但这条只约束这两个单位本身，不能顺带吞掉请求/工具额度的降限（R-HUP-03）。
MONOTONIC_UNITS = ("input_tokens", "output_tokens")


def _policy_version(limits: tuple[BudgetLimit, ...]) -> str:
    """从**合并后**的限额派生版本号：同限额幂等、降限/换限必得新版本。

    `typed_budget_policy_versions` 里版本不可复用，所以版本必须只由最终生效的限额
    决定；用“请求额度 + 期望 token 上界”拼版本会在保留旧 token 上限时写出一个
    与内容不符的版本。
    """

    parts = [
        f"{item.unit.value}={int(item.limit)}"
        for item in sorted(limits, key=lambda item: item.unit.value)
    ]
    return "v1:" + ",".join(parts)


def _merged_limits(
    existing: BudgetPolicySnapshot, desired: BudgetPolicySnapshot
) -> tuple[tuple[BudgetLimit, ...], tuple[str, ...]]:
    """按单位合并：请求/工具额度跟随最新配置，token 上限只升不降。

    返回 `(limits, kept)`，`kept` 记录因单调规则而保留旧上限的单位，用于让变更记录
    显式写出“为什么写进去的上限与请求的不同”，而不是静默丢字段。
    """

    merged: dict[str, BudgetLimit] = {}
    kept: list[str] = []
    for limit in existing.limits:
        unit = limit.unit.value
        wanted = desired.limit_for(unit)
        if wanted is None:
            # 省略任何已核对额度都等于放宽：保留旧上限；token 单位额外在变更记录里说明。
            merged[unit] = limit
            if unit in MONOTONIC_UNITS:
                kept.append(unit)
            continue
        if unit in MONOTONIC_UNITS and limit.limit > wanted.limit:
            merged[unit] = limit
            kept.append(unit)
        else:
            merged[unit] = wanted
    for limit in desired.limits:
        merged.setdefault(limit.unit.value, limit)
    # 与 `BudgetPolicySnapshot.__post_init__` 的稳定顺序一致：同一限额集合在任何调用顺序下
    # 都得到同一个 tuple/version/digest，不会因为插入顺序制造“新版本”。
    limits = tuple(sorted(merged.values(), key=lambda item: item.unit.value))
    return limits, tuple(kept)


def trusted_token_bounds(model: Any) -> tuple[int, int] | None:
    """AC31：只有可信配置给出窗口/输出上界时才产生 token hard limit。

    两个值都来自服务端 Provider 配置（不是模型自报、不是 usage）。任一缺失就返回
    None —— host 不凭空造 token 上限，也不把“未知”记成 0。`tokens` 在包里被标记为
    歧义单位，所以分别用 `input_tokens`/`output_tokens` 两个明确单位。
    """

    window = getattr(model, "context_window", None)
    max_output = getattr(model, "max_output_tokens", None)
    for value in (window, max_output):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            return None
    return int(window), int(max_output)


def root_budget_owner(namespace: str, root_task_id: str) -> BudgetOwnerRef:
    return BudgetOwnerRef(kind="task_root", namespace=str(namespace), owner_id=str(root_task_id))


class TypedBudgetLedger:
    """一个项目的 typed 预算门面；共享同一个控制库句柄（内部 RLock 串行化）。"""

    def __init__(self, port: Any, *, namespace: str) -> None:
        self._port = port
        self.namespace = str(namespace)

    async def ensure_root(
        self,
        *,
        root_task_id: str,
        session_id: str,
        limit: float,
        token_bounds: tuple[int, int] | None = None,
        dispatch_limit: int | None = None,
    ) -> None:
        from yanxu_harness.tasks.types import TaskAdmission

        root = str(root_task_id)
        if await self._port.read_task(root) is None:
            await self._port.admit_task(
                TaskAdmission(
                    namespace=self.namespace,
                    session_id=str(session_id or "session"),
                    task_id=root,
                    run_id=root,
                    root_task_id=root,
                )
            )
        owner = root_budget_owner(self.namespace, root)
        request_limit = int(max(1.0, float(limit)))
        effective_dispatch_limit = (
            request_limit if dispatch_limit is None else int(max(1, int(dispatch_limit)))
        )
        policy_version = (
            f"v1:{request_limit}:"
            f"{int(token_bounds[0]) if token_bounds else 0}:"
            f"{int(token_bounds[1]) if token_bounds else 0}"
            if effective_dispatch_limit == request_limit
            else (
                f"v1:{request_limit}:{effective_dispatch_limit}:"
                f"{int(token_bounds[0]) if token_bounds else 0}:"
                f"{int(token_bounds[1]) if token_bounds else 0}"
            )
        )
        desired = BudgetPolicySnapshot(
            owner=owner,
            session_id=str(session_id or "session"),
            # 版本随上限变化：包的 CAS 要求更新时 version 与 digest 都是新的；
            # 同上限重复 ensure 则 version/digest 相同，是幂等读回而不是重写。
            policy_version=policy_version,
            limits=(
                BudgetLimit(
                    unit="model_requests", limit=request_limit, mode="hard"
                ),
                BudgetLimit(
                    unit="dispatches", limit=effective_dispatch_limit, mode="hard"
                ),
                *(
                    (
                        # 单次派发按“窗口/输出上界”预留；总量上限按根请求额度放大，
                        # 否则一次请求就会把整条根预算吃光，后续真实请求全被拒。
                        BudgetLimit(
                            unit="input_tokens",
                            limit=int(token_bounds[0]) * request_limit,
                            mode="hard",
                            hard_bound_ref="provider:context_window*agent_root_request_limit",
                        ),
                        BudgetLimit(
                            unit="output_tokens",
                            limit=int(token_bounds[1]) * request_limit,
                            mode="hard",
                            hard_bound_ref="provider:max_output_tokens*agent_root_request_limit",
                        ),
                    )
                    if token_bounds
                    else ()
                ),
            ),
        )
        await self.ensure_policy(desired)

    async def ensure_policy(self, desired: BudgetPolicySnapshot) -> None:
        """建/改 policy 都走 CAS：已有摘要不同就用 expected_policy_digest 更新。

        H50-AC26：策略的增删改/降限不能绕过并发预留；竞争失败要显式检查一次
        读回的摘要，不能静默沿用旧上限或写入未核对的新上限。

        R-HUP-03：token 上限的单调不降只是**两个 token 单位**的语义，不能把整次
        ensure 提前 return 掉 —— 否则降根请求额度（以及 dispatches）会被一起吞掉。
        这里按单位合并出最终限额，再对完整 policy 做一次 CAS。
        """

        existing = await self._port.read_budget_policy(desired.owner)
        if existing is None:
            await self._port.put_budget_policy(desired)
            return
        if existing.digest == desired.digest:
            return
        limits, kept = _merged_limits(existing, desired)
        if (
            limits == tuple(existing.limits)
            and desired.session_id == existing.session_id
            and desired.max_tasks_per_root == existing.max_tasks_per_root
            and desired.max_depth == existing.max_depth
        ):
            # 合并/保留之后没有任何可生效的变化：不写空变更记录，也不制造新版本。
            return
        # 版本由**合并后的限额 + 变更序号**派生：`typed_budget_policy_versions` 的版本不可复用，
        # 而“1 → 4 → 1”这种回到旧额度也是真实变更。序号让并发写者读到同一个序号时得到同一个
        # 版本（CAS 竞争可幂等读回），回到旧额度时又不会撞上历史版本。
        generation = len(await self._port.read_budget_policy_changes(desired.owner)) + 1
        effective = replace(
            desired,
            limits=limits,
            policy_version=f"{_policy_version(limits)}#{generation}",
        )
        import uuid as _uuid

        reason = "refresh the root request budget policy after a config change"
        if kept:
            reason += "; kept the already-verified upper bound for " + ", ".join(kept)
        try:
            await self._port.update_budget_policy(
                effective,
                expected_policy_digest=existing.digest,
                actor="host:agent-service",
                idempotency_key=(
                    f"policy:{effective.owner.key}:{effective.digest}:{_uuid.uuid4().hex}"
                ),
                authorization_ref="config:agent_root_request_limit",
                reason=reason,
            )
        except Exception:
            # 竞争：另一个写入者先改了 policy。读回同一份 desired 可视为已完成；
            # 否则显式冲突，绝不把旧策略当成新策略继续用。
            refreshed = await self._port.read_budget_policy(desired.owner)
            if refreshed is not None and refreshed.digest == effective.digest:
                return
            raise

    async def reserve(
        self,
        *,
        root_task_id: str,
        dispatch_identity: str,
        request_instance: str | None = None,
        amount: int = 1,
        unit: str = UNIT,
    ) -> Any | None:
        from .shared_budget import reserve_checked

        try:
            return await reserve_checked(
                self._port,
                TypedBudgetDispatch(
                    task_id=str(root_task_id),
                    run_id=str(root_task_id),
                    dispatch_identity=str(dispatch_identity),
                    request_instance=str(request_instance or dispatch_identity),
                    unit=str(unit),
                    amount=max(1, int(amount)),
                ),
            )
        except Exception:  # noqa: BLE001 - 预算拒绝也是"没有派发权"，不向外抛
            return None

    async def settle(
        self,
        reservation_id: str,
        *,
        actual: int | None = None,
        unknown: bool = False,
        release: bool = False,
        note: str = "",
        unit: str = UNIT,
    ) -> None:
        if not reservation_id:
            return
        try:
            if release:
                await self._port.settle_typed_budget_reservation(
                    reservation_id, release=True, note=str(note or "")
                )
            elif unknown:
                await self._port.settle_typed_budget_reservation(
                    reservation_id, unknown=str(note or "outcome_unknown")
                )
            else:
                await self._port.settle_typed_budget_reservation(
                    reservation_id, actual=None if actual is None else int(actual)
                )
        except Exception:  # noqa: BLE001 - 重放/已结算：幂等边界在存储层
            return

    async def find_reserved(self, *, root_task_id: str, dispatch_identity: str) -> str | None:
        owner = root_budget_owner(self.namespace, root_task_id)
        try:
            rows = await self._port.read_typed_budget_reservations_for_owner(owner)
        except Exception:  # noqa: BLE001
            return None
        for row in rows:
            dispatch = getattr(row, "dispatch", None)
            state = str(getattr(getattr(row, "state", ""), "value", getattr(row, "state", "")))
            if (
                dispatch is not None
                and str(getattr(dispatch, "dispatch_identity", "")) == str(dispatch_identity)
                and state == "reserved"
            ):
                return str(getattr(row, "reservation_id", ""))
        return None

    async def balance(
        self, *, root_task_id: str, limit: float, unit: str = UNIT
    ) -> dict[str, Any]:
        owner = root_budget_owner(self.namespace, root_task_id)
        try:
            usage = await self._port.read_typed_budget_usage(owner, str(unit))
        except Exception:  # noqa: BLE001
            usage = None
        fallback = int(max(1.0, float(limit)))
        used = int(getattr(usage, "actual", 0) or 0)
        reserved = int(getattr(usage, "reserved", 0) or 0)
        unknown = int(getattr(usage, "unknown", 0) or 0)
        ceiling = getattr(usage, "limit", None)
        ceiling = int(ceiling) if ceiling is not None else fallback
        return {
            "root_task_id": str(root_task_id),
            "unit": str(unit),
            "limit": ceiling,
            "used": used,
            "reserved": reserved,
            "unknown": unknown,
            # R-HUP-05：unknown 仍占额（存储也照样拒绝下一笔），余额不能把它当可用。
            # 缺账/未知上限时保留诚实语义：ceiling 回退到配置值，不把缺失当 0。
            "available": max(0, ceiling - used - reserved - unknown),
        }


class ToolDispatchMeter:
    """给工具网关用的 `dispatches` 计量器（`reserve/settle/release/unknown` 接口）。

    与模型请求同一份 typed 账、同一个根 owner；身份由网关给出的稳定 `dispatch_identity`
    决定，重放不会新增派发权。
    """

    def __init__(
        self,
        ledger: TypedBudgetLedger,
        *,
        root_task_id: str,
        claims: Any = None,
        limit: int | None = None,
    ) -> None:
        self._ledger = ledger
        self.root_task_id = str(root_task_id)
        # 派发权的持久账（与模型派发同一张 `dispatch_phase_facts`）。没有它时只剩
        # 实例内去重，不能声称跨进程互斥；生产控制库有路径，总是有它。
        self._claims = claims if claims is not None else claim_log_for(ledger._port)
        self._seen: set[str] = set()
        self._default_limit: int | None = None if limit is None else int(max(1, int(limit)))
        self.last_limit: int | None = self._default_limit
        self.last_available: int | None = self._default_limit
        self.exhausted: bool = False

    async def refresh_balance(self, *, limit: float | None = None) -> dict[str, Any]:
        """刷新 `dispatches` 余额快照，供下一轮提醒或无工具受控收尾使用。"""
        effective_limit = (
            float(limit)
            if limit is not None
            else float(
                self._default_limit
                if self._default_limit is not None
                else (self.last_limit if self.last_limit is not None else 1)
            )
        )
        snapshot = await self._ledger.balance(
            root_task_id=self.root_task_id, limit=effective_limit, unit="dispatches"
        )
        self.last_limit = int(snapshot["limit"])
        self.last_available = int(snapshot["available"])
        self.exhausted = self.last_available <= 0
        return snapshot

    def _authorizes(self, reservation: Any) -> bool:
        """这条读回的预留是否授权**本次**真实工具派发（R-HUP-04）。

        预算存储对同一身份返回原预留是幂等读回，不是新的执行权：`SETTLED`/
        `UNKNOWN`/`RELEASED` 只说明那一笔已经发生过；仍 `RESERVED` 的还要在持久账上
        抢到 `dispatch_authorized`（CAS），两个计量器/两个进程同时读回时只有一个能派发。
        """

        if reservation_state(reservation) != "reserved":
            return False
        if self._claims is None:
            return True
        return bool(self._claims.claim(str(getattr(reservation, "reservation_id", ""))))

    async def reserve(self, *, dispatch_identity: str, request_instance: str = "") -> Any | None:
        if dispatch_identity in self._seen:
            return None
        reservation = await self._ledger.reserve(
            root_task_id=self.root_task_id,
            dispatch_identity=str(dispatch_identity),
            request_instance=str(request_instance or dispatch_identity),
            amount=1,
            unit="dispatches",
        )
        if reservation is None:
            # 预算不足拒绝：立即标记耗尽，下一轮切入无工具受控收尾。
            self.exhausted = True
            self.last_available = 0
            return None
        if not self._authorizes(reservation):
            # 重放/已结算/已被别人抢到：不释放、不授权，也不调用外部 handler。
            return None
        self._seen.add(str(dispatch_identity))
        return reservation

    async def settle(self, reservation: Any, **_kwargs: Any) -> None:
        await self._ledger.settle(
            str(getattr(reservation, "reservation_id", "")), actual=1, unit="dispatches"
        )

    async def release(self, reservation: Any, *, note: str = "") -> None:
        await self._ledger.settle(
            str(getattr(reservation, "reservation_id", "")),
            release=True,
            note=str(note or ""),
            unit="dispatches",
        )

    async def unknown(self, reservation: Any, reason: str = "") -> None:
        await self._ledger.settle(
            str(getattr(reservation, "reservation_id", "")),
            unknown=True,
            note=str(reason or "tool_outcome_unknown"),
            unit="dispatches",
        )
