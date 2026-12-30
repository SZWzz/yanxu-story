"""Read-only, project-scoped diagnostics derived from durable Agent owner rows."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import sqlite3
from typing import Any, Mapping

from .agent_runtime.tool_exposure import ToolExposureManifest
from .execution_admission import execution_capacity_snapshot
from .story_state import StoryStateStore


MAX_DIAGNOSTIC_ATTEMPTS = 100
MAX_DIAGNOSTIC_MILESTONES = 1200
MAX_DIAGNOSTIC_OPERATIONS = 200
MAX_DIAGNOSTIC_ROUTING_RULES = 24

_MILESTONE_TYPES = (
    "run_queued",
    "run_started",
    "model_started",
    "assistant_message_delta",
    "run_waiting",
    "run_cancel_requested",
    "run_canceled",
    "run_finished",
    "run_succeeded",
    "run_failed",
    "run_unknown",
    "run_retry",
)
_SAFE_STATUSES = frozenset(
    {
        "queued",
        "running",
        "waiting_user",
        "succeeded",
        "failed",
        "canceled",
        "outcome_unknown",
        "unknown",
    }
)


def _parse_timestamp(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text or len(text) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _timestamp(value: Any) -> str | None:
    parsed = _parse_timestamp(value)
    return parsed.isoformat(timespec="microseconds") if parsed else None


def _elapsed_ms(start: datetime | None, end: datetime | None) -> tuple[int | None, bool]:
    if start is None or end is None:
        return None, False
    seconds = (end - start).total_seconds()
    if seconds < 0:
        return None, True
    return int(seconds * 1000), False


def _usage_summary(raw: Any, *, status: str) -> dict[str, Any]:
    try:
        value = json.loads(raw) if isinstance(raw, str) and raw else raw
    except (TypeError, ValueError, json.JSONDecodeError):
        value = None
    if not isinstance(value, Mapping) or status == "outcome_unknown":
        return {
            "state": "unknown",
            "requests": None,
            "tool_calls": None,
            "input_tokens": None,
            "output_tokens": None,
            "total_tokens": None,
            "cost": None,
        }

    def integer(name: str) -> int | None:
        item = value.get(name)
        return (
            item
            if isinstance(item, int)
            and not isinstance(item, bool)
            and 0 <= item <= 9_223_372_036_854_775_807
            else None
        )

    price_version = str(value.get("price_version") or "").strip()
    cost_value = value.get("cost")
    if isinstance(cost_value, Mapping):
        cost_value = cost_value.get("total")
    cost: str | None = None
    if price_version and cost_value is not None:
        try:
            raw_cost = str(cost_value)
            if len(raw_cost) > 64:
                raise InvalidOperation
            amount = Decimal(raw_cost)
            if amount.is_finite() and amount >= 0 and amount.adjusted() <= 30:
                cost = format(amount.normalize(), "f")
        except (InvalidOperation, TypeError, ValueError):
            pass
    fields = {
        "requests": integer("requests"),
        "tool_calls": integer("tool_calls"),
        "input_tokens": integer("input_tokens"),
        "output_tokens": integer("output_tokens"),
        "total_tokens": integer("total_tokens"),
    }
    complete = all(fields[name] is not None for name in ("input_tokens", "output_tokens", "total_tokens"))
    return {
        "state": "complete" if complete else "partial",
        **fields,
        "cost": cost,
    }


def _routing_trace_for_turn(
    context_value: Any,
    *,
    project_id: str,
    session_id: str,
    turn_id: str,
) -> dict[str, Any] | None:
    if isinstance(context_value, str):
        if len(context_value) > 1_000_000:
            return None
        try:
            context_value = json.loads(context_value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return None
    if not isinstance(context_value, Mapping):
        return None
    manifest_record = context_value.get("_agent_tool_exposure_manifest")
    if not isinstance(manifest_record, Mapping):
        return None
    try:
        manifest = ToolExposureManifest.from_record(manifest_record)
    except (TypeError, ValueError):
        return None
    if (
        manifest.project_id != project_id
        or manifest.session_id != session_id
        or manifest.turn_id != turn_id
        or manifest.routing_trace is None
    ):
        return None
    trace = manifest.routing_trace
    return {
        **trace,
        "rule_matches": trace["rule_matches"][:MAX_DIAGNOSTIC_ROUTING_RULES],
        "truncated": trace["truncated"] or len(trace["rule_matches"]) > MAX_DIAGNOSTIC_ROUTING_RULES,
    }


class AgentDiagnosticsService:
    """Project-bound projections over existing turns, attempts, events, and operations."""

    def __init__(self, story_store: StoryStateStore) -> None:
        self.story_store = story_store
        self.project_id = str(story_store.project_id)

    def session_report(
        self,
        session_id: str,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        session_id = str(session_id or "").strip()
        if not session_id:
            raise KeyError("agent session not found")
        generated = now or datetime.now(timezone.utc)
        if generated.tzinfo is None:
            generated = generated.replace(tzinfo=timezone.utc)
        else:
            generated = generated.astimezone(timezone.utc)
        with self.story_store._agent_connect() as connection, self.story_store._connect() as story_connection:
            connection.execute("BEGIN")
            if not self._table_exists(connection, "agent_v2_sessions"):
                raise KeyError("agent session not found")
            session = connection.execute(
                "SELECT id FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
            if session is None:
                raise KeyError("agent session not found")

            attempt_rows = connection.execute(
                """
                SELECT id, turn_id, run_id, attempt_no, status, error_code,
                       usage_json, created_at, started_at, completed_at
                FROM agent_v2_attempts
                WHERE session_id = ? AND project_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (session_id, self.project_id, MAX_DIAGNOSTIC_ATTEMPTS + 1),
            ).fetchall()
            attempts_truncated = len(attempt_rows) > MAX_DIAGNOSTIC_ATTEMPTS
            attempt_rows = list(reversed(attempt_rows[:MAX_DIAGNOSTIC_ATTEMPTS]))
            attempt_ids = [str(row["id"]) for row in attempt_rows]
            turn_ids = list(dict.fromkeys(str(row["turn_id"]) for row in attempt_rows))

            milestones: dict[str, list[dict[str, Any]]] = {attempt_id: [] for attempt_id in attempt_ids}
            milestones_truncated = False
            if attempt_ids:
                placeholders = ",".join("?" for _ in attempt_ids)
                event_types = ",".join("?" for _ in _MILESTONE_TYPES)
                event_rows = connection.execute(
                    f"""
                    SELECT sequence, attempt_id, type, status, created_at
                    FROM (
                        SELECT sequence, attempt_id, type, status, created_at,
                               ROW_NUMBER() OVER (
                                   PARTITION BY attempt_id, type ORDER BY sequence
                               ) AS event_rank
                        FROM agent_v2_events
                        WHERE session_id = ? AND project_id = ?
                          AND attempt_id IN ({placeholders})
                          AND type IN ({event_types})
                    )
                    WHERE event_rank = 1
                    ORDER BY sequence DESC
                    LIMIT ?
                    """,
                    (
                        session_id,
                        self.project_id,
                        *attempt_ids,
                        *_MILESTONE_TYPES,
                        MAX_DIAGNOSTIC_MILESTONES + 1,
                    ),
                ).fetchall()
                milestones_truncated = len(event_rows) > MAX_DIAGNOSTIC_MILESTONES
                for row in reversed(event_rows[:MAX_DIAGNOSTIC_MILESTONES]):
                    attempt_id = str(row["attempt_id"])
                    if attempt_id not in milestones:
                        continue
                    raw_status = str(row["status"] or "")
                    milestones[attempt_id].append(
                        {
                            "sequence": int(row["sequence"]),
                            "type": str(row["type"]),
                            "status": raw_status if raw_status in _SAFE_STATUSES else "unknown",
                            "created_at": _timestamp(row["created_at"]),
                        }
                    )

            operation_rows: list[sqlite3.Row] = []
            operations_truncated = False
            routing_traces: dict[str, dict[str, Any]] = {}
            if turn_ids and self._table_exists(connection, "agent_v2_operations"):
                placeholders = ",".join("?" for _ in turn_ids)
                operation_rows = connection.execute(
                    f"""
                    SELECT operation_id, turn_id, attempt_id, status
                    FROM agent_v2_operations
                    WHERE project_id = ? AND turn_id IN ({placeholders})
                    ORDER BY created_at DESC, operation_id DESC
                    LIMIT ?
                    """,
                    (self.project_id, *turn_ids, MAX_DIAGNOSTIC_OPERATIONS + 1),
                ).fetchall()
                operations_truncated = len(operation_rows) > MAX_DIAGNOSTIC_OPERATIONS

            if turn_ids:
                placeholders = ",".join("?" for _ in turn_ids)
                turn_rows = connection.execute(
                    f"""SELECT id, context_json FROM agent_v2_turns
                    WHERE project_id = ? AND session_id = ? AND id IN ({placeholders})""",
                    (self.project_id, session_id, *turn_ids),
                ).fetchall()
                for turn_row in turn_rows:
                    turn_id = str(turn_row["id"])
                    trace = _routing_trace_for_turn(
                        turn_row["context_json"],
                        project_id=self.project_id,
                        session_id=session_id,
                        turn_id=turn_id,
                    )
                    trace_attempt_id = str((trace or {}).get("attempt_id") or "")
                    if trace is not None and trace_attempt_id in attempt_ids:
                        routing_traces[trace_attempt_id] = trace

            capacity = execution_capacity_snapshot(
                connection,
                project_id=self.project_id,
                session_id=session_id,
                agent_connection=connection,
                story_connection=story_connection,
            )

        operations_by_attempt: dict[str, list[dict[str, str]]] = {}
        for row in operation_rows[:MAX_DIAGNOSTIC_OPERATIONS]:
            operations_by_attempt.setdefault(str(row["attempt_id"]), []).append(
                {
                    "operation_id": str(row["operation_id"]),
                    "status": str(row["status"])
                    if str(row["status"]) in _SAFE_STATUSES | {"planned", "applied", "reconciled", "stale"}
                    else "unknown",
                }
            )

        summaries: list[dict[str, Any]] = []
        recovery_count = 0
        for row in attempt_rows:
            attempt_id = str(row["id"])
            attempt_events = milestones.get(attempt_id, [])
            by_type: dict[str, list[datetime]] = {}
            timestamp_invalid = False
            previous_event_time: datetime | None = None
            event_clock_regression = False
            for event in attempt_events:
                parsed = _parse_timestamp(event["created_at"])
                if event["created_at"] is not None and parsed is None:
                    timestamp_invalid = True
                if parsed is not None:
                    if previous_event_time is not None and parsed < previous_event_time:
                        event_clock_regression = True
                    previous_event_time = parsed
                    by_type.setdefault(str(event["type"]), []).append(parsed)

            created = _parse_timestamp(row["created_at"])
            started = _parse_timestamp(row["started_at"])
            completed = _parse_timestamp(row["completed_at"])
            if (row["created_at"] and created is None) or (row["started_at"] and started is None) or (
                row["completed_at"] and completed is None
            ):
                timestamp_invalid = True
            queue_end = started or completed or generated
            queue_ms, queue_anomaly = _elapsed_ms(created, queue_end)
            run_ms, run_anomaly = _elapsed_ms(started, completed or generated)
            first_text = min(by_type.get("assistant_message_delta", []), default=None)
            first_text_ms, first_text_anomaly = _elapsed_ms(started, first_text)
            cancel_requested = min(by_type.get("run_cancel_requested", []), default=None)
            cancel_settled = max(by_type.get("run_canceled", []), default=None)
            cancellation_ms, cancel_anomaly = _elapsed_ms(cancel_requested, cancel_settled)
            status = str(row["status"] or "unknown")
            if status not in _SAFE_STATUSES:
                status = "unknown"
            if cancel_requested is not None and cancel_settled is not None:
                cancellation_state = "converged"
            elif cancel_requested is not None:
                cancellation_state = "pending" if status == "running" else "not_converged"
            elif status == "canceled":
                cancellation_state = "converged_before_start"
            else:
                cancellation_state = "not_requested"
            error_code = str(row["error_code"] or "")
            recovered_after_restart = error_code == "service_restarted"
            recovered_after_lease_expiry = error_code == "lease_expired"
            recovery_count += int(recovered_after_restart or recovered_after_lease_expiry)
            timing_anomaly = any(
                (
                    queue_anomaly,
                    run_anomaly,
                    first_text_anomaly,
                    cancel_anomaly,
                    timestamp_invalid,
                    event_clock_regression,
                )
            )
            summaries.append(
                {
                    "attempt_id": attempt_id,
                    "turn_id": str(row["turn_id"]),
                    "run_id": str(row["run_id"]),
                    "attempt_no": int(row["attempt_no"]),
                    "status": status,
                    "created_at": _timestamp(row["created_at"]),
                    "started_at": _timestamp(row["started_at"]),
                    "completed_at": _timestamp(row["completed_at"]),
                    "timing": {
                        "queue_ms": None if timing_anomaly and queue_anomaly else queue_ms,
                        "run_ms": None if timing_anomaly and run_anomaly else run_ms,
                        "first_text_ms": None if timing_anomaly and first_text_anomaly else first_text_ms,
                        "clock_anomaly": timing_anomaly,
                    },
                    "cancellation": {
                        "state": cancellation_state,
                        "convergence_ms": None if cancel_anomaly else cancellation_ms,
                    },
                    "recovered_after_restart": recovered_after_restart,
                    "recovered_after_lease_expiry": recovered_after_lease_expiry,
                    "usage": _usage_summary(row["usage_json"], status=status),
                    "milestones": attempt_events,
                    "operations": operations_by_attempt.get(attempt_id, []),
                    "routing_trace": routing_traces.get(attempt_id),
                }
            )

        return {
            "project_id": self.project_id,
            "session_id": session_id,
            "generated_at": generated.isoformat(timespec="microseconds"),
            "attempts": summaries,
            "attempts_truncated": attempts_truncated,
            "milestones_truncated": milestones_truncated,
            "operations_truncated": operations_truncated,
            "recovery_count": recovery_count,
            "capacity": capacity,
        }

    @staticmethod
    def _table_exists(connection: sqlite3.Connection, name: str) -> bool:
        return connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (name,),
        ).fetchone() is not None
