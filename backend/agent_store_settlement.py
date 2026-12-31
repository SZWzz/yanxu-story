"""Atomic attempt settlement, terminal events and expired worker recovery."""

from __future__ import annotations

import json
import uuid
from typing import Any, Mapping, Sequence

from .agent_store_attempts import MAX_ASSISTANT_TEXT_CHARS, assert_attempt_transition
from .agent_store_compaction import prune_turn_superseded_noise_connection
from .agent_store_util import AgentConflict, _attempt_usage_json, _json


class AgentSettlementStoreMixin:
    """Commit turn, attempt, history, artifact and event projections together."""

    def finalize_success(
        self,
        *,
        attempt_id: str,
        assistant_text: str,
        result_history: list[Any],
        usage: Mapping[str, Any] | None = None,
        worker_id: str | None = None,
        lease_token: str | None = None,
        run_id: str | None = None,
        event_payload: Mapping[str, Any] | None = None,
        assistant_event_payload: Mapping[str, Any] | None = None,
        artifact: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Commit model output, history, the staged artifact, and final events atomically.

        ``artifact`` describes the reviewable object (kind, title, target binding) but
        never its text: the body is exactly ``assistant_text``, so whatever T16 applies
        cannot be a second, diverging copy of the answer the author read.
        """

        now = self._store_now()
        if len(str(assistant_text or "")) > MAX_ASSISTANT_TEXT_CHARS:
            raise ValueError("assistant output exceeds the Agent response limit")
        history_json = json.dumps(result_history, ensure_ascii=False, separators=(",", ":"))
        attempt_usage_json = _attempt_usage_json(usage)
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = self._lease_matches(connection, attempt_id, worker_id=worker_id, lease_token=lease_token)
            if attempt is None or attempt["status"] != "running":
                raise AgentConflict("agent attempt is no longer writable")
            # SQL 的 `AND status = 'running'` 与迁移表是两份真相。让表在这里也说一遍：
            # 谁把 `running → succeeded` 这条边删掉，落笔就会响，而不是 SQL 静默少写一行。
            assert_attempt_transition(str(attempt["status"]), "succeeded")
            turn_id = str(attempt["turn_id"])
            session_id = str(attempt["session_id"])
            transcript_snapshot_id = self._snapshot_attempt_history_connection(
                connection, attempt, result_history, created_at=now
            )
            cursor = connection.execute(
                "UPDATE agent_v2_attempts SET status = 'succeeded', result_history_json = ?, "
                "usage_json = COALESCE(?, usage_json), transcript_snapshot_id = ?, completed_at = ?, error_code = NULL, "
                "error_message = NULL, version = version + 1 WHERE id = ? AND status = 'running' AND version = ?",
                (
                    history_json,
                    attempt_usage_json,
                    transcript_snapshot_id,
                    now,
                    attempt_id,
                    attempt["version"],
                ),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("agent attempt is no longer writable")
            turn_cursor = connection.execute(
                "UPDATE agent_v2_turns SET status = 'succeeded', assistant_text = ?, message_history_json = ?, pending_json = '', usage_json = ?, version = version + 1, updated_at = ? WHERE id = ? AND project_id = ? AND current_attempt_id = ? AND status = 'running'",
                (
                    assistant_text,
                    history_json,
                    json.dumps(dict(usage or {}), ensure_ascii=False, separators=(",", ":")),
                    now,
                    turn_id,
                    self.project_id,
                    attempt_id,
                ),
            )
            if turn_cursor.rowcount != 1:
                raise AgentConflict("agent turn is no longer writable")
            self._settle_pending_capability_statuses_connection(
                connection,
                session_id=session_id,
                turn_id=turn_id,
                run_id=run_id or str(attempt["run_id"]),
                attempt_id=attempt_id,
                declaration_state="closed",
                reason_code="run_ended_before_activation",
                created_at=now,
            )
            session_cursor = connection.execute(
                "UPDATE agent_v2_sessions SET message_history_json = ?, updated_at = ? WHERE id = ? AND project_id = ?",
                (history_json, now, session_id, self.project_id),
            )
            if session_cursor.rowcount != 1:
                raise AgentConflict("agent session is no longer writable")
            turn_source = connection.execute(
                """SELECT prompt, context_json, created_at FROM agent_v2_turns
                WHERE project_id = ? AND id = ?""",
                (self.project_id, turn_id),
            ).fetchone()
            if turn_source is not None:
                from .agent_history import (
                    _replace_turn_history_connection,
                    deterministic_session_summary,
                    upsert_session_summary_connection,
                )

                prompt = str(turn_source["prompt"] or "")
                context_value = _json(turn_source["context_json"], {})
                scope_fingerprint = (
                    str(context_value.get("policy_fingerprint") or "")
                    if isinstance(context_value, Mapping)
                    else ""
                )
                _replace_turn_history_connection(
                    connection,
                    project_id=self.project_id,
                    session_id=session_id,
                    turn_id=turn_id,
                    prompt=prompt,
                    assistant_text=assistant_text,
                    created_at=str(turn_source["created_at"] or now),
                )
                upsert_session_summary_connection(
                    connection,
                    project_id=self.project_id,
                    session_id=session_id,
                    source_turn_id=turn_id,
                    scope_fingerprint=scope_fingerprint,
                    summary_text=deterministic_session_summary(prompt, assistant_text),
                    updated_at=now,
                )
            assistant_event = None
            if assistant_event_payload is not None:
                assistant_event = self._append_event_connection(
                    connection,
                    session_id,
                    turn_id=turn_id,
                    run_id=run_id or str(attempt["run_id"]),
                    attempt_id=attempt_id,
                    event_type="assistant_message_completed",
                    status="succeeded",
                    payload=assistant_event_payload,
                    created_at=now,
                )
            artifact_pair = None
            if artifact is not None:
                artifact_pair = self._stage_artifact_connection(
                    connection,
                    session_id=session_id,
                    turn_id=turn_id,
                    attempt_id=attempt_id,
                    run_id=run_id or str(attempt["run_id"]),
                    content=assistant_text,
                    spec=artifact,
                    created_at=now,
                )
            event = self._append_event_connection(
                connection,
                session_id,
                turn_id=turn_id,
                run_id=run_id or str(attempt["run_id"]),
                attempt_id=attempt_id,
                event_type="run_finished",
                status="succeeded",
                payload={
                    **dict(event_payload or {"has_answer": bool(assistant_text)}),
                    **({"usage": _json(attempt_usage_json, {})} if attempt_usage_json is not None else {}),
                },
                created_at=now,
            )
            prune_turn_superseded_noise_connection(
                connection,
                project_id=self.project_id,
                session_id=session_id,
                turn_id=turn_id,
            )
            row = self._get_turn_connection(connection, turn_id)
        return {
            "turn": self._turn_row(row),
            "event": self._event_row(event),
            "assistant_event": self._event_row(assistant_event) if assistant_event is not None else None,
            "artifact": artifact_pair[0] if artifact_pair else None,
            "artifact_event": self._event_row(artifact_pair[1]) if artifact_pair else None,
        }

    def finalize_terminal(
        self,
        *,
        attempt_id: str,
        status: str,
        error_code: str | None = None,
        error_message: str | None = None,
        worker_id: str | None = None,
        lease_token: str | None = None,
        run_id: str | None = None,
        event_type: str | None = None,
        payload: Mapping[str, Any] | None = None,
        usage: Mapping[str, Any] | None = None,
        result_history: Sequence[Any] | None = None,
        checkpoint: Mapping[str, Any] | None = None,
        incomplete_artifact: Mapping[str, Any] | None = None,
        assistant_text: str | None = None,
    ) -> dict[str, Any]:
        """Commit a terminal state, and optionally the unfinished text it left behind.

        Any unsuccessful run may keep the user-visible text it managed to write.
        Staging it as an artifact is only honest while it is marked ``incomplete``:
        it is material to read, and it is not something T16 may apply.
        """
        if status not in {"failed", "canceled", "outcome_unknown"}:
            raise ValueError("invalid terminal Agent status")
        now = self._store_now()
        attempt_usage_json = _attempt_usage_json(usage)
        result_history_json = None
        if result_history is not None:
            result_history_json = json.dumps(result_history, ensure_ascii=False, separators=(",", ":"))
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = self._lease_matches(connection, attempt_id, worker_id=worker_id, lease_token=lease_token)
            if attempt is None or attempt["status"] not in {"running", "queued", "waiting_user"}:
                raise AgentConflict("agent attempt is no longer writable")
            transcript_snapshot_id = None
            if result_history is not None:
                transcript_snapshot_id = self._snapshot_attempt_history_connection(
                    connection, attempt, result_history, created_at=now
                )
            cursor = connection.execute(
                "UPDATE agent_v2_attempts SET status = ?, error_code = ?, error_message = ?, "
                "result_history_json = COALESCE(?, result_history_json), "
                "usage_json = COALESCE(?, usage_json), "
                "transcript_snapshot_id = COALESCE(?, transcript_snapshot_id), "
                "completed_at = ?, lease_token = NULL, "
                "lease_expires_at = NULL, version = version + 1 "
                "WHERE id = ? AND project_id = ? AND version = ?",
                (
                    status, error_code, error_message, result_history_json,
                    attempt_usage_json, transcript_snapshot_id, now, attempt_id,
                    self.project_id, attempt["version"],
                ),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("agent attempt is no longer writable")
            if status == "outcome_unknown":
                connection.execute(
                    "UPDATE agent_v2_operations SET status = 'outcome_unknown', error_json = COALESCE(error_json, ?), updated_at = ? WHERE attempt_id = ? AND status IN ('planned', 'running')",
                    (
                        json.dumps({"code": error_code or "outcome_unknown"}, ensure_ascii=False, separators=(",", ":")),
                        now,
                        attempt_id,
                    ),
                )
            turn_cursor = connection.execute(
                "UPDATE agent_v2_turns SET status = ?, assistant_text = COALESCE(?, assistant_text), error_code = ?, error_message = ?, pending_json = CASE WHEN ? = 'canceled' THEN '' ELSE pending_json END, version = version + 1, updated_at = ? WHERE id = ? AND project_id = ? AND current_attempt_id = ? AND status NOT IN ('succeeded', 'failed', 'canceled', 'outcome_unknown')",
                (status, assistant_text, error_code, error_message, status, now, attempt["turn_id"], self.project_id, attempt_id),
            )
            if turn_cursor.rowcount != 1:
                raise AgentConflict("agent turn is no longer writable")
            self._settle_pending_capability_statuses_connection(
                connection,
                session_id=str(attempt["session_id"]),
                turn_id=str(attempt["turn_id"]),
                run_id=run_id or str(attempt["run_id"]),
                attempt_id=attempt_id,
                declaration_state="unknown" if status == "outcome_unknown" else "closed",
                reason_code="activation_unconfirmed" if status == "outcome_unknown" else (
                    "run_canceled" if status == "canceled" else "run_ended_before_activation"
                ),
                created_at=now,
            )
            if status == "canceled":
                self._cancel_pending_interactions_connection(connection, turn_id=attempt["turn_id"], now=now)
            artifact_pair = None
            if incomplete_artifact is not None:
                artifact_pair = self._stage_artifact_connection(
                    connection,
                    session_id=str(attempt["session_id"]),
                    turn_id=str(attempt["turn_id"]),
                    attempt_id=attempt_id,
                    run_id=run_id or str(attempt["run_id"]),
                    content=str(incomplete_artifact.get("content") or ""),
                    spec=incomplete_artifact,
                    created_at=now,
                    incomplete=True,
                )
            if checkpoint is not None:
                self._save_checkpoint_connection(
                    connection,
                    checkpoint,
                    session_id=str(attempt["session_id"]),
                    turn_id=str(attempt["turn_id"]),
                    attempt_id=attempt_id,
                    run_id=run_id or str(attempt["run_id"]),
                    created_at=now,
                )
            event = self._append_event_connection(
                connection,
                str(attempt["session_id"]),
                turn_id=str(attempt["turn_id"]),
                run_id=run_id or str(attempt["run_id"]),
                attempt_id=attempt_id,
                event_type=event_type or ("run_unknown" if status == "outcome_unknown" else f"run_{status}"),
                status=status,
                payload={
                    **dict(payload or {"code": error_code, "message": error_message}),
                    **({"usage": _json(attempt_usage_json, {})} if attempt_usage_json is not None else {}),
                },
                created_at=now,
            )
            if status in {"failed", "canceled", "cancelled"}:
                prune_turn_superseded_noise_connection(
                    connection,
                    project_id=self.project_id,
                    session_id=str(attempt["session_id"]),
                    turn_id=str(attempt["turn_id"]),
                )
            row = self._get_turn_connection(connection, attempt["turn_id"])
        return {
            "turn": self._turn_row(row),
            "event": self._event_row(event),
            "artifact": artifact_pair[0] if artifact_pair else None,
            "artifact_event": self._event_row(artifact_pair[1]) if artifact_pair else None,
        }

    def recover_incomplete_turns(
        self,
        *,
        limit: int = 50,
        current_worker_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Boundedly reclaim expired leases and record each transition atomically."""

        batch_limit = max(1, min(200, int(limit)))
        normalized_current_worker = str(current_worker_id or "").strip()
        now = self._store_now()
        recovered: list[dict[str, Any]] = []
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            expired_attempts = connection.execute(
                """
                SELECT * FROM agent_v2_attempts
                WHERE project_id = ? AND status = 'running'
                  AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
                ORDER BY COALESCE(lease_expires_at, ''), id
                LIMIT ?
                """,
                (self.project_id, now, batch_limit),
            ).fetchall()
            for attempt in expired_attempts:
                turn = connection.execute(
                    "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ? "
                    "AND current_attempt_id = ? AND status = 'running'",
                    (attempt["turn_id"], self.project_id, attempt["id"]),
                ).fetchone()
                if turn is None:
                    continue
                same_process = bool(
                    normalized_current_worker
                    and str(attempt["worker_id"] or "") == normalized_current_worker
                )
                if same_process:
                    failure_code = "lease_expired"
                    failure_message = "任务租约已过期（心跳未能及时续租），运行结果未知，请核对后继续。"
                    operation_error_message = "任务租约过期，副作用结果未知，请先核对工作区。"
                else:
                    failure_code = "service_restarted"
                    failure_message = "服务重启时运行结果未知，请核对后继续。"
                    operation_error_message = "副作用结果未知，请先核对工作区。"
                visible_text = str(turn["assistant_text"] or "")
                if visible_text.strip():
                    recovery_spec = self._recovery_candidate_spec(turn, failure_code=failure_code)
                    if recovery_spec is not None:
                        self._stage_artifact_connection(
                            connection,
                            session_id=str(attempt["session_id"]),
                            turn_id=str(attempt["turn_id"]),
                            attempt_id=str(attempt["id"]),
                            run_id=str(attempt["run_id"]),
                            content=visible_text,
                            spec=recovery_spec,
                            created_at=now,
                            incomplete=True,
                        )
                transitioned = connection.execute(
                    "UPDATE agent_v2_attempts SET status = 'outcome_unknown', error_code = ?, "
                    "error_message = ?, completed_at = ?, lease_token = NULL, "
                    "lease_expires_at = NULL, version = version + 1 WHERE id = ? AND project_id = ? "
                    "AND status = 'running' AND (lease_expires_at IS NULL OR lease_expires_at <= ?) "
                    "AND version = ?",
                    (failure_code, failure_message, now, attempt["id"], self.project_id, now, attempt["version"]),
                )
                if transitioned.rowcount != 1:
                    continue
                connection.execute(
                    "UPDATE agent_v2_operations SET status = 'outcome_unknown', error_json = ?, updated_at = ? "
                    "WHERE attempt_id = ? AND status IN ('planned', 'running')",
                    (
                        json.dumps({"code": failure_code, "message": operation_error_message}, ensure_ascii=False, separators=(",", ":")),
                        now,
                        attempt["id"],
                    ),
                )
                connection.execute(
                    "UPDATE agent_v2_turns SET status = 'outcome_unknown', "
                    "assistant_text = CASE WHEN EXISTS (SELECT 1 FROM agent_v2_artifacts artifact "
                    "WHERE artifact.project_id = agent_v2_turns.project_id AND artifact.turn_id = agent_v2_turns.id "
                    "AND artifact.attempt_id = agent_v2_turns.current_attempt_id AND artifact.incomplete = 1) "
                    "THEN '' ELSE assistant_text END, error_code = ?, "
                    "error_message = ?, pending_json = '', "
                    "version = version + 1, updated_at = ? WHERE id = ? AND project_id = ? "
                    "AND current_attempt_id = ? AND status = 'running'",
                    (failure_code, failure_message, now, attempt["turn_id"], self.project_id, attempt["id"]),
                )
                self._settle_pending_capability_statuses_connection(
                    connection,
                    session_id=str(attempt["session_id"]),
                    turn_id=str(attempt["turn_id"]),
                    run_id=str(attempt["run_id"]),
                    attempt_id=str(attempt["id"]),
                    declaration_state="unknown",
                    reason_code="activation_unconfirmed",
                    created_at=now,
                )
                event = self._append_event_connection(
                    connection,
                    str(attempt["session_id"]),
                    turn_id=str(attempt["turn_id"]),
                    run_id=str(attempt["run_id"]),
                    attempt_id=str(attempt["id"]),
                    event_type="run_unknown",
                    status="outcome_unknown",
                    payload={"code": failure_code, "retryable": True},
                    created_at=now,
                )
                updated_turn = self._get_turn_connection(connection, attempt["turn_id"])
                projected = self._turn_row(updated_turn) or {}
                projected["_recovery_event"] = self._event_row(event)
                recovered.append(projected)

            remaining = max(0, batch_limit - len(recovered))
            if remaining:
                # Legacy rows with no attempt have no lease owner. Bound this
                # compatibility path with the same batch size.
                legacy_rows = connection.execute(
                    "SELECT * FROM agent_v2_turns WHERE project_id = ? AND status = 'running' "
                    "AND current_attempt_id IS NULL ORDER BY created_at, id LIMIT ?",
                    (self.project_id, remaining),
                ).fetchall()
                for turn in legacy_rows:
                    transitioned = connection.execute(
                        "UPDATE agent_v2_turns SET status = 'outcome_unknown', error_code = 'service_restarted', "
                        "error_message = '服务重启时运行结果未知，请核对后继续。', pending_json = '', "
                        "version = version + 1, updated_at = ? WHERE id = ? AND project_id = ? "
                        "AND status = 'running' AND current_attempt_id IS NULL",
                        (now, turn["id"], self.project_id),
                    )
                    if transitioned.rowcount != 1:
                        continue
                    self._settle_pending_capability_statuses_connection(
                        connection,
                        session_id=str(turn["session_id"]),
                        turn_id=str(turn["id"]),
                        run_id=f"agent_run_recovery_{uuid.uuid4().hex}",
                        attempt_id=f"agent_attempt_recovery_{uuid.uuid4().hex}",
                        declaration_state="unknown",
                        reason_code="activation_unconfirmed",
                        created_at=now,
                    )
                    event = self._append_event_connection(
                        connection,
                        str(turn["session_id"]),
                        turn_id=str(turn["id"]),
                        run_id=f"agent_run_recovery_{uuid.uuid4().hex}",
                        attempt_id=f"agent_attempt_recovery_{uuid.uuid4().hex}",
                        event_type="run_unknown",
                        status="outcome_unknown",
                        payload={"code": "service_restarted", "retryable": True},
                        created_at=now,
                    )
                    updated_turn = self._get_turn_connection(connection, turn["id"])
                    projected = self._turn_row(updated_turn) or {}
                    projected["_recovery_event"] = self._event_row(event)
                    recovered.append(projected)
        return recovered
