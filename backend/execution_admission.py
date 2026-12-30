"""Shared durable admission limits for Agent attempts and Story jobs.

The owners have separate SQLite files. A per-vault process lock serializes their
short admission/claim sections while each owner commits to its own database.
The limits are deliberately expressed as row counts and UTF-8 bytes.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
from typing import Any


MAX_ACTIVE_RUNS_GLOBAL = 1
MAX_ACTIVE_RUNS_PER_PROJECT = 1
MAX_ACTIVE_RUNS_PER_SESSION = 1
MAX_QUEUED_RUNS_GLOBAL = 200
MAX_QUEUED_RUNS_PER_PROJECT = 50
MAX_QUEUED_RUNS_PER_SESSION = 32
MAX_EXECUTION_PAYLOAD_BYTES = 512 * 1024

_ADMISSION_LOCKS_GUARD = threading.Lock()
_ADMISSION_LOCKS: dict[str, threading.RLock] = {}
_ADMISSION_LOCK_LOCAL = threading.local()


@contextmanager
def execution_admission_lock(state_dir: str | Path):
    """Serialize cross-database queue admission and execution-slot claims."""

    lock_path = (Path(state_dir) / "execution-admission.lock").resolve()
    lock_key = str(lock_path)
    with _ADMISSION_LOCKS_GUARD:
        process_lock = _ADMISSION_LOCKS.setdefault(lock_key, threading.RLock())

    with process_lock:
        depths = getattr(_ADMISSION_LOCK_LOCAL, "depths", None)
        if depths is None:
            depths = {}
            _ADMISSION_LOCK_LOCAL.depths = depths
        handles = getattr(_ADMISSION_LOCK_LOCAL, "handles", None)
        if handles is None:
            handles = {}
            _ADMISSION_LOCK_LOCAL.handles = handles

        depth = int(depths.get(lock_key, 0))
        if depth == 0:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            handle = lock_path.open("a+b")
            if os.name == "nt":
                import msvcrt

                handle.seek(0, os.SEEK_END)
                if handle.tell() == 0:
                    handle.write(b"\0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            handles[lock_key] = handle
        depths[lock_key] = depth + 1
        try:
            yield
        finally:
            remaining = int(depths.get(lock_key, 1)) - 1
            if remaining > 0:
                depths[lock_key] = remaining
            else:
                depths.pop(lock_key, None)
                handle = handles.pop(lock_key, None)
                if handle is not None:
                    if os.name == "nt":
                        import msvcrt

                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                    handle.close()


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


def ensure_queue_capacity(
    connection: Any,
    *,
    project_id: str,
    session_id: str | None = None,
    agent_connection: Any | None = None,
    story_connection: Any | None = None,
    exclude_submission_id: str | None = None,
) -> None:
    """Reject before acceptance when global, project, or session queue rows are full."""

    agent_db = agent_connection if agent_connection is not None else connection
    story_db = story_connection if story_connection is not None else connection
    global_queued = (
        _queued_agent_count(agent_db)
        + _queued_story_job_count(story_db)
        + _active_submission_count(agent_db, exclude_submission_id=exclude_submission_id)
    )
    project_queued = (
        _queued_agent_count(agent_db, project_id=project_id)
        + _queued_story_job_count(story_db, project_id=project_id)
        + _active_submission_count(
            agent_db, project_id=project_id, exclude_submission_id=exclude_submission_id
        )
    )
    session_queued = _queued_agent_count(
        agent_db, project_id=project_id, session_id=session_id
    ) + (
        _active_submission_count(
            agent_db, project_id=project_id, session_id=session_id,
            exclude_submission_id=exclude_submission_id,
        )
        if session_id is not None else 0
    )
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


def _active_submission_count(
    connection: Any, *, project_id: str | None = None, session_id: str | None = None,
    exclude_submission_id: str | None = None,
) -> int:
    if not _has_table(connection, "agent_v2_submissions"):
        return 0
    clauses = ["status IN ('waiting_predecessor', 'preparing', 'compacting')", "turn_id IS NULL"]
    values: list[Any] = []
    if project_id is not None:
        clauses.append("project_id = ?")
        values.append(project_id)
    if session_id is not None:
        clauses.append("session_id = ?")
        values.append(session_id)
    if exclude_submission_id is not None:
        clauses.append("submission_id != ?")
        values.append(exclude_submission_id)
    row = connection.execute(
        f"SELECT COUNT(*) FROM agent_v2_submissions WHERE {' AND '.join(clauses)}",
        values,
    ).fetchone()
    return int(row[0] if row else 0)


def ensure_preparation_capacity(
    agent_connection: Any,
    story_connection: Any,
    *,
    project_id: str,
    session_id: str,
) -> None:
    """Reserve one queue slot for a durable preparation without double-counting its turn."""

    global_queued = (
        _queued_agent_count(agent_connection)
        + _queued_story_job_count(story_connection)
        + _active_submission_count(agent_connection)
    )
    project_queued = (
        _queued_agent_count(agent_connection, project_id=project_id)
        + _queued_story_job_count(story_connection, project_id=project_id)
        + _active_submission_count(agent_connection, project_id=project_id)
    )
    session_queued = (
        _queued_agent_count(agent_connection, project_id=project_id, session_id=session_id)
        + _active_submission_count(
            agent_connection, project_id=project_id, session_id=session_id
        )
    )
    if global_queued >= MAX_QUEUED_RUNS_GLOBAL:
        scope, cap = "global", MAX_QUEUED_RUNS_GLOBAL
    elif project_queued >= MAX_QUEUED_RUNS_PER_PROJECT:
        scope, cap = "project", MAX_QUEUED_RUNS_PER_PROJECT
    elif session_queued >= MAX_QUEUED_RUNS_PER_SESSION:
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
    agent_connection: Any | None = None,
    story_connection: Any | None = None,
    project_id: str | None = None,
    session_id: str | None = None,
    exclude_agent_attempt_id: str | None = None,
    root_task_id: str | None = None,
) -> int:
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    count = 0
    agent_db = agent_connection if agent_connection is not None else connection
    story_db = story_connection if story_connection is not None else connection
    if _has_table(agent_db, "agent_v2_attempts"):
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
        row = agent_db.execute(
            f"SELECT COUNT(*) FROM agent_v2_attempts WHERE {' AND '.join(clauses)}",
            values,
        ).fetchone()
        count += int(row[0] if row else 0)
    if _has_table(agent_db, "agent_v2_child_attempts") and _has_table(agent_db, "agent_v2_child_runs"):
        # 子运行占的是**同一个**执行池：只读子任务在跑 = 一个活跃运行。不把它们算进来的话，
        # 「容量 1」的部署会变成「父 + 任意多个孩子」并行，池限就成了假绿。
        clauses = ["attempt.status = 'running'", "attempt.lease_expires_at > ?"]
        values = [now]
        if project_id is not None:
            clauses.append("attempt.project_id = ?")
            values.append(project_id)
        if session_id is not None and _has_table(agent_db, "agent_v2_turns"):
            clauses.append(
                "run.parent_turn_id IN (SELECT id FROM agent_v2_turns WHERE session_id = ? AND project_id = ?)"
            )
            values.extend((session_id, project_id))
        if root_task_id:
            # 同根兄弟子代理共享同一个根执行槽位，改由 DEFAULT_CHILD_CONCURRENCY 约束根内并发；
            # 不同 root_task_id / 不同回合 / 不同项目仍严格受 MAX_ACTIVE_RUNS_GLOBAL 互斥保护。
            clauses.append("COALESCE(run.root_task_id, '') != ?")
            values.append(str(root_task_id))
        row = agent_db.execute(
            f"SELECT COUNT(*) FROM agent_v2_child_attempts AS attempt "
            f"JOIN agent_v2_child_runs AS run "
            f"ON run.project_id = attempt.project_id AND run.child_run_id = attempt.child_run_id "
            f"WHERE {' AND '.join(clauses)}",
            values,
        ).fetchone()
        count += int(row[0] if row else 0)
    if session_id is None and _has_table(story_db, "story_jobs"):
        clauses = ["status = 'running'", "lease_expires_at > ?"]
        values = [now]
        if project_id is not None:
            clauses.append("project_id = ?")
            values.append(project_id)
        row = story_db.execute(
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
    agent_connection: Any | None = None,
    story_connection: Any | None = None,
) -> dict[str, Any]:
    """Read shared execution occupancy without exposing any other project identity."""

    agent_db = agent_connection if agent_connection is not None else connection
    story_db = story_connection if story_connection is not None else connection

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
                "active": _running_counts(
                    connection, agent_connection=agent_db, story_connection=story_db
                ),
                "queued": _queued_agent_count(agent_db) + _queued_story_job_count(story_db),
            },
            "project": {
                "active": _running_counts(
                    connection,
                    agent_connection=agent_db,
                    story_connection=story_db,
                    project_id=project_id,
                ),
                "queued": (
                    _queued_agent_count(agent_db, project_id=project_id)
                    + _queued_story_job_count(story_db, project_id=project_id)
                ),
            },
            "session": {
                "active": _running_counts(
                    connection,
                    agent_connection=agent_db,
                    story_connection=story_db,
                    project_id=project_id,
                    session_id=session_id,
                ),
                "queued": _queued_agent_count(
                    agent_db, project_id=project_id, session_id=session_id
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
    root_task_id: str | None = None,
    agent_connection: Any | None = None,
    story_connection: Any | None = None,
) -> bool:
    """Check all running caps while the caller holds the per-vault admission lock."""

    agent_db = agent_connection if agent_connection is not None else connection
    story_db = story_connection if story_connection is not None else connection
    excluded_parent = None
    if parent_attempt_id:
        if not parent_lease_token:
            return False
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        if not _has_table(agent_db, "agent_v2_attempts"):
            return False
        parent = agent_db.execute(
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
        _running_counts(
            connection,
            agent_connection=agent_db,
            story_connection=story_db,
            exclude_agent_attempt_id=excluded_parent,
            root_task_id=root_task_id,
        ) < MAX_ACTIVE_RUNS_GLOBAL
        and _running_counts(
            connection,
            agent_connection=agent_db,
            story_connection=story_db,
            project_id=project_id,
            exclude_agent_attempt_id=excluded_parent,
            root_task_id=root_task_id,
        ) < MAX_ACTIVE_RUNS_PER_PROJECT
        and (
            session_id is None
            or _running_counts(
                connection,
                agent_connection=agent_db,
                story_connection=story_db,
                project_id=project_id,
                session_id=session_id,
                exclude_agent_attempt_id=excluded_parent,
                root_task_id=root_task_id,
            )
            < MAX_ACTIVE_RUNS_PER_SESSION
        )
    )
