"""Durable submission preparation, FIFO ordering and lease ownership for AgentStore."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from .agent_store_util import AgentConflict
from .execution_admission import (
    ensure_payload_within_limit,
    ensure_preparation_capacity,
    execution_admission_lock,
)


_ACTIVE_PHASES = frozenset({"waiting_predecessor", "preparing", "compacting"})
_RETRYABLE_PHASES = frozenset({"failed", "canceled", "outcome_unknown"})


def _lease_duration(seconds: int) -> timedelta:
    return timedelta(seconds=max(30, min(int(seconds), 900)))


def _timestamp(value: datetime) -> str:
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _lease_window(duration: timedelta) -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    return _timestamp(now), _timestamp(now + duration)


def _snapshot_json(data: Mapping[str, Any]) -> str:
    return json.dumps(dict(data), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class AgentSubmissionStoreMixin:
    """Use the caller's connection when accepting a prepared turn into the queue."""

    def _submission_by_request_connection(
        self, connection: sqlite3.Connection, session_id: str, request_id: str
    ) -> sqlite3.Row | None:
        return connection.execute(
            """SELECT * FROM agent_v2_submissions
            WHERE project_id = ? AND session_id = ? AND request_id = ?""",
            (self.project_id, str(session_id), str(request_id)),
        ).fetchone()

    def _submission_by_id_connection(
        self, connection: sqlite3.Connection, submission_id: str
    ) -> sqlite3.Row | None:
        return connection.execute(
            "SELECT * FROM agent_v2_submissions WHERE project_id = ? AND submission_id = ?",
            (self.project_id, str(submission_id)),
        ).fetchone()

    def _validate_submission_lease_connection(
        self, connection: sqlite3.Connection, *, session_id: str, request_id: str,
        submission_id: str, lease_token: str | None, now: str,
    ) -> None:
        row = connection.execute(
            """SELECT request_id, status, lease_token, lease_expires_at FROM agent_v2_submissions
            WHERE project_id = ? AND session_id = ? AND submission_id = ?""",
            (self.project_id, session_id, str(submission_id)),
        ).fetchone()
        if (
            row is None
            or str(row["request_id"]) != str(request_id)
            or str(row["status"]) not in _ACTIVE_PHASES
            or not lease_token
            or str(row["lease_token"]) != str(lease_token)
            or str(row["lease_expires_at"] or "") <= now
        ):
            raise AgentConflict("submission lease is no longer active")

    def _mark_submission_queued_connection(
        self, connection: sqlite3.Connection, *, session_id: str, submission_id: str,
        lease_token: str | None, turn_id: str, now: str,
    ) -> None:
        cursor = connection.execute(
            """UPDATE agent_v2_submissions SET status = 'queued', turn_id = ?,
                worker_id = '', lease_token = '', lease_expires_at = '',
                error_code = '', error_message = '', updated_at = ?
            WHERE project_id = ? AND session_id = ? AND submission_id = ?
              AND lease_token = ? AND status IN ('preparing', 'compacting', 'waiting_predecessor')""",
            (turn_id, now, self.project_id, session_id, str(submission_id), str(lease_token)),
        )
        if cursor.rowcount != 1:
            raise AgentConflict("submission changed before the turn was queued")

    @staticmethod
    def _submission_public(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
        value = dict(row)
        return {
            "submission_id": str(value.get("submission_id") or ""),
            "session_id": str(value.get("session_id") or ""),
            "request_id": str(value.get("request_id") or ""),
            "status": str(value.get("status") or ""),
            "turn_id": str(value.get("turn_id") or "") or None,
            "preparation_attempt": int(value.get("preparation_attempt") or 1),
            "error_code": str(value.get("error_code") or ""),
            "error_message": str(value.get("error_message") or ""),
            "created_at": str(value.get("created_at") or ""),
            "updated_at": str(value.get("updated_at") or ""),
        }

    @classmethod
    def _submission_private(cls, row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
        value = dict(row)

        def object_field(name: str) -> dict[str, Any]:
            try:
                decoded = json.loads(str(value.get(name) or "{}"))
            except (TypeError, ValueError):
                return {}
            return dict(decoded) if isinstance(decoded, Mapping) else {}

        return {
            **cls._submission_public(value),
            "request_hash": str(value.get("request_hash") or ""),
            "worker_id": str(value.get("worker_id") or ""),
            "lease_token": str(value.get("lease_token") or ""),
            "lease_expires_at": str(value.get("lease_expires_at") or ""),
            "request_payload": object_field("request_payload_json"),
            "scope_snapshot": object_field("scope_snapshot_json"),
            "policy_snapshot": object_field("policy_snapshot_json"),
        }

    def begin_submission(
        self,
        session_id: str,
        *,
        request_id: str,
        request_hash: str,
        worker_id: str,
        request_payload: Mapping[str, Any] | None = None,
        scope_snapshot: Mapping[str, Any] | None = None,
        policy_snapshot: Mapping[str, Any] | None = None,
        lease_seconds: int = 300,
    ) -> tuple[dict[str, Any], bool]:
        session_id = str(session_id or "").strip()
        request_id = str(request_id or "").strip()
        request_hash = str(request_hash or "").strip().lower()
        worker_id = str(worker_id or "").strip()
        if not session_id or not request_id or len(request_id) > 160:
            raise ValueError("session_id and request_id are required")
        if not re.fullmatch(r"[0-9a-f]{64}", request_hash):
            raise ValueError("request_hash must be a SHA-256 digest")
        if not worker_id or len(worker_id) > 200:
            raise ValueError("worker_id is required")
        request_payload = dict(request_payload or {})
        scope_snapshot = dict(scope_snapshot or {})
        policy_snapshot = dict(policy_snapshot or {})
        ensure_payload_within_limit(request_payload)
        request_payload_json = _snapshot_json(request_payload)
        scope_snapshot_json = _snapshot_json(scope_snapshot)
        policy_snapshot_json = _snapshot_json(policy_snapshot)
        duration = _lease_duration(lease_seconds)
        with (
            execution_admission_lock(self.story_store.state_dir),
            self._lock,
            self._connect() as connection,
            self.story_store._connect() as story_connection,
        ):
            connection.execute("BEGIN IMMEDIATE")
            session = connection.execute(
                "SELECT 1 FROM agent_v2_sessions WHERE project_id = ? AND id = ?",
                (self.project_id, session_id),
            ).fetchone()
            if session is None:
                raise KeyError("agent session not found")
            prior = self._submission_by_request_connection(connection, session_id, request_id)
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise AgentConflict("request_id was already used with a different payload")
                now = _timestamp(datetime.now(timezone.utc))
                prior_status = str(prior["status"])
                lease_expires_at = str(prior["lease_expires_at"] or "")
                if (
                    prior_status in _ACTIVE_PHASES
                    and lease_expires_at
                    and lease_expires_at <= now
                ):
                    connection.execute(
                        """UPDATE agent_v2_submissions SET status = 'outcome_unknown',
                            worker_id = '', lease_token = '', lease_expires_at = '',
                            error_code = 'preparation_lease_expired',
                            error_message = '准备租约已过期，结果需要确认后重试', updated_at = ?
                        WHERE project_id = ? AND submission_id = ? AND status IN
                          ('waiting_predecessor', 'preparing', 'compacting') AND turn_id IS NULL""",
                        (now, self.project_id, str(prior["submission_id"])),
                    )
                    prior = self._submission_by_id_connection(connection, prior["submission_id"])
                return self._submission_private(prior), False
            ensure_preparation_capacity(
                connection,
                story_connection,
                project_id=self.project_id,
                session_id=session_id,
            )
            now, expires_at = _lease_window(duration)
            submission_id = self._id("agent_submission")
            lease_token = uuid.uuid4().hex
            connection.execute(
                """INSERT INTO agent_v2_submissions(
                    submission_id, project_id, session_id, request_id, request_hash,
                    status, preparation_attempt, worker_id, lease_token, lease_expires_at,
                    request_payload_json, scope_snapshot_json, policy_snapshot_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'preparing', 1, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    submission_id, self.project_id, session_id, request_id, request_hash,
                    worker_id, lease_token, expires_at, request_payload_json,
                    scope_snapshot_json, policy_snapshot_json, now, now,
                ),
            )
            row = self._submission_by_id_connection(connection, submission_id)
        return self._submission_private(row), True

    def get_submission(self, session_id: str, request_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = self._submission_by_request_connection(connection, session_id, request_id)
        return self._submission_public(row) if row is not None else None

    def get_submission_private(self, session_id: str, request_id: str) -> dict[str, Any] | None:
        """Return an internal preparation record; never serialize this to HTTP."""

        with self._connect() as connection:
            row = self._submission_by_request_connection(connection, session_id, request_id)
        return self._submission_private(row) if row is not None else None

    def _blocking_submission_predecessor_connection(
        self, connection: sqlite3.Connection, *, session_id: str, request_id: str
    ) -> dict[str, Any] | None:
        current = connection.execute(
            """SELECT rowid FROM agent_v2_submissions
            WHERE project_id = ? AND session_id = ? AND request_id = ?""",
            (self.project_id, str(session_id), str(request_id)),
        ).fetchone()
        if current is None:
            return None
        row = connection.execute(
            """SELECT prior.submission_id, prior.request_id, prior.status,
                      prior.turn_id, turn.status AS turn_status
            FROM agent_v2_submissions AS prior
            LEFT JOIN agent_v2_turns AS turn
              ON turn.project_id = prior.project_id AND turn.id = prior.turn_id
            WHERE prior.project_id = ? AND prior.session_id = ? AND prior.rowid < ?
              AND (
                prior.status IN ('waiting_predecessor', 'preparing', 'compacting')
                OR (prior.status = 'queued' AND (
                    turn.id IS NULL OR turn.status NOT IN (
                        'succeeded', 'completed', 'failed', 'canceled', 'expired', 'outcome_unknown'
                    )
                ))
              )
            ORDER BY prior.rowid
            LIMIT 1""",
            (self.project_id, str(session_id), int(current["rowid"])),
        ).fetchone()
        if row is None:
            return None
        return {
            "submission_id": str(row["submission_id"]),
            "request_id": str(row["request_id"]),
            "status": str(row["status"]),
            "turn_id": str(row["turn_id"] or "") or None,
            "turn_status": str(row["turn_status"] or "") or None,
        }

    def get_blocking_submission_predecessor(
        self, session_id: str, request_id: str
    ) -> dict[str, Any] | None:
        """Return the oldest earlier submission whose preparation or turn is unresolved."""
        with self._lock, self._connect() as connection:
            return self._blocking_submission_predecessor_connection(
                connection, session_id=session_id, request_id=request_id
            )

    def get_submission_wait_state(self, session_id: str, request_id: str) -> dict[str, Any] | None:
        """Read a submission lease and its durable FIFO predecessor from one DB snapshot."""
        with self._lock, self._connect() as connection:
            # This loop can outlive the predecessor's worker without any HTTP
            # traffic. Preserve its unknown outcome and release the FIFO slot.
            self._recover_incomplete_submissions_connection(connection, self._store_now())
            row = self._submission_by_request_connection(connection, session_id, request_id)
            if row is None:
                return None
            predecessor = self._blocking_submission_predecessor_connection(
                connection, session_id=session_id, request_id=request_id
            )
        return {"submission": self._submission_private(row), "predecessor": predecessor}

    def update_submission_phase(
        self,
        submission_id: str,
        *,
        lease_token: str,
        status: str,
        scope_snapshot: Mapping[str, Any] | None = None,
        policy_snapshot: Mapping[str, Any] | None = None,
        lease_seconds: int = 300,
    ) -> dict[str, Any]:
        if status not in _ACTIVE_PHASES:
            raise ValueError("invalid active submission status")
        duration = _lease_duration(lease_seconds)
        now, expires_at = _lease_window(duration)
        assignments = ["status = ?", "lease_expires_at = ?", "updated_at = ?"]
        values: list[Any] = [status, expires_at, now]
        if scope_snapshot is not None:
            assignments.append("scope_snapshot_json = ?")
            values.append(_snapshot_json(scope_snapshot))
        if policy_snapshot is not None:
            assignments.append("policy_snapshot_json = ?")
            values.append(_snapshot_json(policy_snapshot))
        values.extend((self.project_id, str(submission_id), str(lease_token)))
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                f"""UPDATE agent_v2_submissions SET {', '.join(assignments)}
                WHERE project_id = ? AND submission_id = ? AND lease_token = ?
                  AND status IN ('waiting_predecessor', 'preparing', 'compacting') AND turn_id IS NULL
                  AND lease_expires_at > ?""",
                [*values, now],
            )
            row = self._submission_by_id_connection(connection, submission_id)
            if row is None:
                raise KeyError("Agent submission not found")
            if cursor.rowcount != 1:
                raise AgentConflict("submission lease is no longer active")
        return self._submission_public(row)

    def cancel_submission(self, session_id: str, request_id: str) -> dict[str, Any]:
        now = self._store_now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = self._submission_by_request_connection(connection, session_id, request_id)
            if row is None:
                raise KeyError("Agent submission not found")
            if str(row["status"]) in _ACTIVE_PHASES:
                connection.execute(
                    """UPDATE agent_v2_submissions SET status = 'canceled', worker_id = '',
                        lease_token = '', lease_expires_at = '', error_code = '', error_message = '',
                        updated_at = ? WHERE project_id = ? AND submission_id = ?
                          AND status IN ('waiting_predecessor', 'preparing', 'compacting')
                          AND turn_id IS NULL""",
                    (now, self.project_id, str(row["submission_id"])),
                )
                row = self._submission_by_id_connection(connection, row["submission_id"])
        return self._submission_public(row)

    def retry_submission(
        self,
        session_id: str,
        request_id: str,
        *,
        worker_id: str,
        lease_seconds: int = 300,
    ) -> tuple[dict[str, Any], bool]:
        worker_id = str(worker_id or "").strip()
        if not worker_id or len(worker_id) > 200:
            raise ValueError("worker_id is required")
        duration = _lease_duration(lease_seconds)
        with (
            execution_admission_lock(self.story_store.state_dir),
            self._lock,
            self._connect() as connection,
            self.story_store._connect() as story_connection,
        ):
            connection.execute("BEGIN IMMEDIATE")
            row = self._submission_by_request_connection(connection, session_id, request_id)
            if row is None:
                raise KeyError("Agent submission not found")
            status = str(row["status"])
            if status == "queued" or status in _ACTIVE_PHASES:
                return self._submission_private(row), False
            if status not in _RETRYABLE_PHASES or row["turn_id"] is not None:
                raise AgentConflict("submission is not eligible for preparation retry")
            ensure_preparation_capacity(
                connection,
                story_connection,
                project_id=self.project_id,
                session_id=str(session_id),
            )
            now, expires_at = _lease_window(duration)
            lease_token = uuid.uuid4().hex
            cursor = connection.execute(
                """UPDATE agent_v2_submissions SET status = 'preparing',
                    preparation_attempt = preparation_attempt + 1, worker_id = ?,
                    lease_token = ?, lease_expires_at = ?, error_code = '', error_message = '',
                    updated_at = ?
                WHERE project_id = ? AND submission_id = ? AND status IN ('failed', 'canceled', 'outcome_unknown')
                  AND turn_id IS NULL""",
                (worker_id, lease_token, expires_at, now, self.project_id, str(row["submission_id"])),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("submission changed before preparation retry")
            updated = self._submission_by_id_connection(connection, row["submission_id"])
        return self._submission_private(updated), True

    def recover_incomplete_submissions(self, *, now: str | None = None) -> int:
        with self._lock, self._connect() as connection:
            return self._recover_incomplete_submissions_connection(connection, now or self._store_now())

    def _recover_incomplete_submissions_connection(
        self, connection: sqlite3.Connection, timestamp: str
    ) -> int:
        # Keep normal polls read-only. Recheck the same predicate in the UPDATE
        # so a concurrent lease refresh, retry or enqueue always wins.
        expired = """project_id = ? AND status IN ('waiting_predecessor', 'preparing', 'compacting')
            AND turn_id IS NULL AND lease_expires_at != '' AND lease_expires_at <= ?"""
        if connection.execute(
            f"SELECT 1 FROM agent_v2_submissions WHERE {expired} LIMIT 1", (self.project_id, timestamp)
        ).fetchone() is None:
            return 0
        cursor = connection.execute(
            f"""UPDATE agent_v2_submissions SET status = 'outcome_unknown',
                worker_id = '', lease_token = '', lease_expires_at = '',
                error_code = 'preparation_lease_expired',
                error_message = '准备租约已过期，结果需要确认后重试', updated_at = ?
            WHERE {expired}""",
            (timestamp, self.project_id, timestamp),
        )
        return int(cursor.rowcount or 0)

    def finish_submission(
        self,
        submission_id: str,
        *,
        lease_token: str,
        status: str,
        error_code: str = "",
        error_message: str = "",
    ) -> dict[str, Any]:
        if status not in _RETRYABLE_PHASES:
            raise ValueError("invalid terminal submission status")
        now = self._store_now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """UPDATE agent_v2_submissions SET status = ?, worker_id = '', lease_token = '',
                    lease_expires_at = '', error_code = ?, error_message = ?, updated_at = ?
                WHERE project_id = ? AND submission_id = ? AND lease_token = ?
                  AND status IN ('waiting_predecessor', 'preparing', 'compacting') AND turn_id IS NULL
                  AND lease_expires_at > ?""",
                (
                    status, str(error_code)[:120], str(error_message)[:1000], now,
                    self.project_id, str(submission_id), str(lease_token), now,
                ),
            )
            row = self._submission_by_id_connection(connection, submission_id)
            if row is None:
                raise KeyError("Agent submission not found")
            if cursor.rowcount != 1 and str(row["status"]) != status:
                raise AgentConflict("submission lease is no longer active")
        return self._submission_public(row)
