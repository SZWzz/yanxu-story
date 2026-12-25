"""Task schema, summaries, decisions, batches, and pause/resume controls for AgentStore."""

from __future__ import annotations

from .agent_authorization import normalize_authorization_mode
from .agent_contracts import public_attempt
from .agent_store_schema import agent_schema_version
from .agent_store_schema import agent_task_tables
from .agent_store_schema import create_event_recovery_tables
from .agent_store_schema import create_task_batch_control_table
from .agent_store_schema import create_task_batch_tables
from .agent_store_schema import create_task_decision_indexes
from .agent_store_schema import create_task_session_indexes
from .agent_store_schema import create_task_summary_indexes
from .agent_store_schema import ensure_agent_identity_table
from .agent_store_schema import initialize_agent_schema
from .agent_store_schema import initialize_task_schema
from .agent_store_schema import preflight_task_schema
from .agent_store_util import _json
from .story_state import StoryStateStore
from typing import Any
from typing import Mapping
from typing import Sequence
import hashlib
import json
import sqlite3
import uuid
from . import agent_store as _store_host


class AgentTaskStoreMixin:
    """Task schema, summaries, decisions, batches, and pause/resume controls for AgentStore."""
    @staticmethod
    def _agent_task_tables(connection: sqlite3.Connection) -> set[str]:
        """Delegate to agent_store_schema.agent_task_tables."""
        return agent_task_tables(connection)

    @classmethod
    def _preflight_task_schema(cls, connection: sqlite3.Connection) -> int:
        """Delegate to agent_store_schema.preflight_task_schema."""
        return preflight_task_schema(connection)

    def _initialize(self) -> None:
        """Delegate to the schema module; the lock and connection stay here."""
        with self._lock, self._connect() as connection:
            ensure_agent_identity_table(connection)
            initialize_agent_schema(connection, self.project_id)

    @staticmethod
    def _create_event_recovery_tables(connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.create_event_recovery_tables."""
        create_event_recovery_tables(connection)

    @staticmethod
    def _create_task_session_indexes(connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.create_task_session_indexes."""
        create_task_session_indexes(connection)

    @staticmethod
    def _create_task_summary_indexes(connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.create_task_summary_indexes."""
        create_task_summary_indexes(connection)

    @staticmethod
    def _create_task_decision_indexes(connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.create_task_decision_indexes."""
        create_task_decision_indexes(connection)

    @staticmethod
    def _create_task_batch_tables(connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.create_task_batch_tables."""
        create_task_batch_tables(connection)

    @staticmethod
    def _create_task_batch_control_table(connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.create_task_batch_control_table."""
        create_task_batch_control_table(connection)

    @classmethod
    def _initialize_task_schema(cls, connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.initialize_task_schema."""
        initialize_task_schema(connection)

    @staticmethod
    def get_agent_schema_version(story_store: StoryStateStore) -> int:
        """Delegate to agent_store_schema."""
        return agent_schema_version(story_store)

    @staticmethod
    def _id(prefix: str) -> str:
        return f"{prefix}_{uuid.uuid4().hex}"

    @staticmethod
    def _task_item_public(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "item_id": str(row["item_id"]),
            "target_kind": str(row["target_kind"]),
            "target_id": str(row["target_id"]),
            "base_version": str(row["base_version"]),
            "label": str(row["label"] or ""),
            "ordinal": int(row["ordinal"]),
            "status": str(row["status"]),
            "version": int(row["version"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _task_session_public(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "link_id": str(row["link_id"]),
            "project_id": str(row["project_id"]),
            "task_id": str(row["task_id"]),
            "item_id": str(row["item_id"]) if row["item_id"] is not None else None,
            "session_id": str(row["session_id"]),
            "relation": str(row["relation"]),
            "created_at": str(row["created_at"]),
        }

    @staticmethod
    def _task_summary_public(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "summary_id": str(row["summary_id"]),
            "project_id": str(row["project_id"]),
            "task_id": str(row["task_id"]),
            "item_id": str(row["item_id"]) if row["item_id"] is not None else None,
            "revision": int(row["revision"]),
            "status": str(row["status"]),
            "content_text": str(row["content_text"]),
            "source_turn_id": str(row["source_turn_id"]) if row["source_turn_id"] else None,
            "source_artifact_id": str(row["source_artifact_id"]) if row["source_artifact_id"] else None,
            "source_version": str(row["source_version"]) if row["source_version"] is not None else None,
            "stale_reason": str(row["stale_reason"] or ""),
            "version": int(row["version"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _task_decision_public(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "decision_id": str(row["decision_id"]),
            "project_id": str(row["project_id"]),
            "task_id": str(row["task_id"]),
            "item_id": str(row["item_id"]) if row["item_id"] is not None else None,
            "revision": int(row["revision"]),
            "status": str(row["status"]),
            "content_text": str(row["content_text"]),
            "source_turn_id": str(row["source_turn_id"]) if row["source_turn_id"] else None,
            "source_artifact_id": str(row["source_artifact_id"]) if row["source_artifact_id"] else None,
            "source_version": str(row["source_version"]) if row["source_version"] is not None else None,
            "source_summary_id": str(row["source_summary_id"]) if row["source_summary_id"] else None,
            "accepted_at": str(row["accepted_at"]) if row["accepted_at"] else None,
            "stale_reason": str(row["stale_reason"] or ""),
            "version": int(row["version"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _task_request_hash(payload: Mapping[str, Any]) -> str:
        encoded = json.dumps(
            dict(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        if len(encoded) > _store_host.MAX_AGENT_TASK_SUMMARY_REQUEST_BYTES:
            raise _store_host.AgentPayloadTooLarge("task summary or decision payload exceeds the UTF-8 byte limit")
        return hashlib.sha256(encoded).hexdigest()

    def _task_source_version_connection(
        self,
        connection: sqlite3.Connection,
        *,
        task_id: str,
        item_id: str | None,
        source_turn_id: str | None = None,
        source_artifact_id: str | None = None,
    ) -> int | None:
        """Return a source version only when its session is linked to this task."""

        if source_turn_id and source_artifact_id:
            raise ValueError("a task summary can bind one source kind at a time")
        if not source_turn_id and not source_artifact_id:
            return None
        if source_turn_id:
            query = """SELECT turn.version
                FROM agent_v2_turns AS turn
                WHERE turn.project_id = ? AND turn.id = ? AND EXISTS (
                    SELECT 1 FROM agent_v2_task_sessions AS link
                    WHERE link.project_id = turn.project_id
                      AND link.task_id = ? AND link.session_id = turn.session_id"""
            params: list[Any] = [self.project_id, source_turn_id, task_id]
            if item_id is not None:
                query += " AND (link.item_id IS NULL OR link.item_id = ?)"
                params.append(item_id)
            query += ")"
            row = connection.execute(query, params).fetchone()
        else:
            query = """SELECT artifact.artifact_version
                FROM agent_v2_artifacts AS artifact
                WHERE artifact.project_id = ? AND artifact.artifact_id = ? AND EXISTS (
                    SELECT 1 FROM agent_v2_task_sessions AS link
                    WHERE link.project_id = artifact.project_id
                      AND link.task_id = ? AND link.session_id = artifact.session_id"""
            params = [self.project_id, source_artifact_id, task_id]
            if item_id is not None:
                query += " AND (link.item_id IS NULL OR link.item_id = ?)"
                params.append(item_id)
            query += ")"
            row = connection.execute(query, params).fetchone()
        if row is None:
            raise KeyError("task source not found")
        return int(row[0])

    def _mark_task_sources_stale_connection(
        self, connection: sqlite3.Connection, task_id: str
    ) -> None:
        now = _store_host._now()
        for table, id_column, active_statuses in (
            ("agent_v2_task_summaries", "summary_id", ("pending_review", "accepted")),
            ("agent_v2_task_decisions", "decision_id", ("proposed", "accepted")),
        ):
            placeholders = ",".join("?" for _ in active_statuses)
            rows = connection.execute(
                f"""SELECT * FROM {table}
                WHERE project_id = ? AND task_id = ? AND status IN ({placeholders})
                  AND (source_turn_id IS NOT NULL OR source_artifact_id IS NOT NULL)""",
                (self.project_id, task_id, *active_statuses),
            ).fetchall()
            for row in rows:
                stale_reason = ""
                try:
                    actual_version = self._task_source_version_connection(
                        connection,
                        task_id=task_id,
                        item_id=str(row["item_id"]) if row["item_id"] is not None else None,
                        source_turn_id=str(row["source_turn_id"]) if row["source_turn_id"] else None,
                        source_artifact_id=(
                            str(row["source_artifact_id"]) if row["source_artifact_id"] else None
                        ),
                    )
                except KeyError:
                    actual_version = None
                    stale_reason = "source_missing_or_unlinked"
                if not stale_reason and str(actual_version) != str(row["source_version"]):
                    stale_reason = "source_version_changed"
                if stale_reason:
                    connection.execute(
                        f"""UPDATE {table} SET status = 'stale', stale_reason = ?,
                            version = version + 1, updated_at = ?
                            WHERE project_id = ? AND {id_column} = ? AND version = ?""",
                        (stale_reason, now, self.project_id, row[id_column], row["version"]),
                    )

    @staticmethod
    def _normalize_task_summary_text(content_text: str) -> str:
        content = str(content_text or "")
        if not content.strip():
            raise ValueError("task summary or decision content is empty")
        if len(content) > _store_host.MAX_AGENT_TASK_SUMMARY_CHARS:
            raise ValueError("task summary or decision content exceeds 20000 characters")
        return content

    @staticmethod
    def _require_task_connection(connection: sqlite3.Connection, project_id: str, task_id: str) -> None:
        if connection.execute(
            "SELECT 1 FROM agent_v2_tasks WHERE project_id = ? AND task_id = ?",
            (project_id, task_id),
        ).fetchone() is None:
            raise KeyError("agent task not found")

    def list_task_summaries(self, task_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        bounded_limit = max(1, min(int(limit), 100))
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_task_connection(connection, self.project_id, str(task_id))
            self._mark_task_sources_stale_connection(connection, str(task_id))
            rows = connection.execute(
                """SELECT * FROM agent_v2_task_summaries
                WHERE project_id = ? AND task_id = ? ORDER BY revision DESC, summary_id DESC LIMIT ?""",
                (self.project_id, str(task_id), bounded_limit),
            ).fetchall()
            return [self._task_summary_public(row) for row in rows]

    def list_task_decisions(self, task_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        bounded_limit = max(1, min(int(limit), 100))
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_task_connection(connection, self.project_id, str(task_id))
            self._mark_task_sources_stale_connection(connection, str(task_id))
            rows = connection.execute(
                """SELECT * FROM agent_v2_task_decisions
                WHERE project_id = ? AND task_id = ? ORDER BY revision DESC, decision_id DESC LIMIT ?""",
                (self.project_id, str(task_id), bounded_limit),
            ).fetchall()
            return [self._task_decision_public(row) for row in rows]

    def create_task_summary(
        self,
        task_id: str,
        *,
        request_id: str,
        content_text: str,
        item_id: str | None = None,
        source_turn_id: str | None = None,
        source_artifact_id: str | None = None,
        source_version: int | None = None,
    ) -> tuple[dict[str, Any], bool]:
        task_id = str(task_id or "").strip()
        request_id = str(request_id or "").strip()
        content = self._normalize_task_summary_text(content_text)
        item_id = str(item_id or "").strip() or None
        source_turn_id = str(source_turn_id or "").strip() or None
        source_artifact_id = str(source_artifact_id or "").strip() or None
        if not task_id or not request_id or len(request_id) > 160:
            raise ValueError("task_id and request_id are required")
        if source_turn_id and source_artifact_id:
            raise ValueError("a task summary can bind one source kind at a time")
        if bool(source_turn_id or source_artifact_id) != (source_version is not None):
            raise ValueError("source_version is required exactly when a source is bound")
        payload = {
            "operation": "create_task_summary",
            "task_id": task_id,
            "item_id": item_id,
            "content_text": content,
            "source_turn_id": source_turn_id,
            "source_artifact_id": source_artifact_id,
            "source_version": source_version,
        }
        request_hash = self._task_request_hash(payload)
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            prior = connection.execute(
                "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND request_id = ?",
                (self.project_id, request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise _store_host.AgentConflict("summary request_id was already used with a different payload")
                self._mark_task_sources_stale_connection(connection, task_id)
                current = connection.execute(
                    "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND summary_id = ?",
                    (self.project_id, str(prior["summary_id"])),
                ).fetchone()
                if current is None:
                    raise _store_host.AgentConflict("idempotent task summary is incomplete")
                return self._task_summary_public(current), False

            self._require_task_connection(connection, self.project_id, task_id)
            if item_id is not None and connection.execute(
                """SELECT 1 FROM agent_v2_task_items
                WHERE project_id = ? AND task_id = ? AND item_id = ?""",
                (self.project_id, task_id, item_id),
            ).fetchone() is None:
                raise KeyError("task source not found")
            actual_source_version = self._task_source_version_connection(
                connection,
                task_id=task_id,
                item_id=item_id,
                source_turn_id=source_turn_id,
                source_artifact_id=source_artifact_id,
            )
            if actual_source_version != source_version:
                raise _store_host.AgentConflict("task summary source version changed")
            revision = int(
                connection.execute(
                    "SELECT COALESCE(MAX(revision), 0) + 1 FROM agent_v2_task_summaries "
                    "WHERE project_id = ? AND task_id = ?",
                    (self.project_id, task_id),
                ).fetchone()[0]
            )
            now = _store_host._now()
            summary_id = self._id("agent_task_summary")
            connection.execute(
                """INSERT INTO agent_v2_task_summaries(
                    summary_id, project_id, task_id, item_id, revision, status, content_text,
                    source_turn_id, source_artifact_id, source_version, request_id, request_hash,
                    stale_reason, version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'pending_review', ?, ?, ?, ?, ?, ?, '', 1, ?, ?)""",
                (
                    summary_id,
                    self.project_id,
                    task_id,
                    item_id,
                    revision,
                    content,
                    source_turn_id,
                    source_artifact_id,
                    str(actual_source_version) if actual_source_version is not None else None,
                    request_id,
                    request_hash,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND summary_id = ?",
                (self.project_id, summary_id),
            ).fetchone()
            if row is None:
                raise _store_host.AgentConflict("task summary was not persisted")
            return self._task_summary_public(row), True

    def _task_public(self, connection: sqlite3.Connection, task_id: str) -> dict[str, Any] | None:
        task = connection.execute(
            "SELECT * FROM agent_v2_tasks WHERE project_id = ? AND task_id = ?",
            (self.project_id, task_id),
        ).fetchone()
        if task is None:
            return None
        items = connection.execute(
            "SELECT * FROM agent_v2_task_items WHERE project_id = ? AND task_id = ? "
            "ORDER BY ordinal, item_id",
            (self.project_id, task_id),
        ).fetchall()
        sessions = connection.execute(
            """SELECT * FROM agent_v2_task_sessions
            WHERE project_id = ? AND task_id = ? ORDER BY created_at, link_id""",
            (self.project_id, task_id),
        ).fetchall()
        return {
            "task_id": str(task["task_id"]),
            "project_id": str(task["project_id"]),
            "request_id": str(task["request_id"]),
            "title": str(task["title"]),
            "status": str(task["status"]),
            "control_version": int(task["control_version"]),
            "items": [self._task_item_public(row) for row in items],
            "sessions": [self._task_session_public(row) for row in sessions],
            "created_at": str(task["created_at"]),
            "updated_at": str(task["updated_at"]),
        }

    def _task_batch_public(
        self, connection: sqlite3.Connection, batch_id: str
    ) -> dict[str, Any] | None:
        batch = connection.execute(
            "SELECT * FROM agent_v2_task_batches WHERE project_id = ? AND batch_id = ?",
            (self.project_id, str(batch_id)),
        ).fetchone()
        if batch is None:
            return None
        rows = connection.execute(
            """SELECT batch_item.*,
                      attempt.status AS attempt_status,
                      turn.status AS turn_status,
                      attempt.run_id AS current_run_id
            FROM agent_v2_task_batch_items AS batch_item
            LEFT JOIN agent_v2_attempts AS attempt
              ON attempt.project_id = batch_item.project_id AND attempt.id = batch_item.attempt_id
            LEFT JOIN agent_v2_turns AS turn
              ON turn.project_id = batch_item.project_id AND turn.id = batch_item.turn_id
            WHERE batch_item.project_id = ? AND batch_item.batch_id = ?
            ORDER BY batch_item.ordinal, batch_item.batch_item_id""",
            (self.project_id, str(batch_id)),
        ).fetchall()
        turn_ids = sorted({str(row["turn_id"]) for row in rows if row["turn_id"] is not None})
        attempts_by_turn: dict[str, list[dict[str, Any]]] = {turn_id: [] for turn_id in turn_ids}
        if turn_ids:
            placeholders = ", ".join("?" for _ in turn_ids)
            attempt_rows = connection.execute(
                f"SELECT * FROM agent_v2_attempts WHERE project_id = ? AND turn_id IN ({placeholders}) "
                "ORDER BY turn_id, attempt_no, id",
                (self.project_id, *turn_ids),
            ).fetchall()
            for attempt_row in attempt_rows:
                attempt = self._attempt_row(attempt_row)
                if attempt is not None:
                    attempts_by_turn.setdefault(str(attempt["turn_id"]), []).append(attempt)
        counts = {
            status: 0
            for status in (
                "pending", "queued", "running", "waiting_user", "succeeded",
                "failed", "canceled", "outcome_unknown", "unknown",
            )
        }
        items: list[dict[str, Any]] = []
        for row in rows:
            raw_status = str(
                row["attempt_status"]
                or row["turn_status"]
                or ("pending" if row["turn_id"] is None else "unknown")
            )
            status = raw_status if raw_status in counts else "unknown"
            counts[status] += 1
            items.append(
                {
                    "batch_item_id": str(row["batch_item_id"]),
                    "item_id": str(row["item_id"]),
                    "ordinal": int(row["ordinal"]),
                    "status": status,
                    "turn_id": str(row["turn_id"]) if row["turn_id"] is not None else None,
                    "attempt_id": str(row["attempt_id"]) if row["attempt_id"] is not None else None,
                    "run_id": str(row["current_run_id"] or row["run_id"])
                    if row["current_run_id"] or row["run_id"]
                    else None,
                    "attempts": [
                        public_attempt(attempt)
                        for attempt in attempts_by_turn.get(str(row["turn_id"] or ""), [])
                    ],
                    "usage": _store_host._aggregate_attempt_usage(
                        attempts_by_turn.get(str(row["turn_id"] or ""), [])
                    ),
                    "created_at": str(row["created_at"]),
                    "updated_at": str(row["updated_at"]),
                }
            )

        persisted_status = str(batch["status"])
        if persisted_status in {"pause_requested", "paused", "canceled", "outcome_unknown"}:
            status = persisted_status
        elif counts["outcome_unknown"]:
            status = "outcome_unknown"
        elif counts["waiting_user"]:
            status = "waiting_user"
        elif counts["running"]:
            status = "running"
        elif counts["queued"]:
            status = "queued"
        elif items and counts["succeeded"] == len(items):
            status = "succeeded"
        elif counts["failed"]:
            status = "partially_failed" if counts["succeeded"] or counts["pending"] else "failed"
        elif counts["canceled"]:
            status = "canceled"
        elif counts["succeeded"]:
            status = "in_progress"
        else:
            status = persisted_status

        return {
            "batch_id": str(batch["batch_id"]),
            "project_id": str(batch["project_id"]),
            "task_id": str(batch["task_id"]),
            "request_id": str(batch["request_id"]),
            "status": status,
            "control_version": int(batch["control_version"]),
            "items": items,
            "usage": _store_host._aggregate_attempt_usage(
                [attempt for values in attempts_by_turn.values() for attempt in values]
            ),
            "progress": {
                "completed": counts["succeeded"],
                "total": len(items),
                "counts": counts,
            },
            "created_at": str(batch["created_at"]),
            "updated_at": str(batch["updated_at"]),
        }

    @staticmethod
    def _normalize_task_batch_request(
        *, request_id: str, item_ids: Sequence[str], task_id: str
    ) -> tuple[str, list[str], str]:
        normalized_request_id = str(request_id or "").strip()
        normalized_task_id = str(task_id or "").strip()
        if not normalized_request_id or len(normalized_request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        if not normalized_task_id or len(normalized_task_id) > 160:
            raise ValueError("task_id must contain 1 to 160 characters")
        if not isinstance(item_ids, Sequence) or isinstance(item_ids, (str, bytes)):
            raise ValueError("batch item_ids must be a list")
        if not 1 <= len(item_ids) <= _store_host.MAX_AGENT_TASK_ITEMS:
            raise ValueError(f"batch must contain 1 to {_store_host.MAX_AGENT_TASK_ITEMS} items")
        normalized_items = [str(item_id or "").strip() for item_id in item_ids]
        if any(not item_id or len(item_id) > 160 for item_id in normalized_items):
            raise ValueError("each batch item_id must contain 1 to 160 characters")
        if len(set(normalized_items)) != len(normalized_items):
            raise ValueError("batch item_ids must be unique")
        payload = {"task_id": normalized_task_id, "item_ids": normalized_items}
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > _store_host.MAX_AGENT_TASK_REQUEST_BYTES:
            raise _store_host.AgentPayloadTooLarge("task batch payload exceeds the UTF-8 byte limit")
        request_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        return normalized_request_id, normalized_items, request_hash

    def create_task_batch(
        self,
        task_id: str,
        *,
        request_id: str,
        item_ids: Sequence[str],
    ) -> tuple[dict[str, Any], bool]:
        """Persist an ordered task batch without creating another execution engine."""

        normalized_task_id = str(task_id or "").strip()
        normalized_request_id, normalized_item_ids, request_hash = self._normalize_task_batch_request(
            task_id=normalized_task_id,
            request_id=request_id,
            item_ids=item_ids,
        )
        now = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            task = connection.execute(
                "SELECT 1 FROM agent_v2_tasks WHERE project_id = ? AND task_id = ?",
                (self.project_id, normalized_task_id),
            ).fetchone()
            if task is None:
                raise KeyError("agent task not found")
            existing = connection.execute(
                "SELECT batch_id, request_hash FROM agent_v2_task_batches "
                "WHERE project_id = ? AND request_id = ?",
                (self.project_id, normalized_request_id),
            ).fetchone()
            if existing is not None:
                if str(existing["request_hash"]) != request_hash:
                    raise _store_host.AgentConflict("task batch request_id was already used with a different payload")
                batch = self._task_batch_public(connection, str(existing["batch_id"]))
                if batch is None:
                    raise _store_host.AgentConflict("idempotent task batch record is incomplete")
                return batch, False

            placeholders = ", ".join("?" for _ in normalized_item_ids)
            found = {
                str(row[0])
                for row in connection.execute(
                    f"SELECT item_id FROM agent_v2_task_items WHERE project_id = ? AND task_id = ? "
                    f"AND item_id IN ({placeholders})",
                    (self.project_id, normalized_task_id, *normalized_item_ids),
                ).fetchall()
            }
            if found != set(normalized_item_ids):
                raise KeyError("agent task item not found")

            batch_id = self._id("agent_task_batch")
            connection.execute(
                """INSERT INTO agent_v2_task_batches(
                    batch_id, project_id, task_id, request_id, request_hash, status,
                    control_version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'planned', 1, ?, ?)""",
                (
                    batch_id, self.project_id, normalized_task_id, normalized_request_id,
                    request_hash, now, now,
                ),
            )
            for ordinal, item_id in enumerate(normalized_item_ids):
                connection.execute(
                    """INSERT INTO agent_v2_task_batch_items(
                        batch_item_id, project_id, task_id, batch_id, item_id, ordinal,
                        turn_id, attempt_id, run_id, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?)""",
                    (
                        self._id("agent_task_batch_item"), self.project_id, normalized_task_id,
                        batch_id, item_id, ordinal, now, now,
                    ),
                )
            batch = self._task_batch_public(connection, batch_id)
            if batch is None:
                raise _store_host.AgentConflict("task batch creation did not produce a readable record")
            return batch, True

    def get_task_batch(self, task_id: str, batch_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM agent_v2_task_batches WHERE project_id = ? "
                "AND task_id = ? AND batch_id = ?",
                (self.project_id, str(task_id), str(batch_id)),
            ).fetchone()
            return self._task_batch_public(connection, str(batch_id)) if row is not None else None

    def request_task_batch_pause(
        self,
        task_id: str,
        batch_id: str,
        *,
        request_id: str,
        expected_control_version: int,
    ) -> tuple[dict[str, Any], bool]:
        """Persist an author pause request without canceling current work or approval."""

        normalized_task_id = str(task_id or "").strip()
        normalized_batch_id = str(batch_id or "").strip()
        normalized_request_id = str(request_id or "").strip()
        expected_version = int(expected_control_version)
        if not normalized_task_id or len(normalized_task_id) > 160:
            raise ValueError("task_id must contain 1 to 160 characters")
        if not normalized_batch_id or len(normalized_batch_id) > 160:
            raise ValueError("batch_id must contain 1 to 160 characters")
        if not normalized_request_id or len(normalized_request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        if expected_version < 1 or expected_version > 1_000_000:
            raise ValueError("expected_control_version must be between 1 and 1000000")
        payload = {
            "action": "pause",
            "task_id": normalized_task_id,
            "batch_id": normalized_batch_id,
            "expected_control_version": expected_version,
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        request_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            now = _store_host._now()
            batch = connection.execute(
                """SELECT * FROM agent_v2_task_batches
                WHERE project_id = ? AND task_id = ? AND batch_id = ?""",
                (self.project_id, normalized_task_id, normalized_batch_id),
            ).fetchone()
            if batch is None:
                raise KeyError("agent task batch not found")
            prior = connection.execute(
                """SELECT request_hash FROM agent_v2_task_batch_controls
                WHERE project_id = ? AND batch_id = ? AND request_id = ?""",
                (self.project_id, normalized_batch_id, normalized_request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise _store_host.AgentConflict("task batch control request_id was reused with a different payload")
                prior_result = self._task_batch_public(connection, normalized_batch_id)
                if prior_result is None:
                    raise _store_host.AgentConflict("idempotent task batch control is incomplete")
                return prior_result, False

            current = self._task_batch_public(connection, normalized_batch_id)
            if current is None:
                raise KeyError("agent task batch not found")
            if int(batch["control_version"]) != expected_version:
                raise _store_host.AgentConflict("task batch control version precondition failed")
            if current["status"] in {
                "pause_requested", "paused", "canceled", "succeeded", "failed", "outcome_unknown",
            }:
                raise _store_host.AgentConflict("task batch cannot be paused from its current state")
            if not any(
                item["status"] in {"pending", "queued", "running", "waiting_user"}
                for item in current["items"]
            ):
                raise _store_host.AgentConflict("task batch has no remaining work to pause")

            next_version = expected_version + 1
            cursor = connection.execute(
                """UPDATE agent_v2_task_batches
                SET status = 'pause_requested', control_version = ?, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND batch_id = ? AND control_version = ?""",
                (
                    next_version, now, self.project_id, normalized_task_id,
                    normalized_batch_id, expected_version,
                ),
            )
            if cursor.rowcount != 1:
                raise _store_host.AgentConflict("task batch changed before pause request")
            connection.execute(
                """INSERT INTO agent_v2_task_batch_controls(
                    control_id, project_id, task_id, batch_id, request_id, request_hash,
                    action, expected_control_version, result_control_version,
                    result_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pause', ?, ?, 'pause_requested', ?)""",
                (
                    self._id("agent_task_batch_control"), self.project_id,
                    normalized_task_id, normalized_batch_id, normalized_request_id,
                    request_hash, expected_version, next_version, now,
                ),
            )
            self._settle_task_batch_pause_connection(
                connection, normalized_batch_id, now=now
            )
            result = self._task_batch_public(connection, normalized_batch_id)
            if result is None:
                raise _store_host.AgentConflict("task batch pause request did not produce a readable record")
            return result, True

    def _settle_task_batch_pause_connection(
        self, connection: sqlite3.Connection, batch_id: str, *, now: str
    ) -> str | None:
        """Confirm pause only after every bound attempt and operation has a known boundary."""

        batch = connection.execute(
            "SELECT status FROM agent_v2_task_batches WHERE project_id = ? AND batch_id = ?",
            (self.project_id, str(batch_id)),
        ).fetchone()
        if batch is None or str(batch["status"]) != "pause_requested":
            return str(batch["status"]) if batch is not None else None

        rows = connection.execute(
            """SELECT batch_item.turn_id, attempt.status AS attempt_status,
                      turn.status AS turn_status
            FROM agent_v2_task_batch_items AS batch_item
            LEFT JOIN agent_v2_attempts AS attempt
              ON attempt.project_id = batch_item.project_id AND attempt.id = batch_item.attempt_id
            LEFT JOIN agent_v2_turns AS turn
              ON turn.project_id = batch_item.project_id AND turn.id = batch_item.turn_id
            WHERE batch_item.project_id = ? AND batch_item.batch_id = ?""",
            (self.project_id, str(batch_id)),
        ).fetchall()
        attempt_statuses = {
            str(row["attempt_status"] or "pending") for row in rows
        } | {str(row["turn_status"] or "pending") for row in rows}
        turn_ids = [str(row["turn_id"]) for row in rows if row["turn_id"]]
        running = bool(attempt_statuses & {"running"})
        operation_statuses: set[str] = set()
        if turn_ids:
            placeholders = ", ".join("?" for _ in turn_ids)
            operation_statuses = {
                str(row[0])
                for row in connection.execute(
                    f"SELECT status FROM agent_v2_operations WHERE project_id = ? "
                    f"AND turn_id IN ({placeholders})",
                    (self.project_id, *turn_ids),
                ).fetchall()
            }
        if "outcome_unknown" in attempt_statuses or "outcome_unknown" in operation_statuses:
            target_status = "outcome_unknown"
        elif running or operation_statuses & {"planned", "running"}:
            return "pause_requested"
        else:
            target_status = "paused"

        connection.execute(
            "UPDATE agent_v2_task_batches SET status = ?, updated_at = ? "
            "WHERE project_id = ? AND batch_id = ? AND status = 'pause_requested'",
            (target_status, now, self.project_id, str(batch_id)),
        )
        connection.execute(
            """UPDATE agent_v2_task_batch_controls SET result_status = ?
            WHERE control_id = (
                SELECT control_id FROM agent_v2_task_batch_controls
                WHERE project_id = ? AND batch_id = ? AND action = 'pause'
                ORDER BY created_at DESC, control_id DESC LIMIT 1
            )""",
            (target_status, self.project_id, str(batch_id)),
        )
        return target_status

    def settle_task_batch_pause(self, batch_id: str) -> dict[str, Any] | None:
        """Advance a pause request at a run boundary; unknown work is never called paused."""

        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._settle_task_batch_pause_connection(connection, batch_id, now=_store_host._now())
            return self._task_batch_public(connection, str(batch_id))

    def has_task_batch_control_request(self, batch_id: str, request_id: str) -> bool:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM agent_v2_task_batch_controls "
                "WHERE project_id = ? AND batch_id = ? AND request_id = ? LIMIT 1",
                (self.project_id, str(batch_id), str(request_id)),
            ).fetchone()
        return row is not None

    def request_task_batch_resume(
        self,
        task_id: str,
        batch_id: str,
        *,
        request_id: str,
        expected_control_version: int,
        authorization_modes: Mapping[str, str],
    ) -> tuple[dict[str, Any], bool]:
        """Explicitly reopen a safely paused batch after host-side revalidation."""

        normalized_task_id = str(task_id or "").strip()
        normalized_batch_id = str(batch_id or "").strip()
        normalized_request_id = str(request_id or "").strip()
        expected_version = int(expected_control_version)
        if not normalized_task_id or len(normalized_task_id) > 160:
            raise ValueError("task_id must contain 1 to 160 characters")
        if not normalized_batch_id or len(normalized_batch_id) > 160:
            raise ValueError("batch_id must contain 1 to 160 characters")
        if not normalized_request_id or len(normalized_request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        if expected_version < 1 or expected_version > 1_000_000:
            raise ValueError("expected_control_version must be between 1 and 1000000")
        payload = {
            "action": "resume",
            "task_id": normalized_task_id,
            "batch_id": normalized_batch_id,
            "expected_control_version": expected_version,
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        request_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        normalized_authorizations = {
            str(attempt_id): normalize_authorization_mode(mode)
            for attempt_id, mode in authorization_modes.items()
        }
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            now = _store_host._now()
            batch = connection.execute(
                "SELECT * FROM agent_v2_task_batches WHERE project_id = ? AND task_id = ? AND batch_id = ?",
                (self.project_id, normalized_task_id, normalized_batch_id),
            ).fetchone()
            if batch is None:
                raise KeyError("agent task batch not found")
            prior = connection.execute(
                "SELECT request_hash FROM agent_v2_task_batch_controls "
                "WHERE project_id = ? AND batch_id = ? AND request_id = ?",
                (self.project_id, normalized_batch_id, normalized_request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise _store_host.AgentConflict("task batch control request_id was reused with a different payload")
                prior_result = self._task_batch_public(connection, normalized_batch_id)
                if prior_result is None:
                    raise _store_host.AgentConflict("idempotent task batch control is incomplete")
                return prior_result, False

            current = self._task_batch_public(connection, normalized_batch_id)
            if current is None:
                raise KeyError("agent task batch not found")
            if current["status"] != "paused":
                raise _store_host.AgentConflict("task batch must reach a safe paused boundary before resume")
            if int(batch["control_version"]) != expected_version:
                raise _store_host.AgentConflict("task batch control version precondition failed")
            if any(item["status"] in {"outcome_unknown", "unknown"} for item in current["items"]):
                raise _store_host.AgentConflict("task batch contains work with an unknown outcome")

            bound_turn_ids = [str(item["turn_id"]) for item in current["items"] if item.get("turn_id")]
            if bound_turn_ids:
                placeholders = ", ".join("?" for _ in bound_turn_ids)
                active = connection.execute(
                    f"SELECT 1 FROM agent_v2_attempts WHERE project_id = ? "
                    f"AND turn_id IN ({placeholders}) AND status = 'running' LIMIT 1",
                    (self.project_id, *bound_turn_ids),
                ).fetchone()
                if active is not None:
                    raise _store_host.AgentConflict("task batch has a running attempt")
                unresolved_operation = connection.execute(
                    f"SELECT 1 FROM agent_v2_operations WHERE project_id = ? "
                    f"AND turn_id IN ({placeholders}) AND status IN ('planned', 'running', 'outcome_unknown') LIMIT 1",
                    (self.project_id, *bound_turn_ids),
                ).fetchone()
                if unresolved_operation is not None:
                    raise _store_host.AgentConflict("task batch has an operation without a proven outcome")

            queued_rows = connection.execute(
                """SELECT attempt.id, attempt.status, attempt.config_json
                FROM agent_v2_task_batch_items AS batch_item
                JOIN agent_v2_attempts AS attempt
                  ON attempt.project_id = batch_item.project_id AND attempt.id = batch_item.attempt_id
                WHERE batch_item.project_id = ? AND batch_item.batch_id = ?
                  AND attempt.status = 'queued'""",
                (self.project_id, normalized_batch_id),
            ).fetchall()
            queued_ids = {str(row["id"]) for row in queued_rows}
            if queued_ids != set(normalized_authorizations):
                raise _store_host.AgentConflict("queued batch attempts changed during resume validation")
            for row in queued_rows:
                config = _json(row["config_json"], {})
                config["authorization_mode"] = normalized_authorizations[str(row["id"])]
                connection.execute(
                    "UPDATE agent_v2_attempts SET config_json = ?, version = version + 1 "
                    "WHERE id = ? AND project_id = ? AND status = 'queued'",
                    (
                        json.dumps(config, ensure_ascii=False, separators=(",", ":")),
                        str(row["id"]), self.project_id,
                    ),
                )

            next_version = expected_version + 1
            cursor = connection.execute(
                """UPDATE agent_v2_task_batches SET status = 'queued', control_version = ?, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND batch_id = ?
                  AND status = 'paused' AND control_version = ?""",
                (
                    next_version, now, self.project_id, normalized_task_id,
                    normalized_batch_id, expected_version,
                ),
            )
            if cursor.rowcount != 1:
                raise _store_host.AgentConflict("task batch changed before resume")
            connection.execute(
                """INSERT INTO agent_v2_task_batch_controls(
                    control_id, project_id, task_id, batch_id, request_id, request_hash,
                    action, expected_control_version, result_control_version,
                    result_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'resume', ?, ?, 'queued', ?)""",
                (
                    self._id("agent_task_batch_control"), self.project_id,
                    normalized_task_id, normalized_batch_id, normalized_request_id,
                    request_hash, expected_version, next_version, now,
                ),
            )
            result = self._task_batch_public(connection, normalized_batch_id)
            if result is None:
                raise _store_host.AgentConflict("task batch resume did not produce a readable record")
            return result, True

    def list_task_batches(self, task_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        bounded_limit = max(1, min(int(limit), 100))
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT batch_id FROM agent_v2_task_batches WHERE project_id = ? AND task_id = ? "
                "ORDER BY created_at DESC, batch_id DESC LIMIT ?",
                (self.project_id, str(task_id), bounded_limit),
            ).fetchall()
            return [
                batch
                for row in rows
                if (batch := self._task_batch_public(connection, str(row["batch_id"]))) is not None
            ]

    def get_turn_batch_binding(self, turn_id: str) -> dict[str, str] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """SELECT task_id, batch_id, item_id
                FROM agent_v2_task_batch_items
                WHERE project_id = ? AND turn_id = ?""",
                (self.project_id, str(turn_id)),
            ).fetchone()
        if row is None:
            return None
        return {key: str(row[key]) for key in ("task_id", "batch_id", "item_id")}

    def attempt_blocked_by_task_batch_control(self, attempt_id: str) -> bool:
        with self._lock, self._connect() as connection:
            return self._attempt_blocked_by_task_batch_control_connection(
                connection, str(attempt_id)
            )

    def _attempt_blocked_by_task_batch_control_connection(
        self, connection: sqlite3.Connection, attempt_id: str
    ) -> bool:
        current = connection.execute(
            """SELECT batch_item.batch_id, batch_item.ordinal, batch.status
            FROM agent_v2_task_batch_items AS batch_item
            JOIN agent_v2_task_batches AS batch
              ON batch.project_id = batch_item.project_id AND batch.batch_id = batch_item.batch_id
            WHERE batch_item.project_id = ? AND batch_item.attempt_id = ? LIMIT 1""",
            (self.project_id, str(attempt_id)),
        ).fetchone()
        if current is None:
            return False
        if str(current["status"]) in {"pause_requested", "paused", "canceled", "outcome_unknown"}:
            return True
        batch_id = str(current["batch_id"])
        ordinal = int(current["ordinal"])
        active_peer = connection.execute(
            """SELECT 1 FROM agent_v2_task_batch_items AS peer
            JOIN agent_v2_attempts AS attempt
              ON attempt.project_id = peer.project_id AND attempt.id = peer.attempt_id
            WHERE peer.project_id = ? AND peer.batch_id = ?
              AND peer.attempt_id != ? AND attempt.status = 'running' LIMIT 1""",
            (self.project_id, batch_id, str(attempt_id)),
        ).fetchone()
        if active_peer is not None:
            return True
        earlier = connection.execute(
            """SELECT attempt.status AS attempt_status, turn.status AS turn_status,
                      prior.turn_id
            FROM agent_v2_task_batch_items AS prior
            LEFT JOIN agent_v2_attempts AS attempt
              ON attempt.project_id = prior.project_id AND attempt.id = prior.attempt_id
            LEFT JOIN agent_v2_turns AS turn
              ON turn.project_id = prior.project_id AND turn.id = prior.turn_id
            WHERE prior.project_id = ? AND prior.batch_id = ? AND prior.ordinal < ?""",
            (self.project_id, batch_id, ordinal),
        ).fetchall()
        return any(
            str(row["attempt_status"] or row["turn_status"] or "pending") != "succeeded"
            for row in earlier
        )

    def validate_task_batch_binding(
        self,
        session_id: str,
        *,
        task_id: str,
        batch_id: str,
        item_id: str,
    ) -> None:
        """Fail invalid task/session associations before message preparation side effects."""

        normalized = tuple(str(value or "").strip() for value in (task_id, batch_id, item_id))
        if not all(normalized):
            raise ValueError("task_id, batch_id and item_id must be provided together")
        with self._lock, self._connect() as connection:
            batch_item = connection.execute(
                """SELECT batch_item.batch_item_id, batch_item.turn_id, batch_item.attempt_id,
                          batch.status AS batch_status
                FROM agent_v2_task_batch_items AS batch_item
                JOIN agent_v2_task_batches AS batch
                  ON batch.project_id = batch_item.project_id AND batch.batch_id = batch_item.batch_id
                WHERE batch_item.project_id = ? AND batch_item.task_id = ?
                  AND batch_item.batch_id = ? AND batch_item.item_id = ?""",
                (self.project_id, *normalized),
            ).fetchone()
            if batch_item is None:
                raise KeyError("agent task batch item not found")
            linked_session = connection.execute(
                """SELECT 1 FROM agent_v2_task_sessions
                WHERE project_id = ? AND task_id = ? AND session_id = ?
                  AND (item_id IS NULL OR item_id = ?)
                LIMIT 1""",
                (self.project_id, normalized[0], str(session_id), normalized[2]),
            ).fetchone()
            if linked_session is None:
                raise _store_host.AgentConflict("session must be linked to the task before binding a turn")
            if str(batch_item["batch_status"]) in {
                "pause_requested", "paused", "canceled", "outcome_unknown",
            }:
                raise _store_host.AgentConflict("task batch is not accepting new turns")
            if batch_item["turn_id"] is not None or batch_item["attempt_id"] is not None:
                raise _store_host.AgentConflict("task batch item already has a turn")

    @staticmethod
    def _normalize_task_request(
        *, request_id: str, title: str, items: Sequence[Mapping[str, Any]]
    ) -> tuple[str, str, list[dict[str, str]], str]:
        normalized_request_id = str(request_id or "").strip()
        normalized_title = str(title or "").strip()
        if not normalized_request_id or len(normalized_request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        if not normalized_title or len(normalized_title) > 160:
            raise ValueError("task title must contain 1 to 160 characters")
        if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
            raise ValueError("task items must be a list")
        if not 1 <= len(items) <= _store_host.MAX_AGENT_TASK_ITEMS:
            raise ValueError(f"task must contain 1 to {_store_host.MAX_AGENT_TASK_ITEMS} items")
        normalized_items: list[dict[str, str]] = []
        targets: set[tuple[str, str]] = set()
        for raw in items:
            if not isinstance(raw, Mapping):
                raise ValueError("each task item must be an object")
            target_kind = str(raw.get("target_kind") or "").strip()
            target_id = str(raw.get("target_id") or "").strip()
            base_version = str(raw.get("base_version") or "").strip()
            label = str(raw.get("label") or "").strip()
            if target_kind not in {"chapter", "document"}:
                raise ValueError("unsupported task target kind")
            if not target_id or len(target_id) > 128:
                raise ValueError("target_id must contain 1 to 128 characters")
            if not base_version or len(base_version) > 128:
                raise ValueError("base_version must contain 1 to 128 characters")
            if len(label) > 160:
                raise ValueError("task item label exceeds 160 characters")
            identity = (target_kind, target_id)
            if identity in targets:
                raise ValueError("a task cannot contain the same target more than once")
            targets.add(identity)
            normalized_items.append(
                {
                    "target_kind": target_kind,
                    "target_id": target_id,
                    "base_version": base_version,
                    "label": label,
                }
            )
        payload = {"title": normalized_title, "items": normalized_items}
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > _store_host.MAX_AGENT_TASK_REQUEST_BYTES:
            raise _store_host.AgentPayloadTooLarge("task payload exceeds the UTF-8 byte limit")
        request_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        return normalized_request_id, normalized_title, normalized_items, request_hash

    def create_task(
        self,
        *,
        request_id: str,
        title: str,
        items: Sequence[Mapping[str, Any]],
    ) -> tuple[dict[str, Any], bool]:
        """Create a project-scoped task or return its idempotent prior result."""

        normalized_request_id, normalized_title, normalized_items, request_hash = (
            self._normalize_task_request(request_id=request_id, title=title, items=items)
        )
        now = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT task_id, request_hash FROM agent_v2_tasks "
                "WHERE project_id = ? AND request_id = ?",
                (self.project_id, normalized_request_id),
            ).fetchone()
            if existing is not None:
                if str(existing["request_hash"]) != request_hash:
                    raise _store_host.AgentConflict("task request_id was already used with a different payload")
                task = self._task_public(connection, str(existing["task_id"]))
                if task is None:
                    raise _store_host.AgentConflict("idempotent task record is incomplete")
                return task, False

            task_id = self._id("agent_task")
            connection.execute(
                """INSERT INTO agent_v2_tasks(
                    task_id, project_id, request_id, request_hash, title, status,
                    control_version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'planned', 1, ?, ?)""",
                (
                    task_id,
                    self.project_id,
                    normalized_request_id,
                    request_hash,
                    normalized_title,
                    now,
                    now,
                ),
            )
            for ordinal, item in enumerate(normalized_items):
                connection.execute(
                    """INSERT INTO agent_v2_task_items(
                        item_id, project_id, task_id, target_kind, target_id,
                        base_version, label, ordinal, status, version, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 1, ?, ?)""",
                    (
                        self._id("agent_task_item"),
                        self.project_id,
                        task_id,
                        item["target_kind"],
                        item["target_id"],
                        item["base_version"],
                        item["label"],
                        ordinal,
                        now,
                        now,
                    ),
                )
            task = self._task_public(connection, task_id)
            if task is None:
                raise _store_host.AgentConflict("task creation did not produce a readable record")
            return task, True

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            return self._task_public(connection, str(task_id))

    def get_task_item(self, task_id: str, item_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM agent_v2_task_items
                WHERE project_id = ? AND task_id = ? AND item_id = ?""",
                (self.project_id, str(task_id), str(item_id)),
            ).fetchone()
        return self._task_item_public(row) if row is not None else None

    def link_task_session(
        self,
        task_id: str,
        *,
        request_id: str,
        session_id: str,
        item_id: str | None = None,
        relation: str = "continuation",
    ) -> tuple[dict[str, Any], bool]:
        """Link an existing same-project session without moving its history or authority."""

        normalized_task_id = str(task_id or "").strip()
        normalized_request_id = str(request_id or "").strip()
        normalized_session_id = str(session_id or "").strip()
        normalized_item_id = str(item_id or "").strip() or None
        normalized_relation = str(relation or "").strip()
        if not normalized_task_id or len(normalized_task_id) > 160:
            raise ValueError("task_id must contain 1 to 160 characters")
        if not normalized_request_id or len(normalized_request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        if not normalized_session_id or len(normalized_session_id) > 160:
            raise ValueError("session_id must contain 1 to 160 characters")
        if normalized_item_id is not None and len(normalized_item_id) > 160:
            raise ValueError("item_id exceeds 160 characters")
        if normalized_relation not in {"continuation", "item_work", "review"}:
            raise ValueError("unsupported task session relation")

        request_payload = {
            "task_id": normalized_task_id,
            "item_id": normalized_item_id,
            "session_id": normalized_session_id,
            "relation": normalized_relation,
        }
        request_hash = hashlib.sha256(
            json.dumps(request_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            .encode("utf-8")
        ).hexdigest()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            prior = connection.execute(
                """SELECT link_id, request_hash FROM agent_v2_task_sessions
                WHERE project_id = ? AND request_id = ?""",
                (self.project_id, normalized_request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise _store_host.AgentConflict(
                        "task session request_id was already used with a different payload"
                    )
                existing = connection.execute(
                    """SELECT * FROM agent_v2_task_sessions
                    WHERE project_id = ? AND link_id = ?""",
                    (self.project_id, str(prior["link_id"])),
                ).fetchone()
                if existing is None:
                    raise _store_host.AgentConflict("idempotent task session link is incomplete")
                return self._task_session_public(existing), False

            task = connection.execute(
                "SELECT 1 FROM agent_v2_tasks WHERE project_id = ? AND task_id = ?",
                (self.project_id, normalized_task_id),
            ).fetchone()
            session = connection.execute(
                "SELECT 1 FROM agent_v2_sessions WHERE project_id = ? AND id = ?",
                (self.project_id, normalized_session_id),
            ).fetchone()
            if task is None or session is None:
                raise KeyError("agent task/session resource not found")
            if normalized_item_id is not None:
                item = connection.execute(
                    """SELECT 1 FROM agent_v2_task_items
                    WHERE project_id = ? AND task_id = ? AND item_id = ?""",
                    (self.project_id, normalized_task_id, normalized_item_id),
                ).fetchone()
                if item is None:
                    raise KeyError("agent task/session resource not found")

            if normalized_item_id is None:
                duplicate = connection.execute(
                    """SELECT link_id FROM agent_v2_task_sessions
                    WHERE project_id = ? AND task_id = ? AND session_id = ? AND item_id IS NULL""",
                    (self.project_id, normalized_task_id, normalized_session_id),
                ).fetchone()
            else:
                duplicate = connection.execute(
                    """SELECT link_id FROM agent_v2_task_sessions
                    WHERE project_id = ? AND task_id = ? AND session_id = ? AND item_id = ?""",
                    (self.project_id, normalized_task_id, normalized_session_id, normalized_item_id),
                ).fetchone()
            if duplicate is not None:
                raise _store_host.AgentConflict("task session is already linked")

            link_id = self._id("agent_task_session")
            created_at = _store_host._now()
            connection.execute(
                """INSERT INTO agent_v2_task_sessions(
                    link_id, project_id, task_id, item_id, session_id, relation,
                    request_id, request_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    link_id,
                    self.project_id,
                    normalized_task_id,
                    normalized_item_id,
                    normalized_session_id,
                    normalized_relation,
                    normalized_request_id,
                    request_hash,
                    created_at,
                ),
            )
            created = connection.execute(
                "SELECT * FROM agent_v2_task_sessions WHERE project_id = ? AND link_id = ?",
                (self.project_id, link_id),
            ).fetchone()
            if created is None:
                raise _store_host.AgentConflict("task session link was not persisted")
            return self._task_session_public(created), True

    def list_tasks(self, *, limit: int = 50) -> list[dict[str, Any]]:
        bounded_limit = max(1, min(int(limit), 100))
        with self._lock, self._connect() as connection:
            task_ids = connection.execute(
                """SELECT task_id FROM agent_v2_tasks
                WHERE project_id = ? ORDER BY updated_at DESC, task_id DESC LIMIT ?""",
                (self.project_id, bounded_limit),
            ).fetchall()
            return [
                task
                for row in task_ids
                if (task := self._task_public(connection, str(row["task_id"]))) is not None
            ]

    def revise_task_summary(
        self,
        task_id: str,
        summary_id: str,
        *,
        request_id: str,
        expected_version: int,
        content_text: str,
    ) -> tuple[dict[str, Any], bool]:
        task_id = str(task_id or "").strip()
        summary_id = str(summary_id or "").strip()
        request_id = str(request_id or "").strip()
        content = self._normalize_task_summary_text(content_text)
        if not request_id or len(request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        payload = {
            "operation": "revise_task_summary",
            "task_id": task_id,
            "summary_id": summary_id,
            "expected_version": int(expected_version),
            "content_text": content,
        }
        request_hash = self._task_request_hash(payload)
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            prior = connection.execute(
                "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND request_id = ?",
                (self.project_id, request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise _store_host.AgentConflict("summary request_id was already used with a different payload")
                self._mark_task_sources_stale_connection(connection, task_id)
                current = connection.execute(
                    "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND summary_id = ?",
                    (self.project_id, str(prior["summary_id"])),
                ).fetchone()
                if current is None:
                    raise _store_host.AgentConflict("idempotent task summary is incomplete")
                return self._task_summary_public(current), False

            self._require_task_connection(connection, self.project_id, task_id)
            self._mark_task_sources_stale_connection(connection, task_id)
            current = connection.execute(
                """SELECT * FROM agent_v2_task_summaries
                WHERE project_id = ? AND task_id = ? AND summary_id = ?""",
                (self.project_id, task_id, summary_id),
            ).fetchone()
            if current is None:
                raise KeyError("task summary not found")
            if str(current["status"]) == "stale":
                connection.commit()
                raise _store_host.AgentConflict("task summary source is stale")
            if int(current["version"]) != int(expected_version):
                raise _store_host.AgentConflict("task summary version precondition failed")
            if str(current["status"]) != "pending_review":
                raise _store_host.AgentConflict("only a pending task summary can be edited")
            next_revision = int(
                connection.execute(
                    "SELECT COALESCE(MAX(revision), 0) + 1 FROM agent_v2_task_summaries "
                    "WHERE project_id = ? AND task_id = ?",
                    (self.project_id, task_id),
                ).fetchone()[0]
            )
            now = _store_host._now()
            connection.execute(
                """UPDATE agent_v2_task_summaries SET status = 'superseded',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND summary_id = ? AND version = ?""",
                (now, self.project_id, summary_id, expected_version),
            )
            next_id = self._id("agent_task_summary")
            connection.execute(
                """INSERT INTO agent_v2_task_summaries(
                    summary_id, project_id, task_id, item_id, revision, status, content_text,
                    source_turn_id, source_artifact_id, source_version, request_id, request_hash,
                    stale_reason, version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'pending_review', ?, ?, ?, ?, ?, ?, '', 1, ?, ?)""",
                (
                    next_id,
                    self.project_id,
                    task_id,
                    current["item_id"],
                    next_revision,
                    content,
                    current["source_turn_id"],
                    current["source_artifact_id"],
                    current["source_version"],
                    request_id,
                    request_hash,
                    now,
                    now,
                ),
            )
            revised = connection.execute(
                "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND summary_id = ?",
                (self.project_id, next_id),
            ).fetchone()
            if revised is None:
                raise _store_host.AgentConflict("task summary revision was not persisted")
            return self._task_summary_public(revised), True

    def accept_task_summary(
        self,
        task_id: str,
        summary_id: str,
        *,
        request_id: str,
        expected_version: int,
    ) -> tuple[dict[str, Any], dict[str, Any], bool]:
        task_id = str(task_id or "").strip()
        summary_id = str(summary_id or "").strip()
        request_id = str(request_id or "").strip()
        if not request_id or len(request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        payload = {
            "operation": "accept_task_summary",
            "task_id": task_id,
            "summary_id": summary_id,
            "expected_version": int(expected_version),
        }
        request_hash = self._task_request_hash(payload)
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            prior = connection.execute(
                "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND request_id = ?",
                (self.project_id, request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise _store_host.AgentConflict("decision request_id was already used with a different payload")
                self._mark_task_sources_stale_connection(connection, task_id)
                decision = connection.execute(
                    "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND decision_id = ?",
                    (self.project_id, str(prior["decision_id"])),
                ).fetchone()
                summary = connection.execute(
                    "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND summary_id = ?",
                    (self.project_id, str(prior["source_summary_id"] or "")),
                ).fetchone()
                if decision is None or summary is None:
                    raise _store_host.AgentConflict("idempotent summary acceptance is incomplete")
                return self._task_summary_public(summary), self._task_decision_public(decision), False

            self._require_task_connection(connection, self.project_id, task_id)
            self._mark_task_sources_stale_connection(connection, task_id)
            summary = connection.execute(
                """SELECT * FROM agent_v2_task_summaries
                WHERE project_id = ? AND task_id = ? AND summary_id = ?""",
                (self.project_id, task_id, summary_id),
            ).fetchone()
            if summary is None:
                raise KeyError("task summary not found")
            if str(summary["status"]) == "stale":
                connection.commit()
                raise _store_host.AgentConflict("task summary source is stale")
            if int(summary["version"]) != int(expected_version):
                raise _store_host.AgentConflict("task summary version precondition failed")
            if str(summary["status"]) != "pending_review":
                raise _store_host.AgentConflict("only a pending task summary can be accepted")

            now = _store_host._now()
            scope_item = summary["item_id"]
            connection.execute(
                """UPDATE agent_v2_task_summaries SET status = 'superseded',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND status = 'accepted'
                  AND ((item_id IS NULL AND ? IS NULL) OR item_id = ?)""",
                (now, self.project_id, task_id, scope_item, scope_item),
            )
            connection.execute(
                """UPDATE agent_v2_task_decisions SET status = 'superseded',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND status = 'accepted'
                  AND ((item_id IS NULL AND ? IS NULL) OR item_id = ?)""",
                (now, self.project_id, task_id, scope_item, scope_item),
            )
            updated = connection.execute(
                """UPDATE agent_v2_task_summaries SET status = 'accepted',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND summary_id = ?
                  AND version = ? AND status = 'pending_review'""",
                (now, self.project_id, task_id, summary_id, expected_version),
            )
            if int(updated.rowcount or 0) != 1:
                raise _store_host.AgentConflict("task summary version precondition failed")
            revision = int(
                connection.execute(
                    "SELECT COALESCE(MAX(revision), 0) + 1 FROM agent_v2_task_decisions "
                    "WHERE project_id = ? AND task_id = ?",
                    (self.project_id, task_id),
                ).fetchone()[0]
            )
            decision_id = self._id("agent_task_decision")
            connection.execute(
                """INSERT INTO agent_v2_task_decisions(
                    decision_id, project_id, task_id, item_id, revision, status, content_text,
                    source_turn_id, source_artifact_id, source_version, source_summary_id,
                    accepted_at, request_id, request_hash, accept_request_id, accept_request_hash,
                    stale_reason, version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'accepted', ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, '', 1, ?, ?)""",
                (
                    decision_id,
                    self.project_id,
                    task_id,
                    scope_item,
                    revision,
                    summary["content_text"],
                    summary["source_turn_id"],
                    summary["source_artifact_id"],
                    summary["source_version"],
                    summary_id,
                    now,
                    request_id,
                    request_hash,
                    now,
                    now,
                ),
            )
            updated_summary = connection.execute(
                "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND summary_id = ?",
                (self.project_id, summary_id),
            ).fetchone()
            decision = connection.execute(
                "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND decision_id = ?",
                (self.project_id, decision_id),
            ).fetchone()
            if updated_summary is None or decision is None:
                raise _store_host.AgentConflict("accepted task summary or decision was not persisted")
            return self._task_summary_public(updated_summary), self._task_decision_public(decision), True

    def revise_task_decision(
        self,
        task_id: str,
        decision_id: str,
        *,
        request_id: str,
        expected_version: int,
        content_text: str,
    ) -> tuple[dict[str, Any], bool]:
        task_id = str(task_id or "").strip()
        decision_id = str(decision_id or "").strip()
        request_id = str(request_id or "").strip()
        content = self._normalize_task_summary_text(content_text)
        if not request_id or len(request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        payload = {
            "operation": "revise_task_decision",
            "task_id": task_id,
            "decision_id": decision_id,
            "expected_version": int(expected_version),
            "content_text": content,
        }
        request_hash = self._task_request_hash(payload)
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            prior = connection.execute(
                "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND request_id = ?",
                (self.project_id, request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise _store_host.AgentConflict("decision request_id was already used with a different payload")
                self._mark_task_sources_stale_connection(connection, task_id)
                current = connection.execute(
                    "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND decision_id = ?",
                    (self.project_id, str(prior["decision_id"])),
                ).fetchone()
                if current is None:
                    raise _store_host.AgentConflict("idempotent task decision is incomplete")
                return self._task_decision_public(current), False

            self._require_task_connection(connection, self.project_id, task_id)
            self._mark_task_sources_stale_connection(connection, task_id)
            current = connection.execute(
                """SELECT * FROM agent_v2_task_decisions
                WHERE project_id = ? AND task_id = ? AND decision_id = ?""",
                (self.project_id, task_id, decision_id),
            ).fetchone()
            if current is None:
                raise KeyError("task decision not found")
            if str(current["status"]) == "stale":
                connection.commit()
                raise _store_host.AgentConflict("task decision source is stale")
            if int(current["version"]) != int(expected_version):
                raise _store_host.AgentConflict("task decision version precondition failed")
            if str(current["status"]) not in {"proposed", "accepted"}:
                raise _store_host.AgentConflict("only an active task decision can be edited")
            revision = int(
                connection.execute(
                    "SELECT COALESCE(MAX(revision), 0) + 1 FROM agent_v2_task_decisions "
                    "WHERE project_id = ? AND task_id = ?",
                    (self.project_id, task_id),
                ).fetchone()[0]
            )
            now = _store_host._now()
            connection.execute(
                """UPDATE agent_v2_task_decisions SET status = 'superseded',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND decision_id = ? AND version = ?""",
                (now, self.project_id, decision_id, expected_version),
            )
            next_id = self._id("agent_task_decision")
            connection.execute(
                """INSERT INTO agent_v2_task_decisions(
                    decision_id, project_id, task_id, item_id, revision, status, content_text,
                    source_turn_id, source_artifact_id, source_version, source_summary_id,
                    accepted_at, request_id, request_hash, accept_request_id, accept_request_hash,
                    stale_reason, version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'proposed', ?, ?, ?, ?, ?, NULL, ?, ?, NULL, NULL, '', 1, ?, ?)""",
                (
                    next_id,
                    self.project_id,
                    task_id,
                    current["item_id"],
                    revision,
                    content,
                    current["source_turn_id"],
                    current["source_artifact_id"],
                    current["source_version"],
                    current["source_summary_id"],
                    request_id,
                    request_hash,
                    now,
                    now,
                ),
            )
            revised = connection.execute(
                "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND decision_id = ?",
                (self.project_id, next_id),
            ).fetchone()
            if revised is None:
                raise _store_host.AgentConflict("task decision revision was not persisted")
            return self._task_decision_public(revised), True

    def accept_task_decision(
        self,
        task_id: str,
        decision_id: str,
        *,
        request_id: str,
        expected_version: int,
    ) -> tuple[dict[str, Any], bool]:
        task_id = str(task_id or "").strip()
        decision_id = str(decision_id or "").strip()
        request_id = str(request_id or "").strip()
        if not request_id or len(request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        payload = {
            "operation": "accept_task_decision",
            "task_id": task_id,
            "decision_id": decision_id,
            "expected_version": int(expected_version),
        }
        request_hash = self._task_request_hash(payload)
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            prior = connection.execute(
                """SELECT * FROM agent_v2_task_decisions
                WHERE project_id = ? AND accept_request_id = ?""",
                (self.project_id, request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["accept_request_hash"]) != request_hash:
                    raise _store_host.AgentConflict("decision acceptance request_id was already used with a different payload")
                self._mark_task_sources_stale_connection(connection, task_id)
                current = connection.execute(
                    "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND decision_id = ?",
                    (self.project_id, str(prior["decision_id"])),
                ).fetchone()
                if current is None:
                    raise _store_host.AgentConflict("idempotent task decision acceptance is incomplete")
                return self._task_decision_public(current), False

            self._require_task_connection(connection, self.project_id, task_id)
            self._mark_task_sources_stale_connection(connection, task_id)
            current = connection.execute(
                """SELECT * FROM agent_v2_task_decisions
                WHERE project_id = ? AND task_id = ? AND decision_id = ?""",
                (self.project_id, task_id, decision_id),
            ).fetchone()
            if current is None:
                raise KeyError("task decision not found")
            if str(current["status"]) == "stale":
                connection.commit()
                raise _store_host.AgentConflict("task decision source is stale")
            if int(current["version"]) != int(expected_version):
                raise _store_host.AgentConflict("task decision version precondition failed")
            if str(current["status"]) != "proposed":
                raise _store_host.AgentConflict("only a proposed task decision can be accepted")
            now = _store_host._now()
            connection.execute(
                """UPDATE agent_v2_task_decisions SET status = 'superseded',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND status = 'accepted'
                  AND decision_id != ?
                  AND ((item_id IS NULL AND ? IS NULL) OR item_id = ?)""",
                (now, self.project_id, task_id, decision_id, current["item_id"], current["item_id"]),
            )
            updated = connection.execute(
                """UPDATE agent_v2_task_decisions SET status = 'accepted', accepted_at = ?,
                    accept_request_id = ?, accept_request_hash = ?, stale_reason = '',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND decision_id = ?
                  AND version = ? AND status = 'proposed'""",
                (now, request_id, request_hash, now, self.project_id, task_id, decision_id, expected_version),
            )
            if int(updated.rowcount or 0) != 1:
                raise _store_host.AgentConflict("task decision version precondition failed")
            accepted = connection.execute(
                "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND decision_id = ?",
                (self.project_id, decision_id),
            ).fetchone()
            if accepted is None:
                raise _store_host.AgentConflict("accepted task decision was not persisted")
            return self._task_decision_public(accepted), True
