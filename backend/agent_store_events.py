"""Agent event log, capability statuses, cursors, timelines, and compaction for AgentStore."""

from __future__ import annotations

from .agent_capability_status import CAPABILITY_STATUS_CONTEXT_KEY
from .agent_capability_status import MAX_CAPABILITY_STATUS_RECORDS
from .agent_capability_status import normalize_status_record
from .agent_contracts import public_attempt
from .agent_contracts import public_child_run
from .agent_contracts import public_event
from .agent_contracts import public_turn
from .agent_limits import bounded_value
from .agent_store_schema import AGENT_EVENT_RECOVERY_PROTOCOL_VERSION
from .agent_store_util import _json
from .execution_admission import ensure_payload_within_limit
from typing import Any
from typing import Mapping
from typing import Sequence
import base64
import binascii
import hashlib
import json
import sqlite3
import uuid
from . import agent_store as _store_host


class AgentEventStoreMixin:
    """Agent event log, capability statuses, cursors, timelines, and compaction for AgentStore."""
    def event_head(self, session_id: str) -> int:
        """这个会话当前最大的事件 sequence（没有事件就是 0）。

        Plan 控制变化的唤醒帧要用它：`PlanPanel` 的 effect 依赖
        `projection.lastSequence` 变化，唤醒帧不带真实 sequence 就不会触发重读。
        """

        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT COALESCE(MAX(sequence), 0) FROM agent_v2_events "
                "WHERE project_id = ? AND session_id = ?",
                (self.project_id, str(session_id)),
            ).fetchone()
        return int(row[0]) if row is not None else 0

    def _event_state_connection(
        self,
        connection: sqlite3.Connection,
        session_id: str,
    ) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM agent_v2_event_state WHERE project_id = ? AND session_id = ?",
            (self.project_id, session_id),
        ).fetchone()
        if row is not None:
            return row
        session = connection.execute(
            "SELECT id FROM agent_v2_sessions WHERE project_id = ? AND id = ?",
            (self.project_id, session_id),
        ).fetchone()
        if session is None:
            raise KeyError("agent session not found")
        last_sequence = int(connection.execute(
            "SELECT COALESCE(MAX(sequence), 0) FROM agent_v2_events "
            "WHERE project_id = ? AND session_id = ?",
            (self.project_id, session_id),
        ).fetchone()[0])
        connection.execute(
            """INSERT INTO agent_v2_event_state(
                project_id, session_id, epoch, last_sequence,
                earliest_replayable_sequence, snapshot_watermark,
                protocol_version, cleanup_enabled, updated_at
            ) VALUES (?, ?, ?, ?, 1, 0, ?, 0, ?)""",
            (
                self.project_id,
                session_id,
                uuid.uuid4().hex,
                last_sequence,
                AGENT_EVENT_RECOVERY_PROTOCOL_VERSION,
                _store_host._now(),
            ),
        )
        row = connection.execute(
            "SELECT * FROM agent_v2_event_state WHERE project_id = ? AND session_id = ?",
            (self.project_id, session_id),
        ).fetchone()
        if row is None:
            raise _store_host.AgentConflict("Agent event state could not be initialized")
        return row

    def _append_event_connection(
        self,
        connection: sqlite3.Connection,
        session_id: str,
        *,
        turn_id: str,
        run_id: str,
        attempt_id: str,
        event_type: str,
        status: str,
        payload: Mapping[str, Any] | None,
        created_at: str,
    ) -> sqlite3.Row:
        from .agent_limits import bounded_value

        state = self._event_state_connection(connection, session_id)
        # The state row is the durable sequence authority. Every current append updates
        # it in this same BEGIN IMMEDIATE transaction; v8→v9 backfills it from existing
        # events, and compaction never lowers it. Recounting the event table on every
        # append duplicated that invariant check on the stream hot path.
        sequence = int(state["last_sequence"]) + 1
        safe_payload = bounded_value(dict(payload or {}), 12_000)
        cursor = connection.execute(
            """
            INSERT INTO agent_v2_events
            (session_id, project_id, turn_id, run_id, attempt_id, sequence,
             type, status, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id, self.project_id, turn_id, run_id, attempt_id,
                sequence, event_type, status,
                json.dumps(safe_payload, ensure_ascii=False, separators=(",", ":")), created_at,
            ),
        )
        connection.execute(
            "UPDATE agent_v2_event_state SET last_sequence = ?, updated_at = ? "
            "WHERE project_id = ? AND session_id = ?",
            (sequence, created_at, self.project_id, session_id),
        )
        connection.execute(
            "UPDATE agent_v2_sessions SET updated_at = ? WHERE id = ? AND project_id = ?",
            (created_at, session_id, self.project_id),
        )
        return connection.execute(
            "SELECT * FROM agent_v2_events WHERE id = ? AND project_id = ?",
            (cursor.lastrowid, self.project_id),
        ).fetchone()

    def _settle_pending_capability_statuses_connection(
        self,
        connection: sqlite3.Connection,
        *,
        session_id: str,
        turn_id: str,
        run_id: str,
        attempt_id: str,
        declaration_state: str,
        reason_code: str,
        created_at: str,
    ) -> list[sqlite3.Row]:
        """Close/mark unknown queued receipts inside an existing terminal transaction."""
        turn = connection.execute(
            "SELECT context_json FROM agent_v2_turns WHERE id = ? AND project_id = ? AND session_id = ?",
            (turn_id, self.project_id, session_id),
        ).fetchone()
        if turn is None:
            return []
        context = _json(turn["context_json"], {})
        context = dict(context) if isinstance(context, Mapping) else {}
        value = context.get(CAPABILITY_STATUS_CONTEXT_KEY)
        if value is None:
            return []
        if not isinstance(value, list):
            raise _store_host.AgentConflict("persisted capability status context is malformed")
        statuses: list[dict[str, Any]] = []
        changed: list[dict[str, Any]] = []
        events: list[sqlite3.Row] = []
        for item in value[:MAX_CAPABILITY_STATUS_RECORDS]:
            row = normalize_status_record(
                item,
                project_id=self.project_id,
                session_id=session_id,
                turn_id=turn_id,
                include_internal=True,
            )
            if row is None:
                raise _store_host.AgentConflict("persisted capability status row is malformed")
            if row["declaration_state"] == "queued":
                row.update(
                    declaration_state=declaration_state,
                    reason_code=reason_code,
                    next_action="inspect_status" if declaration_state == "unknown" else "stop",
                    settled_run_id=run_id,
                    settled_attempt_id=attempt_id,
                )
                public_row = normalize_status_record(
                    row,
                    project_id=self.project_id,
                    session_id=session_id,
                    turn_id=turn_id,
                )
                if public_row is None:
                    raise _store_host.AgentConflict("terminal capability status could not be projected")
                event = self._append_event_connection(
                    connection,
                    session_id,
                    turn_id=turn_id,
                    run_id=run_id,
                    attempt_id=attempt_id,
                    event_type="capability_status_changed",
                    status=declaration_state,
                    payload=public_row,
                    created_at=created_at,
                )
                row["status_sequence"] = int(event["sequence"])
                events.append(event)
                changed.append(row)
            statuses.append(row)
        if changed:
            context[CAPABILITY_STATUS_CONTEXT_KEY] = statuses
            ensure_payload_within_limit({"context": context})
            cursor = connection.execute(
                "UPDATE agent_v2_turns SET context_json = ?, version = version + 1, updated_at = ? "
                "WHERE id = ? AND project_id = ? AND session_id = ?",
                (
                    json.dumps(context, ensure_ascii=False, separators=(",", ":")),
                    created_at,
                    turn_id,
                    self.project_id,
                    session_id,
                ),
            )
            if cursor.rowcount != 1:
                raise _store_host.AgentConflict("terminal capability status could not update its turn")
        return events

    def append_event(
        self,
        session_id: str,
        *,
        turn_id: str,
        run_id: str,
        attempt_id: str,
        event_type: str,
        status: str,
        payload: Mapping[str, Any] | None = None,
        worker_id: str | None = None,
        lease_token: str | None = None,
    ) -> dict[str, Any]:
        now = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            session = connection.execute(
                "SELECT id FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
            if session is None:
                raise KeyError("agent session not found")
            if worker_id is not None or lease_token is not None:
                if not worker_id or not lease_token:
                    raise _store_host.AgentConflict("a complete Agent lease is required for event writes")
                attempt = self._lease_matches(
                    connection,
                    attempt_id,
                    worker_id=worker_id,
                    lease_token=lease_token,
                )
                if attempt is None or str(attempt["turn_id"]) != turn_id or attempt["status"] != "running":
                    raise _store_host.AgentConflict("agent event lease is no longer active")
            event_payload = dict(payload or {})
            context_state = None
            previous_state: Mapping[str, Any] = {}
            if event_type in {"request_budget", "context_dispatched", "context_usage"}:
                previous_row = connection.execute(
                    "SELECT context_state_json FROM agent_v2_event_state "
                    "WHERE project_id = ? AND session_id = ?",
                    (self.project_id, session_id),
                ).fetchone()
                try:
                    decoded_state = json.loads(str(previous_row["context_state_json"] or "{}")) if previous_row else {}
                except (TypeError, ValueError, json.JSONDecodeError):
                    decoded_state = {}
                if isinstance(decoded_state, Mapping):
                    previous_state = decoded_state

            def nonnegative_int(value: Any) -> int | None:
                return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None

            if event_type == "request_budget" and status == "accepted":
                input_tokens = nonnegative_int(event_payload.get("estimated_input_tokens"))
                window = nonnegative_int(event_payload.get("context_window"))
                output_reserve = nonnegative_int(event_payload.get("output_reserve"))
                safety_reserve = nonnegative_int(event_payload.get("safety_reserve"))
                threshold = (
                    max(0, window - output_reserve - safety_reserve)
                    if window is not None and output_reserve is not None and safety_reserve is not None
                    else None
                )
                before_compression = nonnegative_int(event_payload.get("pre_projection_input_tokens"))
                projected = event_payload.get("projection_applied") is True
                context_state = {
                    "schema_version": 1,
                    "revision": int(previous_state.get("revision") or 0) + 1,
                    "checkpoint_version": nonnegative_int(event_payload.get("checkpoint_version"))
                    if event_payload.get("checkpoint_version") is not None
                    else int(previous_state.get("checkpoint_version") or 0),
                    "model_request_id": str(event_payload.get("model_request_id") or "") or None,
                    "provider": str(event_payload.get("provider") or "") or None,
                    "model": str(event_payload.get("model") or "") or None,
                    "context_window": window if window and window > 0 else None,
                    "used_input_tokens": input_tokens,
                    "measurement_source": str(event_payload.get("measurement_source") or "unknown"),
                    "measurement_algorithm": str(event_payload.get("measurement_algorithm") or "unknown"),
                    "state": "projected",
                    "before_compression_tokens": before_compression,
                    "after_compression_tokens": input_tokens if projected else None,
                    "output_reserve_tokens": output_reserve,
                    "compression_threshold_tokens": threshold,
                    "updated_at": now,
                }
                event_payload["context_state"] = context_state
            elif event_type == "context_dispatched" and status == "dispatched":
                request_id = str(event_payload.get("model_request_id") or "")
                if request_id and request_id == str(previous_state.get("model_request_id") or ""):
                    context_state = {
                        **dict(previous_state),
                        "schema_version": 1,
                        "revision": int(previous_state.get("revision") or 0) + 1,
                        "state": "dispatched",
                        "updated_at": now,
                    }
                    event_payload["context_state"] = context_state
            elif event_type == "context_usage" and status == "corrected":
                request_id = str(event_payload.get("model_request_id") or "")
                input_tokens = nonnegative_int(event_payload.get("input_tokens"))
                if (
                    request_id
                    and request_id == str(previous_state.get("model_request_id") or "")
                    and input_tokens is not None
                ):
                    context_state = {
                        **dict(previous_state),
                        "schema_version": 1,
                        "revision": int(previous_state.get("revision") or 0) + 1,
                        "used_input_tokens": input_tokens,
                        "measurement_source": "provider_usage",
                        "measurement_algorithm": "provider_input_v1",
                        "state": "dispatched",
                        "updated_at": now,
                    }
                    event_payload["context_state"] = context_state
            # 2026-12-02：同一个 tool_call_id 的重放不得新增 `tool_finished` 行 ——
            # 账本按行数被读成"调用了几次"（Timeline、用量、审计都这么算）。
            # 能力回执那条路径原本就有这层去重（`persist_capability_statuses`），
            # 但"重放时 handler 结果里没有 groups"会落到通用 append，于是多出一行。
            if event_type == "tool_finished":
                replayed_id = str(event_payload.get("tool_call_id") or "")
                if replayed_id:
                    # 作用域与 `persist_capability_statuses` 的同一层去重一致：**同一次尝试内**
                    # 的同一 tool_call_id 才是重放。换 attempt（重试）后的同一 id 是新的执行，
                    # 那一行必须留下 —— 否则账本会把重试的结果吞掉。
                    prior = connection.execute(
                        "SELECT * FROM agent_v2_events WHERE project_id = ? AND session_id = ?"
                        " AND turn_id = ? AND run_id = ? AND attempt_id = ? AND type = 'tool_finished'"
                        " AND json_extract(payload_json, '$.tool_call_id') = ?"
                        " ORDER BY sequence LIMIT 1",
                        (self.project_id, session_id, turn_id, run_id, attempt_id, replayed_id),
                    ).fetchone()
                    if prior is not None:
                        return self._event_row(prior)
            event = self._append_event_connection(
                connection,
                session_id,
                turn_id=turn_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type=event_type,
                status=status,
                payload=event_payload,
                created_at=now,
            )
            if context_state is not None:
                connection.execute(
                    "UPDATE agent_v2_event_state SET context_state_json = ?, updated_at = ? "
                    "WHERE project_id = ? AND session_id = ?",
                    (
                        json.dumps(context_state, ensure_ascii=False, separators=(",", ":")),
                        now,
                        self.project_id,
                        session_id,
                    ),
                )
        return self._event_row(event)  # type: ignore[arg-type]

    def persist_capability_statuses(
        self,
        session_id: str,
        *,
        turn_id: str,
        run_id: str,
        attempt_id: str,
        statuses: Sequence[Mapping[str, Any]],
        worker_id: str,
        lease_token: str,
        related_event: Mapping[str, Any] | None = None,
        manifest: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Atomically persist capability receipts, their event(s), and optional manifest.

        The method is intentionally narrow: only the tool result that accepted a
        request and the verified pre-provider settlement may call it. Public status
        rows are copied through the v1 allowlist; the private run/attempt binding
        stays in turn context and is never included in event payloads.
        """
        if isinstance(statuses, (str, bytes)) or not isinstance(statuses, Sequence):
            raise ValueError("capability status rows must be a sequence")
        if len(statuses) > MAX_CAPABILITY_STATUS_RECORDS:
            raise ValueError("capability status rows exceed the per-turn limit")
        normalized: list[dict[str, Any]] = []
        for value in statuses:
            row = normalize_status_record(
                dict(value) if isinstance(value, Mapping) else value,
                project_id=self.project_id,
                session_id=session_id,
                turn_id=turn_id,
                include_internal=True,
            )
            if row is None:
                raise ValueError("capability status row has invalid schema or identity")
            normalized.append(row)
        if len({row["request_id"] for row in normalized}) != len(normalized):
            raise ValueError("capability status batch contains duplicate request ids")

        related: dict[str, Any] | None = None
        if related_event is not None:
            if not isinstance(related_event, Mapping) or related_event.get("event_type") != "tool_finished":
                raise ValueError("capability acceptance can only be coupled with a tool_finished event")
            if not isinstance(related_event.get("payload"), Mapping):
                raise ValueError("related tool event requires a payload")
            related = {
                "event_type": "tool_finished",
                "status": str(related_event.get("status") or ""),
                "payload": bounded_value(dict(related_event["payload"]), 12_000),
            }
            tool_call_id = str(related["payload"].get("tool_call_id") or "")
            if not tool_call_id or any(row["source_tool_call_id"] != tool_call_id for row in normalized):
                raise ValueError("capability receipt does not match the completed tool call")
            if related["status"] not in {"succeeded", "failed"}:
                raise ValueError("related tool event has an invalid status")
        safe_manifest = None
        if manifest is not None:
            if not isinstance(manifest, Mapping):
                raise ValueError("tool exposure manifest must be a mapping")
            safe_manifest = bounded_value(dict(manifest), 24_000)

        if not normalized and related is None and safe_manifest is None:
            return {"turn": self.get_turn(turn_id), "events": [], "changed": []}

        now = _store_host._now()
        event_rows: list[sqlite3.Row] = []
        changed_rows: list[dict[str, Any]] = []
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            session = connection.execute(
                "SELECT id FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
            if session is None:
                raise KeyError("agent session not found")
            attempt = self._lease_matches(
                connection,
                attempt_id,
                worker_id=worker_id,
                lease_token=lease_token,
            )
            if (
                attempt is None
                or str(attempt["turn_id"]) != turn_id
                or str(attempt["session_id"]) != session_id
                or str(attempt["run_id"]) != run_id
                or str(attempt["status"]) != "running"
            ):
                raise _store_host.AgentConflict("capability status lease is no longer active")
            turn_row = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ? AND session_id = ?",
                (turn_id, self.project_id, session_id),
            ).fetchone()
            turn = self._turn_row(turn_row)
            if (
                turn is None
                or str(turn.get("current_attempt_id") or "") != attempt_id
                or str(turn.get("status") or "") != "running"
            ):
                raise _store_host.AgentConflict("capability status turn is no longer writable")
            context = dict(turn.get("context") or {})
            stored_value = context.get(CAPABILITY_STATUS_CONTEXT_KEY, [])
            if not isinstance(stored_value, list):
                raise _store_host.AgentConflict("persisted capability status context is malformed")
            stored_rows: list[dict[str, Any]] = []
            for value in stored_value:
                row = normalize_status_record(
                    value,
                    project_id=self.project_id,
                    session_id=session_id,
                    turn_id=turn_id,
                    include_internal=True,
                )
                if row is None:
                    raise _store_host.AgentConflict("persisted capability status row is malformed")
                stored_rows.append(row)
            by_id = {row["request_id"]: row for row in stored_rows}
            if len(by_id) != len(stored_rows):
                raise _store_host.AgentConflict("persisted capability status rows have duplicate identities")

            for row in normalized:
                previous = by_id.get(row["request_id"])
                if previous is not None and (
                    previous["capability"] != row["capability"]
                    or previous["source_tool_call_id"] != row["source_tool_call_id"]
                ):
                    raise _store_host.AgentConflict("capability status identity binding changed")
                old_state = str(previous.get("declaration_state") or "") if previous else ""
                new_state = str(row["declaration_state"])
                if previous is not None and old_state != new_state:
                    if old_state == "queued" and new_state in {"active", "blocked", "closed", "unknown"}:
                        pass
                    elif old_state == "unknown" and new_state in {"active", "blocked", "closed"}:
                        pass
                    else:
                        # active is a historical declaration fact, while blocked
                        # and closed are terminal for this request identity.
                        continue
                if previous is not None and old_state == new_state:
                    comparable = (
                        "reason_code", "approval_requirement", "next_action", "exposure_version", "status", "resolution"
                    )
                    if all(previous.get(key) == row.get(key) for key in comparable):
                        continue
                    if old_state not in {"queued", "unknown"}:
                        continue

                merged = dict(previous or {})
                merged.update(row)
                if previous is None:
                    merged["accepted_run_id"] = run_id
                    merged["accepted_attempt_id"] = attempt_id
                if new_state != "queued":
                    merged.setdefault("accepted_run_id", run_id)
                    merged.setdefault("accepted_attempt_id", attempt_id)
                    merged["settled_run_id"] = run_id
                    merged["settled_attempt_id"] = attempt_id
                by_id[row["request_id"]] = merged
                changed_rows.append(merged)

            if len(by_id) > MAX_CAPABILITY_STATUS_RECORDS:
                raise _store_host.AgentConflict("persisted capability status rows exceed the per-turn limit")

            if related is not None:
                tool_call_id = str(related["payload"]["tool_call_id"])
                prior_tool_event = connection.execute(
                    "SELECT payload_json FROM agent_v2_events WHERE project_id = ? AND session_id = ? "
                    "AND turn_id = ? AND run_id = ? AND attempt_id = ? AND type = 'tool_finished'",
                    (self.project_id, session_id, turn_id, run_id, attempt_id),
                ).fetchall()
                already_recorded = any(
                    str(_json(item["payload_json"], {}).get("tool_call_id") or "") == tool_call_id
                    for item in prior_tool_event
                )
                if not already_recorded:
                    event_rows.append(
                        self._append_event_connection(
                            connection,
                            session_id,
                            turn_id=turn_id,
                            run_id=run_id,
                            attempt_id=attempt_id,
                            event_type=related["event_type"],
                            status=related["status"],
                            payload=related["payload"],
                            created_at=now,
                        )
                    )

            for row in changed_rows:
                public_row = normalize_status_record(
                    row,
                    project_id=self.project_id,
                    session_id=session_id,
                    turn_id=turn_id,
                )
                if public_row is None:
                    raise _store_host.AgentConflict("capability status could not be projected")
                event = self._append_event_connection(
                    connection,
                    session_id,
                    turn_id=turn_id,
                    run_id=run_id,
                    attempt_id=attempt_id,
                    event_type="capability_status_changed",
                    status=str(public_row["declaration_state"]),
                    payload=public_row,
                    created_at=now,
                )
                row["status_sequence"] = int(event["sequence"])
                event_rows.append(event)

            manifest_changed = safe_manifest is not None and context.get("_agent_tool_exposure_manifest") != safe_manifest
            if changed_rows or manifest_changed:
                context[CAPABILITY_STATUS_CONTEXT_KEY] = list(by_id.values())
                if safe_manifest is not None:
                    context["_agent_tool_exposure_manifest"] = safe_manifest
                ensure_payload_within_limit({"context": context})
                cursor = connection.execute(
                    "UPDATE agent_v2_turns SET context_json = ?, version = version + 1, updated_at = ? "
                    "WHERE id = ? AND project_id = ? AND session_id = ? AND current_attempt_id = ? AND status = 'running'",
                    (
                        json.dumps(context, ensure_ascii=False, separators=(",", ":")),
                        now,
                        turn_id,
                        self.project_id,
                        session_id,
                        attempt_id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise _store_host.AgentConflict("capability status turn lease is no longer writable")

            row = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
        return {
            "turn": self._turn_row(row),
            "events": [self._event_row(event) for event in event_rows],
            "changed": [dict(row) for row in changed_rows],
        }

    def append_event_batch(
        self,
        session_id: str,
        events: Sequence[Mapping[str, Any]],
        *,
        worker_id: str | None = None,
        lease_token: str | None = None,
    ) -> list[dict[str, Any]]:
        """Append ordered events for one attempt in a single durable transaction."""

        if isinstance(events, (str, bytes)) or not isinstance(events, Sequence):
            raise ValueError("agent event batch must be a sequence")
        if not events:
            return []

        normalized: list[dict[str, Any]] = []
        for event in events:
            if not isinstance(event, Mapping):
                raise ValueError("agent event batch entries must be mappings")
            values = {
                "turn_id": str(event.get("turn_id") or ""),
                "run_id": str(event.get("run_id") or ""),
                "attempt_id": str(event.get("attempt_id") or ""),
                "event_type": str(event.get("event_type") or ""),
                "status": str(event.get("status") or ""),
                "payload": event.get("payload"),
            }
            if any(not values[key] for key in ("turn_id", "run_id", "attempt_id", "event_type", "status")):
                raise ValueError("agent event batch entries require turn, run, attempt, type, and status")
            if values["payload"] is not None and not isinstance(values["payload"], Mapping):
                raise ValueError("agent event payload must be a mapping")
            normalized.append(values)

        identity = tuple(normalized[0][key] for key in ("turn_id", "run_id", "attempt_id"))
        if any(
            tuple(event[key] for key in ("turn_id", "run_id", "attempt_id")) != identity
            for event in normalized[1:]
        ):
            raise ValueError("agent event batch must belong to one turn, run, and attempt")

        rows: list[sqlite3.Row] = []
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            session = connection.execute(
                "SELECT id FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
            if session is None:
                raise KeyError("agent session not found")
            if worker_id is not None or lease_token is not None:
                if not worker_id or not lease_token:
                    raise _store_host.AgentConflict("a complete Agent lease is required for event writes")
                attempt = self._lease_matches(
                    connection,
                    identity[2],
                    worker_id=worker_id,
                    lease_token=lease_token,
                )
                if attempt is None or str(attempt["turn_id"]) != identity[0] or attempt["status"] != "running":
                    raise _store_host.AgentConflict("agent event lease is no longer active")
            for event in normalized:
                row = self._append_event_connection(
                    connection,
                    session_id,
                    turn_id=event["turn_id"],
                    run_id=event["run_id"],
                    attempt_id=event["attempt_id"],
                    event_type=event["event_type"],
                    status=event["status"],
                    payload=event["payload"],
                    created_at=_store_host._now(),
                )
                if row is None:
                    raise _store_host.AgentConflict("agent event append did not produce a durable row")
                rows.append(row)
        return [self._event_row(row) for row in rows]

    @staticmethod
    def _encode_event_cursor(project_id: str, session_id: str, epoch: str, sequence: int) -> str:
        raw = json.dumps(
            {
                "v": AGENT_EVENT_RECOVERY_PROTOCOL_VERSION,
                "project_id": project_id,
                "session_id": session_id,
                "epoch": epoch,
                "sequence": int(sequence),
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    @staticmethod
    def _decode_event_cursor(cursor: str) -> dict[str, Any]:
        value = str(cursor or "").strip()
        if not value or len(value) > 1024:
            raise ValueError("invalid agent event cursor")
        try:
            padded = value + "=" * (-len(value) % 4)
            raw = base64.urlsafe_b64decode(padded.encode("ascii"))
            decoded = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError) as exc:
            raise ValueError("invalid agent event cursor") from exc
        if not isinstance(decoded, Mapping) or decoded.get("v") != AGENT_EVENT_RECOVERY_PROTOCOL_VERSION:
            raise ValueError("invalid agent event cursor")
        sequence = decoded.get("sequence")
        if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 0:
            raise ValueError("invalid agent event cursor")
        return dict(decoded)

    def make_event_cursor(self, session_id: str, sequence: int) -> str:
        normalized_sequence = int(sequence)
        if normalized_sequence < 0:
            raise ValueError("event cursor sequence must be nonnegative")
        with self._lock, self._connect() as connection:
            state = connection.execute(
                "SELECT * FROM agent_v2_event_state WHERE project_id = ? AND session_id = ?",
                (self.project_id, session_id),
            ).fetchone()
            if state is None:
                raise KeyError("agent session not found")
            if normalized_sequence > int(state["last_sequence"]):
                raise ValueError("event cursor is ahead of the durable watermark")
            return self._encode_event_cursor(
                self.project_id, session_id, str(state["epoch"]), normalized_sequence
            )

    def _timeline_at_connection(
        self,
        connection: sqlite3.Connection,
        session_id: str,
        watermark: int,
    ) -> dict[str, Any]:
        session_row = connection.execute(
            "SELECT * FROM agent_v2_sessions WHERE project_id = ? AND id = ?",
            (self.project_id, session_id),
        ).fetchone()
        if session_row is None:
            raise KeyError("agent session not found")
        turns_rows = connection.execute(
            """SELECT * FROM agent_v2_turns WHERE project_id = ? AND session_id = ?
            ORDER BY created_at, id LIMIT ?""",
            (self.project_id, session_id, _store_host.MAX_AGENT_EVENT_RECOVERY_TURNS + 1),
        ).fetchall()
        if len(turns_rows) > _store_host.MAX_AGENT_EVENT_RECOVERY_TURNS:
            raise _store_host.AgentConflict(
                f"event recovery snapshot exceeds the {_store_host.MAX_AGENT_EVENT_RECOVERY_TURNS}-turn limit"
            )
        latest_turn = turns_rows[-1] if turns_rows else None
        can_regenerate_latest = bool(
            latest_turn is not None
            and self._can_regenerate_connection(connection, self.project_id, latest_turn)
        )
        feedback_rows = connection.execute(
            "SELECT attempt_id, rating FROM agent_v2_answer_feedback "
            "WHERE project_id = ? AND session_id = ?",
            (self.project_id, session_id),
        ).fetchall()
        feedback_by_attempt = {
            str(row["attempt_id"]): str(row["rating"])
            for row in feedback_rows
        }
        turns: list[dict[str, Any]] = []
        # 恢复快照是页面**每次打开/刷新会话**读的那一份（`after` 未给时走它），所以子任务事实
        # 也必须挂在这里：否则只读子任务只在“不刷新”的内存投影里存在，重新打开会话就看不见了
        # （服务端行里一直在，只是没被挂上）。
        turn_ids = [str(row["id"]) for row in turns_rows]
        child_runs_by_turn = self._child_runs_for_turns(
            turn_ids, connection=connection
        ) if turn_ids else {}
        attempts_by_turn = self._attempts_for_turns(
            turn_ids, connection=connection
        ) if turn_ids else {}
        for turn_row in turns_rows:
            turn = self._turn_row(turn_row)
            if turn is None:
                continue
            attempts = attempts_by_turn.get(str(turn["id"]), [])
            projected = public_turn(turn) or {}
            public_attempts = []
            for attempt in attempts:
                safe_attempt = public_attempt(attempt)
                if safe_attempt is None:
                    continue
                safe_attempt["feedback"] = feedback_by_attempt.get(str(attempt["id"]))
                public_attempts.append(safe_attempt)
            projected["attempts"] = public_attempts
            projected["usage"] = _store_host._aggregate_attempt_usage(attempts)
            projected["can_regenerate"] = (
                str(turn["id"]) == str(latest_turn["id"])
                and can_regenerate_latest
            ) if latest_turn is not None else False
            children = child_runs_by_turn.get(str(turn["id"]))
            if children:
                projected["child_runs"] = children
            turns.append(projected)
        safe_session = self.public_session(self._session_row(session_row)) or {}
        context_state_row = connection.execute(
            "SELECT context_state_json FROM agent_v2_event_state "
            "WHERE project_id = ? AND session_id = ?",
            (self.project_id, session_id),
        ).fetchone()
        context_state = None
        if context_state_row is not None:
            try:
                decoded_context_state = json.loads(str(context_state_row["context_state_json"] or "{}"))
            except (TypeError, ValueError, json.JSONDecodeError):
                decoded_context_state = None
            if isinstance(decoded_context_state, Mapping) and decoded_context_state:
                context_state = dict(decoded_context_state)
        timeline = {
            "session": safe_session,
            "context_state": context_state,
            "turns": turns,
            "events": [],
            "last_sequence": int(watermark),
            "has_more": False,
            "next_cursor": int(watermark),
        }
        timeline_bytes = len(
            json.dumps(timeline, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )
        if timeline_bytes > _store_host.MAX_AGENT_EVENT_SNAPSHOT_BYTES:
            raise _store_host.AgentConflict("event recovery snapshot exceeds the 10 MiB safety limit")
        return timeline

    def _event_recovery_snapshot_connection(
        self,
        connection: sqlite3.Connection,
        session_id: str,
    ) -> dict[str, Any]:
        state = connection.execute(
            "SELECT * FROM agent_v2_event_state WHERE project_id = ? AND session_id = ?",
            (self.project_id, session_id),
        ).fetchone()
        if state is None:
            raise KeyError("agent session not found")
        watermark = int(state["last_sequence"])
        timeline = self._timeline_at_connection(connection, session_id, watermark)
        checkpoint = connection.execute(
            """SELECT snapshot_schema_version, watermark FROM agent_v2_event_snapshots
            WHERE project_id = ? AND session_id = ? AND epoch = ?""",
            (self.project_id, session_id, str(state["epoch"])),
        ).fetchone()
        return {
            "protocol_version": AGENT_EVENT_RECOVERY_PROTOCOL_VERSION,
            "project_id": self.project_id,
            "session_id": session_id,
            "epoch": str(state["epoch"]),
            "watermark": watermark,
            "earliest_replayable_sequence": int(state["earliest_replayable_sequence"]),
            "snapshot_watermark": int(checkpoint["watermark"]) if checkpoint else 0,
            "snapshot_schema_version": int(checkpoint["snapshot_schema_version"]) if checkpoint else None,
            "compatibility_gate_satisfied": bool(state["cleanup_enabled"]),
            "cursor": self._encode_event_cursor(
                self.project_id, session_id, str(state["epoch"]), watermark
            ),
            "automatic_cleanup_enabled": _store_host.AGENT_EVENT_RETENTION_AUTO_ENABLED,
            "timeline": timeline,
        }

    def get_event_recovery_snapshot(self, session_id: str) -> dict[str, Any]:
        """Read one internally consistent, project-scoped client recovery point."""

        with self._lock, self._connect() as connection:
            connection.execute("BEGIN")
            return self._event_recovery_snapshot_connection(connection, session_id)

    def resolve_event_cursor(self, session_id: str, cursor: str) -> int:
        return self.resolve_event_stream_context(session_id, cursor=cursor)["resume_after"]

    def resolve_event_stream_context(
        self,
        session_id: str,
        *,
        after: int = 0,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Resolve a stream cursor and epoch without building the recovery timeline.

        A complete recovery projection is needed only when the supplied position has
        expired. Healthy stream setup reads the small durable event-state row.
        """

        decoded: dict[str, Any] | None = None
        if cursor is not None:
            decoded = self._decode_event_cursor(cursor)
            if decoded.get("project_id") != self.project_id:
                raise ValueError("event cursor belongs to another project")
            if decoded.get("session_id") != session_id:
                raise ValueError("event cursor belongs to another session")
            sequence = int(decoded["sequence"])
        else:
            sequence = max(0, int(after))

        with self._lock, self._connect() as connection:
            connection.execute("BEGIN")
            state = connection.execute(
                "SELECT * FROM agent_v2_event_state WHERE project_id = ? AND session_id = ?",
                (self.project_id, session_id),
            ).fetchone()
            if state is None:
                raise KeyError("agent session not found")
            earliest = int(state["earliest_replayable_sequence"])
            last_sequence = int(state["last_sequence"])
            if decoded is not None:
                expired = (
                    decoded.get("epoch") != str(state["epoch"])
                    or sequence < earliest - 1
                    or sequence > last_sequence
                )
            else:
                expired = (
                    sequence < earliest - 1
                    or bool(state["cleanup_enabled"])
                    or sequence > last_sequence
                )
            if expired:
                raise _store_host.AgentEventCursorExpired(
                    self._event_recovery_snapshot_connection(connection, session_id)
                )
            return {"resume_after": sequence, "epoch": str(state["epoch"])}

    def resolve_event_stream_position(
        self,
        session_id: str,
        *,
        after: int = 0,
        cursor: str | None = None,
    ) -> int:
        """Resolve both protocol cursors and the legacy integer cursor safely."""
        return self.resolve_event_stream_context(
            session_id, after=after, cursor=cursor
        )["resume_after"]

    @staticmethod
    def _event_storage_stats(connection: sqlite3.Connection, database_path) -> dict[str, int]:
        page_count = int(connection.execute("PRAGMA page_count").fetchone()[0])
        freelist_count = int(connection.execute("PRAGMA freelist_count").fetchone()[0])
        page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])
        try:
            file_size = int(database_path.stat().st_size)
        except OSError:
            file_size = 0
        return {
            "page_count": page_count,
            "freelist_pages": freelist_count,
            "page_size_bytes": page_size,
            "freelist_bytes": freelist_count * page_size,
            "file_size_bytes": file_size,
        }

    def _after_event_compaction_delete(self) -> None:
        """Fault-injection seam used to prove snapshot/delete transaction recovery."""

    def compact_agent_events(
        self,
        session_id: str,
        *,
        through_sequence: int | None = None,
        dry_run: bool = True,
        compatibility_version: int | None = None,
    ) -> dict[str, Any]:
        """Preview or explicitly compact replayable event payloads; never runs automatically."""

        with self._lock, self._connect() as connection:
            if dry_run:
                connection.execute("BEGIN")
            else:
                if compatibility_version != AGENT_EVENT_RECOVERY_PROTOCOL_VERSION:
                    raise _store_host.AgentConflict(
                        "event cleanup requires an explicit compatible recovery protocol version"
                    )
                connection.execute("BEGIN IMMEDIATE")
            state = connection.execute(
                "SELECT * FROM agent_v2_event_state WHERE project_id = ? AND session_id = ?",
                (self.project_id, session_id),
            ).fetchone()
            if state is None:
                raise KeyError("agent session not found")
            head = int(state["last_sequence"])
            watermark = head if through_sequence is None else int(through_sequence)
            if watermark < 0 or watermark != head:
                raise _store_host.AgentConflict("event compaction must snapshot the current durable watermark")
            active = connection.execute(
                """SELECT 1 FROM agent_v2_turns AS turn
                LEFT JOIN agent_v2_attempts AS attempt
                  ON attempt.project_id = turn.project_id
                 AND attempt.id = turn.current_attempt_id
                WHERE turn.project_id = ? AND turn.session_id = ?
                  AND (
                    turn.status IN ('queued', 'running', 'waiting_user', 'outcome_unknown')
                    OR attempt.status IN ('queued', 'running', 'waiting_user', 'outcome_unknown')
                    OR (turn.pending_json IS NOT NULL AND turn.pending_json NOT IN ('', '{}', 'null'))
                  )
                LIMIT 1""",
                (self.project_id, session_id),
            ).fetchone()
            placeholders = ", ".join("?" for _ in _store_host.COMPRESSIBLE_AGENT_EVENT_TYPES)
            eligible = connection.execute(
                f"""SELECT id, sequence, type FROM agent_v2_events
                WHERE project_id = ? AND session_id = ? AND sequence <= ?
                  AND type IN ({placeholders}) ORDER BY sequence""",
                (self.project_id, session_id, watermark, *sorted(_store_host.COMPRESSIBLE_AGENT_EVENT_TYPES)),
            ).fetchall()
            storage_before = self._event_storage_stats(connection, self.story_store.agent_db_path)
            blocked_reason = "active_or_unresolved_turn" if active is not None else None
            candidate_count = 0 if blocked_reason else len(eligible)
            result: dict[str, Any] = {
                "dry_run": bool(dry_run),
                "automatic_cleanup_enabled": _store_host.AGENT_EVENT_RETENTION_AUTO_ENABLED,
                "cleanup_blocked_reason": blocked_reason,
                "project_id": self.project_id,
                "session_id": session_id,
                "epoch": str(state["epoch"]),
                "watermark": watermark,
                "earliest_replayable_sequence": int(state["earliest_replayable_sequence"]),
                "candidate_event_count": candidate_count,
                "protected_event_count": max(0, int(connection.execute(
                    "SELECT COUNT(*) FROM agent_v2_events WHERE project_id = ? AND session_id = ? AND sequence <= ?",
                    (self.project_id, session_id, watermark),
                ).fetchone()[0]) - candidate_count),
                "deleted_event_count": 0,
                "storage_before": storage_before,
                "storage_after": storage_before,
            }
            if dry_run or candidate_count == 0:
                return result

            timeline = self._timeline_at_connection(connection, session_id, watermark)
            projection = {
                "snapshot_schema_version": _store_host.AGENT_EVENT_SNAPSHOT_SCHEMA_VERSION,
                "project_id": self.project_id,
                "session_id": session_id,
                "epoch": str(state["epoch"]),
                "watermark": watermark,
                "timeline": timeline,
            }
            projection_json = json.dumps(
                projection, ensure_ascii=False, separators=(",", ":")
            )
            if len(projection_json.encode("utf-8")) > _store_host.MAX_AGENT_EVENT_SNAPSHOT_BYTES:
                raise _store_host.AgentConflict("event recovery snapshot exceeds 10 MiB; no events were compacted")
            connection.execute(
                """INSERT INTO agent_v2_event_snapshots(
                    project_id, session_id, epoch, snapshot_schema_version,
                    watermark, projection_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, session_id) DO UPDATE SET
                    epoch = excluded.epoch,
                    snapshot_schema_version = excluded.snapshot_schema_version,
                    watermark = excluded.watermark,
                    projection_json = excluded.projection_json,
                    created_at = excluded.created_at""",
                (
                    self.project_id,
                    session_id,
                    str(state["epoch"]),
                    _store_host.AGENT_EVENT_SNAPSHOT_SCHEMA_VERSION,
                    watermark,
                    projection_json,
                    _store_host._now(),
                ),
            )
            deleted = connection.execute(
                f"""DELETE FROM agent_v2_events
                WHERE project_id = ? AND session_id = ? AND sequence <= ?
                  AND type IN ({placeholders})""",
                (self.project_id, session_id, watermark, *sorted(_store_host.COMPRESSIBLE_AGENT_EVENT_TYPES)),
            )
            self._after_event_compaction_delete()
            deleted_count = int(deleted.rowcount or 0)
            if deleted_count:
                connection.execute(
                    """UPDATE agent_v2_event_state SET
                        earliest_replayable_sequence = ?, snapshot_watermark = ?,
                        cleanup_enabled = 1, updated_at = ?
                    WHERE project_id = ? AND session_id = ?""",
                    (watermark + 1, watermark, _store_host._now(), self.project_id, session_id),
                )
            connection.commit()
            storage_after = self._event_storage_stats(connection, self.story_store.agent_db_path)
            result.update(
                {
                    "deleted_event_count": deleted_count,
                    "earliest_replayable_sequence": watermark + 1 if deleted_count else result["earliest_replayable_sequence"],
                    "snapshot_watermark": watermark if deleted_count else int(state["snapshot_watermark"]),
                    "storage_after": storage_after,
                    "freelist_delta_pages": storage_after["freelist_pages"] - storage_before["freelist_pages"],
                    "file_size_delta_bytes": storage_after["file_size_bytes"] - storage_before["file_size_bytes"],
                }
            )
            return result

    def list_events(
        self,
        session_id: str,
        *,
        after: int = 0,
        limit: int = 200,
        public: bool = False,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM agent_v2_events
                WHERE session_id = ? AND project_id = ? AND sequence > ?
                ORDER BY sequence
                LIMIT ?
                """,
                (session_id, self.project_id, max(0, int(after)), limit),
            ).fetchall()
        events = [self._event_row(row) for row in rows]
        return [public_event(event) for event in events] if public else events

    def list_events_page(
        self,
        session_id: str,
        *,
        after: int = 0,
        limit: int = 200,
    ) -> dict[str, Any]:
        """Lightweight event-only page: verifies session existence and reads events only."""

        bounded_limit = max(1, min(int(limit), 500))
        normalized_after = max(0, int(after))
        with self._lock, self._connect() as connection:
            exists = connection.execute(
                "SELECT 1 FROM agent_v2_sessions WHERE project_id = ? AND id = ?",
                (self.project_id, session_id),
            ).fetchone()
            if exists is None:
                raise KeyError("agent session not found")
            rows = connection.execute(
                """
                SELECT * FROM agent_v2_events
                WHERE session_id = ? AND project_id = ? AND sequence > ?
                ORDER BY sequence
                LIMIT ?
                """,
                (session_id, self.project_id, normalized_after, bounded_limit),
            ).fetchall()
        events = [public_event(self._event_row(row)) for row in rows]
        last_sequence = events[-1]["sequence"] if events else normalized_after
        return {
            "session_id": session_id,
            "events": events,
            "last_sequence": last_sequence,
            "has_more": len(events) >= bounded_limit,
            "next_cursor": last_sequence,
        }

    def _attempts_for_turns(
        self,
        turn_ids: Sequence[str],
        *,
        connection: sqlite3.Connection | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """Batch-load attempts for multiple turns in one query (eliminates timeline N+1)."""

        wanted = [str(item) for item in turn_ids if item]
        if not wanted:
            return {}
        placeholders = ", ".join("?" for _ in wanted)
        sql = (
            "SELECT * FROM agent_v2_attempts WHERE project_id = ? "
            f"AND turn_id IN ({placeholders}) ORDER BY turn_id, attempt_no, created_at, id"
        )
        params = (self.project_id, *wanted)
        if connection is not None:
            rows = connection.execute(sql, params).fetchall()
        else:
            with self._lock, self._connect() as own_connection:
                rows = own_connection.execute(sql, params).fetchall()
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            item = self._attempt_row(row)
            if item is None:
                continue
            grouped.setdefault(str(row["turn_id"]), []).append(item)
        return grouped

    def _child_runs_for_turns(
        self,
        turn_ids: Sequence[str],
        *,
        connection: sqlite3.Connection | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """这些回合各自的只读子任务（一次查询分组，避免时间线 N+1）。"""

        wanted = [str(item) for item in turn_ids if item]
        if not wanted:
            return {}
        placeholders = ", ".join("?" for _ in wanted)
        sql = (
            "SELECT * FROM agent_v2_child_runs WHERE project_id = ? "
            f"AND parent_turn_id IN ({placeholders}) ORDER BY created_at, child_run_id"
        )
        params = (self.project_id, *wanted)
        if connection is not None:
            rows = connection.execute(sql, params).fetchall()
        else:
            with self._lock, self._connect() as own_connection:
                rows = own_connection.execute(sql, params).fetchall()
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            item = public_child_run(self._child_run_row(row))
            if item is None:
                continue
            grouped.setdefault(str(row["parent_turn_id"]), []).append(item)
        return grouped

    def append_plan_control_event(
        self,
        *,
        session_id: str,
        plan_id: str,
        revision: int,
        control_version: int,
        event_type: str,
    ) -> bool:
        """HUP-08/AC18：把 Plan 控制变化投影成**现有 session 流**里的一条安全通知。

        不另开 Plan 流：事件写入当前 session 的事件表（与会话共用一个 sequence），
        载荷只带 plan_id/revision/control_version/event_type，前端收到后重读权威 Plan DTO。
        事件归属一个 `plan-control:` 合成回合；时间线读模型会把它过滤掉（它不是作者回合）。
        同一 control_version + event_type 只写一次；outbox 重投也不会重复应用。
        """

        if self.get_session(session_id) is None:
            return False
        turn_id = "planctl_" + hashlib.sha256(str(plan_id).encode("utf-8")).hexdigest()[:24]
        payload = {
            "plan_id": str(plan_id),
            "revision": int(revision),
            "control_version": int(control_version),
            "event_type": str(event_type),
        }
        now = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute(
                "SELECT 1 FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone() is None:
                connection.execute(
                    """INSERT INTO agent_v2_turns (
                        id, session_id, project_id, request_id, prompt, context_json,
                        provider, model, status, assistant_text, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, '', '', 'succeeded', '', ?, ?)""",
                    (
                        turn_id,
                        str(session_id),
                        self.project_id,
                        f"plan-control:{plan_id}",
                        "执行计划",
                        json.dumps({"plan_control": True}, ensure_ascii=False),
                        now,
                        now,
                    ),
                )
            existing = connection.execute(
                """SELECT 1 FROM agent_v2_events
                WHERE project_id = ? AND session_id = ? AND turn_id = ? AND type = 'plan_changed'
                  AND json_extract(payload_json, '$.control_version') = ?
                  AND json_extract(payload_json, '$.event_type') = ? LIMIT 1""",
                (self.project_id, str(session_id), turn_id, payload["control_version"], payload["event_type"]),
            ).fetchone()
            if existing is not None:
                return False
            self._append_event_connection(
                connection,
                str(session_id),
                turn_id=turn_id,
                run_id="",
                attempt_id="",
                event_type="plan_changed",
                status="succeeded",
                payload=payload,
                created_at=now,
            )
            return True

    def get_timeline(self, session_id: str, *, after: int = 0, limit: int = 200) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session is None:
            raise KeyError("agent session not found")
        events = self.list_events(session_id, after=after, limit=limit, public=True)
        timeline_turns = self.list_timeline_turns(session_id, limit=100)
        latest_turn_id = str(timeline_turns[-1]["id"]) if timeline_turns else ""
        can_regenerate_latest = self.can_regenerate_turn(latest_turn_id) if latest_turn_id else False
        feedback_by_attempt = self.list_answer_feedback(session_id)
        turn_ids = [str(turn["id"]) for turn in timeline_turns]
        child_runs_by_turn = self._child_runs_for_turns(turn_ids)
        attempts_by_turn = self._attempts_for_turns(turn_ids)
        turns = []
        for turn in timeline_turns:
            projected = public_turn(turn) or {}
            children = child_runs_by_turn.get(str(turn["id"]))
            if children:
                # 作者侧的只读子任务状态/结果：投影在 `public_child_run` 里定形状，这里只挂上去。
                projected["child_runs"] = children
            attempts = attempts_by_turn.get(str(turn["id"]), [])
            public_attempts = []
            for attempt in attempts:
                safe_attempt = public_attempt(attempt)
                if safe_attempt is None:
                    continue
                safe_attempt["feedback"] = feedback_by_attempt.get(str(attempt["id"]))
                public_attempts.append(safe_attempt)
            projected["attempts"] = public_attempts
            projected["usage"] = _store_host._aggregate_attempt_usage(attempts)
            projected["can_regenerate"] = str(turn["id"]) == latest_turn_id and can_regenerate_latest
            turns.append(projected)
        has_more = len(events) >= max(1, min(int(limit), 500))
        return {
            "session": self.public_session(session),
            "turns": turns,
            "events": events,
            "last_sequence": events[-1]["sequence"] if events else max(0, int(after)),
            "has_more": has_more,
            "next_cursor": events[-1]["sequence"] if events else max(0, int(after)),
        }
