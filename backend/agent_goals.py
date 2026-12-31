"""Product wiring for harness goals: one goal store per vault, one service."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Lock
from typing import Any

from yanxu_harness.goals import GoalRecord, GoalSnapshot, GoalService, SqliteGoalStore

from .agent_goal_evidence import GoalEvidenceStore
from .bootstrap.runtime import current_runtime

_SERVICE_LOCK = Lock()


def goal_store_path(runtime: Any) -> Path:
    notes_dir = Path(str((runtime.config.get("storage") or {}).get("notes_dir") or "data"))
    return notes_dir / ".storyide" / "goals.sqlite3"


def goal_evidence_for_runtime(runtime: Any | None = None) -> GoalEvidenceStore:
    runtime = runtime or current_runtime()
    path = goal_store_path(runtime).with_name("goal_evidence.sqlite3").expanduser().resolve()
    with _SERVICE_LOCK:
        store = getattr(runtime, "goal_evidence", None)
        if store is None or getattr(store, "path", path) != path:
            store = GoalEvidenceStore(path)
            runtime.goal_evidence = store
        return store


def goal_service_for_runtime(runtime: Any | None = None) -> GoalService:
    runtime = runtime or current_runtime()
    return _runtime_service(runtime, goal_store_path(runtime).expanduser().resolve())


def _runtime_service(runtime: Any, path: Path) -> GoalService:
    # Keep the cached service and its vault identity together across worker threads.
    with _SERVICE_LOCK:
        service = getattr(runtime, "goal_service", None)
        if service is None or getattr(runtime, "goal_service_path", path) != path:
            service = GoalService(SqliteGoalStore(path))
            runtime.goal_service = service
            runtime.goal_service_path = path
        return service


@contextmanager
def goal_service_for_store(store: Any | None) -> Iterator[GoalService]:
    """Use the tool's vault even when the worker has another app runtime bound."""
    if store is None:  # Compatibility for callers injecting just an app runtime.
        yield goal_service_for_runtime()
        return
    path = (Path(store.state_dir) / "goals.sqlite3").resolve()
    try:
        runtime = current_runtime()
    except RuntimeError:  # A standalone agent may have no ASGI app.
        runtime = None
    if runtime is not None and goal_store_path(runtime).expanduser().resolve() == path:
        yield _runtime_service(runtime, path)
        return
    # A detached call must neither open nor replace the other runtime's store.
    with closing(SqliteGoalStore(path)) as local_store:
        yield GoalService(local_store)


def goal_payload(record: GoalRecord) -> dict[str, Any]:
    return {
        "id": record.goal_id,
        "objective": record.objective,
        "status": record.status.value,
        "control_version": record.control_version,
        "rounds_started": record.rounds_started,
        "max_rounds": record.max_rounds,
        "blocked_reason": record.blocked_reason,
        "summary": record.summary,
        "open_run_id": record.open_run_id,
        "last_run_id": record.last_run_id,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
    }


def snapshot_payload(snapshot: GoalSnapshot | None) -> dict[str, Any] | None:
    if snapshot is None:
        return None
    return {
        "goal": goal_payload(snapshot.goal),
        "rounds": [
            {
                "round": row.round,
                "status": row.status.value,
                "run_id": row.run_id,
                "started_at": row.started_at,
                "finished_at": row.finished_at,
            }
            for row in snapshot.rounds
        ],
        "events": [
            {"sequence": row.sequence, "kind": row.kind, "at": row.at,
             "control_version": row.control_version, "origin": row.origin}
            for row in snapshot.events
        ],
    }
