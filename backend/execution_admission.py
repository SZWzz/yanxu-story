"""Shared durable admission limits for Agent attempts and Story jobs.

Both execution owners use the vault's existing SQLite file, so queue counts and
running-slot checks can be serialized with their own insert/claim transaction.
The limits are deliberately expressed as row counts and UTF-8 bytes.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any


MAX_ACTIVE_RUNS_GLOBAL = 1
MAX_ACTIVE_RUNS_PER_PROJECT = 1
MAX_ACTIVE_RUNS_PER_SESSION = 1
MAX_QUEUED_RUNS_GLOBAL = 200
MAX_QUEUED_RUNS_PER_PROJECT = 50
MAX_QUEUED_RUNS_PER_SESSION = 32
MAX_EXECUTION_PAYLOAD_BYTES = 512 * 1024


class AdmissionError(ValueError):
    """A request cannot be durably admitted under the published limits."""

    def __init__(self, code: str, message: str, *, status: int) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def serialized_size_bytes(value: Any) -> int:
    """Measure the compact JSON envelope as UTF-8 bytes, not Unicode characters."""

    serialized = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return len(serialized.encode("utf-8"))


def ensure_payload_within_limit(value: Any) -> int:
    size = serialized_size_bytes(value)
    if size > MAX_EXECUTION_PAYLOAD_BYTES:
        raise AdmissionError(
            "payload_too_large",
            f"execution payload exceeds {MAX_EXECUTION_PAYLOAD_BYTES} UTF-8 bytes",
            status=413,
        )
    return size


def _has_table(connection: Any, table: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone() is not None


def _queued_agent_count(connection: Any, *, project_id: str | None = None, session_id: str | None = None) -> int:
    if not _has_table(connection, "agent_v2_attempts"):
        return 0
    clauses = ["status = 'queued'"]
    values: list[Any] = []
    if project_id is not None:
        clauses.append("project_id = ?")
        values.append(project_id)
    if session_id is not None:
        clauses.append("session_id = ?")
        values.append(session_id)
    row = connection.execute(
        f"SELECT COUNT(*) FROM agent_v2_attempts WHERE {' AND '.join(clauses)}",
        values,
    ).fetchone()
    return int(row[0] if row else 0)


def _queued_story_job_count(connection: Any, *, project_id: str | None = None) -> int:
    if not _has_table(connection, "story_jobs"):
        return 0
    clauses = ["status = 'queued'"]
    values: list[Any] = []
    if project_id is not None:
        clauses.append("project_id = ?")
        values.append(project_id)
    row = connection.execute(
        f"SELECT COUNT(*) FROM story_jobs WHERE {' AND '.join(clauses)}",
        values,
    ).fetchone()
    return int(row[0] if row else 0)


def ensure_queue_capacity(connection: Any, *, project_id: str, session_id: str | None = None) -> None:
    """Reject before acceptance when global, project, or session queue rows are full."""

    global_queued = _queued_agent_count(connection) + _queued_story_job_count(connection)
    project_queued = (
        _queued_agent_count(connection, project_id=project_id)
        + _queued_story_job_count(connection, project_id=project_id)
    )
    session_queued = _queued_agent_count(
        connection, project_id=project_id, session_id=session_id
    ) if session_id is not None else 0
    if global_queued >= MAX_QUEUED_RUNS_GLOBAL:
        scope, cap = "global", MAX_QUEUED_RUNS_GLOBAL
    elif project_queued >= MAX_QUEUED_RUNS_PER_PROJECT:
        scope, cap = "project", MAX_QUEUED_RUNS_PER_PROJECT
    elif session_id is not None and session_queued >= MAX_QUEUED_RUNS_PER_SESSION:
        scope, cap = "session", MAX_QUEUED_RUNS_PER_SESSION
    else:
        return
    raise AdmissionError(
        "capacity_exceeded",
        f"execution queue is full for {scope} scope ({cap} queued rows)",
        status=429,
    )


def _running_counts(
    connection: Any,
    *,
    project_id: str | None = None,
    session_id: str | None = None,
    exclude_agent_attempt_id: str | None = None,
) -> int:
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    count = 0
    if _has_table(connection, "agent_v2_attempts"):
        clauses = ["status = 'running'", "lease_expires_at > ?"]
        values: list[Any] = [now]
        if project_id is not None:
            clauses.append("project_id = ?")
            values.append(project_id)
        if session_id is not None:
            clauses.append("session_id = ?")
            values.append(session_id)
        if exclude_agent_attempt_id is not None:
            clauses.append("id != ?")
            values.append(exclude_agent_attempt_id)
        row = connection.execute(
            f"SELECT COUNT(*) FROM agent_v2_attempts WHERE {' AND '.join(clauses)}",
            values,
        ).fetchone()
        count += int(row[0] if row else 0)
    if session_id is None and _has_table(connection, "story_jobs"):
        clauses = ["status = 'running'", "lease_expires_at > ?"]
        values = [now]
        if project_id is not None:
            clauses.append("project_id = ?")
            values.append(project_id)
        row = connection.execute(
            f"SELECT COUNT(*) FROM story_jobs WHERE {' AND '.join(clauses)}",
            values,
        ).fetchone()
        count += int(row[0] if row else 0)
    return count


def execution_capacity_snapshot(
    connection: Any,
    *,
    project_id: str,
    session_id: str,
) -> dict[str, Any]:
    """Read shared execution occupancy without exposing any other project identity."""

    return {
        "limits": {
            "global": {
                "active": MAX_ACTIVE_RUNS_GLOBAL,
                "queued": MAX_QUEUED_RUNS_GLOBAL,
            },
            "project": {
                "active": MAX_ACTIVE_RUNS_PER_PROJECT,
                "queued": MAX_QUEUED_RUNS_PER_PROJECT,
            },
            "session": {
                "active": MAX_ACTIVE_RUNS_PER_SESSION,
                "queued": MAX_QUEUED_RUNS_PER_SESSION,
            },
        },
        "occupancy": {
            "global": {
                "active": _running_counts(connection),
                "queued": _queued_agent_count(connection) + _queued_story_job_count(connection),
            },
            "project": {
                "active": _running_counts(connection, project_id=project_id),
                "queued": (
                    _queued_agent_count(connection, project_id=project_id)
                    + _queued_story_job_count(connection, project_id=project_id)
                ),
            },
            "session": {
                "active": _running_counts(
                    connection, project_id=project_id, session_id=session_id
                ),
                "queued": _queued_agent_count(
                    connection, project_id=project_id, session_id=session_id
                ),
            },
        },
    }


def has_execution_slot(
    connection: Any,
    *,
    project_id: str,
    session_id: str | None = None,
    parent_attempt_id: str | None = None,
    parent_lease_token: str | None = None,
) -> bool:
    """Check all running caps while the caller holds its SQLite write transaction."""

    excluded_parent = None
    if parent_attempt_id:
        if not parent_lease_token:
            return False
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        parent = connection.execute(
            """
            SELECT 1 FROM agent_v2_attempts
            WHERE id = ? AND project_id = ? AND status = 'running'
              AND lease_token = ? AND lease_expires_at IS NOT NULL AND lease_expires_at > ?
            """,
            (parent_attempt_id, project_id, parent_lease_token, now),
        ).fetchone()
        if parent is None:
            return False
        excluded_parent = parent_attempt_id

    return (
        _running_counts(connection, exclude_agent_attempt_id=excluded_parent) < MAX_ACTIVE_RUNS_GLOBAL
        and _running_counts(
            connection,
            project_id=project_id,
            exclude_agent_attempt_id=excluded_parent,
        ) < MAX_ACTIVE_RUNS_PER_PROJECT
        and (
            session_id is None
            or _running_counts(
                connection,
                project_id=project_id,
                session_id=session_id,
                exclude_agent_attempt_id=excluded_parent,
            )
            < MAX_ACTIVE_RUNS_PER_SESSION
        )
    )
