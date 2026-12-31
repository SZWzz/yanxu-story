"""Attempt identity, worker leases, retries, and cancellation for AgentStore."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping, Sequence

from .agent_authorization import normalize_authorization_mode
from .agent_store_transcript import _mark_unanswered_tool_results
from .agent_store_util import AgentConflict, _json
from .execution_admission import (
    ensure_payload_within_limit,
    ensure_queue_capacity,
    execution_admission_lock,
    has_execution_slot,
)

TERMINAL_TURN_STATUSES = {"succeeded", "failed", "canceled", "expired", "outcome_unknown"}
ACTIVE_ATTEMPT_STATUSES = {"queued", "running", "waiting_user"}
ATTEMPT_TERMINAL_STATUSES = TERMINAL_TURN_STATUSES | {"expired"}
# `resolved` 由审批交接写进库（见 `_create_resume_attempt_connection`）：它既不是「还活着」
# 也不是终态 —— 它派生出了下一个 attempt，本身不再可运行，也不该被取消当成冲突。
# 以前它不在任何集合里，于是 `cancel_attempt` 对它落到 raise 分支（批准后点取消 → 409）。
HANDED_OFF_ATTEMPT_STATUSES = {"resolved"}
ALL_ATTEMPT_STATUSES = ACTIVE_ATTEMPT_STATUSES | ATTEMPT_TERMINAL_STATUSES | HANDED_OFF_ATTEMPT_STATUSES
MAX_ASSISTANT_TEXT_CHARS = 80_000
ALLOWED_ATTEMPT_TRANSITIONS: dict[str, set[str]] = {
    "queued": {"running", "canceled"},
    "running": {"waiting_user", "succeeded", "failed", "canceled", "outcome_unknown"},
    "waiting_user": {"queued", "resolved", "canceled", "expired"},
    "outcome_unknown": {"reconciled"},
    "succeeded": set(),
    "failed": set(),
    "canceled": set(),
    "expired": set(),
    "reconciled": set(),
    "resolved": set(),
}


def assert_attempt_transition(current: str, next_status: str) -> None:
    """状态机表参与判定，不只是装饰：非法迁移在这里挡，而不是靠 SQL 的 WHERE 悄悄不写。

    合法集从表里读；表本身由 `ALL_ATTEMPT_STATUSES` 覆盖 —— 少一个键就是少一次守卫。
    """

    if current not in ALLOWED_ATTEMPT_TRANSITIONS:
        raise AgentConflict(f"未知 attempt 状态 {current!r}；声明表里没有它")
    if next_status in ALLOWED_ATTEMPT_TRANSITIONS[current]:
        return
    raise AgentConflict(
        f"attempt 状态迁移 {current} → {next_status} 不是合法迁移"
        "；终态与已交接的 attempt 都不可复活，迟到回调要用 run_id fencing 而不是改写状态"
    )


def _aggregate_attempt_usage(attempts: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Sum one durable snapshot per attempt; absent fields remain unknown."""
    rows = list(attempts)
    reports = [row.get("usage") for row in rows if isinstance(row.get("usage"), Mapping)]

    def sum_known(field: str) -> int | None:
        values = [report.get(field) for report in reports]
        if not rows or len(values) != len(rows) or any(
            not isinstance(value, int) or isinstance(value, bool) or value < 0 for value in values
        ):
            return None
        return sum(values)

    price_versions = {
        str(report.get("price_version") or "").strip()
        for report in reports
        if str(report.get("price_version") or "").strip()
    }
    cost: str | None = None
    price_version: str | None = None
    if len(reports) == len(rows) and rows and len(price_versions) == 1:
        amounts: list[Decimal] = []
        for report in reports:
            raw_cost = report.get("cost")
            try:
                amount = Decimal(str(raw_cost))
                if not amount.is_finite() or amount < 0:
                    raise InvalidOperation
                amounts.append(amount)
            except (InvalidOperation, TypeError, ValueError):
                amounts = []
                break
        if len(amounts) == len(rows):
            cost = format(sum(amounts, Decimal("0")).normalize(), "f")
            price_version = next(iter(price_versions))

    reported_attempts = len(reports)
    if not rows or reported_attempts == 0 or reported_attempts < len(rows) or any(
        str(row.get("status") or "") == "outcome_unknown" for row in rows
    ):
        state = "unknown"
    elif any(str(row.get("status") or "") != "succeeded" for row in rows):
        state = "partial"
    elif any(sum_known(field) is None for field in ("input_tokens", "output_tokens", "total_tokens")):
        state = "partial"
    else:
        state = "complete"
    return {
        "state": state,
        "attempts": len(rows),
        "reported_attempts": reported_attempts,
        "requests": sum_known("requests"),
        "tool_calls": sum_known("tool_calls"),
        "input_tokens": sum_known("input_tokens"),
        "cache_read_tokens": sum_known("cache_read_tokens"),
        "output_tokens": sum_known("output_tokens"),
        "total_tokens": sum_known("total_tokens"),
        "cost": cost,
        "price_version": price_version,
    }


class AgentAttemptStoreMixin:
    """Coordinate worker lifecycle using the journal's connection and project."""

    @staticmethod
    def _attempt_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        item = dict(row)
        defaults = {
            "base_history_json": [],
            "result_history_json": [],
            "deferred_results_json": {},
            "config_json": {},
            "decision_json": None,
            "preview_json": {},
            "args_json": {},
        }
        for key, default in defaults.items():
            if key in item:
                item[key.removesuffix("_json")] = _json(item.pop(key), default)
        if "usage_json" in item:
            item["usage"] = _json(item.pop("usage_json"), None)
        return item

    def _get_attempt_connection(
        self, connection: sqlite3.Connection, attempt_id: str
    ) -> sqlite3.Row | None:
        return connection.execute(
            "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
            (attempt_id, self.project_id),
        ).fetchone()

    def get_attempt(self, attempt_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = self._get_attempt_connection(connection, attempt_id)
        return self._attempt_row(row)

    def list_attempts(
        self,
        turn_id: str | None = None,
        *,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        where = ["project_id = ?"]
        values: list[Any] = [self.project_id]
        if turn_id is not None:
            where.append("turn_id = ?")
            values.append(turn_id)
        if status is not None:
            where.append("status = ?")
            values.append(status)
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM agent_v2_attempts WHERE {' AND '.join(where)} ORDER BY created_at, id",
                values,
            ).fetchall()
        return [self._attempt_row(row) for row in rows if row is not None]

    @staticmethod
    def _can_regenerate_connection(
        connection: sqlite3.Connection,
        project_id: str,
        turn: sqlite3.Row | Mapping[str, Any],
    ) -> bool:
        """Allow same-turn regeneration only when it cannot repeat durable work."""

        turn_id = str(turn["id"])
        session_id = str(turn["session_id"])
        if str(turn["status"]) != "succeeded":
            return False
        context_value = turn["context_json"] if "context_json" in turn.keys() else turn.get("context", {})
        context = _json(context_value, {}) if not isinstance(context_value, Mapping) else context_value
        if (
            not isinstance(context, Mapping)
            or str(context.get("workflow") or "").strip()
            or any(context.get(key) for key in ("task_id", "batch_id", "item_id"))
            or bool(context.get("recovery_artifact_spec"))
        ):
            return False
        current_attempt_id = str(turn["current_attempt_id"] or "")
        if not current_attempt_id:
            return False
        current_attempt = connection.execute(
            "SELECT 1 FROM agent_v2_attempts WHERE id = ? AND turn_id = ? "
            "AND session_id = ? AND project_id = ? AND status = 'succeeded'",
            (current_attempt_id, turn_id, session_id, project_id),
        ).fetchone()
        if current_attempt is None:
            return False
        later = connection.execute(
            """SELECT 1 FROM agent_v2_turns
            WHERE session_id = ? AND project_id = ?
              AND (created_at > ? OR (created_at = ? AND id > ?))
            LIMIT 1""",
            (session_id, project_id, turn["created_at"], turn["created_at"], turn_id),
        ).fetchone()
        if later is not None:
            return False
        checks = (
            (
                "SELECT 1 FROM agent_v2_events WHERE project_id = ? AND session_id = ? AND turn_id = "
                "? AND type IN ('tool_requested', 'tool_finished', 'approval_required', 'user_question_required') LIMIT 1",
                (project_id, session_id, turn_id),
            ),
            ("SELECT 1 FROM agent_v2_operations WHERE project_id = ? AND turn_id = ? LIMIT 1", (project_id, turn_id)),
            (
                "SELECT 1 FROM agent_v2_interactions WHERE project_id = ? AND session_id = ? AND turn_id = ? LIMIT 1",
                (project_id, session_id, turn_id),
            ),
            ("SELECT 1 FROM agent_v2_artifacts WHERE project_id = ? AND turn_id = ? LIMIT 1", (project_id, turn_id)),
        )
        if any(connection.execute(sql, values).fetchone() is not None for sql, values in checks):
            return False
        return True

    def can_regenerate_turn(self, turn_id: str) -> bool:
        with self._lock, self._connect() as connection:
            turn = self._get_turn_connection(connection, turn_id)
            return turn is not None and self._can_regenerate_connection(connection, self.project_id, turn)

    def aggregate_usage_for_turn(self, turn_id: str) -> dict[str, Any]:
        """Return an attempt-deduplicated usage projection for one project turn."""
        return _aggregate_attempt_usage(self.list_attempts(turn_id))

    @staticmethod
    def _lease_expiry(seconds: float) -> str:
        return (datetime.now(timezone.utc) + timedelta(seconds=max(1.0, seconds))).isoformat(timespec="microseconds")

    def claim_attempt(
        self,
        attempt_id: str,
        *,
        worker_id: str,
        lease_seconds: float = 60.0,
    ) -> dict[str, Any] | None:
        """Claim one queued attempt with a durable lease and FIFO guard."""

        now = self._store_now()
        token = uuid.uuid4().hex
        expiry = self._lease_expiry(lease_seconds)
        with execution_admission_lock(self.story_store.state_dir), self._lock, self._connect() as connection, self.story_store._connect() as story_connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = self._get_attempt_connection(connection, attempt_id)
            if attempt is None or str(attempt["status"]) != "queued":
                return None
            if not has_execution_slot(
                connection,
                project_id=self.project_id,
                session_id=str(attempt["session_id"]),
                agent_connection=connection,
                story_connection=story_connection,
            ):
                return None
            current_turn = connection.execute(
                "SELECT created_at FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (attempt["turn_id"], self.project_id),
            ).fetchone()
            turn_created_at = str(current_turn["created_at"] if current_turn else attempt["created_at"])
            prior = connection.execute(
                """
                SELECT 1 FROM agent_v2_turns prior
                WHERE prior.session_id = ? AND prior.project_id = ?
                  AND (prior.created_at < ? OR (prior.created_at = ? AND prior.id < ?))
                  AND prior.status IN ('queued', 'running', 'waiting_user')
                LIMIT 1
                """,
                (attempt["session_id"], self.project_id, turn_created_at, turn_created_at, attempt["turn_id"]),
            ).fetchone()
            if prior is not None:
                return None
            cursor = connection.execute(
                """
                UPDATE agent_v2_attempts
                SET status = 'running', worker_id = ?, lease_token = ?, lease_expires_at = ?,
                    started_at = COALESCE(started_at, ?), version = version + 1
                WHERE id = ? AND project_id = ? AND status = 'queued'
                """,
                (worker_id, token, expiry, now, attempt_id, self.project_id),
            )
            if cursor.rowcount != 1:
                return None
            turn_cursor = connection.execute(
                """
                UPDATE agent_v2_turns
                SET status = 'running', current_attempt_id = ?, attempt_count = ?,
                    error_code = NULL, error_message = NULL, version = version + 1, updated_at = ?
                WHERE id = ? AND project_id = ? AND status IN ('queued', 'waiting_user')
                """,
                (attempt_id, attempt["attempt_no"], now, attempt["turn_id"], self.project_id),
            )
            if turn_cursor.rowcount != 1:
                raise AgentConflict("agent turn is no longer claimable")
            row = self._get_attempt_connection(connection, attempt_id)
        return self._attempt_row(row)

    def heartbeat_attempt(
        self,
        attempt_id: str,
        *,
        worker_id: str,
        lease_token: str,
        lease_seconds: float = 60.0,
    ) -> bool:
        now = self._store_now()
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_v2_attempts
                SET lease_expires_at = ?, version = version + 1
                WHERE id = ? AND project_id = ? AND status = 'running'
                  AND worker_id = ? AND lease_token = ? AND lease_expires_at > ?
                """,
                (
                    self._lease_expiry(lease_seconds), attempt_id, self.project_id,
                    worker_id, lease_token, now,
                ),
            )
        return cursor.rowcount == 1

    def is_attempt_lease_valid(self, attempt_id: str, *, worker_id: str, lease_token: str) -> bool:
        with self._lock, self._connect() as connection:
            return self._lease_matches(
                connection,
                attempt_id,
                worker_id=worker_id,
                lease_token=lease_token,
            ) is not None

    def _lease_matches(
        self,
        connection: sqlite3.Connection,
        attempt_id: str,
        *,
        worker_id: str | None,
        lease_token: str | None,
    ) -> sqlite3.Row | None:
        row = self._get_attempt_connection(connection, attempt_id)
        if row is None:
            return None
        # Historical successful rows can retain a worker token. A token is
        # authority only while running. Unleased terminalization still admits
        # queued and waiting rows, subject to its own state/version checks.
        if lease_token is not None and row["status"] != "running":
            return None
        if worker_id is not None and row["worker_id"] != worker_id:
            return None
        if lease_token is not None and row["lease_token"] != lease_token:
            return None
        if row["status"] == "running":
            lease_expires_at = row["lease_expires_at"]
            if not lease_expires_at or lease_expires_at <= self._store_now():
                return None
        return row

    def save_attempt_history(
        self,
        attempt_id: str,
        *,
        result_history: list[Any] | None = None,
        deferred_results: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = self._store_now()
        changes: list[str] = []
        values: list[Any] = []
        serialized_history: str | None = None
        if result_history is not None:
            serialized_history = json.dumps(result_history, ensure_ascii=False, separators=(",", ":"))
            changes.append("result_history_json = ?")
            values.append(serialized_history)
        if deferred_results is not None:
            serialized = json.dumps(dict(deferred_results), ensure_ascii=False, separators=(",", ":"))
            if len(serialized) > 40_000:
                raise ValueError("deferred results exceed the storage limit")
            changes.append("deferred_results_json = ?")
            values.append(serialized)
        if not changes:
            row = self.get_attempt(attempt_id)
            if row is None:
                raise KeyError("agent attempt not found")
            return row
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = self._get_attempt_connection(connection, attempt_id)
            if attempt is None:
                raise KeyError("agent attempt not found")
            if serialized_history is not None:
                existing_history_json = str(attempt["result_history_json"] or "[]")
                snapshot_id = str(attempt["transcript_snapshot_id"] or "")
                if serialized_history != existing_history_json or not snapshot_id:
                    snapshot_id = self._snapshot_attempt_history_connection(
                        connection, attempt, result_history or [], created_at=now
                    )
                changes.append("transcript_snapshot_id = ?")
                values.append(snapshot_id)
            row = connection.execute(
                f"UPDATE agent_v2_attempts SET {', '.join(changes)}, version = version + 1 "
                "WHERE id = ? AND project_id = ? RETURNING *",
                (*values, attempt_id, self.project_id),
            ).fetchone()
            if row is None:
                raise KeyError("agent attempt not found")
        return self._attempt_row(row) or {}

    def drop_queued_turn(self, turn_id: str) -> None:
        """删掉一个还没被领取的 turn/attempt（计划步骤建了产品回合却抢不到执行槽时的清理）。"""

        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT status FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
            if row is None or str(row["status"]) != "queued":
                connection.rollback()
                return
            connection.execute(
                "DELETE FROM agent_v2_attempts WHERE turn_id = ? AND project_id = ?",
                (turn_id, self.project_id),
            )
            connection.execute(
                "DELETE FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            )

    def close_planstep_turn(
        self,
        turn_id: str,
        *,
        status: str,
        text: str = "",
        error_code: str = "",
        error_message: str = "",
    ) -> dict[str, Any] | None:
        """关闭计划步骤的产品回合（planstep 投影）。

        这条回合只用于审批/checkpoint，不参与普通轮次调度；它的终态由计划驱动在
        `_finish_step` 之后写，不依赖 attempt lease。
        """

        if status not in {"succeeded", "failed", "cancelled"}:
            raise ValueError("planstep turn status must be succeeded/failed/cancelled")
        now = self._store_now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = self._get_turn_connection(connection, turn_id)
            if row is None:
                connection.rollback()
                return None
            context = _json(row["context_json"], {}) if "context_json" in row.keys() else {}
            if not isinstance(context, Mapping) or str(context.get("kind") or "") != "planstep":
                connection.rollback()
                return None
            connection.execute(
                "UPDATE agent_v2_turns SET status = ?, pending_json = '', error_code = ?, "
                "error_message = ?, version = version + 1, updated_at = ? WHERE id = ? AND project_id = ?",
                (
                    status,
                    None if status == "succeeded" else str(error_code or ""),
                    None if status == "succeeded" else str(error_message or ""),
                    now,
                    turn_id,
                    self.project_id,
                ),
            )
            attempt_id = str(row["current_attempt_id"] or "")
            if attempt_id:
                connection.execute(
                    "UPDATE agent_v2_attempts SET status = ?, error_code = ?, error_message = ?, "
                    "lease_token = NULL, lease_expires_at = NULL, completed_at = ? "
                    "WHERE id = ? AND project_id = ?",
                    (
                        status,
                        None if status == "succeeded" else str(error_code or ""),
                        None if status == "succeeded" else str(error_message or ""),
                        now,
                        attempt_id,
                        self.project_id,
                    ),
                )
            updated = self._get_turn_connection(connection, turn_id)
        return self._turn_row(updated) if updated is not None else None

    def cancel_attempt(self, attempt_id: str, *, reason: str = "已取消") -> dict[str, Any]:
        """Apply a durable cancel to queued/waiting work or request it for running work."""

        now = self._store_now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = self._get_attempt_connection(connection, attempt_id)
            if attempt is None:
                raise KeyError("agent attempt not found")
            status = str(attempt["status"])
            if status == "running":
                if int(attempt["cancel_requested"] or 0):
                    row = self._get_turn_connection(connection, attempt["turn_id"])
                    return {
                        "turn": self._turn_row(row),
                        "attempt": self._attempt_row(attempt),
                        "event": None,
                        "requested": True,
                    }
                cursor = connection.execute(
                    "UPDATE agent_v2_attempts SET cancel_requested = 1, version = version + 1 WHERE id = ? AND project_id = ? AND status = 'running' AND cancel_requested = 0",
                    (attempt_id, self.project_id),
                )
                if cursor.rowcount != 1:
                    raise AgentConflict("agent attempt changed before cancellation")
                event = self._append_event_connection(
                    connection,
                    str(attempt["session_id"]),
                    turn_id=str(attempt["turn_id"]),
                    run_id=str(attempt["run_id"]),
                    attempt_id=attempt_id,
                    event_type="run_cancel_requested",
                    status="running",
                    payload={},
                    created_at=now,
                )
                row = self._get_turn_connection(connection, attempt["turn_id"])
                return {
                    "turn": self._turn_row(row),
                    "attempt": self._attempt_row(self._get_attempt_connection(connection, attempt_id)),
                    "event": self._event_row(event),
                    "requested": True,
                }
            if status in HANDED_OFF_ATTEMPT_STATUSES:
                # 批准已经把这一笔交接给下一个 attempt 了：取消它不是冲突，也不是第二次决定，
                # 而是什么都不做。真正的取消对象是那个 resume attempt。
                row = self._get_turn_connection(connection, attempt["turn_id"])
                return {
                    "turn": self._turn_row(row),
                    "attempt": self._attempt_row(attempt),
                    "event": None,
                    "requested": False,
                }
            if status in ATTEMPT_TERMINAL_STATUSES:
                row = self._get_turn_connection(connection, attempt["turn_id"])
                return {"turn": self._turn_row(row), "attempt": self._attempt_row(attempt), "event": None}
            if status not in {"queued", "waiting_user"}:
                raise AgentConflict("agent attempt cannot be canceled from its current state")
            assert_attempt_transition(status, "canceled")
            cursor = connection.execute(
                "UPDATE agent_v2_attempts SET status = 'canceled', cancel_requested = 1, error_code = 'canceled', error_message = ?, completed_at = ?, lease_token = NULL, lease_expires_at = NULL, version = version + 1 WHERE id = ? AND project_id = ? AND status IN ('queued', 'waiting_user')",
                (reason, now, attempt_id, self.project_id),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("agent attempt changed before cancellation")
            self._cancel_pending_interactions_connection(connection, turn_id=attempt["turn_id"], now=now)
            turn_cursor = connection.execute(
                "UPDATE agent_v2_turns SET status = 'canceled', error_code = 'canceled', error_message = ?, pending_json = '', version = version + 1, updated_at = ? WHERE id = ? AND project_id = ? AND current_attempt_id = ? AND status IN ('queued', 'waiting_user')",
                (reason, now, attempt["turn_id"], self.project_id, attempt_id),
            )
            if turn_cursor.rowcount != 1:
                raise AgentConflict("agent turn changed before cancellation")
            event = self._append_event_connection(
                connection,
                str(attempt["session_id"]),
                turn_id=str(attempt["turn_id"]),
                run_id=str(attempt["run_id"]),
                attempt_id=attempt_id,
                event_type="run_canceled",
                status="canceled",
                payload={"message": reason},
                created_at=now,
            )
            row = self._get_turn_connection(connection, attempt["turn_id"])
            refreshed_attempt = self._get_attempt_connection(connection, attempt_id)
        return {
            "turn": self._turn_row(row),
            "attempt": self._attempt_row(refreshed_attempt),
            "event": self._event_row(event),
            "requested": False,
        }

    def is_cancel_requested(self, attempt_id: str, *, worker_id: str, lease_token: str) -> bool:
        with self._lock, self._connect() as connection:
            row = self._lease_matches(
                connection,
                attempt_id,
                worker_id=worker_id,
                lease_token=lease_token,
            )
        return bool(row is not None and int(row["cancel_requested"] or 0))

    def create_retry_attempt(
        self,
        turn_id: str,
        *,
        trigger: str = "retry",
        retry_config: Mapping[str, Any] | None = None,
        return_created: bool = False,
    ) -> dict[str, Any]:
        """Create a retry or guarded regeneration, optionally reporting idempotent reuse."""

        now = self._store_now()
        with execution_admission_lock(self.story_store.state_dir), self._lock, self._connect() as connection, self.story_store._connect() as story_connection:
            connection.execute("BEGIN IMMEDIATE")
            turn = self._get_turn_connection(connection, turn_id)
            if turn is None:
                raise KeyError("agent turn not found")
            session = connection.execute(
                "SELECT authorization_mode FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (turn["session_id"], self.project_id),
            ).fetchone()
            later = connection.execute(
                "SELECT 1 FROM agent_v2_turns WHERE session_id = ? AND project_id = ? AND (created_at > ? OR (created_at = ? AND id > ?)) LIMIT 1",
                (turn["session_id"], self.project_id, turn["created_at"], turn["created_at"], turn_id),
            ).fetchone()
            if later is not None:
                raise AgentConflict("only the latest turn in a session can be retried")
            existing = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE turn_id = ? AND project_id = ? AND status = 'queued' LIMIT 1",
                (turn_id, self.project_id),
            ).fetchone()
            if existing is not None:
                if str(existing["trigger"]) in {"retry", "retry_continue", "approval_resume", "regenerate"}:
                    attempt = self._attempt_row(existing) or {}
                    if return_created:
                        attempt["_created"] = False
                    return attempt
                connection.execute(
                    "UPDATE agent_v2_attempts SET status = 'canceled', completed_at = ?, error_code = 'canceled', error_message = '已取消', version = version + 1 WHERE id = ? AND status = 'queued'",
                    (now, existing["id"]),
                )
            if str(trigger) == "regenerate":
                if not self._can_regenerate_connection(connection, self.project_id, turn):
                    raise AgentConflict(
                        "regenerate_not_safe: only the latest plain successful answer without tools, "
                        "artifacts, or task bindings can be regenerated"
                    )
            elif str(turn["status"]) not in {"failed", "canceled", "expired", "outcome_unknown"}:
                raise AgentConflict("only terminal Agent turns can be retried")
            last = connection.execute(
                "SELECT COALESCE(MAX(attempt_no), 0) AS attempt_no FROM agent_v2_attempts WHERE turn_id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
            attempt_no = int(last["attempt_no"] if last else 0) + 1
            attempt_id = self._id("agent_attempt")
            run_id = self._id("agent_run")
            previous_attempt = connection.execute(
                "SELECT id, config_json, base_history_json, result_history_json FROM agent_v2_attempts WHERE turn_id = ? AND project_id = ? ORDER BY attempt_no DESC LIMIT 1",
                (turn_id, self.project_id),
            ).fetchone()
            config = _json(previous_attempt["config_json"] if previous_attempt else "{}", {})
            # 作者显式重试是「按现在的配置再跑一次」，不是「拿那份已经退休的配置重放」。
            # 服务层在这里递进当前配置：不递的话，队列闸
            # `ai._refuse_if_provider_config_drifted` 会用「Agent provider configuration
            # changed; please retry」把每一次重试都拒掉 —— 一条重试永远满足不了的指令。
            config.update(dict(retry_config or {}))
            # A retry is a new execution attempt.  The history snapshot stays the
            # one this turn was built on, but the authorization grant is taken
            # from the current session so a user who switched to ``full`` can
            # retry a failed turn without inheriting stale ``ask`` behavior.
            if session is not None:
                config["authorization_mode"] = normalize_authorization_mode(session["authorization_mode"])
            if str(trigger) == "regenerate" and previous_attempt is not None:
                # Re-run the same prompt against the transcript that preceded the
                # original request. The completed assistant answer must not enter
                # its own regeneration context.
                base_history_value = _json(previous_attempt["base_history_json"], [])
            elif str(trigger) == "retry_continue" and previous_attempt is not None:
                base_history_value = _json(previous_attempt["result_history_json"], [])
                if not base_history_value:
                    base_history_value = _json(turn["message_history_json"], [])
                # A provider ERROR/ABORTED assistant frame is a failed request,
                # not an instruction to replay. Keep the preceding user/tool
                # transcript so the next provider call continues after the
                # durable results without resubmitting the original request.
                if base_history_value:
                    tail = base_history_value[-1]
                    if (
                        isinstance(tail, Mapping)
                        and str(tail.get("role") or "") == "assistant"
                        and str(tail.get("stop_reason") or "").lower() in {"error", "aborted"}
                    ):
                        base_history_value = base_history_value[:-1]
            else:
                base_history_value = _json(turn["message_history_json"], [])
            # 作者从没回答过的那一笔（卡过期或被取消、且没落下决定），不许以「已回答」的形状
            # 进入重试那一跑 —— 占位是挂起时写给续跑当锚点的，作者不回答了它就是假记录。
            unanswered_rows = connection.execute(
                "SELECT tool_call_id FROM agent_v2_interactions"
                " WHERE turn_id = ? AND project_id = ? AND status IN ('expired', 'canceled')"
                " AND (decision_json IS NULL OR decision_json = '' OR decision_json = '{}' OR decision_json = 'null')",
                (turn_id, self.project_id),
            ).fetchall()
            base_history_value = _mark_unanswered_tool_results(
                base_history_value, {str(row["tool_call_id"]) for row in unanswered_rows}
            )
            base_history_json = json.dumps(
                base_history_value, ensure_ascii=False, separators=(",", ":")
            )
            source_kind = (
                "attempt_base"
                if str(trigger) == "regenerate"
                else "attempt_result"
                if str(trigger) == "retry_continue"
                else "turn_history"
            )
            ensure_payload_within_limit(
                {
                    "prompt": str(turn["prompt"] or ""),
                    "context": _json(turn["context_json"], {}),
                    "config": config,
                    # The retry attempt persists the complete source history in
                    # base_history_json. Queue admission carries only its stable
                    # lineage and digest; transcript bytes are not queue control
                    # payload and must not hit the unrelated 512 KiB guard.
                    "base_history_ref": {
                        "project_id": self.project_id,
                        "session_id": str(turn["session_id"]),
                        "turn_id": str(turn_id),
                        "source_attempt_id": (
                            str(previous_attempt["id"]) if previous_attempt is not None else None
                        ),
                        "source_kind": source_kind,
                        "messages_sha256": hashlib.sha256(
                            base_history_json.encode("utf-8")
                        ).hexdigest(),
                        "message_count": len(base_history_value),
                    },
                }
            )
            self._ensure_recovery_work_capacity_connection(connection, additional_turns=1)
            ensure_queue_capacity(
                connection,
                project_id=self.project_id,
                session_id=str(turn["session_id"]),
                agent_connection=connection,
                story_connection=story_connection,
            )
            deferred_results: dict[str, Any] = {}
            latest_interaction = connection.execute(
                "SELECT attempt_id FROM agent_v2_interactions WHERE turn_id = ? AND project_id = ? AND status = 'resolved' ORDER BY created_at DESC, id DESC LIMIT 1",
                (turn_id, self.project_id),
            ).fetchone()
            source_attempt_id = str(latest_interaction["attempt_id"] if latest_interaction else "")
            source_histories = (
                [
                    _json(previous_attempt["result_history_json"], []),
                    _json(previous_attempt["base_history_json"], []),
                ]
                if previous_attempt
                else []
            )
            if source_attempt_id and any(history == base_history_value for history in source_histories):
                decision_rows = connection.execute(
                    "SELECT tool_call_id, decision_json FROM agent_v2_interactions WHERE turn_id = ? AND project_id = ? AND attempt_id = ? AND status = 'resolved' ORDER BY created_at, id",
                    (turn_id, self.project_id, source_attempt_id),
                ).fetchall()
                deferred_results = {
                    str(item["tool_call_id"]): _json(item["decision_json"], {})
                    for item in decision_rows
                }
            # `_schedule_turn` 从回合行读 provider/model/reasoning 三件再传给运行时，
            # 所以换配置的重试必须把这三列一起抬到当前值 —— 只改 attempt 的 config 会
            # 留下「设置按新、运行参数按旧」的分裂。
            connection.execute(
                "UPDATE agent_v2_turns SET status = 'queued', assistant_text = '', pending_json = '', error_code = NULL, error_message = NULL, provider = ?, model = ?, reasoning_effort = ?, current_attempt_id = ?, attempt_count = ?, version = version + 1, updated_at = ? WHERE id = ? AND project_id = ? AND version = ?",
                (
                    str(config.get("provider") or turn["provider"] or ""),
                    str(config.get("model") or turn["model"] or ""),
                    str(config.get("reasoning_effort") or turn["reasoning_effort"] or "none"),
                    attempt_id,
                    attempt_no,
                    now,
                    turn_id,
                    self.project_id,
                    turn["version"],
                ),
            )
            connection.execute(
                "INSERT INTO agent_v2_attempts "
                "(id, project_id, session_id, turn_id, run_id, attempt_no, trigger, retry_of_attempt_id, "
                "status, base_history_json, deferred_results_json, config_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?)",
                (
                    attempt_id,
                    self.project_id,
                    turn["session_id"],
                    turn_id,
                    run_id,
                    attempt_no,
                    trigger,
                    str(previous_attempt["id"]) if previous_attempt is not None else None,
                    base_history_json,
                    json.dumps(deferred_results, ensure_ascii=False, separators=(",", ":")),
                    json.dumps(config, ensure_ascii=False, separators=(",", ":")),
                    now,
                ),
            )
            row = self._get_attempt_connection(connection, attempt_id)
        attempt = self._attempt_row(row) or {}
        if return_created:
            attempt["_created"] = True
        return attempt

    def list_queued_attempts(self, *, session_id: str | None = None) -> list[dict[str, Any]]:
        clauses = [
            "project_id = ?",
            "status = 'queued'",
            # planstep 是计划步骤的产品投影：它的恢复由计划驱动持有，普通 Agent
            # 排程/admission 不能领它，否则同一个步骤会出现第二条执行者。
            "turn_id NOT IN (SELECT id FROM agent_v2_turns WHERE project_id = ? "
            "AND json_extract(context_json, '$.kind') = 'planstep')",
        ]
        values: list[Any] = [self.project_id, self.project_id]
        if session_id is not None:
            clauses.append("session_id = ?")
            values.append(session_id)
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM agent_v2_attempts WHERE {' AND '.join(clauses)} ORDER BY created_at, id",
                values,
            ).fetchall()
        return [self._attempt_row(row) for row in rows if row is not None]
