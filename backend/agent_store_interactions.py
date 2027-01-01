"""Deferred tool batches, author confirmations, and durable approval handoffs."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from .agent_author_constraints import (
    ANSWER_LIMITS_KEY,
    answer_constraint_sources,
    author_write_constraints,
    snapshot_constraints,
    synthetic_turn,
)
from .agent_limits import serialized_size
from .agent_store_attempts import HANDED_OFF_ATTEMPT_STATUSES, assert_attempt_transition
from .agent_store_util import AgentConflict, _attempt_usage_json, _json
from .execution_admission import ensure_payload_within_limit
from .story_state import StoryStateError

MAX_INTERACTION_ITEMS = 48
MAX_INTERACTION_ARGS_CHARS = 40_000
MAX_INTERACTION_PREVIEW_CHARS = 24_000
MAX_PENDING_BATCH_CHARS = 64_000


class AgentExpired(AgentConflict):
    status_code = 410


class AgentInteractionStoreMixin:
    """Keep approval state, checkpoint and resume attempts on the caller's transaction."""

    def _question_sources_connection(
        self, connection: sqlite3.Connection, session_id: str, turn_id: str
    ) -> dict[str, dict[str, Any]]:
        rows = connection.execute(
            "SELECT id, version, kind, status, decision_json FROM agent_v2_interactions "
            "WHERE project_id = ? AND session_id = ? AND turn_id = ? "
            "AND kind = 'question' AND status = 'resolved' ORDER BY resolved_at, rowid",
            (self.project_id, session_id, turn_id),
        )
        return answer_constraint_sources(self._interaction_row(row) for row in rows)

    def _freeze_answer_constraints(
        self, connection: sqlite3.Connection, session_id: str, turn_id: str
    ) -> None:
        turn = self._get_turn_connection(connection, turn_id)
        if turn is None or turn["session_id"] != session_id:
            raise AgentConflict("question does not belong to this turn")
        context = json.loads(turn["context_json"])
        sources = self._question_sources_connection(connection, session_id, turn_id)
        saved = context.get(ANSWER_LIMITS_KEY, {})
        if any(sources.get(key) != value for key, value in saved.items()):
            raise AgentConflict("author constraint source changed")
        if sources != saved:
            context[ANSWER_LIMITS_KEY] = sources
            ensure_payload_within_limit({"context": context})
            connection.execute(
                "UPDATE agent_v2_turns SET context_json = ? WHERE project_id = ? AND session_id = ? AND id = ?",
                (json.dumps(context, ensure_ascii=False, separators=(",", ":")), self.project_id, session_id, turn_id),
            )

    def live_author_constraints(self, session_id: str, turn_id: str) -> frozenset[str]:
        """Recheck old, resumed and running child writes against the same parent turn."""
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN")
            turn = connection.execute(
                "SELECT prompt, context_json FROM agent_v2_turns WHERE project_id = ? AND session_id = ? AND id = ?",
                (self.project_id, session_id, turn_id),
            ).fetchone()
            if turn is None:
                raise AgentConflict("author constraint source turn missing")
            context = json.loads(turn["context_json"])
            sources = self._question_sources_connection(connection, session_id, turn_id)
            if any(sources.get(key) != value for key, value in context.get(ANSWER_LIMITS_KEY, {}).items()):
                raise AgentConflict("author constraint source changed")
            return snapshot_constraints(context).union(sources, author_write_constraints(turn["prompt"]))

    def persist_deferred_interaction(
        self,
        *,
        turn_id: str,
        attempt_id: str,
        pending: Mapping[str, Any],
        result_history: list[Any],
        checkpoint: Mapping[str, Any] | None = None,
        expires_in_seconds: float = 1800.0,
        required_events: Sequence[Mapping[str, Any]] | None = None,
        usage: Mapping[str, Any] | None = None,
        worker_id: str | None = None,
        lease_token: str | None = None,
    ) -> dict[str, Any]:
        """Persist waiting state, history, and every deferred item atomically.

        ``checkpoint`` 是版本化的恢复事实（计划 §5.1#1/#2）。它和 interaction / waiting 投影 /
        事件在同一个事务里：半条暂停比没有暂停更难恢复 —— 浏览器看到「等待作者」而库里没有可
        重放的工具批次，重启后这一回合就永久卡住。
        """

        now = self._store_now()
        items = list(pending.get("items") or [])
        if not items or len(items) > MAX_INTERACTION_ITEMS:
            raise ValueError("deferred interaction payload exceeds the item limit")
        item_kinds = [str(item.get("kind") or pending.get("kind") or "approval") for item in items]
        all_child_wait = bool(item_kinds) and all(kind == "child_wait" for kind in item_kinds)
        # `child_wait` 等待的是服务端驱动的后台子任务，不套用 30 分钟作者审批超时。
        expiry: str | None = None if all_child_wait else self._lease_expiry(expires_in_seconds)
        # 审批和补充回答只能在原运行期限内恢复。把同一截止时间写进整批、单项和数据库，
        # 让重启后的倒计时与服务端的过期裁决一致。旧 checkpoint 可以没有 deadline_at。
        payload = checkpoint.get("payload") if checkpoint else None
        deadline = payload.get("deadline_at") if isinstance(payload, Mapping) else None
        if expiry and isinstance(deadline, (int, float)) and not isinstance(deadline, bool):
            if deadline < datetime.fromisoformat(expiry).timestamp():
                expiry = datetime.fromtimestamp(max(0.0, deadline), timezone.utc).isoformat(timespec="microseconds")
        batch_id = str(pending.get("batch_id") or self._id("agent_interaction_batch"))
        pending_public = dict(pending)
        pending_public.update({"batch_id": batch_id, "version": int(pending.get("version") or 1), "expires_at": expiry})
        pending_items: list[dict[str, Any]] = []
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = self._lease_matches(
                connection,
                attempt_id,
                worker_id=worker_id,
                lease_token=lease_token,
            )
            if attempt is None or attempt["turn_id"] != turn_id or attempt["status"] != "running":
                raise AgentConflict("agent attempt lease is no longer active")
            history_json = json.dumps(result_history, ensure_ascii=False, separators=(",", ":"))
            transcript_snapshot_id = self._snapshot_attempt_history_connection(
                connection, attempt, result_history, created_at=now
            )
            usage_json = _attempt_usage_json(usage)
            attempt_cursor = connection.execute(
                "UPDATE agent_v2_attempts SET status = 'waiting_user', result_history_json = ?, "
                "usage_json = COALESCE(?, usage_json), transcript_snapshot_id = ?, "
                "lease_token = NULL, lease_expires_at = NULL, "
                "version = version + 1 WHERE id = ? AND status = 'running'",
                (history_json, usage_json, transcript_snapshot_id, attempt_id),
            )
            if attempt_cursor.rowcount != 1:
                raise AgentConflict("agent attempt lease is no longer active")
            for item in items:
                tool_call_id = str(item.get("tool_call_id") or "").strip()
                if not tool_call_id:
                    raise ValueError("deferred interaction tool_call_id is required")
                interaction_id = str(item.get("interaction_id") or self._id("agent_interaction"))
                args = item.get("args") if isinstance(item.get("args"), Mapping) else item.get("args") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        pass
                args_json = json.dumps(
                    args,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    default=str,
                )
                if serialized_size(args_json) > MAX_INTERACTION_ARGS_CHARS:
                    raise ValueError("deferred interaction args payload exceeds the Agent limit")
                args_hash = hashlib.sha256(args_json.encode("utf-8")).hexdigest()
                preview = item.get("preview") if isinstance(item.get("preview"), Mapping) else {}
                preview_json = json.dumps(preview, ensure_ascii=False, separators=(",", ":"), default=str)
                if serialized_size(preview_json) > MAX_INTERACTION_PREVIEW_CHARS:
                    raise ValueError("deferred interaction preview exceeds the Agent limit")
                item_kind = str(item.get("kind") or pending.get("kind") or "approval")
                connection.execute(
                    """
                    INSERT INTO agent_v2_interactions
                    (id, batch_id, project_id, session_id, turn_id, attempt_id, tool_call_id, tool_name,
                     args_json, args_hash, preview_json, kind, status, version, expires_at, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 1, ?, ?)
                    ON CONFLICT(project_id, turn_id, tool_call_id) DO UPDATE SET
                      id = excluded.id, batch_id = excluded.batch_id, attempt_id = excluded.attempt_id,
                      tool_name = excluded.tool_name,
                      args_json = excluded.args_json, args_hash = excluded.args_hash,
                      preview_json = excluded.preview_json, kind = excluded.kind,
                      status = 'pending', version = agent_v2_interactions.version + 1,
                      expires_at = excluded.expires_at, decision_json = NULL,
                      resume_attempt_id = NULL, resolved_at = NULL
                    """,
                    (
                        interaction_id, batch_id, self.project_id, attempt["session_id"], turn_id,
                        attempt_id, tool_call_id, str(item.get("tool_name") or ""), args_json,
                        args_hash, preview_json,
                        item_kind, expiry, now,
                    ),
                )
                interaction_row = connection.execute(
                    "SELECT version FROM agent_v2_interactions WHERE id = ? AND project_id = ?",
                    (interaction_id, self.project_id),
                ).fetchone()
                projected = dict(item)
                projected.update({
                    "interaction_id": interaction_id,
                    "version": int(interaction_row["version"] if interaction_row else 1),
                    "expires_at": expiry,
                    "status": "pending",
                })
                pending_items.append(projected)
            pending_public["items"] = pending_items
            pending_json = json.dumps(pending_public, ensure_ascii=False, separators=(",", ":"))
            if serialized_size(pending_json) > MAX_PENDING_BATCH_CHARS:
                raise ValueError("deferred interaction batch exceeds the Agent limit")
            turn_cursor = connection.execute(
                "UPDATE agent_v2_turns SET status = 'waiting_user', pending_json = ?, message_history_json = ?, current_attempt_id = ?, version = version + 1, updated_at = ? WHERE id = ? AND project_id = ?",
                (pending_json, history_json, attempt_id, now, turn_id, self.project_id),
            )
            if turn_cursor.rowcount != 1:
                raise AgentConflict("agent turn is no longer writable")
            event_rows: list[sqlite3.Row] = []
            for required_event in required_events or ():
                event_rows.append(
                    self._append_event_connection(
                        connection,
                        str(attempt["session_id"]),
                        turn_id=turn_id,
                        run_id=str(attempt["run_id"]),
                        attempt_id=attempt_id,
                        event_type=str(required_event.get("type") or "interaction_required"),
                        status="waiting_user",
                        payload=required_event.get("payload") if isinstance(required_event.get("payload"), Mapping) else {},
                        created_at=now,
                    )
                )
            if checkpoint is not None:
                self._save_checkpoint_connection(
                    connection,
                    checkpoint,
                    session_id=str(attempt["session_id"]),
                    turn_id=turn_id,
                    attempt_id=attempt_id,
                    run_id=str(attempt["run_id"]),
                    created_at=now,
                    transcript_snapshot_id=transcript_snapshot_id,
                    transcript_messages=result_history,
                )
            event_rows.append(
                self._append_event_connection(
                    connection,
                    str(attempt["session_id"]),
                    turn_id=turn_id,
                    run_id=str(attempt["run_id"]),
                    attempt_id=attempt_id,
                    event_type="run_waiting",
                    status="waiting_user",
                    payload={
                        "kind": pending_public.get("kind"),
                        **({"usage": _json(usage_json, {})} if usage_json is not None else {}),
                    },
                    created_at=now,
                )
            )
            row = self._get_turn_connection(connection, turn_id)
        turn_value = self._turn_row(row) or {}
        # Keep the historical direct-store return shape (a turn row) while
        # carrying the atomically committed event rows for the service fanout.
        turn_value["events"] = [self._event_row(event) for event in event_rows]
        return turn_value

    @staticmethod
    def _interaction_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        item = dict(row)
        for key, default in (
            ("args_json", {}),
            ("preview_json", {}),
            ("decision_json", None),
        ):
            if key in item:
                item[key.removesuffix("_json")] = _json(item.pop(key), default)
        return item

    def list_interactions(self, turn_id: str, *, include_resolved: bool = True) -> list[dict[str, Any]]:
        query = "SELECT * FROM agent_v2_interactions WHERE turn_id = ? AND project_id = ?"
        values: list[Any] = [turn_id, self.project_id]
        if not include_resolved:
            query += " AND status = 'pending'"
        query += " ORDER BY created_at, id"
        with self._lock, self._connect() as connection:
            rows = connection.execute(query, values).fetchall()
        return [self._interaction_row(row) for row in rows if row is not None]

    def _get_interaction_connection(
        self, connection: sqlite3.Connection, interaction_id: str
    ) -> sqlite3.Row | None:
        return connection.execute(
            "SELECT * FROM agent_v2_interactions WHERE id = ? AND project_id = ?",
            (interaction_id, self.project_id),
        ).fetchone()

    def get_interaction(self, interaction_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = self._get_interaction_connection(connection, interaction_id)
        return self._interaction_row(row)

    @staticmethod
    def _author_confirmation_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        item = dict(row)
        item["scope"] = _json(item.pop("scope_json", "{}"), {})
        return item

    def record_author_confirmation(
        self,
        *,
        session_id: str,
        turn_id: str,
        attempt_id: str,
        proposal_ids: Sequence[str],
        action: str = "apply_story_proposals",
    ) -> dict[str, Any]:
        """Persist one server-resolved author adoption scope for this turn.

        The caller resolves the exact proposal set from the author's own
        message against this session's pending proposals; this method only
        freezes the version evidence that the execution gateway re-checks.
        """

        ids = [str(item) for item in proposal_ids]
        if not ids:
            raise StoryStateError("author confirmation requires at least one proposal")
        versions: dict[str, str] = {}
        fingerprints: dict[str, str] = {}
        for proposal_id in ids:
            proposal = self.story_store.get_proposal(proposal_id)
            if proposal is None:
                raise StoryStateError(f"proposal_not_found: {proposal_id}")
            versions[proposal_id] = str(proposal.get("payload_hash") or "")
            fingerprints[proposal_id] = str(proposal.get("source_fingerprint") or "")
        scope = {
            "action": action,
            "proposal_ids": sorted(set(ids)),
            "proposal_versions": versions,
            "source_fingerprints": fingerprints,
        }
        now = self._store_now()
        with self._lock, self._connect() as connection:
            # A retry or a late worker must not sign a different proposal set
            # (or a newer proposal version) with an earlier author message.
            connection.execute(
                """
                INSERT INTO agent_v2_author_confirmations
                (id, project_id, session_id, turn_id, attempt_id, action, scope_json, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)
                ON CONFLICT(project_id, turn_id, action) DO NOTHING
                """,
                (
                    self._id("agent_confirmation"),
                    self.project_id,
                    session_id,
                    turn_id,
                    attempt_id,
                    action,
                    json.dumps(scope, ensure_ascii=False, separators=(",", ":")),
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_author_confirmations WHERE project_id = ? AND turn_id = ? AND action = ?",
                (self.project_id, turn_id, action),
            ).fetchone()
            saved = self._author_confirmation_row(row)
            if (
                not saved or saved["session_id"] != session_id
                or saved["scope"] != scope or saved["status"] != "active"
            ):
                raise AgentConflict("author confirmation scope changed")
            return saved

    def get_author_confirmation(
        self,
        *,
        turn_id: str,
        action: str = "apply_story_proposals",
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_author_confirmations "
                "WHERE project_id = ? AND turn_id = ? AND action = ? AND status = 'active'",
                (self.project_id, turn_id, action),
            ).fetchone()
            if row is not None:
                # Retain historical evidence, but never reuse a generated prompt
                # as a live author decision when resuming an older turn.
                turn = self._get_turn_connection(connection, turn_id)
                if (
                    turn is None or turn["session_id"] != row["session_id"]
                    or synthetic_turn(json.loads(turn["context_json"]))
                ):
                    return None
        return self._author_confirmation_row(row)

    def _close_expired_turn_connection(
        self,
        connection: sqlite3.Connection,
        *,
        turn_id: str,
        now: str,
    ) -> tuple[sqlite3.Row | None, sqlite3.Row | None]:
        """Close a waiting turn after an interaction expiry in one transaction."""

        turn = self._get_turn_connection(connection, turn_id)
        if turn is None or str(turn["status"]) != "waiting_user":
            return turn, None
        attempt_id = str(turn["current_attempt_id"] or "")
        attempt = self._get_attempt_connection(connection, attempt_id)
        if attempt is not None and str(attempt["status"]) == "waiting_user":
            connection.execute(
                "UPDATE agent_v2_attempts SET status = 'expired', error_code = 'interaction_expired', error_message = '作者交互已过期。', completed_at = ?, version = version + 1 WHERE id = ? AND project_id = ? AND status = 'waiting_user'",
                (now, attempt_id, self.project_id),
            )
        connection.execute(
            "UPDATE agent_v2_turns SET status = 'expired', error_code = 'interaction_expired', error_message = '作者交互已过期，请重试并重新审批。', pending_json = '', version = version + 1, updated_at = ? WHERE id = ? AND project_id = ? AND status = 'waiting_user'",
            (now, turn_id, self.project_id),
        )
        # 父回合因过期进入终态时，级联取消该回合下仍在排队/运行的子代理，避免后台继续空烧 API。
        active_children = connection.execute(
            "SELECT child_run_id, current_attempt_id, budget_used FROM agent_v2_child_runs "
            "WHERE project_id = ? AND parent_turn_id = ? AND status IN ('planned', 'running')",
            (self.project_id, turn_id),
        ).fetchall()
        for child_row in active_children:
            child_attempt_id = str(child_row["current_attempt_id"] or "")
            if child_attempt_id:
                connection.execute(
                    "UPDATE agent_v2_child_attempts SET status = 'cancelled', error_code = 'parent_cancelled', "
                    "updated_at = ?, completed_at = ? WHERE project_id = ? AND attempt_id = ? AND status = 'running'",
                    (now, now, self.project_id, child_attempt_id),
                )
            if float(child_row["budget_used"] or 0.0) <= 0.0:
                connection.execute(
                    "UPDATE agent_v2_child_runs SET status = 'cancelled', budget_reserved = 0, "
                    "cancel_version = cancel_version + 1, error_code = 'parent_cancelled', updated_at = ? "
                    "WHERE project_id = ? AND child_run_id = ?",
                    (now, self.project_id, str(child_row["child_run_id"])),
                )
            else:
                connection.execute(
                    "UPDATE agent_v2_child_runs SET status = 'cancelled', "
                    "cancel_version = cancel_version + 1, error_code = 'parent_cancelled', updated_at = ? "
                    "WHERE project_id = ? AND child_run_id = ?",
                    (now, self.project_id, str(child_row["child_run_id"])),
                )
            self._record_author_child_result(connection, str(child_row["child_run_id"]))
        refreshed_attempt = self._get_attempt_connection(connection, attempt_id)
        event = self._append_event_connection(
            connection,
            str(turn["session_id"]),
            turn_id=turn_id,
            run_id=str(attempt["run_id"] if attempt is not None else f"agent_run_expired_{uuid.uuid4().hex}"),
            attempt_id=attempt_id or f"agent_attempt_expired_{uuid.uuid4().hex}",
            event_type="run_expired",
            status="expired",
            payload={"code": "interaction_expired", "retryable": True},
            created_at=now,
        )
        return refreshed_attempt, event

    def expire_due_interactions(self) -> list[dict[str, Any]]:
        """Make expired pending interactions and their turns terminal."""

        now = self._store_now()
        expired: list[dict[str, Any]] = []
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                "SELECT * FROM agent_v2_interactions WHERE project_id = ? AND status = 'pending' AND kind != 'child_wait' AND expires_at IS NOT NULL AND expires_at <= ? ORDER BY created_at, id",
                (self.project_id, now),
            ).fetchall()
            touched_turns: set[str] = set()
            for row in rows:
                interaction = self._interaction_row(row) or {}
                cursor = connection.execute(
                    "UPDATE agent_v2_interactions SET status = 'expired', version = version + 1, resolved_at = COALESCE(resolved_at, ?) WHERE id = ? AND project_id = ? AND status = 'pending'",
                    (now, interaction["id"], self.project_id),
                )
                if cursor.rowcount != 1:
                    continue
                refreshed = self._interaction_row(
                    self._get_interaction_connection(connection, interaction["id"])
                ) or interaction
                self._mark_pending_item_connection(
                    connection,
                    turn_id=str(interaction["turn_id"]),
                    interaction=refreshed,
                    status="expired",
                )
                touched_turns.add(str(interaction["turn_id"]))
            for turn_id in sorted(touched_turns):
                attempt, event = self._close_expired_turn_connection(
                    connection,
                    turn_id=turn_id,
                    now=now,
                )
                if event is not None:
                    turn = self._get_turn_connection(connection, turn_id)
                    expired.append(
                        {
                            "turn": self._turn_row(turn),
                            "attempt": self._attempt_row(attempt),
                            "event": self._event_row(event),
                        }
                    )
        return expired

    def mark_interaction_stale(
        self,
        *,
        turn_id: str,
        interaction_id: str | None = None,
        tool_call_id: str | None = None,
        reason: str = "approved target changed",
    ) -> dict[str, Any]:
        """Record that a previously approved preview can no longer be used."""

        if not interaction_id and not tool_call_id:
            raise ValueError("interaction_id or tool_call_id is required")
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            clauses = ["turn_id = ?", "project_id = ?"]
            values: list[Any] = [turn_id, self.project_id]
            if interaction_id:
                clauses.append("id = ?")
                values.append(interaction_id)
            else:
                clauses.append("tool_call_id = ?")
                values.append(tool_call_id)
            row = connection.execute(
                f"SELECT * FROM agent_v2_interactions WHERE {' AND '.join(clauses)} LIMIT 1",
                values,
            ).fetchone()
            if row is None:
                raise KeyError("agent interaction not found")
            interaction = self._interaction_row(row) or {}
            if str(interaction.get("status")) == "stale":
                return interaction
            if str(interaction.get("status")) not in {"pending", "resolved"}:
                raise AgentConflict("agent interaction cannot be marked stale")
            now = self._store_now()
            cursor = connection.execute(
                "UPDATE agent_v2_interactions SET status = 'stale', version = version + 1, resolved_at = COALESCE(resolved_at, ?) WHERE id = ? AND project_id = ? AND status IN ('pending', 'resolved')",
                (now, interaction["id"], self.project_id),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("agent interaction changed before stale update")
            refreshed = self._interaction_row(
                self._get_interaction_connection(connection, interaction["id"])
            ) or interaction
            self._mark_pending_item_connection(
                connection,
                turn_id=turn_id,
                interaction=refreshed,
                status="stale",
            )
            attempt_id = str(refreshed.get("resume_attempt_id") or refreshed.get("attempt_id") or "")
            attempt = self._get_attempt_connection(connection, attempt_id)
            if attempt is not None:
                event = self._append_event_connection(
                    connection,
                    str(attempt["session_id"]),
                    turn_id=turn_id,
                    run_id=str(attempt["run_id"]),
                    attempt_id=attempt_id,
                    event_type="approval_stale",
                    status="failed",
                    payload={"code": "approval_stale", "message": reason},
                    created_at=now,
                )
            else:
                event = None
        refreshed["event"] = self._event_row(event) if event is not None else None
        return refreshed

    def _cancel_pending_interactions_connection(
        self, connection: sqlite3.Connection, *, turn_id: str, now: str
    ) -> None:
        connection.execute(
            "UPDATE agent_v2_interactions SET status = 'canceled', version = version + 1, "
            "resolved_at = COALESCE(resolved_at, ?) WHERE turn_id = ? AND project_id = ? AND status = 'pending'",
            (now, turn_id, self.project_id),
        )

    def _mark_pending_item_connection(
        self,
        connection: sqlite3.Connection,
        *,
        turn_id: str,
        interaction: Mapping[str, Any],
        status: str,
    ) -> None:
        """Keep the public pending batch projection in sync with one CAS result."""

        row = connection.execute(
            "SELECT pending_json FROM agent_v2_turns WHERE id = ? AND project_id = ?",
            (turn_id, self.project_id),
        ).fetchone()
        pending = _json(row["pending_json"] if row is not None else "", {})
        if not isinstance(pending, Mapping):
            return
        items = []
        selected_id = str(interaction.get("id") or "")
        selected_call_id = str(interaction.get("tool_call_id") or "")
        for raw_item in pending.get("items") or []:
            if not isinstance(raw_item, Mapping):
                continue
            item = dict(raw_item)
            if (
                str(item.get("interaction_id") or "") == selected_id
                or str(item.get("tool_call_id") or "") == selected_call_id
            ):
                item["status"] = status
                item["version"] = int(interaction.get("version") or item.get("version") or 1)
            else:
                item.setdefault("status", "pending")
            items.append(item)
        projected = dict(pending)
        projected["items"] = items
        connection.execute(
            "UPDATE agent_v2_turns SET pending_json = ?, version = version + 1, updated_at = ? WHERE id = ? AND project_id = ?",
            (
                json.dumps(projected, ensure_ascii=False, separators=(",", ":")),
                self._store_now(),
                turn_id,
                self.project_id,
            ),
        )

    def _create_resume_attempt_connection(
        self,
        connection: sqlite3.Connection,
        *,
        turn_id: str,
        interaction: Mapping[str, Any],
        now: str,
    ) -> dict[str, Any]:
        """Create the next attempt for a fully resolved interaction batch."""

        turn = self._get_turn_connection(connection, turn_id)
        if turn is None:
            raise KeyError("agent turn not found")

        previous_attempt_id = str(turn["current_attempt_id"] or interaction.get("attempt_id") or "")
        previous_attempt = self._get_attempt_connection(connection, previous_attempt_id)
        # Idempotency is scoped to this interaction. A turn can contain
        # several sequential question/approval pauses, so an older
        # ``approval_resume`` attempt must not block a new one.
        existing_resume_id = str(interaction.get("resume_attempt_id") or "")
        if existing_resume_id:
            existing_resume = self._get_attempt_connection(connection, existing_resume_id)
            if (
                existing_resume is not None
                and str(existing_resume["id"]) != previous_attempt_id
                and (
                    previous_attempt is None
                    or int(existing_resume["attempt_no"] or 0) > int(previous_attempt["attempt_no"] or 0)
                )
            ):
                return self._attempt_row(existing_resume) or {}
        base_history = _json(previous_attempt["result_history_json"] if previous_attempt else "[]", [])
        config = _json(previous_attempt["config_json"] if previous_attempt else "{}", {})
        all_decisions = connection.execute(
            "SELECT tool_call_id, decision_json FROM agent_v2_interactions WHERE turn_id = ? AND project_id = ? AND attempt_id = ? AND status = 'resolved' ORDER BY created_at, id",
            (turn_id, self.project_id, previous_attempt_id),
        ).fetchall()
        deferred_results = {
            str(item["tool_call_id"]): _json(item["decision_json"], {})
            for item in all_decisions
        }
        attempt_count = int(turn["attempt_count"] or 0) + 1
        resume_id = self._id("agent_attempt")
        resume_run_id = self._id("agent_run")
        previous_status = str(previous_attempt["status"]) if previous_attempt is not None else ""
        if previous_status and previous_status not in HANDED_OFF_ATTEMPT_STATUSES:
            # 已经交接过的回合被第二次决定命中时不再迁移（上面已按 resume_attempt_id 早退），
            # 除此之外都必须走表：`running → resolved`（没暂停过就「批准」）在这里挡，
            # 而不是靠 UPDATE 的 WHERE 少写一行、把非法交接变成静默无操作。
            assert_attempt_transition(previous_status, "resolved")
        connection.execute(
            "UPDATE agent_v2_attempts SET status = 'resolved', completed_at = ?, version = version + 1 WHERE id = ? AND status = 'waiting_user'",
            (now, previous_attempt_id),
        )
        connection.execute(
            """
            INSERT INTO agent_v2_attempts
            (id, project_id, session_id, turn_id, run_id, attempt_no, trigger, status,
             base_history_json, deferred_results_json, config_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'approval_resume', 'queued', ?, ?, ?, ?)
            """,
            (
                resume_id, self.project_id, turn["session_id"], turn_id, resume_run_id,
                attempt_count, json.dumps(base_history, ensure_ascii=False, separators=(",", ":")),
                json.dumps(deferred_results, ensure_ascii=False, separators=(",", ":")),
                json.dumps(config, ensure_ascii=False, separators=(",", ":")), now,
            ),
        )
        connection.execute(
            "UPDATE agent_v2_interactions SET resume_attempt_id = ? WHERE id = ? AND project_id = ? AND status = 'resolved' AND resume_attempt_id IS NULL",
            (resume_id, interaction["id"], self.project_id),
        )
        connection.execute(
            "UPDATE agent_v2_turns SET status = 'queued', pending_json = '', current_attempt_id = ?, attempt_count = ?, version = version + 1, updated_at = ? WHERE id = ? AND project_id = ?",
            (resume_id, attempt_count, now, turn_id, self.project_id),
        )
        resume_row = self._get_attempt_connection(connection, resume_id)
        return self._attempt_row(resume_row) or {}

    def resolve_interaction(
        self,
        *,
        turn_id: str,
        interaction_id: str | None = None,
        tool_call_id: str | None = None,
        version: int | None = None,
        decision: Mapping[str, Any],
    ) -> dict[str, Any]:
        """CAS one interaction and create at most one durable resume attempt."""

        now = self._store_now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            clauses = ["turn_id = ?", "project_id = ?"]
            values: list[Any] = [turn_id, self.project_id]
            if interaction_id:
                clauses.append("id = ?")
                values.append(interaction_id)
            if tool_call_id:
                clauses.append("tool_call_id = ?")
                values.append(tool_call_id)
            if not interaction_id and not tool_call_id:
                raise ValueError("interaction_id or tool_call_id is required")
            row = connection.execute(
                f"SELECT * FROM agent_v2_interactions WHERE {' AND '.join(clauses)} LIMIT 1",
                values,
            ).fetchone()
            if row is None:
                raise KeyError("agent interaction not found")
            interaction = self._interaction_row(row) or {}
            if interaction.get("expires_at") and str(interaction["expires_at"]) <= now and interaction["status"] == "pending":
                connection.execute(
                    "UPDATE agent_v2_interactions SET status = 'expired', version = version + 1, resolved_at = ? WHERE id = ?",
                    (now, interaction["id"]),
                )
                interaction["status"] = "expired"
                interaction["version"] = int(interaction.get("version") or 1) + 1
                self._mark_pending_item_connection(
                    connection,
                    turn_id=turn_id,
                    interaction=interaction,
                    status="expired",
                )
                self._close_expired_turn_connection(connection, turn_id=turn_id, now=now)
                # Make the terminal interaction fact durable before surfacing
                # the HTTP 410.  Raising before commit would roll this update
                # back and make an expired decision appear pending forever.
                connection.commit()
                raise AgentExpired("agent interaction has expired")
            if interaction["status"] == "expired":
                raise AgentExpired("agent interaction has expired")
            if interaction["status"] == "stale":
                raise AgentConflict("agent interaction is stale and requires a new preview")
            if interaction.get("kind") == "approval" and (
                not isinstance(decision, Mapping) or not isinstance(decision.get("approved"), bool)
            ):
                raise ValueError("approval decision requires a boolean approved field")
            requested_version = int(version or interaction.get("version") or 1)
            decision_json = json.dumps(dict(decision), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            existing_json = json.dumps(interaction.get("decision") or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            if interaction["status"] in {"resolved", "canceled"}:
                if existing_json == decision_json:
                    if interaction["status"] == "resolved":
                        turn = connection.execute(
                            "SELECT status FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                            (turn_id, self.project_id),
                        ).fetchone()
                        pending_count = connection.execute(
                            "SELECT COUNT(*) AS count FROM agent_v2_interactions WHERE turn_id = ? AND project_id = ? AND status = 'pending'",
                            (turn_id, self.project_id),
                        ).fetchone()
                        if (
                            turn is not None
                            and str(turn["status"]) == "waiting_user"
                            and int(pending_count["count"] if pending_count else 0) == 0
                        ):
                            resume_attempt = self._create_resume_attempt_connection(
                                connection,
                                turn_id=turn_id,
                                interaction=interaction,
                                now=now,
                            )
                            return {
                                **interaction,
                                "idempotent": True,
                                "resume_attempt": resume_attempt,
                            }
                    return {**interaction, "idempotent": True, "resume_attempt": None}
                raise AgentConflict("agent interaction already has a conflicting decision")
            if requested_version != int(interaction.get("version") or 1):
                raise AgentConflict("agent interaction version conflict")
            cursor = connection.execute(
                """
                UPDATE agent_v2_interactions
                SET status = 'resolved', decision_json = ?, resolved_at = ?, version = version + 1
                WHERE id = ? AND project_id = ? AND status = 'pending' AND version = ?
                """,
                (decision_json, now, interaction["id"], self.project_id, requested_version),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("agent interaction version conflict")
            interaction = self._interaction_row(
                self._get_interaction_connection(connection, interaction["id"])
            ) or {}
            if interaction.get("kind") == "question":
                self._freeze_answer_constraints(connection, interaction["session_id"], turn_id)
            # 批次算账的范围是**这一次 attempt**。上一个 attempt 留下的 expired/canceled 行是历史事实，
            # 不是这一批的欠账：按回合算的话，作者刚在这张新鲜卡上做出的决定会被那具尸体否掉 ——
            # 决定落了库、却拿 410、连恢复 attempt 都不建（专项进度 §46 缺陷 ①）。
            # 没有 attempt 归属的老行（更早的库里这批行不全）退回按回合算，宁可保守也不放开判据。
            batch_attempt = str(interaction.get("attempt_id") or "")
            batch_scope = " AND attempt_id = ?" if batch_attempt else ""
            batch_values = [turn_id, self.project_id, batch_attempt] if batch_attempt else [turn_id, self.project_id]
            pending_count = connection.execute(
                "SELECT COUNT(*) AS count FROM agent_v2_interactions WHERE turn_id = ? AND project_id = ?"
                f"{batch_scope} AND status = 'pending'",
                batch_values,
            ).fetchone()
            if int(pending_count["count"] if pending_count else 0) != 0:
                self._mark_pending_item_connection(
                    connection,
                    turn_id=turn_id,
                    interaction=interaction,
                    status="resolved",
                )
                return {**interaction, "idempotent": False, "resume_attempt": None}

            blocked = connection.execute(
                "SELECT status FROM agent_v2_interactions WHERE turn_id = ? AND project_id = ?"
                f"{batch_scope} AND status IN ('expired', 'canceled', 'stale') LIMIT 1",
                batch_values,
            ).fetchone()
            if blocked is not None:
                if str(blocked["status"]) == "expired":
                    self._close_expired_turn_connection(connection, turn_id=turn_id, now=now)
                    connection.commit()
                    raise AgentExpired("agent interaction has expired")
                raise AgentConflict("agent interaction batch cannot resume after a canceled or stale item")

            resume_attempt = self._create_resume_attempt_connection(
                connection,
                turn_id=turn_id,
                interaction=interaction,
                now=now,
            )
        return {**interaction, "idempotent": False, "resume_attempt": resume_attempt}
