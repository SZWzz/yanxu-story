"""Product wiring for harness goals: one goal store per vault, one service."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from yanxu_harness.goals import GoalRecord, GoalSnapshot, GoalService, SqliteGoalStore

from .agent_goal_evidence import GoalEvidenceStore
from .bootstrap.runtime import current_runtime


def goal_store_path(runtime: Any) -> Path:
    notes_dir = Path(str((runtime.config.get("storage") or {}).get("notes_dir") or "data"))
    return notes_dir / ".storyide" / "goals.sqlite3"


def goal_evidence_for_runtime(runtime: Any | None = None) -> GoalEvidenceStore:
    runtime = runtime or current_runtime()
    store = getattr(runtime, "goal_evidence", None)
    if store is None:
        notes_dir = Path(str((runtime.config.get("storage") or {}).get("notes_dir") or "data"))
        store = GoalEvidenceStore(notes_dir / ".storyide" / "goal_evidence.sqlite3")
        runtime.goal_evidence = store
    return store


def goal_service_for_runtime(runtime: Any | None = None) -> GoalService:
    runtime = runtime or current_runtime()
    service = getattr(runtime, "goal_service", None)
    if service is None:
        store = SqliteGoalStore(goal_store_path(runtime))
        service = GoalService(store)
        runtime.goal_service = service
    return service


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
