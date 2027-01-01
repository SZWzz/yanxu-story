"""Durable, project-scoped storage for the rebuilt StoryIDE agent.

The store is intentionally independent from the old Agent tables.  Existing
history is left untouched, while the new conversation contract gets one small
set of tables with explicit session, turn, event, and deferred-interaction
boundaries.
"""

from __future__ import annotations

import base64
import json
import hashlib
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from .agent_contracts import (
    public_session,
    public_turn,
)
from .execution_admission import (
    AdmissionError,
    execution_admission_lock,
    ensure_payload_within_limit,
    ensure_queue_capacity,
)
from .agent_limits import serialized_size
from .agent_database import ensure_agent_database
from .story_state import StoryStateError, StoryStateStore
from .agent_store_schema import (  # noqa: F401
    AGENT_ARTIFACT_LINEAGE_SCHEMA_VERSION,
    AGENT_ANSWER_FEEDBACK_SCHEMA_VERSION,
    AGENT_ATTEMPT_USAGE_SCHEMA_VERSION,
    AGENT_CONTEXT_COMPRESSION_SCHEMA_VERSION,
    AGENT_EVENT_RECOVERY_PROTOCOL_VERSION,
    AGENT_EVENT_RECOVERY_SCHEMA_VERSION,
    AGENT_SCHEMA_VERSION,
    AGENT_TASK_BATCH_CONTROL_SCHEMA_VERSION,
    AGENT_TASK_BATCH_SCHEMA_VERSION,
    AGENT_TASK_LINK_SCHEMA_VERSION,
    AGENT_TASK_SUMMARY_SCHEMA_VERSION,
    agent_schema_version,
    agent_task_tables,
    create_event_recovery_tables,
    create_answer_feedback_tables,
    create_context_compression_tables,
    create_task_batch_control_table,
    create_task_batch_tables,
    create_task_decision_indexes,
    create_task_session_indexes,
    create_task_summary_indexes,
    ensure_agent_identity_table,
    initialize_agent_schema,
    initialize_task_schema,
    preflight_task_schema,
)
# Keep the established import surface while each implementation has one owner.
from .agent_store_attempts import (  # noqa: F401
    ACTIVE_ATTEMPT_STATUSES,
    ALL_ATTEMPT_STATUSES,
    ALLOWED_ATTEMPT_TRANSITIONS,
    ATTEMPT_TERMINAL_STATUSES,
    HANDED_OFF_ATTEMPT_STATUSES,
    MAX_ASSISTANT_TEXT_CHARS,
    TERMINAL_TURN_STATUSES,
    AgentAttemptStoreMixin,
    _aggregate_attempt_usage,
    assert_attempt_transition,
)
from .agent_store_artifacts import (  # noqa: F401
    ARTIFACT_EDITABLE_STATUSES,
    ARTIFACT_ID_PREFIX,
    ARTIFACT_STATUSES,
    MAX_ARTIFACT_CONTENT_CHARS,
    AgentArtifactStoreMixin,
)
from .agent_store_interactions import (  # noqa: F401
    MAX_INTERACTION_ARGS_CHARS,
    MAX_INTERACTION_ITEMS,
    MAX_INTERACTION_PREVIEW_CHARS,
    MAX_PENDING_BATCH_CHARS,
    AgentExpired,
    AgentInteractionStoreMixin,
)
from .agent_store_settlement import AgentSettlementStoreMixin
from .agent_store_submissions import AgentSubmissionStoreMixin
from .agent_store_transcript import (  # noqa: F401
    UNANSWERED_TOOL_RESULT_TEXT,
    _sanitize_failed_turn_history,
    MAX_TRANSCRIPT_PAGE_SIZE,
    TRANSCRIPT_CHUNK_BYTES,
    TRANSCRIPT_INLINE_BYTES,
    AgentTranscriptStoreMixin,
    _runtime_tool_entry_id,
)
from .agent_store_util import AgentConflict, _attempt_usage_json, _json, _now, task_status_for_author  # noqa: F401


SESSION_ARCHIVES = ("active", "archived", "all")
CURSOR_SEPARATOR = "|"
MAX_ACTIVE_RECOVERY_WORK = 50
MAX_RECOVERY_CANDIDATE_ROWS_PER_PROJECT = 100
MAX_CONTEXT_COMPRESSION_CHARS = 24_000


def _encode_session_cursor(updated_at: str, session_id: str) -> str:
    """An opaque (updated_at, id) position: stable against a mid-walk update."""
    raw = f"{updated_at}{CURSOR_SEPARATOR}{session_id}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_session_cursor(cursor: str) -> tuple[str, str]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        updated_at, session_id = decoded.split(CURSOR_SEPARATOR, 1)
    except Exception as exc:  # noqa: BLE001 - a cursor arrives from a client
        raise ValueError("invalid session cursor") from exc
    if not updated_at or not session_id:
        raise ValueError("invalid session cursor")
    return updated_at, session_id


def _child_run_id_of(interaction: Mapping[str, Any]) -> str:
    """交互记录里指向哪个孩子：优先 decision，其次原样的 pending 载荷。

    「等哪个孩子」必须能从持久记录里读出来：驱动那一侧只拿到孩子的行，要据此找到父任务在等的那一笔。
    """

    for holder in (interaction.get("decision"), interaction.get("pending"), interaction):
        if not isinstance(holder, Mapping):
            continue
        direct = str(holder.get("child_run_id") or "")
        if direct:
            return direct
        items = holder.get("items")
        if isinstance(items, (list, tuple)):
            for item in items:
                if isinstance(item, Mapping) and str(item.get("child_run_id") or ""):
                    return str(item["child_run_id"])
    return ""


class AgentEventCursorExpired(AgentConflict):
    """The durable cursor predates replayable rows and needs a snapshot reset."""

    def __init__(self, recovery: Mapping[str, Any]) -> None:
        super().__init__("agent event cursor expired; recover from the supplied snapshot")
        self.recovery = dict(recovery)


class AgentPayloadTooLarge(ValueError):
    """A valid Agent request exceeded its explicit UTF-8 byte budget."""

    status_code = 413


# F05 / G1（作者裁定：后端补字段）：会话列表上要写「这一格真的在等什么」，
# 而不是让前端拿 `authorization_mode` 猜待办。判据只有一个来源 —— 会话里**最新那一笔**
# 回合的耐久状态；`succeeded` / `canceled` / `expired` 都不再需要作者动手，所以映射成 None。
# 旧的失败不一直挂红：作者重跑成功之后，那一格就该安静下来。
TURN_ATTENTION = {
    "queued": "queued",
    "running": "running",
    "waiting_user": "waiting",
    "outcome_unknown": "unknown",
    "failed": "failed",
}
ATTENTION_STATES = frozenset(TURN_ATTENTION.values())
MAX_ENVELOPE_CHARS = 1_200_000
# envelope 只有 codec 能证明的两种状态：skipped 压根不写行，其余拼写都算伪造迁移记录。
HISTORY_ENVELOPE_STATUSES = frozenset({"migrated", "blocked"})
# 会话引擎只有这两个取值；写进库前先挡住，别让一个错字符串变成「谁都不认这个会话」。
AGENT_CORE_ENGINE = "storyide-agent-core"
LEGACY_ENGINE = "pydantic-ai"
# 宿主五个终态（`agent_runtime.envelope.HOST_TERMINAL_STATUSES`）。这里按字面写一份是
# 有意的：store 不许依赖 runtime（依赖方向反过来），漂移由 runtime 侧的用例抓。
CHECKPOINT_OUTCOME_STATUSES = frozenset({"completed", "suspended", "failed", "canceled", "outcome_unknown"})
# A resumable checkpoint keeps the complete paused transcript plus its tool
# batch in its bounded control envelope. This limit is intentionally independent
# of the append-only transcript body store, which is chunked and not character-capped.
MAX_CHECKPOINT_CHARS = 480_000
AGENT_EVENT_SNAPSHOT_SCHEMA_VERSION = 1
AGENT_EVENT_RETENTION_AUTO_ENABLED = False
MAX_AGENT_EVENT_SNAPSHOT_BYTES = 10 * 1024 * 1024
MAX_AGENT_EVENT_RECOVERY_TURNS = 1000
COMPRESSIBLE_AGENT_EVENT_TYPES = frozenset({
    "assistant_message_delta",
    "assistant_message_completed",
    "tool_progress",
})
MAX_AGENT_TASK_ITEMS = 32
MAX_AGENT_TASK_REQUEST_BYTES = 40 * 1024
MAX_AGENT_TASK_SUMMARY_CHARS = 20_000
MAX_AGENT_TASK_SUMMARY_REQUEST_BYTES = 78 * 1024
MAX_CONTEXT_PREPARATION_BYTES = 2 * 1024 * 1024
_COMPACTED_BUNDLE_DIAGNOSTIC_KEYS = (
    "project_summary",
    "retrieval",
    "retrieval_index",
    "reranker",
)


def _compact_prepared_bundle_for_storage(bundle: Mapping[str, Any]) -> dict[str, Any]:
    """Strip duplicate and preview-only diagnostic keys before persisting a context bundle."""

    compacted = dict(bundle)
    if "_agent_memory_snapshot" in compacted and "agent_memory_snapshot" in compacted:
        compacted.pop("_agent_memory_snapshot", None)
    if isinstance(compacted.get("manifest"), list) and "visible_sources" in compacted:
        compacted.pop("visible_sources", None)
    for key in _COMPACTED_BUNDLE_DIAGNOSTIC_KEYS:
        compacted.pop(key, None)
    return compacted


def _hydrate_prepared_bundle_from_storage(bundle: Mapping[str, Any]) -> dict[str, Any]:
    """Restore derived bundle aliases stripped before persistence."""

    hydrated = dict(bundle)
    if "_agent_memory_snapshot" not in hydrated and "agent_memory_snapshot" in hydrated:
        hydrated["_agent_memory_snapshot"] = hydrated["agent_memory_snapshot"]
    manifest = hydrated.get("manifest")
    if "visible_sources" not in hydrated and isinstance(manifest, list):
        hydrated["visible_sources"] = [
            {
                "source_id": row.get("source_id", ""),
                "type": row.get("type", ""),
                "label": row.get("label", ""),
                "path": row.get("path", ""),
                "locator": row.get("locator", ""),
                "excerpt": row.get("excerpt", ""),
                "content_fingerprint": row.get("content_fingerprint", ""),
                "revision_id": row.get("revision_id", ""),
                "project_id": row.get("project_id", ""),
            }
            for row in manifest
            if isinstance(row, Mapping)
        ]
    return hydrated


_AGENT_STORE_LOCKS: dict[Path, threading.RLock] = {}
_AGENT_STORE_LOCKS_GUARD = threading.Lock()


def _shared_agent_lock(db_path: Path) -> threading.RLock:
    key = db_path.resolve()
    with _AGENT_STORE_LOCKS_GUARD:
        lock = _AGENT_STORE_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _AGENT_STORE_LOCKS[key] = lock
        return lock


from .agent_store_compression import AgentCompressionStoreMixin
from .agent_store_child_runs import AgentChildRunStoreMixin
from .agent_store_budgets import AgentBudgetStoreMixin
from .agent_store_operations import AgentOperationStoreMixin
from .agent_store_events import AgentEventStoreMixin


class AgentStore(
    AgentAttemptStoreMixin,
    AgentInteractionStoreMixin,
    AgentArtifactStoreMixin,
    AgentSettlementStoreMixin,
    AgentSubmissionStoreMixin,
    AgentCompressionStoreMixin,
    AgentChildRunStoreMixin,
    AgentBudgetStoreMixin,
    AgentOperationStoreMixin,
    AgentEventStoreMixin,
    AgentTranscriptStoreMixin,
):
    """Persist one agent data view while enforcing the bound project's id."""

    def __init__(self, story_store: StoryStateStore) -> None:
        self.story_store = story_store
        self.project_id = story_store.project_id
        self._lock = _shared_agent_lock(story_store.agent_db_path)
        ensure_agent_database(story_store)
        self._initialize()
        self.story_store._remember_agent_store(self)

    @staticmethod
    def _store_now() -> str:
        """Keep the journal's overridable clock shared across the write paths."""
        return _now()

    def _connect(self) -> sqlite3.Connection:
        return self.story_store._open_agent_connection()

    @staticmethod
    def _id(prefix: str) -> str:
        return f"{prefix}_{uuid.uuid4().hex}"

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

    @classmethod
    def _initialize_task_schema(cls, connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.initialize_task_schema."""
        initialize_task_schema(connection)

    @staticmethod
    def get_agent_schema_version(story_store: StoryStateStore) -> int:
        """Delegate to agent_store_schema."""
        return agent_schema_version(story_store)

    def _session_row(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        item = dict(row)
        item["context"] = _json(item.pop("context_json", "{}"), {})
        item["message_history"] = _json(item.pop("message_history_json", "[]"), [])
        item["usage"] = _json(item.pop("usage_json", "{}"), {})
        item["archived"] = bool(item.get("archived", 0))
        item["team_collaboration_enabled"] = bool(item.get("team_collaboration_enabled", 0))
        raw_source = str(item.get("team_collaboration_source") or "none").strip()
        item["team_collaboration_source"] = raw_source if raw_source in {"none", "author", "agent"} else "none"
        if not str(item.get("agent_id") or "").strip():
            try:
                item["agent_id"] = self.story_store.get_agent_profile()["id"]
            except StoryStateError:
                item["agent_id"] = ""
        return item

    @staticmethod
    def public_session(session: Mapping[str, Any] | None) -> dict[str, Any] | None:
        """Remove model conversation history before a session reaches HTTP/UI."""

        return public_session(session)

    def _turn_row(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        item = dict(row)
        item["context"] = _json(item.pop("context_json", "{}"), {})
        item["message_history"] = _json(item.pop("message_history_json", "[]"), [])
        item["pending_interaction"] = _json(item.pop("pending_json", ""), None)
        item["usage"] = _json(item.pop("usage_json", "{}"), {})
        return item

    @staticmethod
    def public_turn(turn: Mapping[str, Any] | None) -> dict[str, Any] | None:
        return public_turn(turn)

    def _ensure_recovery_work_capacity_connection(
        self, connection: sqlite3.Connection, *, additional_turns: int = 0
    ) -> None:
        active = connection.execute(
            "SELECT COUNT(*) FROM agent_v2_turns WHERE project_id = ? "
            "AND status IN ('queued', 'running', 'waiting_user')",
            (self.project_id,),
        ).fetchone()
        open_candidates = connection.execute(
            "SELECT COUNT(*) FROM agent_v2_artifacts WHERE project_id = ? AND incomplete = 1 "
            "AND json_valid(source_manifest_json) "
            "AND json_type(source_manifest_json, '$.recovery') = 'object' "
            "AND COALESCE(json_extract(source_manifest_json, '$.recovery.resolution_state'), 'open') = 'open'",
            (self.project_id,),
        ).fetchone()
        count = int(active[0] if active else 0) + int(open_candidates[0] if open_candidates else 0)
        if count + max(0, int(additional_turns)) > MAX_ACTIVE_RECOVERY_WORK:
            raise AdmissionError(
                "capacity_exceeded",
                f"recovery work capacity is full ({MAX_ACTIVE_RECOVERY_WORK} active turns and open candidates)",
                status=429,
            )

    def _prune_recovery_candidate_history_connection(
        self,
        connection: sqlite3.Connection,
        *,
        created_at: str,
    ) -> None:
        rows = connection.execute(
            "SELECT artifact_id, session_id, turn_id, attempt_id, created_at "
            "FROM agent_v2_artifacts WHERE project_id = ? AND incomplete = 1 "
            "AND json_valid(source_manifest_json) "
            "AND json_type(source_manifest_json, '$.recovery') = 'object' "
            "ORDER BY created_at, artifact_id",
            (self.project_id,),
        ).fetchall()
        excess = len(rows) - MAX_RECOVERY_CANDIDATE_ROWS_PER_PROJECT + 1
        if excess <= 0:
            return
        resolved = connection.execute(
            "SELECT artifact_id, session_id, turn_id, attempt_id FROM agent_v2_artifacts "
            "WHERE project_id = ? AND incomplete = 1 AND json_valid(source_manifest_json) "
            "AND json_type(source_manifest_json, '$.recovery') = 'object' "
            "AND json_extract(source_manifest_json, '$.recovery.resolution_state') IN ('continued', 'discarded') "
            "ORDER BY created_at, artifact_id LIMIT ?",
            (self.project_id, excess),
        ).fetchall()
        if len(resolved) < excess:
            raise AgentConflict(
                "recovery candidate history capacity is exhausted by unresolved candidates"
            )
        for candidate in resolved:
            self._append_event_connection(
                connection,
                str(candidate["session_id"]),
                turn_id=str(candidate["turn_id"]),
                run_id="",
                attempt_id=str(candidate["attempt_id"]),
                event_type="recovery_candidate_pruned",
                status="pruned",
                payload={"artifact_id": str(candidate["artifact_id"]), "reason": "resolved_retention_limit"},
                created_at=created_at,
            )
            connection.execute(
                "DELETE FROM agent_v2_artifacts WHERE project_id = ? AND artifact_id = ? "
                "AND incomplete = 1",
                (self.project_id, str(candidate["artifact_id"])),
            )

    @staticmethod
    def _event_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["payload"] = _json(item.pop("payload_json", "{}"), {})
        return item

    def create_session(
        self,
        *,
        chapter_id: str | None = None,
        context: Mapping[str, Any] | None = None,
        title: str = "",
        authorization_mode: str = "auto",
        team_collaboration_enabled: bool = False,
    ) -> dict[str, Any]:
        from .agent_authorization import normalize_authorization_mode

        session_id = self._id("agent_session")
        # Preserve the Agent v2 store's historical implicit-project behavior:
        # direct Python callers may construct a project-scoped store before
        # the catalog has been touched.  The project creation and its stable
        # Agent profile happen together here.
        self.story_store.get_project()
        from .project_onboarding import mark_used

        mark_used(self.story_store)
        agent_id = str(self.story_store.get_agent_profile()["id"])
        collab_enabled = bool(team_collaboration_enabled)
        collab_source = "author" if collab_enabled else "none"
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_v2_sessions
                (id, project_id, agent_id, chapter_id, context_json, title, authorization_mode,
                 team_collaboration_enabled, team_collaboration_source,
                 message_history_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?)
                """,
                (
                    session_id,
                    self.project_id,
                    agent_id,
                    str(chapter_id).strip() if chapter_id else None,
                    json.dumps(dict(context or {}), ensure_ascii=False),
                    str(title or "").strip()[:160],
                    normalize_authorization_mode(authorization_mode),
                    1 if collab_enabled else 0,
                    collab_source,
                    now,
                    now,
                ),
            )
            connection.execute(
                """INSERT INTO agent_v2_event_state(
                    project_id, session_id, epoch, last_sequence,
                    earliest_replayable_sequence, snapshot_watermark,
                    protocol_version, cleanup_enabled, updated_at
                ) VALUES (?, ?, ?, 0, 1, 0, ?, 0, ?)""",
                (
                    self.project_id,
                    session_id,
                    uuid.uuid4().hex,
                    AGENT_EVENT_RECOVERY_PROTOCOL_VERSION,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
        return self._session_row(row)  # type: ignore[return-value]

    def update_session_authorization_mode(self, session_id: str, mode: str) -> dict[str, Any]:
        from .agent_authorization import normalize_authorization_mode

        now = _now()
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_v2_sessions
                SET authorization_mode = ?, updated_at = ?
                WHERE id = ? AND project_id = ?
                """,
                (normalize_authorization_mode(mode), now, session_id, self.project_id),
            )
            if cursor.rowcount != 1:
                raise KeyError("agent session not found")
            row = connection.execute(
                "SELECT * FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
        return self._session_row(row)  # type: ignore[return-value]

    def update_session_team_collaboration(
        self,
        session_id: str,
        enabled: bool,
        *,
        source: str = "author",
    ) -> dict[str, Any]:
        normalized_enabled = bool(enabled)
        if normalized_enabled:
            normalized_source = source if source in {"author", "agent"} else "author"
        else:
            normalized_source = "none"
        now = _now()
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_v2_sessions
                SET team_collaboration_enabled = ?, team_collaboration_source = ?, updated_at = ?
                WHERE id = ? AND project_id = ?
                """,
                (1 if normalized_enabled else 0, normalized_source, now, session_id, self.project_id),
            )
            if cursor.rowcount != 1:
                raise KeyError("agent session not found")
            row = connection.execute(
                "SELECT * FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
        return self._session_row(row)  # type: ignore[return-value]

    def save_session_subagent_definition(
        self,
        session_id: str,
        definition: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Persist one session-scoped subagent definition inside `agent_v2_sessions.context_json`."""
        import re as _re
        from .agent_child_policy import (
            CHILD_PROFILES,
            CHILD_PROFILE_READONLY,
            MAX_SESSION_SUBAGENT_DEFINITIONS,
            MODEL_TIERS,
        )

        raw_name = str(definition.get("name") or "").strip().lower()
        from .agent_experts import EXPERTS

        if raw_name in EXPERTS:
            raise ValueError("这个名字已由内置专家使用，请更换会话助手的名字。")
        if not raw_name or len(raw_name) > 64 or not _re.fullmatch(r"[a-z0-9_-]+", raw_name):
            raise ValueError("subagent definition name must be 1-64 chars of [a-zA-Z0-9_-]")
        description = str(definition.get("description") or "").strip()[:300]
        system_prompt = str(definition.get("system_prompt") or "").strip()[:4_000]
        if not description or not system_prompt:
            raise ValueError("subagent definition requires description and system_prompt")
        profile = str(definition.get("profile") or CHILD_PROFILE_READONLY).strip()
        if profile not in CHILD_PROFILES:
            raise ValueError(f"unsupported subagent profile: {profile}")
        model_tier = str(definition.get("model_tier") or "inherit").strip().lower()
        if model_tier not in MODEL_TIERS:
            model_tier = "inherit"
        raw_tools = definition.get("tools") or ()
        tools = [str(item).strip() for item in raw_tools if str(item).strip()][:32]
        now = _now()
        entry: dict[str, Any] = {
            "name": raw_name,
            "description": description,
            "system_prompt": system_prompt,
            "profile": profile,
            "model_tier": model_tier,
            "tools": tools,
            "updated_at": now,
        }
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT context_json FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
            if row is None:
                raise KeyError("agent session not found")
            context = _json(row["context_json"], {})
            if not isinstance(context, dict):
                context = {}
            defs = context.get("subagent_definitions")
            defs = dict(defs) if isinstance(defs, Mapping) else {}
            if raw_name not in defs and len(defs) >= MAX_SESSION_SUBAGENT_DEFINITIONS:
                raise ValueError(
                    f"session subagent definition limit reached ({MAX_SESSION_SUBAGENT_DEFINITIONS})"
                )
            defs[raw_name] = entry
            context["subagent_definitions"] = defs
            connection.execute(
                "UPDATE agent_v2_sessions SET context_json = ?, updated_at = ? WHERE id = ? AND project_id = ?",
                (
                    json.dumps(context, ensure_ascii=False, separators=(",", ":")),
                    now,
                    session_id,
                    self.project_id,
                ),
            )
        return dict(entry)

    def list_session_subagent_definitions(self, session_id: str) -> list[dict[str, Any]]:
        """List session-scoped subagent definitions saved on the given session."""
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT context_json FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
        if row is None:
            return []
        context = _json(row["context_json"], {})
        defs = context.get("subagent_definitions") if isinstance(context, Mapping) else None
        if not isinstance(defs, Mapping):
            return []
        return [dict(item) for item in defs.values() if isinstance(item, Mapping)]

    def get_session_subagent_definition(
        self, session_id: str, name: str
    ) -> dict[str, Any] | None:
        """Look up a single session-scoped subagent definition by normalized name."""
        key = str(name or "").strip().lower()
        if not key:
            return None
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT context_json FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
        if row is None:
            return None
        context = _json(row["context_json"], {})
        defs = context.get("subagent_definitions") if isinstance(context, Mapping) else None
        if not isinstance(defs, Mapping):
            return None
        entry = defs.get(key)
        return dict(entry) if isinstance(entry, Mapping) else None

    def list_sessions(
        self,
        *,
        limit: int = 50,
        cursor: str | None = None,
        search: str | None = None,
        archive: str = "active",
    ) -> dict[str, Any]:
        """One page of sessions, newest first, with a keyset cursor.

        `limit` alone could not page past the first 200 rows (C-SR-04), and an
        offset shifts when a row is updated mid-walk. The cursor is the last row's
        own (updated_at, id) pair, so a page can never repeat or skip a session.
        """
        limit = max(1, min(int(limit), 200))
        if archive not in SESSION_ARCHIVES:
            raise ValueError("invalid archive filter")

        where = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if archive == "active":
            where.append("archived = 0")
        elif archive == "archived":
            where.append("archived = 1")

        needle = str(search or "").strip()
        if needle:
            # `%` and `_` are part of what the author typed, not wildcards; the same
            # trap that let a directory prefix sweep sibling folders in T09.
            escaped = needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where.append(r"title LIKE ? ESCAPE '\'")
            params.append(f"%{escaped}%")

        if cursor:
            after_updated_at, after_id = _decode_session_cursor(cursor)
            where.append("(updated_at < ? OR (updated_at = ? AND id < ?))")
            params += [after_updated_at, after_updated_at, after_id]

        params.append(limit + 1)
        idle_days = 90
        idle_cutoff = (
            datetime.now(timezone.utc) - timedelta(days=idle_days)
        ).isoformat(timespec="microseconds")
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_sessions"
                " WHERE " + " AND ".join(where)
                + " ORDER BY updated_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
            page_ids = [str(row["id"]) for row in rows[:limit]]
            attention = self._attention_flags(connection, page_ids)
            # 会话会一直堆着：列表要能说出"有几个超过 N 天没动"。
            # 只报数，不自动归档 —— 归档是作者的动作，而且项目里没有定时器。
            idle_count = int(
                connection.execute(
                    "SELECT COUNT(*) FROM agent_v2_sessions"
                    " WHERE project_id = ? AND archived = 0 AND updated_at < ?",
                    (self.project_id, idle_cutoff),
                ).fetchone()[0]
            )

        has_more = len(rows) > limit
        page = list(rows[:limit])
        last = page[-1] if has_more else None
        return {
            "sessions": [
                session
                for session in (
                    self.public_session(
                        {**self._session_row(row), "attention": attention.get(str(row["id"]))}
                    )
                    for row in page
                )
                if session is not None
            ],
            "next_cursor": (
                _encode_session_cursor(str(last["updated_at"]), str(last["id"]))
                if last is not None
                else None
            ),
            "has_more": has_more,
            "idle": {"days": idle_days, "count": idle_count},
        }

    def _attention_flags(self, connection, session_ids: list[str]) -> dict[str, str | None]:
        """每个会话最新那一笔回合，映射成作者要做的事；一整页一次查，不做 N+1。

        排序用 `rowid` 而不是只靠 `created_at`：同一秒里落库的两笔回合，按 id 排是随机的，
        按插入顺序排才是「最新那一笔」。占位符只由 `?` 组成，会话 id 永远走参数。
        """

        if not session_ids:
            return {}
        placeholders = ", ".join("?" for _ in session_ids)
        rows = connection.execute(
            "SELECT session_id, status, CASE WHEN status = 'waiting_user' THEN pending_json END AS pending"
            " FROM agent_v2_turns"
            f" WHERE project_id = ? AND session_id IN ({placeholders})"
            f" ORDER BY session_id, created_at, rowid",
            (self.project_id, *session_ids),
        ).fetchall()
        newest: dict[str, str] = {}
        for row in rows:
            newest[str(row["session_id"])] = task_status_for_author(str(row["status"]), row["pending"])
        return {session_id: TURN_ATTENTION.get(newest.get(session_id, "")) for session_id in session_ids}

    def live_turn_count(self, session_id: str, connection=None) -> int:
        """Turns that are not finished: archiving must never imply cancelling them."""

        def _count(active) -> int:
            row = active.execute(
                "SELECT COUNT(*) FROM agent_v2_turns"
                " WHERE session_id = ? AND project_id = ?"
                "   AND status IN ('queued', 'running', 'waiting_user')",
                (session_id, self.project_id),
            ).fetchone()
            return int(row[0]) if row is not None else 0

        if connection is not None:
            return _count(connection)
        with self._lock, self._connect() as active:
            return _count(active)

    def update_session_metadata(
        self,
        session_id: str,
        *,
        title: str | None = None,
        archived: bool | None = None,
        expected_updated_at: str,
    ) -> dict[str, Any]:
        """Rename or archive under a compare-and-swap on the row's own version.

        Every check and the write happen in one transaction: a client must not be
        able to archive a session that started a turn a moment earlier, and a lost
        version has to be reported rather than quietly overwritten.
        """
        if title is None and archived is None:
            raise ValueError("nothing to change")
        if not str(expected_updated_at or "").strip():
            raise ValueError("expected_updated_at is required")

        normalized_title: str | None = None
        if title is not None:
            normalized_title = str(title).strip()[:160]
            if not normalized_title:
                raise ValueError("title cannot be empty")

        now = _now()
        with self._lock, self._connect() as connection:
            current = connection.execute(
                "SELECT * FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
            if current is None:
                raise KeyError("agent session not found")
            if str(current["updated_at"]) != str(expected_updated_at):
                raise AgentConflict("session metadata precondition failed")
            if archived and self.live_turn_count(session_id, connection):
                raise AgentConflict("session is still running a turn")

            sets = ["updated_at = ?"]
            params: list[Any] = [now]
            if normalized_title is not None:
                sets.append("title = ?")
                params.append(normalized_title)
            if archived is not None:
                sets.append("archived = ?")
                params.append(1 if archived else 0)
            params += [session_id, self.project_id, str(expected_updated_at)]
            cursor = connection.execute(
                "UPDATE agent_v2_sessions SET " + ", ".join(sets)
                + " WHERE id = ? AND project_id = ? AND updated_at = ?",
                params,
            )
            if cursor.rowcount != 1:
                raise AgentConflict("session metadata precondition failed")
            row = connection.execute(
                "SELECT * FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()

        session = self.public_session(self._session_row(row))
        if session is None:  # pragma: no cover - the row was just written
            raise KeyError("agent session not found")
        return session

    def delete_session(self, session_id: str, *, expected_updated_at: str) -> None:
        """Permanently delete an archived session and its session-owned history.

        The row version, archive state, live-turn guard, dependent task review rows,
        and cascading child deletion share one immediate transaction. A concurrent
        turn cannot slip between the guard and delete, and task summaries that cite
        this session's turns/artifacts are removed before their source rows.
        """
        if not str(expected_updated_at or "").strip():
            raise ValueError("expected_updated_at is required")

        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                current = connection.execute(
                    "SELECT * FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                    (session_id, self.project_id),
                ).fetchone()
                if current is None:
                    raise KeyError("agent session not found")
                if str(current["updated_at"]) != str(expected_updated_at):
                    raise AgentConflict("session metadata precondition failed")
                if not bool(current["archived"]):
                    raise AgentConflict("session must be archived before deletion")
                if self.live_turn_count(session_id, connection):
                    raise AgentConflict("session is still running a turn")

                turn_ids = [
                    str(row[0])
                    for row in connection.execute(
                        "SELECT id FROM agent_v2_turns WHERE session_id = ? AND project_id = ?",
                        (session_id, self.project_id),
                    ).fetchall()
                ]
                artifact_ids = [
                    str(row[0])
                    for row in connection.execute(
                        "SELECT artifact_id FROM agent_v2_artifacts WHERE session_id = ? AND project_id = ?",
                        (session_id, self.project_id),
                    ).fetchall()
                ]
                if turn_ids or artifact_ids:
                    turn_placeholders = ", ".join("?" for _ in turn_ids)
                    artifact_placeholders = ", ".join("?" for _ in artifact_ids)
                    source_clauses: list[str] = []
                    source_params: list[str] = []
                    if turn_ids:
                        source_clauses.append(f"source_turn_id IN ({turn_placeholders})")
                        source_params.extend(turn_ids)
                    if artifact_ids:
                        source_clauses.append(f"source_artifact_id IN ({artifact_placeholders})")
                        source_params.extend(artifact_ids)
                    source_filter = " OR ".join(source_clauses)
                    # Multi-target task summary/decision tables were retired in schema v34.
                    del source_filter, source_params

                try:
                    connection.execute(
                        "DELETE FROM agent_v2_history_search_fts WHERE project_id = ? AND session_id = ?",
                        (self.project_id, session_id),
                    )
                except sqlite3.OperationalError:
                    # The optional FTS5 module may be unavailable on a host that
                    # opened a vault created by an FTS5-enabled host. The durable
                    # messages/terms still cascade with the session row below.
                    pass

                cursor = connection.execute(
                    "DELETE FROM agent_v2_sessions"
                    " WHERE id = ? AND project_id = ? AND archived = 1 AND updated_at = ?",
                    (session_id, self.project_id, str(expected_updated_at)),
                )
                if cursor.rowcount != 1:
                    raise AgentConflict("session metadata precondition failed")
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
        return self._session_row(row)

    def save_context_preparation(
        self,
        session_id: str,
        *,
        preparation_id: str,
        fingerprint: str,
        input_fingerprint: str,
        source_generation: str | None,
        memory_revision: int,
        bundle: Mapping[str, Any],
        dependencies: Mapping[str, Any],
    ) -> None:
        compacted_bundle = _compact_prepared_bundle_for_storage(bundle)
        bundle_json = json.dumps(compacted_bundle, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        dependencies_json = json.dumps(
            dict(dependencies), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        if len(bundle_json.encode("utf-8")) + len(dependencies_json.encode("utf-8")) > MAX_CONTEXT_PREPARATION_BYTES:
            raise AgentPayloadTooLarge("prepared context exceeds 2 MiB")
        now = _now()
        expires_at = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat(timespec="seconds")
        with self._lock, self._connect() as connection:
            connection.execute(
                """DELETE FROM agent_v2_context_preparations
                WHERE project_id = ? AND session_id = ? AND expires_at <= ?""",
                (self.project_id, session_id, now),
            )
            connection.execute(
                """INSERT INTO agent_v2_context_preparations(
                    project_id, session_id, preparation_id, fingerprint, input_fingerprint,
                    source_generation, memory_revision, bundle_json, dependencies_json,
                    expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, session_id, preparation_id) DO UPDATE SET
                    fingerprint = excluded.fingerprint,
                    input_fingerprint = excluded.input_fingerprint,
                    source_generation = excluded.source_generation,
                    memory_revision = excluded.memory_revision,
                    bundle_json = excluded.bundle_json,
                    dependencies_json = excluded.dependencies_json,
                    expires_at = excluded.expires_at,
                    created_at = excluded.created_at""",
                (
                    self.project_id,
                    session_id,
                    preparation_id,
                    fingerprint,
                    input_fingerprint,
                    source_generation,
                    max(0, int(memory_revision)),
                    bundle_json,
                    dependencies_json,
                    expires_at,
                    now,
                ),
            )
            connection.execute(
                """DELETE FROM agent_v2_context_preparations
                WHERE project_id = ? AND session_id = ? AND preparation_id NOT IN (
                    SELECT preparation_id FROM agent_v2_context_preparations
                    WHERE project_id = ? AND session_id = ?
                    ORDER BY created_at DESC, preparation_id DESC LIMIT 8
                )""",
                (self.project_id, session_id, self.project_id, session_id),
            )

    def get_context_preparation(
        self,
        session_id: str,
        preparation_id: str,
    ) -> dict[str, Any] | None:
        now = _now()
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM agent_v2_context_preparations
                WHERE project_id = ? AND session_id = ? AND preparation_id = ?
                  AND expires_at > ?""",
                (self.project_id, session_id, preparation_id, now),
            ).fetchone()
        if row is None:
            return None
        raw_bundle = _json(row["bundle_json"], {})
        bundle = (
            _hydrate_prepared_bundle_from_storage(raw_bundle)
            if isinstance(raw_bundle, Mapping)
            else {}
        )
        return {
            "project_id": str(row["project_id"]),
            "session_id": str(row["session_id"]),
            "preparation_id": str(row["preparation_id"]),
            "fingerprint": str(row["fingerprint"]),
            "input_fingerprint": str(row["input_fingerprint"]),
            "source_generation": str(row["source_generation"] or "") or None,
            "memory_revision": int(row["memory_revision"] or 0),
            "bundle": bundle,
            "dependencies": _json(row["dependencies_json"], {}),
            "expires_at": str(row["expires_at"]),
            "created_at": str(row["created_at"]),
        }

    def record_session_summary(
        self,
        session_id: str,
        *,
        summary: str,
        source_turn_id: str,
        scope_fingerprint: str,
    ) -> dict[str, Any]:
        from .agent_history import upsert_session_summary_connection

        clean_summary = str(summary or "").strip()
        clean_turn_id = str(source_turn_id or "").strip()
        if not clean_summary or not clean_turn_id:
            raise ValueError("session summary and source turn are required")
        with self._lock, self._connect() as connection:
            source = connection.execute(
                """SELECT 1 FROM agent_v2_turns
                WHERE project_id = ? AND session_id = ? AND id = ?""",
                (self.project_id, session_id, clean_turn_id),
            ).fetchone()
            if source is None:
                raise KeyError("summary source turn not found in this session")
            row = upsert_session_summary_connection(
                connection,
                project_id=self.project_id,
                session_id=str(session_id),
                source_turn_id=clean_turn_id,
                scope_fingerprint=str(scope_fingerprint or ""),
                summary_text=clean_summary,
            )
        return row

    def get_session_summary(
        self,
        session_id: str,
        *,
        scope_fingerprint: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM agent_v2_session_summaries
                WHERE project_id = ? AND session_id = ?""",
                (self.project_id, str(session_id)),
            ).fetchone()
        if row is None:
            return None
        result = dict(row)
        if scope_fingerprint is not None and str(result["scope_fingerprint"]) != str(scope_fingerprint):
            return None
        result["summary"] = result.pop("summary_text")
        return result

    def rebuild_history_search_index(self) -> dict[str, Any]:
        from .agent_history import rebuild_history_search_index

        return rebuild_history_search_index(self)

    def search_history(
        self,
        query: str,
        *,
        session_id: str | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        from .agent_history import search_history

        return search_history(self, query, session_id=session_id, limit=limit)

    def open_history(
        self,
        session_id: str,
        turn_id: str,
        *,
        speaker: str | None = None,
        max_chars: int = 4_000,
    ) -> dict[str, Any]:
        from .agent_history import open_history

        return open_history(
            self,
            session_id,
            turn_id,
            speaker=speaker,
            max_chars=max_chars,
        )

    def update_session_history(
        self,
        session_id: str,
        message_history: list[Any],
    ) -> dict[str, Any]:
        serialized = json.dumps(message_history, ensure_ascii=False, separators=(",", ":"))
        now = _now()
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_v2_sessions
                SET message_history_json = ?, updated_at = ?
                WHERE id = ? AND project_id = ?
                """,
                (serialized, now, session_id, self.project_id),
            )
            if cursor.rowcount != 1:
                raise KeyError("agent session not found")
            row = connection.execute(
                "SELECT * FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
        return self._session_row(row)  # type: ignore[return-value]

    def update_session_title(self, session_id: str, title: str) -> dict[str, Any]:
        normalized = str(title or "").strip()[:160]
        now = _now()
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_v2_sessions
                SET title = ?, updated_at = ?
                WHERE id = ? AND project_id = ?
                """,
                (normalized, now, session_id, self.project_id),
            )
            if cursor.rowcount != 1:
                raise KeyError("agent session not found")
            row = connection.execute(
                "SELECT * FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
        return self._session_row(row)  # type: ignore[return-value]

    def update_session_title_if_current(
        self,
        session_id: str,
        title: str,
        *,
        expected_title: str,
    ) -> dict[str, Any] | None:
        """Apply an automatic title only while the author-visible fallback is unchanged."""

        normalized = str(title or "").strip()[:160]
        expected = str(expected_title or "").strip()[:160]
        if not normalized or not expected:
            return None
        now = _now()
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_v2_sessions
                SET title = ?, updated_at = ?
                WHERE id = ? AND project_id = ? AND title = ?
                """,
                (normalized, now, session_id, self.project_id, expected),
            )
            if cursor.rowcount != 1:
                return None
            row = connection.execute(
                "SELECT * FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
        return self._session_row(row)

    def _insert_queued_turn_connection(
        self, connection: sqlite3.Connection, *, turn_id: str, session_id: str,
        request_id: str, attempt_id: str, prompt: str, chapter_id: str | None,
        context: Mapping[str, Any], config: Mapping[str, Any] | None,
        provider: str, model: str, reasoning_effort: str, now: str,
    ) -> None:
        """Insert before admission so a replay still hits the request-id constraint first."""
        # Admission counts control metadata. Transcript bytes stay in the archive.
        ensure_payload_within_limit({
            "prompt": prompt,
            "context": context,
            "config": dict(config or {}),
            "base_history_ref": {"project_id": self.project_id, "session_id": session_id},
            "chapter_id": chapter_id,
        })
        connection.execute(
            """
            INSERT INTO agent_v2_turns
            (id, session_id, project_id, request_id, prompt, chapter_id, context_json,
             provider, model, reasoning_effort, status, attempt_count, current_attempt_id,
             version, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', 1, ?, 1, ?, ?)
            """,
            (
                turn_id, session_id, self.project_id, request_id, prompt, chapter_id,
                json.dumps(context, ensure_ascii=False), provider, model, reasoning_effort,
                attempt_id, now, now,
            ),
        )

    def _insert_submit_attempt_connection(
        self, connection: sqlite3.Connection, *, attempt_id: str, session_id: str,
        turn_id: str, run_id: str, base_history: list[Any], config: Mapping[str, Any] | None,
        now: str,
    ) -> None:
        """The caller chooses session history or recovered history in the same transaction."""
        connection.execute(
            """
            INSERT INTO agent_v2_attempts
            (id, project_id, session_id, turn_id, run_id, attempt_no, trigger, status,
             base_history_json, config_json, created_at)
            VALUES (?, ?, ?, ?, ?, 1, 'submit', 'queued', ?, ?, ?)
            """,
            (
                attempt_id, self.project_id, session_id, turn_id, run_id,
                json.dumps(base_history, ensure_ascii=False),
                json.dumps(dict(config or {}), ensure_ascii=False, separators=(",", ":")),
                now,
            ),
        )

    def create_turn(
        self,
        session_id: str,
        *,
        request_id: str,
        prompt: str,
        chapter_id: str | None = None,
        context: Mapping[str, Any] | None = None,
        provider: str = "",
        model: str = "",
        reasoning_effort: str = "none",
        config: Mapping[str, Any] | None = None,
        recovery_candidate_id: str | None = None,
        submission_id: str | None = None,
        submission_lease_token: str | None = None,
    ) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session is None:
            raise KeyError("agent session not found")
        turn_id = self._id("agent_turn")
        now = _now()
        attempt_id = self._id("agent_attempt")
        run_id = self._id("agent_run")
        with execution_admission_lock(self.story_store.state_dir), self._lock, self._connect() as connection, self.story_store._connect() as story_connection:
            connection.execute("BEGIN IMMEDIATE")
            if submission_id:
                self._validate_submission_lease_connection(
                    connection, session_id=session_id, request_id=request_id,
                    submission_id=submission_id, lease_token=submission_lease_token, now=now,
                )
            context_value = dict(context or session.get("context") or {})
            self._insert_queued_turn_connection(
                connection, turn_id=turn_id, session_id=session_id, request_id=request_id,
                attempt_id=attempt_id, prompt=prompt, chapter_id=chapter_id or session.get("chapter_id"),
                context=context_value, config=config, provider=provider, model=model,
                reasoning_effort=reasoning_effort, now=now,
            )
            recovery_candidate_event = None
            if recovery_candidate_id:
                recovery_candidate_event = self._continue_recovery_candidate_connection(
                    connection,
                    artifact_id=str(recovery_candidate_id),
                    session_id=session_id,
                    request_id=request_id,
                    turn_id=turn_id,
                    created_at=now,
                )
            self._ensure_recovery_work_capacity_connection(connection)
            ensure_queue_capacity(
                connection,
                project_id=self.project_id,
                session_id=session_id,
                agent_connection=connection,
                story_connection=story_connection,
                exclude_submission_id=str(submission_id) if submission_id else None,
            )
            last_turn = connection.execute(
                """SELECT id, status, prompt, message_history_json
                FROM agent_v2_turns
                WHERE project_id = ? AND session_id = ? AND id != ?
                ORDER BY rowid DESC LIMIT 1""",
                (self.project_id, session_id, turn_id),
            ).fetchone()
            session_history = list(session.get("message_history") or [])
            base_history_value = list(session_history)
            if last_turn is not None and str(last_turn["status"] or "") in {"failed", "outcome_unknown"}:
                last_attempt = connection.execute(
                    """SELECT id, result_history_json, base_history_json
                    FROM agent_v2_attempts
                    WHERE project_id = ? AND turn_id = ?
                    ORDER BY attempt_no DESC LIMIT 1""",
                    (self.project_id, str(last_turn["id"])),
                ).fetchone()
                candidate: Any = None
                for raw_candidate in (
                    last_attempt["result_history_json"] if last_attempt is not None else None,
                    last_turn["message_history_json"],
                ):
                    parsed = _json(raw_candidate, []) if raw_candidate else []
                    if isinstance(parsed, list) and parsed:
                        candidate = parsed
                        break
                if candidate is None and last_attempt is not None:
                    # Recover durable mid-turn progress (author prompt + completed
                    # runtime tool batches) persisted to `agent_v2_transcript_entries`
                    # when a turn terminated via lease recovery / outcome_unknown
                    # before `result_history_json` was written.
                    raw_base = last_attempt["base_history_json"]
                    parsed_base = _json(raw_base, []) if raw_base else []
                    prefix = (
                        list(parsed_base)
                        if isinstance(parsed_base, list) and parsed_base
                        else list(session_history)
                    )
                    author_entry_id = f"turn:{last_turn['id']}:author"
                    transcript_rows = connection.execute(
                        """SELECT * FROM agent_v2_transcript_entries
                        WHERE project_id = ? AND session_id = ? AND turn_id = ?
                          AND (attempt_id = ? OR entry_id = ?)
                        ORDER BY sequence ASC""",
                        (
                            self.project_id,
                            session_id,
                            str(last_turn["id"]),
                            str(last_attempt["id"]),
                            author_entry_id,
                        ),
                    ).fetchall()
                    turn_messages: list[Any] = []
                    for trow in transcript_rows:
                        decoded = self._read_transcript_payload(connection, trow)
                        if decoded.get("visibility") != "model_history":
                            continue
                        msg = decoded.get("message")
                        if not isinstance(msg, Mapping) or str(msg.get("role") or "") == "system":
                            continue
                        turn_messages.append(dict(msg))
                    if turn_messages:
                        if (
                            str(turn_messages[0].get("role") or "") != "user"
                            and str(last_turn["prompt"] or "").strip()
                        ):
                            turn_messages.insert(0, {"role": "user", "content": str(last_turn["prompt"])})
                        if prefix and turn_messages and prefix[-1] == turn_messages[0]:
                            turn_messages = turn_messages[1:]
                        candidate = [*prefix, *turn_messages]
                    elif isinstance(parsed_base, list) and parsed_base:
                        candidate = parsed_base
                if candidate:
                    sanitized = _sanitize_failed_turn_history(
                        connection,
                        project_id=self.project_id,
                        turn_id=str(last_turn["id"]),
                        history=candidate,
                    )
                    # Preserve confirmed context compression checkpoint prefixes: if the
                    # session holds a confirmed compression matching session.message_history_json,
                    # only adopt the failed turn's sanitized history when it keeps session_history
                    # intact as its prefix; otherwise keep session_history so covered_history_fingerprint
                    # never mismatches on the next submit turn.
                    ckpt_row = connection.execute(
                        """SELECT source_history_fingerprint FROM agent_v2_context_checkpoints
                        WHERE project_id = ? AND session_id = ?""",
                        (self.project_id, session_id),
                    ).fetchone()
                    session_raw_row = connection.execute(
                        "SELECT message_history_json FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                        (session_id, self.project_id),
                    ).fetchone()
                    raw_session_json = str(session_raw_row["message_history_json"] or "[]") if session_raw_row else "[]"
                    session_fp = hashlib.sha256(raw_session_json.encode("utf-8")).hexdigest()
                    has_matching_checkpoint = (
                        ckpt_row is not None
                        and str(ckpt_row["source_history_fingerprint"] or "") == session_fp
                    )
                    if has_matching_checkpoint and (
                        len(sanitized) < len(session_history)
                        or sanitized[: len(session_history)] != session_history
                    ):
                        base_history_value = list(session_history)
                    else:
                        base_history_value = sanitized
            self._insert_submit_attempt_connection(
                connection, attempt_id=attempt_id, session_id=session_id, turn_id=turn_id,
                run_id=run_id, base_history=base_history_value, config=config, now=now,
            )
            if submission_id:
                # Make the accepted author request part of the immutable source
                # transcript before exposing the queued turn.  The queue entry and
                # the attempt's first snapshot must share this transaction so a
                # failed enqueue cannot publish either one on its own.
                self._ensure_legacy_transcript_connection(connection, session_id, created_at=now)
                self._append_transcript_entries_connection(
                    connection,
                    session_id,
                    [{
                        "entry_id": f"turn:{turn_id}:author",
                        "source_locator": "agent_v2_turns.prompt",
                        "turn_id": turn_id,
                        "attempt_id": attempt_id,
                        "message": {"role": "user", "content": prompt},
                        "visibility": "model_history",
                    }],
                    created_at=now,
                )
                transcript_snapshot_id = self._create_transcript_snapshot_connection(
                    connection,
                    session_id,
                    source_turn_id=turn_id,
                    source_attempt_id=attempt_id,
                    created_at=now,
                )
                connection.execute(
                    "UPDATE agent_v2_attempts SET transcript_snapshot_id = ? "
                    "WHERE id = ? AND project_id = ?",
                    (transcript_snapshot_id, attempt_id, self.project_id),
                )
                self._mark_submission_queued_connection(
                    connection, session_id=session_id, submission_id=submission_id,
                    lease_token=submission_lease_token, turn_id=turn_id, now=now,
                )
            connection.execute(
                "UPDATE agent_v2_sessions SET updated_at = ? WHERE id = ? AND project_id = ?",
                (now, session_id, self.project_id),
            )
            row = self._get_turn_connection(connection, turn_id)
        result = self._turn_row(row)  # type: ignore[assignment]
        if result is not None and recovery_candidate_event is not None:
            result["recovery_candidate_event"] = recovery_candidate_event
        return result  # type: ignore[return-value]

    def find_turn_by_request(self, session_id: str, request_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM agent_v2_turns
                WHERE session_id = ? AND project_id = ? AND request_id = ?
                """,
                (session_id, self.project_id, request_id),
            ).fetchone()
        return self._turn_row(row)

    def coalesce_or_create_wakeup_turn(
        self,
        session_id: str,
        *,
        child_run_id: str,
        child_role: str,
        child_status: str,
        completion: str,
        report_section: str,
        footer: str,
        chapter_id: str | None = None,
        context: Mapping[str, Any] | None = None,
        provider: str = "",
        model: str = "",
        reasoning_effort: str = "none",
        config: Mapping[str, Any] | None = None,
        clarification: Mapping[str, Any] | None = None,
    ) -> tuple[dict[str, Any], str]:
        """Atomically dedupe, coalesce into a queued wakeup turn, or create a fresh one."""

        request_id = f"child-wakeup:{child_run_id}"
        summary_entry: dict[str, Any] = {
            "child_run_id": str(child_run_id),
            "role": str(child_role or "")[:80],
            "status": str(child_status or "unknown"),
            "completion": str(completion or "unknown"),
        }
        if isinstance(clarification, Mapping) and str(clarification.get("question") or "").strip():
            summary_entry["clarification"] = {
                "question": str(clarification.get("question") or "").strip()[:600],
                "options": [
                    str(opt).strip()[:200]
                    for opt in (clarification.get("options") or ())
                    if str(opt).strip()
                ][:6],
            }

        with execution_admission_lock(self.story_store.state_dir), self._lock, self._connect() as connection, self.story_store._connect() as story_connection:
            connection.execute("BEGIN IMMEDIATE")
            session_row = connection.execute(
                "SELECT * FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
            if session_row is None:
                raise KeyError("agent session not found")
            session = self._session_row(session_row) or {}

            # 1. Idempotency check FIRST: direct request_id OR already merged into a recent wakeup turn.
            existing = connection.execute(
                """
                SELECT * FROM agent_v2_turns
                WHERE session_id = ? AND project_id = ? AND request_id = ?
                """,
                (session_id, self.project_id, request_id),
            ).fetchone()
            if existing is not None:
                return (self._turn_row(existing) or {}, "idempotent")

            recent_rows = connection.execute(
                """
                SELECT * FROM agent_v2_turns
                WHERE session_id = ? AND project_id = ?
                ORDER BY rowid DESC LIMIT 50
                """,
                (session_id, self.project_id),
            ).fetchall()
            for recent in recent_rows:
                rctx = _json(recent["context_json"], {})
                if not isinstance(rctx, Mapping) or rctx.get("trigger") != "subagent_wakeup":
                    continue
                merged_ids = rctx.get("child_run_ids")
                if isinstance(merged_ids, list) and child_run_id in [str(x) for x in merged_ids]:
                    return (self._turn_row(recent) or {}, "idempotent")

            # 2. Coalescing check: latest queued wakeup turn whose current attempt is still queued.
            queued_rows = connection.execute(
                """
                SELECT * FROM agent_v2_turns
                WHERE session_id = ? AND project_id = ? AND status = 'queued'
                ORDER BY rowid DESC LIMIT 20
                """,
                (session_id, self.project_id),
            ).fetchall()
            now = _now()
            for qrow in queued_rows:
                qctx = _json(qrow["context_json"], {})
                if not isinstance(qctx, Mapping) or qctx.get("trigger") != "subagent_wakeup":
                    continue
                q_attempt_id = str(qrow["current_attempt_id"] or "")
                if q_attempt_id:
                    arow = connection.execute(
                        "SELECT status FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                        (q_attempt_id, self.project_id),
                    ).fetchone()
                    if arow is None or str(arow["status"] or "") != "queued":
                        continue
                # 3. Merge into queued wakeup turn atomically.
                old_prompt = str(qrow["prompt"] or "")
                if footer and old_prompt.endswith(footer):
                    prefix = old_prompt[: -len(footer)].rstrip()
                    new_prompt = f"{prefix}\n\n{report_section}\n\n{footer}"
                else:
                    new_prompt = f"{old_prompt.rstrip()}\n\n{report_section}"
                    if footer:
                        new_prompt = f"{new_prompt}\n\n{footer}"
                new_ctx = dict(qctx)
                existing_ids = [
                    str(x)
                    for x in (new_ctx.get("child_run_ids") or ())
                    if str(x).strip()
                ]
                if not existing_ids and str(new_ctx.get("child_run_id") or "").strip():
                    existing_ids = [str(new_ctx["child_run_id"]).strip()]
                if child_run_id not in existing_ids:
                    existing_ids.append(child_run_id)
                existing_summaries = [
                    dict(item)
                    for item in (new_ctx.get("child_summaries") or ())
                    if isinstance(item, Mapping)
                ]
                if not existing_summaries and str(new_ctx.get("child_run_id") or "").strip():
                    existing_summaries.append(
                        {
                            "child_run_id": str(new_ctx["child_run_id"]).strip(),
                            "role": str(new_ctx.get("child_role") or "")[:80],
                            "status": str(new_ctx.get("child_status") or "unknown"),
                            "completion": "unknown",
                        }
                    )
                existing_summaries.append(summary_entry)
                new_ctx["child_run_ids"] = existing_ids
                new_ctx["child_count"] = len(existing_ids)
                new_ctx["child_summaries"] = existing_summaries[-12:]
                connection.execute(
                    """
                    UPDATE agent_v2_turns
                    SET prompt = ?, context_json = ?, updated_at = ?, version = version + 1
                    WHERE id = ? AND project_id = ? AND status = 'queued'
                    """,
                    (
                        new_prompt,
                        json.dumps(new_ctx, ensure_ascii=False),
                        now,
                        str(qrow["id"]),
                        self.project_id,
                    ),
                )
                connection.execute(
                    "UPDATE agent_v2_sessions SET updated_at = ? WHERE id = ? AND project_id = ?",
                    (now, session_id, self.project_id),
                )
                updated_row = self._get_turn_connection(connection, str(qrow["id"]))
                return (self._turn_row(updated_row) or {}, "coalesced")

            # 4. Create a fresh queued wakeup turn.
            turn_id = self._id("agent_turn")
            attempt_id = self._id("agent_attempt")
            run_id = self._id("agent_run")
            context_value = dict(context or session.get("context") or {})
            context_value.update(
                {
                    "trigger": "subagent_wakeup",
                    "child_run_id": child_run_id,
                    "child_run_ids": [child_run_id],
                    "child_count": 1,
                    "child_summaries": [summary_entry],
                    "child_status": child_status,
                    "child_role": child_role,
                }
            )
            prompt = f"{report_section}\n\n{footer}" if footer else report_section
            self._insert_queued_turn_connection(
                connection, turn_id=turn_id, session_id=session_id, request_id=request_id,
                attempt_id=attempt_id, prompt=prompt, chapter_id=chapter_id or session.get("chapter_id"),
                context=context_value, config=config, provider=provider, model=model,
                reasoning_effort=reasoning_effort, now=now,
            )
            self._ensure_recovery_work_capacity_connection(connection)
            ensure_queue_capacity(
                connection,
                project_id=self.project_id,
                session_id=session_id,
                agent_connection=connection,
                story_connection=story_connection,
            )
            base_history_value = list(session.get("message_history") or [])
            self._insert_submit_attempt_connection(
                connection, attempt_id=attempt_id, session_id=session_id, turn_id=turn_id,
                run_id=run_id, base_history=base_history_value, config=config, now=now,
            )
            connection.execute(
                "UPDATE agent_v2_sessions SET updated_at = ? WHERE id = ? AND project_id = ?",
                (now, session_id, self.project_id),
            )
            created_row = self._get_turn_connection(connection, turn_id)
            return (self._turn_row(created_row) or {}, "created")

    def _get_turn_connection(
        self, connection: sqlite3.Connection, turn_id: str
    ) -> sqlite3.Row | None:
        return connection.execute(
            "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
            (turn_id, self.project_id),
        ).fetchone()

    def get_turn(self, turn_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = self._get_turn_connection(connection, turn_id)
        return self._turn_row(row)

    def update_turn(
        self,
        turn_id: str,
        *,
        attempt_id: str | None = None,
        worker_id: str | None = None,
        lease_token: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        allowed = {
            "status",
            "assistant_text",
            "context",
            "message_history",
            "pending_interaction",
            "error_code",
            "error_message",
            "attempt_count",
            "usage",
            "current_attempt_id",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"unsupported agent turn fields: {sorted(unknown)}")
        if not changes:
            turn = self.get_turn(turn_id)
            if turn is None:
                raise KeyError("agent turn not found")
            return turn

        column_values: list[tuple[str, Any]] = []
        for key, value in changes.items():
            column = {
                "context": "context_json",
                "message_history": "message_history_json",
                "pending_interaction": "pending_json",
                "usage": "usage_json",
            }.get(key, key)
            if key in {"context", "message_history", "pending_interaction", "usage"}:
                value = "" if value is None and key == "pending_interaction" else json.dumps(
                    value if value is not None else [], ensure_ascii=False
                )
                if key == "context":
                    ensure_payload_within_limit({"context": _json(value, {})})
            column_values.append((column, value))
        column_values.append(("updated_at", _now()))
        assignments = ", ".join(f"{column} = ?" for column, _ in column_values)
        values = [value for _, value in column_values]
        with self._lock, self._connect() as connection:
            where = "id = ? AND project_id = ?"
            where_values: list[Any] = [turn_id, self.project_id]
            if attempt_id is not None or worker_id is not None or lease_token is not None:
                if not attempt_id or not worker_id or not lease_token:
                    raise AgentConflict("a complete Agent lease is required for progress updates")
                attempt = self._lease_matches(
                    connection,
                    attempt_id,
                    worker_id=worker_id,
                    lease_token=lease_token,
                )
                if attempt is None or str(attempt["turn_id"]) != turn_id or attempt["status"] != "running":
                    raise AgentConflict("agent turn lease is no longer active")
                where += " AND current_attempt_id = ? AND status = 'running'"
                where_values.append(attempt_id)
            cursor = connection.execute(
                f"UPDATE agent_v2_turns SET {assignments} WHERE {where}",
                values + where_values,
            )
            if cursor.rowcount != 1:
                raise AgentConflict("agent turn is no longer writable") if attempt_id else KeyError(
                    "agent turn not found"
                )
            row = self._get_turn_connection(connection, turn_id)
        return self._turn_row(row)  # type: ignore[return-value]

    def list_answer_feedback(self, session_id: str) -> dict[str, str]:
        """Read feedback for one project's session, keyed by durable attempt id."""

        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT attempt_id, rating FROM agent_v2_answer_feedback "
                "WHERE project_id = ? AND session_id = ?",
                (self.project_id, session_id),
            ).fetchall()
        return {str(row["attempt_id"]): str(row["rating"]) for row in rows}

    def set_answer_feedback(
        self,
        session_id: str,
        turn_id: str,
        attempt_id: str,
        rating: str | None,
    ) -> dict[str, Any]:
        """Set or clear a rating for a successful answer attempt."""

        if rating not in {None, "up", "down"}:
            raise ValueError("rating must be 'up', 'down', or null")
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            turn = connection.execute(
                "SELECT status FROM agent_v2_turns "
                "WHERE id = ? AND session_id = ? AND project_id = ?",
                (turn_id, session_id, self.project_id),
            ).fetchone()
            if turn is None:
                raise KeyError("agent turn not found")
            attempt = connection.execute(
                "SELECT status FROM agent_v2_attempts "
                "WHERE id = ? AND turn_id = ? AND session_id = ? AND project_id = ?",
                (attempt_id, turn_id, session_id, self.project_id),
            ).fetchone()
            if attempt is None:
                raise KeyError("agent attempt not found")
            if str(attempt["status"]) != "succeeded":
                raise AgentConflict("feedback is available only for a completed answer")
            if rating is None:
                connection.execute(
                    "DELETE FROM agent_v2_answer_feedback "
                    "WHERE project_id = ? AND session_id = ? AND turn_id = ? AND attempt_id = ?",
                    (self.project_id, session_id, turn_id, attempt_id),
                )
            else:
                connection.execute(
                    """INSERT INTO agent_v2_answer_feedback
                    (project_id, session_id, turn_id, attempt_id, rating, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(project_id, attempt_id) DO UPDATE SET
                        rating = excluded.rating, updated_at = excluded.updated_at
                    """,
                    (self.project_id, session_id, turn_id, attempt_id, rating, now, now),
                )
        return {
            "session_id": session_id,
            "turn_id": turn_id,
            "attempt_id": attempt_id,
            "rating": rating,
        }

    def _save_checkpoint_connection(
        self,
        connection: sqlite3.Connection,
        checkpoint: Mapping[str, Any],
        *,
        session_id: str,
        turn_id: str,
        attempt_id: str,
        run_id: str,
        created_at: str,
        transcript_snapshot_id: str | None = None,
        transcript_messages: Sequence[Any] | None = None,
    ) -> dict[str, Any]:
        """落一条版本化 checkpoint。校验全在写之前：抛出去就让外层事务整笔回滚。"""

        engine_id = str(checkpoint.get("engine_id") or "").strip()
        if not engine_id:
            raise ValueError("checkpoint engine_id 不能为空：混合引擎的 checkpoint 不能互相恢复")
        schema_version = checkpoint.get("schema_version")
        if not isinstance(schema_version, int) or isinstance(schema_version, bool) or schema_version < 1:
            raise ValueError("checkpoint schema_version 必须是 >=1 的整数；缺版本号的 checkpoint 不可迁移")
        outcome_status = str(checkpoint.get("outcome_status") or "").strip()
        if outcome_status not in CHECKPOINT_OUTCOME_STATUSES:
            raise ValueError(f"未知 checkpoint 终态 {outcome_status!r}")
        payload = checkpoint.get("payload")
        if not isinstance(payload, Mapping):
            raise ValueError("checkpoint payload 必须是对象")
        stored_payload = dict(payload)
        payload_json = json.dumps(stored_payload, ensure_ascii=False, separators=(",", ":"), default=str)
        if serialized_size(payload_json) > MAX_CHECKPOINT_CHARS:
            checkpoint_messages = stored_payload.get("messages")
            if (
                not transcript_snapshot_id
                or not isinstance(checkpoint_messages, list)
                or transcript_messages is None
            ):
                raise ValueError("checkpoint payload exceeds the Agent payload limit")
            # The durable transcript may carry host-only policy annotations that
            # are deliberately absent from the core checkpoint. Require the supplied
            # history to normalize to the exact checkpoint, then locate each checkpoint
            # message in the immutable snapshot. Snapshot order can differ: it also
            # contains the separately committed author entry and may contain a system
            # prompt or a repeated legacy-history entry.
            from .agent_core.types import message_from_json, message_to_json

            try:
                checkpoint_core_messages = [
                    message_to_json(message_from_json(dict(message)))
                    for message in checkpoint_messages
                    if isinstance(message, Mapping)
                ]
                normalized_transcript = [
                    message_to_json(message_from_json(dict(message)))
                    for message in transcript_messages
                    if isinstance(message, Mapping)
                ]
                checkpoint_matches_transcript = (
                    len(checkpoint_core_messages) == len(checkpoint_messages)
                    and len(normalized_transcript) == len(transcript_messages)
                    and checkpoint_core_messages == checkpoint_messages
                    and normalized_transcript == checkpoint_core_messages
                )
            except (AttributeError, KeyError, TypeError, ValueError):
                checkpoint_core_messages = []
                checkpoint_matches_transcript = False
            if not checkpoint_matches_transcript:
                raise ValueError("checkpoint payload exceeds the Agent payload limit")
            snapshot = connection.execute(
                """SELECT head_revision, committed_sequence, head_sha256, source_turn_id, source_attempt_id
                FROM agent_v2_transcript_snapshots
                WHERE project_id = ? AND session_id = ? AND snapshot_id = ?""",
                (self.project_id, session_id, transcript_snapshot_id),
            ).fetchone()
            if (
                snapshot is None
                or str(snapshot["source_turn_id"] or "") != turn_id
                or str(snapshot["source_attempt_id"] or "") != attempt_id
            ):
                raise AgentConflict("暂停 checkpoint 找不到匹配的原始 transcript snapshot")
            def message_key(message: Mapping[str, Any]) -> str:
                # Timestamps are host bookkeeping, not model input. The separately
                # committed author row and the core UserMessage are created at
                # different boundaries and can legitimately carry different times.
                canonical = dict(message)
                canonical.pop("timestamp", None)
                return json.dumps(
                    canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
                )

            checkpoint_keys = [message_key(message) for message in checkpoint_core_messages]
            required_by_key: dict[str, int] = {}
            for key in checkpoint_keys:
                required_by_key[key] = required_by_key.get(key, 0) + 1
            matched_by_key: dict[str, list[tuple[int, dict[str, Any]]]] = {}
            snapshot_message_count = 0
            rows = connection.execute(
                """SELECT * FROM agent_v2_transcript_entries
                WHERE project_id = ? AND session_id = ? AND sequence > 0 AND sequence <= ?
                ORDER BY sequence""",
                (self.project_id, session_id, int(snapshot["committed_sequence"] or 0)),
            )
            for snapshot_index, row in enumerate(rows):
                snapshot_message_count += 1
                archived = self._read_transcript_payload(connection, row).get("message")
                if not isinstance(archived, Mapping):
                    continue
                try:
                    normalized_archived = message_to_json(message_from_json(dict(archived)))
                except (AttributeError, KeyError, TypeError, ValueError):
                    continue
                key = message_key(normalized_archived)
                required = required_by_key.get(key, 0)
                matches = matched_by_key.setdefault(key, []) if required else []
                if len(matches) < required:
                    matches.append((snapshot_index, dict(archived)))
            offsets_by_key: dict[str, int] = {}
            message_indexes: list[int] = []
            referenced_messages: list[dict[str, Any]] = []
            for key in checkpoint_keys:
                offset = offsets_by_key.get(key, 0)
                matches = matched_by_key.get(key, [])
                if offset >= len(matches):
                    raise ValueError("checkpoint messages are missing from the transcript snapshot")
                message_index, archived_message = matches[offset]
                offsets_by_key[key] = offset + 1
                message_indexes.append(message_index)
                referenced_messages.append(archived_message)
            message_bytes = json.dumps(
                referenced_messages, ensure_ascii=False, separators=(",", ":"), default=str
            ).encode("utf-8")
            stored_payload.pop("messages", None)
            stored_payload["transcript_ref"] = {
                "snapshot_id": transcript_snapshot_id,
                "head_revision": int(snapshot["head_revision"] or 0),
                "committed_sequence": int(snapshot["committed_sequence"] or 0),
                "head_sha256": str(snapshot["head_sha256"] or ""),
                "snapshot_message_count": snapshot_message_count,
                "message_indexes": message_indexes,
                "message_timestamps": [message.get("timestamp") for message in checkpoint_core_messages],
                "message_count": len(referenced_messages),
                "messages_sha256": hashlib.sha256(message_bytes).hexdigest(),
            }
            payload_json = json.dumps(stored_payload, ensure_ascii=False, separators=(",", ":"), default=str)
            if serialized_size(payload_json) > MAX_CHECKPOINT_CHARS:
                raise ValueError("checkpoint control payload exceeds the Agent payload limit")
        connection.execute(
            """
            INSERT INTO agent_v2_checkpoints
            (id, project_id, session_id, turn_id, attempt_id, run_id, schema_version, engine_id,
             outcome_status, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(project_id, turn_id, run_id) DO UPDATE SET
              payload_json = excluded.payload_json,
              outcome_status = excluded.outcome_status,
              schema_version = excluded.schema_version,
              engine_id = excluded.engine_id
            """,
            (
                self._id("agent_checkpoint"), self.project_id, session_id, turn_id, attempt_id, run_id,
                schema_version, engine_id, outcome_status, payload_json, created_at,
            ),
        )
        return {
            "turn_id": turn_id,
            "attempt_id": attempt_id,
            "run_id": run_id,
            "schema_version": schema_version,
            "engine_id": engine_id,
            "outcome_status": outcome_status,
            "payload": stored_payload,
        }

    # --- 历史 envelope 与会话引擎绑定（P09） ------------------------------------

    KNOWN_ENGINES = (AGENT_CORE_ENGINE, LEGACY_ENGINE)
    # P10 起本构建能跑的引擎只有一个。`KNOWN_ENGINES` 仍含旧名，是因为旧库行与 envelope 的
    # `source_engine` 会带着它读进来 —— 「认识」与「能跑」是两件事，混成一件就会把
    # 「绑在已移除引擎上的会话」当成可跑的会话。
    RUNNABLE_ENGINES = (AGENT_CORE_ENGINE,)

    def _engine_column(self, session_id: str) -> str:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT engine FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
        if row is None:
            raise KeyError("agent session not found")
        return str(row["engine"] or "")

    def bound_engine(self, session_id: str) -> str:
        """库里真正写过的引擎；没写过就是空串。判引擎要靠它区分「绑过旧引擎」与「什么都没写过」。"""
        return self._engine_column(session_id)

    def session_engine(self, session_id: str) -> str:
        """这个会话归哪个引擎。旧库没写过这一列 ⇒ `pydantic-ai`，但只推导、不回写。"""
        return self._engine_column(session_id) or LEGACY_ENGINE

    def bind_session_engine(self, session_id: str, *, engine: str) -> dict[str, Any]:
        """写一次就不许改：换引擎重跑会把一次失败变成两次副作用。"""
        if engine not in self.KNOWN_ENGINES:
            raise AgentConflict(f"未知引擎 {engine!r}；只允许 {list(self.KNOWN_ENGINES)}")
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT id, engine FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
            if row is None:
                raise KeyError("agent session not found")
            current = str(row["engine"] or "")
            if current and current != engine:
                raise AgentConflict(
                    f"会话已绑定 {current}，不换引擎：失败要显式重试同一个引擎，"
                    "自动换第二个会把一次失败变成两次副作用"
                )
            if not current:
                connection.execute(
                    "UPDATE agent_v2_sessions SET engine = ?, updated_at = ? WHERE id = ? AND project_id = ? AND engine = ''",
                    (engine, now, session_id, self.project_id),
                )
        return {"session_id": session_id, "engine": engine}

    def rebind_session_engine_after_migration(
        self,
        session_id: str,
        *,
        from_engine: str,
        to_engine: str,
    ) -> dict[str, Any]:
        """写一次即锁的**唯一**例外：一个绑在已被移除引擎上的会话，迁完之后改绑到能跑的引擎。

        为什么要有这扇而不是直接允许改绑：绑定存在的意义是「失败之后别换个引擎重跑」，随时能改
        就等于没有绑定。所以这里同时要求三件事 —— 当前绑定确实等于 `from_engine`、`to_engine` 是
        本构建能跑的引擎、envelope 里有一条 `migrated` 且目标引擎就是 `to_engine` 的验证记录。
        少任何一条都拒绝，不做「看起来大概迁移过了」的猜测。
        """
        if to_engine not in self.RUNNABLE_ENGINES:
            raise AgentConflict(
                f"只能重绑到本构建能跑的引擎 {list(self.RUNNABLE_ENGINES)}，不接受 {to_engine!r}"
            )
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT id, engine FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
            if row is None:
                raise KeyError("agent session not found")
            current = str(row["engine"] or "")
            if not current:
                raise AgentConflict(
                    f"会话 {session_id} 还没有绑定，谈不上重绑：用 bind_session_engine(engine={to_engine!r})"
                )
            if current != from_engine:
                raise AgentConflict(
                    f"会话已绑定 {current}，与来路 {from_engine} 不符：不换引擎重跑，也不替作者改口"
                )
            envelope = connection.execute(
                "SELECT status, engine_id FROM agent_v2_history_envelopes "
                "WHERE project_id = ? AND session_id = ?",
                (self.project_id, session_id),
            ).fetchone()
            if (
                envelope is None
                or str(envelope["status"] or "") != "migrated"
                or str(envelope["engine_id"] or "") != to_engine
            ):
                raise AgentConflict(
                    "没有已验证的迁移记录：重绑只允许发生在 envelope 已记为 "
                    f"migrated（目标 {to_engine!r}）之后，否则历史可能被新引擎读丢"
                )
            connection.execute(
                "UPDATE agent_v2_sessions SET engine = ?, updated_at = ? "
                "WHERE id = ? AND project_id = ? AND engine = ?",
                (to_engine, now, session_id, self.project_id, from_engine),
            )
        return {"session_id": session_id, "engine": to_engine, "from_engine": from_engine}

    def save_history_envelope(
        self,
        *,
        session_id: str,
        schema_version: int,
        source_engine: str,
        engine_id: str,
        status: str,
        reason: str,
        payload: Mapping[str, Any],
        fingerprint: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """没有变化就不动行（含 `updated_at`）：它是对账「哪些真被重算过」的唯一凭据。"""
        if not isinstance(schema_version, int) or isinstance(schema_version, bool) or schema_version < 1:
            raise ValueError("envelope schema_version 必须是 >=1 的整数；缺版本号的 envelope 不可迁移")
        if status not in HISTORY_ENVELOPE_STATUSES:
            raise ValueError(f"未知 envelope 状态 {status!r}；只有 {sorted(HISTORY_ENVELOPE_STATUSES)}")
        if source_engine not in self.KNOWN_ENGINES or engine_id not in self.KNOWN_ENGINES:
            raise AgentConflict(
                f"未知引擎 {source_engine!r}/{engine_id!r}；只允许 {list(self.KNOWN_ENGINES)}"
            )
        payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        if serialized_size(payload_json) > MAX_ENVELOPE_CHARS:
            raise ValueError("history envelope exceeds the Agent payload limit")
        fingerprint_json = json.dumps(fingerprint or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT * FROM agent_v2_history_envelopes WHERE project_id = ? AND session_id = ?",
                (self.project_id, session_id),
            ).fetchone()
            if existing is not None and (
                str(existing["payload_json"]) == payload_json
                and str(existing["status"]) == status
                and str(existing["reason"]) == str(reason or "")
            ):
                return {**dict(existing), "changed": False}
            if existing is None:
                connection.execute(
                    """
                    INSERT INTO agent_v2_history_envelopes
                    (id, project_id, session_id, schema_version, source_engine, engine_id, status, reason,
                     fingerprint_json, payload_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        self._id("agent_envelope"), self.project_id, session_id, int(schema_version),
                        source_engine, engine_id, status, str(reason or ""), fingerprint_json,
                        payload_json, now, now,
                    ),
                )
            else:
                connection.execute(
                    """
                    UPDATE agent_v2_history_envelopes
                    SET schema_version = ?, source_engine = ?, engine_id = ?, status = ?, reason = ?,
                        fingerprint_json = ?, payload_json = ?, updated_at = ?
                    WHERE project_id = ? AND session_id = ?
                    """,
                    (
                        int(schema_version), source_engine, engine_id, status, str(reason or ""),
                        fingerprint_json, payload_json, now, self.project_id, session_id,
                    ),
                )
            row = connection.execute(
                "SELECT * FROM agent_v2_history_envelopes WHERE project_id = ? AND session_id = ?",
                (self.project_id, session_id),
            ).fetchone()
        return {**dict(row), "changed": True}

    def load_history_envelope(self, session_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_history_envelopes WHERE project_id = ? AND session_id = ?",
                (self.project_id, session_id),
            ).fetchone()
        return dict(row) if row is not None else None

    def migration_inputs(self, session_id: str) -> dict[str, Any]:
        """codec 要的那五行（session/turns/attempts/interactions/operations），从库里读。"""
        with self._connect() as connection:
            session = connection.execute(
                "SELECT * FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
            if session is None:
                raise KeyError("agent session not found")
            turns = [dict(row) for row in connection.execute(
                "SELECT * FROM agent_v2_turns WHERE session_id = ? AND project_id = ? ORDER BY created_at, id",
                (session_id, self.project_id),
            ).fetchall()]
            turn_ids = [str(turn["id"]) for turn in turns]
            placeholders = ",".join("?" * len(turn_ids)) or "''"
            attempts = [dict(row) for row in connection.execute(
                f"SELECT * FROM agent_v2_attempts WHERE project_id = ? AND turn_id IN ({placeholders}) ORDER BY attempt_no",
                (self.project_id, *turn_ids),
            ).fetchall()]
            interactions = [dict(row) for row in connection.execute(
                f"SELECT * FROM agent_v2_interactions WHERE project_id = ? AND turn_id IN ({placeholders}) ORDER BY created_at, id",
                (self.project_id, *turn_ids),
            ).fetchall()]
            operations = [dict(row) for row in connection.execute(
                f"SELECT * FROM agent_v2_operations WHERE project_id = ? AND turn_id IN ({placeholders}) ORDER BY created_at, operation_id",
                (self.project_id, *turn_ids),
            ).fetchall()]
        return {
            "session": dict(session),
            "turns": turns,
            "attempts": attempts,
            "interactions": interactions,
            "operations": operations,
        }

    def session_ids(self) -> list[str]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id FROM agent_v2_sessions WHERE project_id = ? ORDER BY created_at, id",
                (self.project_id,),
            ).fetchall()
        return [str(row["id"]) for row in rows]

    def save_checkpoint(
        self,
        checkpoint: Mapping[str, Any],
        *,
        session_id: str,
        turn_id: str,
        attempt_id: str,
        run_id: str,
        created_at: str = "",
    ) -> dict[str, Any]:
        """公开的落 checkpoint：与暂停那条事务走**同一个**带校验写入点。

        只给一个用途：把 0.6.0 之前挂起的回合补成可恢复的事实（专项进度 §24）。
        `ON CONFLICT DO UPDATE` 已经在私有实现里，所以重复补写是同键覆盖而不是多行。
        """
        with self._lock, self._connect() as connection:
            return self._save_checkpoint_connection(
                connection,
                checkpoint,
                session_id=session_id,
                turn_id=turn_id,
                attempt_id=attempt_id,
                run_id=run_id,
                created_at=created_at or _now(),
            )

    def load_checkpoint_record(self, turn_id: str) -> dict[str, Any] | None:
        """这一回合最近一次暂停的 checkpoint（原样读出）。语义校验在 `agent_runtime.checkpoint`。"""

        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM agent_v2_checkpoints
                WHERE turn_id = ? AND project_id = ?
                ORDER BY created_at DESC, id DESC LIMIT 1
                """,
                (turn_id, self.project_id),
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["payload"] = _json(item.pop("payload_json"), {})
        payload = item["payload"]
        transcript_ref = payload.get("transcript_ref") if isinstance(payload, Mapping) else None
        if isinstance(transcript_ref, Mapping):
            snapshot_id = str(transcript_ref.get("snapshot_id") or "")
            session_id = str(item.get("session_id") or "")
            snapshot = self.get_transcript_snapshot(session_id, snapshot_id)
            if (
                not snapshot
                or snapshot.get("source_turn_id") != turn_id
                or snapshot.get("source_attempt_id") != str(item.get("attempt_id") or "")
                or int(snapshot.get("head_revision") or 0) != int(transcript_ref.get("head_revision") or -1)
                or int(snapshot.get("committed_sequence") or 0) != int(transcript_ref.get("committed_sequence") or -1)
                or str(snapshot.get("head_sha256") or "") != str(transcript_ref.get("head_sha256") or "")
            ):
                raise AgentConflict("暂停 checkpoint transcript snapshot 已缺失或不匹配")
            messages: list[Any] = []
            after_sequence = 0
            while True:
                page = self.list_transcript_entries(
                    session_id,
                    after_sequence=after_sequence,
                    limit=MAX_TRANSCRIPT_PAGE_SIZE,
                    snapshot_id=snapshot_id,
                    _skip_legacy_migration=True,
                )
                entries = page.get("entries") or []
                messages.extend(entry.get("message") for entry in entries)
                if not page.get("has_more"):
                    break
                if not entries:
                    raise AgentConflict("暂停 checkpoint transcript snapshot 分页不完整")
                after_sequence = int(entries[-1].get("sequence") or 0)
            if "message_indexes" in transcript_ref:
                raw_indexes = transcript_ref.get("message_indexes")
                expected_snapshot_count = transcript_ref.get("snapshot_message_count")
                expected_message_count = transcript_ref.get("message_count")
                if (
                    not isinstance(raw_indexes, list)
                    or not isinstance(expected_snapshot_count, int)
                    or isinstance(expected_snapshot_count, bool)
                    or expected_snapshot_count != len(messages)
                    or not isinstance(expected_message_count, int)
                    or isinstance(expected_message_count, bool)
                    or expected_message_count != len(raw_indexes)
                ):
                    raise AgentConflict("暂停 checkpoint transcript 消息数量不匹配")
                if any(
                    not isinstance(index, int)
                    or isinstance(index, bool)
                    or index < 0
                    or index >= len(messages)
                    for index in raw_indexes
                ):
                    raise AgentConflict("暂停 checkpoint transcript 消息索引无效")
                checkpoint_messages = [messages[index] for index in raw_indexes]
            else:
                # Older checkpoints referenced a snapshot only when it contained
                # exactly the checkpoint messages in the same order.
                if len(messages) != int(transcript_ref.get("message_count") or -1):
                    raise AgentConflict("暂停 checkpoint transcript 消息数量不匹配")
                checkpoint_messages = messages
            message_bytes = json.dumps(
                checkpoint_messages, ensure_ascii=False, separators=(",", ":"), default=str
            ).encode("utf-8")
            if hashlib.sha256(message_bytes).hexdigest() != str(transcript_ref.get("messages_sha256") or ""):
                raise AgentConflict("暂停 checkpoint transcript 内容校验失败")
            if "message_timestamps" in transcript_ref:
                timestamps = transcript_ref.get("message_timestamps")
                if not isinstance(timestamps, list) or len(timestamps) != len(checkpoint_messages):
                    raise AgentConflict("暂停 checkpoint transcript 时间戳元数据无效")
                checkpoint_messages = [
                    ({**message, "timestamp": timestamp} if isinstance(message, Mapping) else message)
                    for message, timestamp in zip(checkpoint_messages, timestamps)
                ]
            restored_payload = dict(payload)
            restored_payload["messages"] = checkpoint_messages
            item["payload"] = restored_payload
        return item

    # -- 只读子任务：父子关系与预算预留（HA05 首版） --------------------------------
    #
    # 作者 2026-07-17 定的语义：模型或作者显式委派只读分析，**服务端**创建父子关系；只允许一层；
    # 预算从父任务额度里预留。存储层因此只要三件事：同一 (parent_task_id, spawn_identity) 幂等、
    # 预留额度可汇总、状态迁移带 CAS（另一个 worker 不能把同一条孩子推两次）。

    #: 子任务/attempt 的终态集合（`outcome_unknown` 是终态，不是「等会再跑」）。
    CHILD_TERMINAL_STATUSES = ("succeeded", "failed", "cancelled", "outcome_unknown")

    # -- RB01：子运行的完整原始历史归档 ---------------------------------------------

    # -- 根任务预算（SA01c） --------------------------------------------------------
    #
    # 一个根任务一份持久余额（`limit/used/outstanding_reserved`）：父自身、全部孩子、重试/恢复/
    # 摘要共用它。预留先于外部派发；结算幂等且**不退款**——已派发/未知的消耗不能退回成新额度。
    # 这套语义与包内 `yanxu_harness.tasks.BudgetLedger` 一致，但账本权威是**项目库**（不打开包内
    # 参考 SQLite，也不另立第二个账本）。

    BUDGET_UNITS = ("model_requests",)
    BUDGET_RESERVATION_STATES = ("reserved", "settled", "unknown", "released")

    CHILD_DISPATCH_CHARGE = "child-budget-exhausted"

    def list_turns(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM agent_v2_turns
                WHERE session_id = ? AND project_id = ?
                ORDER BY created_at, id
                """,
                (session_id, self.project_id),
            ).fetchall()
        return [self._turn_row(row) for row in rows if row is not None]

    def first_turn(self, session_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM agent_v2_turns
                WHERE session_id = ? AND project_id = ?
                ORDER BY created_at, id
                LIMIT 1
                """,
                (session_id, self.project_id),
            ).fetchone()
        return self._turn_row(row)

    def list_timeline_turns(self, session_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        """Read only the newest bounded window for a public timeline."""

        bounded_limit = max(1, min(int(limit), 100))
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM agent_v2_turns
                WHERE session_id = ? AND project_id = ?
                  AND request_id NOT LIKE 'plan-control:%'
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (session_id, self.project_id, bounded_limit),
            ).fetchall()
        return [self._turn_row(row) for row in reversed(rows) if row is not None]
