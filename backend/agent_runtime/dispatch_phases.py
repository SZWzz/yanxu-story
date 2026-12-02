"""H50-08/12（AC32）：派发的**阶段事实**（宿主自己的账，不碰包内部）。

为什么要它：预算账只回答"预留/结算/未知"，但"工具 handler 到底进没进"是宿主才知道的事实。
没有这条事实，"执行失败就 release"会把已经进入 handler 的那一笔退回去（等于白跑一次还被退款）。

表与 `step_context_manifests` 同库同风格（项目自己的 `agent.sqlite3`），按
`(reservation_id, phase)` 主键幂等追加。

规则（RR-H50-03 之后）：退款需要**明确的未派发事实**。

* `entered`（`handler_entered`/`provider_entered`）与 `dispatch_attempted` 都是**正面**证据：
  有了它就不能退款（结果不明就按 unknown 占额）；
* 只有显式记下的 `not_dispatched` 阶段（宿主的闸门确实在开连接之前拒绝了）才允许 release；
* 两者都没有 = 无证据，不是"没发生"——保持 unknown 占额。

`claim(reservation_id)`（R-H50-02）用的是同一张表里的 `dispatch_authorized` 阶段：
`INSERT OR IGNORE` 的 rowcount 就是一次原子 CAS——同一个 `reservation_id` 只有一个执行者
能拿到派发权。它**不是** entered：拿到派发权只说明"这一笔由我发"。

数据库连接本身在持久层（`backend/sqlite_support.py`），这里只写 SQL。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ..sqlite_support import open_writable

SCHEMA = """
CREATE TABLE IF NOT EXISTS dispatch_phase_facts (
    reservation_id TEXT NOT NULL,
    phase TEXT NOT NULL,
    at REAL NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (reservation_id, phase)
)
"""

ENTERED_PHASES = ("handler_entered", "provider_entered")

#: 派发权归属：**同一个 `reservation_id` 只有一个执行者**。它不是 entered ——
#: 拿到派发权只说明"这一笔由我发"，Provider 是否真的被调用仍要另记 `provider_entered`。
AUTHORIZATION_PHASE = "dispatch_authorized"

#: `run_with_reservation` 在调用执行回调用之前自己记下的"派发已开始"。
#: 它与 entered 同属**正面**证据（不能退款），但不是 entered（不知道是否到了 Provider）。
DISPATCH_ATTEMPTED_PHASE = "dispatch_attempted"

#: 唯一的"明确未派发"事实：闸门/预算在开连接之前就拒绝了。
NOT_DISPATCHED_PHASE = "not_dispatched"

#: 所有"已经往外走过"的阶段：有任何一个就不能把预留当成没发生。
STARTED_PHASES = (DISPATCH_ATTEMPTED_PHASE, *ENTERED_PHASES)


class DispatchPhaseLog:
    def __init__(self, database: str | Path) -> None:
        self.path = Path(database)
        connection = self._connect()
        try:
            connection.executescript(SCHEMA)
            connection.commit()
        finally:
            connection.close()

    def _connect(self) -> Any:
        return open_writable(self.path, timeout=5.0)

    def record(self, reservation_id: str, phase: str, *, note: str = "", at: float | None = None) -> None:
        if not reservation_id or not phase:
            raise ValueError("a phase fact needs a reservation id and a phase")
        connection = self._connect()
        try:
            connection.execute(
                "INSERT OR IGNORE INTO dispatch_phase_facts(reservation_id, phase, at, note)"
                " VALUES (?, ?, ?, ?)",
                (reservation_id, phase, float(at if at is not None else time.time()), note),
            )
            connection.commit()
        finally:
            connection.close()

    def claim(self, reservation_id: str, *, phase: str = AUTHORIZATION_PHASE) -> bool:
        """原子登记"这一笔预留的派发权归本次执行"；返回是否由本次抢到。

        靠 `(reservation_id, phase)` 主键 + `INSERT OR IGNORE` 的 rowcount 做 CAS：
        两个进程/两把计量器同时读回同一条 RESERVED 预留时，只有一次插入成功，
        另一次拿到 `False`（阻塞，不授权）。
        """

        if not reservation_id or not phase:
            raise ValueError("a dispatch claim needs a reservation id and a phase")
        connection = self._connect()
        try:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO dispatch_phase_facts(reservation_id, phase, at, note)"
                " VALUES (?, ?, ?, '')",
                (reservation_id, phase, time.time()),
            )
            connection.commit()
            return cursor.rowcount > 0
        finally:
            connection.close()

    def claimed(self, reservation_id: str, *, phase: str = AUTHORIZATION_PHASE) -> bool:
        return phase in self.phases(reservation_id)

    def started(self, reservation_id: str) -> bool:
        """已经往外走过（包括只到"派发开始"）——任何一项都是不能退款的正面证据。"""

        return any(phase in STARTED_PHASES for phase in self.phases(reservation_id))

    def mark_not_dispatched(self, reservation_id: str, *, note: str = "") -> None:
        """显式记下"这一笔确实没出去"；这是唯一允许退款的证据。"""

        self.record(reservation_id, NOT_DISPATCHED_PHASE, note=note)

    def not_dispatched(self, reservation_id: str) -> bool:
        return NOT_DISPATCHED_PHASE in self.phases(reservation_id)

    def phases(self, reservation_id: str) -> list[str]:
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT phase FROM dispatch_phase_facts WHERE reservation_id = ? ORDER BY at",
                (reservation_id,),
            ).fetchall()
        finally:
            connection.close()
        return [str(row[0]) for row in rows]

    def entered(self, reservation_id: str) -> bool:
        return any(phase in ENTERED_PHASES for phase in self.phases(reservation_id))


async def release_unless_entered(store: Any, log: DispatchPhaseLog, reservation_id: str) -> str:
    """三路收尾：进了执行/开了派发 → unknown 占额；明确未派发 → 释放；无证据 → 也占额。

    返回 `kept_entered`（含已开始的派发）/ `settled_unknown`（无证据） / `released`（明确未派发）。
    """

    if log.started(reservation_id):
        await store.settle_typed_budget_reservation(
            reservation_id,
            unknown="dispatch_outcome_unknown",
            note="the dispatch already started; the reservation stays charged",
        )
        return "kept_entered"
    if log.not_dispatched(reservation_id):
        await store.settle_typed_budget_reservation(
            reservation_id, release=True, note="an explicit not-dispatched fact was recorded"
        )
        return "released"
    await store.settle_typed_budget_reservation(
        reservation_id,
        unknown="dispatch_evidence_missing",
        note="no entered and no not-dispatched fact; absence is not proof",
    )
    return "settled_unknown"


async def settle_entered_as_unknown(store: Any, log: DispatchPhaseLog, reservation_id: str) -> str:
    """进程中断后的收尾：entered 过但结果未知 → 按 unknown 结算（占额、不退款）。"""

    if not log.entered(reservation_id):
        return "not_entered"
    await store.settle_typed_budget_reservation(
        reservation_id, unknown="entered_outcome_unknown", note="recovered_after_crash"
    )
    return "settled_unknown"


def reservation_state(reservation: Any) -> str:
    """预留的持久状态（`reserved`/`settled`/`unknown`/`released`）。"""

    state = getattr(reservation, "state", None)
    return str(getattr(state, "value", state) or "")


def claim_log_for(store: Any) -> DispatchPhaseLog | None:
    """派发权的持久账：与控制存储同一个库文件；内存存储没有路径，就没有跨实例围栏。"""

    path = getattr(store, "path", None)
    if path is None:
        return None
    return DispatchPhaseLog(path)


__all__ = [
    "AUTHORIZATION_PHASE",
    "DISPATCH_ATTEMPTED_PHASE",
    "DispatchPhaseLog",
    "ENTERED_PHASES",
    "NOT_DISPATCHED_PHASE",
    "STARTED_PHASES",
    "claim_log_for",
    "release_unless_entered",
    "reservation_state",
    "settle_entered_as_unknown",
]
