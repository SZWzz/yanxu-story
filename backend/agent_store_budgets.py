"""Root request budgets, reservations, settlements, and child grants for AgentStore."""

from __future__ import annotations

from .agent_child_policy import DEFAULT_ROOT_REQUEST_LIMIT
from .agent_store_util import _json
from typing import Any
import json
import math
import sqlite3
import uuid
from . import agent_store as _store_host


class AgentBudgetStoreMixin:
    """Root request budgets, reservations, settlements, and child grants for AgentStore."""
    @staticmethod
    def _budget_row(row: sqlite3.Row | None) -> dict[str, Any]:
        if row is None:
            return {}
        item = dict(row)
        item["available"] = round(
            max(0.0, float(item["limit_amount"]) - float(item["used"]) - float(item["outstanding_reserved"])),
            6,
        )
        return item

    @staticmethod
    def _budget_reservation_row(row: sqlite3.Row | None) -> dict[str, Any]:
        return {} if row is None else dict(row)

    @staticmethod
    def _checked_budget_amount(amount: Any, *, unit: str) -> float:
        """额度只接受有限、正数、同口径的整数计数；小数/NaN/Infinity/负值一律拒绝。"""

        if unit not in _store_host.AgentStore.BUDGET_UNITS:
            raise ValueError(f"unsupported budget unit: {unit!r}")
        try:
            value = float(amount)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"budget amount is not a number: {amount!r}") from exc
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"budget amount must be finite and positive: {amount!r}")
        if unit == "model_requests" and abs(value - round(value)) > 1e-9:
            raise ValueError(f"model request budgets are whole counts: {amount!r}")
        return float(value)

    @staticmethod
    def _checked_budget_limit(limit: Any) -> float:
        try:
            value = float(limit)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"budget limit is not a number: {limit!r}") from exc
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"budget limit must be finite and positive: {limit!r}")
        return float(value)

    def ensure_root_budget(
        self,
        root_task_id: str,
        *,
        limit: float = DEFAULT_ROOT_REQUEST_LIMIT,
        unit: str = "model_requests",
    ) -> dict[str, Any]:
        """保证一个根任务有一份持久余额；已有更低上限时收紧到更低的那一份，不静默提高。"""

        wanted = self._checked_budget_limit(limit)
        if unit not in self.BUDGET_UNITS:
            raise ValueError(f"unsupported budget unit: {unit!r}")
        now = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO agent_v2_root_budgets "
                "(project_id, root_task_id, unit, limit_amount, used, outstanding_reserved, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 0, 0, ?, ?) "
                "ON CONFLICT(project_id, root_task_id, unit) DO NOTHING",
                (self.project_id, str(root_task_id), unit, wanted, now, now),
            )
            connection.execute(
                "UPDATE agent_v2_root_budgets SET limit_amount = ?, updated_at = ? "
                "WHERE project_id = ? AND root_task_id = ? AND unit = ? AND limit_amount > ?",
                (wanted, now, self.project_id, str(root_task_id), unit, wanted),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_root_budgets WHERE project_id = ? AND root_task_id = ? AND unit = ?",
                (self.project_id, str(root_task_id), unit),
            ).fetchone()
        return self._budget_row(row)

    def get_root_budget(self, root_task_id: str, *, unit: str = "model_requests") -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_root_budgets WHERE project_id = ? AND root_task_id = ? AND unit = ?",
                (self.project_id, str(root_task_id), unit),
            ).fetchone()
        return self._budget_row(row) if row is not None else None

    def remaining_root_budget(self, root_task_id: str, *, unit: str = "model_requests") -> float | None:
        """根任务的可支配额度；没有余额行时回 `None`（= 未设额度，而不是无限）。"""

        row = self.get_root_budget(root_task_id, unit=unit)
        return None if not row else float(row["available"])

    def read_budget_reservation(self, reservation_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND reservation_id = ?",
                (self.project_id, str(reservation_id)),
            ).fetchone()
        return self._budget_reservation_row(row) if row is not None else None

    def list_budget_reservations(
        self, root_task_id: str, *, unit: str | None = None
    ) -> list[dict[str, Any]]:
        query = (
            "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND root_task_id = ?"
        )
        values: list[Any] = [self.project_id, str(root_task_id)]
        if unit is not None:
            query += " AND unit = ?"
            values.append(str(unit))
        query += " ORDER BY created_at, reservation_id"
        with self._lock, self._connect() as connection:
            rows = connection.execute(query, values).fetchall()
        return [self._budget_reservation_row(row) for row in rows]

    def reserve_root_budget(
        self,
        root_task_id: str,
        *,
        task_id: str,
        amount: float,
        dispatch_identity: str,
        unit: str = "model_requests",
        reservation_id: str = "",
        limit: float = DEFAULT_ROOT_REQUEST_LIMIT,
        now: str | None = None,
    ) -> tuple[dict[str, Any] | None, str, str]:
        """派发前预留：同一个 dispatch 身份只预留一次；额度不够就在**事务里**拒绝。

        返回 `(reservation, refused_code, reason)`：预留成功时 `refused_code == ""`；
        重复身份拿回已有预留（不重复计数）；额度不足回 `root-budget-insufficient`。
        """

        wanted = self._checked_budget_amount(amount, unit=unit)
        identity = str(dispatch_identity or "").strip()
        if not identity:
            raise ValueError("a reservation needs a dispatch identity")
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND dispatch_identity = ?",
                (self.project_id, identity),
            ).fetchone()
            if existing is not None:
                return self._budget_reservation_row(existing), "", ""
            row, _, _ = self._budget_connection_row(connection, root_task_id, unit=unit, limit=limit)
            available = float(row["limit_amount"]) - float(row["used"]) - float(row["outstanding_reserved"])
            if wanted > available + 1e-9:
                return (
                    None,
                    "root-budget-insufficient",
                    f"根任务额度不足：可用 {round(max(0.0, available), 6)}、这次要 {wanted}",
                )
            moment = str(now or _store_host._now())
            rid = str(reservation_id or f"res:{root_task_id}:{uuid.uuid4().hex}")
            connection.execute(
                """INSERT INTO agent_v2_budget_reservations
                (reservation_id, project_id, root_task_id, task_id, unit, amount, state,
                 settled_amount, dispatch_identity, note, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'reserved', NULL, ?, '', ?, ?)
                ON CONFLICT(project_id, dispatch_identity) DO NOTHING""",
                (rid, self.project_id, str(root_task_id), str(task_id), unit, wanted, identity, moment, moment),
            )
            connection.execute(
                "UPDATE agent_v2_root_budgets SET outstanding_reserved = outstanding_reserved + ?, "
                "updated_at = ? WHERE project_id = ? AND root_task_id = ? AND unit = ?",
                (wanted, moment, self.project_id, str(root_task_id), unit),
            )
            created = connection.execute(
                "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND reservation_id = ?",
                (self.project_id, rid),
            ).fetchone()
            if created is None:  # 并发的同一身份赢了这一格：拿回它的预留，不重复计额
                created = connection.execute(
                    "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND dispatch_identity = ?",
                    (self.project_id, identity),
                ).fetchone()
            # 同一身份并发时上面多加过一次额度：按实际插入行数回滚多出来的那一份。
            if created is not None and str(created["reservation_id"]) != rid:
                connection.execute(
                    "UPDATE agent_v2_root_budgets SET outstanding_reserved = outstanding_reserved - ?, "
                    "updated_at = ? WHERE project_id = ? AND root_task_id = ? AND unit = ?",
                    (wanted, moment, self.project_id, str(root_task_id), unit),
                )
        return self._budget_reservation_row(created), "", ""

    def _budget_connection_row(
        self, connection: sqlite3.Connection, root_task_id: str, *, unit: str, limit: float
    ) -> tuple[dict[str, Any], bool, str]:
        """在已有事务里保证余额行存在（供预留与原子准入共用）。"""

        wanted = self._checked_budget_limit(limit)
        now = _store_host._now()
        connection.execute(
            "INSERT INTO agent_v2_root_budgets "
            "(project_id, root_task_id, unit, limit_amount, used, outstanding_reserved, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 0, 0, ?, ?) "
            "ON CONFLICT(project_id, root_task_id, unit) DO NOTHING",
            (self.project_id, str(root_task_id), unit, wanted, now, now),
        )
        connection.execute(
            "UPDATE agent_v2_root_budgets SET limit_amount = ?, updated_at = ? "
            "WHERE project_id = ? AND root_task_id = ? AND unit = ? AND limit_amount > ?",
            (wanted, now, self.project_id, str(root_task_id), unit, wanted),
        )
        row = connection.execute(
            "SELECT * FROM agent_v2_root_budgets WHERE project_id = ? AND root_task_id = ? AND unit = ?",
            (self.project_id, str(root_task_id), unit),
        ).fetchone()
        return self._budget_row(row), False, ""

    def settle_budget_reservation(
        self,
        reservation_id: str,
        *,
        state: str,
        settled_amount: float | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """结算/标未知/释放，幂等且**不退款**。

        * 重放同一个结算：返回已有行，一分不改；
        * `unknown`：按预留额计入已用（已经派发过、无法证明未消耗的额度不退）；
        * `released`：只给**可证明未曾开始**的工作，且只允许从 `reserved` 释放；
        * `settled`：按实际消耗计入已用，未用完的部分自然回到可支配额度（不是新额度）。
        """

        if state not in {"settled", "unknown", "released"}:
            raise ValueError(f"invalid budget settlement state: {state!r}")
        moment = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND reservation_id = ?",
                (self.project_id, str(reservation_id)),
            ).fetchone()
            if row is None:
                raise KeyError("budget reservation not found")
            current = str(row["state"])
            if current != "reserved":
                if state == "released" and current in {"settled", "unknown"}:
                    raise _store_host.AgentConflict(
                        "this reservation was already dispatched; releasing it would inflate the allowance"
                    )
                return self._budget_reservation_row(row)
            amount = float(row["amount"])
            consumed = amount if state == "unknown" else 0.0
            recorded: float | None = None
            if state == "settled":
                actual = amount if settled_amount is None else float(settled_amount)
                if not math.isfinite(actual) or actual < 0:
                    raise ValueError(f"settled amount must be finite and non-negative: {settled_amount!r}")
                if actual > amount + 1e-9:
                    # 孩子用超了预留：只按预留计入根账本（不把它变成新额度），但要留痕。
                    note = (note + f" | actual {actual} capped to reservation {amount}").strip(" |")
                    actual = amount
                consumed = actual
                recorded = actual
            connection.execute(
                "UPDATE agent_v2_budget_reservations SET state = ?, settled_amount = ?, note = ?, updated_at = ? "
                "WHERE project_id = ? AND reservation_id = ?",
                (state, recorded, str(note or ""), moment, self.project_id, str(reservation_id)),
            )
            connection.execute(
                "UPDATE agent_v2_root_budgets SET used = used + ?, "
                "outstanding_reserved = MAX(0, outstanding_reserved - ?), updated_at = ? "
                "WHERE project_id = ? AND root_task_id = ? AND unit = ?",
                (
                    consumed, amount, moment, self.project_id, str(row["root_task_id"]), str(row["unit"]),
                ),
            )
            updated = connection.execute(
                "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND reservation_id = ?",
                (self.project_id, str(reservation_id)),
            ).fetchone()
        return self._budget_reservation_row(updated)

    def charge_child_request(
        self, child_run_id: str, *, attempt_id: str
    ) -> dict[str, Any]:
        """**每次**子模型派发前占用一次划拨：同一个事务里判额度、记 child 与 attempt 的账。

        返回 `{"charged": bool, "code": str, "used": float, "granted": float}`：`charged=False`
        表示这次派发**没有被允许**（调用方必须不发请求），`code` 是给作者看的机器码。

        为什么是逐次而不是「领 attempt 时扣一笔」：领取租约只证明「有 worker 想跑」，
        不证明真的发出过请求（复验条件 2）；而每次派发前先落账，进程随后消失也留下了
        「这一次已经花掉」的持久证据，恢复只能用真实剩余额度（复验条件 1）。
        """

        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            run = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
            if run is None:
                return {"charged": False, "code": "child-run-not-found", "used": 0.0, "granted": 0.0}
            attempt = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, str(attempt_id)),
            ).fetchone()
            if attempt is None or str(attempt["child_run_id"]) != str(child_run_id):
                return {"charged": False, "code": "child-attempt-not-found", "used": 0.0, "granted": 0.0}
            if str(run["status"]) != "running" or str(run["current_attempt_id"]) != str(attempt_id):
                return {
                    "charged": False,
                    "code": str(run["error_code"] or "") or "child-attempt-superseded",
                    "used": float(run["budget_used"] or 0.0),
                    "granted": float(run["budget_reserved"] or 0.0),
                }
            if str(attempt["status"]) != "running":
                return {
                    "charged": False,
                    "code": str(attempt["error_code"] or "") or "child-attempt-not-running",
                    "used": float(run["budget_used"] or 0.0),
                    "granted": float(run["budget_reserved"] or 0.0),
                }
            granted = float(run["budget_reserved"] or 0.0) or float(run["budget_requested"] or 0.0)
            used = float(run["budget_used"] or 0.0)
            if granted > 0 and used + 1.0 > granted + 1e-9:
                # 额度已用尽：**不发请求**，把这次拒绝如实记在 attempt 上（不影响 inquiries）。
                row = connection.execute(
                    "SELECT COUNT(*) FROM agent_v2_child_attempts "
                    "WHERE project_id = ? AND child_run_id = ? AND status = 'running'",
                    (self.project_id, str(child_run_id)),
                ).fetchone()
                note = {
                    "refused_at": _store_host._now(),
                    "reason": self.CHILD_DISPATCH_CHARGE,
                    "used": used,
                    "granted": granted,
                    "running_attempts": int(row[0] if row else 0),
                }
                refused = dict(_json(attempt["usage_json"], {}) or {})
                refused["last_dispatch_refusal"] = note
                connection.execute(
                    "UPDATE agent_v2_child_attempts SET usage_json = ?, updated_at = ? "
                    "WHERE project_id = ? AND attempt_id = ?",
                    (json.dumps(refused, ensure_ascii=False, default=str), _store_host._now(), self.project_id, str(attempt_id)),
                )
                return {"charged": False, "code": self.CHILD_DISPATCH_CHARGE, "used": used, "granted": granted}
            moment = _store_host._now()
            connection.execute(
                "UPDATE agent_v2_child_runs SET budget_used = budget_used + 1, updated_at = ? "
                "WHERE project_id = ? AND child_run_id = ?",
                (moment, self.project_id, str(child_run_id)),
            )
            usage = dict(_json(attempt["usage_json"], {}) or {})
            usage["charged_requests"] = float(usage.get("charged_requests") or 0.0) + 1.0
            usage["budget_charged"] = 1
            connection.execute(
                "UPDATE agent_v2_child_attempts SET usage_json = ?, updated_at = ? "
                "WHERE project_id = ? AND attempt_id = ?",
                (json.dumps(usage, ensure_ascii=False, default=str), moment, self.project_id, str(attempt_id)),
            )
        return {"charged": True, "code": "", "used": used + 1.0, "granted": granted}

    def child_charged_requests(self, child_run_id: str) -> float:
        """这个孩子**持久**占用掉的请求数（逐次派发前记账 + 失联 reconcile 的结果）。"""

        row = self.get_child_run(str(child_run_id)) or {}
        return float(row.get("budget_used") or 0.0)

    def settle_child_grant(
        self,
        child_run_id: str,
        *,
        state: str,
        actual: float | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """把孩子那份划拨结算回根账本（幂等）。

        这是「按 child 行找划拨」的唯一薄封装：记账本身仍只有 `settle_budget_reservation`
        一处。没有划拨（旧行/测试夹具）时是无操作，返回空 dict。
        """

        row = self.get_child_run(str(child_run_id)) or {}
        root_task_id = str(row.get("root_task_id") or "")
        spawn_identity = str(row.get("spawn_identity") or "")
        if not root_task_id or not spawn_identity:
            return {}
        reservation_id = f"grant:{root_task_id}:{spawn_identity}"
        if self.read_budget_reservation(reservation_id) is None:
            return {}
        return self.settle_budget_reservation(
            reservation_id, state=state, settled_amount=actual, note=str(note or "")
        )

    def reserve_child_grant(
        self,
        root_task_id: str,
        *,
        child_task_id: str,
        spawn_identity: str,
        amount: float,
        unit: str = "model_requests",
        limit: float = DEFAULT_ROOT_REQUEST_LIMIT,
    ) -> tuple[dict[str, Any] | None, str, str]:
        """把根余额的一部分划给孩子：同一个 spawn 身份只划一次（重放拿回同一预留）。"""

        return self.reserve_root_budget(
            root_task_id,
            task_id=child_task_id,
            amount=amount,
            dispatch_identity=f"grant:{spawn_identity}",
            unit=unit,
            reservation_id=f"grant:{root_task_id}:{spawn_identity}",
            limit=limit,
        )
