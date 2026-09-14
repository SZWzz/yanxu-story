"""Durable storage for logical Agent Runtime runs and attempts.

The existing ``agent_messages`` tables are product conversation data. This
store keeps the separate, lossless PydanticAI protocol history and the server
side facts needed to resume a run safely after approval, refresh or restart.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
import sqlite3
import uuid
from typing import Any, Iterable, Mapping

from pydantic import TypeAdapter
from pydantic_ai.messages import ModelMessagesTypeAdapter
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolApproved, ToolDenied

from .agent_events import AgentEvent, event_from_row, sanitize_payload
from .agent_policy import normalized_arguments_hash
from .story_state import StoryStateError, StoryStateStore


RUN_STATUSES = frozenset(
    {
        "queued",
        "running",
        "waiting_approval",
        "succeeded",
        "failed",
        "cancel_requested",
        "canceled",
        "outcome_unknown",
    }
)
ATTEMPT_STATUSES = frozenset(
    {"queued", "running", "succeeded", "completed", "failed", "canceled", "outcome_unknown"}
)
APPROVAL_STATUSES = frozenset({"pending", "approved", "rejected", "expired"})
APPROVAL_TTL_SECONDS = 20 * 60
OPERATION_STATUSES = frozenset(
    {"planned", "db_applied", "document_applied", "committed", "failed", "outcome_unknown"}
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _future(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=max(1, int(seconds)))).isoformat(
        timespec="microseconds"
    )


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _parse(value: str | None, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _hash(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _pydantic_history_json(history: Any) -> str:
    if history is None:
        return "[]"
    if isinstance(history, str):
        history = ModelMessagesTypeAdapter.validate_json(history)
    elif isinstance(history, (bytes, bytearray)):
        history = ModelMessagesTypeAdapter.validate_json(bytes(history))
    return ModelMessagesTypeAdapter.dump_json(history).decode("utf-8")


def _deferred_json(value: Any, adapter: TypeAdapter[Any]) -> str:
    if value is None:
        return "{}"
    if isinstance(value, str):
        value = adapter.validate_json(value)
    elif isinstance(value, (bytes, bytearray)):
        value = adapter.validate_json(bytes(value))
    return adapter.dump_json(value).decode("utf-8")


def _error_json(error: Any) -> str | None:
    if error is None:
        return None
    if isinstance(error, Mapping):
        code = str(error.get("code") or "agent_runtime_error")[:120]
        message = str(error.get("message") or "Agent Runtime failed")[:1_000]
        return _json({"code": code, "message": message})
    return _json({"code": "agent_runtime_error", "message": str(error)[:1_000]})


class RuntimeStoreError(StoryStateError):
    """Safe, machine-readable runtime persistence error."""

    def __init__(self, message: str, code: str = "agent_runtime_error", status: int = 400) -> None:
        self.code = code
        self.status = status
        super().__init__(message)


@dataclass(frozen=True)
class ClaimedAttempt:
    attempt: dict[str, Any]
    lease_token: str


class AgentRuntimeStore:
    """Project-aware runtime tables backed by the existing StoryIDE SQLite file."""

    _deferred_request_adapter = TypeAdapter(DeferredToolRequests)
    _deferred_result_adapter = TypeAdapter(DeferredToolResults)

    def __init__(self, store: StoryStateStore) -> None:
        self.store = store
        self._initialize()

    def _initialize(self) -> None:
        with self.store._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS agent_runs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    user_message_id TEXT,
                    user_prompt TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    runtime TEXT NOT NULL DEFAULT 'pydanticai',
                    conversation_id TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    requested_reasoning_effort TEXT NOT NULL DEFAULT 'none',
                    effective_reasoning_effort TEXT NOT NULL DEFAULT 'none',
                    reasoning_fallback TEXT,
                    context_fingerprint TEXT NOT NULL DEFAULT '',
                    context_snapshot_json TEXT NOT NULL DEFAULT '{}',
                    current_attempt_no INTEGER NOT NULL DEFAULT 0,
                    model_request_count INTEGER NOT NULL DEFAULT 0,
                    tool_call_count INTEGER NOT NULL DEFAULT 0,
                    active_elapsed_ms INTEGER NOT NULL DEFAULT 0,
                    request_payload_hash TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT,
                    error_json TEXT
                );
                CREATE TABLE IF NOT EXISTS agent_run_attempts (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    attempt_no INTEGER NOT NULL,
                    trigger TEXT NOT NULL,
                    pydantic_run_id TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL,
                    base_history_json TEXT NOT NULL DEFAULT '[]',
                    message_history_json TEXT NOT NULL DEFAULT '[]',
                    deferred_requests_json TEXT NOT NULL DEFAULT '{}',
                    deferred_results_json TEXT NOT NULL DEFAULT '{}',
                    usage_json TEXT NOT NULL DEFAULT '{}',
                    worker_id TEXT,
                    lease_token TEXT,
                    lease_expires_at TEXT,
                    started_at TEXT,
                    completed_at TEXT,
                    error_json TEXT,
                    approval_batch_id TEXT,
                    UNIQUE(run_id, attempt_no)
                );
                CREATE TABLE IF NOT EXISTS agent_events (
                    run_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    project_id TEXT NOT NULL,
                    attempt_id TEXT,
                    schema_version INTEGER NOT NULL DEFAULT 1,
                    type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(run_id, sequence)
                );
                CREATE TABLE IF NOT EXISTS agent_event_sequences (
                    run_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    next_sequence INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS agent_approvals (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    attempt_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    tool_call_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    args_hash TEXT NOT NULL,
                    proposal_id TEXT,
                    batch_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    version INTEGER NOT NULL DEFAULT 1,
                    preview_json TEXT NOT NULL DEFAULT '{}',
                    decision_json TEXT,
                    idempotency_key TEXT,
                    decided_by TEXT,
                    created_at TEXT NOT NULL,
                    expires_at TEXT,
                    resolved_at TEXT,
                    resume_attempt_id TEXT,
                    UNIQUE(run_id, tool_call_id)
                );
                CREATE TABLE IF NOT EXISTS agent_operations (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    run_id TEXT,
                    approval_id TEXT,
                    proposal_id TEXT,
                    tool_call_id TEXT,
                    kind TEXT NOT NULL,
                    args_hash TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    status TEXT NOT NULL,
                    before_json TEXT NOT NULL DEFAULT '{}',
                    progress_json TEXT NOT NULL DEFAULT '{}',
                    after_json TEXT NOT NULL DEFAULT '{}',
                    error_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT,
                    UNIQUE(project_id, idempotency_key)
                );
                CREATE TABLE IF NOT EXISTS agent_runtime_requests (
                    project_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(project_id, request_id)
                );
                CREATE INDEX IF NOT EXISTS idx_agent_runs_project_session_created
                    ON agent_runs(project_id, session_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_agent_attempts_project_run_no
                    ON agent_run_attempts(project_id, run_id, attempt_no);
                CREATE INDEX IF NOT EXISTS idx_agent_events_project_run_sequence
                    ON agent_events(project_id, run_id, sequence);
                CREATE INDEX IF NOT EXISTS idx_agent_approvals_project_run_batch
                    ON agent_approvals(project_id, run_id, batch_id, status);
                CREATE INDEX IF NOT EXISTS idx_agent_operations_project_created
                    ON agent_operations(project_id, created_at DESC);
                """
            )
            run_columns = {row[1] for row in connection.execute("PRAGMA table_info(agent_runs)")}
            if "user_prompt" not in run_columns:
                connection.execute("ALTER TABLE agent_runs ADD COLUMN user_prompt TEXT NOT NULL DEFAULT ''")
            if "context_snapshot_json" not in run_columns:
                connection.execute("ALTER TABLE agent_runs ADD COLUMN context_snapshot_json TEXT NOT NULL DEFAULT '{}'")
            sequence_columns = {row[1] for row in connection.execute("PRAGMA table_info(agent_event_sequences)")}
            if "project_id" not in sequence_columns:
                connection.execute(
                    "ALTER TABLE agent_event_sequences ADD COLUMN project_id TEXT NOT NULL DEFAULT ''"
                )
                connection.execute(
                    """
                    UPDATE agent_event_sequences
                    SET project_id = COALESCE(
                        (SELECT project_id FROM agent_runs WHERE agent_runs.id = agent_event_sequences.run_id),
                        ''
                    )
                    WHERE project_id = ''
                    """
                )
            approval_columns = {row[1] for row in connection.execute("PRAGMA table_info(agent_approvals)")}
            if "expires_at" not in approval_columns:
                connection.execute("ALTER TABLE agent_approvals ADD COLUMN expires_at TEXT")

    @staticmethod
    def encode_history(history: Any) -> str:
        return _pydantic_history_json(history)

    @staticmethod
    def decode_history(history_json: str | bytes | None) -> list[Any]:
        return list(ModelMessagesTypeAdapter.validate_json(history_json or "[]"))

    @classmethod
    def encode_deferred_requests(cls, requests: Any) -> str:
        if requests is None:
            return "{}"
        return _deferred_json(requests, cls._deferred_request_adapter)

    @classmethod
    def decode_deferred_requests(cls, value: str | bytes | None) -> DeferredToolRequests | None:
        if not value or value in {"{}", b"{}"}:
            return None
        return cls._deferred_request_adapter.validate_json(value)

    @classmethod
    def encode_deferred_results(cls, results: Any) -> str:
        if results is None:
            return "{}"
        return _deferred_json(results, cls._deferred_result_adapter)

    @classmethod
    def decode_deferred_results(cls, value: str | bytes | None) -> DeferredToolResults | None:
        if not value or value in {"{}", b"{}"}:
            return None
        return cls._deferred_result_adapter.validate_json(value)

    @staticmethod
    def _row(row: sqlite3.Row | Mapping[str, Any] | None) -> dict[str, Any] | None:
        return dict(row) if row is not None else None

    @staticmethod
    def _decode_json_columns(item: dict[str, Any], columns: Iterable[str]) -> dict[str, Any]:
        for column in columns:
            if column in item and item[column] is not None:
                item[column.removesuffix("_json")] = _parse(item[column], {})
        return item

    def _require_session(self, connection: sqlite3.Connection, project_id: str, session_id: str) -> None:
        row = connection.execute(
            "SELECT 1 FROM agent_sessions WHERE id = ? AND project_id = ?",
            (str(session_id), str(project_id)),
        ).fetchone()
        if row is None:
            raise RuntimeStoreError("agent session not found", "agent_session_not_found", 404)

    def _require_run(self, connection: sqlite3.Connection, project_id: str, run_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM agent_runs WHERE id = ? AND project_id = ?",
            (str(run_id), str(project_id)),
        ).fetchone()
        if row is None:
            raise RuntimeStoreError("agent runtime run not found", "agent_run_not_found", 404)
        return row

    def _next_sequence(self, connection: sqlite3.Connection, run_id: str, project_id: str) -> int:
        row = connection.execute(
            "SELECT next_sequence FROM agent_event_sequences WHERE run_id = ? AND project_id = ?",
            (run_id, project_id),
        ).fetchone()
        if row is None:
            sequence = 1
            connection.execute(
                "INSERT INTO agent_event_sequences (run_id, project_id, next_sequence) VALUES (?, ?, ?)",
                (run_id, project_id, 2),
            )
        else:
            sequence = int(row[0])
            connection.execute(
                "UPDATE agent_event_sequences SET next_sequence = ? WHERE run_id = ? AND project_id = ?",
                (sequence + 1, run_id, project_id),
            )
        return sequence

    def _append_event_locked(
        self,
        connection: sqlite3.Connection,
        *,
        run_id: str,
        project_id: str,
        event_type: str,
        status: str,
        payload: Mapping[str, Any] | None = None,
        attempt_id: str | None = None,
    ) -> dict[str, Any]:
        sequence = self._next_sequence(connection, run_id, project_id)
        created_at = _now()
        safe_payload = sanitize_payload(event_type, payload)
        connection.execute(
            """
            INSERT INTO agent_events
            (run_id, sequence, project_id, attempt_id, schema_version, type, status, payload_json, created_at)
            VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?)
            """,
            (run_id, sequence, project_id, attempt_id, event_type, status, _json(safe_payload), created_at),
        )
        return AgentEvent(
            run_id=run_id,
            project_id=project_id,
            sequence=sequence,
            attempt_id=attempt_id,
            type=event_type,
            status=status,
            payload=safe_payload,
            created_at=created_at,
        ).to_dict()

    def append_event(
        self,
        *,
        project_id: str,
        run_id: str,
        event_type: str,
        status: str,
        payload: Mapping[str, Any] | None = None,
        attempt_id: str | None = None,
    ) -> dict[str, Any]:
        with self.store._connect() as connection:
            self._require_run(connection, project_id, run_id)
            connection.execute("BEGIN IMMEDIATE")
            return self._append_event_locked(
                connection,
                run_id=run_id,
                project_id=project_id,
                event_type=event_type,
                status=status,
                payload=payload,
                attempt_id=attempt_id,
            )

    def create_logical_run(
        self,
        *,
        project_id: str,
        session_id: str,
        prompt: str,
        request_id: str | None = None,
        runtime: str = "pydanticai",
        provider: str = "",
        model: str = "",
        requested_reasoning_effort: str = "none",
        effective_reasoning_effort: str = "none",
        reasoning_fallback: str | None = None,
        context_fingerprint: str = "",
        context_snapshot: Mapping[str, Any] | None = None,
        user_message_id: str | None = None,
        base_history_json: Any = None,
    ) -> dict[str, Any]:
        project_id = str(project_id or "").strip()
        session_id = str(session_id or "").strip()
        prompt = str(prompt or "")
        if not project_id or not session_id or not prompt.strip():
            raise RuntimeStoreError("project_id, session_id and prompt are required")
        payload_hash = _hash(
            {
                "project_id": project_id,
                "session_id": session_id,
                "prompt": prompt,
                "runtime": runtime,
                "provider": provider,
                "model": model,
                "requested_reasoning_effort": requested_reasoning_effort,
                "context_fingerprint": context_fingerprint,
                "context_snapshot": dict(context_snapshot or {}),
            }
        )
        history = _pydantic_history_json(base_history_json) if base_history_json is not None else None
        now = _now()
        run_id = _id("agent_run")
        attempt_id = _id("agent_attempt")
        pydantic_run_id = f"pydantic_{uuid.uuid4().hex}"
        conversation_id = f"agent-session:{session_id}"
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_session(connection, project_id, session_id)
            if request_id:
                previous = connection.execute(
                    "SELECT payload_hash, run_id FROM agent_runtime_requests WHERE project_id = ? AND request_id = ?",
                    (project_id, str(request_id)),
                ).fetchone()
                if previous is not None:
                    if previous["payload_hash"] != payload_hash:
                        raise RuntimeStoreError("request idempotency conflict", "idempotency_conflict", 409)
                    existing = self._require_run(connection, project_id, previous["run_id"])
                    existing_attempt = connection.execute(
                        "SELECT * FROM agent_run_attempts WHERE run_id = ? AND attempt_no = 1",
                        (previous["run_id"],),
                    ).fetchone()
                    events = connection.execute(
                        "SELECT * FROM agent_events WHERE run_id = ? ORDER BY sequence",
                        (previous["run_id"],),
                    ).fetchall()
                    return {
                        "run": self._row(existing),
                        "attempt": self._row(existing_attempt),
                        "event": event_from_row(events[0]) if events else None,
                        "idempotent_replay": True,
                    }
            if history is None:
                history = self._latest_safe_history_locked(connection, project_id, session_id)
            connection.execute(
                """
                INSERT INTO agent_runs
                (id, project_id, session_id, user_message_id, status, runtime, conversation_id,
                 user_prompt, provider, model, requested_reasoning_effort, effective_reasoning_effort,
                 reasoning_fallback, context_fingerprint, context_snapshot_json,
                 current_attempt_no, request_payload_hash, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    run_id,
                    project_id,
                    session_id,
                    user_message_id,
                    runtime,
                    conversation_id,
                    prompt,
                    provider,
                    model,
                    str(requested_reasoning_effort or "none"),
                    str(effective_reasoning_effort or "none"),
                    reasoning_fallback,
                    context_fingerprint,
                    _json(dict(context_snapshot or {})),
                    payload_hash,
                    now,
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO agent_run_attempts
                (id, run_id, project_id, attempt_no, trigger, pydantic_run_id, status,
                 base_history_json, message_history_json)
                VALUES (?, ?, ?, 1, 'initial', ?, 'queued', ?, ?)
                """,
                (attempt_id, run_id, project_id, pydantic_run_id, history, history),
            )
            connection.execute(
                "INSERT INTO agent_event_sequences (run_id, project_id, next_sequence) VALUES (?, ?, 1)",
                (run_id, project_id),
            )
            event = self._append_event_locked(
                connection,
                run_id=run_id,
                project_id=project_id,
                attempt_id=attempt_id,
                event_type="run_queued",
                status="queued",
                payload={"request_id": str(request_id or ""), "attempt_no": 1},
            )
            if request_id:
                connection.execute(
                    """
                    INSERT INTO agent_runtime_requests
                    (project_id, request_id, payload_hash, run_id, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (project_id, str(request_id), payload_hash, run_id, now),
                )
            run = connection.execute("SELECT * FROM agent_runs WHERE id = ?", (run_id,)).fetchone()
            attempt = connection.execute("SELECT * FROM agent_run_attempts WHERE id = ?", (attempt_id,)).fetchone()
        return {
            "run": self._row(run),
            "attempt": self._row(attempt),
            "event": event,
            "idempotent_replay": False,
        }

    create_run = create_logical_run

    def request_run(self, *, project_id: str, request_id: str) -> dict[str, Any] | None:
        """Look up a request id without reconstructing or trusting browser history."""

        with self.store._connect() as connection:
            row = connection.execute(
                """
                SELECT r.* FROM agent_runtime_requests q
                JOIN agent_runs r ON r.id = q.run_id AND r.project_id = q.project_id
                WHERE q.project_id = ? AND q.request_id = ?
                """,
                (project_id, str(request_id)),
            ).fetchone()
        return self._row(row)

    def attach_user_message(self, *, project_id: str, run_id: str, message_id: str) -> None:
        with self.store._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_runs SET user_message_id = ?, updated_at = ?
                WHERE id = ? AND project_id = ? AND (user_message_id IS NULL OR user_message_id = '')
                """,
                (str(message_id), _now(), str(run_id), project_id),
            )
            if cursor.rowcount != 1:
                raise RuntimeStoreError("agent runtime run not found", "agent_run_not_found", 404)

    def _latest_safe_history_locked(
        self, connection: sqlite3.Connection, project_id: str, session_id: str
    ) -> str:
        row = connection.execute(
            """
            SELECT a.message_history_json
            FROM agent_run_attempts a
            JOIN agent_runs r ON r.id = a.run_id AND r.project_id = a.project_id
            WHERE a.project_id = ? AND r.session_id = ?
              AND r.status = 'succeeded'
              AND a.status IN ('succeeded', 'completed')
              AND a.message_history_json IS NOT NULL
            ORDER BY a.completed_at DESC, a.attempt_no DESC, a.id DESC
            LIMIT 1
            """,
            (project_id, session_id),
        ).fetchone()
        if row is None:
            return "[]"
        return _pydantic_history_json(row[0])

    def latest_safe_history(self, *, project_id: str, session_id: str) -> str:
        with self.store._connect() as connection:
            self._require_session(connection, project_id, session_id)
            return self._latest_safe_history_locked(connection, project_id, session_id)

    def create_attempt(
        self,
        *,
        project_id: str,
        run_id: str,
        trigger: str,
        base_history_json: Any,
        deferred_results_json: Any = None,
        approval_batch_id: str | None = None,
    ) -> dict[str, Any]:
        if trigger not in {"initial", "approval_resume", "retry", "reconcile"}:
            raise RuntimeStoreError("unsupported attempt trigger")
        base_history = _pydantic_history_json(base_history_json)
        deferred_results = self.encode_deferred_results(deferred_results_json)
        attempt_id = _id("agent_attempt")
        pydantic_run_id = f"pydantic_{uuid.uuid4().hex}"
        now = _now()
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            run = self._require_run(connection, project_id, run_id)
            active = connection.execute(
                """
                SELECT 1 FROM agent_run_attempts
                WHERE run_id = ? AND project_id = ? AND status IN ('queued', 'running')
                LIMIT 1
                """,
                (run_id, project_id),
            ).fetchone()
            if active is not None:
                raise RuntimeStoreError("logical run already has an active attempt", "active_attempt", 409)
            attempt_no = int(run["current_attempt_no"]) + 1
            connection.execute(
                """
                INSERT INTO agent_run_attempts
                (id, run_id, project_id, attempt_no, trigger, pydantic_run_id, status,
                 base_history_json, message_history_json, deferred_results_json, approval_batch_id)
                VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?)
                """,
                (
                    attempt_id,
                    run_id,
                    project_id,
                    attempt_no,
                    trigger,
                    pydantic_run_id,
                    base_history,
                    base_history,
                    deferred_results,
                    approval_batch_id,
                ),
            )
            connection.execute(
                "UPDATE agent_runs SET current_attempt_no = ?, status = 'queued', updated_at = ? WHERE id = ? AND project_id = ?",
                (attempt_no, now, run_id, project_id),
            )
            self._append_event_locked(
                connection,
                run_id=run_id,
                project_id=project_id,
                attempt_id=attempt_id,
                event_type="run_queued",
                status="queued",
                payload={"attempt_no": attempt_no},
            )
            row = connection.execute(
                "SELECT * FROM agent_run_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, project_id),
            ).fetchone()
        return self._row(row) or {}

    def retry_attempt(self, *, project_id: str, run_id: str) -> dict[str, Any]:
        with self.store._connect() as connection:
            run = self._require_run(connection, project_id, run_id)
            previous = connection.execute(
                "SELECT * FROM agent_run_attempts WHERE run_id = ? AND project_id = ? ORDER BY attempt_no DESC LIMIT 1",
                (run_id, project_id),
            ).fetchone()
            if previous is None:
                raise RuntimeStoreError("agent attempt not found", "agent_attempt_not_found", 404)
            if run["status"] == "outcome_unknown":
                raise RuntimeStoreError("outcome_unknown requires reconciliation", "outcome_unknown", 409)
            base_history = previous["base_history_json"]
        return self.create_attempt(
            project_id=project_id,
            run_id=run_id,
            trigger="retry",
            base_history_json=base_history,
        )

    def get_run(self, run_id: str, *, project_id: str) -> dict[str, Any] | None:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_runs WHERE id = ? AND project_id = ?",
                (str(run_id), str(project_id)),
            ).fetchone()
            if row is None:
                return None
            item = self._row(row) or {}
            item["error"] = _parse(item.pop("error_json", None), None)
            attempts = connection.execute(
                "SELECT * FROM agent_run_attempts WHERE run_id = ? AND project_id = ? ORDER BY attempt_no",
                (str(run_id), str(project_id)),
            ).fetchall()
        item["attempts"] = [self._row(attempt) for attempt in attempts]
        return item

    def list_runs(self, *, project_id: str, session_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """List the durable logical runs for one project-scoped session."""

        bounded_limit = max(1, min(int(limit), 200))
        with self.store._connect() as connection:
            self._require_session(connection, project_id, session_id)
            rows = connection.execute(
                """
                SELECT id FROM agent_runs
                WHERE project_id = ? AND session_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (project_id, session_id, bounded_limit),
            ).fetchall()
        return [self.get_run(str(row["id"]), project_id=project_id) or {} for row in rows]

    def get_attempt(self, attempt_id: str, *, project_id: str) -> dict[str, Any] | None:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_run_attempts WHERE id = ? AND project_id = ?",
                (str(attempt_id), str(project_id)),
            ).fetchone()
        return self._row(row)

    def complete_attempt(
        self,
        *,
        project_id: str,
        attempt_id: str,
        status: str,
        message_history: Any = None,
        deferred_requests: Any = None,
        deferred_results: Any = None,
        usage: Mapping[str, Any] | None = None,
        error: Any = None,
        lease_token: str | None = None,
    ) -> dict[str, Any]:
        if status not in ATTEMPT_STATUSES:
            raise RuntimeStoreError("unsupported attempt status")
        history = _pydantic_history_json(message_history) if message_history is not None else None
        requests = self.encode_deferred_requests(deferred_requests)
        results = self.encode_deferred_results(deferred_results)
        now = _now()
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM agent_run_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, project_id),
            ).fetchone()
            if row is None:
                raise RuntimeStoreError("agent attempt not found", "agent_attempt_not_found", 404)
            if str(row["status"] or "") == "outcome_unknown":
                raise RuntimeStoreError(
                    "outcome_unknown attempt requires reconciliation",
                    "outcome_unknown",
                    409,
                )
            if lease_token is not None:
                self._assert_live_attempt_lease_locked(
                    connection,
                    project_id=project_id,
                    attempt_id=attempt_id,
                    lease_token=lease_token,
                )
            where = "id = ? AND project_id = ? AND status <> 'outcome_unknown'"
            params: list[Any] = [
                status,
                history,
                requests,
                results,
                _json(dict(usage or {})),
                _error_json(error),
                now,
            ]
            if lease_token is not None:
                where += " AND status = 'running' AND lease_token = ?"
            params.extend([attempt_id, project_id])
            if lease_token is not None:
                params.append(lease_token)
            cursor = connection.execute(
                f"""
                UPDATE agent_run_attempts
                SET status = ?, message_history_json = COALESCE(?, message_history_json),
                    deferred_requests_json = ?, deferred_results_json = ?, usage_json = ?,
                    error_json = ?, completed_at = ?, lease_token = NULL, lease_expires_at = NULL
                WHERE {where}
                """,
                params,
            )
            if cursor.rowcount != 1:
                raise RuntimeStoreError(
                    "agent attempt lease is no longer valid",
                    "attempt_lease_lost",
                    409,
                )
            updated = connection.execute(
                "SELECT * FROM agent_run_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, project_id),
            ).fetchone()
        return self._row(updated) or {}

    @staticmethod
    def _product_message(row: sqlite3.Row | Mapping[str, Any] | None) -> dict[str, Any]:
        if row is None:
            return {}
        item = dict(row)
        item["content"] = _parse(item.pop("content_json", "{}"), {})
        item["context_snapshot"] = _parse(item.pop("context_snapshot_json", "{}"), {})
        return item

    def _assert_live_attempt_lease_locked(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        attempt_id: str,
        lease_token: str,
    ) -> sqlite3.Row:
        row = connection.execute(
            """
            SELECT * FROM agent_run_attempts
            WHERE id = ? AND project_id = ? AND status = 'running' AND lease_token = ?
            """,
            (attempt_id, project_id, lease_token),
        ).fetchone()
        if row is None:
            raise RuntimeStoreError(
                "agent attempt lease is no longer valid",
                "attempt_lease_lost",
                409,
            )
        try:
            expires_at = datetime.fromisoformat(str(row["lease_expires_at"]))
        except (TypeError, ValueError):
            raise RuntimeStoreError(
                "agent attempt lease is no longer valid",
                "attempt_lease_lost",
                409,
            )
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            raise RuntimeStoreError(
                "agent attempt lease is no longer valid",
                "attempt_lease_lost",
                409,
            )
        return row

    def finalize_success(
        self,
        *,
        project_id: str,
        run_id: str,
        attempt_id: str,
        lease_token: str,
        session_id: str,
        output: str,
        message_history: Any,
        context_snapshot: Mapping[str, Any] | None = None,
        deferred_results: Any = None,
        usage: Mapping[str, Any] | None = None,
        active_elapsed_ms: int = 0,
    ) -> dict[str, Any]:
        """Atomically publish a successful attempt and its product message.

        The lease check, attempt/run terminal state, assistant message and
        final event share one SQLite transaction. A worker that lost its lease
        cannot manufacture a later success after recovery marked the outcome
        unknown.
        """

        history = _pydantic_history_json(message_history)
        results = self.encode_deferred_results(deferred_results)
        usage_dict = dict(usage or {})
        now = _now()
        output_text = str(output or "")
        message_id = _id("agent_msg")
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            run = self._require_run(connection, project_id, run_id)
            self._assert_live_attempt_lease_locked(
                connection,
                project_id=project_id,
                attempt_id=attempt_id,
                lease_token=lease_token,
            )
            if str(run["session_id"]) != str(session_id):
                raise RuntimeStoreError("agent session does not match runtime run", "agent_session_mismatch", 409)
            session = connection.execute(
                "SELECT 1 FROM agent_sessions WHERE id = ? AND project_id = ?",
                (session_id, project_id),
            ).fetchone()
            if session is None:
                raise RuntimeStoreError("agent session not found", "agent_session_not_found", 404)
            content = {
                "type": "text",
                "text": output_text,
                "runtime": "pydanticai",
                "run_id": run_id,
            }
            connection.execute(
                """
                INSERT INTO agent_messages
                (id, project_id, session_id, role, content_json, context_snapshot_json, created_at)
                VALUES (?, ?, ?, 'assistant', ?, ?, ?)
                """,
                (
                    message_id,
                    project_id,
                    session_id,
                    _json(content),
                    _json(dict(context_snapshot or {})),
                    now,
                ),
            )
            connection.execute(
                "UPDATE agent_sessions SET updated_at = ? WHERE id = ? AND project_id = ?",
                (now, session_id, project_id),
            )
            attempt_cursor = connection.execute(
                """
                UPDATE agent_run_attempts
                SET status = 'succeeded', message_history_json = ?, deferred_results_json = ?,
                    usage_json = ?, error_json = NULL, completed_at = ?,
                    lease_token = NULL, lease_expires_at = NULL
                WHERE id = ? AND run_id = ? AND project_id = ?
                  AND status = 'running' AND lease_token = ?
                """,
                (
                    history,
                    results,
                    _json(usage_dict),
                    now,
                    attempt_id,
                    run_id,
                    project_id,
                    lease_token,
                ),
            )
            if attempt_cursor.rowcount != 1:
                raise RuntimeStoreError("agent attempt lease is no longer valid", "attempt_lease_lost", 409)
            run_cursor = connection.execute(
                """
                UPDATE agent_runs
                SET status = 'succeeded', updated_at = ?, completed_at = ?, error_json = NULL,
                    active_elapsed_ms = ?, model_request_count = ?, tool_call_count = ?
                WHERE id = ? AND project_id = ?
                  AND status IN ('queued', 'running', 'cancel_requested')
                """,
                (
                    now,
                    now,
                    max(0, int(active_elapsed_ms)),
                    max(0, int(usage_dict.get("requests") or run["model_request_count"] or 0)),
                    max(0, int(usage_dict.get("tool_calls") or run["tool_call_count"] or 0)),
                    run_id,
                    project_id,
                ),
            )
            if run_cursor.rowcount != 1:
                raise RuntimeStoreError("agent runtime run cannot be finalized", "run_transition_conflict", 409)
            event = self._append_event_locked(
                connection,
                run_id=run_id,
                project_id=project_id,
                attempt_id=attempt_id,
                event_type="final_message",
                status="succeeded",
                payload={
                    "message_id": message_id,
                    "content_summary": output_text[:1_000],
                    "content_length": len(output_text),
                },
            )
            updated_attempt = connection.execute(
                "SELECT * FROM agent_run_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, project_id),
            ).fetchone()
            updated_run = connection.execute(
                "SELECT * FROM agent_runs WHERE id = ? AND project_id = ?",
                (run_id, project_id),
            ).fetchone()
            message = connection.execute(
                "SELECT * FROM agent_messages WHERE id = ? AND project_id = ?",
                (message_id, project_id),
            ).fetchone()
        return {
            "run": self._row(updated_run) or {},
            "attempt": self._row(updated_attempt) or {},
            "message": self._product_message(message),
            "event": event,
        }

    def finalize_failure(
        self,
        *,
        project_id: str,
        run_id: str,
        attempt_id: str,
        lease_token: str,
        status: str,
        error: Mapping[str, Any],
        active_elapsed_ms: int = 0,
    ) -> dict[str, Any]:
        """Atomically publish failed/canceled attempt and its terminal event."""

        if status not in {"failed", "canceled"}:
            raise RuntimeStoreError("unsupported terminal failure status")
        now = _now()
        error_dict = dict(error or {})
        event_type = "run_canceled" if status == "canceled" else "run_failed"
        payload = (
            {"reason": str(error_dict.get("message") or "run canceled")}
            if status == "canceled"
            else {
                "code": str(error_dict.get("code") or "provider_failed"),
                "message": str(error_dict.get("message") or "Agent Runtime failed"),
                "retryable": bool(error_dict.get("retryable", False)),
            }
        )
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_run(connection, project_id, run_id)
            self._assert_live_attempt_lease_locked(
                connection,
                project_id=project_id,
                attempt_id=attempt_id,
                lease_token=lease_token,
            )
            attempt_cursor = connection.execute(
                """
                UPDATE agent_run_attempts
                SET status = ?, error_json = ?, completed_at = ?,
                    lease_token = NULL, lease_expires_at = NULL
                WHERE id = ? AND run_id = ? AND project_id = ?
                  AND status = 'running' AND lease_token = ?
                """,
                (
                    status,
                    _error_json(error_dict),
                    now,
                    attempt_id,
                    run_id,
                    project_id,
                    lease_token,
                ),
            )
            if attempt_cursor.rowcount != 1:
                raise RuntimeStoreError("agent attempt lease is no longer valid", "attempt_lease_lost", 409)
            run_cursor = connection.execute(
                """
                UPDATE agent_runs
                SET status = ?, error_json = ?, updated_at = ?, completed_at = ?, active_elapsed_ms = ?
                WHERE id = ? AND project_id = ?
                  AND status IN ('queued', 'running', 'cancel_requested')
                """,
                (
                    status,
                    _error_json(error_dict),
                    now,
                    now,
                    max(0, int(active_elapsed_ms)),
                    run_id,
                    project_id,
                ),
            )
            if run_cursor.rowcount != 1:
                raise RuntimeStoreError("agent runtime run cannot be finalized", "run_transition_conflict", 409)
            event = self._append_event_locked(
                connection,
                run_id=run_id,
                project_id=project_id,
                attempt_id=attempt_id,
                event_type=event_type,
                status=status,
                payload=payload,
            )
            updated_attempt = connection.execute(
                "SELECT * FROM agent_run_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, project_id),
            ).fetchone()
            updated_run = connection.execute(
                "SELECT * FROM agent_runs WHERE id = ? AND project_id = ?",
                (run_id, project_id),
            ).fetchone()
        return {
            "run": self._row(updated_run) or {},
            "attempt": self._row(updated_attempt) or {},
            "event": event,
        }

    def complete_deferred_attempt(
        self,
        *,
        project_id: str,
        run_id: str,
        attempt_id: str,
        lease_token: str,
        message_history: Any,
        deferred_requests: DeferredToolRequests,
        deferred_results: Any = None,
        usage: Mapping[str, Any] | None = None,
        active_elapsed_ms: int = 0,
        previews: Mapping[str, Mapping[str, Any]] | None = None,
        proposal_ids: Mapping[str, str] | None = None,
        idempotency_keys: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        """Atomically close a deferred attempt and publish its approval batch.

        The PydanticAI stream has already produced its terminal result before
        this method is called.  The attempt history, logical-run status,
        approval rows, and ``approval_required`` events nevertheless commit as
        one SQLite transaction, so a crash cannot leave an approvable orphan.
        """

        if not isinstance(deferred_requests, DeferredToolRequests):
            raise RuntimeStoreError("deferred requests are invalid", "invalid_model_output", 502)
        history = _pydantic_history_json(message_history)
        requests_json = self.encode_deferred_requests(deferred_requests)
        results_json = self.encode_deferred_results(deferred_results)
        now = _now()
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            run = self._require_run(connection, project_id, run_id)
            row = connection.execute(
                "SELECT * FROM agent_run_attempts WHERE id = ? AND run_id = ? AND project_id = ?",
                (attempt_id, run_id, project_id),
            ).fetchone()
            if row is None:
                raise RuntimeStoreError("agent attempt not found", "agent_attempt_not_found", 404)
            if str(row["status"]) != "running" or str(row["lease_token"] or "") != str(lease_token):
                raise RuntimeStoreError("agent attempt lease is no longer valid", "attempt_lease_lost", 409)
            try:
                lease_expires_at = datetime.fromisoformat(str(row["lease_expires_at"]))
            except (TypeError, ValueError):
                raise RuntimeStoreError("agent attempt lease is no longer valid", "attempt_lease_lost", 409)
            if lease_expires_at.tzinfo is None:
                lease_expires_at = lease_expires_at.replace(tzinfo=timezone.utc)
            if lease_expires_at <= datetime.now(timezone.utc):
                raise RuntimeStoreError("agent attempt lease is no longer valid", "attempt_lease_lost", 409)

            connection.execute(
                """
                UPDATE agent_run_attempts
                SET status = 'completed', message_history_json = ?,
                    deferred_requests_json = ?, deferred_results_json = ?, usage_json = ?,
                    error_json = NULL, completed_at = ?, lease_token = NULL, lease_expires_at = NULL
                WHERE id = ? AND run_id = ? AND project_id = ? AND status = 'running' AND lease_token = ?
                """,
                (
                    history,
                    requests_json,
                    results_json,
                    _json(dict(usage or {})),
                    now,
                    attempt_id,
                    run_id,
                    project_id,
                    lease_token,
                ),
            )
            connection.execute(
                """
                UPDATE agent_runs
                SET status = 'waiting_approval', updated_at = ?, error_json = NULL,
                    active_elapsed_ms = ?, model_request_count = ?, tool_call_count = ?
                WHERE id = ? AND project_id = ?
                """,
                (
                    now,
                    max(0, int(active_elapsed_ms)),
                    max(0, int((usage or {}).get("requests") or run["model_request_count"] or 0)),
                    max(0, int((usage or {}).get("tool_calls") or run["tool_call_count"] or 0)),
                    run_id,
                    project_id,
                ),
            )
            approvals = self._create_approval_batch_locked(
                connection,
                project_id=project_id,
                run_id=run_id,
                attempt_id=attempt_id,
                requests=deferred_requests,
                previews=previews,
                proposal_ids=proposal_ids,
                idempotency_keys=idempotency_keys,
                now=now,
            )
            batch_id = str(approvals[0]["batch_id"]) if approvals else None
            connection.execute(
                "UPDATE agent_run_attempts SET approval_batch_id = ? WHERE id = ? AND project_id = ?",
                (batch_id, attempt_id, project_id),
            )
            events: list[dict[str, Any]] = []
            for approval in approvals:
                preview = _parse(approval.get("preview_json"), {})
                events.append(
                    self._append_event_locked(
                        connection,
                        run_id=run_id,
                        project_id=project_id,
                        attempt_id=attempt_id,
                        event_type="approval_required",
                        status="pending",
                        payload={
                            "approval_id": approval["id"],
                            "batch_id": approval["batch_id"],
                            "tool_name": approval["tool_name"],
                            "tool_call_id": approval["tool_call_id"],
                            "preview": preview if isinstance(preview, Mapping) else {},
                            "risk_count": len(preview.get("risks", [])) if isinstance(preview, Mapping) and isinstance(preview.get("risks"), list) else 0,
                        },
                    )
                )
            updated_attempt = connection.execute(
                "SELECT * FROM agent_run_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, project_id),
            ).fetchone()
            updated_run = connection.execute(
                "SELECT * FROM agent_runs WHERE id = ? AND project_id = ?",
                (run_id, project_id),
            ).fetchone()
        return {
            "run": self._row(updated_run) or {},
            "attempt": self._row(updated_attempt) or {},
            "approvals": approvals,
            "events": events,
        }

    def set_run_status(
        self,
        *,
        project_id: str,
        run_id: str,
        status: str,
        error: Any = None,
        active_elapsed_ms: int | None = None,
        model_request_count: int | None = None,
        tool_call_count: int | None = None,
    ) -> dict[str, Any]:
        if status not in RUN_STATUSES:
            raise RuntimeStoreError("unsupported agent runtime status")
        now = _now()
        terminal = status in {"succeeded", "failed", "canceled", "outcome_unknown"}
        assignments = ["status = ?", "updated_at = ?", "error_json = ?"]
        params: list[Any] = [status, now, _error_json(error)]
        if terminal:
            assignments.append("completed_at = ?")
            params.append(now)
        for column, value in (
            ("active_elapsed_ms", active_elapsed_ms),
            ("model_request_count", model_request_count),
            ("tool_call_count", tool_call_count),
        ):
            if value is not None:
                assignments.append(f"{column} = ?")
                params.append(max(0, int(value)))
        params.extend([run_id, project_id, status])
        with self.store._connect() as connection:
            cursor = connection.execute(
                f"""
                UPDATE agent_runs SET {', '.join(assignments)}
                WHERE id = ? AND project_id = ?
                  AND (status <> 'outcome_unknown' OR ? = 'outcome_unknown')
                """,
                params,
            )
            if cursor.rowcount == 0:
                existing = connection.execute(
                    "SELECT status FROM agent_runs WHERE id = ? AND project_id = ?",
                    (run_id, project_id),
                ).fetchone()
                if existing is not None and str(existing["status"] or "") == "outcome_unknown" and status != "outcome_unknown":
                    raise RuntimeStoreError(
                        "outcome_unknown run requires reconciliation",
                        "outcome_unknown",
                        409,
                    )
                raise RuntimeStoreError("agent runtime run not found", "agent_run_not_found", 404)
            row = connection.execute("SELECT * FROM agent_runs WHERE id = ? AND project_id = ?", (run_id, project_id)).fetchone()
        return self._row(row) or {}

    def request_cancel(self, *, project_id: str, run_id: str) -> dict[str, Any]:
        """Persist a cancellation request; the worker owns final cancellation."""

        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = self._require_run(connection, project_id, run_id)
            current = str(row["status"])
            if current in {"queued", "waiting_approval"}:
                next_status = "canceled"
            elif current == "running":
                next_status = "cancel_requested"
            else:
                return self._row(row) or {}
            now = _now()
            connection.execute(
                "UPDATE agent_runs SET status = ?, updated_at = ?, completed_at = CASE WHEN ? = 'canceled' THEN ? ELSE completed_at END WHERE id = ? AND project_id = ?",
                (next_status, now, next_status, now, run_id, project_id),
            )
            if next_status == "canceled":
                connection.execute(
                    "UPDATE agent_run_attempts SET status = 'canceled', completed_at = ? WHERE run_id = ? AND project_id = ? AND status IN ('queued', 'running')",
                    (now, run_id, project_id),
                )
                self._expire_pending_approvals_locked(
                    connection,
                    project_id=project_id,
                    run_id=run_id,
                    reason="The author canceled this run.",
                    force=True,
                )
            updated = connection.execute(
                "SELECT * FROM agent_runs WHERE id = ? AND project_id = ?", (run_id, project_id)
            ).fetchone()
        if current in {"queued", "waiting_approval"}:
            with self.store._connect() as connection:
                self._append_event_locked(
                    connection,
                    run_id=run_id,
                    project_id=project_id,
                    event_type="run_canceled",
                    status="canceled",
                    payload={"reason": "author_requested"},
                )
        return self._row(updated) or {}

    def create_approval_resume_attempt(
        self, *, project_id: str, run_id: str, batch_id: str
    ) -> dict[str, Any]:
        """Atomically create the next attempt once an approval batch is resolved."""

        now = _now()
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            run = self._require_run(connection, project_id, run_id)
            approvals = connection.execute(
                """
                SELECT * FROM agent_approvals
                WHERE project_id = ? AND run_id = ? AND batch_id = ?
                ORDER BY created_at, id
                """,
                (project_id, run_id, batch_id),
            ).fetchall()
            if not approvals:
                raise RuntimeStoreError("approval batch not found", "approval_not_found", 404)
            self._expire_pending_approvals_locked(
                connection,
                project_id=project_id,
                run_id=run_id,
                batch_id=batch_id,
                reason="This approval batch expired before it was resumed.",
            )
            approvals = connection.execute(
                """
                SELECT * FROM agent_approvals
                WHERE project_id = ? AND run_id = ? AND batch_id = ?
                ORDER BY created_at, id
                """,
                (project_id, run_id, batch_id),
            ).fetchall()
            if any(str(row["status"]) == "pending" for row in approvals):
                raise RuntimeStoreError("approval batch is not resolved", "approval_pending", 409)
            if any(str(row["status"]) == "expired" for row in approvals):
                connection.commit()
                raise RuntimeStoreError("approval batch has expired", "approval_expired", 409)
            existing_resume = next((row["resume_attempt_id"] for row in approvals if row["resume_attempt_id"]), None)
            if existing_resume:
                row = connection.execute(
                    "SELECT * FROM agent_run_attempts WHERE id = ? AND project_id = ?",
                    (existing_resume, project_id),
                ).fetchone()
                item = self._row(row) or {}
                item["idempotent_replay"] = True
                return item
            source_id = str(approvals[0]["attempt_id"])
            source = connection.execute(
                "SELECT * FROM agent_run_attempts WHERE id = ? AND run_id = ? AND project_id = ?",
                (source_id, run_id, project_id),
            ).fetchone()
            if source is None:
                raise RuntimeStoreError("agent attempt not found", "agent_attempt_not_found", 404)
            attempt_id = _id("agent_attempt")
            pydantic_run_id = f"pydantic_{uuid.uuid4().hex}"
            attempt_no = int(run["current_attempt_no"]) + 1
            decisions: dict[str, Any] = {}
            for row in approvals:
                decision = _parse(row["decision_json"], {}) or {}
                if str(row["status"]) == "approved":
                    decisions[str(row["tool_call_id"])] = ToolApproved()
                else:
                    message = str(decision.get("author_message") or "The author rejected this operation.")[:2_000]
                    decisions[str(row["tool_call_id"])] = ToolDenied(message=message)
            deferred_results = DeferredToolResults(approvals=decisions)
            connection.execute(
                """
                INSERT INTO agent_run_attempts
                (id, run_id, project_id, attempt_no, trigger, pydantic_run_id, status,
                 base_history_json, message_history_json, deferred_results_json, approval_batch_id)
                VALUES (?, ?, ?, ?, 'approval_resume', ?, 'queued', ?, ?, ?, ?)
                """,
                (
                    attempt_id,
                    run_id,
                    project_id,
                    attempt_no,
                    pydantic_run_id,
                    source["message_history_json"],
                    source["message_history_json"],
                    self.encode_deferred_results(deferred_results),
                    batch_id,
                ),
            )
            connection.execute(
                "UPDATE agent_runs SET current_attempt_no = ?, status = 'queued', updated_at = ? WHERE id = ? AND project_id = ?",
                (attempt_no, now, run_id, project_id),
            )
            connection.execute(
                "UPDATE agent_approvals SET resume_attempt_id = ? WHERE project_id = ? AND run_id = ? AND batch_id = ?",
                (attempt_id, project_id, run_id, batch_id),
            )
            self._append_event_locked(
                connection,
                run_id=run_id,
                project_id=project_id,
                attempt_id=attempt_id,
                event_type="run_queued",
                status="queued",
                payload={"attempt_no": attempt_no},
            )
            row = connection.execute("SELECT * FROM agent_run_attempts WHERE id = ?", (attempt_id,)).fetchone()
        item = self._row(row) or {}
        item["idempotent_replay"] = False
        return item

    def claim_attempt(
        self,
        *,
        project_id: str,
        worker_id: str,
        attempt_id: str | None = None,
        lease_seconds: int = 120,
    ) -> ClaimedAttempt | None:
        now = datetime.now(timezone.utc)
        now_text = now.isoformat(timespec="microseconds")
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            query = """
                SELECT * FROM agent_run_attempts
                WHERE project_id = ? AND status = 'queued'
            """
            params: list[Any] = [project_id]
            if attempt_id:
                query += " AND id = ?"
                params.append(str(attempt_id))
            query += " ORDER BY attempt_no, id LIMIT 1"
            row = connection.execute(query, params).fetchone()
            if row is None:
                return None
            other = connection.execute(
                """
                SELECT 1 FROM agent_run_attempts
                WHERE run_id = ? AND project_id = ? AND status = 'running' AND id <> ?
                LIMIT 1
                """,
                (row["run_id"], project_id, row["id"]),
            ).fetchone()
            if other is not None:
                return None
            lease_token = secrets.token_urlsafe(24)
            connection.execute(
                """
                UPDATE agent_run_attempts
                SET status = 'running', worker_id = ?, lease_token = ?, lease_expires_at = ?,
                    started_at = COALESCE(started_at, ?)
                WHERE id = ? AND project_id = ?
                """,
                (worker_id, lease_token, _future(lease_seconds), now_text, row["id"], project_id),
            )
            connection.execute(
                "UPDATE agent_runs SET status = 'running', updated_at = ? WHERE id = ? AND project_id = ?",
                (now_text, row["run_id"], project_id),
            )
            updated = connection.execute("SELECT * FROM agent_run_attempts WHERE id = ?", (row["id"],)).fetchone()
        return ClaimedAttempt(self._row(updated) or {}, lease_token)

    def heartbeat(self, *, project_id: str, attempt_id: str, lease_token: str, lease_seconds: int = 120) -> bool:
        with self.store._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_run_attempts SET lease_expires_at = ?
                WHERE id = ? AND project_id = ? AND status = 'running' AND lease_token = ?
                """,
                (_future(lease_seconds), attempt_id, project_id, lease_token),
            )
        return cursor.rowcount == 1

    def attempt_lease_valid(self, *, project_id: str, attempt_id: str, lease_token: str) -> bool:
        """Check ownership immediately before a worker publishes a result."""

        with self.store._connect() as connection:
            row = connection.execute(
                """
                SELECT status, lease_token, lease_expires_at
                FROM agent_run_attempts
                WHERE id = ? AND project_id = ?
                """,
                (attempt_id, project_id),
            ).fetchone()
        if row is None or str(row["status"]) != "running" or str(row["lease_token"] or "") != str(lease_token):
            return False
        try:
            expires_at = datetime.fromisoformat(str(row["lease_expires_at"]))
        except (TypeError, ValueError):
            return False
        return expires_at > datetime.now(timezone.utc)

    def next_queued_attempt(self, *, project_id: str) -> dict[str, Any] | None:
        """Return one queued attempt after lease recovery has run."""

        with self.store._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM agent_run_attempts
                WHERE project_id = ? AND status = 'queued'
                ORDER BY attempt_no, id
                LIMIT 1
                """,
                (project_id,),
            ).fetchone()
        return self._row(row)

    def recover_expired_attempts(self, *, project_id: str) -> list[str]:
        """Mark abandoned execution leases unknown instead of silently retrying."""

        now = _now()
        recovered: list[str] = []
        error = {
            "code": "outcome_unknown",
            "message": "Agent Runtime attempt lease expired; provider outcome requires reconciliation.",
        }
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                """
                SELECT * FROM agent_run_attempts
                WHERE project_id = ? AND status = 'running'
                  AND lease_expires_at IS NOT NULL AND lease_expires_at <= ?
                ORDER BY attempt_no, id
                """,
                (project_id, now),
            ).fetchall()
            for row in rows:
                attempt_id = str(row["id"])
                run_id = str(row["run_id"])
                cursor = connection.execute(
                    """
                    UPDATE agent_run_attempts
                    SET status = 'outcome_unknown', error_json = ?, completed_at = ?,
                        worker_id = NULL, lease_token = NULL, lease_expires_at = NULL
                    WHERE id = ? AND project_id = ? AND status = 'running'
                    """,
                    (_error_json(error), now, attempt_id, project_id),
                )
                if cursor.rowcount != 1:
                    continue
                connection.execute(
                    """
                    UPDATE agent_runs
                    SET status = 'outcome_unknown', error_json = ?, updated_at = ?, completed_at = ?
                    WHERE id = ? AND project_id = ?
                      AND status IN ('queued', 'running', 'cancel_requested', 'waiting_approval')
                    """,
                    (_error_json(error), now, now, run_id, project_id),
                )
                self._append_event_locked(
                    connection,
                    run_id=run_id,
                    project_id=project_id,
                    attempt_id=attempt_id,
                    event_type="run_outcome_unknown",
                    status="outcome_unknown",
                    payload={"code": error["code"], "message": error["message"]},
                )
                recovered.append(attempt_id)
        return recovered

    def events(self, *, project_id: str, run_id: str, after_sequence: int = 0, limit: int = 200) -> list[dict[str, Any]]:
        if not 1 <= int(limit) <= 1_000:
            raise RuntimeStoreError("event limit must be between 1 and 1000")
        with self.store._connect() as connection:
            self._require_run(connection, project_id, run_id)
            rows = connection.execute(
                """
                SELECT * FROM agent_events
                WHERE run_id = ? AND project_id = ? AND sequence > ?
                ORDER BY sequence LIMIT ?
                """,
                (run_id, project_id, max(0, int(after_sequence)), int(limit)),
            ).fetchall()
        return [event_from_row(row) for row in rows]

    list_events = events

    def _create_approval_batch_locked(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        run_id: str,
        attempt_id: str,
        requests: DeferredToolRequests,
        previews: Mapping[str, Mapping[str, Any]] | None = None,
        proposal_ids: Mapping[str, str] | None = None,
        idempotency_keys: Mapping[str, str] | None = None,
        now: str | None = None,
    ) -> list[dict[str, Any]]:
        """Insert one validated approval batch into an existing transaction."""

        self._require_run(connection, project_id, run_id)
        attempt = connection.execute(
            "SELECT 1 FROM agent_run_attempts WHERE id = ? AND run_id = ? AND project_id = ?",
            (attempt_id, run_id, project_id),
        ).fetchone()
        if attempt is None:
            raise RuntimeStoreError("agent attempt not found", "agent_attempt_not_found", 404)
        batch_id = _id("approval_batch")
        previews = previews or {}
        proposal_ids = proposal_ids or {}
        idempotency_keys = idempotency_keys or {}
        calls = list(requests.approvals)
        created_at = now or _now()
        expires_at = _future(APPROVAL_TTL_SECONDS)
        created: list[dict[str, Any]] = []
        for call in calls:
            tool_call_id = str(call.tool_call_id or "").strip()
            tool_name = str(call.tool_name or "").strip()
            if not tool_call_id or not tool_name:
                raise RuntimeStoreError("deferred approval call is incomplete", "invalid_approval", 400)
            raw_args = call.args if isinstance(call.args, Mapping) else {}
            approval_args = {key: value for key, value in dict(raw_args).items() if value is not None}
            args_hash = normalized_arguments_hash(approval_args)
            approval_id = _id("approval")
            connection.execute(
                """
                INSERT INTO agent_approvals
                (id, run_id, attempt_id, project_id, tool_call_id, tool_name, args_hash,
                 proposal_id, batch_id, preview_json, idempotency_key, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    approval_id,
                    run_id,
                    attempt_id,
                    project_id,
                    tool_call_id,
                    tool_name,
                    args_hash,
                    proposal_ids.get(tool_call_id),
                    batch_id,
                    _json(dict(previews.get(tool_call_id) or {"tool_name": tool_name, "args": approval_args})),
                    idempotency_keys.get(tool_call_id),
                    created_at,
                    expires_at,
                ),
            )
            row = connection.execute("SELECT * FROM agent_approvals WHERE id = ?", (approval_id,)).fetchone()
            created.append(self._row(row) or {})
        return created

    def create_approval_batch(
        self,
        *,
        project_id: str,
        run_id: str,
        attempt_id: str,
        requests: DeferredToolRequests,
        previews: Mapping[str, Mapping[str, Any]] | None = None,
        proposal_ids: Mapping[str, str] | None = None,
        idempotency_keys: Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        now = _now()
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            created = self._create_approval_batch_locked(
                connection,
                project_id=project_id,
                run_id=run_id,
                attempt_id=attempt_id,
                requests=requests,
                previews=previews,
                proposal_ids=proposal_ids,
                idempotency_keys=idempotency_keys,
                now=now,
            )
            batch_id = str(created[0]["batch_id"]) if created else _id("approval_batch")
            connection.execute(
                "UPDATE agent_run_attempts SET deferred_requests_json = ?, approval_batch_id = ?, status = 'completed', completed_at = ? WHERE id = ?",
                (self.encode_deferred_requests(requests), batch_id, now, attempt_id),
            )
            connection.execute(
                "UPDATE agent_runs SET status = 'waiting_approval', updated_at = ? WHERE id = ? AND project_id = ?",
                (now, run_id, project_id),
            )
        return created

    def _approval_row(self, connection: sqlite3.Connection, project_id: str, run_id: str, approval_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM agent_approvals WHERE id = ? AND run_id = ? AND project_id = ?",
            (approval_id, run_id, project_id),
        ).fetchone()
        if row is None:
            raise RuntimeStoreError("approval not found", "approval_not_found", 404)
        return row

    @staticmethod
    def _approval_expired(expires_at: Any) -> bool:
        if not expires_at:
            return False
        try:
            parsed = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
        except ValueError:
            # A malformed server-generated deadline fails closed.
            return True
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed <= datetime.now(timezone.utc)

    def _expire_pending_approvals_locked(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        run_id: str,
        approval_id: str | None = None,
        batch_id: str | None = None,
        reason: str,
        force: bool = False,
    ) -> int:
        conditions = ["project_id = ?", "run_id = ?", "status = 'pending'"]
        params: list[Any] = [project_id, run_id]
        if approval_id:
            conditions.append("id = ?")
            params.append(approval_id)
        if batch_id:
            conditions.append("batch_id = ?")
            params.append(batch_id)
        if not force:
            conditions.append("expires_at IS NOT NULL")
            conditions.append("expires_at <= ?")
            params.append(_now())
        decision = _json({"decision": "expired", "author_message": str(reason or "")[:2_000]})
        where_params = params
        cursor = connection.execute(
            f"""
            UPDATE agent_approvals
            SET status = 'expired', version = version + 1, decision_json = ?,
                decided_by = 'system', resolved_at = ?
            WHERE {' AND '.join(conditions)}
            """,
            [decision, _now(), *where_params],
        )
        return int(cursor.rowcount or 0)

    def get_approval(self, approval_id: str, *, project_id: str, run_id: str) -> dict[str, Any] | None:
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._expire_pending_approvals_locked(
                connection,
                project_id=project_id,
                run_id=run_id,
                approval_id=approval_id,
                reason="This approval expired before it was inspected.",
            )
            row = connection.execute(
                "SELECT * FROM agent_approvals WHERE id = ? AND run_id = ? AND project_id = ?",
                (approval_id, run_id, project_id),
            ).fetchone()
        return self._row(row)

    def find_approval_for_tool(
        self,
        *,
        project_id: str,
        run_id: str,
        tool_call_id: str,
        tool_name: str | None = None,
    ) -> dict[str, Any] | None:
        """Find the server approval bound to a deferred tool call.

        The resume attempt has a new attempt ID, so approval binding is made
        to the logical run and original tool-call ID rather than trusting a
        client-supplied approval ID.
        """

        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._expire_pending_approvals_locked(
                connection,
                project_id=project_id,
                run_id=run_id,
                reason="This approval expired before the tool was resumed.",
            )
            query = """
                SELECT * FROM agent_approvals
                WHERE project_id = ? AND run_id = ? AND tool_call_id = ?
            """
            params: list[Any] = [project_id, run_id, tool_call_id]
            if tool_name:
                query += " AND tool_name = ?"
                params.append(tool_name)
            query += " ORDER BY created_at DESC, id DESC LIMIT 1"
            row = connection.execute(query, params).fetchone()
        return self._row(row)

    def list_approvals(self, *, project_id: str, run_id: str, batch_id: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM agent_approvals WHERE run_id = ? AND project_id = ?"
        params: list[Any] = [run_id, project_id]
        if batch_id:
            query += " AND batch_id = ?"
            params.append(batch_id)
        query += " ORDER BY created_at, id"
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._expire_pending_approvals_locked(
                connection,
                project_id=project_id,
                run_id=run_id,
                batch_id=batch_id,
                reason="This approval expired before it was inspected.",
            )
            return [self._row(row) or {} for row in connection.execute(query, params).fetchall()]

    def resolve_approval(
        self,
        *,
        project_id: str,
        run_id: str,
        approval_id: str,
        decision: str,
        decision_version: int,
        decided_by: str,
        author_message: str = "",
    ) -> dict[str, Any]:
        decision = str(decision or "").strip().lower()
        if decision not in {"approved", "rejected"}:
            raise RuntimeStoreError("approval decision must be approved or rejected")
        now = _now()
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = self._approval_row(connection, project_id, run_id, approval_id)
            if row["status"] != "pending":
                if row["status"] == "expired":
                    raise RuntimeStoreError("approval has expired", "approval_expired", 409)
                if row["status"] == decision:
                    item = self._row(row) or {}
                    item["idempotent_replay"] = True
                    return item
                raise RuntimeStoreError("approval already resolved with another decision", "approval_conflict", 409)
            if self._approval_expired(row["expires_at"]):
                self._expire_pending_approvals_locked(
                    connection,
                    project_id=project_id,
                    run_id=run_id,
                    approval_id=approval_id,
                    reason="This approval expired before the author decided.",
                )
                connection.commit()
                raise RuntimeStoreError("approval has expired", "approval_expired", 409)
            if int(row["version"]) != int(decision_version):
                raise RuntimeStoreError("approval decision version is stale", "approval_conflict", 409)
            decision_payload = {
                "decision": decision,
                "author_message": str(author_message or "")[:2_000],
            }
            cursor = connection.execute(
                """
                UPDATE agent_approvals
                SET status = ?, version = version + 1, decision_json = ?, decided_by = ?, resolved_at = ?
                WHERE id = ? AND run_id = ? AND project_id = ? AND status = 'pending' AND version = ?
                """,
                (
                    decision,
                    _json(decision_payload),
                    str(decided_by or "author")[:160],
                    now,
                    approval_id,
                    run_id,
                    project_id,
                    int(decision_version),
                ),
            )
            if cursor.rowcount != 1:
                raise RuntimeStoreError("approval changed before it was resolved", "approval_conflict", 409)
            updated = self._approval_row(connection, project_id, run_id, approval_id)
            item = self._row(updated) or {}
            item["idempotent_replay"] = False
            return item

    def approval_batch_ready(self, *, project_id: str, run_id: str, batch_id: str) -> bool:
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._expire_pending_approvals_locked(
                connection,
                project_id=project_id,
                run_id=run_id,
                batch_id=batch_id,
                reason="This approval batch expired before it was inspected.",
            )
            row = connection.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending,
                    SUM(CASE WHEN status = 'expired' THEN 1 ELSE 0 END) AS expired
                FROM agent_approvals
                WHERE project_id = ? AND run_id = ? AND batch_id = ?
                """,
                (project_id, run_id, batch_id),
            ).fetchone()
        return bool(
            row
            and int(row["total"] or 0) > 0
            and int(row["pending"] or 0) == 0
            and int(row["expired"] or 0) == 0
        )

    def create_operation(
        self,
        *,
        project_id: str,
        kind: str,
        args_hash: str,
        idempotency_key: str,
        run_id: str | None = None,
        approval_id: str | None = None,
        proposal_id: str | None = None,
        tool_call_id: str | None = None,
        before: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not kind or not idempotency_key:
            raise RuntimeStoreError("operation kind and idempotency_key are required")
        now = _now()
        with self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            previous = connection.execute(
                "SELECT * FROM agent_operations WHERE project_id = ? AND idempotency_key = ?",
                (project_id, idempotency_key),
            ).fetchone()
            if previous is not None:
                if previous["args_hash"] != args_hash:
                    raise RuntimeStoreError("operation idempotency conflict", "idempotency_conflict", 409)
                return self._row(previous) or {}
            operation_id = _id("agent_op")
            connection.execute(
                """
                INSERT INTO agent_operations
                (id, project_id, run_id, approval_id, proposal_id, tool_call_id, kind, args_hash,
                 idempotency_key, status, before_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'planned', ?, ?, ?)
                """,
                (
                    operation_id,
                    project_id,
                    run_id,
                    approval_id,
                    proposal_id,
                    tool_call_id,
                    kind,
                    args_hash,
                    idempotency_key,
                    _json(dict(before or {})),
                    now,
                    now,
                ),
            )
            row = connection.execute("SELECT * FROM agent_operations WHERE id = ?", (operation_id,)).fetchone()
        return self._row(row) or {}

    def get_operation(self, operation_id: str, *, project_id: str) -> dict[str, Any] | None:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_operations WHERE id = ? AND project_id = ?",
                (operation_id, project_id),
            ).fetchone()
        return self._row(row)

    def list_operations(self, *, project_id: str, run_id: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM agent_operations WHERE project_id = ?"
        params: list[Any] = [project_id]
        if run_id:
            query += " AND run_id = ?"
            params.append(run_id)
        query += " ORDER BY created_at, id"
        with self.store._connect() as connection:
            return [self._row(row) or {} for row in connection.execute(query, params).fetchall()]

    def update_operation(
        self,
        operation_id: str,
        *,
        project_id: str,
        status: str,
        progress: Mapping[str, Any] | None = None,
        after: Mapping[str, Any] | None = None,
        error: Any = None,
    ) -> dict[str, Any]:
        if status not in OPERATION_STATUSES:
            raise RuntimeStoreError("unsupported operation status")
        now = _now()
        terminal = status in {"committed", "failed", "outcome_unknown"}
        with self.store._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_operations
                SET status = ?, progress_json = COALESCE(?, progress_json), after_json = COALESCE(?, after_json), error_json = ?, updated_at = ?,
                    completed_at = CASE WHEN ? THEN ? ELSE completed_at END
                WHERE id = ? AND project_id = ?
                """,
                (
                    status,
                    _json(dict(progress)) if progress is not None else None,
                    _json(dict(after)) if after is not None else None,
                    _error_json(error),
                    now,
                    1 if terminal else 0,
                    now,
                    operation_id,
                    project_id,
                ),
            )
            if cursor.rowcount != 1:
                raise RuntimeStoreError("operation not found", "operation_not_found", 404)
            row = connection.execute("SELECT * FROM agent_operations WHERE id = ?", (operation_id,)).fetchone()
        return self._row(row) or {}
