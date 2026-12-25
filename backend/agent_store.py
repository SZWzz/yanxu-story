"""Durable, project-scoped storage for the rebuilt StoryIDE agent.

The store is intentionally independent from the old Agent tables.  Existing
history is left untouched, while the new conversation contract gets one small
set of tables with explicit session, turn, event, and deferred-interaction
boundaries.
"""

from __future__ import annotations

import base64
import binascii
import json
import hashlib
import math
import re
import sqlite3
import threading
import uuid
from contextlib import nullcontext
from decimal import Decimal, InvalidOperation
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

from .agent_authorization import normalize_authorization_mode
from .agent_capability_status import (
    CAPABILITY_STATUS_CONTEXT_KEY,
    MAX_CAPABILITY_STATUS_RECORDS,
    normalize_status_record,
)
from .agent_contracts import (
    public_attempt,
    public_child_run,
    public_event,
    public_operation,
    public_session,
    public_turn,
)
from .execution_admission import (
    AdmissionError,
    execution_admission_lock,
    ensure_preparation_capacity,
    ensure_payload_within_limit,
    ensure_queue_capacity,
    has_execution_slot,
)
from .agent_limits import bounded_value, serialized_size
from .agent_database import ensure_agent_database
from .story_state import StoryStateError, StoryStateStore
from .schema_versions import AGENT_SCHEMA_VERSION as CURRENT_AGENT_SCHEMA_VERSION
from .agent_child_policy import (
    CHILD_POLICY_VERSION,
    DEFAULT_CHILD_CONCURRENCY,
    DEFAULT_ROOT_REQUEST_LIMIT,
)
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
from .agent_store_util import _attempt_usage_json, _json, _now  # noqa: F401


SESSION_ARCHIVES = ("active", "archived", "all")
CURSOR_SEPARATOR = "|"
TRANSCRIPT_INLINE_BYTES = 64 * 1024
TRANSCRIPT_CHUNK_BYTES = 64 * 1024
MAX_TRANSCRIPT_PAGE_SIZE = 500

# A kind is a machine token the workflow chooses (`draft`, `outline`, `audit`), not free
# text: the UI maps it to a label and a target binding, so a stray kind would render as
# an unlabeled object nobody can apply.
_ARTIFACT_KIND_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_ACTIVE_RECOVERY_WORK = 50
MAX_RECOVERY_CANDIDATE_ROWS_PER_PROJECT = 100
MAX_CONTEXT_COMPRESSION_CHARS = 24_000
_ARTIFACT_SELECT_SQL = """SELECT artifact.rowid AS rowid, artifact.*,
    task_item.task_id AS task_id, task_item.item_id AS item_id
    FROM agent_v2_artifacts AS artifact
    LEFT JOIN agent_v2_task_batch_items AS task_item
      ON task_item.project_id = artifact.project_id AND task_item.turn_id = artifact.turn_id"""


def _encode_artifact_cursor(rowid: int) -> str:
    return base64.urlsafe_b64encode(str(int(rowid)).encode("ascii")).decode("ascii").rstrip("=")


def _decode_artifact_cursor(cursor: str) -> int:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        return int(base64.urlsafe_b64decode(padded.encode("ascii")).decode("ascii"))
    except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
        raise ValueError("invalid artifact cursor") from exc


def _optional_text(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) > limit:
        raise ValueError(f"value exceeds {limit} characters")
    return text


def _artifact_title(body: str) -> str:
    """The first non-empty line, unless it is markdown noise — then the kind stands."""
    for line in str(body or "").splitlines():
        stripped = line.strip().lstrip("#>-* ").strip()
        if stripped:
            return stripped[:60]
    return ""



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






def _aggregate_attempt_usage(attempts: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Sum one durable snapshot per attempt; absent fields remain unknown."""
    rows = list(attempts)
    reports = [row.get("usage") for row in rows if isinstance(row.get("usage"), Mapping)]

    def sum_known(field: str) -> int | None:
        values = [report.get(field) for report in reports]
        if not rows or len(values) != len(rows) or any(
            not isinstance(value, int) or isinstance(value, bool) or value < 0 for value in values
        ):
            return None
        return sum(values)

    price_versions = {
        str(report.get("price_version") or "").strip()
        for report in reports
        if str(report.get("price_version") or "").strip()
    }
    cost: str | None = None
    price_version: str | None = None
    if len(reports) == len(rows) and rows and len(price_versions) == 1:
        amounts: list[Decimal] = []
        for report in reports:
            raw_cost = report.get("cost")
            try:
                amount = Decimal(str(raw_cost))
                if not amount.is_finite() or amount < 0:
                    raise InvalidOperation
                amounts.append(amount)
            except (InvalidOperation, TypeError, ValueError):
                amounts = []
                break
        if len(amounts) == len(rows):
            cost = format(sum(amounts, Decimal("0")).normalize(), "f")
            price_version = next(iter(price_versions))

    reported_attempts = len(reports)
    if not rows or reported_attempts == 0 or reported_attempts < len(rows) or any(
        str(row.get("status") or "") == "outcome_unknown" for row in rows
    ):
        state = "unknown"
    elif any(str(row.get("status") or "") != "succeeded" for row in rows):
        state = "partial"
    elif any(sum_known(field) is None for field in ("input_tokens", "output_tokens", "total_tokens")):
        state = "partial"
    else:
        state = "complete"
    return {
        "state": state,
        "attempts": len(rows),
        "reported_attempts": reported_attempts,
        "requests": sum_known("requests"),
        "tool_calls": sum_known("tool_calls"),
        "input_tokens": sum_known("input_tokens"),
        "cache_read_tokens": sum_known("cache_read_tokens"),
        "output_tokens": sum_known("output_tokens"),
        "total_tokens": sum_known("total_tokens"),
        "cost": cost,
        "price_version": price_version,
    }




UNANSWERED_TOOL_RESULT_TEXT = "作者未回答（该交互已过期或被取消），这一笔没有执行。"


def _mark_unanswered_tool_results(history: Any, unanswered: set[str]) -> Any:
    """把「作者从没回答过的那一笔」在重放历史里改写成事实。

    挂起时写进历史的占位（「等待作者回答后继续。」）是给批准续跑当锚点用的；那张卡如果
    根本没被回答就过期了，占位还留在历史里，重试那一跑就认为那一笔已经有结果 ——
    于是既不重新问作者、也不执行任何东西，把回合直接报成成功（专项进度 §46 缺陷 ②）。

    只改内容，不删这一条：删掉会让那次工具调用悬空，真 provider 的请求体就不合法了。
    """
    if not isinstance(history, list) or not unanswered:
        return history
    rewritten: list[Any] = []
    for item in history:
        if isinstance(item, Mapping) and str(item.get("tool_call_id") or "") in unanswered:
            entry = dict(item)
            content = entry.get("content")
            if isinstance(content, str) or content is None:
                entry["content"] = UNANSWERED_TOOL_RESULT_TEXT
            else:
                entry["content"] = [{"type": "text", "text": UNANSWERED_TOOL_RESULT_TEXT}]
            entry["is_error"] = True
            rewritten.append(entry)
            continue
        rewritten.append(item)
    return rewritten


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


class AgentConflict(ValueError):
    """A durable Agent state change lost a version/lease/CAS race."""

    status_code = 409


class AgentEventCursorExpired(AgentConflict):
    """The durable cursor predates replayable rows and needs a snapshot reset."""

    def __init__(self, recovery: Mapping[str, Any]) -> None:
        super().__init__("agent event cursor expired; recover from the supplied snapshot")
        self.recovery = dict(recovery)


class AgentExpired(AgentConflict):
    status_code = 410


class AgentPayloadTooLarge(ValueError):
    """A valid Agent request exceeded its explicit UTF-8 byte budget."""

    status_code = 413


TERMINAL_TURN_STATUSES = {"succeeded", "failed", "canceled", "expired", "outcome_unknown"}
ACTIVE_ATTEMPT_STATUSES = {"queued", "running", "waiting_user"}
ATTEMPT_TERMINAL_STATUSES = TERMINAL_TURN_STATUSES | {"expired"}
# `resolved` 由审批交接写进库（见 `_create_resume_attempt_connection`）：它既不是「还活着」
# 也不是终态 —— 它派生出了下一个 attempt，本身不再可运行，也不该被取消当成冲突。
# 以前它不在任何集合里，于是 `cancel_attempt` 对它落到 raise 分支（批准后点取消 → 409）。
HANDED_OFF_ATTEMPT_STATUSES = {"resolved"}
ALL_ATTEMPT_STATUSES = ACTIVE_ATTEMPT_STATUSES | ATTEMPT_TERMINAL_STATUSES | HANDED_OFF_ATTEMPT_STATUSES
# F05 / G1（作者裁定：后端补字段）：会话列表上要写「这一格真的在等什么」，
# 而不是让前端拿 `authorization_mode` 猜待办。判据只有一个来源 —— 会话里**最新那一笔**
# 回合的耐久状态；`succeeded` / `canceled` / `expired` 都不再需要作者动手，所以映射成 None。
# 旧的失败不一直挂红：作者重跑成功之后，那一格就该安静下来。
TURN_ATTENTION = {
    "queued": "running",
    "running": "running",
    "waiting_user": "waiting",
    "outcome_unknown": "unknown",
    "failed": "failed",
}
ATTENTION_STATES = frozenset({"running", "waiting", "unknown", "failed"})
MAX_ASSISTANT_TEXT_CHARS = 80_000
MAX_INTERACTION_ITEMS = 48
MAX_INTERACTION_ARGS_CHARS = 40_000
MAX_INTERACTION_PREVIEW_CHARS = 24_000
MAX_PENDING_BATCH_CHARS = 64_000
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

# A staged answer is stored next to the turn, so it takes the same ceiling as the
# assistant text it came from; a *revision* is author-typed and takes the same limit
# rather than a silent second, larger one.
MAX_ARTIFACT_CONTENT_CHARS = MAX_ASSISTANT_TEXT_CHARS
ARTIFACT_STATUSES = {"staged", "superseded", "applied", "discarded"}
ARTIFACT_EDITABLE_STATUSES = {"staged"}
ARTIFACT_ID_PREFIX = "agent_artifact_"
ALLOWED_ATTEMPT_TRANSITIONS: dict[str, set[str]] = {
    "queued": {"running", "canceled"},
    "running": {"waiting_user", "succeeded", "failed", "canceled", "outcome_unknown"},
    "waiting_user": {"queued", "resolved", "canceled", "expired"},
    "outcome_unknown": {"reconciled"},
    "succeeded": set(),
    "failed": set(),
    "canceled": set(),
    "expired": set(),
    "reconciled": set(),
    "resolved": set(),
    }


def assert_attempt_transition(current: str, next_status: str) -> None:
    """状态机表参与判定，不只是装饰：非法迁移在这里挡，而不是靠 SQL 的 WHERE 悄悄不写。

    合法集从表里读；表本身由 `ALL_ATTEMPT_STATUSES` 覆盖 —— 少一个键就是少一次守卫。
    """

    if current not in ALLOWED_ATTEMPT_TRANSITIONS:
        raise AgentConflict(f"未知 attempt 状态 {current!r}；声明表里没有它")
    if next_status in ALLOWED_ATTEMPT_TRANSITIONS[current]:
        return
    raise AgentConflict(
        f"attempt 状态迁移 {current} → {next_status} 不是合法迁移"
        "；终态与已交接的 attempt 都不可复活，迟到回调要用 run_id fencing 而不是改写状态"
    )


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


class AgentStore:
    """Persist one agent data view while enforcing the bound project's id."""

    def __init__(self, story_store: StoryStateStore) -> None:
        self.story_store = story_store
        self.project_id = story_store.project_id
        self._lock = _shared_agent_lock(story_store.agent_db_path)
        ensure_agent_database(story_store)
        self._initialize()
        self.story_store._remember_agent_store(self)

    def _connect(self) -> sqlite3.Connection:
        return self.story_store._open_agent_connection()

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

    @staticmethod
    def _create_task_session_indexes(connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.create_task_session_indexes."""
        create_task_session_indexes(connection)

    @staticmethod
    def _create_task_summary_indexes(connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.create_task_summary_indexes."""
        create_task_summary_indexes(connection)

    @staticmethod
    def _create_task_decision_indexes(connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.create_task_decision_indexes."""
        create_task_decision_indexes(connection)

    @staticmethod
    def _create_task_batch_tables(connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.create_task_batch_tables."""
        create_task_batch_tables(connection)

    @staticmethod
    def _create_task_batch_control_table(connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.create_task_batch_control_table."""
        create_task_batch_control_table(connection)

    @classmethod
    def _initialize_task_schema(cls, connection: sqlite3.Connection) -> None:
        """Delegate to agent_store_schema.initialize_task_schema."""
        initialize_task_schema(connection)

    @staticmethod
    def get_agent_schema_version(story_store: StoryStateStore) -> int:
        """Delegate to agent_store_schema."""
        return agent_schema_version(story_store)

    @staticmethod
    def _id(prefix: str) -> str:
        return f"{prefix}_{uuid.uuid4().hex}"

    @staticmethod
    def _task_item_public(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "item_id": str(row["item_id"]),
            "target_kind": str(row["target_kind"]),
            "target_id": str(row["target_id"]),
            "base_version": str(row["base_version"]),
            "label": str(row["label"] or ""),
            "ordinal": int(row["ordinal"]),
            "status": str(row["status"]),
            "version": int(row["version"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _task_session_public(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "link_id": str(row["link_id"]),
            "project_id": str(row["project_id"]),
            "task_id": str(row["task_id"]),
            "item_id": str(row["item_id"]) if row["item_id"] is not None else None,
            "session_id": str(row["session_id"]),
            "relation": str(row["relation"]),
            "created_at": str(row["created_at"]),
        }

    @staticmethod
    def _task_summary_public(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "summary_id": str(row["summary_id"]),
            "project_id": str(row["project_id"]),
            "task_id": str(row["task_id"]),
            "item_id": str(row["item_id"]) if row["item_id"] is not None else None,
            "revision": int(row["revision"]),
            "status": str(row["status"]),
            "content_text": str(row["content_text"]),
            "source_turn_id": str(row["source_turn_id"]) if row["source_turn_id"] else None,
            "source_artifact_id": str(row["source_artifact_id"]) if row["source_artifact_id"] else None,
            "source_version": str(row["source_version"]) if row["source_version"] is not None else None,
            "stale_reason": str(row["stale_reason"] or ""),
            "version": int(row["version"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _task_decision_public(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "decision_id": str(row["decision_id"]),
            "project_id": str(row["project_id"]),
            "task_id": str(row["task_id"]),
            "item_id": str(row["item_id"]) if row["item_id"] is not None else None,
            "revision": int(row["revision"]),
            "status": str(row["status"]),
            "content_text": str(row["content_text"]),
            "source_turn_id": str(row["source_turn_id"]) if row["source_turn_id"] else None,
            "source_artifact_id": str(row["source_artifact_id"]) if row["source_artifact_id"] else None,
            "source_version": str(row["source_version"]) if row["source_version"] is not None else None,
            "source_summary_id": str(row["source_summary_id"]) if row["source_summary_id"] else None,
            "accepted_at": str(row["accepted_at"]) if row["accepted_at"] else None,
            "stale_reason": str(row["stale_reason"] or ""),
            "version": int(row["version"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _task_request_hash(payload: Mapping[str, Any]) -> str:
        encoded = json.dumps(
            dict(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        if len(encoded) > MAX_AGENT_TASK_SUMMARY_REQUEST_BYTES:
            raise AgentPayloadTooLarge("task summary or decision payload exceeds the UTF-8 byte limit")
        return hashlib.sha256(encoded).hexdigest()

    def _task_source_version_connection(
        self,
        connection: sqlite3.Connection,
        *,
        task_id: str,
        item_id: str | None,
        source_turn_id: str | None = None,
        source_artifact_id: str | None = None,
    ) -> int | None:
        """Return a source version only when its session is linked to this task."""

        if source_turn_id and source_artifact_id:
            raise ValueError("a task summary can bind one source kind at a time")
        if not source_turn_id and not source_artifact_id:
            return None
        if source_turn_id:
            query = """SELECT turn.version
                FROM agent_v2_turns AS turn
                WHERE turn.project_id = ? AND turn.id = ? AND EXISTS (
                    SELECT 1 FROM agent_v2_task_sessions AS link
                    WHERE link.project_id = turn.project_id
                      AND link.task_id = ? AND link.session_id = turn.session_id"""
            params: list[Any] = [self.project_id, source_turn_id, task_id]
            if item_id is not None:
                query += " AND (link.item_id IS NULL OR link.item_id = ?)"
                params.append(item_id)
            query += ")"
            row = connection.execute(query, params).fetchone()
        else:
            query = """SELECT artifact.artifact_version
                FROM agent_v2_artifacts AS artifact
                WHERE artifact.project_id = ? AND artifact.artifact_id = ? AND EXISTS (
                    SELECT 1 FROM agent_v2_task_sessions AS link
                    WHERE link.project_id = artifact.project_id
                      AND link.task_id = ? AND link.session_id = artifact.session_id"""
            params = [self.project_id, source_artifact_id, task_id]
            if item_id is not None:
                query += " AND (link.item_id IS NULL OR link.item_id = ?)"
                params.append(item_id)
            query += ")"
            row = connection.execute(query, params).fetchone()
        if row is None:
            raise KeyError("task source not found")
        return int(row[0])

    def _mark_task_sources_stale_connection(
        self, connection: sqlite3.Connection, task_id: str
    ) -> None:
        now = _now()
        for table, id_column, active_statuses in (
            ("agent_v2_task_summaries", "summary_id", ("pending_review", "accepted")),
            ("agent_v2_task_decisions", "decision_id", ("proposed", "accepted")),
        ):
            placeholders = ",".join("?" for _ in active_statuses)
            rows = connection.execute(
                f"""SELECT * FROM {table}
                WHERE project_id = ? AND task_id = ? AND status IN ({placeholders})
                  AND (source_turn_id IS NOT NULL OR source_artifact_id IS NOT NULL)""",
                (self.project_id, task_id, *active_statuses),
            ).fetchall()
            for row in rows:
                stale_reason = ""
                try:
                    actual_version = self._task_source_version_connection(
                        connection,
                        task_id=task_id,
                        item_id=str(row["item_id"]) if row["item_id"] is not None else None,
                        source_turn_id=str(row["source_turn_id"]) if row["source_turn_id"] else None,
                        source_artifact_id=(
                            str(row["source_artifact_id"]) if row["source_artifact_id"] else None
                        ),
                    )
                except KeyError:
                    actual_version = None
                    stale_reason = "source_missing_or_unlinked"
                if not stale_reason and str(actual_version) != str(row["source_version"]):
                    stale_reason = "source_version_changed"
                if stale_reason:
                    connection.execute(
                        f"""UPDATE {table} SET status = 'stale', stale_reason = ?,
                            version = version + 1, updated_at = ?
                            WHERE project_id = ? AND {id_column} = ? AND version = ?""",
                        (stale_reason, now, self.project_id, row[id_column], row["version"]),
                    )

    @staticmethod
    def _normalize_task_summary_text(content_text: str) -> str:
        content = str(content_text or "")
        if not content.strip():
            raise ValueError("task summary or decision content is empty")
        if len(content) > MAX_AGENT_TASK_SUMMARY_CHARS:
            raise ValueError("task summary or decision content exceeds 20000 characters")
        return content

    @staticmethod
    def _require_task_connection(connection: sqlite3.Connection, project_id: str, task_id: str) -> None:
        if connection.execute(
            "SELECT 1 FROM agent_v2_tasks WHERE project_id = ? AND task_id = ?",
            (project_id, task_id),
        ).fetchone() is None:
            raise KeyError("agent task not found")

    def list_task_summaries(self, task_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        bounded_limit = max(1, min(int(limit), 100))
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_task_connection(connection, self.project_id, str(task_id))
            self._mark_task_sources_stale_connection(connection, str(task_id))
            rows = connection.execute(
                """SELECT * FROM agent_v2_task_summaries
                WHERE project_id = ? AND task_id = ? ORDER BY revision DESC, summary_id DESC LIMIT ?""",
                (self.project_id, str(task_id), bounded_limit),
            ).fetchall()
            return [self._task_summary_public(row) for row in rows]

    def list_task_decisions(self, task_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        bounded_limit = max(1, min(int(limit), 100))
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_task_connection(connection, self.project_id, str(task_id))
            self._mark_task_sources_stale_connection(connection, str(task_id))
            rows = connection.execute(
                """SELECT * FROM agent_v2_task_decisions
                WHERE project_id = ? AND task_id = ? ORDER BY revision DESC, decision_id DESC LIMIT ?""",
                (self.project_id, str(task_id), bounded_limit),
            ).fetchall()
            return [self._task_decision_public(row) for row in rows]

    def create_task_summary(
        self,
        task_id: str,
        *,
        request_id: str,
        content_text: str,
        item_id: str | None = None,
        source_turn_id: str | None = None,
        source_artifact_id: str | None = None,
        source_version: int | None = None,
    ) -> tuple[dict[str, Any], bool]:
        task_id = str(task_id or "").strip()
        request_id = str(request_id or "").strip()
        content = self._normalize_task_summary_text(content_text)
        item_id = str(item_id or "").strip() or None
        source_turn_id = str(source_turn_id or "").strip() or None
        source_artifact_id = str(source_artifact_id or "").strip() or None
        if not task_id or not request_id or len(request_id) > 160:
            raise ValueError("task_id and request_id are required")
        if source_turn_id and source_artifact_id:
            raise ValueError("a task summary can bind one source kind at a time")
        if bool(source_turn_id or source_artifact_id) != (source_version is not None):
            raise ValueError("source_version is required exactly when a source is bound")
        payload = {
            "operation": "create_task_summary",
            "task_id": task_id,
            "item_id": item_id,
            "content_text": content,
            "source_turn_id": source_turn_id,
            "source_artifact_id": source_artifact_id,
            "source_version": source_version,
        }
        request_hash = self._task_request_hash(payload)
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            prior = connection.execute(
                "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND request_id = ?",
                (self.project_id, request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise AgentConflict("summary request_id was already used with a different payload")
                self._mark_task_sources_stale_connection(connection, task_id)
                current = connection.execute(
                    "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND summary_id = ?",
                    (self.project_id, str(prior["summary_id"])),
                ).fetchone()
                if current is None:
                    raise AgentConflict("idempotent task summary is incomplete")
                return self._task_summary_public(current), False

            self._require_task_connection(connection, self.project_id, task_id)
            if item_id is not None and connection.execute(
                """SELECT 1 FROM agent_v2_task_items
                WHERE project_id = ? AND task_id = ? AND item_id = ?""",
                (self.project_id, task_id, item_id),
            ).fetchone() is None:
                raise KeyError("task source not found")
            actual_source_version = self._task_source_version_connection(
                connection,
                task_id=task_id,
                item_id=item_id,
                source_turn_id=source_turn_id,
                source_artifact_id=source_artifact_id,
            )
            if actual_source_version != source_version:
                raise AgentConflict("task summary source version changed")
            revision = int(
                connection.execute(
                    "SELECT COALESCE(MAX(revision), 0) + 1 FROM agent_v2_task_summaries "
                    "WHERE project_id = ? AND task_id = ?",
                    (self.project_id, task_id),
                ).fetchone()[0]
            )
            now = _now()
            summary_id = self._id("agent_task_summary")
            connection.execute(
                """INSERT INTO agent_v2_task_summaries(
                    summary_id, project_id, task_id, item_id, revision, status, content_text,
                    source_turn_id, source_artifact_id, source_version, request_id, request_hash,
                    stale_reason, version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'pending_review', ?, ?, ?, ?, ?, ?, '', 1, ?, ?)""",
                (
                    summary_id,
                    self.project_id,
                    task_id,
                    item_id,
                    revision,
                    content,
                    source_turn_id,
                    source_artifact_id,
                    str(actual_source_version) if actual_source_version is not None else None,
                    request_id,
                    request_hash,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND summary_id = ?",
                (self.project_id, summary_id),
            ).fetchone()
            if row is None:
                raise AgentConflict("task summary was not persisted")
            return self._task_summary_public(row), True

    def _task_public(self, connection: sqlite3.Connection, task_id: str) -> dict[str, Any] | None:
        task = connection.execute(
            "SELECT * FROM agent_v2_tasks WHERE project_id = ? AND task_id = ?",
            (self.project_id, task_id),
        ).fetchone()
        if task is None:
            return None
        items = connection.execute(
            "SELECT * FROM agent_v2_task_items WHERE project_id = ? AND task_id = ? "
            "ORDER BY ordinal, item_id",
            (self.project_id, task_id),
        ).fetchall()
        sessions = connection.execute(
            """SELECT * FROM agent_v2_task_sessions
            WHERE project_id = ? AND task_id = ? ORDER BY created_at, link_id""",
            (self.project_id, task_id),
        ).fetchall()
        return {
            "task_id": str(task["task_id"]),
            "project_id": str(task["project_id"]),
            "request_id": str(task["request_id"]),
            "title": str(task["title"]),
            "status": str(task["status"]),
            "control_version": int(task["control_version"]),
            "items": [self._task_item_public(row) for row in items],
            "sessions": [self._task_session_public(row) for row in sessions],
            "created_at": str(task["created_at"]),
            "updated_at": str(task["updated_at"]),
        }

    def _task_batch_public(
        self, connection: sqlite3.Connection, batch_id: str
    ) -> dict[str, Any] | None:
        batch = connection.execute(
            "SELECT * FROM agent_v2_task_batches WHERE project_id = ? AND batch_id = ?",
            (self.project_id, str(batch_id)),
        ).fetchone()
        if batch is None:
            return None
        rows = connection.execute(
            """SELECT batch_item.*,
                      attempt.status AS attempt_status,
                      turn.status AS turn_status,
                      attempt.run_id AS current_run_id
            FROM agent_v2_task_batch_items AS batch_item
            LEFT JOIN agent_v2_attempts AS attempt
              ON attempt.project_id = batch_item.project_id AND attempt.id = batch_item.attempt_id
            LEFT JOIN agent_v2_turns AS turn
              ON turn.project_id = batch_item.project_id AND turn.id = batch_item.turn_id
            WHERE batch_item.project_id = ? AND batch_item.batch_id = ?
            ORDER BY batch_item.ordinal, batch_item.batch_item_id""",
            (self.project_id, str(batch_id)),
        ).fetchall()
        turn_ids = sorted({str(row["turn_id"]) for row in rows if row["turn_id"] is not None})
        attempts_by_turn: dict[str, list[dict[str, Any]]] = {turn_id: [] for turn_id in turn_ids}
        if turn_ids:
            placeholders = ", ".join("?" for _ in turn_ids)
            attempt_rows = connection.execute(
                f"SELECT * FROM agent_v2_attempts WHERE project_id = ? AND turn_id IN ({placeholders}) "
                "ORDER BY turn_id, attempt_no, id",
                (self.project_id, *turn_ids),
            ).fetchall()
            for attempt_row in attempt_rows:
                attempt = self._attempt_row(attempt_row)
                if attempt is not None:
                    attempts_by_turn.setdefault(str(attempt["turn_id"]), []).append(attempt)
        counts = {
            status: 0
            for status in (
                "pending", "queued", "running", "waiting_user", "succeeded",
                "failed", "canceled", "outcome_unknown", "unknown",
            )
        }
        items: list[dict[str, Any]] = []
        for row in rows:
            raw_status = str(
                row["attempt_status"]
                or row["turn_status"]
                or ("pending" if row["turn_id"] is None else "unknown")
            )
            status = raw_status if raw_status in counts else "unknown"
            counts[status] += 1
            items.append(
                {
                    "batch_item_id": str(row["batch_item_id"]),
                    "item_id": str(row["item_id"]),
                    "ordinal": int(row["ordinal"]),
                    "status": status,
                    "turn_id": str(row["turn_id"]) if row["turn_id"] is not None else None,
                    "attempt_id": str(row["attempt_id"]) if row["attempt_id"] is not None else None,
                    "run_id": str(row["current_run_id"] or row["run_id"])
                    if row["current_run_id"] or row["run_id"]
                    else None,
                    "attempts": [
                        public_attempt(attempt)
                        for attempt in attempts_by_turn.get(str(row["turn_id"] or ""), [])
                    ],
                    "usage": _aggregate_attempt_usage(
                        attempts_by_turn.get(str(row["turn_id"] or ""), [])
                    ),
                    "created_at": str(row["created_at"]),
                    "updated_at": str(row["updated_at"]),
                }
            )

        persisted_status = str(batch["status"])
        if persisted_status in {"pause_requested", "paused", "canceled", "outcome_unknown"}:
            status = persisted_status
        elif counts["outcome_unknown"]:
            status = "outcome_unknown"
        elif counts["waiting_user"]:
            status = "waiting_user"
        elif counts["running"]:
            status = "running"
        elif counts["queued"]:
            status = "queued"
        elif items and counts["succeeded"] == len(items):
            status = "succeeded"
        elif counts["failed"]:
            status = "partially_failed" if counts["succeeded"] or counts["pending"] else "failed"
        elif counts["canceled"]:
            status = "canceled"
        elif counts["succeeded"]:
            status = "in_progress"
        else:
            status = persisted_status

        return {
            "batch_id": str(batch["batch_id"]),
            "project_id": str(batch["project_id"]),
            "task_id": str(batch["task_id"]),
            "request_id": str(batch["request_id"]),
            "status": status,
            "control_version": int(batch["control_version"]),
            "items": items,
            "usage": _aggregate_attempt_usage(
                [attempt for values in attempts_by_turn.values() for attempt in values]
            ),
            "progress": {
                "completed": counts["succeeded"],
                "total": len(items),
                "counts": counts,
            },
            "created_at": str(batch["created_at"]),
            "updated_at": str(batch["updated_at"]),
        }

    @staticmethod
    def _normalize_task_batch_request(
        *, request_id: str, item_ids: Sequence[str], task_id: str
    ) -> tuple[str, list[str], str]:
        normalized_request_id = str(request_id or "").strip()
        normalized_task_id = str(task_id or "").strip()
        if not normalized_request_id or len(normalized_request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        if not normalized_task_id or len(normalized_task_id) > 160:
            raise ValueError("task_id must contain 1 to 160 characters")
        if not isinstance(item_ids, Sequence) or isinstance(item_ids, (str, bytes)):
            raise ValueError("batch item_ids must be a list")
        if not 1 <= len(item_ids) <= MAX_AGENT_TASK_ITEMS:
            raise ValueError(f"batch must contain 1 to {MAX_AGENT_TASK_ITEMS} items")
        normalized_items = [str(item_id or "").strip() for item_id in item_ids]
        if any(not item_id or len(item_id) > 160 for item_id in normalized_items):
            raise ValueError("each batch item_id must contain 1 to 160 characters")
        if len(set(normalized_items)) != len(normalized_items):
            raise ValueError("batch item_ids must be unique")
        payload = {"task_id": normalized_task_id, "item_ids": normalized_items}
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > MAX_AGENT_TASK_REQUEST_BYTES:
            raise AgentPayloadTooLarge("task batch payload exceeds the UTF-8 byte limit")
        request_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        return normalized_request_id, normalized_items, request_hash

    def create_task_batch(
        self,
        task_id: str,
        *,
        request_id: str,
        item_ids: Sequence[str],
    ) -> tuple[dict[str, Any], bool]:
        """Persist an ordered task batch without creating another execution engine."""

        normalized_task_id = str(task_id or "").strip()
        normalized_request_id, normalized_item_ids, request_hash = self._normalize_task_batch_request(
            task_id=normalized_task_id,
            request_id=request_id,
            item_ids=item_ids,
        )
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            task = connection.execute(
                "SELECT 1 FROM agent_v2_tasks WHERE project_id = ? AND task_id = ?",
                (self.project_id, normalized_task_id),
            ).fetchone()
            if task is None:
                raise KeyError("agent task not found")
            existing = connection.execute(
                "SELECT batch_id, request_hash FROM agent_v2_task_batches "
                "WHERE project_id = ? AND request_id = ?",
                (self.project_id, normalized_request_id),
            ).fetchone()
            if existing is not None:
                if str(existing["request_hash"]) != request_hash:
                    raise AgentConflict("task batch request_id was already used with a different payload")
                batch = self._task_batch_public(connection, str(existing["batch_id"]))
                if batch is None:
                    raise AgentConflict("idempotent task batch record is incomplete")
                return batch, False

            placeholders = ", ".join("?" for _ in normalized_item_ids)
            found = {
                str(row[0])
                for row in connection.execute(
                    f"SELECT item_id FROM agent_v2_task_items WHERE project_id = ? AND task_id = ? "
                    f"AND item_id IN ({placeholders})",
                    (self.project_id, normalized_task_id, *normalized_item_ids),
                ).fetchall()
            }
            if found != set(normalized_item_ids):
                raise KeyError("agent task item not found")

            batch_id = self._id("agent_task_batch")
            connection.execute(
                """INSERT INTO agent_v2_task_batches(
                    batch_id, project_id, task_id, request_id, request_hash, status,
                    control_version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'planned', 1, ?, ?)""",
                (
                    batch_id, self.project_id, normalized_task_id, normalized_request_id,
                    request_hash, now, now,
                ),
            )
            for ordinal, item_id in enumerate(normalized_item_ids):
                connection.execute(
                    """INSERT INTO agent_v2_task_batch_items(
                        batch_item_id, project_id, task_id, batch_id, item_id, ordinal,
                        turn_id, attempt_id, run_id, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?)""",
                    (
                        self._id("agent_task_batch_item"), self.project_id, normalized_task_id,
                        batch_id, item_id, ordinal, now, now,
                    ),
                )
            batch = self._task_batch_public(connection, batch_id)
            if batch is None:
                raise AgentConflict("task batch creation did not produce a readable record")
            return batch, True

    def get_task_batch(self, task_id: str, batch_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM agent_v2_task_batches WHERE project_id = ? "
                "AND task_id = ? AND batch_id = ?",
                (self.project_id, str(task_id), str(batch_id)),
            ).fetchone()
            return self._task_batch_public(connection, str(batch_id)) if row is not None else None

    def request_task_batch_pause(
        self,
        task_id: str,
        batch_id: str,
        *,
        request_id: str,
        expected_control_version: int,
    ) -> tuple[dict[str, Any], bool]:
        """Persist an author pause request without canceling current work or approval."""

        normalized_task_id = str(task_id or "").strip()
        normalized_batch_id = str(batch_id or "").strip()
        normalized_request_id = str(request_id or "").strip()
        expected_version = int(expected_control_version)
        if not normalized_task_id or len(normalized_task_id) > 160:
            raise ValueError("task_id must contain 1 to 160 characters")
        if not normalized_batch_id or len(normalized_batch_id) > 160:
            raise ValueError("batch_id must contain 1 to 160 characters")
        if not normalized_request_id or len(normalized_request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        if expected_version < 1 or expected_version > 1_000_000:
            raise ValueError("expected_control_version must be between 1 and 1000000")
        payload = {
            "action": "pause",
            "task_id": normalized_task_id,
            "batch_id": normalized_batch_id,
            "expected_control_version": expected_version,
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        request_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            now = _now()
            batch = connection.execute(
                """SELECT * FROM agent_v2_task_batches
                WHERE project_id = ? AND task_id = ? AND batch_id = ?""",
                (self.project_id, normalized_task_id, normalized_batch_id),
            ).fetchone()
            if batch is None:
                raise KeyError("agent task batch not found")
            prior = connection.execute(
                """SELECT request_hash FROM agent_v2_task_batch_controls
                WHERE project_id = ? AND batch_id = ? AND request_id = ?""",
                (self.project_id, normalized_batch_id, normalized_request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise AgentConflict("task batch control request_id was reused with a different payload")
                prior_result = self._task_batch_public(connection, normalized_batch_id)
                if prior_result is None:
                    raise AgentConflict("idempotent task batch control is incomplete")
                return prior_result, False

            current = self._task_batch_public(connection, normalized_batch_id)
            if current is None:
                raise KeyError("agent task batch not found")
            if int(batch["control_version"]) != expected_version:
                raise AgentConflict("task batch control version precondition failed")
            if current["status"] in {
                "pause_requested", "paused", "canceled", "succeeded", "failed", "outcome_unknown",
            }:
                raise AgentConflict("task batch cannot be paused from its current state")
            if not any(
                item["status"] in {"pending", "queued", "running", "waiting_user"}
                for item in current["items"]
            ):
                raise AgentConflict("task batch has no remaining work to pause")

            next_version = expected_version + 1
            cursor = connection.execute(
                """UPDATE agent_v2_task_batches
                SET status = 'pause_requested', control_version = ?, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND batch_id = ? AND control_version = ?""",
                (
                    next_version, now, self.project_id, normalized_task_id,
                    normalized_batch_id, expected_version,
                ),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("task batch changed before pause request")
            connection.execute(
                """INSERT INTO agent_v2_task_batch_controls(
                    control_id, project_id, task_id, batch_id, request_id, request_hash,
                    action, expected_control_version, result_control_version,
                    result_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pause', ?, ?, 'pause_requested', ?)""",
                (
                    self._id("agent_task_batch_control"), self.project_id,
                    normalized_task_id, normalized_batch_id, normalized_request_id,
                    request_hash, expected_version, next_version, now,
                ),
            )
            self._settle_task_batch_pause_connection(
                connection, normalized_batch_id, now=now
            )
            result = self._task_batch_public(connection, normalized_batch_id)
            if result is None:
                raise AgentConflict("task batch pause request did not produce a readable record")
            return result, True

    def _settle_task_batch_pause_connection(
        self, connection: sqlite3.Connection, batch_id: str, *, now: str
    ) -> str | None:
        """Confirm pause only after every bound attempt and operation has a known boundary."""

        batch = connection.execute(
            "SELECT status FROM agent_v2_task_batches WHERE project_id = ? AND batch_id = ?",
            (self.project_id, str(batch_id)),
        ).fetchone()
        if batch is None or str(batch["status"]) != "pause_requested":
            return str(batch["status"]) if batch is not None else None

        rows = connection.execute(
            """SELECT batch_item.turn_id, attempt.status AS attempt_status,
                      turn.status AS turn_status
            FROM agent_v2_task_batch_items AS batch_item
            LEFT JOIN agent_v2_attempts AS attempt
              ON attempt.project_id = batch_item.project_id AND attempt.id = batch_item.attempt_id
            LEFT JOIN agent_v2_turns AS turn
              ON turn.project_id = batch_item.project_id AND turn.id = batch_item.turn_id
            WHERE batch_item.project_id = ? AND batch_item.batch_id = ?""",
            (self.project_id, str(batch_id)),
        ).fetchall()
        attempt_statuses = {
            str(row["attempt_status"] or "pending") for row in rows
        } | {str(row["turn_status"] or "pending") for row in rows}
        turn_ids = [str(row["turn_id"]) for row in rows if row["turn_id"]]
        running = bool(attempt_statuses & {"running"})
        operation_statuses: set[str] = set()
        if turn_ids:
            placeholders = ", ".join("?" for _ in turn_ids)
            operation_statuses = {
                str(row[0])
                for row in connection.execute(
                    f"SELECT status FROM agent_v2_operations WHERE project_id = ? "
                    f"AND turn_id IN ({placeholders})",
                    (self.project_id, *turn_ids),
                ).fetchall()
            }
        if "outcome_unknown" in attempt_statuses or "outcome_unknown" in operation_statuses:
            target_status = "outcome_unknown"
        elif running or operation_statuses & {"planned", "running"}:
            return "pause_requested"
        else:
            target_status = "paused"

        connection.execute(
            "UPDATE agent_v2_task_batches SET status = ?, updated_at = ? "
            "WHERE project_id = ? AND batch_id = ? AND status = 'pause_requested'",
            (target_status, now, self.project_id, str(batch_id)),
        )
        connection.execute(
            """UPDATE agent_v2_task_batch_controls SET result_status = ?
            WHERE control_id = (
                SELECT control_id FROM agent_v2_task_batch_controls
                WHERE project_id = ? AND batch_id = ? AND action = 'pause'
                ORDER BY created_at DESC, control_id DESC LIMIT 1
            )""",
            (target_status, self.project_id, str(batch_id)),
        )
        return target_status

    def settle_task_batch_pause(self, batch_id: str) -> dict[str, Any] | None:
        """Advance a pause request at a run boundary; unknown work is never called paused."""

        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._settle_task_batch_pause_connection(connection, batch_id, now=_now())
            return self._task_batch_public(connection, str(batch_id))

    def has_task_batch_control_request(self, batch_id: str, request_id: str) -> bool:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM agent_v2_task_batch_controls "
                "WHERE project_id = ? AND batch_id = ? AND request_id = ? LIMIT 1",
                (self.project_id, str(batch_id), str(request_id)),
            ).fetchone()
        return row is not None

    def request_task_batch_resume(
        self,
        task_id: str,
        batch_id: str,
        *,
        request_id: str,
        expected_control_version: int,
        authorization_modes: Mapping[str, str],
    ) -> tuple[dict[str, Any], bool]:
        """Explicitly reopen a safely paused batch after host-side revalidation."""

        normalized_task_id = str(task_id or "").strip()
        normalized_batch_id = str(batch_id or "").strip()
        normalized_request_id = str(request_id or "").strip()
        expected_version = int(expected_control_version)
        if not normalized_task_id or len(normalized_task_id) > 160:
            raise ValueError("task_id must contain 1 to 160 characters")
        if not normalized_batch_id or len(normalized_batch_id) > 160:
            raise ValueError("batch_id must contain 1 to 160 characters")
        if not normalized_request_id or len(normalized_request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        if expected_version < 1 or expected_version > 1_000_000:
            raise ValueError("expected_control_version must be between 1 and 1000000")
        payload = {
            "action": "resume",
            "task_id": normalized_task_id,
            "batch_id": normalized_batch_id,
            "expected_control_version": expected_version,
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        request_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        normalized_authorizations = {
            str(attempt_id): normalize_authorization_mode(mode)
            for attempt_id, mode in authorization_modes.items()
        }
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            now = _now()
            batch = connection.execute(
                "SELECT * FROM agent_v2_task_batches WHERE project_id = ? AND task_id = ? AND batch_id = ?",
                (self.project_id, normalized_task_id, normalized_batch_id),
            ).fetchone()
            if batch is None:
                raise KeyError("agent task batch not found")
            prior = connection.execute(
                "SELECT request_hash FROM agent_v2_task_batch_controls "
                "WHERE project_id = ? AND batch_id = ? AND request_id = ?",
                (self.project_id, normalized_batch_id, normalized_request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise AgentConflict("task batch control request_id was reused with a different payload")
                prior_result = self._task_batch_public(connection, normalized_batch_id)
                if prior_result is None:
                    raise AgentConflict("idempotent task batch control is incomplete")
                return prior_result, False

            current = self._task_batch_public(connection, normalized_batch_id)
            if current is None:
                raise KeyError("agent task batch not found")
            if current["status"] != "paused":
                raise AgentConflict("task batch must reach a safe paused boundary before resume")
            if int(batch["control_version"]) != expected_version:
                raise AgentConflict("task batch control version precondition failed")
            if any(item["status"] in {"outcome_unknown", "unknown"} for item in current["items"]):
                raise AgentConflict("task batch contains work with an unknown outcome")

            bound_turn_ids = [str(item["turn_id"]) for item in current["items"] if item.get("turn_id")]
            if bound_turn_ids:
                placeholders = ", ".join("?" for _ in bound_turn_ids)
                active = connection.execute(
                    f"SELECT 1 FROM agent_v2_attempts WHERE project_id = ? "
                    f"AND turn_id IN ({placeholders}) AND status = 'running' LIMIT 1",
                    (self.project_id, *bound_turn_ids),
                ).fetchone()
                if active is not None:
                    raise AgentConflict("task batch has a running attempt")
                unresolved_operation = connection.execute(
                    f"SELECT 1 FROM agent_v2_operations WHERE project_id = ? "
                    f"AND turn_id IN ({placeholders}) AND status IN ('planned', 'running', 'outcome_unknown') LIMIT 1",
                    (self.project_id, *bound_turn_ids),
                ).fetchone()
                if unresolved_operation is not None:
                    raise AgentConflict("task batch has an operation without a proven outcome")

            queued_rows = connection.execute(
                """SELECT attempt.id, attempt.status, attempt.config_json
                FROM agent_v2_task_batch_items AS batch_item
                JOIN agent_v2_attempts AS attempt
                  ON attempt.project_id = batch_item.project_id AND attempt.id = batch_item.attempt_id
                WHERE batch_item.project_id = ? AND batch_item.batch_id = ?
                  AND attempt.status = 'queued'""",
                (self.project_id, normalized_batch_id),
            ).fetchall()
            queued_ids = {str(row["id"]) for row in queued_rows}
            if queued_ids != set(normalized_authorizations):
                raise AgentConflict("queued batch attempts changed during resume validation")
            for row in queued_rows:
                config = _json(row["config_json"], {})
                config["authorization_mode"] = normalized_authorizations[str(row["id"])]
                connection.execute(
                    "UPDATE agent_v2_attempts SET config_json = ?, version = version + 1 "
                    "WHERE id = ? AND project_id = ? AND status = 'queued'",
                    (
                        json.dumps(config, ensure_ascii=False, separators=(",", ":")),
                        str(row["id"]), self.project_id,
                    ),
                )

            next_version = expected_version + 1
            cursor = connection.execute(
                """UPDATE agent_v2_task_batches SET status = 'queued', control_version = ?, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND batch_id = ?
                  AND status = 'paused' AND control_version = ?""",
                (
                    next_version, now, self.project_id, normalized_task_id,
                    normalized_batch_id, expected_version,
                ),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("task batch changed before resume")
            connection.execute(
                """INSERT INTO agent_v2_task_batch_controls(
                    control_id, project_id, task_id, batch_id, request_id, request_hash,
                    action, expected_control_version, result_control_version,
                    result_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'resume', ?, ?, 'queued', ?)""",
                (
                    self._id("agent_task_batch_control"), self.project_id,
                    normalized_task_id, normalized_batch_id, normalized_request_id,
                    request_hash, expected_version, next_version, now,
                ),
            )
            result = self._task_batch_public(connection, normalized_batch_id)
            if result is None:
                raise AgentConflict("task batch resume did not produce a readable record")
            return result, True

    def list_task_batches(self, task_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        bounded_limit = max(1, min(int(limit), 100))
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT batch_id FROM agent_v2_task_batches WHERE project_id = ? AND task_id = ? "
                "ORDER BY created_at DESC, batch_id DESC LIMIT ?",
                (self.project_id, str(task_id), bounded_limit),
            ).fetchall()
            return [
                batch
                for row in rows
                if (batch := self._task_batch_public(connection, str(row["batch_id"]))) is not None
            ]

    def get_turn_batch_binding(self, turn_id: str) -> dict[str, str] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """SELECT task_id, batch_id, item_id
                FROM agent_v2_task_batch_items
                WHERE project_id = ? AND turn_id = ?""",
                (self.project_id, str(turn_id)),
            ).fetchone()
        if row is None:
            return None
        return {key: str(row[key]) for key in ("task_id", "batch_id", "item_id")}

    def attempt_blocked_by_task_batch_control(self, attempt_id: str) -> bool:
        with self._lock, self._connect() as connection:
            return self._attempt_blocked_by_task_batch_control_connection(
                connection, str(attempt_id)
            )

    def _attempt_blocked_by_task_batch_control_connection(
        self, connection: sqlite3.Connection, attempt_id: str
    ) -> bool:
        current = connection.execute(
            """SELECT batch_item.batch_id, batch_item.ordinal, batch.status
            FROM agent_v2_task_batch_items AS batch_item
            JOIN agent_v2_task_batches AS batch
              ON batch.project_id = batch_item.project_id AND batch.batch_id = batch_item.batch_id
            WHERE batch_item.project_id = ? AND batch_item.attempt_id = ? LIMIT 1""",
            (self.project_id, str(attempt_id)),
        ).fetchone()
        if current is None:
            return False
        if str(current["status"]) in {"pause_requested", "paused", "canceled", "outcome_unknown"}:
            return True
        batch_id = str(current["batch_id"])
        ordinal = int(current["ordinal"])
        active_peer = connection.execute(
            """SELECT 1 FROM agent_v2_task_batch_items AS peer
            JOIN agent_v2_attempts AS attempt
              ON attempt.project_id = peer.project_id AND attempt.id = peer.attempt_id
            WHERE peer.project_id = ? AND peer.batch_id = ?
              AND peer.attempt_id != ? AND attempt.status = 'running' LIMIT 1""",
            (self.project_id, batch_id, str(attempt_id)),
        ).fetchone()
        if active_peer is not None:
            return True
        earlier = connection.execute(
            """SELECT attempt.status AS attempt_status, turn.status AS turn_status,
                      prior.turn_id
            FROM agent_v2_task_batch_items AS prior
            LEFT JOIN agent_v2_attempts AS attempt
              ON attempt.project_id = prior.project_id AND attempt.id = prior.attempt_id
            LEFT JOIN agent_v2_turns AS turn
              ON turn.project_id = prior.project_id AND turn.id = prior.turn_id
            WHERE prior.project_id = ? AND prior.batch_id = ? AND prior.ordinal < ?""",
            (self.project_id, batch_id, ordinal),
        ).fetchall()
        return any(
            str(row["attempt_status"] or row["turn_status"] or "pending") != "succeeded"
            for row in earlier
        )

    def validate_task_batch_binding(
        self,
        session_id: str,
        *,
        task_id: str,
        batch_id: str,
        item_id: str,
    ) -> None:
        """Fail invalid task/session associations before message preparation side effects."""

        normalized = tuple(str(value or "").strip() for value in (task_id, batch_id, item_id))
        if not all(normalized):
            raise ValueError("task_id, batch_id and item_id must be provided together")
        with self._lock, self._connect() as connection:
            batch_item = connection.execute(
                """SELECT batch_item.batch_item_id, batch_item.turn_id, batch_item.attempt_id,
                          batch.status AS batch_status
                FROM agent_v2_task_batch_items AS batch_item
                JOIN agent_v2_task_batches AS batch
                  ON batch.project_id = batch_item.project_id AND batch.batch_id = batch_item.batch_id
                WHERE batch_item.project_id = ? AND batch_item.task_id = ?
                  AND batch_item.batch_id = ? AND batch_item.item_id = ?""",
                (self.project_id, *normalized),
            ).fetchone()
            if batch_item is None:
                raise KeyError("agent task batch item not found")
            linked_session = connection.execute(
                """SELECT 1 FROM agent_v2_task_sessions
                WHERE project_id = ? AND task_id = ? AND session_id = ?
                  AND (item_id IS NULL OR item_id = ?)
                LIMIT 1""",
                (self.project_id, normalized[0], str(session_id), normalized[2]),
            ).fetchone()
            if linked_session is None:
                raise AgentConflict("session must be linked to the task before binding a turn")
            if str(batch_item["batch_status"]) in {
                "pause_requested", "paused", "canceled", "outcome_unknown",
            }:
                raise AgentConflict("task batch is not accepting new turns")
            if batch_item["turn_id"] is not None or batch_item["attempt_id"] is not None:
                raise AgentConflict("task batch item already has a turn")

    @staticmethod
    def _normalize_task_request(
        *, request_id: str, title: str, items: Sequence[Mapping[str, Any]]
    ) -> tuple[str, str, list[dict[str, str]], str]:
        normalized_request_id = str(request_id or "").strip()
        normalized_title = str(title or "").strip()
        if not normalized_request_id or len(normalized_request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        if not normalized_title or len(normalized_title) > 160:
            raise ValueError("task title must contain 1 to 160 characters")
        if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
            raise ValueError("task items must be a list")
        if not 1 <= len(items) <= MAX_AGENT_TASK_ITEMS:
            raise ValueError(f"task must contain 1 to {MAX_AGENT_TASK_ITEMS} items")
        normalized_items: list[dict[str, str]] = []
        targets: set[tuple[str, str]] = set()
        for raw in items:
            if not isinstance(raw, Mapping):
                raise ValueError("each task item must be an object")
            target_kind = str(raw.get("target_kind") or "").strip()
            target_id = str(raw.get("target_id") or "").strip()
            base_version = str(raw.get("base_version") or "").strip()
            label = str(raw.get("label") or "").strip()
            if target_kind not in {"chapter", "document"}:
                raise ValueError("unsupported task target kind")
            if not target_id or len(target_id) > 128:
                raise ValueError("target_id must contain 1 to 128 characters")
            if not base_version or len(base_version) > 128:
                raise ValueError("base_version must contain 1 to 128 characters")
            if len(label) > 160:
                raise ValueError("task item label exceeds 160 characters")
            identity = (target_kind, target_id)
            if identity in targets:
                raise ValueError("a task cannot contain the same target more than once")
            targets.add(identity)
            normalized_items.append(
                {
                    "target_kind": target_kind,
                    "target_id": target_id,
                    "base_version": base_version,
                    "label": label,
                }
            )
        payload = {"title": normalized_title, "items": normalized_items}
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > MAX_AGENT_TASK_REQUEST_BYTES:
            raise AgentPayloadTooLarge("task payload exceeds the UTF-8 byte limit")
        request_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        return normalized_request_id, normalized_title, normalized_items, request_hash

    def create_task(
        self,
        *,
        request_id: str,
        title: str,
        items: Sequence[Mapping[str, Any]],
    ) -> tuple[dict[str, Any], bool]:
        """Create a project-scoped task or return its idempotent prior result."""

        normalized_request_id, normalized_title, normalized_items, request_hash = (
            self._normalize_task_request(request_id=request_id, title=title, items=items)
        )
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT task_id, request_hash FROM agent_v2_tasks "
                "WHERE project_id = ? AND request_id = ?",
                (self.project_id, normalized_request_id),
            ).fetchone()
            if existing is not None:
                if str(existing["request_hash"]) != request_hash:
                    raise AgentConflict("task request_id was already used with a different payload")
                task = self._task_public(connection, str(existing["task_id"]))
                if task is None:
                    raise AgentConflict("idempotent task record is incomplete")
                return task, False

            task_id = self._id("agent_task")
            connection.execute(
                """INSERT INTO agent_v2_tasks(
                    task_id, project_id, request_id, request_hash, title, status,
                    control_version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'planned', 1, ?, ?)""",
                (
                    task_id,
                    self.project_id,
                    normalized_request_id,
                    request_hash,
                    normalized_title,
                    now,
                    now,
                ),
            )
            for ordinal, item in enumerate(normalized_items):
                connection.execute(
                    """INSERT INTO agent_v2_task_items(
                        item_id, project_id, task_id, target_kind, target_id,
                        base_version, label, ordinal, status, version, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 1, ?, ?)""",
                    (
                        self._id("agent_task_item"),
                        self.project_id,
                        task_id,
                        item["target_kind"],
                        item["target_id"],
                        item["base_version"],
                        item["label"],
                        ordinal,
                        now,
                        now,
                    ),
                )
            task = self._task_public(connection, task_id)
            if task is None:
                raise AgentConflict("task creation did not produce a readable record")
            return task, True

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            return self._task_public(connection, str(task_id))

    def get_task_item(self, task_id: str, item_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM agent_v2_task_items
                WHERE project_id = ? AND task_id = ? AND item_id = ?""",
                (self.project_id, str(task_id), str(item_id)),
            ).fetchone()
        return self._task_item_public(row) if row is not None else None

    def link_task_session(
        self,
        task_id: str,
        *,
        request_id: str,
        session_id: str,
        item_id: str | None = None,
        relation: str = "continuation",
    ) -> tuple[dict[str, Any], bool]:
        """Link an existing same-project session without moving its history or authority."""

        normalized_task_id = str(task_id or "").strip()
        normalized_request_id = str(request_id or "").strip()
        normalized_session_id = str(session_id or "").strip()
        normalized_item_id = str(item_id or "").strip() or None
        normalized_relation = str(relation or "").strip()
        if not normalized_task_id or len(normalized_task_id) > 160:
            raise ValueError("task_id must contain 1 to 160 characters")
        if not normalized_request_id or len(normalized_request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        if not normalized_session_id or len(normalized_session_id) > 160:
            raise ValueError("session_id must contain 1 to 160 characters")
        if normalized_item_id is not None and len(normalized_item_id) > 160:
            raise ValueError("item_id exceeds 160 characters")
        if normalized_relation not in {"continuation", "item_work", "review"}:
            raise ValueError("unsupported task session relation")

        request_payload = {
            "task_id": normalized_task_id,
            "item_id": normalized_item_id,
            "session_id": normalized_session_id,
            "relation": normalized_relation,
        }
        request_hash = hashlib.sha256(
            json.dumps(request_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            .encode("utf-8")
        ).hexdigest()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            prior = connection.execute(
                """SELECT link_id, request_hash FROM agent_v2_task_sessions
                WHERE project_id = ? AND request_id = ?""",
                (self.project_id, normalized_request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise AgentConflict(
                        "task session request_id was already used with a different payload"
                    )
                existing = connection.execute(
                    """SELECT * FROM agent_v2_task_sessions
                    WHERE project_id = ? AND link_id = ?""",
                    (self.project_id, str(prior["link_id"])),
                ).fetchone()
                if existing is None:
                    raise AgentConflict("idempotent task session link is incomplete")
                return self._task_session_public(existing), False

            task = connection.execute(
                "SELECT 1 FROM agent_v2_tasks WHERE project_id = ? AND task_id = ?",
                (self.project_id, normalized_task_id),
            ).fetchone()
            session = connection.execute(
                "SELECT 1 FROM agent_v2_sessions WHERE project_id = ? AND id = ?",
                (self.project_id, normalized_session_id),
            ).fetchone()
            if task is None or session is None:
                raise KeyError("agent task/session resource not found")
            if normalized_item_id is not None:
                item = connection.execute(
                    """SELECT 1 FROM agent_v2_task_items
                    WHERE project_id = ? AND task_id = ? AND item_id = ?""",
                    (self.project_id, normalized_task_id, normalized_item_id),
                ).fetchone()
                if item is None:
                    raise KeyError("agent task/session resource not found")

            if normalized_item_id is None:
                duplicate = connection.execute(
                    """SELECT link_id FROM agent_v2_task_sessions
                    WHERE project_id = ? AND task_id = ? AND session_id = ? AND item_id IS NULL""",
                    (self.project_id, normalized_task_id, normalized_session_id),
                ).fetchone()
            else:
                duplicate = connection.execute(
                    """SELECT link_id FROM agent_v2_task_sessions
                    WHERE project_id = ? AND task_id = ? AND session_id = ? AND item_id = ?""",
                    (self.project_id, normalized_task_id, normalized_session_id, normalized_item_id),
                ).fetchone()
            if duplicate is not None:
                raise AgentConflict("task session is already linked")

            link_id = self._id("agent_task_session")
            created_at = _now()
            connection.execute(
                """INSERT INTO agent_v2_task_sessions(
                    link_id, project_id, task_id, item_id, session_id, relation,
                    request_id, request_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    link_id,
                    self.project_id,
                    normalized_task_id,
                    normalized_item_id,
                    normalized_session_id,
                    normalized_relation,
                    normalized_request_id,
                    request_hash,
                    created_at,
                ),
            )
            created = connection.execute(
                "SELECT * FROM agent_v2_task_sessions WHERE project_id = ? AND link_id = ?",
                (self.project_id, link_id),
            ).fetchone()
            if created is None:
                raise AgentConflict("task session link was not persisted")
            return self._task_session_public(created), True

    def list_tasks(self, *, limit: int = 50) -> list[dict[str, Any]]:
        bounded_limit = max(1, min(int(limit), 100))
        with self._lock, self._connect() as connection:
            task_ids = connection.execute(
                """SELECT task_id FROM agent_v2_tasks
                WHERE project_id = ? ORDER BY updated_at DESC, task_id DESC LIMIT ?""",
                (self.project_id, bounded_limit),
            ).fetchall()
            return [
                task
                for row in task_ids
                if (task := self._task_public(connection, str(row["task_id"]))) is not None
            ]

    def revise_task_summary(
        self,
        task_id: str,
        summary_id: str,
        *,
        request_id: str,
        expected_version: int,
        content_text: str,
    ) -> tuple[dict[str, Any], bool]:
        task_id = str(task_id or "").strip()
        summary_id = str(summary_id or "").strip()
        request_id = str(request_id or "").strip()
        content = self._normalize_task_summary_text(content_text)
        if not request_id or len(request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        payload = {
            "operation": "revise_task_summary",
            "task_id": task_id,
            "summary_id": summary_id,
            "expected_version": int(expected_version),
            "content_text": content,
        }
        request_hash = self._task_request_hash(payload)
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            prior = connection.execute(
                "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND request_id = ?",
                (self.project_id, request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise AgentConflict("summary request_id was already used with a different payload")
                self._mark_task_sources_stale_connection(connection, task_id)
                current = connection.execute(
                    "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND summary_id = ?",
                    (self.project_id, str(prior["summary_id"])),
                ).fetchone()
                if current is None:
                    raise AgentConflict("idempotent task summary is incomplete")
                return self._task_summary_public(current), False

            self._require_task_connection(connection, self.project_id, task_id)
            self._mark_task_sources_stale_connection(connection, task_id)
            current = connection.execute(
                """SELECT * FROM agent_v2_task_summaries
                WHERE project_id = ? AND task_id = ? AND summary_id = ?""",
                (self.project_id, task_id, summary_id),
            ).fetchone()
            if current is None:
                raise KeyError("task summary not found")
            if str(current["status"]) == "stale":
                connection.commit()
                raise AgentConflict("task summary source is stale")
            if int(current["version"]) != int(expected_version):
                raise AgentConflict("task summary version precondition failed")
            if str(current["status"]) != "pending_review":
                raise AgentConflict("only a pending task summary can be edited")
            next_revision = int(
                connection.execute(
                    "SELECT COALESCE(MAX(revision), 0) + 1 FROM agent_v2_task_summaries "
                    "WHERE project_id = ? AND task_id = ?",
                    (self.project_id, task_id),
                ).fetchone()[0]
            )
            now = _now()
            connection.execute(
                """UPDATE agent_v2_task_summaries SET status = 'superseded',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND summary_id = ? AND version = ?""",
                (now, self.project_id, summary_id, expected_version),
            )
            next_id = self._id("agent_task_summary")
            connection.execute(
                """INSERT INTO agent_v2_task_summaries(
                    summary_id, project_id, task_id, item_id, revision, status, content_text,
                    source_turn_id, source_artifact_id, source_version, request_id, request_hash,
                    stale_reason, version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'pending_review', ?, ?, ?, ?, ?, ?, '', 1, ?, ?)""",
                (
                    next_id,
                    self.project_id,
                    task_id,
                    current["item_id"],
                    next_revision,
                    content,
                    current["source_turn_id"],
                    current["source_artifact_id"],
                    current["source_version"],
                    request_id,
                    request_hash,
                    now,
                    now,
                ),
            )
            revised = connection.execute(
                "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND summary_id = ?",
                (self.project_id, next_id),
            ).fetchone()
            if revised is None:
                raise AgentConflict("task summary revision was not persisted")
            return self._task_summary_public(revised), True

    def accept_task_summary(
        self,
        task_id: str,
        summary_id: str,
        *,
        request_id: str,
        expected_version: int,
    ) -> tuple[dict[str, Any], dict[str, Any], bool]:
        task_id = str(task_id or "").strip()
        summary_id = str(summary_id or "").strip()
        request_id = str(request_id or "").strip()
        if not request_id or len(request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        payload = {
            "operation": "accept_task_summary",
            "task_id": task_id,
            "summary_id": summary_id,
            "expected_version": int(expected_version),
        }
        request_hash = self._task_request_hash(payload)
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            prior = connection.execute(
                "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND request_id = ?",
                (self.project_id, request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise AgentConflict("decision request_id was already used with a different payload")
                self._mark_task_sources_stale_connection(connection, task_id)
                decision = connection.execute(
                    "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND decision_id = ?",
                    (self.project_id, str(prior["decision_id"])),
                ).fetchone()
                summary = connection.execute(
                    "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND summary_id = ?",
                    (self.project_id, str(prior["source_summary_id"] or "")),
                ).fetchone()
                if decision is None or summary is None:
                    raise AgentConflict("idempotent summary acceptance is incomplete")
                return self._task_summary_public(summary), self._task_decision_public(decision), False

            self._require_task_connection(connection, self.project_id, task_id)
            self._mark_task_sources_stale_connection(connection, task_id)
            summary = connection.execute(
                """SELECT * FROM agent_v2_task_summaries
                WHERE project_id = ? AND task_id = ? AND summary_id = ?""",
                (self.project_id, task_id, summary_id),
            ).fetchone()
            if summary is None:
                raise KeyError("task summary not found")
            if str(summary["status"]) == "stale":
                connection.commit()
                raise AgentConflict("task summary source is stale")
            if int(summary["version"]) != int(expected_version):
                raise AgentConflict("task summary version precondition failed")
            if str(summary["status"]) != "pending_review":
                raise AgentConflict("only a pending task summary can be accepted")

            now = _now()
            scope_item = summary["item_id"]
            connection.execute(
                """UPDATE agent_v2_task_summaries SET status = 'superseded',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND status = 'accepted'
                  AND ((item_id IS NULL AND ? IS NULL) OR item_id = ?)""",
                (now, self.project_id, task_id, scope_item, scope_item),
            )
            connection.execute(
                """UPDATE agent_v2_task_decisions SET status = 'superseded',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND status = 'accepted'
                  AND ((item_id IS NULL AND ? IS NULL) OR item_id = ?)""",
                (now, self.project_id, task_id, scope_item, scope_item),
            )
            updated = connection.execute(
                """UPDATE agent_v2_task_summaries SET status = 'accepted',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND summary_id = ?
                  AND version = ? AND status = 'pending_review'""",
                (now, self.project_id, task_id, summary_id, expected_version),
            )
            if int(updated.rowcount or 0) != 1:
                raise AgentConflict("task summary version precondition failed")
            revision = int(
                connection.execute(
                    "SELECT COALESCE(MAX(revision), 0) + 1 FROM agent_v2_task_decisions "
                    "WHERE project_id = ? AND task_id = ?",
                    (self.project_id, task_id),
                ).fetchone()[0]
            )
            decision_id = self._id("agent_task_decision")
            connection.execute(
                """INSERT INTO agent_v2_task_decisions(
                    decision_id, project_id, task_id, item_id, revision, status, content_text,
                    source_turn_id, source_artifact_id, source_version, source_summary_id,
                    accepted_at, request_id, request_hash, accept_request_id, accept_request_hash,
                    stale_reason, version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'accepted', ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, '', 1, ?, ?)""",
                (
                    decision_id,
                    self.project_id,
                    task_id,
                    scope_item,
                    revision,
                    summary["content_text"],
                    summary["source_turn_id"],
                    summary["source_artifact_id"],
                    summary["source_version"],
                    summary_id,
                    now,
                    request_id,
                    request_hash,
                    now,
                    now,
                ),
            )
            updated_summary = connection.execute(
                "SELECT * FROM agent_v2_task_summaries WHERE project_id = ? AND summary_id = ?",
                (self.project_id, summary_id),
            ).fetchone()
            decision = connection.execute(
                "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND decision_id = ?",
                (self.project_id, decision_id),
            ).fetchone()
            if updated_summary is None or decision is None:
                raise AgentConflict("accepted task summary or decision was not persisted")
            return self._task_summary_public(updated_summary), self._task_decision_public(decision), True

    def revise_task_decision(
        self,
        task_id: str,
        decision_id: str,
        *,
        request_id: str,
        expected_version: int,
        content_text: str,
    ) -> tuple[dict[str, Any], bool]:
        task_id = str(task_id or "").strip()
        decision_id = str(decision_id or "").strip()
        request_id = str(request_id or "").strip()
        content = self._normalize_task_summary_text(content_text)
        if not request_id or len(request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        payload = {
            "operation": "revise_task_decision",
            "task_id": task_id,
            "decision_id": decision_id,
            "expected_version": int(expected_version),
            "content_text": content,
        }
        request_hash = self._task_request_hash(payload)
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            prior = connection.execute(
                "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND request_id = ?",
                (self.project_id, request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise AgentConflict("decision request_id was already used with a different payload")
                self._mark_task_sources_stale_connection(connection, task_id)
                current = connection.execute(
                    "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND decision_id = ?",
                    (self.project_id, str(prior["decision_id"])),
                ).fetchone()
                if current is None:
                    raise AgentConflict("idempotent task decision is incomplete")
                return self._task_decision_public(current), False

            self._require_task_connection(connection, self.project_id, task_id)
            self._mark_task_sources_stale_connection(connection, task_id)
            current = connection.execute(
                """SELECT * FROM agent_v2_task_decisions
                WHERE project_id = ? AND task_id = ? AND decision_id = ?""",
                (self.project_id, task_id, decision_id),
            ).fetchone()
            if current is None:
                raise KeyError("task decision not found")
            if str(current["status"]) == "stale":
                connection.commit()
                raise AgentConflict("task decision source is stale")
            if int(current["version"]) != int(expected_version):
                raise AgentConflict("task decision version precondition failed")
            if str(current["status"]) not in {"proposed", "accepted"}:
                raise AgentConflict("only an active task decision can be edited")
            revision = int(
                connection.execute(
                    "SELECT COALESCE(MAX(revision), 0) + 1 FROM agent_v2_task_decisions "
                    "WHERE project_id = ? AND task_id = ?",
                    (self.project_id, task_id),
                ).fetchone()[0]
            )
            now = _now()
            connection.execute(
                """UPDATE agent_v2_task_decisions SET status = 'superseded',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND decision_id = ? AND version = ?""",
                (now, self.project_id, decision_id, expected_version),
            )
            next_id = self._id("agent_task_decision")
            connection.execute(
                """INSERT INTO agent_v2_task_decisions(
                    decision_id, project_id, task_id, item_id, revision, status, content_text,
                    source_turn_id, source_artifact_id, source_version, source_summary_id,
                    accepted_at, request_id, request_hash, accept_request_id, accept_request_hash,
                    stale_reason, version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'proposed', ?, ?, ?, ?, ?, NULL, ?, ?, NULL, NULL, '', 1, ?, ?)""",
                (
                    next_id,
                    self.project_id,
                    task_id,
                    current["item_id"],
                    revision,
                    content,
                    current["source_turn_id"],
                    current["source_artifact_id"],
                    current["source_version"],
                    current["source_summary_id"],
                    request_id,
                    request_hash,
                    now,
                    now,
                ),
            )
            revised = connection.execute(
                "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND decision_id = ?",
                (self.project_id, next_id),
            ).fetchone()
            if revised is None:
                raise AgentConflict("task decision revision was not persisted")
            return self._task_decision_public(revised), True

    def accept_task_decision(
        self,
        task_id: str,
        decision_id: str,
        *,
        request_id: str,
        expected_version: int,
    ) -> tuple[dict[str, Any], bool]:
        task_id = str(task_id or "").strip()
        decision_id = str(decision_id or "").strip()
        request_id = str(request_id or "").strip()
        if not request_id or len(request_id) > 160:
            raise ValueError("request_id must contain 1 to 160 characters")
        payload = {
            "operation": "accept_task_decision",
            "task_id": task_id,
            "decision_id": decision_id,
            "expected_version": int(expected_version),
        }
        request_hash = self._task_request_hash(payload)
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            prior = connection.execute(
                """SELECT * FROM agent_v2_task_decisions
                WHERE project_id = ? AND accept_request_id = ?""",
                (self.project_id, request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["accept_request_hash"]) != request_hash:
                    raise AgentConflict("decision acceptance request_id was already used with a different payload")
                self._mark_task_sources_stale_connection(connection, task_id)
                current = connection.execute(
                    "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND decision_id = ?",
                    (self.project_id, str(prior["decision_id"])),
                ).fetchone()
                if current is None:
                    raise AgentConflict("idempotent task decision acceptance is incomplete")
                return self._task_decision_public(current), False

            self._require_task_connection(connection, self.project_id, task_id)
            self._mark_task_sources_stale_connection(connection, task_id)
            current = connection.execute(
                """SELECT * FROM agent_v2_task_decisions
                WHERE project_id = ? AND task_id = ? AND decision_id = ?""",
                (self.project_id, task_id, decision_id),
            ).fetchone()
            if current is None:
                raise KeyError("task decision not found")
            if str(current["status"]) == "stale":
                connection.commit()
                raise AgentConflict("task decision source is stale")
            if int(current["version"]) != int(expected_version):
                raise AgentConflict("task decision version precondition failed")
            if str(current["status"]) != "proposed":
                raise AgentConflict("only a proposed task decision can be accepted")
            now = _now()
            connection.execute(
                """UPDATE agent_v2_task_decisions SET status = 'superseded',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND status = 'accepted'
                  AND decision_id != ?
                  AND ((item_id IS NULL AND ? IS NULL) OR item_id = ?)""",
                (now, self.project_id, task_id, decision_id, current["item_id"], current["item_id"]),
            )
            updated = connection.execute(
                """UPDATE agent_v2_task_decisions SET status = 'accepted', accepted_at = ?,
                    accept_request_id = ?, accept_request_hash = ?, stale_reason = '',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND task_id = ? AND decision_id = ?
                  AND version = ? AND status = 'proposed'""",
                (now, request_id, request_hash, now, self.project_id, task_id, decision_id, expected_version),
            )
            if int(updated.rowcount or 0) != 1:
                raise AgentConflict("task decision version precondition failed")
            accepted = connection.execute(
                "SELECT * FROM agent_v2_task_decisions WHERE project_id = ? AND decision_id = ?",
                (self.project_id, decision_id),
            ).fetchone()
            if accepted is None:
                raise AgentConflict("accepted task decision was not persisted")
            return self._task_decision_public(accepted), True

    def _session_row(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        item = dict(row)
        item["context"] = _json(item.pop("context_json", "{}"), {})
        item["message_history"] = _json(item.pop("message_history_json", "[]"), [])
        item["usage"] = _json(item.pop("usage_json", "{}"), {})
        item["archived"] = bool(item.get("archived", 0))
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

    def _continue_recovery_candidate_connection(
        self,
        connection: sqlite3.Connection,
        *,
        artifact_id: str,
        session_id: str,
        request_id: str,
        turn_id: str,
        created_at: str,
    ) -> dict[str, Any]:
        row = connection.execute(
            "SELECT * FROM agent_v2_artifacts WHERE project_id = ? AND artifact_id = ?",
            (self.project_id, artifact_id),
        ).fetchone()
        if row is None or str(row["session_id"]) != session_id:
            raise KeyError("recovery candidate not found")
        current = self._artifact_dict(row)
        if not bool(current.get("incomplete")):
            raise AgentConflict("artifact is not an incomplete recovery candidate")
        manifest = current.get("source_manifest")
        manifest = dict(manifest) if isinstance(manifest, Mapping) else {}
        recovery = manifest.get("recovery")
        recovery = dict(recovery) if isinstance(recovery, Mapping) else {}
        resolution = str(recovery.get("resolution_state") or "open")
        if resolution != "open":
            raise AgentConflict("recovery candidate is no longer open")
        recovery.update(
            {
                "resolution_state": "continued",
                "continued_request_id": request_id,
                "continued_turn_id": turn_id,
            }
        )
        manifest["recovery"] = recovery
        cursor = connection.execute(
            "UPDATE agent_v2_artifacts SET source_manifest_json = ?, artifact_version = artifact_version + 1, "
            "updated_at = ? WHERE project_id = ? AND artifact_id = ? AND artifact_version = ? AND incomplete = 1",
            (
                json.dumps(manifest, ensure_ascii=False, separators=(",", ":")),
                created_at,
                self.project_id,
                artifact_id,
                int(current["artifact_version"]),
            ),
        )
        if cursor.rowcount != 1:
            raise AgentConflict("recovery candidate changed while it was being continued")
        event = self._append_event_connection(
            connection,
            session_id,
            turn_id=str(current["turn_id"]),
            run_id="",
            attempt_id=str(current["attempt_id"]),
            event_type="recovery_candidate_continued",
            status="continued",
            payload={
                "artifact_id": artifact_id,
                "artifact_version": int(current["artifact_version"]) + 1,
                "continued_turn_id": turn_id,
                "content_sha256": str(current["content_sha256"]),
            },
            created_at=created_at,
        )
        return self._event_row(event)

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
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_v2_sessions
                (id, project_id, agent_id, chapter_id, context_json, title, authorization_mode, message_history_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, '[]', ?, ?)
                """,
                (
                    session_id,
                    self.project_id,
                    agent_id,
                    str(chapter_id).strip() if chapter_id else None,
                    json.dumps(dict(context or {}), ensure_ascii=False),
                    str(title or "").strip()[:160],
                    normalize_authorization_mode(authorization_mode),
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
            f"SELECT session_id, status FROM agent_v2_turns"
            f" WHERE project_id = ? AND session_id IN ({placeholders})"
            f" ORDER BY session_id, created_at, rowid",
            (self.project_id, *session_ids),
        ).fetchall()
        newest: dict[str, str] = {}
        for row in rows:
            newest[str(row["session_id"])] = str(row["status"])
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
                    for table in ("agent_v2_task_decisions", "agent_v2_task_summaries"):
                        connection.execute(
                            f"DELETE FROM {table} WHERE project_id = ? AND ({source_filter})",
                            (self.project_id, *source_params),
                        )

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
        bundle_json = json.dumps(dict(bundle), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        dependencies_json = json.dumps(
            dict(dependencies), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        if len(bundle_json.encode("utf-8")) + len(dependencies_json.encode("utf-8")) > 256 * 1024:
            raise AgentPayloadTooLarge("prepared context exceeds 256 KiB")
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
        return {
            "project_id": str(row["project_id"]),
            "session_id": str(row["session_id"]),
            "preparation_id": str(row["preparation_id"]),
            "fingerprint": str(row["fingerprint"]),
            "input_fingerprint": str(row["input_fingerprint"]),
            "source_generation": str(row["source_generation"] or "") or None,
            "memory_revision": int(row["memory_revision"] or 0),
            "bundle": _json(row["bundle_json"], {}),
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

    @staticmethod
    def _normalize_transcript_entry(entry: Mapping[str, Any]) -> dict[str, Any]:
        entry_id = str(entry.get("entry_id") or "").strip()
        if not entry_id or len(entry_id) > 256:
            raise ValueError("transcript entry_id must contain 1 to 256 characters")
        message = entry.get("message")
        if not isinstance(message, Mapping):
            raise ValueError("transcript message must be an object")
        message_value = dict(message)
        payload_json = json.dumps(message_value, ensure_ascii=False, separators=(",", ":"))
        payload = payload_json.encode("utf-8")
        visibility = entry.get("visibility", "model_history")
        visibility_json = json.dumps(visibility, ensure_ascii=False, separators=(",", ":"))
        role = str(message_value.get("role") or message_value.get("kind") or "")
        return {
            "entry_id": entry_id,
            "source_locator": str(entry.get("source_locator") or ""),
            "turn_id": str(entry.get("turn_id") or "") or None,
            "attempt_id": str(entry.get("attempt_id") or "") or None,
            "role": role,
            "tool_call_id": str(
                entry.get("tool_call_id") or message_value.get("tool_call_id") or ""
            ) or None,
            "operation_id": str(entry.get("operation_id") or "") or None,
            "visibility_json": visibility_json,
            "payload_json": payload_json if len(payload) <= TRANSCRIPT_INLINE_BYTES else "",
            "payload": payload,
            "payload_bytes": len(payload),
            "payload_sha256": hashlib.sha256(payload).hexdigest(),
            "chunk_count": (
                0 if len(payload) <= TRANSCRIPT_INLINE_BYTES
                else (len(payload) + TRANSCRIPT_CHUNK_BYTES - 1) // TRANSCRIPT_CHUNK_BYTES
            ),
        }

    @staticmethod
    def _transcript_history_overlap(base_history: Sequence[Any], result_history: Sequence[Any]) -> int:
        """Return the longest base suffix matching the result prefix in linear time."""
        pattern = [
            json.dumps(item, ensure_ascii=False, separators=(",", ":"))
            for item in result_history
        ]
        if not pattern:
            return 0
        prefix = [0] * len(pattern)
        matched = 0
        for index in range(1, len(pattern)):
            while matched and pattern[index] != pattern[matched]:
                matched = prefix[matched - 1]
            if pattern[index] == pattern[matched]:
                matched += 1
                prefix[index] = matched
        matched = 0
        base = (
            json.dumps(item, ensure_ascii=False, separators=(",", ":"))
            for item in base_history
        )
        for index, value in enumerate(base):
            while matched and value != pattern[matched]:
                matched = prefix[matched - 1]
            if value == pattern[matched]:
                matched += 1
                if matched == len(pattern):
                    if index == len(base_history) - 1:
                        return matched
                    matched = prefix[matched - 1]
        return matched

    def _attempt_transcript_delta_connection(
        self,
        connection: sqlite3.Connection,
        attempt: sqlite3.Row,
        result_history: Sequence[Any],
    ) -> list[dict[str, Any]]:
        """Build new transcript entries, excluding an author entry archived at enqueue."""
        attempt_id = str(attempt["id"])
        turn_id = str(attempt["turn_id"])
        session_id = str(attempt["session_id"])
        base_history = _json(attempt["base_history_json"], [])
        if not isinstance(base_history, list):
            base_history = []
        overlap = self._transcript_history_overlap(base_history, result_history)

        turn = connection.execute(
            "SELECT prompt FROM agent_v2_turns WHERE id = ? AND project_id = ?",
            (turn_id, self.project_id),
        ).fetchone()
        author_prompt = str(turn["prompt"] or "") if turn is not None else ""
        author_entry_pending = bool(author_prompt) and connection.execute(
            """SELECT 1 FROM agent_v2_transcript_entries
            WHERE project_id = ? AND session_id = ? AND entry_id = ?""",
            (self.project_id, session_id, f"turn:{turn_id}:author"),
        ).fetchone() is not None

        entries: list[dict[str, Any]] = []
        for index in range(overlap, len(result_history)):
            message = result_history[index]
            if not isinstance(message, Mapping):
                message = {"unclassified_raw_value": message}
            if (
                author_entry_pending
                and str(message.get("role") or "") == "user"
                and message.get("content") == author_prompt
            ):
                # The same author input was committed with the durable turn.
                # Runtime UserMessage adds a timestamp, so compare role/content only.
                author_entry_pending = False
                continue
            payload = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            payload_sha256 = hashlib.sha256(payload).hexdigest()
            role = str(message.get("role") or "")
            tool_call_id = str(message.get("tool_call_id") or "")
            call_blocks = message.get("content")
            call_ids = [
                str(block.get("id") or block.get("tool_call_id") or "")
                for block in call_blocks
                if isinstance(block, Mapping)
                and str(block.get("type") or "") in {"toolCall", "tool_call"}
                and str(block.get("id") or block.get("tool_call_id") or "")
            ] if isinstance(call_blocks, list) else []
            runtime_batch_signature = (
                hashlib.sha256("\0".join(call_ids).encode("utf-8")).hexdigest()[:20]
                if role == "assistant" and call_ids
                else ""
            )
            runtime_assistant_entry_id = (
                f"attempt:{attempt_id}:tool-batch:{runtime_batch_signature}:assistant"
                if runtime_batch_signature
                else ""
            )
            runtime_assistant_entry = (
                connection.execute(
                    """SELECT 1 FROM agent_v2_transcript_entries
                    WHERE project_id = ? AND session_id = ? AND entry_id = ?""",
                    (self.project_id, session_id, runtime_assistant_entry_id),
                ).fetchone()
                if runtime_assistant_entry_id
                else None
            )
            if runtime_assistant_entry is not None:
                # The complete assistant call and its result batch were already
                # committed under the active lease before the next dispatch.
                # Final history adds host provenance, so retain the earlier raw
                # model message instead of inserting a second copy.
                continue
            runtime_tool_entry_id = (
                f"attempt:{attempt_id}:tool-result:{tool_call_id}:{payload_sha256[:16]}"
                if role in {"tool", "toolResult"} and tool_call_id
                else ""
            )
            runtime_tool_entry = (
                connection.execute(
                    """SELECT 1 FROM agent_v2_transcript_entries
                    WHERE project_id = ? AND session_id = ? AND entry_id = ?""",
                    (self.project_id, session_id, runtime_tool_entry_id),
                ).fetchone()
                if runtime_tool_entry_id
                else None
            )
            entries.append(
                {
                    "entry_id": (
                        runtime_tool_entry_id
                        if runtime_tool_entry is not None
                        else f"attempt:{attempt_id}:message:{index}:{payload_sha256[:16]}"
                    ),
                    "source_locator": (
                        f"agent_v2_attempts.runtime_tool_results[{tool_call_id}]"
                        if runtime_tool_entry is not None
                        else f"agent_v2_attempts.result_history_json[{index}]"
                    ),
                    "turn_id": turn_id,
                    "attempt_id": attempt_id,
                    "message": dict(message),
                    "tool_call_id": tool_call_id or None,
                    "visibility": "model_history",
                }
            )
        return entries

    def _append_transcript_entries_connection(
        self,
        connection: sqlite3.Connection,
        session_id: str,
        entries: Sequence[Mapping[str, Any]],
        *,
        created_at: str,
    ) -> dict[str, Any]:
        normalized_by_id: dict[str, dict[str, Any]] = {}
        for entry in entries:
            item = self._normalize_transcript_entry(entry)
            previous = normalized_by_id.get(item["entry_id"])
            if previous is not None:
                if any(
                    previous[key] != item[key]
                    for key in (
                        "source_locator", "turn_id", "attempt_id", "role", "tool_call_id",
                        "operation_id", "visibility_json", "payload_sha256",
                    )
                ):
                    raise AgentConflict("原始记录 ID 已被不同内容使用")
                continue
            normalized_by_id[item["entry_id"]] = item
        session = connection.execute(
            """SELECT transcript_head_revision, transcript_committed_sequence,
                      transcript_head_sha256
            FROM agent_v2_sessions WHERE id = ? AND project_id = ?""",
            (session_id, self.project_id),
        ).fetchone()
        if session is None:
            raise KeyError("agent session not found")
        revision = int(session["transcript_head_revision"] or 0)
        sequence = int(session["transcript_committed_sequence"] or 0)
        head_sha256 = str(session["transcript_head_sha256"] or "")
        appended_count = 0
        chunked_entry_count = 0
        for item in normalized_by_id.values():
            existing = connection.execute(
                """SELECT source_locator, turn_id, attempt_id, role, tool_call_id,
                          operation_id, visibility_json, payload_sha256
                FROM agent_v2_transcript_entries
                WHERE project_id = ? AND session_id = ? AND entry_id = ?""",
                (self.project_id, session_id, item["entry_id"]),
            ).fetchone()
            if existing is not None:
                same = all(
                    existing[key] == item[key]
                    for key in (
                        "source_locator", "turn_id", "attempt_id", "role", "tool_call_id",
                        "operation_id", "visibility_json", "payload_sha256",
                    )
                )
                if not same:
                    raise AgentConflict("原始记录 ID 已被不同内容使用")
                continue
            sequence += 1
            connection.execute(
                """INSERT INTO agent_v2_transcript_entries
                (project_id, session_id, entry_id, sequence, source_locator, turn_id, attempt_id,
                 role, tool_call_id, operation_id, visibility_json, payload_json,
                 payload_bytes, payload_sha256, chunk_count, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.project_id, session_id, item["entry_id"], sequence,
                    item["source_locator"], item["turn_id"], item["attempt_id"], item["role"],
                    item["tool_call_id"], item["operation_id"], item["visibility_json"],
                    item["payload_json"], item["payload_bytes"], item["payload_sha256"],
                    item["chunk_count"], created_at,
                ),
            )
            if item["chunk_count"]:
                chunked_entry_count += 1
                for chunk_index in range(item["chunk_count"]):
                    start = chunk_index * TRANSCRIPT_CHUNK_BYTES
                    chunk = item["payload"][start : start + TRANSCRIPT_CHUNK_BYTES]
                    connection.execute(
                        """INSERT INTO agent_v2_transcript_chunks
                        (project_id, session_id, entry_id, chunk_index, payload,
                         payload_bytes, payload_sha256)
                        VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (
                            self.project_id, session_id, item["entry_id"], chunk_index,
                            sqlite3.Binary(chunk), len(chunk), hashlib.sha256(chunk).hexdigest(),
                        ),
                    )
            head_sha256 = hashlib.sha256(
                f"{head_sha256}\n{sequence}\n{item['entry_id']}\n{item['payload_sha256']}".encode("utf-8")
            ).hexdigest()
            appended_count += 1
        if appended_count:
            cursor = connection.execute(
                """UPDATE agent_v2_sessions SET transcript_head_revision = ?,
                    transcript_committed_sequence = ?, transcript_head_sha256 = ?, updated_at = ?
                WHERE id = ? AND project_id = ? AND transcript_head_revision = ?""",
                (revision + 1, sequence, head_sha256, created_at, session_id, self.project_id, revision),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("历史版本已变化")
            revision += 1
        return {
            "appended_count": appended_count,
            "chunked_entry_count": chunked_entry_count,
            "head_revision": revision,
            "committed_sequence": sequence,
            "head_sha256": head_sha256,
        }

    def _ensure_legacy_transcript_connection(
        self, connection: sqlite3.Connection, session_id: str, *, created_at: str
    ) -> None:
        session = connection.execute(
            """SELECT message_history_json, transcript_legacy_migrated
            FROM agent_v2_sessions WHERE id = ? AND project_id = ?""",
            (session_id, self.project_id),
        ).fetchone()
        if session is None:
            raise KeyError("agent session not found")
        if int(session["transcript_legacy_migrated"] or 0):
            return
        raw_json = str(session["message_history_json"] or "[]")
        incomplete = False
        try:
            history = json.loads(raw_json)
        except json.JSONDecodeError:
            history = []
            incomplete = True
        if not isinstance(history, list):
            history = []
            incomplete = True
        entries: list[dict[str, Any]] = []
        for index, value in enumerate(history):
            if isinstance(value, Mapping):
                message = dict(value)
            else:
                message = {"legacy_raw_value": value}
                incomplete = True
            payload = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            payload_hash = hashlib.sha256(payload).hexdigest()
            entries.append({
                "entry_id": f"legacy:{index}:{payload_hash[:20]}",
                "source_locator": f"agent_v2_sessions.message_history_json[{index}]",
                "message": message,
                "visibility": "legacy_session_history",
            })
        if history:
            incomplete = True
        self._append_transcript_entries_connection(
            connection, session_id, entries, created_at=created_at
        )
        connection.execute(
            """UPDATE agent_v2_sessions SET transcript_legacy_migrated = 1,
                transcript_legacy_incomplete = MAX(transcript_legacy_incomplete, ?)
            WHERE id = ? AND project_id = ?""",
            (int(incomplete), session_id, self.project_id),
        )

    def _create_transcript_snapshot_connection(
        self,
        connection: sqlite3.Connection,
        session_id: str,
        *,
        source_turn_id: str,
        source_attempt_id: str,
        created_at: str,
    ) -> str:
        head = connection.execute(
            """SELECT transcript_head_revision, transcript_committed_sequence,
                      transcript_head_sha256
            FROM agent_v2_sessions WHERE id = ? AND project_id = ?""",
            (session_id, self.project_id),
        ).fetchone()
        if head is None:
            raise KeyError("agent session not found")
        snapshot_id = self._id("agent_transcript_snapshot")
        connection.execute(
            """INSERT INTO agent_v2_transcript_snapshots
            (project_id, session_id, snapshot_id, head_revision, committed_sequence,
             head_sha256, source_turn_id, source_attempt_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                self.project_id, session_id, snapshot_id,
                int(head["transcript_head_revision"] or 0),
                int(head["transcript_committed_sequence"] or 0),
                str(head["transcript_head_sha256"] or ""), source_turn_id,
                source_attempt_id, created_at,
            ),
        )
        return snapshot_id

    def migrate_legacy_transcript(self, session_id: str) -> dict[str, Any]:
        """Archive the currently readable legacy session JSON once, without rewriting it."""
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """SELECT message_history_json, transcript_legacy_migrated,
                          transcript_legacy_incomplete
                FROM agent_v2_sessions WHERE id = ? AND project_id = ?""",
                (session_id, self.project_id),
            ).fetchone()
        if row is None:
            raise KeyError("agent session not found")
        if int(row["transcript_legacy_migrated"] or 0):
            head = self.list_transcript_entries(session_id, limit=1, _skip_legacy_migration=True)
            return {
                "migrated_count": 0,
                "legacy_history_incomplete": bool(row["transcript_legacy_incomplete"]),
                "head_revision": head["head_revision"],
                "committed_sequence": head["committed_sequence"],
                "head_sha256": head["head_sha256"],
            }

        raw_json = str(row["message_history_json"] or "[]")
        incomplete = False
        try:
            legacy_history = json.loads(raw_json)
        except json.JSONDecodeError:
            legacy_history = []
            incomplete = True
        if not isinstance(legacy_history, list):
            legacy_history = []
            incomplete = True
        entries: list[dict[str, Any]] = []
        for index, value in enumerate(legacy_history):
            if isinstance(value, Mapping):
                message = dict(value)
            else:
                # Preserve otherwise-unreadable legacy JSON explicitly and mark the
                # source incomplete; never silently drop an element during migration.
                message = {"legacy_raw_value": value}
                incomplete = True
            payload_json = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
            payload_hash = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
            entries.append(
                {
                    "entry_id": f"legacy:{index}:{payload_hash[:20]}",
                    "source_locator": f"agent_v2_sessions.message_history_json[{index}]",
                    "message": message,
                    "visibility": "legacy_session_history",
                }
            )
        # Old histories may already have passed through a fixed count/character
        # clip, which had no provenance marker. A nonempty legacy copy is therefore
        # preserved as evidence but not falsely claimed to be complete.
        if legacy_history:
            incomplete = True
        appended = self.append_transcript_entries(session_id, entries)
        with self._lock, self._connect() as connection:
            connection.execute(
                """UPDATE agent_v2_sessions
                SET transcript_legacy_migrated = 1,
                    transcript_legacy_incomplete = MAX(transcript_legacy_incomplete, ?)
                WHERE id = ? AND project_id = ?""",
                (int(incomplete), session_id, self.project_id),
            )
            state = connection.execute(
                """SELECT transcript_head_revision, transcript_committed_sequence,
                          transcript_head_sha256, transcript_legacy_incomplete
                FROM agent_v2_sessions WHERE id = ? AND project_id = ?""",
                (session_id, self.project_id),
            ).fetchone()
        return {
            "migrated_count": appended["appended_count"],
            "legacy_history_incomplete": bool(state["transcript_legacy_incomplete"]),
            "head_revision": int(state["transcript_head_revision"]),
            "committed_sequence": int(state["transcript_committed_sequence"]),
            "head_sha256": str(state["transcript_head_sha256"] or ""),
        }

    def append_transcript_entries(
        self,
        session_id: str,
        entries: Sequence[Mapping[str, Any]],
        *,
        expected_head_revision: int | None = None,
    ) -> dict[str, Any]:
        """Append immutable, project-scoped source messages under a session-head CAS."""
        normalized_by_id: dict[str, dict[str, Any]] = {}
        for entry in entries:
            item = self._normalize_transcript_entry(entry)
            previous = normalized_by_id.get(item["entry_id"])
            if previous is not None:
                same = all(
                    previous[key] == item[key]
                    for key in (
                        "source_locator", "turn_id", "attempt_id", "role", "tool_call_id", "operation_id",
                        "visibility_json", "payload_sha256",
                    )
                )
                if not same:
                    raise AgentConflict("原始记录 ID 已被不同内容使用")
                continue
            normalized_by_id[item["entry_id"]] = item
        normalized = list(normalized_by_id.values())
        now = _now()
        appended_count = 0
        chunked_entry_count = 0
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            session = connection.execute(
                """SELECT transcript_head_revision, transcript_committed_sequence,
                          transcript_head_sha256
                FROM agent_v2_sessions WHERE id = ? AND project_id = ?""",
                (session_id, self.project_id),
            ).fetchone()
            if session is None:
                raise KeyError("agent session not found")
            revision = int(session["transcript_head_revision"] or 0)
            sequence = int(session["transcript_committed_sequence"] or 0)
            head_sha256 = str(session["transcript_head_sha256"] or "")

            pending: list[dict[str, Any]] = []
            for item in normalized:
                existing = connection.execute(
                    """SELECT source_locator, turn_id, attempt_id, role, tool_call_id, operation_id,
                              visibility_json, payload_sha256
                    FROM agent_v2_transcript_entries
                    WHERE project_id = ? AND session_id = ? AND entry_id = ?""",
                    (self.project_id, session_id, item["entry_id"]),
                ).fetchone()
                if existing is None:
                    pending.append(item)
                    continue
                same = (
                    str(existing["payload_sha256"]) == item["payload_sha256"]
                    and str(existing["source_locator"] or "") == item["source_locator"]
                    and existing["turn_id"] == item["turn_id"]
                    and existing["attempt_id"] == item["attempt_id"]
                    and str(existing["role"] or "") == item["role"]
                    and existing["tool_call_id"] == item["tool_call_id"]
                    and existing["operation_id"] == item["operation_id"]
                    and str(existing["visibility_json"]) == item["visibility_json"]
                )
                if not same:
                    raise AgentConflict("原始记录 ID 已被不同内容使用")

            # Exact retries remain idempotent even if another append advanced the head.
            if not pending:
                return {
                    "appended_count": 0,
                    "chunked_entry_count": 0,
                    "head_revision": revision,
                    "committed_sequence": sequence,
                    "head_sha256": head_sha256,
                }
            if expected_head_revision is not None and revision != int(expected_head_revision):
                raise AgentConflict("历史版本已变化")

            for item in pending:
                sequence += 1
                connection.execute(
                    """INSERT INTO agent_v2_transcript_entries
                    (project_id, session_id, entry_id, sequence, source_locator, turn_id, attempt_id,
                     role, tool_call_id, operation_id, visibility_json, payload_json,
                     payload_bytes, payload_sha256, chunk_count, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        self.project_id,
                        session_id,
                        item["entry_id"],
                        sequence,
                        item["source_locator"],
                        item["turn_id"],
                        item["attempt_id"],
                        item["role"],
                        item["tool_call_id"],
                        item["operation_id"],
                        item["visibility_json"],
                        item["payload_json"],
                        item["payload_bytes"],
                        item["payload_sha256"],
                        item["chunk_count"],
                        now,
                    ),
                )
                if item["chunk_count"]:
                    chunked_entry_count += 1
                    payload = item["payload"]
                    for chunk_index in range(item["chunk_count"]):
                        start = chunk_index * TRANSCRIPT_CHUNK_BYTES
                        chunk = payload[start : start + TRANSCRIPT_CHUNK_BYTES]
                        connection.execute(
                            """INSERT INTO agent_v2_transcript_chunks
                            (project_id, session_id, entry_id, chunk_index, payload,
                             payload_bytes, payload_sha256)
                            VALUES (?, ?, ?, ?, ?, ?, ?)""",
                            (
                                self.project_id,
                                session_id,
                                item["entry_id"],
                                chunk_index,
                                sqlite3.Binary(chunk),
                                len(chunk),
                                hashlib.sha256(chunk).hexdigest(),
                            ),
                        )
                head_sha256 = hashlib.sha256(
                    f"{head_sha256}\n{sequence}\n{item['entry_id']}\n{item['payload_sha256']}".encode("utf-8")
                ).hexdigest()
                appended_count += 1

            next_revision = revision + 1
            cursor = connection.execute(
                """UPDATE agent_v2_sessions
                SET transcript_head_revision = ?, transcript_committed_sequence = ?,
                    transcript_head_sha256 = ?, updated_at = ?
                WHERE id = ? AND project_id = ? AND transcript_head_revision = ?""",
                (
                    next_revision,
                    sequence,
                    head_sha256,
                    now,
                    session_id,
                    self.project_id,
                    revision,
                ),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("历史版本已变化")
        return {
            "appended_count": appended_count,
            "chunked_entry_count": chunked_entry_count,
            "head_revision": next_revision,
            "committed_sequence": sequence,
            "head_sha256": head_sha256,
        }

    def append_runtime_tool_batch(
        self,
        attempt_id: str,
        messages: Sequence[Mapping[str, Any]],
        *,
        worker_id: str,
        lease_token: str,
    ) -> dict[str, Any]:
        """Durably append one raw assistant call and its results under the active lease."""
        if not messages or not isinstance(messages[0], Mapping):
            raise ValueError("runtime tool batch must start with an assistant call")
        assistant_message = dict(messages[0])
        call_blocks = assistant_message.get("content")
        call_ids = [
            str(block.get("id") or block.get("tool_call_id") or "")
            for block in call_blocks
            if isinstance(block, Mapping)
            and str(block.get("type") or "") in {"toolCall", "tool_call"}
            and str(block.get("id") or block.get("tool_call_id") or "")
        ] if isinstance(call_blocks, list) else []
        if str(assistant_message.get("role") or "") != "assistant" or not call_ids:
            raise ValueError("runtime tool batch requires an assistant tool call")
        if len(call_ids) != len(set(call_ids)):
            raise ValueError("runtime tool batch contains duplicate call ids")
        signature = hashlib.sha256("\0".join(call_ids).encode("utf-8")).hexdigest()[:20]
        assistant_payload = json.dumps(
            assistant_message, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        entries: list[dict[str, Any]] = []
        entries.append(
            {
                "entry_id": f"attempt:{attempt_id}:tool-batch:{signature}:assistant",
                "source_locator": f"agent_v2_attempts.runtime_tool_batches[{signature}].assistant",
                "attempt_id": str(attempt_id),
                "message": assistant_message,
                "visibility": "model_history",
            }
        )
        for message in messages[1:]:
            if not isinstance(message, Mapping):
                raise ValueError("runtime tool result must be an object")
            role = str(message.get("role") or "")
            call_id = str(message.get("tool_call_id") or "").strip()
            if role not in {"tool", "toolResult"} or not call_id or call_id not in call_ids:
                raise ValueError("runtime tool result requires a tool role and call id")
            normalized_message = dict(message)
            payload = json.dumps(normalized_message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            payload_sha256 = hashlib.sha256(payload).hexdigest()
            entries.append(
                {
                    "entry_id": f"attempt:{attempt_id}:tool-result:{call_id}:{payload_sha256[:16]}",
                    "source_locator": f"agent_v2_attempts.runtime_tool_results[{call_id}]",
                    "attempt_id": str(attempt_id),
                    "tool_call_id": call_id,
                    "message": normalized_message,
                    "visibility": "model_history",
                }
            )

        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = self._lease_matches(
                connection,
                str(attempt_id),
                worker_id=str(worker_id),
                lease_token=str(lease_token),
            )
            if attempt is None or attempt["status"] != "running":
                raise AgentConflict("agent attempt is no longer writable")
            session_id = str(attempt["session_id"])
            for entry in entries:
                entry["turn_id"] = str(attempt["turn_id"])
            self._ensure_legacy_transcript_connection(connection, session_id, created_at=now)
            return self._append_transcript_entries_connection(
                connection, session_id, entries, created_at=now
            )

    @staticmethod
    def _transcript_snapshot_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "snapshot_id": str(row["snapshot_id"]),
            "head_revision": int(row["head_revision"]),
            "committed_sequence": int(row["committed_sequence"]),
            "head_sha256": str(row["head_sha256"]),
            "source_turn_id": row["source_turn_id"],
            "source_attempt_id": row["source_attempt_id"],
            "created_at": str(row["created_at"]),
        }

    def create_transcript_snapshot(
        self,
        session_id: str,
        *,
        expected_head_revision: int,
        source_turn_id: str | None = None,
        source_attempt_id: str | None = None,
    ) -> dict[str, Any]:
        now = _now()
        snapshot_id = self._id("agent_transcript_snapshot")
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            session = connection.execute(
                """SELECT transcript_head_revision, transcript_committed_sequence,
                          transcript_head_sha256
                FROM agent_v2_sessions WHERE id = ? AND project_id = ?""",
                (session_id, self.project_id),
            ).fetchone()
            if session is None:
                raise KeyError("agent session not found")
            revision = int(session["transcript_head_revision"] or 0)
            if revision != int(expected_head_revision):
                raise AgentConflict("历史版本已变化")
            connection.execute(
                """INSERT INTO agent_v2_transcript_snapshots
                (project_id, session_id, snapshot_id, head_revision, committed_sequence,
                 head_sha256, source_turn_id, source_attempt_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.project_id,
                    session_id,
                    snapshot_id,
                    revision,
                    int(session["transcript_committed_sequence"] or 0),
                    str(session["transcript_head_sha256"] or ""),
                    source_turn_id,
                    source_attempt_id,
                    now,
                ),
            )
            row = connection.execute(
                """SELECT snapshot_id, head_revision, committed_sequence, head_sha256,
                          source_turn_id, source_attempt_id, created_at
                FROM agent_v2_transcript_snapshots
                WHERE project_id = ? AND session_id = ? AND snapshot_id = ?""",
                (self.project_id, session_id, snapshot_id),
            ).fetchone()
        return self._transcript_snapshot_row(row)  # type: ignore[return-value]

    def get_transcript_snapshot(self, session_id: str, snapshot_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """SELECT snapshot_id, head_revision, committed_sequence, head_sha256,
                          source_turn_id, source_attempt_id, created_at
                FROM agent_v2_transcript_snapshots
                WHERE project_id = ? AND session_id = ? AND snapshot_id = ?""",
                (self.project_id, session_id, snapshot_id),
            ).fetchone()
        return self._transcript_snapshot_row(row)

    @staticmethod
    def _read_transcript_payload(connection: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        if int(row["chunk_count"] or 0):
            chunks = connection.execute(
                """SELECT chunk_index, payload, payload_bytes, payload_sha256
                FROM agent_v2_transcript_chunks
                WHERE project_id = ? AND session_id = ? AND entry_id = ?
                ORDER BY chunk_index""",
                (row["project_id"], row["session_id"], row["entry_id"]),
            ).fetchall()
            if len(chunks) != int(row["chunk_count"]):
                raise AgentConflict("原始记录分块不完整")
            payload_parts: list[bytes] = []
            for expected_index, chunk in enumerate(chunks):
                part = bytes(chunk["payload"])
                if (
                    int(chunk["chunk_index"]) != expected_index
                    or int(chunk["payload_bytes"]) != len(part)
                    or hashlib.sha256(part).hexdigest() != str(chunk["payload_sha256"])
                ):
                    raise AgentConflict("原始记录分块校验失败")
                payload_parts.append(part)
            payload = b"".join(payload_parts)
        else:
            payload = str(row["payload_json"]).encode("utf-8")
        if (
            len(payload) != int(row["payload_bytes"])
            or hashlib.sha256(payload).hexdigest() != str(row["payload_sha256"])
        ):
            raise AgentConflict("原始记录校验失败")
        try:
            message = json.loads(payload.decode("utf-8"))
            visibility = json.loads(str(row["visibility_json"]))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AgentConflict("原始记录无法解码") from exc
        return {
            "entry_id": str(row["entry_id"]),
            "sequence": int(row["sequence"]),
            "source_locator": str(row["source_locator"] or ""),
            "turn_id": row["turn_id"],
            "attempt_id": row["attempt_id"],
            "role": str(row["role"] or ""),
            "tool_call_id": row["tool_call_id"],
            "operation_id": row["operation_id"],
            "visibility": visibility,
            "message": message,
            "payload_bytes": len(payload),
            "payload_sha256": str(row["payload_sha256"]),
        }

    def list_transcript_entries(
        self,
        session_id: str,
        *,
        after_sequence: int = 0,
        limit: int = 100,
        snapshot_id: str | None = None,
        _skip_legacy_migration: bool = False,
    ) -> dict[str, Any]:
        limit = int(limit)
        after_sequence = int(after_sequence)
        if limit < 1 or limit > MAX_TRANSCRIPT_PAGE_SIZE:
            raise ValueError(f"transcript page size must be between 1 and {MAX_TRANSCRIPT_PAGE_SIZE}")
        if after_sequence < 0:
            raise ValueError("after_sequence must not be negative")
        if not _skip_legacy_migration:
            self.migrate_legacy_transcript(session_id)
        with self._lock, self._connect() as connection:
            if snapshot_id:
                head = connection.execute(
                    """SELECT head_revision, committed_sequence, head_sha256
                    FROM agent_v2_transcript_snapshots
                    WHERE project_id = ? AND session_id = ? AND snapshot_id = ?""",
                    (self.project_id, session_id, snapshot_id),
                ).fetchone()
            else:
                head = connection.execute(
                    """SELECT transcript_head_revision AS head_revision,
                              transcript_committed_sequence AS committed_sequence,
                              transcript_head_sha256 AS head_sha256
                    FROM agent_v2_sessions WHERE id = ? AND project_id = ?""",
                    (session_id, self.project_id),
                ).fetchone()
            if head is None:
                if self.get_session(session_id) is None:
                    raise KeyError("agent session not found")
                if snapshot_id:
                    raise KeyError("agent transcript snapshot not found")
                raise KeyError("agent session not found")
            rows = connection.execute(
                """SELECT * FROM agent_v2_transcript_entries
                WHERE project_id = ? AND session_id = ? AND sequence > ? AND sequence <= ?
                ORDER BY sequence LIMIT ?""",
                (
                    self.project_id,
                    session_id,
                    after_sequence,
                    int(head["committed_sequence"]),
                    limit + 1,
                ),
            ).fetchall()
            has_more = len(rows) > limit
            selected = rows[:limit]
            result_entries = [self._read_transcript_payload(connection, row) for row in selected]
        return {
            "entries": result_entries,
            "has_more": has_more,
            "next_after_sequence": result_entries[-1]["sequence"] if has_more and result_entries else None,
            "head_revision": int(head["head_revision"]),
            "committed_sequence": int(head["committed_sequence"]),
            "head_sha256": str(head["head_sha256"] or ""),
            "snapshot_id": snapshot_id,
            "legacy_history_incomplete": bool(
                (self.get_session(session_id) or {}).get("transcript_legacy_incomplete", False)
            ),
        }

    def session_history_fingerprint(self, session_id: str) -> str:
        """Hash the exact durable transcript snapshot used by a compression preview."""

        with self._connect() as connection:
            row = connection.execute(
                "SELECT message_history_json FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
        if row is None:
            raise KeyError("agent session not found")
        return hashlib.sha256(str(row[0] or "[]").encode("utf-8")).hexdigest()

    @staticmethod
    def _context_compression_public(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
        value = dict(row)
        summary_usage = _json(value.get("summary_usage_json"), {})
        if not isinstance(summary_usage, Mapping):
            summary_usage = {}
        return {
            "project_id": str(value.get("project_id") or ""),
            "session_id": str(value.get("session_id") or ""),
            "operation_id": str(value.get("operation_id") or ""),
            "retry_of_operation_id": (
                str(value["retry_of_operation_id"])
                if value.get("retry_of_operation_id") else None
            ),
            "status": str(value.get("status") or ""),
            "source_history_fingerprint": str(value.get("source_history_fingerprint") or ""),
            "covered_history_fingerprint": str(value.get("covered_history_fingerprint") or ""),
            "scope_fingerprint": str(value.get("scope_fingerprint") or ""),
            "covered_message_count": int(value.get("covered_message_count") or 0),
            "expected_checkpoint_version": int(value.get("expected_checkpoint_version") or 0),
            "summary": str(value.get("summary_text") or ""),
            "summary_usage": dict(summary_usage),
            "error_code": str(value.get("error_code") or ""),
            "error_message": str(value.get("error_message") or ""),
            "version": int(value.get("version") or 0),
            "created_at": str(value.get("created_at") or ""),
            "updated_at": str(value.get("updated_at") or ""),
        }

    @staticmethod
    def _normalize_context_summary_usage(usage: Mapping[str, Any] | None) -> dict[str, Any]:
        if not isinstance(usage, Mapping):
            usage = {}
        result: dict[str, Any] = {}
        for name in ("requests", "reported_requests", "input_tokens", "output_tokens", "total_tokens"):
            value = usage.get(name)
            result[name] = (
                value
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0
                else None
            )
        source = str(usage.get("measurement_source") or "unreported")
        result["measurement_source"] = (
            source if source in {"provider", "partial", "unreported"} else "unreported"
        )
        if usage.get("legacy_unknown") is True:
            result["legacy_unknown"] = True
        return result

    @staticmethod
    def _normalize_context_compression_receipts(
        receipts: Sequence[Mapping[str, Any]] | None,
    ) -> list[dict[str, str]]:
        if receipts is None:
            return []
        if not isinstance(receipts, Sequence) or isinstance(receipts, (str, bytes)):
            raise ValueError("compression receipts must be a list")
        if len(receipts) > 2_000:
            raise ValueError("compression receipt count exceeds the size limit")
        allowed_fields = (
            "operation_id", "tool_call_id", "tool_name", "status", "args_hash",
            "target", "target_version", "result_version", "commit_id",
            "interaction_id", "interaction_status", "error_code",
        )
        allowed_statuses = {
            "planned", "running", "applied", "failed", "outcome_unknown", "reconciled", "stale",
        }
        normalized: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in receipts:
            if not isinstance(item, Mapping):
                raise ValueError("compression receipt is invalid")
            receipt: dict[str, str] = {}
            for name in allowed_fields:
                value = item.get(name)
                if value is None:
                    continue
                text = str(value).strip()
                if not text or len(text) > 500:
                    raise ValueError("compression receipt field is invalid")
                receipt[name] = text
            if not all(receipt.get(name) for name in ("operation_id", "tool_call_id", "tool_name", "args_hash")):
                raise ValueError("compression receipt identity is incomplete")
            if receipt.get("status") not in allowed_statuses:
                raise ValueError("compression receipt status is invalid")
            if receipt["operation_id"] in seen:
                raise ValueError("duplicate compression operation receipt")
            seen.add(receipt["operation_id"])
            normalized.append(receipt)
        normalized.sort(key=lambda item: (item["tool_call_id"], item["operation_id"]))
        return normalized

    def list_context_compression_operation_receipts(
        self,
        session_id: str,
        tool_call_ids: Sequence[str],
        *,
        _connection: sqlite3.Connection | None = None,
    ) -> list[dict[str, str]]:
        clean_ids = list(dict.fromkeys(str(value).strip() for value in tool_call_ids if str(value).strip()))
        if not clean_ids:
            return []
        receipts: list[dict[str, str]] = []
        # Stay below SQLite's variable limit while preserving every represented call.
        lock_context = self._lock if _connection is None else nullcontext()
        connection_context = self._connect() if _connection is None else nullcontext(_connection)
        with lock_context, connection_context as connection:
            for offset in range(0, len(clean_ids), 400):
                batch = clean_ids[offset:offset + 400]
                placeholders = ",".join("?" for _ in batch)
                rows = connection.execute(
                    f"""SELECT operation.operation_id, operation.tool_call_id, operation.tool_name,
                               operation.args_hash, operation.preview_json, operation.status,
                               operation.result_json, operation.error_json,
                               interaction.id AS interaction_id, interaction.status AS interaction_status
                    FROM agent_v2_operations AS operation
                    JOIN agent_v2_turns AS turn
                      ON turn.project_id = operation.project_id AND turn.id = operation.turn_id
                    LEFT JOIN agent_v2_interactions AS interaction
                      ON interaction.project_id = operation.project_id
                     AND interaction.turn_id = operation.turn_id
                     AND interaction.tool_call_id = operation.tool_call_id
                    WHERE operation.project_id = ? AND turn.session_id = ?
                      AND operation.tool_call_id IN ({placeholders})
                    ORDER BY turn.created_at, operation.created_at, operation.operation_id""",
                    (self.project_id, str(session_id), *batch),
                ).fetchall()
                for row in rows:
                    preview = _json(row["preview_json"], {})
                    preview = preview if isinstance(preview, Mapping) else {}
                    result = _json(row["result_json"], {})
                    result = result if isinstance(result, Mapping) else {}
                    error = _json(row["error_json"], {})
                    error = error if isinstance(error, Mapping) else {}
                    receipt: dict[str, str] = {
                        "operation_id": str(row["operation_id"]),
                        "tool_call_id": str(row["tool_call_id"]),
                        "tool_name": str(row["tool_name"]),
                        "status": str(row["status"]),
                        "args_hash": str(row["args_hash"]),
                    }
                    for name in ("target_id", "chapter_id", "document_id", "entity_id", "field_id"):
                        value = preview.get(name)
                        if value is not None and str(value).strip():
                            receipt["target"] = str(value).strip()
                            break
                    for name in ("target_version", "expected_version", "expected_revision", "base_version", "revision_id"):
                        value = preview.get(name)
                        if value is not None and str(value).strip():
                            receipt["target_version"] = str(value).strip()
                            break
                    for name in ("target_version", "revision_id", "new_revision_id", "chapter_revision_id", "version"):
                        value = result.get(name)
                        if value is not None and str(value).strip():
                            receipt["result_version"] = str(value).strip()
                            break
                    for name in ("commit_id", "story_commit_id"):
                        value = result.get(name)
                        if value is not None and str(value).strip():
                            receipt["commit_id"] = str(value).strip()
                            break
                    if row["interaction_id"]:
                        receipt["interaction_id"] = str(row["interaction_id"])
                        receipt["interaction_status"] = str(row["interaction_status"] or "")
                    if error.get("code"):
                        receipt["error_code"] = str(error["code"])
                    receipts.append(receipt)
        return self._normalize_context_compression_receipts(receipts)

    def create_context_compression_operation(
        self,
        session_id: str,
        *,
        operation_id: str,
        request_hash: str,
        source_history_fingerprint: str,
        covered_history_fingerprint: str,
        scope_fingerprint: str,
        covered_message_count: int,
        expected_checkpoint_version: int,
        retry_of_operation_id: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        operation_id = str(operation_id or "").strip()
        request_hash = str(request_hash or "").strip()
        retry_of_operation_id = str(retry_of_operation_id or "").strip() or None
        if not operation_id or len(operation_id) > 160 or not request_hash:
            raise ValueError("operation_id and request_hash are required")
        if retry_of_operation_id is not None and (
            len(retry_of_operation_id) > 160 or retry_of_operation_id == operation_id
        ):
            raise ValueError("retry_of_operation_id must identify a different operation")
        if int(covered_message_count) < 0 or int(expected_checkpoint_version) < 0:
            raise ValueError("compression message count and checkpoint version must be nonnegative")
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            session = connection.execute(
                "SELECT id FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
            if session is None:
                raise KeyError("agent session not found")
            existing = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, operation_id),
            ).fetchone()
            if existing is not None:
                if str(existing["session_id"]) != session_id or str(existing["request_hash"]) != request_hash:
                    raise AgentConflict("compression operation_id was reused with different request data")
                return self._context_compression_public(existing), False
            if retry_of_operation_id is not None:
                parent = connection.execute(
                    "SELECT * FROM agent_v2_context_compressions "
                    "WHERE project_id = ? AND operation_id = ?",
                    (self.project_id, retry_of_operation_id),
                ).fetchone()
                if parent is None:
                    raise AgentConflict("compression retry source was not found in this project")
                if str(parent["session_id"]) != session_id:
                    raise AgentConflict("compression retry source belongs to another session")
                if str(parent["status"]) != "outcome_unknown":
                    raise AgentConflict("only an outcome-unknown compression can be retried")
                retry_scope = (
                    str(parent["source_history_fingerprint"]),
                    str(parent["covered_history_fingerprint"]),
                    str(parent["scope_fingerprint"]),
                    int(parent["covered_message_count"]),
                    int(parent["expected_checkpoint_version"]),
                )
                current_scope = (
                    str(source_history_fingerprint),
                    str(covered_history_fingerprint),
                    str(scope_fingerprint),
                    int(covered_message_count),
                    int(expected_checkpoint_version),
                )
                if retry_scope != current_scope:
                    raise AgentConflict("compression retry source changed; refresh before retrying")
            checkpoint = connection.execute(
                "SELECT version FROM agent_v2_context_checkpoints WHERE project_id = ? AND session_id = ?",
                (self.project_id, session_id),
            ).fetchone()
            actual_checkpoint_version = int(checkpoint[0]) if checkpoint is not None else 0
            if actual_checkpoint_version != int(expected_checkpoint_version):
                raise AgentConflict("compression checkpoint version changed; refresh before generating")
            connection.execute(
                """INSERT INTO agent_v2_context_compressions(
                    project_id, session_id, operation_id, request_hash, status,
                    source_history_fingerprint, covered_history_fingerprint, scope_fingerprint,
                    covered_message_count, expected_checkpoint_version,
                    retry_of_operation_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'running', ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.project_id, session_id, operation_id, request_hash,
                    source_history_fingerprint, covered_history_fingerprint, scope_fingerprint,
                    int(covered_message_count), int(expected_checkpoint_version),
                    retry_of_operation_id, now, now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, operation_id),
            ).fetchone()
        return self._context_compression_public(row), True

    def get_context_compression_operation(self, operation_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
        return self._context_compression_public(row) if row is not None else None

    def get_latest_recoverable_context_compression_operation(self, session_id: str) -> dict[str, Any] | None:
        """Return the newest operation that still has a useful author recovery action."""
        with self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM agent_v2_context_compressions
                WHERE project_id = ? AND session_id = ?
                ORDER BY created_at DESC, rowid DESC LIMIT 1""",
                (self.project_id, session_id),
            ).fetchone()
        if row is None or str(row["status"]) not in {"running", "preview_ready", "failed", "outcome_unknown"}:
            return None
        return self._context_compression_public(row)

    def complete_context_compression(
        self,
        operation_id: str,
        *,
        summary: str,
        summary_usage: Mapping[str, Any] | None = None,
        stable_receipts: Sequence[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        summary = str(summary or "").strip()
        if not summary:
            raise ValueError("compression summary is empty")
        if len(summary) > MAX_CONTEXT_COMPRESSION_CHARS:
            raise ValueError("compression summary exceeds the size limit")
        usage_payload = self._normalize_context_summary_usage(summary_usage)
        usage_json = json.dumps(usage_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        receipts_payload = self._normalize_context_compression_receipts(stable_receipts)
        receipts_json = json.dumps(receipts_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
            if row is None:
                raise KeyError("compression operation not found")
            if (
                str(row["status"]) == "preview_ready"
                and str(row["summary_text"]) == summary
                and str(row["stable_receipts_json"] or "[]") == receipts_json
            ):
                return self._context_compression_public(row)
            if str(row["status"]) != "running":
                raise AgentConflict("compression operation is no longer running")
            connection.execute(
                """UPDATE agent_v2_context_compressions SET status = 'preview_ready', summary_text = ?,
                    summary_usage_json = ?, stable_receipts_json = ?,
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND operation_id = ? AND status = 'running'""",
                (summary, usage_json, receipts_json, now, self.project_id, str(operation_id)),
            )
            updated = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
        return self._context_compression_public(updated)

    def set_context_compression_status(
        self,
        operation_id: str,
        *,
        status: str,
        error_code: str = "",
        error_message: str = "",
        summary_usage: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if status not in {"failed", "canceled", "outcome_unknown"}:
            raise ValueError("invalid compression terminal status")
        now = _now()
        usage_json = (
            json.dumps(
                self._normalize_context_summary_usage(summary_usage),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            if summary_usage is not None else None
        )
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
            if row is None:
                raise KeyError("compression operation not found")
            current = str(row["status"])
            if current in {"failed", "canceled", "outcome_unknown", "confirmed"}:
                if current != status:
                    raise AgentConflict("compression operation already has a terminal outcome")
                if usage_json is not None and current != "confirmed":
                    connection.execute(
                        """UPDATE agent_v2_context_compressions
                        SET summary_usage_json = ?, version = version + 1, updated_at = ?
                        WHERE project_id = ? AND operation_id = ? AND status = ?""",
                        (usage_json, now, self.project_id, str(operation_id), current),
                    )
                    row = connection.execute(
                        "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                        (self.project_id, str(operation_id)),
                    ).fetchone()
                return self._context_compression_public(row)
            connection.execute(
                """UPDATE agent_v2_context_compressions SET status = ?, error_code = ?, error_message = ?,
                    summary_usage_json = COALESCE(?, summary_usage_json),
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND operation_id = ? AND status IN ('running', 'preview_ready')""",
                (status, str(error_code or "")[:120], str(error_message or "")[:1000], usage_json, now,
                 self.project_id, str(operation_id)),
            )
            updated = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
        return self._context_compression_public(updated)

    def cancel_context_compression(
        self, operation_id: str, *, summary_usage: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        return self.set_context_compression_status(
            operation_id, status="canceled", error_code="canceled",
            error_message="作者取消了压缩预览", summary_usage=summary_usage,
        )

    def confirm_context_compression(
        self,
        operation_id: str,
        *,
        expected_checkpoint_version: int,
        source_history_fingerprint: str,
        scope_fingerprint: str,
        expected_stable_receipts: Sequence[Mapping[str, Any]] | None = None,
        receipt_tool_call_ids: Sequence[str] = (),
    ) -> dict[str, Any]:
        expected_receipts = (
            self._normalize_context_compression_receipts(expected_stable_receipts)
            if expected_stable_receipts is not None else None
        )
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            operation = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
            if operation is None:
                raise KeyError("compression operation not found")
            if str(operation["status"]) == "confirmed":
                if (
                    int(operation["expected_checkpoint_version"]) != int(expected_checkpoint_version)
                    or str(operation["source_history_fingerprint"]) != str(source_history_fingerprint)
                    or str(operation["scope_fingerprint"]) != str(scope_fingerprint)
                ):
                    raise AgentConflict("compression confirmation does not match the confirmed operation")
                return self._context_compression_public(operation)
            if str(operation["status"]) != "preview_ready":
                raise AgentConflict("only a ready compression preview can be confirmed")
            if (
                int(operation["expected_checkpoint_version"]) != int(expected_checkpoint_version)
                or str(operation["source_history_fingerprint"]) != str(source_history_fingerprint)
                or str(operation["scope_fingerprint"]) != str(scope_fingerprint)
            ):
                raise AgentConflict("compression source or checkpoint version changed")
            session = connection.execute(
                "SELECT message_history_json FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (str(operation["session_id"]), self.project_id),
            ).fetchone()
            if session is None:
                raise KeyError("agent session not found")
            actual_source_fingerprint = hashlib.sha256(
                str(session["message_history_json"] or "[]").encode("utf-8")
            ).hexdigest()
            if actual_source_fingerprint != str(source_history_fingerprint):
                raise AgentConflict("compression source history changed; generate a new preview")
            checkpoint = connection.execute(
                "SELECT version FROM agent_v2_context_checkpoints WHERE project_id = ? AND session_id = ?",
                (self.project_id, str(operation["session_id"])),
            ).fetchone()
            current_version = int(checkpoint[0]) if checkpoint is not None else 0
            if current_version != int(expected_checkpoint_version):
                raise AgentConflict("compression checkpoint version changed; refresh before confirming")
            next_version = current_version + 1
            parent_row = connection.execute(
                """SELECT version FROM agent_v2_context_compression_revisions
                WHERE project_id = ? AND session_id = ? AND version = ?""",
                (self.project_id, str(operation["session_id"]), current_version),
            ).fetchone() if current_version > 0 else None
            parent_version = current_version if parent_row is not None else None
            summary = str(operation["summary_text"])
            summary_usage = self._normalize_context_summary_usage(
                _json(operation["summary_usage_json"], {})
            )
            stable_receipts = self._normalize_context_compression_receipts(
                _json(operation["stable_receipts_json"], [])
            )
            if expected_receipts is not None:
                if stable_receipts != expected_receipts:
                    raise AgentConflict("compression preview operation ledger changed; generate a new preview")
                actual_receipts = self.list_context_compression_operation_receipts(
                    str(operation["session_id"]), receipt_tool_call_ids, _connection=connection
                )
                if actual_receipts != expected_receipts:
                    raise AgentConflict("compression operation ledger changed; generate a new preview")
            connection.execute(
                """INSERT INTO agent_v2_context_compression_revisions(
                    project_id, session_id, version, operation_id, parent_version, request_hash,
                    algorithm_version, chunker_version, summary_text, summary_sha256,
                    source_history_fingerprint, covered_history_fingerprint,
                    covered_message_count, scope_fingerprint, summary_usage_json,
                    stable_receipts_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 2, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.project_id, str(operation["session_id"]), next_version,
                    str(operation["operation_id"]), parent_version, str(operation["request_hash"]),
                    summary, hashlib.sha256(summary.encode("utf-8")).hexdigest(),
                    str(operation["source_history_fingerprint"]),
                    str(operation["covered_history_fingerprint"]),
                    int(operation["covered_message_count"]), str(operation["scope_fingerprint"]),
                    json.dumps(summary_usage, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                    json.dumps(stable_receipts, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                    now,
                ),
            )
            connection.execute(
                """INSERT INTO agent_v2_context_checkpoints(
                    project_id, session_id, version, summary_text, source_history_fingerprint,
                    covered_history_fingerprint, covered_message_count, scope_fingerprint,
                    operation_id, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, session_id) DO UPDATE SET
                    version = excluded.version, summary_text = excluded.summary_text,
                    source_history_fingerprint = excluded.source_history_fingerprint,
                    covered_history_fingerprint = excluded.covered_history_fingerprint,
                    covered_message_count = excluded.covered_message_count,
                    scope_fingerprint = excluded.scope_fingerprint,
                    operation_id = excluded.operation_id, updated_at = excluded.updated_at""",
                (
                    self.project_id, str(operation["session_id"]), next_version,
                    str(operation["summary_text"]), str(operation["source_history_fingerprint"]),
                    str(operation["covered_history_fingerprint"]), int(operation["covered_message_count"]),
                    str(operation["scope_fingerprint"]), str(operation["operation_id"]), now,
                ),
            )
            connection.execute(
                """UPDATE agent_v2_context_compressions SET status = 'confirmed', version = version + 1,
                    updated_at = ? WHERE project_id = ? AND operation_id = ? AND status = 'preview_ready'""",
                (now, self.project_id, str(operation_id)),
            )
            updated = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
        return self._context_compression_public(updated)

    @staticmethod
    def _context_compression_revision_public(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
        value = dict(row)
        summary_usage = _json(value.get("summary_usage_json"), {})
        stable_receipts = _json(value.get("stable_receipts_json"), [])
        return {
            "project_id": str(value.get("project_id") or ""),
            "session_id": str(value.get("session_id") or ""),
            "version": int(value.get("version") or 0),
            "operation_id": str(value.get("operation_id") or ""),
            "parent_version": (
                int(value["parent_version"]) if value.get("parent_version") is not None else None
            ),
            "request_hash": str(value.get("request_hash") or ""),
            "algorithm_version": int(value.get("algorithm_version") or 0),
            "chunker_version": int(value.get("chunker_version") or 0),
            "summary": str(value.get("summary_text") or ""),
            "summary_sha256": str(value.get("summary_sha256") or ""),
            "source_history_fingerprint": str(value.get("source_history_fingerprint") or ""),
            "covered_history_fingerprint": str(value.get("covered_history_fingerprint") or ""),
            "covered_message_count": int(value.get("covered_message_count") or 0),
            "scope_fingerprint": str(value.get("scope_fingerprint") or ""),
            "summary_usage": dict(summary_usage) if isinstance(summary_usage, Mapping) else {},
            "stable_receipts": (
                AgentStore._normalize_context_compression_receipts(stable_receipts)
                if isinstance(stable_receipts, list) else []
            ),
            "created_at": str(value.get("created_at") or ""),
        }

    def list_context_compression_revisions(
        self, session_id: str, *, after_version: int = 0, limit: int = 100
    ) -> dict[str, Any]:
        limit = int(limit)
        after_version = int(after_version)
        if limit < 1 or limit > 100:
            raise ValueError("compression revision page size must be between 1 and 100")
        if after_version < 0:
            raise ValueError("after_version must not be negative")
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT * FROM agent_v2_context_compression_revisions
                WHERE project_id = ? AND session_id = ? AND version > ?
                ORDER BY version LIMIT ?""",
                (self.project_id, str(session_id), after_version, limit + 1),
            ).fetchall()
        has_more = len(rows) > limit
        selected = rows[:limit]
        items = [self._context_compression_revision_public(row) for row in selected]
        return {
            "items": items,
            "next_after_version": items[-1]["version"] if has_more and items else None,
        }

    def get_context_checkpoint(self, session_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT checkpoint.*,
                           revision.stable_receipts_json AS stable_receipts_json
                FROM agent_v2_context_checkpoints AS checkpoint
                LEFT JOIN agent_v2_context_compression_revisions AS revision
                  ON revision.project_id = checkpoint.project_id
                 AND revision.session_id = checkpoint.session_id
                 AND revision.version = checkpoint.version
                WHERE checkpoint.project_id = ? AND checkpoint.session_id = ?""",
                (self.project_id, session_id),
            ).fetchone()
        if row is None:
            return None
        value = dict(row)
        return {
            "project_id": str(value["project_id"]), "session_id": str(value["session_id"]),
            "version": int(value["version"]), "summary": str(value["summary_text"]),
            "source_history_fingerprint": str(value["source_history_fingerprint"]),
            "covered_history_fingerprint": str(value["covered_history_fingerprint"]),
            "covered_message_count": int(value["covered_message_count"]),
            "scope_fingerprint": str(value["scope_fingerprint"]),
            "operation_id": str(value["operation_id"]),
            "stable_receipts": self._normalize_context_compression_receipts(
                _json(value.get("stable_receipts_json"), [])
            ),
        }

    def publish_runtime_context_checkpoint(
        self,
        *,
        attempt_id: str,
        operation_id: str,
        request_hash: str,
        summary: str,
        source_history_fingerprint: str,
        covered_history_fingerprint: str,
        scope_fingerprint: str,
        covered_message_count: int,
        expected_checkpoint_version: int,
        expected_head_revision: int,
        worker_id: str,
        lease_token: str,
        stable_receipts: Sequence[Mapping[str, Any]] = (),
        summary_usage: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Publish an automatic runtime summary under the attempt lease and transcript CAS."""

        operation_id = str(operation_id or "").strip()
        request_hash = str(request_hash or "").strip()
        summary = str(summary or "").strip()
        if not operation_id or len(operation_id) > 160 or len(request_hash) != 64:
            raise ValueError("runtime compression operation identity is invalid")
        if not summary or len(summary) > 24_000:
            raise ValueError("runtime context summary is outside its size limit")
        if (
            isinstance(covered_message_count, bool)
            or int(covered_message_count) < 1
            or isinstance(expected_checkpoint_version, bool)
            or int(expected_checkpoint_version) < 0
            or isinstance(expected_head_revision, bool)
            or int(expected_head_revision) < 0
        ):
            raise ValueError("runtime checkpoint versions and message count are invalid")
        source_fingerprint = str(source_history_fingerprint or "").strip()
        covered_fingerprint = str(covered_history_fingerprint or "").strip()
        scope_fingerprint = str(scope_fingerprint or "").strip()
        if not all((source_fingerprint, covered_fingerprint, scope_fingerprint)):
            raise ValueError("runtime checkpoint fingerprints are required")
        receipts = self._normalize_context_compression_receipts(stable_receipts)
        usage = self._normalize_context_summary_usage(summary_usage)
        now = _now()

        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = self._lease_matches(
                connection,
                str(attempt_id),
                worker_id=str(worker_id),
                lease_token=str(lease_token),
            )
            if attempt is None or attempt["status"] != "running":
                raise AgentConflict("agent attempt is no longer writable")
            session_id = str(attempt["session_id"])
            existing = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, operation_id),
            ).fetchone()
            if existing is not None:
                if str(existing["session_id"]) != session_id or str(existing["request_hash"]) != request_hash:
                    raise AgentConflict("runtime compression operation_id was reused with different data")
                if str(existing["status"]) == "confirmed":
                    connection.commit()
                    return self.get_context_checkpoint(session_id) or {}
                if str(existing["status"]) != "running":
                    raise AgentConflict("runtime compression operation is no longer publishable")
                if (
                    str(existing["source_history_fingerprint"]) != source_fingerprint
                    or str(existing["covered_history_fingerprint"]) != covered_fingerprint
                    or str(existing["scope_fingerprint"]) != scope_fingerprint
                    or int(existing["covered_message_count"] or 0) != int(covered_message_count)
                    or int(existing["expected_checkpoint_version"] or 0) != int(expected_checkpoint_version)
                ):
                    raise AgentConflict("runtime compression source changed before publication")

            head = connection.execute(
                """SELECT transcript_head_revision FROM agent_v2_sessions
                WHERE id = ? AND project_id = ?""",
                (session_id, self.project_id),
            ).fetchone()
            if head is None:
                raise KeyError("agent session not found")
            if int(head["transcript_head_revision"] or 0) != int(expected_head_revision):
                raise AgentConflict("transcript history head changed before runtime checkpoint publication")
            checkpoint = connection.execute(
                "SELECT version FROM agent_v2_context_checkpoints WHERE project_id = ? AND session_id = ?",
                (self.project_id, session_id),
            ).fetchone()
            current_version = int(checkpoint[0]) if checkpoint is not None else 0
            if current_version != int(expected_checkpoint_version):
                raise AgentConflict("runtime context checkpoint version changed")
            next_version = current_version + 1
            parent_row = connection.execute(
                """SELECT version FROM agent_v2_context_compression_revisions
                WHERE project_id = ? AND session_id = ? AND version = ?""",
                (self.project_id, session_id, current_version),
            ).fetchone() if current_version > 0 else None
            parent_version = current_version if parent_row is not None else None
            usage_json = json.dumps(usage, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            receipts_json = json.dumps(receipts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            if existing is None:
                connection.execute(
                    """INSERT INTO agent_v2_context_compressions(
                        project_id, session_id, operation_id, request_hash, status,
                        source_history_fingerprint, covered_history_fingerprint, scope_fingerprint,
                        covered_message_count, expected_checkpoint_version, summary_text,
                        summary_usage_json, stable_receipts_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'confirmed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        self.project_id, session_id, operation_id, request_hash,
                        source_fingerprint, covered_fingerprint, scope_fingerprint,
                        int(covered_message_count), current_version, summary,
                        usage_json, receipts_json, now, now,
                    ),
                )
            else:
                cursor = connection.execute(
                    """UPDATE agent_v2_context_compressions SET status = 'confirmed',
                        summary_text = ?, summary_usage_json = ?, stable_receipts_json = ?,
                        version = version + 1, updated_at = ?
                    WHERE project_id = ? AND operation_id = ? AND status = 'running'""",
                    (summary, usage_json, receipts_json, now, self.project_id, operation_id),
                )
                if cursor.rowcount != 1:
                    raise AgentConflict("runtime compression operation was settled before publication")
            connection.execute(
                """INSERT INTO agent_v2_context_compression_revisions(
                    project_id, session_id, version, operation_id, parent_version, request_hash,
                    algorithm_version, chunker_version, summary_text, summary_sha256,
                    source_history_fingerprint, covered_history_fingerprint,
                    covered_message_count, scope_fingerprint, summary_usage_json,
                    stable_receipts_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 2, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.project_id, session_id, next_version, operation_id, parent_version,
                    request_hash, summary, hashlib.sha256(summary.encode("utf-8")).hexdigest(),
                    source_fingerprint, covered_fingerprint, int(covered_message_count),
                    scope_fingerprint, usage_json, receipts_json, now,
                ),
            )
            connection.execute(
                """INSERT INTO agent_v2_context_checkpoints(
                    project_id, session_id, version, summary_text, source_history_fingerprint,
                    covered_history_fingerprint, covered_message_count, scope_fingerprint,
                    operation_id, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, session_id) DO UPDATE SET
                    version = excluded.version, summary_text = excluded.summary_text,
                    source_history_fingerprint = excluded.source_history_fingerprint,
                    covered_history_fingerprint = excluded.covered_history_fingerprint,
                    covered_message_count = excluded.covered_message_count,
                    scope_fingerprint = excluded.scope_fingerprint,
                    operation_id = excluded.operation_id, updated_at = excluded.updated_at""",
                (
                    self.project_id, session_id, next_version, summary, source_fingerprint,
                    covered_fingerprint, int(covered_message_count), scope_fingerprint,
                    operation_id, now,
                ),
            )
            connection.commit()
        return self.get_context_checkpoint(session_id) or {}

    def recover_incomplete_context_compressions(self) -> int:
        """A newly constructed service cannot know whether a prior process finished a model call."""

        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """UPDATE agent_v2_context_compressions SET status = 'outcome_unknown',
                    error_code = 'process_restarted',
                    error_message = '服务在预览生成期间重启；旧检查点仍然有效。',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND status = 'running'""",
                (_now(), self.project_id),
            )
        return int(cursor.rowcount or 0)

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
        task_id: str | None = None,
        batch_id: str | None = None,
        item_id: str | None = None,
        recovery_candidate_id: str | None = None,
        submission_id: str | None = None,
        submission_lease_token: str | None = None,
    ) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session is None:
            raise KeyError("agent session not found")
        raw_binding = (task_id, batch_id, item_id)
        binding = tuple(str(value or "").strip() for value in raw_binding)
        if any(value is not None for value in raw_binding) and not all(binding):
            raise ValueError("task_id, batch_id and item_id must be provided together")
        turn_id = self._id("agent_turn")
        now = _now()
        attempt_id = self._id("agent_attempt")
        run_id = self._id("agent_run")
        with execution_admission_lock(self.story_store.state_dir), self._lock, self._connect() as connection, self.story_store._connect() as story_connection:
            connection.execute("BEGIN IMMEDIATE")
            submission = None
            if submission_id:
                submission = connection.execute(
                    """SELECT * FROM agent_v2_submissions
                    WHERE project_id = ? AND session_id = ? AND submission_id = ?""",
                    (self.project_id, session_id, str(submission_id)),
                ).fetchone()
                if (
                    submission is None
                    or str(submission["request_id"]) != str(request_id)
                    or str(submission["status"]) not in {"preparing", "compacting", "waiting_predecessor"}
                    or not submission_lease_token
                    or str(submission["lease_token"]) != str(submission_lease_token)
                    or str(submission["lease_expires_at"] or "") <= now
                ):
                    raise AgentConflict("submission lease is no longer active")
            context_value = dict(context or session.get("context") or {})
            execution_payload = {
                "prompt": prompt,
                "context": context_value,
                "config": dict(config or {}),
                # Transcript bytes are stored in the session/archive and later
                # materialized by the Agent worker. Queue admission only carries
                # the stable owner reference; the legacy 512 KiB limit protects
                # control metadata, not conversation history.
                "base_history_ref": {
                    "project_id": self.project_id,
                    "session_id": session_id,
                },
                "chapter_id": chapter_id or session.get("chapter_id"),
                "task_id": task_id,
                "batch_id": batch_id,
                "item_id": item_id,
            }
            ensure_payload_within_limit(execution_payload)
            batch_item: sqlite3.Row | None = None
            if all(binding):
                normalized_task_id, normalized_batch_id, normalized_item_id = binding
                batch_item = connection.execute(
                    """SELECT batch_item.batch_item_id, batch_item.turn_id, batch_item.attempt_id,
                              batch.status AS batch_status
                    FROM agent_v2_task_batch_items AS batch_item
                    JOIN agent_v2_task_batches AS batch
                      ON batch.project_id = batch_item.project_id AND batch.batch_id = batch_item.batch_id
                    WHERE batch_item.project_id = ? AND batch_item.task_id = ?
                      AND batch_item.batch_id = ? AND batch_item.item_id = ?""",
                    (self.project_id, normalized_task_id, normalized_batch_id, normalized_item_id),
                ).fetchone()
                if batch_item is None:
                    raise KeyError("agent task batch item not found")
                linked_session = connection.execute(
                    """SELECT 1 FROM agent_v2_task_sessions
                    WHERE project_id = ? AND task_id = ? AND session_id = ?
                      AND (item_id IS NULL OR item_id = ?)
                    LIMIT 1""",
                    (self.project_id, normalized_task_id, session_id, normalized_item_id),
                ).fetchone()
                if linked_session is None:
                    raise AgentConflict("session must be linked to the task before binding a turn")
                if str(batch_item["batch_status"]) in {
                    "pause_requested", "paused", "canceled", "outcome_unknown",
                }:
                    raise AgentConflict("task batch is not accepting new turns")
                if batch_item["turn_id"] is not None or batch_item["attempt_id"] is not None:
                    raise AgentConflict("task batch item already has a turn")
            connection.execute(
                """
                INSERT INTO agent_v2_turns
                (id, session_id, project_id, request_id, prompt, chapter_id, context_json,
                 provider, model, reasoning_effort, status, attempt_count, current_attempt_id,
                 version, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', 1, ?, 1, ?, ?)
                """,
                (
                    turn_id,
                    session_id,
                    self.project_id,
                    request_id,
                    prompt,
                    chapter_id or session.get("chapter_id"),
                    json.dumps(context_value, ensure_ascii=False),
                    provider,
                    model,
                    reasoning_effort,
                    attempt_id,
                    now,
                    now,
                ),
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
            # Insert the turn first so a duplicate request_id still reaches its
            # unique constraint and remains an idempotent replay under the service.
            ensure_queue_capacity(
                connection,
                project_id=self.project_id,
                session_id=session_id,
                agent_connection=connection,
                story_connection=story_connection,
                exclude_submission_id=str(submission_id) if submission is not None else None,
            )
            connection.execute(
                """
                INSERT INTO agent_v2_attempts
                (id, project_id, session_id, turn_id, run_id, attempt_no, trigger, status,
                 base_history_json, config_json, created_at)
                VALUES (?, ?, ?, ?, ?, 1, 'submit', 'queued', ?, ?, ?)
                """,
                (
                    attempt_id,
                    self.project_id,
                    session_id,
                    turn_id,
                    run_id,
                    json.dumps(session.get("message_history") or [], ensure_ascii=False),
                    json.dumps(dict(config or {}), ensure_ascii=False, separators=(",", ":")),
                    now,
                ),
            )
            if submission is not None:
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
            if batch_item is not None:
                cursor = connection.execute(
                    """UPDATE agent_v2_task_batch_items
                    SET turn_id = ?, attempt_id = ?, run_id = ?, updated_at = ?
                    WHERE project_id = ? AND batch_item_id = ? AND turn_id IS NULL AND attempt_id IS NULL""",
                    (
                        turn_id, attempt_id, run_id, now, self.project_id,
                        str(batch_item["batch_item_id"]),
                    ),
                )
                if cursor.rowcount != 1:
                    raise AgentConflict("task batch item was bound concurrently")
                connection.execute(
                    """UPDATE agent_v2_task_batches SET status = 'queued',
                        control_version = control_version + 1, updated_at = ?
                    WHERE project_id = ? AND batch_id = ? AND status = 'planned'""",
                    (now, self.project_id, binding[1]),
                )
            if submission is not None:
                cursor = connection.execute(
                    """UPDATE agent_v2_submissions SET status = 'queued', turn_id = ?,
                        worker_id = '', lease_token = '', lease_expires_at = '',
                        error_code = '', error_message = '', updated_at = ?
                    WHERE project_id = ? AND session_id = ? AND submission_id = ?
                      AND lease_token = ? AND status IN ('preparing', 'compacting', 'waiting_predecessor')""",
                    (
                        turn_id, now, self.project_id, session_id, str(submission_id),
                        str(submission_lease_token),
                    ),
                )
                if cursor.rowcount != 1:
                    raise AgentConflict("submission changed before the turn was queued")
            connection.execute(
                "UPDATE agent_v2_sessions SET updated_at = ? WHERE id = ? AND project_id = ?",
                (now, session_id, self.project_id),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
        result = self._turn_row(row)  # type: ignore[assignment]
        if result is not None and recovery_candidate_event is not None:
            result["recovery_candidate_event"] = recovery_candidate_event
        return result  # type: ignore[return-value]

    @staticmethod
    def _submission_public(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
        value = dict(row)
        return {
            "submission_id": str(value.get("submission_id") or ""),
            "session_id": str(value.get("session_id") or ""),
            "request_id": str(value.get("request_id") or ""),
            "status": str(value.get("status") or ""),
            "turn_id": str(value.get("turn_id") or "") or None,
            "preparation_attempt": int(value.get("preparation_attempt") or 1),
            "error_code": str(value.get("error_code") or ""),
            "error_message": str(value.get("error_message") or ""),
            "created_at": str(value.get("created_at") or ""),
            "updated_at": str(value.get("updated_at") or ""),
        }

    @staticmethod
    def _submission_private(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
        value = dict(row)

        def object_field(name: str) -> dict[str, Any]:
            try:
                decoded = json.loads(str(value.get(name) or "{}"))
            except (TypeError, ValueError):
                return {}
            return dict(decoded) if isinstance(decoded, Mapping) else {}

        return {
            **AgentStore._submission_public(value),
            "request_hash": str(value.get("request_hash") or ""),
            "worker_id": str(value.get("worker_id") or ""),
            "lease_token": str(value.get("lease_token") or ""),
            "lease_expires_at": str(value.get("lease_expires_at") or ""),
            "request_payload": object_field("request_payload_json"),
            "scope_snapshot": object_field("scope_snapshot_json"),
            "policy_snapshot": object_field("policy_snapshot_json"),
        }

    def begin_submission(
        self,
        session_id: str,
        *,
        request_id: str,
        request_hash: str,
        worker_id: str,
        request_payload: Mapping[str, Any] | None = None,
        scope_snapshot: Mapping[str, Any] | None = None,
        policy_snapshot: Mapping[str, Any] | None = None,
        lease_seconds: int = 300,
    ) -> tuple[dict[str, Any], bool]:
        session_id = str(session_id or "").strip()
        request_id = str(request_id or "").strip()
        request_hash = str(request_hash or "").strip().lower()
        worker_id = str(worker_id or "").strip()
        if not session_id or not request_id or len(request_id) > 160:
            raise ValueError("session_id and request_id are required")
        if not re.fullmatch(r"[0-9a-f]{64}", request_hash):
            raise ValueError("request_hash must be a SHA-256 digest")
        if not worker_id or len(worker_id) > 200:
            raise ValueError("worker_id is required")
        request_payload = dict(request_payload or {})
        scope_snapshot = dict(scope_snapshot or {})
        policy_snapshot = dict(policy_snapshot or {})
        ensure_payload_within_limit(request_payload)
        request_payload_json = json.dumps(
            request_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        scope_snapshot_json = json.dumps(
            scope_snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        policy_snapshot_json = json.dumps(
            policy_snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        lease_seconds = max(30, min(int(lease_seconds), 900))
        with (
            execution_admission_lock(self.story_store.state_dir),
            self._lock,
            self._connect() as connection,
            self.story_store._connect() as story_connection,
        ):
            connection.execute("BEGIN IMMEDIATE")
            session = connection.execute(
                "SELECT 1 FROM agent_v2_sessions WHERE project_id = ? AND id = ?",
                (self.project_id, session_id),
            ).fetchone()
            if session is None:
                raise KeyError("agent session not found")
            prior = connection.execute(
                """SELECT * FROM agent_v2_submissions
                WHERE project_id = ? AND session_id = ? AND request_id = ?""",
                (self.project_id, session_id, request_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_hash"]) != request_hash:
                    raise AgentConflict("request_id was already used with a different payload")
                now_dt = datetime.now(timezone.utc)
                prior_status = str(prior["status"])
                lease_expires_at = str(prior["lease_expires_at"] or "")
                if (
                    prior_status in {"waiting_predecessor", "preparing", "compacting"}
                    and lease_expires_at
                    and lease_expires_at <= now_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
                ):
                    now = now_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
                    connection.execute(
                        """UPDATE agent_v2_submissions SET status = 'outcome_unknown',
                            worker_id = '', lease_token = '', lease_expires_at = '',
                            error_code = 'preparation_lease_expired',
                            error_message = '准备租约已过期，结果需要确认后重试', updated_at = ?
                        WHERE project_id = ? AND submission_id = ? AND status IN
                          ('waiting_predecessor', 'preparing', 'compacting') AND turn_id IS NULL""",
                        (now, self.project_id, str(prior["submission_id"])),
                    )
                    prior = connection.execute(
                        "SELECT * FROM agent_v2_submissions WHERE project_id = ? AND submission_id = ?",
                        (self.project_id, str(prior["submission_id"])),
                    ).fetchone()
                return self._submission_private(prior), False
            ensure_preparation_capacity(
                connection,
                story_connection,
                project_id=self.project_id,
                session_id=session_id,
            )
            now_dt = datetime.now(timezone.utc)
            now = now_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
            expires_at = (now_dt + timedelta(seconds=lease_seconds)).isoformat(
                timespec="milliseconds"
            ).replace("+00:00", "Z")
            submission_id = self._id("agent_submission")
            lease_token = uuid.uuid4().hex
            connection.execute(
                """INSERT INTO agent_v2_submissions(
                    submission_id, project_id, session_id, request_id, request_hash,
                    status, preparation_attempt, worker_id, lease_token, lease_expires_at,
                    request_payload_json, scope_snapshot_json, policy_snapshot_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'preparing', 1, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    submission_id, self.project_id, session_id, request_id, request_hash,
                    worker_id, lease_token, expires_at, request_payload_json,
                    scope_snapshot_json, policy_snapshot_json, now, now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_submissions WHERE project_id = ? AND submission_id = ?",
                (self.project_id, submission_id),
            ).fetchone()
        return self._submission_private(row), True

    def get_submission(self, session_id: str, request_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM agent_v2_submissions
                WHERE project_id = ? AND session_id = ? AND request_id = ?""",
                (self.project_id, str(session_id), str(request_id)),
            ).fetchone()
        return self._submission_public(row) if row is not None else None

    def get_submission_private(self, session_id: str, request_id: str) -> dict[str, Any] | None:
        """Return an internal preparation record; never serialize this to HTTP."""

        with self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM agent_v2_submissions
                WHERE project_id = ? AND session_id = ? AND request_id = ?""",
                (self.project_id, str(session_id), str(request_id)),
            ).fetchone()
        return self._submission_private(row) if row is not None else None

    def _blocking_submission_predecessor_connection(
        self, connection: sqlite3.Connection, *, session_id: str, request_id: str
    ) -> dict[str, Any] | None:
        current = connection.execute(
            """SELECT rowid FROM agent_v2_submissions
            WHERE project_id = ? AND session_id = ? AND request_id = ?""",
            (self.project_id, str(session_id), str(request_id)),
        ).fetchone()
        if current is None:
            return None
        row = connection.execute(
            """SELECT prior.submission_id, prior.request_id, prior.status,
                      prior.turn_id, turn.status AS turn_status
            FROM agent_v2_submissions AS prior
            LEFT JOIN agent_v2_turns AS turn
              ON turn.project_id = prior.project_id AND turn.id = prior.turn_id
            WHERE prior.project_id = ? AND prior.session_id = ? AND prior.rowid < ?
              AND (
                prior.status IN ('waiting_predecessor', 'preparing', 'compacting', 'outcome_unknown')
                OR (prior.status = 'queued' AND (
                    turn.id IS NULL OR turn.status NOT IN ('succeeded', 'completed', 'failed', 'canceled')
                ))
              )
            ORDER BY prior.rowid
            LIMIT 1""",
            (self.project_id, str(session_id), int(current["rowid"])),
        ).fetchone()
        if row is None:
            return None
        return {
            "submission_id": str(row["submission_id"]),
            "request_id": str(row["request_id"]),
            "status": str(row["status"]),
            "turn_id": str(row["turn_id"] or "") or None,
            "turn_status": str(row["turn_status"] or "") or None,
        }

    def get_blocking_submission_predecessor(
        self, session_id: str, request_id: str
    ) -> dict[str, Any] | None:
        """Return the oldest earlier submission whose preparation or turn is unresolved."""
        with self._lock, self._connect() as connection:
            return self._blocking_submission_predecessor_connection(
                connection, session_id=session_id, request_id=request_id
            )

    def get_submission_wait_state(self, session_id: str, request_id: str) -> dict[str, Any] | None:
        """Read a submission lease and its durable FIFO predecessor from one DB snapshot."""
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM agent_v2_submissions
                WHERE project_id = ? AND session_id = ? AND request_id = ?""",
                (self.project_id, str(session_id), str(request_id)),
            ).fetchone()
            if row is None:
                return None
            predecessor = self._blocking_submission_predecessor_connection(
                connection, session_id=session_id, request_id=request_id
            )
        return {"submission": self._submission_private(row), "predecessor": predecessor}

    def update_submission_phase(
        self,
        submission_id: str,
        *,
        lease_token: str,
        status: str,
        scope_snapshot: Mapping[str, Any] | None = None,
        policy_snapshot: Mapping[str, Any] | None = None,
        lease_seconds: int = 300,
    ) -> dict[str, Any]:
        if status not in {"waiting_predecessor", "preparing", "compacting"}:
            raise ValueError("invalid active submission status")
        lease_seconds = max(30, min(int(lease_seconds), 900))
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        expires_at = (now_dt + timedelta(seconds=lease_seconds)).isoformat(
            timespec="milliseconds"
        ).replace("+00:00", "Z")
        assignments = ["status = ?", "lease_expires_at = ?", "updated_at = ?"]
        values: list[Any] = [status, expires_at, now]
        if scope_snapshot is not None:
            assignments.append("scope_snapshot_json = ?")
            values.append(json.dumps(dict(scope_snapshot), ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        if policy_snapshot is not None:
            assignments.append("policy_snapshot_json = ?")
            values.append(json.dumps(dict(policy_snapshot), ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        values.extend((self.project_id, str(submission_id), str(lease_token)))
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                f"""UPDATE agent_v2_submissions SET {', '.join(assignments)}
                WHERE project_id = ? AND submission_id = ? AND lease_token = ?
                  AND status IN ('waiting_predecessor', 'preparing', 'compacting') AND turn_id IS NULL
                  AND lease_expires_at > ?""",
                [*values, now],
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_submissions WHERE project_id = ? AND submission_id = ?",
                (self.project_id, str(submission_id)),
            ).fetchone()
            if row is None:
                raise KeyError("Agent submission not found")
            if cursor.rowcount != 1:
                raise AgentConflict("submission lease is no longer active")
        return self._submission_public(row)

    def cancel_submission(self, session_id: str, request_id: str) -> dict[str, Any]:
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT * FROM agent_v2_submissions
                WHERE project_id = ? AND session_id = ? AND request_id = ?""",
                (self.project_id, str(session_id), str(request_id)),
            ).fetchone()
            if row is None:
                raise KeyError("Agent submission not found")
            if str(row["status"]) in {"waiting_predecessor", "preparing", "compacting"}:
                connection.execute(
                    """UPDATE agent_v2_submissions SET status = 'canceled', worker_id = '',
                        lease_token = '', lease_expires_at = '', error_code = '', error_message = '',
                        updated_at = ? WHERE project_id = ? AND submission_id = ?
                          AND status IN ('waiting_predecessor', 'preparing', 'compacting')
                          AND turn_id IS NULL""",
                    (now, self.project_id, str(row["submission_id"])),
                )
                row = connection.execute(
                    "SELECT * FROM agent_v2_submissions WHERE project_id = ? AND submission_id = ?",
                    (self.project_id, str(row["submission_id"])),
                ).fetchone()
        return self._submission_public(row)

    def retry_submission(
        self,
        session_id: str,
        request_id: str,
        *,
        worker_id: str,
        lease_seconds: int = 300,
    ) -> tuple[dict[str, Any], bool]:
        worker_id = str(worker_id or "").strip()
        if not worker_id or len(worker_id) > 200:
            raise ValueError("worker_id is required")
        lease_seconds = max(30, min(int(lease_seconds), 900))
        with (
            execution_admission_lock(self.story_store.state_dir),
            self._lock,
            self._connect() as connection,
            self.story_store._connect() as story_connection,
        ):
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT * FROM agent_v2_submissions
                WHERE project_id = ? AND session_id = ? AND request_id = ?""",
                (self.project_id, str(session_id), str(request_id)),
            ).fetchone()
            if row is None:
                raise KeyError("Agent submission not found")
            status = str(row["status"])
            if status == "queued" or status in {"waiting_predecessor", "preparing", "compacting"}:
                return self._submission_private(row), False
            if status not in {"failed", "canceled", "outcome_unknown"} or row["turn_id"] is not None:
                raise AgentConflict("submission is not eligible for preparation retry")
            ensure_preparation_capacity(
                connection,
                story_connection,
                project_id=self.project_id,
                session_id=str(session_id),
            )
            now_dt = datetime.now(timezone.utc)
            now = now_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
            expires_at = (now_dt + timedelta(seconds=lease_seconds)).isoformat(
                timespec="milliseconds"
            ).replace("+00:00", "Z")
            lease_token = uuid.uuid4().hex
            cursor = connection.execute(
                """UPDATE agent_v2_submissions SET status = 'preparing',
                    preparation_attempt = preparation_attempt + 1, worker_id = ?,
                    lease_token = ?, lease_expires_at = ?, error_code = '', error_message = '',
                    updated_at = ?
                WHERE project_id = ? AND submission_id = ? AND status IN ('failed', 'canceled', 'outcome_unknown')
                  AND turn_id IS NULL""",
                (worker_id, lease_token, expires_at, now, self.project_id, str(row["submission_id"])),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("submission changed before preparation retry")
            updated = connection.execute(
                "SELECT * FROM agent_v2_submissions WHERE project_id = ? AND submission_id = ?",
                (self.project_id, str(row["submission_id"])),
            ).fetchone()
        return self._submission_private(updated), True

    def recover_incomplete_submissions(self, *, now: str | None = None) -> int:
        timestamp = now or _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """UPDATE agent_v2_submissions SET status = 'outcome_unknown',
                    worker_id = '', lease_token = '', lease_expires_at = '',
                    error_code = 'preparation_lease_expired',
                    error_message = '准备租约已过期，结果需要确认后重试', updated_at = ?
                WHERE project_id = ? AND status IN ('waiting_predecessor', 'preparing', 'compacting')
                  AND turn_id IS NULL AND lease_expires_at != '' AND lease_expires_at <= ?""",
                (timestamp, self.project_id, timestamp),
            )
        return int(cursor.rowcount or 0)

    def finish_submission(
        self,
        submission_id: str,
        *,
        lease_token: str,
        status: str,
        error_code: str = "",
        error_message: str = "",
    ) -> dict[str, Any]:
        if status not in {"failed", "canceled", "outcome_unknown"}:
            raise ValueError("invalid terminal submission status")
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """UPDATE agent_v2_submissions SET status = ?, worker_id = '', lease_token = '',
                    lease_expires_at = '', error_code = ?, error_message = ?, updated_at = ?
                WHERE project_id = ? AND submission_id = ? AND lease_token = ?
                  AND status IN ('waiting_predecessor', 'preparing', 'compacting') AND turn_id IS NULL
                  AND lease_expires_at > ?""",
                (
                    status, str(error_code)[:120], str(error_message)[:1000], now,
                    self.project_id, str(submission_id), str(lease_token), now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_submissions WHERE project_id = ? AND submission_id = ?",
                (self.project_id, str(submission_id)),
            ).fetchone()
            if row is None:
                raise KeyError("Agent submission not found")
            if cursor.rowcount != 1 and str(row["status"]) != status:
                raise AgentConflict("submission lease is no longer active")
        return self._submission_public(row)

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

    def get_turn(self, turn_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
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
            row = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
        return self._turn_row(row)  # type: ignore[return-value]

    @staticmethod
    def _attempt_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        item = dict(row)
        defaults = {
            "base_history_json": [],
            "result_history_json": [],
            "deferred_results_json": {},
            "config_json": {},
            "decision_json": None,
            "preview_json": {},
            "args_json": {},
        }
        for key, default in defaults.items():
            if key in item:
                item[key.removesuffix("_json")] = _json(item.pop(key), default)
        if "usage_json" in item:
            item["usage"] = _json(item.pop("usage_json"), None)
        return item

    def get_attempt(self, attempt_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, self.project_id),
            ).fetchone()
        return self._attempt_row(row)

    def list_attempts(
        self,
        turn_id: str | None = None,
        *,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        where = ["project_id = ?"]
        values: list[Any] = [self.project_id]
        if turn_id is not None:
            where.append("turn_id = ?")
            values.append(turn_id)
        if status is not None:
            where.append("status = ?")
            values.append(status)
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM agent_v2_attempts WHERE {' AND '.join(where)} ORDER BY created_at, id",
                values,
            ).fetchall()
        return [self._attempt_row(row) for row in rows if row is not None]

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

    @staticmethod
    def _can_regenerate_connection(
        connection: sqlite3.Connection,
        project_id: str,
        turn: sqlite3.Row | Mapping[str, Any],
    ) -> bool:
        """Allow same-turn regeneration only when it cannot repeat durable work."""

        turn_id = str(turn["id"])
        session_id = str(turn["session_id"])
        if str(turn["status"]) != "succeeded":
            return False
        context_value = turn["context_json"] if "context_json" in turn.keys() else turn.get("context", {})
        context = _json(context_value, {}) if not isinstance(context_value, Mapping) else context_value
        if (
            not isinstance(context, Mapping)
            or str(context.get("workflow") or "").strip()
            or any(context.get(key) for key in ("task_id", "batch_id", "item_id"))
            or bool(context.get("recovery_artifact_spec"))
        ):
            return False
        current_attempt_id = str(turn["current_attempt_id"] or "")
        if not current_attempt_id:
            return False
        current_attempt = connection.execute(
            "SELECT 1 FROM agent_v2_attempts WHERE id = ? AND turn_id = ? "
            "AND session_id = ? AND project_id = ? AND status = 'succeeded'",
            (current_attempt_id, turn_id, session_id, project_id),
        ).fetchone()
        if current_attempt is None:
            return False
        later = connection.execute(
            """SELECT 1 FROM agent_v2_turns
            WHERE session_id = ? AND project_id = ?
              AND (created_at > ? OR (created_at = ? AND id > ?))
            LIMIT 1""",
            (session_id, project_id, turn["created_at"], turn["created_at"], turn_id),
        ).fetchone()
        if later is not None:
            return False
        checks = (
            (
                "SELECT 1 FROM agent_v2_events WHERE project_id = ? AND session_id = ? AND turn_id = "
                "? AND type IN ('tool_requested', 'tool_finished', 'approval_required', 'user_question_required') LIMIT 1",
                (project_id, session_id, turn_id),
            ),
            ("SELECT 1 FROM agent_v2_operations WHERE project_id = ? AND turn_id = ? LIMIT 1", (project_id, turn_id)),
            (
                "SELECT 1 FROM agent_v2_interactions WHERE project_id = ? AND session_id = ? AND turn_id = ? LIMIT 1",
                (project_id, session_id, turn_id),
            ),
            ("SELECT 1 FROM agent_v2_artifacts WHERE project_id = ? AND turn_id = ? LIMIT 1", (project_id, turn_id)),
            (
                "SELECT 1 FROM agent_v2_task_batch_items WHERE project_id = ? AND turn_id = ? LIMIT 1",
                (project_id, turn_id),
            ),
            ("SELECT 1 FROM agent_v2_task_sessions WHERE project_id = ? AND session_id = ? LIMIT 1", (project_id, session_id)),
        )
        if any(connection.execute(sql, values).fetchone() is not None for sql, values in checks):
            return False
        return True

    def can_regenerate_turn(self, turn_id: str) -> bool:
        with self._lock, self._connect() as connection:
            turn = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
            return turn is not None and self._can_regenerate_connection(connection, self.project_id, turn)

    def aggregate_usage_for_turn(self, turn_id: str) -> dict[str, Any]:
        """Return an attempt-deduplicated usage projection for one project turn."""
        return _aggregate_attempt_usage(self.list_attempts(turn_id))

    @staticmethod
    def _lease_expiry(seconds: float) -> str:
        return (datetime.now(timezone.utc) + timedelta(seconds=max(1.0, seconds))).isoformat(timespec="microseconds")

    def claim_attempt(
        self,
        attempt_id: str,
        *,
        worker_id: str,
        lease_seconds: float = 60.0,
    ) -> dict[str, Any] | None:
        """Claim one queued attempt with a durable lease and FIFO guard."""

        now = _now()
        token = uuid.uuid4().hex
        expiry = self._lease_expiry(lease_seconds)
        with execution_admission_lock(self.story_store.state_dir), self._lock, self._connect() as connection, self.story_store._connect() as story_connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, self.project_id),
            ).fetchone()
            if attempt is None or str(attempt["status"]) != "queued":
                return None
            if self._attempt_blocked_by_task_batch_control_connection(connection, attempt_id):
                return None
            if not has_execution_slot(
                connection,
                project_id=self.project_id,
                session_id=str(attempt["session_id"]),
                agent_connection=connection,
                story_connection=story_connection,
            ):
                return None
            current_turn = connection.execute(
                "SELECT created_at FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (attempt["turn_id"], self.project_id),
            ).fetchone()
            turn_created_at = str(current_turn["created_at"] if current_turn else attempt["created_at"])
            prior = connection.execute(
                """
                SELECT 1 FROM agent_v2_turns prior
                WHERE prior.session_id = ? AND prior.project_id = ?
                  AND (prior.created_at < ? OR (prior.created_at = ? AND prior.id < ?))
                  AND prior.status IN ('queued', 'running', 'waiting_user')
                LIMIT 1
                """,
                (attempt["session_id"], self.project_id, turn_created_at, turn_created_at, attempt["turn_id"]),
            ).fetchone()
            if prior is not None:
                return None
            cursor = connection.execute(
                """
                UPDATE agent_v2_attempts
                SET status = 'running', worker_id = ?, lease_token = ?, lease_expires_at = ?,
                    started_at = COALESCE(started_at, ?), version = version + 1
                WHERE id = ? AND project_id = ? AND status = 'queued'
                """,
                (worker_id, token, expiry, now, attempt_id, self.project_id),
            )
            if cursor.rowcount != 1:
                return None
            turn_cursor = connection.execute(
                """
                UPDATE agent_v2_turns
                SET status = 'running', current_attempt_id = ?, attempt_count = ?,
                    error_code = NULL, error_message = NULL, version = version + 1, updated_at = ?
                WHERE id = ? AND project_id = ? AND status IN ('queued', 'waiting_user')
                """,
                (attempt_id, attempt["attempt_no"], now, attempt["turn_id"], self.project_id),
            )
            if turn_cursor.rowcount != 1:
                raise AgentConflict("agent turn is no longer claimable")
            row = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, self.project_id),
            ).fetchone()
        return self._attempt_row(row)

    def heartbeat_attempt(
        self,
        attempt_id: str,
        *,
        worker_id: str,
        lease_token: str,
        lease_seconds: float = 60.0,
    ) -> bool:
        now = _now()
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_v2_attempts
                SET lease_expires_at = ?, version = version + 1
                WHERE id = ? AND project_id = ? AND status = 'running'
                  AND worker_id = ? AND lease_token = ? AND lease_expires_at > ?
                """,
                (
                    self._lease_expiry(lease_seconds), attempt_id, self.project_id,
                    worker_id, lease_token, now,
                ),
            )
        return cursor.rowcount == 1

    def is_attempt_lease_valid(self, attempt_id: str, *, worker_id: str, lease_token: str) -> bool:
        with self._lock, self._connect() as connection:
            return self._lease_matches(
                connection,
                attempt_id,
                worker_id=worker_id,
                lease_token=lease_token,
            ) is not None

    def _lease_matches(
        self,
        connection: sqlite3.Connection,
        attempt_id: str,
        *,
        worker_id: str | None,
        lease_token: str | None,
    ) -> sqlite3.Row | None:
        row = connection.execute(
            "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
            (attempt_id, self.project_id),
        ).fetchone()
        if row is None:
            return None
        if worker_id is not None and row["worker_id"] != worker_id:
            return None
        if lease_token is not None and row["lease_token"] != lease_token:
            return None
        if row["status"] == "running":
            lease_expires_at = row["lease_expires_at"]
            if not lease_expires_at or lease_expires_at <= _now():
                return None
        return row

    def save_attempt_history(
        self,
        attempt_id: str,
        *,
        result_history: list[Any] | None = None,
        deferred_results: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = _now()
        changes: list[str] = []
        values: list[Any] = []
        serialized_history: str | None = None
        if result_history is not None:
            serialized_history = json.dumps(result_history, ensure_ascii=False, separators=(",", ":"))
            changes.append("result_history_json = ?")
            values.append(serialized_history)
        if deferred_results is not None:
            serialized = json.dumps(dict(deferred_results), ensure_ascii=False, separators=(",", ":"))
            if len(serialized) > 40_000:
                raise ValueError("deferred results exceed the storage limit")
            changes.append("deferred_results_json = ?")
            values.append(serialized)
        if not changes:
            row = self.get_attempt(attempt_id)
            if row is None:
                raise KeyError("agent attempt not found")
            return row
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, self.project_id),
            ).fetchone()
            if attempt is None:
                raise KeyError("agent attempt not found")
            if serialized_history is not None:
                existing_history_json = str(attempt["result_history_json"] or "[]")
                snapshot_id = str(attempt["transcript_snapshot_id"] or "")
                if serialized_history != existing_history_json or not snapshot_id:
                    session_id = str(attempt["session_id"])
                    turn_id = str(attempt["turn_id"])
                    self._ensure_legacy_transcript_connection(connection, session_id, created_at=now)
                    transcript_entries = self._attempt_transcript_delta_connection(
                        connection, attempt, result_history or []
                    )
                    self._append_transcript_entries_connection(
                        connection, session_id, transcript_entries, created_at=now
                    )
                    snapshot_id = self._create_transcript_snapshot_connection(
                        connection,
                        session_id,
                        source_turn_id=turn_id,
                        source_attempt_id=attempt_id,
                        created_at=now,
                    )
                changes.append("transcript_snapshot_id = ?")
                values.append(snapshot_id)
            row = connection.execute(
                f"UPDATE agent_v2_attempts SET {', '.join(changes)}, version = version + 1 "
                "WHERE id = ? AND project_id = ? RETURNING *",
                (*values, attempt_id, self.project_id),
            ).fetchone()
            if row is None:
                raise KeyError("agent attempt not found")
        return self._attempt_row(row) or {}

    def drop_queued_turn(self, turn_id: str) -> None:
        """删掉一个还没被领取的 turn/attempt（计划步骤建了产品回合却抢不到执行槽时的清理）。"""

        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT status FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
            if row is None or str(row["status"]) != "queued":
                connection.rollback()
                return
            connection.execute(
                "DELETE FROM agent_v2_attempts WHERE turn_id = ? AND project_id = ?",
                (turn_id, self.project_id),
            )
            connection.execute(
                "DELETE FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            )

    def close_planstep_turn(
        self,
        turn_id: str,
        *,
        status: str,
        text: str = "",
        error_code: str = "",
        error_message: str = "",
    ) -> dict[str, Any] | None:
        """关闭计划步骤的产品回合（planstep 投影）。

        这条回合只用于审批/checkpoint，不参与普通轮次调度；它的终态由计划驱动在
        `_finish_step` 之后写，不依赖 attempt lease。
        """

        if status not in {"succeeded", "failed", "cancelled"}:
            raise ValueError("planstep turn status must be succeeded/failed/cancelled")
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
            if row is None:
                connection.rollback()
                return None
            context = _json(row["context_json"], {}) if "context_json" in row.keys() else {}
            if not isinstance(context, Mapping) or str(context.get("kind") or "") != "planstep":
                connection.rollback()
                return None
            connection.execute(
                "UPDATE agent_v2_turns SET status = ?, pending_json = '', error_code = ?, "
                "error_message = ?, version = version + 1, updated_at = ? WHERE id = ? AND project_id = ?",
                (
                    status,
                    None if status == "succeeded" else str(error_code or ""),
                    None if status == "succeeded" else str(error_message or ""),
                    now,
                    turn_id,
                    self.project_id,
                ),
            )
            attempt_id = str(row["current_attempt_id"] or "")
            if attempt_id:
                connection.execute(
                    "UPDATE agent_v2_attempts SET status = ?, error_code = ?, error_message = ?, "
                    "lease_token = NULL, lease_expires_at = NULL, completed_at = ? "
                    "WHERE id = ? AND project_id = ?",
                    (
                        status,
                        None if status == "succeeded" else str(error_code or ""),
                        None if status == "succeeded" else str(error_message or ""),
                        now,
                        attempt_id,
                        self.project_id,
                    ),
                )
            updated = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
        return self._turn_row(updated) if updated is not None else None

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

        now = _now()
        expiry = self._lease_expiry(expires_in_seconds)
        items = list(pending.get("items") or [])
        if not items or len(items) > MAX_INTERACTION_ITEMS:
            raise ValueError("deferred interaction payload exceeds the item limit")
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
            session_id = str(attempt["session_id"])
            self._ensure_legacy_transcript_connection(connection, session_id, created_at=now)
            transcript_delta = self._attempt_transcript_delta_connection(
                connection, attempt, result_history
            )
            self._append_transcript_entries_connection(
                connection, session_id, transcript_delta, created_at=now
            )
            transcript_snapshot_id = self._create_transcript_snapshot_connection(
                connection,
                session_id,
                source_turn_id=turn_id,
                source_attempt_id=attempt_id,
                created_at=now,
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
                      args_json = excluded.args_json, args_hash = excluded.args_hash,
                      preview_json = excluded.preview_json, kind = excluded.kind,
                      status = 'pending', version = agent_v2_interactions.version + 1,
                      expires_at = excluded.expires_at, decision_json = NULL, resolved_at = NULL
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
            row = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
        turn_value = self._turn_row(row) or {}
        # Keep the historical direct-store return shape (a turn row) while
        # carrying the atomically committed event rows for the service fanout.
        turn_value["events"] = [self._event_row(event) for event in event_rows]
        return turn_value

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

    def get_interaction(self, interaction_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_interactions WHERE id = ? AND project_id = ?",
                (interaction_id, self.project_id),
            ).fetchone()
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
        now = _now()
        with self._lock, self._connect() as connection:
            existing = connection.execute(
                "SELECT * FROM agent_v2_author_confirmations WHERE project_id = ? AND turn_id = ? AND action = ?",
                (self.project_id, turn_id, action),
            ).fetchone()
            if existing is not None and _json(existing["scope_json"], {}) == scope:
                return self._author_confirmation_row(existing) or {}
            confirmation_id = str(existing["id"]) if existing is not None else self._id("agent_confirmation")
            connection.execute(
                """
                INSERT INTO agent_v2_author_confirmations
                (id, project_id, session_id, turn_id, attempt_id, action, scope_json, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)
                ON CONFLICT(project_id, turn_id, action) DO UPDATE SET
                    attempt_id = excluded.attempt_id,
                    scope_json = excluded.scope_json,
                    status = 'active',
                    created_at = excluded.created_at
                """,
                (
                    confirmation_id,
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
                "SELECT * FROM agent_v2_author_confirmations WHERE id = ? AND project_id = ?",
                (confirmation_id, self.project_id),
            ).fetchone()
        return self._author_confirmation_row(row) or {}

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
        return self._author_confirmation_row(row)

    def _close_expired_turn_connection(
        self,
        connection: sqlite3.Connection,
        *,
        turn_id: str,
        now: str,
    ) -> tuple[sqlite3.Row | None, sqlite3.Row | None]:
        """Close a waiting turn after an interaction expiry in one transaction."""

        turn = connection.execute(
            "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
            (turn_id, self.project_id),
        ).fetchone()
        if turn is None or str(turn["status"]) != "waiting_user":
            return turn, None
        attempt_id = str(turn["current_attempt_id"] or "")
        attempt = connection.execute(
            "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
            (attempt_id, self.project_id),
        ).fetchone()
        if attempt is not None and str(attempt["status"]) == "waiting_user":
            connection.execute(
                "UPDATE agent_v2_attempts SET status = 'expired', error_code = 'interaction_expired', error_message = '作者交互已过期。', completed_at = ?, version = version + 1 WHERE id = ? AND project_id = ? AND status = 'waiting_user'",
                (now, attempt_id, self.project_id),
            )
        connection.execute(
            "UPDATE agent_v2_turns SET status = 'expired', error_code = 'interaction_expired', error_message = '作者交互已过期，请重试并重新审批。', pending_json = '', version = version + 1, updated_at = ? WHERE id = ? AND project_id = ? AND status = 'waiting_user'",
            (now, turn_id, self.project_id),
        )
        refreshed_attempt = connection.execute(
            "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
            (attempt_id, self.project_id),
        ).fetchone()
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

        now = _now()
        expired: list[dict[str, Any]] = []
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                "SELECT * FROM agent_v2_interactions WHERE project_id = ? AND status = 'pending' AND expires_at IS NOT NULL AND expires_at <= ? ORDER BY created_at, id",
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
                    connection.execute(
                        "SELECT * FROM agent_v2_interactions WHERE id = ? AND project_id = ?",
                        (interaction["id"], self.project_id),
                    ).fetchone()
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
                    turn = connection.execute(
                        "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                        (turn_id, self.project_id),
                    ).fetchone()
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
            now = _now()
            cursor = connection.execute(
                "UPDATE agent_v2_interactions SET status = 'stale', version = version + 1, resolved_at = COALESCE(resolved_at, ?) WHERE id = ? AND project_id = ? AND status IN ('pending', 'resolved')",
                (now, interaction["id"], self.project_id),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("agent interaction changed before stale update")
            refreshed = self._interaction_row(
                connection.execute(
                    "SELECT * FROM agent_v2_interactions WHERE id = ? AND project_id = ?",
                    (interaction["id"], self.project_id),
                ).fetchone()
            ) or interaction
            self._mark_pending_item_connection(
                connection,
                turn_id=turn_id,
                interaction=refreshed,
                status="stale",
            )
            attempt_id = str(refreshed.get("resume_attempt_id") or refreshed.get("attempt_id") or "")
            attempt = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, self.project_id),
            ).fetchone()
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
                _now(),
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

        turn = connection.execute(
            "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
            (turn_id, self.project_id),
        ).fetchone()
        if turn is None:
            raise KeyError("agent turn not found")

        # Idempotency is scoped to this interaction. A turn can contain
        # several sequential question/approval pauses, so an older
        # ``approval_resume`` attempt must not block a new one.
        existing_resume_id = str(interaction.get("resume_attempt_id") or "")
        if existing_resume_id:
            existing_resume = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (existing_resume_id, self.project_id),
            ).fetchone()
            if existing_resume is not None:
                return self._attempt_row(existing_resume) or {}

        previous_attempt_id = str(turn["current_attempt_id"] or interaction.get("attempt_id") or "")
        previous_attempt = connection.execute(
            "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
            (previous_attempt_id, self.project_id),
        ).fetchone()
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
        connection.execute(
            "UPDATE agent_v2_task_batch_items SET attempt_id = ?, run_id = ?, updated_at = ? "
            "WHERE project_id = ? AND turn_id = ?",
            (resume_id, resume_run_id, now, self.project_id, turn_id),
        )
        resume_row = connection.execute(
            "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
            (resume_id, self.project_id),
        ).fetchone()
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

        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            clauses = ["turn_id = ?", "project_id = ?"]
            values: list[Any] = [turn_id, self.project_id]
            if interaction_id:
                clauses.append("id = ?")
                values.append(interaction_id)
            elif tool_call_id:
                clauses.append("tool_call_id = ?")
                values.append(tool_call_id)
            else:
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
                connection.execute(
                    "SELECT * FROM agent_v2_interactions WHERE id = ? AND project_id = ?",
                    (interaction["id"], self.project_id),
                ).fetchone()
            ) or {}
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

        now = _now()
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
            self._ensure_legacy_transcript_connection(connection, session_id, created_at=now)
            transcript_delta = self._attempt_transcript_delta_connection(
                connection, attempt, result_history
            )
            self._append_transcript_entries_connection(
                connection, session_id, transcript_delta, created_at=now
            )
            transcript_snapshot_id = self._create_transcript_snapshot_connection(
                connection,
                session_id,
                source_turn_id=turn_id,
                source_attempt_id=attempt_id,
                created_at=now,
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
            row = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
        return {
            "turn": self._turn_row(row),
            "event": self._event_row(event),
            "assistant_event": self._event_row(assistant_event) if assistant_event is not None else None,
            "artifact": artifact_pair[0] if artifact_pair else None,
            "artifact_event": self._event_row(artifact_pair[1]) if artifact_pair else None,
        }

    # ── 成果（artifact）：T15 的暂存、查询与修订 ─────────────────────────────

    @staticmethod
    def _artifact_dict(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item.pop("rowid", None)
        item["source_manifest"] = _json(item.pop("source_manifest_json", "{}"), {})
        item["applied_result"] = _json(item.pop("applied_result_json", "{}"), {})
        item["content"] = item.pop("content_text", "")
        item["incomplete"] = bool(item.get("incomplete"))
        # Where the bytes are and which bytes they are: T16 reads through this ref and
        # must be able to prove the body it applies is the one the author reviewed.
        item["content_ref"] = f"sha256:{item['content_sha256']}"
        # `applicable` is derived, never stored: a discarded or superseded object must
        # not stay applicable because some column still says staged, and text with no
        # bound target has nothing to be applied *to*.
        item["applicable"] = (
            item["status"] == "staged"
            and not item["incomplete"]
            and bool(item["target_document_id"] or item["target_chapter_id"])
        )
        return item

    def _stage_artifact_connection(
        self,
        connection: sqlite3.Connection,
        *,
        session_id: str,
        turn_id: str,
        attempt_id: str,
        run_id: str,
        content: str,
        spec: Mapping[str, Any],
        created_at: str,
        incomplete: bool = False,
        event_type: str = "artifact_staged",
    ) -> tuple[dict[str, Any], sqlite3.Row]:
        body = str(content or "")
        if len(body) > MAX_ARTIFACT_CONTENT_CHARS:
            raise ValueError("artifact content exceeds the Agent response limit")
        kind = str(spec.get("kind") or "").strip()
        if not _ARTIFACT_KIND_RE.match(kind):
            raise ValueError("artifact kind must be a lowercase token")
        artifact_id = f"{ARTIFACT_ID_PREFIX}{uuid.uuid4().hex}"
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        title = _optional_text(spec.get("title"), 200) or _artifact_title(body)
        target_document_id = _optional_text(spec.get("target_document_id"), 128)
        target_chapter_id = _optional_text(spec.get("target_chapter_id"), 128)
        base_fingerprint = _optional_text(spec.get("base_fingerprint"), 128)
        manifest = spec.get("source_manifest") if isinstance(spec.get("source_manifest"), Mapping) else {}
        if not body.strip():
            raise ValueError("artifact content is empty")
        if incomplete and isinstance(manifest.get("recovery"), Mapping):
            self._prune_recovery_candidate_history_connection(
                connection, created_at=created_at
            )
        # Only target-bound work supersedes: two plain answers in one session are both
        # things the author asked for, and hiding the older one would lose a real answer.
        if target_document_id or target_chapter_id:
            connection.execute(
                "UPDATE agent_v2_artifacts SET status = 'superseded', updated_at = ? "
                "WHERE project_id = ? AND session_id = ? AND kind = ? AND status = 'staged' "
                "AND COALESCE(target_document_id, '') = ? AND COALESCE(target_chapter_id, '') = ? "
                "AND incomplete = 0",
                (
                    created_at,
                    self.project_id,
                    session_id,
                    kind,
                    target_document_id or "",
                    target_chapter_id or "",
                ),
            )
        connection.execute(
            """
            INSERT INTO agent_v2_artifacts (
                artifact_id, project_id, session_id, turn_id, attempt_id, kind, title,
                artifact_version, target_document_id, target_chapter_id, base_fingerprint,
                content_text, content_sha256, content_chars, source_manifest_json, status,
                incomplete, applied_operation_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, 'staged', ?, NULL, ?, ?)
            """,
            (
                artifact_id, self.project_id, session_id, turn_id, attempt_id, kind, title,
                target_document_id, target_chapter_id, base_fingerprint,
                body, digest, len(body),
                json.dumps(dict(manifest or {}), ensure_ascii=False, separators=(",", ":")),
                1 if incomplete else 0, created_at, created_at,
            ),
        )
        stored = connection.execute(
            _ARTIFACT_SELECT_SQL + " WHERE artifact.project_id = ? AND artifact.artifact_id = ?",
            (self.project_id, artifact_id),
        ).fetchone()
        event = self._append_event_connection(
            connection,
            session_id,
            turn_id=turn_id,
            run_id=run_id,
            attempt_id=attempt_id,
            event_type=event_type,
            status="running",
            payload={
                "artifact_id": artifact_id,
                "kind": kind,
                "title": title,
                "artifact_version": 1,
                "status": "staged",
                "incomplete": bool(incomplete),
                "content_chars": len(body),
                "content_sha256": digest,
            },
            created_at=created_at,
        )
        return self._artifact_dict(stored), event

    def stage_plan_step_output(
        self,
        *,
        session_id: str,
        plan_id: str,
        step_id: str,
        binding_id: str,
        run_id: str,
        content: str,
        title: str,
        kind: str = "plan_step_output",
        source_manifest: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """HUP-06：把一次 Plan Step 的终稿存成**作者可读**的待审产物。

        复用已有的 artifact 存储与 `artifact_staged` 事件；产物的 owner 是一个
        `planstep_*` 执行回合（同一个 binding 固定同一个 turn id），所以
        `GET /agent/sessions/{session}/artifacts` 能直接读到，而不需要第二套产物 API。
        产物仍是 `staged`，不会被当成正典写入，也不会被"生成结束"冒充成已采用。
        """

        body = str(content or "")
        if not body.strip():
            raise ValueError("a plan step output needs non-empty content")
        digest_id = hashlib.sha256(str(binding_id).encode("utf-8")).hexdigest()[:24]
        turn_id = f"planstep_{digest_id}"
        request_id = f"plan:{plan_id}:{step_id}:{binding_id}"
        created_at = _now()
        spec = {
            "kind": kind,
            "title": title,
            "source_manifest": dict(source_manifest or {}),
        }
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """SELECT * FROM agent_v2_artifacts
                WHERE project_id = ? AND turn_id = ? AND kind = ? ORDER BY created_at DESC LIMIT 1""",
                (self.project_id, turn_id, spec["kind"]),
            ).fetchone()
            if existing is not None:
                # 同一个 binding 只有一份产物：恢复重放读回已提交的那一份，不再造第二份。
                return self._artifact_dict(existing)
            if connection.execute(
                "SELECT 1 FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone() is None:
                connection.execute(
                    """INSERT INTO agent_v2_turns (
                        id, session_id, project_id, request_id, prompt, context_json,
                        provider, model, status, assistant_text, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, '{}', '', '', 'succeeded', ?, ?, ?)""",
                    (
                        turn_id,
                        session_id,
                        self.project_id,
                        request_id,
                        title,
                        body,
                        created_at,
                        created_at,
                    ),
                )
            stored, _event = self._stage_artifact_connection(
                connection,
                session_id=session_id,
                turn_id=turn_id,
                attempt_id="",
                run_id=run_id,
                content=body,
                spec=spec,
                created_at=created_at,
            )
            return stored

    def get_artifact(self, artifact_id: str, *, session_id: str | None = None) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                _ARTIFACT_SELECT_SQL + " WHERE artifact.project_id = ? AND artifact.artifact_id = ?",
                (self.project_id, artifact_id),
            ).fetchone()
            if row is None:
                return None
            stored = self._artifact_dict(row)
            if session_id is not None and stored["session_id"] != session_id:
                # Answer exactly as a row that never existed would: a session id must
                # not become a way to probe whether another session holds a given id.
                return None
            return stored

    def list_artifact_revision_history(self, artifact_id: str, *, limit: int = 100) -> dict[str, Any]:
        """Return a bounded audit trail of artifact versions without old bodies."""
        size = max(1, min(int(limit), 100))
        with self._connect() as connection:
            artifact = connection.execute(
                "SELECT session_id, turn_id FROM agent_v2_artifacts "
                "WHERE project_id = ? AND artifact_id = ?",
                (self.project_id, artifact_id),
            ).fetchone()
            if artifact is None:
                raise KeyError("artifact not found")
            rows = connection.execute(
                """SELECT sequence, type, status, payload_json, created_at
                FROM agent_v2_events
                WHERE project_id = ? AND session_id = ? AND turn_id = ?
                  AND type IN ('artifact_staged', 'artifact_revised', 'artifact_applied')
                  AND json_valid(payload_json)
                  AND json_extract(payload_json, '$.artifact_id') = ?
                ORDER BY sequence DESC LIMIT ?""",
                (
                    self.project_id,
                    str(artifact["session_id"]),
                    str(artifact["turn_id"]),
                    artifact_id,
                    size + 1,
                ),
            ).fetchall()
        truncated = len(rows) > size
        events: list[dict[str, Any]] = []
        for row in reversed(rows[:size]):
            payload = _json(row["payload_json"], {})
            if not isinstance(payload, Mapping):
                continue
            events.append(
                {
                    "sequence": int(row["sequence"]),
                    "type": str(row["type"]),
                    "artifact_version": int(payload.get("artifact_version") or 0),
                    "status": str(payload.get("status") or row["status"] or ""),
                    "content_sha256": str(payload.get("content_sha256") or "") or None,
                    "content_chars": payload.get("content_chars")
                    if isinstance(payload.get("content_chars"), int)
                    else None,
                    "parent_artifact_id": str(payload.get("parent_artifact_id") or "") or None,
                    "created_at": str(row["created_at"]),
                }
            )
        return {"revision_history": events, "revision_history_truncated": truncated}

    def put_tool_output(
        self,
        *,
        session_id: str,
        content: bytes,
        media_type: str = "text/plain",
        source_call_id: str = "",
        source_tool_name: str = "",
        turn_id: str = "",
        child: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """C4：把一份工具结果**原文**按内容寻址存下来（同会话同内容只存一份）。

        内容寻址是包的硬要求（引用必须是 `sha256:…`）：同一份字节在同会话里重复存不会产生第二行，
        于是同一个 ref 永远指向同一份内容。返回形状与包的 `ArtifactRef` 字段一一对应。

        RB02：同一次事务里记一条**签发/授权** owner：父侧（`child=None`）记 `session`，孩子侧记
        `child` + child run / attempt / call / 工具名 / 范围指纹 / 来源版本。原文与授权要么都落、
        要么都不落 —— 不能出现"有引用却没有签发记录"的中间态。
        """

        payload = bytes(content)
        digest = hashlib.sha256(payload).hexdigest()
        artifact_id = f"sha256:{digest}"
        text_length = len(payload.decode("utf-8", errors="replace"))
        child_scope = dict(child or {})
        owner_kind = "child" if child_scope else "session"
        owner_id = str(child_scope.get("child_run_id") or "") if child_scope else str(session_id)
        moment = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT OR IGNORE INTO agent_v2_tool_outputs(
                       artifact_id, project_id, session_id, turn_id, content, media_type,
                       content_sha256, byte_length, char_length, source_call_id, source_tool_name, created_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    artifact_id,
                    self.project_id,
                    str(session_id),
                    str(turn_id or ""),
                    payload,
                    str(media_type or "text/plain"),
                    digest,
                    len(payload),
                    text_length,
                    str(source_call_id or ""),
                    str(source_tool_name or ""),
                    moment,
                ),
            )
            connection.execute(
                """INSERT OR IGNORE INTO agent_v2_child_artifact_grants(
                       project_id, session_id, artifact_id, owner_kind, owner_id, child_run_id,
                       attempt_id, call_id, tool_name, scope_fingerprint, source_version,
                       char_length, created_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.project_id,
                    str(session_id),
                    artifact_id,
                    owner_kind,
                    owner_id,
                    str(child_scope.get("child_run_id") or ""),
                    str(child_scope.get("attempt_id") or ""),
                    str(child_scope.get("call_id") or source_call_id or ""),
                    str(child_scope.get("tool_name") or source_tool_name or ""),
                    str(child_scope.get("scope_fingerprint") or ""),
                    str(child_scope.get("source_version") or ""),
                    text_length,
                    moment,
                ),
            )
        return {
            "artifact_id": artifact_id,
            "byte_length": len(payload),
            "char_length": text_length,
            "media_type": str(media_type or "text/plain"),
            "source_call_id": str(source_call_id or ""),
            "source_tool_name": str(source_tool_name or ""),
        }

    def resolve_tool_output_grant(
        self,
        session_id: str,
        artifact_id: str,
        *,
        child_run_id: str = "",
        scope_fingerprint: str = "",
    ) -> dict[str, Any] | None:
        """这条引用在**这次的读主体**下是不是签发过的（RB02 的唯一授权判定）。

        读主体的种类只有两种，而且区分是结构性的：

        * 孩子（`child_run_id` 非空）：必须有一条属于**这一个孩子**的 `child` 签发记录，且记录的
          范围指纹与孩子**当前**的持久范围指纹一致（POV 收窄/换版本后旧引用失效）；
        * 父/会话（`child_run_id` 为空）：必须有一条 `session` 签发记录 —— 同一 session 里有这条
          字节不等于父任务可以读它。

        返回签发记录（含来源 attempt/call/tool/版本），或 `None`。
        """

        with self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM agent_v2_child_artifact_grants
                WHERE project_id = ? AND session_id = ? AND artifact_id = ?
                  AND owner_kind = ? AND owner_id = ?""",
                (
                    self.project_id,
                    str(session_id),
                    str(artifact_id),
                    "child" if str(child_run_id or "") else "session",
                    str(child_run_id or session_id),
                ),
            ).fetchone()
        if row is None:
            return None
        grant = dict(row)
        if str(child_run_id or ""):
            current = str((self.get_child_run(str(child_run_id)) or {}).get("scope_fingerprint") or "")
            recorded = str(grant.get("scope_fingerprint") or "")
            # 范围变了，旧引用就不再可信：宁可让模型收到"读不到"，也不拿旧范围的结果给新范围作证。
            if recorded and current and recorded != current:
                return None
        return grant

    def get_tool_output(
        self, session_id: str, artifact_id: str, *, child_run_id: str = "", scope_fingerprint: str = ""
    ) -> bytes | None:
        """C4：读回原文；**先过授权**，再按项目与会话隔离（跨项目/跨会话/未授权都是"不存在"）。"""

        if self.resolve_tool_output_grant(
            session_id, artifact_id, child_run_id=child_run_id, scope_fingerprint=scope_fingerprint
        ) is None:
            return None
        with self._connect() as connection:
            row = connection.execute(
                "SELECT content FROM agent_v2_tool_outputs "
                "WHERE project_id = ? AND session_id = ? AND artifact_id = ?",
                (self.project_id, str(session_id), str(artifact_id)),
            ).fetchone()
        if row is None:
            return None
        return bytes(row[0])

    def holds_tool_output(
        self, session_id: str, artifact_id: str, *, child_run_id: str = "", scope_fingerprint: str = ""
    ) -> bool:
        """C4：`get_tool_output` 会不会读出内容（便宜的那一半）——同样先过授权。"""

        if self.resolve_tool_output_grant(
            session_id, artifact_id, child_run_id=child_run_id, scope_fingerprint=scope_fingerprint
        ) is None:
            return False
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM agent_v2_tool_outputs "
                "WHERE project_id = ? AND session_id = ? AND artifact_id = ?",
                (self.project_id, str(session_id), str(artifact_id)),
            ).fetchone()
        return row is not None

    def list_artifacts(
        self,
        session_id: str,
        *,
        limit: int = 20,
        cursor: str | None = None,
        kind: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """Summaries only, in the order the author produced them."""
        size = max(1, min(int(limit), 100))
        if status is not None and status not in ARTIFACT_STATUSES:
            raise ValueError("invalid artifact status")
        after = _decode_artifact_cursor(cursor) if cursor else 0
        clauses = ["artifact.project_id = ?", "artifact.session_id = ?", "artifact.rowid > ?"]
        params: list[Any] = [self.project_id, session_id, after]
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        if status:
            clauses.append("status = ?")
            params.append(status)
        with self._connect() as connection:
            rows = connection.execute(
                _ARTIFACT_SELECT_SQL + " WHERE "
                + " AND ".join(clauses)
                + " ORDER BY artifact.rowid ASC LIMIT ?",
                (*params, size + 1),
            ).fetchall()
        page = rows[:size]
        return {
            "artifacts": [
                {key: value for key, value in self._artifact_dict(row).items() if key not in {"content", "rowid"}}
                for row in page
            ],
            "next_cursor": _encode_artifact_cursor(int(page[-1]["rowid"])) if len(rows) > size and page else None,
            "has_more": len(rows) > size,
        }

    def list_project_artifacts(self, *, limit: int = 100, cursor: str | None = None) -> dict[str, Any]:
        """Recent summaries for author-picked lineage sources within this project."""
        size = max(1, min(int(limit), 100))
        before = _decode_artifact_cursor(cursor) if cursor else None
        clauses = ["artifact.project_id = ?"]
        params: list[Any] = [self.project_id]
        if before is not None:
            clauses.append("artifact.rowid < ?")
            params.append(before)
        with self._connect() as connection:
            rows = connection.execute(
                _ARTIFACT_SELECT_SQL + " WHERE "
                + " AND ".join(clauses)
                + " ORDER BY artifact.rowid DESC LIMIT ?",
                (*params, size + 1),
            ).fetchall()
        page = rows[:size]
        return {
            "artifacts": [
                {
                    key: value
                    for key, value in self._artifact_dict(row).items()
                    if key not in {"content", "rowid"}
                }
                for row in page
            ],
            "next_cursor": _encode_artifact_cursor(int(page[-1]["rowid"])) if len(rows) > size and page else None,
            "has_more": len(rows) > size,
        }

    def mark_artifact_applied(
        self,
        artifact_id: str,
        *,
        operation_id: str,
        expected_artifact_version: int,
        result: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Record that the reviewed bytes reached the workspace, and say so durably.

        Only this method and the apply path can move a row to `applied`; a PATCH cannot
        claim a write that never happened.
        """
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                _ARTIFACT_SELECT_SQL + " WHERE artifact.project_id = ? AND artifact.artifact_id = ?",
                (self.project_id, artifact_id),
            ).fetchone()
            if row is None:
                raise KeyError("artifact not found")
            current = self._artifact_dict(row)
            if int(expected_artifact_version) != int(current["artifact_version"]):
                raise AgentConflict("artifact version changed under the apply")
            if current["status"] != "staged":
                raise AgentConflict(f"artifact is {current['status']}, not staged")
            connection.execute(
                "UPDATE agent_v2_artifacts SET status = 'applied', applied_operation_id = ?, "
                "applied_result_json = ?, "
                "target_document_id = COALESCE(?, target_document_id), updated_at = ? "
                "WHERE project_id = ? AND artifact_id = ?",
                (
                    operation_id,
                    json.dumps(
                        {
                            key: result[key]
                            for key in (
                                "operation_id", "document_id", "path", "content_fingerprint",
                                "chapter_id", "chapter_revision_id", "status", "replayed",
                            )
                            if key in result
                        },
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                    result.get("document_id"),
                    now,
                    self.project_id,
                    artifact_id,
                ),
            )
            updated = connection.execute(
                _ARTIFACT_SELECT_SQL + " WHERE artifact.project_id = ? AND artifact.artifact_id = ?",
                (self.project_id, artifact_id),
            ).fetchone()
            event = self._append_event_connection(
                connection,
                str(updated["session_id"]),
                turn_id=str(updated["turn_id"]),
                run_id=str(result.get("run_id") or ""),
                attempt_id=str(updated["attempt_id"]),
                event_type="artifact_applied",
                status="succeeded",
                payload={
                    "artifact_id": artifact_id,
                    "artifact_version": int(updated["artifact_version"]),
                    "operation_id": operation_id,
                    "path": str(result.get("path") or ""),
                    "document_id": result.get("document_id"),
                    "content_sha256": updated["content_sha256"],
                    "replayed": bool(result.get("replayed")),
                },
                created_at=now,
            )
        applied = self._artifact_dict(updated)
        applied["events"] = [self._event_row(event)]
        return applied

    def revise_artifact(
        self,
        artifact_id: str,
        *,
        expected_artifact_version: int,
        patch: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Author-side revision of a staged object, guarded by its own version.

        Re-binding the target or the base fingerprint is what makes an earlier approval
        stop covering this text; T16 re-reads the bytes it is about to write.
        """
        fields = {
            "title", "content", "kind", "target_document_id", "target_chapter_id",
            "base_fingerprint", "source_manifest", "status", "parent_artifact_id",
        }
        unknown = set(patch) - fields
        if unknown:
            raise ValueError(f"unsupported artifact fields: {sorted(unknown)}")
        if not patch:
            raise ValueError("nothing to change")
        status = patch.get("status")
        # `staged` and `discarded` are the only states an author may put a candidate
        # into: `superseded` is the store's own judgement about which version of a
        # target stands, and `applied` may only be written by the path that actually
        # changed the file — otherwise the UI could report a write that never happened.
        if status is not None and status not in {"staged", "discarded"}:
            raise ValueError("invalid artifact status")
        if "content" in patch:
            body = str(patch.get("content") or "")
            if not body.strip():
                raise ValueError("artifact content is empty")
            if len(body) > MAX_ARTIFACT_CONTENT_CHARS:
                raise ValueError("artifact content exceeds the Agent response limit")
        if "kind" in patch and not _ARTIFACT_KIND_RE.match(str(patch.get("kind") or "").strip()):
            raise ValueError("artifact kind must be a lowercase token")

        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                _ARTIFACT_SELECT_SQL + " WHERE artifact.project_id = ? AND artifact.artifact_id = ?",
                (self.project_id, artifact_id),
            ).fetchone()
            if row is None:
                raise KeyError("artifact not found")
            current = self._artifact_dict(row)
            if (
                current["incomplete"]
                and current["status"] == "discarded"
                and dict(patch) == {"status": "discarded"}
            ):
                return {**current, "events": []}
            if current["incomplete"] and dict(patch) == {"status": "discarded"}:
                manifest = current.get("source_manifest")
                recovery = manifest.get("recovery") if isinstance(manifest, Mapping) else None
                if isinstance(recovery, Mapping) and str(recovery.get("resolution_state") or "") == "continued":
                    raise AgentConflict("recovery candidate has already been continued")
            if current["incomplete"] and dict(patch) != {"status": "discarded"}:
                raise AgentConflict("incomplete recovery candidate is read-only; it may only be discarded")
            if current["status"] not in ARTIFACT_EDITABLE_STATUSES:
                raise AgentConflict("artifact is no longer editable")
            if int(expected_artifact_version) != int(current["artifact_version"]):
                raise AgentConflict(
                    f"artifact version {expected_artifact_version} is not the current "
                    f"{current['artifact_version']}"
                )
            proposed = {
                "title": current["title"], "kind": current["kind"], "content": current["content"],
                "target_document_id": current["target_document_id"],
                "target_chapter_id": current["target_chapter_id"],
                "base_fingerprint": current["base_fingerprint"], "status": current["status"],
                "parent_artifact_id": current["parent_artifact_id"],
            }
            for key in ("title", "kind", "content", "target_document_id", "target_chapter_id", "base_fingerprint"):
                if key in patch:
                    proposed[key] = (
                        _optional_text(patch[key], 128)
                        if key.startswith("target") or key == "base_fingerprint"
                        else str(patch[key]).strip()[:200]
                        if key == "title"
                        else str(patch[key])
                    )
            if "parent_artifact_id" in patch:
                proposed["parent_artifact_id"] = _optional_text(patch["parent_artifact_id"], 160)
            if status is not None:
                proposed["status"] = str(status)
            parent_artifact_id = proposed["parent_artifact_id"]
            if parent_artifact_id:
                if parent_artifact_id == artifact_id:
                    raise AgentConflict("artifact lineage cycle")
                parent = connection.execute(
                    "SELECT parent_artifact_id FROM agent_v2_artifacts "
                    "WHERE project_id = ? AND artifact_id = ?",
                    (self.project_id, parent_artifact_id),
                ).fetchone()
                if parent is None:
                    raise KeyError("artifact parent not found")
                visited: set[str] = set()
                ancestor_id: str | None = parent_artifact_id
                while ancestor_id:
                    if ancestor_id == artifact_id or ancestor_id in visited:
                        raise AgentConflict("artifact lineage cycle")
                    visited.add(ancestor_id)
                    ancestor = connection.execute(
                        "SELECT parent_artifact_id FROM agent_v2_artifacts "
                        "WHERE project_id = ? AND artifact_id = ?",
                        (self.project_id, ancestor_id),
                    ).fetchone()
                    if ancestor is None:
                        break
                    ancestor_id = str(ancestor["parent_artifact_id"] or "") or None
            if all(proposed[key] == current[key] for key in proposed) and (
                "source_manifest" not in patch
                or dict(patch.get("source_manifest") or {}) == dict(current["source_manifest"])
            ):
                raise ValueError("nothing to change")

            body = proposed["content"]
            digest = (
                hashlib.sha256(body.encode("utf-8")).hexdigest()
                if "content" in patch
                else current["content_sha256"]
            )
            manifest = (
                dict(patch["source_manifest"])
                if isinstance(patch.get("source_manifest"), Mapping)
                else dict(current["source_manifest"])
            )
            if current["incomplete"] and proposed["status"] == "discarded":
                recovery = manifest.get("recovery")
                recovery = dict(recovery) if isinstance(recovery, Mapping) else {}
                recovery["resolution_state"] = "discarded"
                manifest["recovery"] = recovery
            connection.execute(
                "UPDATE agent_v2_artifacts SET title = ?, kind = ?, content_text = ?, "
                "content_sha256 = ?, content_chars = ?, target_document_id = ?, "
                "target_chapter_id = ?, base_fingerprint = ?, source_manifest_json = ?, "
                "parent_artifact_id = ?, "
                "status = ?, artifact_version = artifact_version + 1, updated_at = ? "
                "WHERE project_id = ? AND artifact_id = ? AND artifact_version = ?",
                (
                    proposed["title"] or _artifact_title(body),
                    proposed["kind"],
                    body,
                    digest,
                    len(body),
                    proposed["target_document_id"],
                    proposed["target_chapter_id"],
                    proposed["base_fingerprint"],
                    json.dumps(manifest, ensure_ascii=False, separators=(",", ":")),
                    proposed["parent_artifact_id"],
                    proposed["status"],
                    now,
                    self.project_id,
                    artifact_id,
                    int(expected_artifact_version),
                ),
            )
            updated = connection.execute(
                _ARTIFACT_SELECT_SQL + " WHERE artifact.project_id = ? AND artifact.artifact_id = ?",
                (self.project_id, artifact_id),
            ).fetchone()
            revision_event = self._append_event_connection(
                connection,
                str(updated["session_id"]),
                turn_id=str(updated["turn_id"]),
                run_id="",
                attempt_id=str(updated["attempt_id"]),
                event_type="artifact_revised",
                status="running",
                payload={
                    "artifact_id": artifact_id,
                    "artifact_version": int(updated["artifact_version"]),
                    "status": str(updated["status"]),
                    "content_sha256": digest,
                    "content_chars": len(body),
                    "parent_artifact_id": updated["parent_artifact_id"],
                },
                created_at=now,
            )
        # Same idiom as the interaction paths: the caller publishes what the
        # transaction produced, so a published event can never precede the row.
        revised = self._artifact_dict(updated)
        revised["events"] = [self._event_row(revision_event)]
        return revised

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
        now = _now()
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
                session_id = str(attempt["session_id"])
                turn_id = str(attempt["turn_id"])
                self._ensure_legacy_transcript_connection(connection, session_id, created_at=now)
                transcript_delta = self._attempt_transcript_delta_connection(
                    connection, attempt, result_history
                )
                self._append_transcript_entries_connection(
                    connection, session_id, transcript_delta, created_at=now
                )
                transcript_snapshot_id = self._create_transcript_snapshot_connection(
                    connection,
                    session_id,
                    source_turn_id=turn_id,
                    source_attempt_id=attempt_id,
                    created_at=now,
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
                connection.execute(
                    "UPDATE agent_v2_interactions SET status = 'canceled', version = version + 1, resolved_at = COALESCE(resolved_at, ?) WHERE turn_id = ? AND project_id = ? AND status = 'pending'",
                    (now, attempt["turn_id"], self.project_id),
                )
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
            row = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (attempt["turn_id"], self.project_id),
            ).fetchone()
        return {
            "turn": self._turn_row(row),
            "event": self._event_row(event),
            "artifact": artifact_pair[0] if artifact_pair else None,
            "artifact_event": self._event_row(artifact_pair[1]) if artifact_pair else None,
        }

    def cancel_attempt(self, attempt_id: str, *, reason: str = "已取消") -> dict[str, Any]:
        """Apply a durable cancel to queued/waiting work or request it for running work."""

        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, self.project_id),
            ).fetchone()
            if attempt is None:
                raise KeyError("agent attempt not found")
            status = str(attempt["status"])
            if status == "running":
                if int(attempt["cancel_requested"] or 0):
                    row = connection.execute(
                        "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                        (attempt["turn_id"], self.project_id),
                    ).fetchone()
                    return {
                        "turn": self._turn_row(row),
                        "attempt": self._attempt_row(attempt),
                        "event": None,
                        "requested": True,
                    }
                cursor = connection.execute(
                    "UPDATE agent_v2_attempts SET cancel_requested = 1, version = version + 1 WHERE id = ? AND project_id = ? AND status = 'running' AND cancel_requested = 0",
                    (attempt_id, self.project_id),
                )
                if cursor.rowcount != 1:
                    raise AgentConflict("agent attempt changed before cancellation")
                event = self._append_event_connection(
                    connection,
                    str(attempt["session_id"]),
                    turn_id=str(attempt["turn_id"]),
                    run_id=str(attempt["run_id"]),
                    attempt_id=attempt_id,
                    event_type="run_cancel_requested",
                    status="running",
                    payload={},
                    created_at=now,
                )
                row = connection.execute(
                    "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                    (attempt["turn_id"], self.project_id),
                ).fetchone()
                return {
                    "turn": self._turn_row(row),
                    "attempt": self._attempt_row(
                        connection.execute(
                            "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                            (attempt_id, self.project_id),
                        ).fetchone()
                    ),
                    "event": self._event_row(event),
                    "requested": True,
                }
            if status in HANDED_OFF_ATTEMPT_STATUSES:
                # 批准已经把这一笔交接给下一个 attempt 了：取消它不是冲突，也不是第二次决定，
                # 而是什么都不做。真正的取消对象是那个 resume attempt。
                row = connection.execute(
                    "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                    (attempt["turn_id"], self.project_id),
                ).fetchone()
                return {
                    "turn": self._turn_row(row),
                    "attempt": self._attempt_row(attempt),
                    "event": None,
                    "requested": False,
                }
            if status in ATTEMPT_TERMINAL_STATUSES:
                row = connection.execute(
                    "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                    (attempt["turn_id"], self.project_id),
                ).fetchone()
                return {"turn": self._turn_row(row), "attempt": self._attempt_row(attempt), "event": None}
            if status not in {"queued", "waiting_user"}:
                raise AgentConflict("agent attempt cannot be canceled from its current state")
            assert_attempt_transition(status, "canceled")
            cursor = connection.execute(
                "UPDATE agent_v2_attempts SET status = 'canceled', cancel_requested = 1, error_code = 'canceled', error_message = ?, completed_at = ?, lease_token = NULL, lease_expires_at = NULL, version = version + 1 WHERE id = ? AND project_id = ? AND status IN ('queued', 'waiting_user')",
                (reason, now, attempt_id, self.project_id),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("agent attempt changed before cancellation")
            connection.execute(
                "UPDATE agent_v2_interactions SET status = 'canceled', version = version + 1, resolved_at = COALESCE(resolved_at, ?) WHERE turn_id = ? AND project_id = ? AND status = 'pending'",
                (now, attempt["turn_id"], self.project_id),
            )
            turn_cursor = connection.execute(
                "UPDATE agent_v2_turns SET status = 'canceled', error_code = 'canceled', error_message = ?, pending_json = '', version = version + 1, updated_at = ? WHERE id = ? AND project_id = ? AND current_attempt_id = ? AND status IN ('queued', 'waiting_user')",
                (reason, now, attempt["turn_id"], self.project_id, attempt_id),
            )
            if turn_cursor.rowcount != 1:
                raise AgentConflict("agent turn changed before cancellation")
            event = self._append_event_connection(
                connection,
                str(attempt["session_id"]),
                turn_id=str(attempt["turn_id"]),
                run_id=str(attempt["run_id"]),
                attempt_id=attempt_id,
                event_type="run_canceled",
                status="canceled",
                payload={"message": reason},
                created_at=now,
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (attempt["turn_id"], self.project_id),
            ).fetchone()
            refreshed_attempt = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, self.project_id),
            ).fetchone()
        return {
            "turn": self._turn_row(row),
            "attempt": self._attempt_row(refreshed_attempt),
            "event": self._event_row(event),
            "requested": False,
        }

    def is_cancel_requested(self, attempt_id: str, *, worker_id: str, lease_token: str) -> bool:
        with self._lock, self._connect() as connection:
            row = self._lease_matches(
                connection,
                attempt_id,
                worker_id=worker_id,
                lease_token=lease_token,
            )
        return bool(row is not None and int(row["cancel_requested"] or 0))

    def create_retry_attempt(
        self,
        turn_id: str,
        *,
        trigger: str = "retry",
        retry_config: Mapping[str, Any] | None = None,
        return_created: bool = False,
    ) -> dict[str, Any]:
        """Create a retry or guarded regeneration, optionally reporting idempotent reuse."""

        now = _now()
        with execution_admission_lock(self.story_store.state_dir), self._lock, self._connect() as connection, self.story_store._connect() as story_connection:
            connection.execute("BEGIN IMMEDIATE")
            turn = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
            if turn is None:
                raise KeyError("agent turn not found")
            session = connection.execute(
                "SELECT authorization_mode FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (turn["session_id"], self.project_id),
            ).fetchone()
            later = connection.execute(
                "SELECT 1 FROM agent_v2_turns WHERE session_id = ? AND project_id = ? AND (created_at > ? OR (created_at = ? AND id > ?)) LIMIT 1",
                (turn["session_id"], self.project_id, turn["created_at"], turn["created_at"], turn_id),
            ).fetchone()
            if later is not None:
                raise AgentConflict("only the latest turn in a session can be retried")
            existing = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE turn_id = ? AND project_id = ? AND status = 'queued' LIMIT 1",
                (turn_id, self.project_id),
            ).fetchone()
            if existing is not None:
                if str(existing["trigger"]) in {"retry", "retry_continue", "approval_resume", "regenerate"}:
                    attempt = self._attempt_row(existing) or {}
                    if return_created:
                        attempt["_created"] = False
                    return attempt
                connection.execute(
                    "UPDATE agent_v2_attempts SET status = 'canceled', completed_at = ?, error_code = 'canceled', error_message = '已取消', version = version + 1 WHERE id = ? AND status = 'queued'",
                    (now, existing["id"]),
                )
            if str(trigger) == "regenerate":
                if not self._can_regenerate_connection(connection, self.project_id, turn):
                    raise AgentConflict(
                        "regenerate_not_safe: only the latest plain successful answer without tools, "
                        "artifacts, or task bindings can be regenerated"
                    )
            elif str(turn["status"]) not in {"failed", "canceled", "expired", "outcome_unknown"}:
                raise AgentConflict("only terminal Agent turns can be retried")
            last = connection.execute(
                "SELECT COALESCE(MAX(attempt_no), 0) AS attempt_no FROM agent_v2_attempts WHERE turn_id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
            attempt_no = int(last["attempt_no"] if last else 0) + 1
            attempt_id = self._id("agent_attempt")
            run_id = self._id("agent_run")
            previous_attempt = connection.execute(
                "SELECT id, config_json, base_history_json, result_history_json FROM agent_v2_attempts WHERE turn_id = ? AND project_id = ? ORDER BY attempt_no DESC LIMIT 1",
                (turn_id, self.project_id),
            ).fetchone()
            config = _json(previous_attempt["config_json"] if previous_attempt else "{}", {})
            # 作者显式重试是「按现在的配置再跑一次」，不是「拿那份已经退休的配置重放」。
            # 服务层在这里递进当前配置：不递的话，队列闸
            # `ai._refuse_if_provider_config_drifted` 会用「Agent provider configuration
            # changed; please retry」把每一次重试都拒掉 —— 一条重试永远满足不了的指令。
            config.update(dict(retry_config or {}))
            # A retry is a new execution attempt.  The history snapshot stays the
            # one this turn was built on, but the authorization grant is taken
            # from the current session so a user who switched to ``full`` can
            # retry a failed turn without inheriting stale ``ask`` behavior.
            if session is not None:
                config["authorization_mode"] = normalize_authorization_mode(session["authorization_mode"])
            if str(trigger) == "regenerate" and previous_attempt is not None:
                # Re-run the same prompt against the transcript that preceded the
                # original request. The completed assistant answer must not enter
                # its own regeneration context.
                base_history_value = _json(previous_attempt["base_history_json"], [])
            elif str(trigger) == "retry_continue" and previous_attempt is not None:
                base_history_value = _json(previous_attempt["result_history_json"], [])
                if not base_history_value:
                    base_history_value = _json(turn["message_history_json"], [])
                # A provider ERROR/ABORTED assistant frame is a failed request,
                # not an instruction to replay. Keep the preceding user/tool
                # transcript so the next provider call continues after the
                # durable results without resubmitting the original request.
                if base_history_value:
                    tail = base_history_value[-1]
                    if (
                        isinstance(tail, Mapping)
                        and str(tail.get("role") or "") == "assistant"
                        and str(tail.get("stop_reason") or "").lower() in {"error", "aborted"}
                    ):
                        base_history_value = base_history_value[:-1]
            else:
                base_history_value = _json(turn["message_history_json"], [])
            # 作者从没回答过的那一笔（卡过期或被取消、且没落下决定），不许以「已回答」的形状
            # 进入重试那一跑 —— 占位是挂起时写给续跑当锚点的，作者不回答了它就是假记录。
            unanswered_rows = connection.execute(
                "SELECT tool_call_id FROM agent_v2_interactions"
                " WHERE turn_id = ? AND project_id = ? AND status IN ('expired', 'canceled')"
                " AND (decision_json IS NULL OR decision_json = '' OR decision_json = '{}' OR decision_json = 'null')",
                (turn_id, self.project_id),
            ).fetchall()
            base_history_value = _mark_unanswered_tool_results(
                base_history_value, {str(row["tool_call_id"]) for row in unanswered_rows}
            )
            base_history_json = json.dumps(
                base_history_value, ensure_ascii=False, separators=(",", ":")
            )
            source_kind = (
                "attempt_base"
                if str(trigger) == "regenerate"
                else "attempt_result"
                if str(trigger) == "retry_continue"
                else "turn_history"
            )
            ensure_payload_within_limit(
                {
                    "prompt": str(turn["prompt"] or ""),
                    "context": _json(turn["context_json"], {}),
                    "config": config,
                    # The retry attempt persists the complete source history in
                    # base_history_json. Queue admission carries only its stable
                    # lineage and digest; transcript bytes are not queue control
                    # payload and must not hit the unrelated 512 KiB guard.
                    "base_history_ref": {
                        "project_id": self.project_id,
                        "session_id": str(turn["session_id"]),
                        "turn_id": str(turn_id),
                        "source_attempt_id": (
                            str(previous_attempt["id"]) if previous_attempt is not None else None
                        ),
                        "source_kind": source_kind,
                        "messages_sha256": hashlib.sha256(
                            base_history_json.encode("utf-8")
                        ).hexdigest(),
                        "message_count": len(base_history_value),
                    },
                }
            )
            self._ensure_recovery_work_capacity_connection(connection, additional_turns=1)
            ensure_queue_capacity(
                connection,
                project_id=self.project_id,
                session_id=str(turn["session_id"]),
                agent_connection=connection,
                story_connection=story_connection,
            )
            deferred_results: dict[str, Any] = {}
            latest_interaction = connection.execute(
                "SELECT attempt_id FROM agent_v2_interactions WHERE turn_id = ? AND project_id = ? AND status = 'resolved' ORDER BY created_at DESC, id DESC LIMIT 1",
                (turn_id, self.project_id),
            ).fetchone()
            source_attempt_id = str(latest_interaction["attempt_id"] if latest_interaction else "")
            source_histories = (
                [
                    _json(previous_attempt["result_history_json"], []),
                    _json(previous_attempt["base_history_json"], []),
                ]
                if previous_attempt
                else []
            )
            if source_attempt_id and any(history == base_history_value for history in source_histories):
                decision_rows = connection.execute(
                    "SELECT tool_call_id, decision_json FROM agent_v2_interactions WHERE turn_id = ? AND project_id = ? AND attempt_id = ? AND status = 'resolved' ORDER BY created_at, id",
                    (turn_id, self.project_id, source_attempt_id),
                ).fetchall()
                deferred_results = {
                    str(item["tool_call_id"]): _json(item["decision_json"], {})
                    for item in decision_rows
                }
            # `_schedule_turn` 从回合行读 provider/model/reasoning 三件再传给运行时，
            # 所以换配置的重试必须把这三列一起抬到当前值 —— 只改 attempt 的 config 会
            # 留下「设置按新、运行参数按旧」的分裂。
            connection.execute(
                "UPDATE agent_v2_turns SET status = 'queued', assistant_text = '', pending_json = '', error_code = NULL, error_message = NULL, provider = ?, model = ?, reasoning_effort = ?, current_attempt_id = ?, attempt_count = ?, version = version + 1, updated_at = ? WHERE id = ? AND project_id = ? AND version = ?",
                (
                    str(config.get("provider") or turn["provider"] or ""),
                    str(config.get("model") or turn["model"] or ""),
                    str(config.get("reasoning_effort") or turn["reasoning_effort"] or "none"),
                    attempt_id,
                    attempt_no,
                    now,
                    turn_id,
                    self.project_id,
                    turn["version"],
                ),
            )
            connection.execute(
                "INSERT INTO agent_v2_attempts "
                "(id, project_id, session_id, turn_id, run_id, attempt_no, trigger, retry_of_attempt_id, "
                "status, base_history_json, deferred_results_json, config_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?)",
                (
                    attempt_id,
                    self.project_id,
                    turn["session_id"],
                    turn_id,
                    run_id,
                    attempt_no,
                    trigger,
                    str(previous_attempt["id"]) if previous_attempt is not None else None,
                    base_history_json,
                    json.dumps(deferred_results, ensure_ascii=False, separators=(",", ":")),
                    json.dumps(config, ensure_ascii=False, separators=(",", ":")),
                    now,
                ),
            )
            connection.execute(
                "UPDATE agent_v2_task_batch_items SET attempt_id = ?, run_id = ?, updated_at = ? "
                "WHERE project_id = ? AND turn_id = ?",
                (attempt_id, run_id, now, self.project_id, turn_id),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, self.project_id),
            ).fetchone()
        attempt = self._attempt_row(row) or {}
        if return_created:
            attempt["_created"] = True
        return attempt

    # -- 只读子任务：父子关系与预算预留（HA05 首版） --------------------------------
    #
    # 作者 2026-07-17 定的语义：模型或作者显式委派只读分析，**服务端**创建父子关系；只允许一层；
    # 预算从父任务额度里预留。存储层因此只要三件事：同一 (parent_task_id, spawn_identity) 幂等、
    # 预留额度可汇总、状态迁移带 CAS（另一个 worker 不能把同一条孩子推两次）。

    @staticmethod
    def _child_run_row(row: sqlite3.Row | None) -> dict[str, Any]:
        if row is None:
            return {}
        item = dict(row)
        for key in ("material_refs_json", "tools_json", "dropped_tools_json"):
            item[key.removesuffix("_json")] = _json(item.pop(key), [])
        item["dependency_tools"] = _json(item.pop("dependency_tools_json", None), {})
        item["result_schema"] = _json(item.pop("result_schema_json"), {})
        item["scope_fact"] = _json(item.pop("scope_fact_json", None), None)
        item["result"] = _json(item.pop("result_json", None), None)
        item["result_source"] = _json(item.pop("result_source_json", None), None)
        item["result_version"] = _json(item.pop("result_version_json", None), None)
        return item

    @staticmethod
    def _child_attempt_row(row: sqlite3.Row | None) -> dict[str, Any]:
        """一次领取的独立执行对象：lease/fencing、自己的 history/checkpoint 与用量。"""

        if row is None:
            return {}
        item = dict(row)
        for key in ("usage_json", "history_json", "checkpoint_json"):
            item[key.removesuffix("_json")] = _json(item.pop(key), None)
        return item

    def _child_run_id_for(self, run_id: str) -> str:
        return str(run_id or f"childrun_{uuid.uuid4().hex}")

    def register_child_run(
        self,
        *,
        child_run_id: str,
        parent_turn_id: str,
        parent_attempt_id: str,
        parent_run_id: str,
        parent_task_id: str,
        spawn_identity: str,
        call_id: str,
        instruction: str,
        profile: str = "readonly-analysis",
        model_action_id: str = "",
        material_refs: Sequence[str] = (),
        tools: Sequence[str] = (),
        dropped_tools: Sequence[str] = (),
        result_schema: Mapping[str, Any] | None = None,
        budget_unit: str = "model_requests",
        budget_reserved: float = 0.0,
        depth: int = 1,
        scope_fact: Mapping[str, Any] | None = None,
        budget_requested: float | None = None,
        root_task_id: str = "",
        deadline_at: str = "",
        run_id: str = "",
    ) -> tuple[dict[str, Any], bool]:
        """Record one child delegation. Same (parent task, spawn identity) → the same child.

        返回 ``(row, created)``：`created=False` 表示这是一次**重复启动**，调用方应当复用已有孩子
        （拿回已写下的预算预留与状态），而不是再跑一遍。身份对不上（同一个 spawn identity 却是
        另一次调用）直接拒绝，避免把一次委派读成另一次的结果。

        真正的实现在 `register_child_run_admitted`：查重、行为参数一致、名额/额度判定与插入必须同处
        一个事务 —— 进程内锁证明不了多 worker 正确。
        """

        row, created, refused, reason = self.register_child_run_admitted(
            child_run_id=child_run_id,
            parent_turn_id=parent_turn_id,
            parent_attempt_id=parent_attempt_id,
            parent_run_id=parent_run_id,
            parent_task_id=parent_task_id,
            spawn_identity=spawn_identity,
            call_id=call_id,
            instruction=instruction,
            profile=profile,
            model_action_id=model_action_id,
            material_refs=material_refs,
            tools=tools,
            dropped_tools=dropped_tools,
            result_schema=result_schema,
            budget_unit=budget_unit,
            budget_reserved=budget_reserved,
            budget_requested=budget_requested,
            depth=depth,
            scope_fact=scope_fact,
            root_task_id=root_task_id,
            deadline_at=deadline_at,
            run_id=run_id,
        )
        if refused:  # pragma: no cover - 不带限额时不会产生拒绝
            raise AgentConflict(f"{refused}: {reason}")
        return row, created

    def register_child_run_admitted(
        self,
        *,
        child_run_id: str,
        parent_turn_id: str,
        parent_attempt_id: str,
        parent_run_id: str,
        parent_task_id: str,
        spawn_identity: str,
        call_id: str,
        instruction: str,
        profile: str = "readonly-analysis",
        model_action_id: str = "",
        material_refs: Sequence[str] = (),
        tools: Sequence[str] = (),
        dropped_tools: Sequence[str] = (),
        #: RB02：服务端自动装配的依赖工具与其机器可读来源理由（读回依赖）。
        dependency_tools: Mapping[str, str] | None = None,
        result_schema: Mapping[str, Any] | None = None,
        budget_unit: str = "model_requests",
        budget_reserved: float = 0.0,
        budget_requested: float | None = None,
        depth: int = 1,
        scope_fact: Mapping[str, Any] | None = None,
        max_children: int | None = None,
        parent_budget: float | None = None,
        root_task_id: str = "",
        deadline_at: str = "",
        run_id: str = "",
        root_budget_limit: float = DEFAULT_ROOT_REQUEST_LIMIT,
    ) -> tuple[dict[str, Any], bool, str, str]:
        """**原子准入**：查重 → 行为参数一致 → 名额/额度 → 插入，全在一个 `BEGIN IMMEDIATE` 里。

        返回 ``(row, created, refused_code, reason)``：`created=False` 且 ``refused_code == ""``
        表示这是同一次委派的重放（拿回已有孩子）；有名目时表示「确实要新增，但准入不通过」。

        两条纪律写在实现里：查重排在限额**前面**（同一个 spawn 身份就是同一次委派，额度被消费/释放
        之后重放它仍然是同一次）；名额与额度判定必须与插入在同一个事务里（跨连接/进程同时争最后一格
        时只有一个能进）。行为参数的一致性用**原始请求**的额度比，不比「已批准/已预留」那一格。
        """

        material_json = json.dumps([str(item) for item in material_refs], ensure_ascii=False)
        tools_json = json.dumps([str(item) for item in tools], ensure_ascii=False)
        dropped_json = json.dumps([str(item) for item in dropped_tools], ensure_ascii=False)
        dependency_json = json.dumps(
            {str(key): str(value) for key, value in (dependency_tools or {}).items()},
            ensure_ascii=False, sort_keys=True,
        )
        schema_json = json.dumps(dict(result_schema or {}), ensure_ascii=False, sort_keys=True)
        # HR01：服务端范围事实随孩子一起落库。它由调用方从**父任务快照**算出（模型参数碰不到），
        # 指纹单独存一列，重复委派时拿它做一致性检查。
        scope_json = (
            json.dumps(dict(scope_fact), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            if scope_fact
            else ""
        )
        scope_digest = str((scope_fact or {}).get("fingerprint") or "")
        requested_amount = float(budget_reserved if budget_requested is None else budget_requested)
        wanted = float(budget_reserved)
        # SA01a：子运行是独立持久对象。run id 只属于它自己（不拼父 id）；根绑定与绝对期限
        # 随关系行一起落库，重放拿回的就是同一条。
        child_run_id = str(child_run_id)
        wanted_run_id = str(run_id or f"childrun_{uuid.uuid4().hex}")
        wanted_root = str(root_task_id or parent_task_id)
        wanted_deadline = str(deadline_at or "")
        now = _now()
        wanted_identity = {
            "call_id": str(call_id),
            "model_action_id": str(model_action_id),
            "instruction": str(instruction),
            "tools": tools_json,
            "material_refs": material_json,
            "budget_requested": round(requested_amount, 6),
            "scope_fact": scope_digest,
        }
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND parent_task_id = ? "
                "AND spawn_identity = ?",
                (self.project_id, str(parent_task_id), str(spawn_identity)),
            ).fetchone()
            if existing is not None:
                self._assert_child_identity_matches(existing, wanted_identity)
                return self._child_run_row(existing), False, "", ""
            if max_children is not None:
                count = int(
                    connection.execute(
                        "SELECT COUNT(*) FROM agent_v2_child_runs "
                        "WHERE project_id = ? AND parent_task_id = ?",
                        (self.project_id, str(parent_task_id)),
                    ).fetchone()[0]
                    or 0
                )
                if count >= int(max_children):
                    return (
                        {},
                        False,
                        "too-many-children-for-parent",
                        f"父任务已有的孩子数达到上限 {int(max_children)}",
                    )
            if parent_budget is not None:
                already = float(
                    connection.execute(
                        "SELECT COALESCE(SUM(budget_reserved), 0) FROM agent_v2_child_runs "
                        "WHERE project_id = ? AND parent_task_id = ?",
                        (self.project_id, str(parent_task_id)),
                    ).fetchone()[0]
                    or 0.0
                )
                if already + wanted > float(parent_budget):
                    return (
                        {},
                        False,
                        "parent-budget-insufficient",
                        f"父任务剩余额度不足：剩 {float(parent_budget)}、已预留 {already}、这次要 {wanted}",
                    )
            # SA01c：孩子的额度是**从根余额划拨**的一份预留；它必须与名额/身份/关系行同一个事务
            # （两个进程争最后一格时只能有一个能进）。重放已经在上面拿回同一孩子，不会重复预留。
            if wanted_root and wanted > 0:
                budget_row, _, _ = self._budget_connection_row(
                    connection, wanted_root, unit=str(budget_unit), limit=root_budget_limit
                )
                available = (
                    float(budget_row["limit_amount"])
                    - float(budget_row["used"])
                    - float(budget_row["outstanding_reserved"])
                )
                if wanted > available + 1e-9:
                    return (
                        {},
                        False,
                        "root-budget-insufficient",
                        f"根任务额度不足：可用 {round(max(0.0, available), 6)}、这次要 {wanted}",
                    )
                grant_id = f"grant:{wanted_root}:{spawn_identity}"
                connection.execute(
                    """INSERT INTO agent_v2_budget_reservations
                    (reservation_id, project_id, root_task_id, task_id, unit, amount, state,
                     settled_amount, dispatch_identity, note, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'reserved', NULL, ?, '', ?, ?)
                    ON CONFLICT(project_id, dispatch_identity) DO NOTHING""",
                    (
                        grant_id, self.project_id, wanted_root, str(parent_task_id),
                        str(budget_unit), wanted, f"grant:{spawn_identity}", now, now,
                    ),
                )
                inserted_grant = connection.execute(
                    "SELECT reservation_id FROM agent_v2_budget_reservations "
                    "WHERE project_id = ? AND reservation_id = ?",
                    (self.project_id, grant_id),
                ).fetchone()
                if inserted_grant is not None:
                    connection.execute(
                        "UPDATE agent_v2_root_budgets SET outstanding_reserved = outstanding_reserved + ?, "
                        "updated_at = ? WHERE project_id = ? AND root_task_id = ? AND unit = ?",
                        (wanted, now, self.project_id, wanted_root, str(budget_unit)),
                    )
            inserted = connection.execute(
                """INSERT INTO agent_v2_child_runs
                (child_run_id, project_id, parent_turn_id, parent_attempt_id, parent_run_id,
                 parent_task_id, spawn_identity, call_id, model_action_id, profile, depth, status,
                 instruction, material_refs_json, tools_json, dropped_tools_json, result_schema_json,
                 dependency_tools_json,
                 scope_fact_json, scope_fingerprint, budget_requested,
                 budget_unit, budget_reserved, budget_used, run_id, root_task_id, deadline_at,
                 policy_version, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'planned', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        0, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, parent_task_id, spawn_identity) DO NOTHING""",
                (
                    child_run_id, self.project_id, parent_turn_id, parent_attempt_id, parent_run_id,
                    parent_task_id, spawn_identity, call_id, model_action_id, profile, int(depth),
                    instruction, material_json, tools_json, dropped_json, schema_json,
                    dependency_json,
                    scope_json, scope_digest, requested_amount,
                    budget_unit, wanted, wanted_run_id, wanted_root, wanted_deadline,
                    CHILD_POLICY_VERSION, now, now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND parent_task_id = ? "
                "AND spawn_identity = ?",
                (self.project_id, str(parent_task_id), str(spawn_identity)),
            ).fetchone()
            # 「是不是这一次插入的」只能看 INSERT 的行数：调用方每次都会生成一个新 child_run_id，
            # 用 id 相等去判会把「复用了已有孩子」误判成「刚创建」（重复委派于是又跑一遍）。
            created = int(inserted.rowcount or 0) == 1
            if row is not None and not created:
                self._assert_child_identity_matches(row, wanted_identity)
        return self._child_run_row(row), created, "", ""

    @staticmethod
    def _assert_child_identity_matches(row: sqlite3.Row, wanted: Mapping[str, Any]) -> None:
        """同一个 spawn 身份必须是同一次委派：行为参数任何一格不同都直接冲突，不复用结果。"""

        actual = {
            "call_id": str(row["call_id"]),
            "model_action_id": str(row["model_action_id"]),
            "instruction": str(row["instruction"]),
            "tools": str(row["tools_json"]),
            "material_refs": str(row["material_refs_json"]),
            "budget_requested": round(float(row["budget_requested"] or 0.0), 6),
            "scope_fact": str(row["scope_fingerprint"] or ""),
        }
        mismatched = [label for label, value in wanted.items() if actual[label] != value]
        if mismatched:
            raise AgentConflict("child delegation identity conflict: " + ", ".join(mismatched))

    def get_child_run(self, child_run_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
        return self._child_run_row(row) if row is not None else None

    def get_child_run_by_spawn(self, parent_task_id: str, spawn_identity: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND parent_task_id = ? "
                "AND spawn_identity = ?",
                (self.project_id, str(parent_task_id), str(spawn_identity)),
            ).fetchone()
        return self._child_run_row(row) if row is not None else None

    #: 子任务/attempt 的终态集合（`outcome_unknown` 是终态，不是「等会再跑」）。
    CHILD_TERMINAL_STATUSES = ("succeeded", "failed", "cancelled", "outcome_unknown")

    def list_pending_child_runs(self, *, limit: int = 4) -> list[dict[str, Any]]:
        """还等着被执行的孩子（`planned`），最老的先来。

        走到「准备重做」那一步的孤儿由 `list_claimable_child_runs` 负责；这个入口只给
        「还没人领过」的看，免得把 `running` 当成可重领状态。
        """

        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND status = 'planned' "
                "ORDER BY created_at, child_run_id LIMIT ?",
                (self.project_id, int(limit)),
            ).fetchall()
        return [self._child_run_row(row) for row in rows]

    def list_claimable_child_runs(
        self, *, limit: int = 4, orphan_grace_seconds: float = 300.0, now: str | None = None
    ) -> list[dict[str, Any]]:
        """可以拿去领取的孩子：`planned`，或者 **lease 已过期**的 `running`。

        为什么不用 `updated_at` 单独判定：时间戳只说明「很久没动」，不说明旧 worker 真的停了。
        所以重领一个失联 attempt 的前提是 lease 过期（显式证据）；没有 attempt 的旧格式行只作为
        过渡：过了宽限期后，它们的重做仍会走「同 child 新 attempt + 旧 attempt 记未知」。
        """

        moment = str(now or _now())
        cutoff = (
            datetime.now(timezone.utc) - timedelta(seconds=max(0.0, float(orphan_grace_seconds)))
        ).isoformat(timespec="microseconds")
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """SELECT run.* FROM agent_v2_child_runs AS run
                LEFT JOIN agent_v2_child_attempts AS attempt
                  ON attempt.project_id = run.project_id
                 AND attempt.attempt_id = run.current_attempt_id
                WHERE run.project_id = ? AND (
                    run.status = 'planned'
                    OR (run.status = 'running' AND run.current_attempt_id = '' AND run.updated_at < ?)
                    OR (run.status = 'running' AND attempt.status = 'running'
                        AND attempt.lease_expires_at <> '' AND attempt.lease_expires_at <= ?)
                )
                ORDER BY run.created_at, run.child_run_id LIMIT ?""",
                (self.project_id, cutoff, moment, int(limit)),
            ).fetchall()
        return [self._child_run_row(row) for row in rows]

    def get_child_attempt(self, attempt_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, str(attempt_id)),
            ).fetchone()
        return self._child_attempt_row(row) if row is not None else None

    @staticmethod
    def _unknown_attempt_reconcile(previous: sqlite3.Row) -> tuple[dict[str, Any], float]:
        """失联 attempt 的账：回 `(要写回的 usage, 需要补进 child 账的差额)`。

        口径：`model_requests` 是这个 attempt 自己报过的量，`charged_requests` 是派发前逐次
        占用过的量；真实消耗取两者的较大者。差额补进 `child_runs.budget_used`，已经占用过的
        部分不重复计。
        """

        try:
            reported = _json(previous["usage_json"], {}) or {}
        except Exception:  # noqa: BLE001 - 坏格式按「没报过」处理
            reported = {}
        reported = dict(reported) if isinstance(reported, Mapping) else {}
        spent = float(reported.get("model_requests") or 0.0)
        charged = float(reported.get("charged_requests") or 0.0)
        if spent > charged:
            reported["charged_requests"] = spent
        reported["unknown_attempt"] = 1
        return reported, max(0.0, spent - charged)

    def list_child_attempts(self, child_run_id: str) -> list[dict[str, Any]]:
        """这一条 child 的全部 attempt（按 attempt_no 升序）——每次领取都是新的一行。"""

        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND child_run_id = ? "
                "ORDER BY attempt_no, attempt_id",
                (self.project_id, str(child_run_id)),
            ).fetchall()
        return [self._child_attempt_row(row) for row in rows]

    # -- RB01：子运行的完整原始历史归档 ---------------------------------------------

    def append_child_transcript_entries(
        self,
        child_run_id: str,
        *,
        attempt_id: str,
        worker_id: str,
        lease_token: str,
        entries: Sequence[Mapping[str, Any]],
        complete: bool | None = None,
        incomplete_reason: str = "",
    ) -> dict[str, Any]:
        """把这一次 attempt 的消息**增量**写进它自己的归档（owner = child run + attempt）。

    四条约束，全在同一个事务里：

    * **fencing**：只有这一条 attempt 的当前 lease 主人能写，且 run 的 current attempt 还是它 ——
      旧 worker 的迟到 append 撞上 `AgentConflict`，不污染新 attempt；
    * **幂等**：`entry_id` 在同一个 owner 内唯一；同 id 同内容不重复写、不重复推进 head，
      同 id 不同内容直接拒（原始记录被不同内容复用）；
    * **分块**：大消息切块存（与父侧同一份 `_normalize_transcript_entry`），head 逐条链式推进；
    * **完整性显式**：`complete=True` 才把 `archive_complete` 置 1；不传就不动这一格（表示"还在写"）。

    返回本次追加后的 head 事实（`appended_count` 为 0 且 head 未变表示重放）。
    """

        created_at = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, str(attempt_id)),
            ).fetchone()
            if attempt is None or str(attempt["child_run_id"]) != str(child_run_id):
                raise AgentConflict("child attempt does not exist for this archive")
            run = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
            if run is None:
                raise AgentConflict("child run does not exist for this archive")
            lease_holder = (
                str(attempt["worker_id"]) == str(worker_id)
                and str(attempt["lease_token"]) == str(lease_token)
            )
            current_attempt = str(run["current_attempt_id"] or "") == str(attempt_id)
            if entries and not (lease_holder and current_attempt):
                # 旧 worker / 旧 attempt 的迟到 append 一律到这里被拒 —— 归档不能被别人追加。
                # 终态与归档是**两笔**独立的持久事实（归档先、终态后），所以这里不看 attempt 的
                # 终态：取消/失联的 attempt 取消前已经拿到的消息仍然应当如实归档（那正是故障审计
                # 要看的）。无限追加由租约与 entry id 幂等两层兜住。
                raise AgentConflict("child archive is not writable by this writer")
            normalized: dict[str, dict[str, Any]] = {}
            for entry in entries:
                item = self._normalize_transcript_entry(entry)
                previous = normalized.get(item["entry_id"])
                if previous is not None and previous["payload_sha256"] != item["payload_sha256"]:
                    raise AgentConflict("原始记录 ID 已被不同内容使用")
                normalized[item["entry_id"]] = item
            revision = int(attempt["archive_head_revision"] or 0)
            sequence = int(attempt["archive_committed_sequence"] or 0)
            head_sha256 = str(attempt["archive_head_sha256"] or "")
            entry_count = int(attempt["archive_entry_count"] or 0)
            appended = 0
            for item in normalized.values():
                existing = connection.execute(
                    """SELECT role, tool_call_id, payload_sha256
                    FROM agent_v2_child_transcript_entries
                    WHERE project_id = ? AND child_run_id = ? AND attempt_id = ? AND entry_id = ?""",
                    (self.project_id, str(child_run_id), str(attempt_id), item["entry_id"]),
                ).fetchone()
                if existing is not None:
                    if (
                        str(existing["payload_sha256"]) != item["payload_sha256"]
                        or str(existing["role"]) != item["role"]
                        or (existing["tool_call_id"] or None) != item["tool_call_id"]
                    ):
                        raise AgentConflict("原始记录 ID 已被不同内容使用")
                    continue
                sequence += 1
                connection.execute(
                    """INSERT INTO agent_v2_child_transcript_entries
                    (project_id, child_run_id, attempt_id, entry_id, sequence, source_locator,
                     role, tool_call_id, payload_json, payload_bytes, payload_sha256,
                     chunk_count, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        self.project_id, str(child_run_id), str(attempt_id), item["entry_id"],
                        sequence, item["source_locator"], item["role"], item["tool_call_id"],
                        item["payload_json"], item["payload_bytes"], item["payload_sha256"],
                        item["chunk_count"], created_at,
                    ),
                )
                for chunk_index in range(item["chunk_count"]):
                    start = chunk_index * TRANSCRIPT_CHUNK_BYTES
                    chunk = item["payload"][start : start + TRANSCRIPT_CHUNK_BYTES]
                    connection.execute(
                        """INSERT INTO agent_v2_child_transcript_chunks
                        (project_id, child_run_id, attempt_id, entry_id, chunk_index, payload,
                         payload_bytes, payload_sha256)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            self.project_id, str(child_run_id), str(attempt_id), item["entry_id"],
                            chunk_index, sqlite3.Binary(chunk), len(chunk),
                            hashlib.sha256(chunk).hexdigest(),
                        ),
                    )
                head_sha256 = hashlib.sha256(
                    f"{head_sha256}\n{sequence}\n{item['entry_id']}\n{item['payload_sha256']}".encode("utf-8")
                ).hexdigest()
                entry_count += 1
                appended += 1
            fields = [
                "archive_head_revision = ?",
                "archive_committed_sequence = ?",
                "archive_head_sha256 = ?",
                "archive_entry_count = ?",
                "updated_at = ?",
            ]
            values: list[Any] = [revision + (1 if appended else 0), sequence, head_sha256, entry_count, created_at]
            if complete is not None:
                fields.extend(("archive_complete = ?", "archive_incomplete_reason = ?"))
                values.extend((1 if complete else 0, "" if complete else str(incomplete_reason or "")))
            values.extend((self.project_id, str(attempt_id)))
            cursor = connection.execute(
                f"UPDATE agent_v2_child_attempts SET {', '.join(fields)} "
                "WHERE project_id = ? AND attempt_id = ?",
                values,
            )
            if cursor.rowcount == 0:
                raise AgentConflict("child attempt disappeared under this archive writer")
        return {
            "appended_count": appended,
            "entry_count": entry_count,
            "head_revision": revision + (1 if appended else 0),
            "committed_sequence": sequence,
            "head_sha256": head_sha256,
        }

    def list_child_transcript_entries(
        self,
        child_run_id: str,
        *,
        attempt_id: str = "",
        after_sequence: int = 0,
        limit: int = 0,
    ) -> dict[str, Any]:
        """读回这一条 child 的归档消息（默认取**最新一次 attempt**）。

    返回值里 `messages` 是中立形状（与 `core_history_json` 同形，可直接喂回引擎），`complete` /
    `incomplete_reason` / `head_sha256` 是权威完整性事实。缺块、坏 hash、head 不一致都是**显式
    错误**（`StoryStateError`），不返回一份"看起来完整"的历史。
        """

        attempts = self.list_child_attempts(str(child_run_id))
        if not attempts:
            return {
                "attempt_id": "", "messages": [], "entry_count": 0, "complete": False,
                "incomplete_reason": "child_attempt_missing", "head_sha256": "",
                "head_revision": 0, "committed_sequence": 0, "truncated": False,
            }
        target = None
        if attempt_id:
            target = next((item for item in attempts if str(item["attempt_id"]) == str(attempt_id)), None)
            if target is None:
                raise StoryStateError(f"child attempt not found for archive: {attempt_id}")
        else:
            target = attempts[-1]
        owner_attempt_id = str(target["attempt_id"])
        with self._lock, self._connect() as connection:
            head = connection.execute(
                """SELECT archive_head_revision, archive_committed_sequence, archive_head_sha256,
                          archive_entry_count, archive_complete, archive_incomplete_reason
                FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?""",
                (self.project_id, owner_attempt_id),
            ).fetchone()
            rows = connection.execute(
                """SELECT entry_id, sequence, role, tool_call_id, payload_json, payload_bytes,
                          payload_sha256, chunk_count
                FROM agent_v2_child_transcript_entries
                WHERE project_id = ? AND child_run_id = ? AND attempt_id = ? AND sequence > ?
                ORDER BY sequence LIMIT ?""",
                (self.project_id, str(child_run_id), owner_attempt_id, int(after_sequence), int(limit))
                if int(limit) > 0
                else (self.project_id, str(child_run_id), owner_attempt_id, int(after_sequence), -1),
            ).fetchall()
            entries: list[dict[str, Any]] = []
            head_sha256 = ""
            for row in rows:
                payload = self._read_child_transcript_payload(
                    connection, str(child_run_id), owner_attempt_id, row
                )
                digest = hashlib.sha256(payload).hexdigest()
                if digest != str(row["payload_sha256"]):
                    raise StoryStateError(
                        f"child archive payload hash mismatch at {row['entry_id']}: "
                        f"{digest} != {row['payload_sha256']}"
                    )
                head_sha256 = hashlib.sha256(
                    f"{head_sha256}\n{int(row['sequence'])}\n{row['entry_id']}\n{digest}".encode("utf-8")
                ).hexdigest()
                message = _json(payload.decode("utf-8", errors="replace"), {})
                entries.append(
                    {
                        "entry_id": str(row["entry_id"]),
                        "sequence": int(row["sequence"]),
                        "role": str(row["role"] or ""),
                        "tool_call_id": row["tool_call_id"],
                        "message": message,
                    }
                )
        committed_sequence = int(head["archive_committed_sequence"] or 0) if head is not None else 0
        complete = bool(int(head["archive_complete"] or 0)) if head is not None else False
        reason = str(head["archive_incomplete_reason"] or "") if head is not None else "child_attempt_missing"
        if head is not None and str(head["archive_head_sha256"] or "") and not int(after_sequence):
            # head 是**整条历史**的链式指纹；只读了一部分（或 limit 截断）时不能拿它冒充全文，
            # 所以只有完整读回（after_sequence=0 且没有 limit 截断）才核一次，不一致就是显式失败。
            if head_sha256 != str(head["archive_head_sha256"] or ""):
                raise StoryStateError(
                    "child archive head mismatch: 归档内容与记录的 head 指纹不一致"
                )
        return {
            "attempt_id": owner_attempt_id,
            "messages": [item["message"] for item in entries],
            "entries": entries,
            "entry_count": int(head["archive_entry_count"] or 0) if head is not None else 0,
            "complete": complete,
            "incomplete_reason": reason,
            "head_sha256": str(head["archive_head_sha256"] or "") if head is not None else "",
            "head_revision": int(head["archive_head_revision"] or 0) if head is not None else 0,
            "committed_sequence": committed_sequence,
            "truncated": bool(limit and len(entries) < committed_sequence - int(after_sequence)),
        }

    def _read_child_transcript_payload(
        self,
        connection: sqlite3.Connection,
        child_run_id: str,
        attempt_id: str,
        row: sqlite3.Row,
    ) -> bytes:
        """取一条归档消息的字节：内联列优先，分块表次之；缺块是显式错误。"""

        chunk_count = int(row["chunk_count"] or 0)
        if not chunk_count:
            return str(row["payload_json"] or "").encode("utf-8")
        chunks = connection.execute(
            """SELECT chunk_index, payload, payload_sha256
            FROM agent_v2_child_transcript_chunks
            WHERE project_id = ? AND child_run_id = ? AND attempt_id = ? AND entry_id = ?
            ORDER BY chunk_index""",
            (self.project_id, str(child_run_id), str(attempt_id), str(row["entry_id"])),
        ).fetchall()
        if len(chunks) != chunk_count:
            raise StoryStateError(
                f"child archive chunk missing at {row['entry_id']}: "
                f"{len(chunks)} of {chunk_count}"
            )
        parts: list[bytes] = []
        for index, chunk in enumerate(chunks):
            if int(chunk["chunk_index"]) != index:
                raise StoryStateError(f"child archive chunk out of order at {row['entry_id']}")
            blob = bytes(chunk["payload"])
            if hashlib.sha256(blob).hexdigest() != str(chunk["payload_sha256"]):
                raise StoryStateError(f"child archive chunk hash mismatch at {row['entry_id']}#{index}")
            parts.append(blob)
        return b"".join(parts)

    def claim_child_attempt(
        self,
        child_run_id: str,
        *,
        worker_id: str,
        lease_seconds: float = 120.0,
        orphan_grace_seconds: float = 300.0,
        now: str | None = None,
    ) -> dict[str, Any] | None:
        """领取一次子运行：创建**新 attempt**，带 lease/fencing；已终态、活 lease 或执行池满时回 `None`。

        领取与「上一个 attempt 失联」的判定在同一个 `BEGIN IMMEDIATE` 里：过期 lease 之后是
        **同 child 下的新 attempt**，旧 attempt 留成 `outcome_unknown` 并保留它已报告的用量，
        绝不把旧行洗回 `planned`。

        执行池：子运行占的是**同一个**共享执行池（`MAX_ACTIVE_RUNS_GLOBAL`），所以领取也在
        `execution_admission_lock` 里拿槽位；容量为 1 时，父任务等待释放槽位后孩子才能跑，
        孩子跑完父任务才能续跑。
        """

        moment = str(now or _now())
        worker = str(worker_id or "").strip() or "worker"
        ttl = max(0.001, float(lease_seconds))
        lease_until = (
            datetime.fromisoformat(moment) + timedelta(seconds=ttl)
        ).isoformat(timespec="microseconds")
        attempt_id = f"childattempt_{uuid.uuid4().hex}"
        with execution_admission_lock(
            self.story_store.state_dir
        ), self._lock, self._connect() as connection, self.story_store._connect() as story_connection:
            connection.execute("BEGIN IMMEDIATE")
            parent_attempt_id = ""
            parent_lease_token = ""
            run_row = connection.execute(
                "SELECT parent_attempt_id, root_task_id FROM agent_v2_child_runs "
                "WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
            if run_row is not None and str(run_row["parent_attempt_id"] or ""):
                parent_row = connection.execute(
                    "SELECT id, lease_token, lease_expires_at FROM agent_v2_attempts "
                    "WHERE project_id = ? AND id = ? AND status = 'running'",
                    (self.project_id, str(run_row["parent_attempt_id"])),
                ).fetchone()
                if parent_row is not None and str(parent_row["lease_token"] or ""):
                    parent_attempt_id = str(parent_row["id"])
                    parent_lease_token = str(parent_row["lease_token"])
            if not has_execution_slot(
                connection,
                project_id=self.project_id,
                agent_connection=connection,
                story_connection=story_connection,
                # 正在等的那个父 attempt 不重复占孩子的槽：它就是「等这个孩子」的那份工作本身。
                # （生产里父任务此刻已经挂起、本来也不计数；这一格只覆盖登记到挂起之间的窗口。）
                parent_attempt_id=parent_attempt_id or None,
                parent_lease_token=parent_lease_token or None,
            ):
                return None
            # 根内并发上限（策略 §3.4 初值 2）：同一根下已在跑的子 attempt 数达到上限时不再领新孩子。
            # 这条与共享执行池是两层约束：池限制整个部署，这里限制单个根，二者都要满足。
            root_task_id = str(run_row["root_task_id"] or "") if run_row is not None else ""
            if root_task_id:
                active = connection.execute(
                    "SELECT COUNT(*) FROM agent_v2_child_attempts AS attempt "
                    "JOIN agent_v2_child_runs AS run "
                    "ON run.project_id = attempt.project_id AND run.child_run_id = attempt.child_run_id "
                    "WHERE attempt.project_id = ? AND attempt.status = 'running' "
                    "AND attempt.lease_expires_at > ? AND run.root_task_id = ?",
                    (self.project_id, moment, root_task_id),
                ).fetchone()
                if int(active[0] if active else 0) >= DEFAULT_CHILD_CONCURRENCY:
                    return None
            run = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
            if run is None:
                return None
            status = str(run["status"])
            if status in self.CHILD_TERMINAL_STATUSES:
                return None
            previous: sqlite3.Row | None = None
            if status == "running":
                current_id = str(run["current_attempt_id"] or "")
                if current_id:
                    previous = connection.execute(
                        "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                        (self.project_id, current_id),
                    ).fetchone()
                lease_until_previous = str(previous["lease_expires_at"] or "") if previous is not None else ""
                if lease_until_previous and lease_until_previous > moment:
                    return None  # 活 lease：另一个 worker 在执行。
                if not lease_until_previous and str(run["updated_at"]) > (
                    datetime.fromisoformat(moment)
                    - timedelta(seconds=max(0.0, float(orphan_grace_seconds)))
                ).isoformat(timespec="microseconds"):
                    # 旧格式行（没有 attempt/lease）：至少等过宽限期，不能拿时间戳当唯一证据抢跑。
                    return None
                if previous is not None and str(previous["status"]) == "running":
                    # 失联 attempt 的账：**逐次派发的占用**已经在派发前落过账（那是真实发出去的
                    # 证据），这里只把它自己报过、但还没占用过的差额补上。领取租约本身不算消耗
                    # （复验条件 2：领了租约不等于真的发过请求），所以没有「最低收费 1 次」。
                    reported_usage, extra = self._unknown_attempt_reconcile(previous)
                    connection.execute(
                        "UPDATE agent_v2_child_attempts SET status = 'outcome_unknown', "
                        "error_code = CASE WHEN error_code = '' THEN 'lease_expired' ELSE error_code END, "
                        "usage_json = ?, updated_at = ?, completed_at = ? "
                        "WHERE project_id = ? AND attempt_id = ?",
                        (
                            json.dumps(reported_usage, ensure_ascii=False, default=str),
                            moment,
                            moment,
                            self.project_id,
                            str(previous["attempt_id"]),
                        ),
                    )
                    if extra > 0:
                        connection.execute(
                            "UPDATE agent_v2_child_runs SET budget_used = budget_used + ?, updated_at = ? "
                            "WHERE project_id = ? AND child_run_id = ?",
                            (extra, moment, self.project_id, str(child_run_id)),
                        )
            # 孩子自己的额度是全 child 共享的（重试/恢复都从同一份划拨里花）：已经花满时不再
            # 派发新 attempt —— 「失联」不是再送一次的免费券。判据是**逐次占用**的持久账
            # （`budget_used`），不是「领过几次租约」。这里在事务里定终态，父任务那一笔等待由
            # 既有的终态结算路径收尾。
            spent = float(run["budget_used"] or 0.0)
            granted = float(run["budget_reserved"] or 0.0) or float(run["budget_requested"] or 0.0)
            if granted > 0 and spent + 1.0 > granted + 1e-9:
                connection.execute(
                    "UPDATE agent_v2_child_runs SET status = 'failed', budget_reserved = 0, "
                    "error_code = 'child-budget-exhausted', updated_at = ? "
                    "WHERE project_id = ? AND child_run_id = ?",
                    (moment, self.project_id, str(child_run_id)),
                )
                return None
            attempt_no = int(run["attempt_count"] or 0) + 1
            fence = int(run["fence"] or 0) + 1
            connection.execute(
                """INSERT INTO agent_v2_child_attempts
                (attempt_id, project_id, child_run_id, attempt_no, status, worker_id,
                 lease_token, lease_expires_at, fence, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'running', ?, ?, ?, ?, ?, ?)""",
                (
                    attempt_id, self.project_id, str(child_run_id), attempt_no, worker,
                    uuid.uuid4().hex, lease_until, fence, moment, moment,
                ),
            )
            connection.execute(
                "UPDATE agent_v2_child_runs SET status = 'running', attempt_count = ?, "
                "current_attempt_id = ?, fence = ?, updated_at = ? "
                "WHERE project_id = ? AND child_run_id = ? AND status IN ('planned', 'running')",
                (attempt_no, attempt_id, fence, moment, self.project_id, str(child_run_id)),
            )
            where = "project_id = ? AND child_run_id = ?"
            params: list[Any] = [self.project_id, str(child_run_id)]
            if status == "planned":
                where += " AND status = 'running' AND current_attempt_id = ?"
                params.append(attempt_id)
            row = connection.execute(
                f"SELECT * FROM agent_v2_child_runs WHERE {where}", params
            ).fetchone()
            if row is None or str(row["current_attempt_id"]) != attempt_id:
                return None
            attempt = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, attempt_id),
            ).fetchone()
        return {
            "run": self._child_run_row(row),
            "attempt": self._child_attempt_row(attempt),
        }

    def renew_child_attempt(
        self,
        attempt_id: str,
        *,
        worker_id: str,
        lease_token: str,
        lease_seconds: float = 120.0,
        now: str | None = None,
    ) -> dict[str, Any] | None:
        """续约：只有 lease 主人能续，且只续正在跑的 attempt。"""

        moment = str(now or _now())
        lease_until = (
            datetime.fromisoformat(moment) + timedelta(seconds=max(0.001, float(lease_seconds)))
        ).isoformat(timespec="microseconds")
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "UPDATE agent_v2_child_attempts SET lease_expires_at = ?, updated_at = ? "
                "WHERE project_id = ? AND attempt_id = ? AND status = 'running' "
                "AND worker_id = ? AND lease_token = ?",
                (lease_until, moment, self.project_id, str(attempt_id), str(worker_id), str(lease_token)),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, str(attempt_id)),
            ).fetchone()
        return self._child_attempt_row(row)

    def record_child_attempt_checkpoint(
        self,
        attempt_id: str,
        *,
        worker_id: str,
        lease_token: str,
        usage: Mapping[str, Any] | None = None,
        history: Sequence[Any] | None = None,
        checkpoint: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """在 attempt 还在跑时记下它自己的用量/history/checkpoint（有界，不带父 transcript）。"""

        if not any((usage is not None, history is not None, checkpoint is not None)):
            raise ValueError("record_child_attempt_checkpoint needs at least one field")
        fields: list[str] = []
        values: list[Any] = []
        if usage is not None:
            fields.append("usage_json = ?")
            values.append(json.dumps(bounded_value(dict(usage), 8_000), ensure_ascii=False, default=str))
        if history is not None:
            # RB01：这里存的是**有界预览**，不再是权威历史。权威在子运行自己的归档
            # （`append_child_transcript_entries`）里；这一列只给列表/诊断用，所以它被裁时
            # 必须把"被裁过"写下来，不能让人把预览读成完整历史。
            preview = bounded_value(list(history), 48_000)
            fields.append("history_json = ?")
            values.append(json.dumps(preview, ensure_ascii=False, default=str))
            fields.append("history_preview_truncated = ?")
            values.append(0 if len(preview) == len(list(history)) else 1)
        if checkpoint is not None:
            fields.append("checkpoint_json = ?")
            values.append(json.dumps(bounded_value(dict(checkpoint), 16_000), ensure_ascii=False, default=str))
        fields.append("updated_at = ?")
        values.append(_now())
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                f"UPDATE agent_v2_child_attempts SET {', '.join(fields)} WHERE project_id = ? "
                "AND attempt_id = ? AND status = 'running' AND worker_id = ? AND lease_token = ?",
                (*values, self.project_id, str(attempt_id), str(worker_id), str(lease_token)),
            )
            if cursor.rowcount == 0:
                raise AgentConflict("child attempt is no longer writable")
            row = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, str(attempt_id)),
            ).fetchone()
        return self._child_attempt_row(row)

    def complete_child_attempt(
        self,
        attempt_id: str,
        *,
        worker_id: str,
        lease_token: str,
        status: str,
        usage: Mapping[str, Any] | None = None,
        history: Sequence[Any] | None = None,
        checkpoint: Mapping[str, Any] | None = None,
        error_code: str = "",
        result: Any = None,
        result_source: Any = None,
        result_version: Any = None,
        release_budget: bool | None = None,
    ) -> dict[str, Any]:
        """把 attempt 与 child run 一起写终态，带 attempt + fence 的 fencing。

        旧 worker（attempt 已被新一次领取换掉）或取消之后的迟到写入一律 `AgentConflict`，
        绝不覆写更新 attempt 或取消终态。
        """

        if status not in self.CHILD_TERMINAL_STATUSES:
            raise ValueError("invalid child attempt terminal status")
        moment = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, str(attempt_id)),
            ).fetchone()
            if attempt is None:
                raise AgentConflict("child attempt does not exist")
            if (
                str(attempt["status"]) != "running"
                or str(attempt["worker_id"]) != str(worker_id)
                or str(attempt["lease_token"]) != str(lease_token)
            ):
                raise AgentConflict("child attempt lease no longer matches this writer")
            run = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(attempt["child_run_id"])),
            ).fetchone()
            if run is None or str(run["current_attempt_id"]) != str(attempt_id):
                raise AgentConflict("child run moved on to another attempt")
            if str(run["status"]) in self.CHILD_TERMINAL_STATUSES:
                raise AgentConflict("child run is already terminal")
            existing_usage = _json(attempt["usage_json"], {}) or {}
            existing_usage = dict(existing_usage) if isinstance(existing_usage, Mapping) else {}
            usage_json = None
            reported_requests = 0.0
            charged_requests = float(existing_usage.get("charged_requests") or 0.0)
            if usage is not None:
                # **并进**已占用的账，不覆盖：`charged_requests` 是派发前逐次记的持久占用，
                # 不能被这次终态写入抹掉（那会让后续 reconcile 重复计额）。
                reported_requests = float(dict(usage).get("model_requests") or 0.0)
                merged = {**existing_usage, **dict(usage)}
                merged["charged_requests"] = max(charged_requests, reported_requests)
                usage_json = json.dumps(bounded_value(merged, 8_000), ensure_ascii=False, default=str)
            history_json = (
                json.dumps(bounded_value(list(history), 48_000), ensure_ascii=False, default=str)
                if history is not None else None
            )
            history_truncated = (
                0 if history is not None and len(bounded_value(list(history), 48_000)) == len(list(history))
                else 1 if history is not None else None
            )
            checkpoint_json = (
                json.dumps(bounded_value(dict(checkpoint), 16_000), ensure_ascii=False, default=str)
                if checkpoint is not None else None
            )
            connection.execute(
                """UPDATE agent_v2_child_attempts SET status = ?, error_code = ?,
                usage_json = COALESCE(?, usage_json), history_json = COALESCE(?, history_json),
                history_preview_truncated = COALESCE(?, history_preview_truncated),
                checkpoint_json = COALESCE(?, checkpoint_json), updated_at = ?, completed_at = ?
                WHERE project_id = ? AND attempt_id = ?""",
                (
                    status, str(error_code or ""), usage_json, history_json, history_truncated,
                    checkpoint_json, moment, moment, self.project_id, str(attempt_id),
                ),
            )
            fields = ["status = ?", "error_code = ?", "updated_at = ?"]
            values: list[Any] = [status, str(error_code or ""), moment]
            if usage is not None:
                # child 的持久占用是**逐次派发前**记的账（`charge_child_request`）。这里只把它
                # 自己报过、但还没占用过的差额补上：报告的用量只增不减，绝不把账记小。
                if reported_requests > charged_requests:
                    fields.append("budget_used = budget_used + ?")
                    values.append(reported_requests - charged_requests)
            if result is not None:
                fields.append("result_json = ?")
                values.append(json.dumps(result, ensure_ascii=False, default=str))
            if result_source is not None:
                fields.append("result_source_json = ?")
                values.append(json.dumps(result_source, ensure_ascii=False, default=str))
            if result_version is not None:
                fields.append("result_version_json = ?")
                values.append(json.dumps(result_version, ensure_ascii=False, default=str))
            release = release_budget
            if release is None:
                release = status in {"failed", "cancelled"}
            if release:
                fields.append("budget_reserved = 0")
            values.extend((self.project_id, str(attempt["child_run_id"])))
            cursor = connection.execute(
                f"UPDATE agent_v2_child_runs SET {', '.join(fields)} "
                "WHERE project_id = ? AND child_run_id = ?",
                values,
            )
            if cursor.rowcount == 0:
                raise AgentConflict("child run disappeared under this writer")
            row = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(attempt["child_run_id"])),
            ).fetchone()
        return self._child_run_row(row)

    def list_unsettled_terminal_child_runs(self, *, limit: int = 8) -> list[dict[str, Any]]:
        """终态已落、父任务那一笔却还没结算的孩子（「孩子写完了、父等待没唤醒」的故障窗口）。

        只负责**找出来**：结算仍走 `_settle_child_wait`（幂等地消费既有结果），所以重复扫到不会
        重复唤醒。匹配用的是同一个 `find_child_wait_interaction`，不在这里另造一套对应关系。
        """

        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? "
                "AND status IN ('succeeded', 'failed', 'cancelled', 'outcome_unknown') "
                "ORDER BY updated_at, child_run_id LIMIT ?",
                (self.project_id, int(limit)),
            ).fetchall()
        unsettled: list[dict[str, Any]] = []
        for row in rows:
            item = self._child_run_row(row)
            interaction = self.find_child_wait_interaction(
                str(item.get("parent_turn_id") or ""),
                call_id=str(item.get("call_id") or ""),
                child_run_id=str(item.get("child_run_id") or ""),
            )
            if interaction is None:
                continue
            if str(interaction.get("status") or "") in {"resolved", "canceled"}:
                continue
            unsettled.append(item)
        return unsettled

    def find_child_wait_interaction(
        self, parent_turn_id: str, *, call_id: str = "", child_run_id: str = ""
    ) -> dict[str, Any] | None:
        """父任务里那一条「等这个孩子」的交互记录。

        匹配用**发起委派的那一笔调用 id**（`call_id`）：它同时写在孩子行和 pending 载荷的每一项上，
        所以不依赖宿主把某几个自定义字段抄进载荷。`child_run_id` 只在已解决、载荷被清掉之后作为兜底
        （那时 decision 里带着它）。
        """

        if not parent_turn_id or not (call_id or child_run_id):
            return None
        turn = self.get_turn(parent_turn_id) or {}
        pending = turn.get("pending_interaction") if isinstance(turn.get("pending_interaction"), Mapping) else {}
        for item in pending.get("items") or ():
            if not isinstance(item, Mapping):
                continue
            if call_id and str(item.get("tool_call_id") or "") == str(call_id):
                pass
            elif child_run_id and str(item.get("child_run_id") or "") == str(child_run_id):
                pass
            else:
                continue
            interaction_id = str(item.get("interaction_id") or "")
            if not interaction_id:
                continue
            found = self.get_interaction(interaction_id)
            if found is not None:
                return found
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_interactions WHERE project_id = ? AND turn_id = ? "
                "AND kind = 'child_wait' ORDER BY created_at DESC LIMIT 50",
                (self.project_id, str(parent_turn_id)),
            ).fetchall()
        for row in rows:
            item = self._interaction_row(row) or {}
            if call_id and str(item.get("tool_call_id") or "") == str(call_id):
                return item
            if child_run_id and _child_run_id_of(item) == str(child_run_id):
                return item
        return None

    def list_child_runs(self, parent_turn_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND parent_turn_id = ? "
                "ORDER BY created_at, child_run_id",
                (self.project_id, str(parent_turn_id)),
            ).fetchall()
        return [self._child_run_row(row) for row in rows]

    def reserved_child_budget(self, parent_task_id: str) -> float:
        """这个父任务已经预留出去的子任务额度（孩子不各自拿一份完整额度）。"""

        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT COALESCE(SUM(budget_reserved), 0) FROM agent_v2_child_runs "
                "WHERE project_id = ? AND parent_task_id = ?",
                (self.project_id, str(parent_task_id)),
            ).fetchone()
        return float(row[0] or 0.0)

    def update_child_run(
        self,
        child_run_id: str,
        *,
        status: str | None = None,
        budget_used: float | None = None,
        release_budget: bool | None = None,
        result: Any = None,
        result_source: Any = None,
        result_version: Any = None,
        error_code: str | None = None,
        expected_statuses: Sequence[str] | None = None,
        expected_attempt_id: str | None = None,
        expected_fence: int | None = None,
    ) -> dict[str, Any]:
        """CAS 状态迁移。终态（失败/取消）默认**释放**预留额度，并记下真实用掉的部分。

        `expected_attempt_id`/`expected_fence` 是 SA01a 的 fencing：旧 worker 拿着已被换掉的
        attempt 写入时必领失败，不能覆盖新 attempt 或取消终态。
        """

        if status is not None and status not in {
            "planned", "running", "succeeded", "failed", "cancelled", "outcome_unknown",
        }:
            raise ValueError("invalid child run status")
        fields: list[str] = []
        values: list[Any] = []
        if status is not None:
            fields.append("status = ?")
            values.append(status)
        if budget_used is not None:
            fields.append("budget_used = ?")
            values.append(float(budget_used))
        release = release_budget
        if release is None:
            release = status in {"failed", "cancelled"}
        if release:
            fields.append("budget_reserved = 0")
        if result is not None:
            fields.append("result_json = ?")
            values.append(json.dumps(result, ensure_ascii=False, default=str))
        if result_source is not None:
            fields.append("result_source_json = ?")
            values.append(json.dumps(result_source, ensure_ascii=False, default=str))
        if result_version is not None:
            fields.append("result_version_json = ?")
            values.append(json.dumps(result_version, ensure_ascii=False, default=str))
        if error_code is not None:
            fields.append("error_code = ?")
            values.append(str(error_code))
        fields.append("updated_at = ?")
        values.append(_now())
        if not fields:  # pragma: no cover - 调用方至少要改一栏
            raise ValueError("update_child_run needs at least one field")

        where = "project_id = ? AND child_run_id = ?"
        params: list[Any] = [*values, self.project_id, str(child_run_id)]
        if expected_statuses:
            placeholders = ", ".join("?" for _ in expected_statuses)
            where += f" AND status IN ({placeholders})"
            params.extend(str(item) for item in expected_statuses)
        if expected_attempt_id is not None:
            where += " AND current_attempt_id = ?"
            params.append(str(expected_attempt_id))
        if expected_fence is not None:
            where += " AND fence = ?"
            params.append(int(expected_fence))
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                f"UPDATE agent_v2_child_runs SET {', '.join(fields)} WHERE {where}", params
            )
            if cursor.rowcount == 0:
                raise AgentConflict("child run status changed under this writer")
            row = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
        return self._child_run_row(row)

    def cancel_child_runs(self, parent_turn_id: str) -> int:
        """父任务取消：名下还活着的孩子、正在跑的 attempt 与预留额度一起收掉。

        取消版本在同一个事务里 +1：取消之后到场的旧 worker 写入会被 fencing 拒掉。
        """

        moment = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                "SELECT child_run_id, current_attempt_id FROM agent_v2_child_runs "
                "WHERE project_id = ? AND parent_turn_id = ? AND status IN ('planned', 'running')",
                (self.project_id, str(parent_turn_id)),
            ).fetchall()
            for row in rows:
                attempt_id = str(row["current_attempt_id"] or "")
                if attempt_id:
                    connection.execute(
                        "UPDATE agent_v2_child_attempts SET status = 'cancelled', error_code = 'parent_cancelled', "
                        "updated_at = ?, completed_at = ? WHERE project_id = ? AND attempt_id = ? "
                        "AND status = 'running'",
                        (moment, moment, self.project_id, attempt_id),
                    )
            cursor = connection.execute(
                "UPDATE agent_v2_child_runs SET status = 'cancelled', budget_reserved = 0, "
                "cancel_version = cancel_version + 1, error_code = 'parent_cancelled', updated_at = ? "
                "WHERE project_id = ? AND parent_turn_id = ? AND status IN ('planned', 'running')",
                (moment, self.project_id, str(parent_turn_id)),
            )
            return int(cursor.rowcount or 0)

    def cancel_child_run(self, child_run_id: str, *, error_code: str = "child_cancelled") -> dict[str, Any]:
        """取消**单个**孩子：取消版本 +1、在跑的 attempt 收掉、预留释放；兄弟不受影响。"""

        moment = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            run = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
            if run is None:
                raise KeyError("child run not found")
            attempt_id = str(run["current_attempt_id"] or "")
            if attempt_id:
                connection.execute(
                    "UPDATE agent_v2_child_attempts SET status = 'cancelled', error_code = ?, "
                    "updated_at = ?, completed_at = ? WHERE project_id = ? AND attempt_id = ? "
                    "AND status = 'running'",
                    (str(error_code), moment, moment, self.project_id, attempt_id),
                )
            if str(run["status"]) not in self.CHILD_TERMINAL_STATUSES:
                connection.execute(
                    "UPDATE agent_v2_child_runs SET status = 'cancelled', budget_reserved = 0, "
                    "cancel_version = cancel_version + 1, error_code = ?, updated_at = ? "
                    "WHERE project_id = ? AND child_run_id = ?",
                    (str(error_code), moment, self.project_id, str(child_run_id)),
                )
            else:
                # 已经是终态：只推进取消版本，让迟到写入被拒，不改写终态。
                connection.execute(
                    "UPDATE agent_v2_child_runs SET cancel_version = cancel_version + 1, updated_at = ? "
                    "WHERE project_id = ? AND child_run_id = ?",
                    (moment, self.project_id, str(child_run_id)),
                )
            row = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
        return self._child_run_row(row)

    # -- 根任务预算（SA01c） --------------------------------------------------------
    #
    # 一个根任务一份持久余额（`limit/used/outstanding_reserved`）：父自身、全部孩子、重试/恢复/
    # 摘要共用它。预留先于外部派发；结算幂等且**不退款**——已派发/未知的消耗不能退回成新额度。
    # 这套语义与包内 `yanxu_harness.tasks.BudgetLedger` 一致，但账本权威是**项目库**（不打开包内
    # 参考 SQLite，也不另立第二个账本）。

    BUDGET_UNITS = ("model_requests",)
    BUDGET_RESERVATION_STATES = ("reserved", "settled", "unknown", "released")

    @staticmethod
    def _budget_row(row: sqlite3.Row | None) -> dict[str, Any]:
        if row is None:
            return {}
        item = dict(row)
        item["available"] = round(
            max(0.0, float(item["limit_amount"]) - float(item["used"]) - float(item["outstanding_reserved"])),
            6,
        )
        return item

    @staticmethod
    def _budget_reservation_row(row: sqlite3.Row | None) -> dict[str, Any]:
        return {} if row is None else dict(row)

    @staticmethod
    def _checked_budget_amount(amount: Any, *, unit: str) -> float:
        """额度只接受有限、正数、同口径的整数计数；小数/NaN/Infinity/负值一律拒绝。"""

        if unit not in AgentStore.BUDGET_UNITS:
            raise ValueError(f"unsupported budget unit: {unit!r}")
        try:
            value = float(amount)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"budget amount is not a number: {amount!r}") from exc
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"budget amount must be finite and positive: {amount!r}")
        if unit == "model_requests" and abs(value - round(value)) > 1e-9:
            raise ValueError(f"model request budgets are whole counts: {amount!r}")
        return float(value)

    @staticmethod
    def _checked_budget_limit(limit: Any) -> float:
        try:
            value = float(limit)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"budget limit is not a number: {limit!r}") from exc
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"budget limit must be finite and positive: {limit!r}")
        return float(value)

    def ensure_root_budget(
        self,
        root_task_id: str,
        *,
        limit: float = DEFAULT_ROOT_REQUEST_LIMIT,
        unit: str = "model_requests",
    ) -> dict[str, Any]:
        """保证一个根任务有一份持久余额；已有更低上限时收紧到更低的那一份，不静默提高。"""

        wanted = self._checked_budget_limit(limit)
        if unit not in self.BUDGET_UNITS:
            raise ValueError(f"unsupported budget unit: {unit!r}")
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO agent_v2_root_budgets "
                "(project_id, root_task_id, unit, limit_amount, used, outstanding_reserved, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 0, 0, ?, ?) "
                "ON CONFLICT(project_id, root_task_id, unit) DO NOTHING",
                (self.project_id, str(root_task_id), unit, wanted, now, now),
            )
            connection.execute(
                "UPDATE agent_v2_root_budgets SET limit_amount = ?, updated_at = ? "
                "WHERE project_id = ? AND root_task_id = ? AND unit = ? AND limit_amount > ?",
                (wanted, now, self.project_id, str(root_task_id), unit, wanted),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_root_budgets WHERE project_id = ? AND root_task_id = ? AND unit = ?",
                (self.project_id, str(root_task_id), unit),
            ).fetchone()
        return self._budget_row(row)

    def get_root_budget(self, root_task_id: str, *, unit: str = "model_requests") -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_root_budgets WHERE project_id = ? AND root_task_id = ? AND unit = ?",
                (self.project_id, str(root_task_id), unit),
            ).fetchone()
        return self._budget_row(row) if row is not None else None

    def remaining_root_budget(self, root_task_id: str, *, unit: str = "model_requests") -> float | None:
        """根任务的可支配额度；没有余额行时回 `None`（= 未设额度，而不是无限）。"""

        row = self.get_root_budget(root_task_id, unit=unit)
        return None if not row else float(row["available"])

    def read_budget_reservation(self, reservation_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND reservation_id = ?",
                (self.project_id, str(reservation_id)),
            ).fetchone()
        return self._budget_reservation_row(row) if row is not None else None

    def list_budget_reservations(
        self, root_task_id: str, *, unit: str | None = None
    ) -> list[dict[str, Any]]:
        query = (
            "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND root_task_id = ?"
        )
        values: list[Any] = [self.project_id, str(root_task_id)]
        if unit is not None:
            query += " AND unit = ?"
            values.append(str(unit))
        query += " ORDER BY created_at, reservation_id"
        with self._lock, self._connect() as connection:
            rows = connection.execute(query, values).fetchall()
        return [self._budget_reservation_row(row) for row in rows]

    def reserve_root_budget(
        self,
        root_task_id: str,
        *,
        task_id: str,
        amount: float,
        dispatch_identity: str,
        unit: str = "model_requests",
        reservation_id: str = "",
        limit: float = DEFAULT_ROOT_REQUEST_LIMIT,
        now: str | None = None,
    ) -> tuple[dict[str, Any] | None, str, str]:
        """派发前预留：同一个 dispatch 身份只预留一次；额度不够就在**事务里**拒绝。

        返回 `(reservation, refused_code, reason)`：预留成功时 `refused_code == ""`；
        重复身份拿回已有预留（不重复计数）；额度不足回 `root-budget-insufficient`。
        """

        wanted = self._checked_budget_amount(amount, unit=unit)
        identity = str(dispatch_identity or "").strip()
        if not identity:
            raise ValueError("a reservation needs a dispatch identity")
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND dispatch_identity = ?",
                (self.project_id, identity),
            ).fetchone()
            if existing is not None:
                return self._budget_reservation_row(existing), "", ""
            row, _, _ = self._budget_connection_row(connection, root_task_id, unit=unit, limit=limit)
            available = float(row["limit_amount"]) - float(row["used"]) - float(row["outstanding_reserved"])
            if wanted > available + 1e-9:
                return (
                    None,
                    "root-budget-insufficient",
                    f"根任务额度不足：可用 {round(max(0.0, available), 6)}、这次要 {wanted}",
                )
            moment = str(now or _now())
            rid = str(reservation_id or f"res:{root_task_id}:{uuid.uuid4().hex}")
            connection.execute(
                """INSERT INTO agent_v2_budget_reservations
                (reservation_id, project_id, root_task_id, task_id, unit, amount, state,
                 settled_amount, dispatch_identity, note, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'reserved', NULL, ?, '', ?, ?)
                ON CONFLICT(project_id, dispatch_identity) DO NOTHING""",
                (rid, self.project_id, str(root_task_id), str(task_id), unit, wanted, identity, moment, moment),
            )
            connection.execute(
                "UPDATE agent_v2_root_budgets SET outstanding_reserved = outstanding_reserved + ?, "
                "updated_at = ? WHERE project_id = ? AND root_task_id = ? AND unit = ?",
                (wanted, moment, self.project_id, str(root_task_id), unit),
            )
            created = connection.execute(
                "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND reservation_id = ?",
                (self.project_id, rid),
            ).fetchone()
            if created is None:  # 并发的同一身份赢了这一格：拿回它的预留，不重复计额
                created = connection.execute(
                    "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND dispatch_identity = ?",
                    (self.project_id, identity),
                ).fetchone()
            # 同一身份并发时上面多加过一次额度：按实际插入行数回滚多出来的那一份。
            if created is not None and str(created["reservation_id"]) != rid:
                connection.execute(
                    "UPDATE agent_v2_root_budgets SET outstanding_reserved = outstanding_reserved - ?, "
                    "updated_at = ? WHERE project_id = ? AND root_task_id = ? AND unit = ?",
                    (wanted, moment, self.project_id, str(root_task_id), unit),
                )
        return self._budget_reservation_row(created), "", ""

    def _budget_connection_row(
        self, connection: sqlite3.Connection, root_task_id: str, *, unit: str, limit: float
    ) -> tuple[dict[str, Any], bool, str]:
        """在已有事务里保证余额行存在（供预留与原子准入共用）。"""

        wanted = self._checked_budget_limit(limit)
        now = _now()
        connection.execute(
            "INSERT INTO agent_v2_root_budgets "
            "(project_id, root_task_id, unit, limit_amount, used, outstanding_reserved, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 0, 0, ?, ?) "
            "ON CONFLICT(project_id, root_task_id, unit) DO NOTHING",
            (self.project_id, str(root_task_id), unit, wanted, now, now),
        )
        connection.execute(
            "UPDATE agent_v2_root_budgets SET limit_amount = ?, updated_at = ? "
            "WHERE project_id = ? AND root_task_id = ? AND unit = ? AND limit_amount > ?",
            (wanted, now, self.project_id, str(root_task_id), unit, wanted),
        )
        row = connection.execute(
            "SELECT * FROM agent_v2_root_budgets WHERE project_id = ? AND root_task_id = ? AND unit = ?",
            (self.project_id, str(root_task_id), unit),
        ).fetchone()
        return self._budget_row(row), False, ""

    def settle_budget_reservation(
        self,
        reservation_id: str,
        *,
        state: str,
        settled_amount: float | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """结算/标未知/释放，幂等且**不退款**。

        * 重放同一个结算：返回已有行，一分不改；
        * `unknown`：按预留额计入已用（已经派发过、无法证明未消耗的额度不退）；
        * `released`：只给**可证明未曾开始**的工作，且只允许从 `reserved` 释放；
        * `settled`：按实际消耗计入已用，未用完的部分自然回到可支配额度（不是新额度）。
        """

        if state not in {"settled", "unknown", "released"}:
            raise ValueError(f"invalid budget settlement state: {state!r}")
        moment = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND reservation_id = ?",
                (self.project_id, str(reservation_id)),
            ).fetchone()
            if row is None:
                raise KeyError("budget reservation not found")
            current = str(row["state"])
            if current != "reserved":
                if state == "released" and current in {"settled", "unknown"}:
                    raise AgentConflict(
                        "this reservation was already dispatched; releasing it would inflate the allowance"
                    )
                return self._budget_reservation_row(row)
            amount = float(row["amount"])
            consumed = amount if state == "unknown" else 0.0
            recorded: float | None = None
            if state == "settled":
                actual = amount if settled_amount is None else float(settled_amount)
                if not math.isfinite(actual) or actual < 0:
                    raise ValueError(f"settled amount must be finite and non-negative: {settled_amount!r}")
                if actual > amount + 1e-9:
                    # 孩子用超了预留：只按预留计入根账本（不把它变成新额度），但要留痕。
                    note = (note + f" | actual {actual} capped to reservation {amount}").strip(" |")
                    actual = amount
                consumed = actual
                recorded = actual
            connection.execute(
                "UPDATE agent_v2_budget_reservations SET state = ?, settled_amount = ?, note = ?, updated_at = ? "
                "WHERE project_id = ? AND reservation_id = ?",
                (state, recorded, str(note or ""), moment, self.project_id, str(reservation_id)),
            )
            connection.execute(
                "UPDATE agent_v2_root_budgets SET used = used + ?, "
                "outstanding_reserved = MAX(0, outstanding_reserved - ?), updated_at = ? "
                "WHERE project_id = ? AND root_task_id = ? AND unit = ?",
                (
                    consumed, amount, moment, self.project_id, str(row["root_task_id"]), str(row["unit"]),
                ),
            )
            updated = connection.execute(
                "SELECT * FROM agent_v2_budget_reservations WHERE project_id = ? AND reservation_id = ?",
                (self.project_id, str(reservation_id)),
            ).fetchone()
        return self._budget_reservation_row(updated)

    CHILD_DISPATCH_CHARGE = "child-budget-exhausted"

    def charge_child_request(
        self, child_run_id: str, *, attempt_id: str
    ) -> dict[str, Any]:
        """**每次**子模型派发前占用一次划拨：同一个事务里判额度、记 child 与 attempt 的账。

        返回 `{"charged": bool, "code": str, "used": float, "granted": float}`：`charged=False`
        表示这次派发**没有被允许**（调用方必须不发请求），`code` 是给作者看的机器码。

        为什么是逐次而不是「领 attempt 时扣一笔」：领取租约只证明「有 worker 想跑」，
        不证明真的发出过请求（复验条件 2）；而每次派发前先落账，进程随后消失也留下了
        「这一次已经花掉」的持久证据，恢复只能用真实剩余额度（复验条件 1）。
        """

        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            run = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
            if run is None:
                return {"charged": False, "code": "child-run-not-found", "used": 0.0, "granted": 0.0}
            attempt = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, str(attempt_id)),
            ).fetchone()
            if attempt is None or str(attempt["child_run_id"]) != str(child_run_id):
                return {"charged": False, "code": "child-attempt-not-found", "used": 0.0, "granted": 0.0}
            if str(run["status"]) != "running" or str(run["current_attempt_id"]) != str(attempt_id):
                return {
                    "charged": False,
                    "code": str(run["error_code"] or "") or "child-attempt-superseded",
                    "used": float(run["budget_used"] or 0.0),
                    "granted": float(run["budget_reserved"] or 0.0),
                }
            if str(attempt["status"]) != "running":
                return {
                    "charged": False,
                    "code": str(attempt["error_code"] or "") or "child-attempt-not-running",
                    "used": float(run["budget_used"] or 0.0),
                    "granted": float(run["budget_reserved"] or 0.0),
                }
            granted = float(run["budget_reserved"] or 0.0) or float(run["budget_requested"] or 0.0)
            used = float(run["budget_used"] or 0.0)
            if granted > 0 and used + 1.0 > granted + 1e-9:
                # 额度已用尽：**不发请求**，把这次拒绝如实记在 attempt 上（不影响 inquiries）。
                row = connection.execute(
                    "SELECT COUNT(*) FROM agent_v2_child_attempts "
                    "WHERE project_id = ? AND child_run_id = ? AND status = 'running'",
                    (self.project_id, str(child_run_id)),
                ).fetchone()
                note = {
                    "refused_at": _now(),
                    "reason": self.CHILD_DISPATCH_CHARGE,
                    "used": used,
                    "granted": granted,
                    "running_attempts": int(row[0] if row else 0),
                }
                refused = dict(_json(attempt["usage_json"], {}) or {})
                refused["last_dispatch_refusal"] = note
                connection.execute(
                    "UPDATE agent_v2_child_attempts SET usage_json = ?, updated_at = ? "
                    "WHERE project_id = ? AND attempt_id = ?",
                    (json.dumps(refused, ensure_ascii=False, default=str), _now(), self.project_id, str(attempt_id)),
                )
                return {"charged": False, "code": self.CHILD_DISPATCH_CHARGE, "used": used, "granted": granted}
            moment = _now()
            connection.execute(
                "UPDATE agent_v2_child_runs SET budget_used = budget_used + 1, updated_at = ? "
                "WHERE project_id = ? AND child_run_id = ?",
                (moment, self.project_id, str(child_run_id)),
            )
            usage = dict(_json(attempt["usage_json"], {}) or {})
            usage["charged_requests"] = float(usage.get("charged_requests") or 0.0) + 1.0
            usage["budget_charged"] = 1
            connection.execute(
                "UPDATE agent_v2_child_attempts SET usage_json = ?, updated_at = ? "
                "WHERE project_id = ? AND attempt_id = ?",
                (json.dumps(usage, ensure_ascii=False, default=str), moment, self.project_id, str(attempt_id)),
            )
        return {"charged": True, "code": "", "used": used + 1.0, "granted": granted}

    def child_charged_requests(self, child_run_id: str) -> float:
        """这个孩子**持久**占用掉的请求数（逐次派发前记账 + 失联 reconcile 的结果）。"""

        row = self.get_child_run(str(child_run_id)) or {}
        return float(row.get("budget_used") or 0.0)

    def settle_child_grant(
        self,
        child_run_id: str,
        *,
        state: str,
        actual: float | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """把孩子那份划拨结算回根账本（幂等）。

        这是「按 child 行找划拨」的唯一薄封装：记账本身仍只有 `settle_budget_reservation`
        一处。没有划拨（旧行/测试夹具）时是无操作，返回空 dict。
        """

        row = self.get_child_run(str(child_run_id)) or {}
        root_task_id = str(row.get("root_task_id") or "")
        spawn_identity = str(row.get("spawn_identity") or "")
        if not root_task_id or not spawn_identity:
            return {}
        reservation_id = f"grant:{root_task_id}:{spawn_identity}"
        if self.read_budget_reservation(reservation_id) is None:
            return {}
        return self.settle_budget_reservation(
            reservation_id, state=state, settled_amount=actual, note=str(note or "")
        )

    def reserve_child_grant(
        self,
        root_task_id: str,
        *,
        child_task_id: str,
        spawn_identity: str,
        amount: float,
        unit: str = "model_requests",
        limit: float = DEFAULT_ROOT_REQUEST_LIMIT,
    ) -> tuple[dict[str, Any] | None, str, str]:
        """把根余额的一部分划给孩子：同一个 spawn 身份只划一次（重放拿回同一预留）。"""

        return self.reserve_root_budget(
            root_task_id,
            task_id=child_task_id,
            amount=amount,
            dispatch_identity=f"grant:{spawn_identity}",
            unit=unit,
            reservation_id=f"grant:{root_task_id}:{spawn_identity}",
            limit=limit,
        )

    def create_operation(
        self,
        *,
        operation_id: str,
        turn_id: str,
        attempt_id: str,
        tool_call_id: str,
        tool_name: str,
        args_hash: str,
        status: str = "planned",
        preview: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if status not in {"planned", "running", "applied", "failed", "outcome_unknown", "reconciled", "stale"}:
            raise ValueError("invalid Agent operation status")
        preview_json = json.dumps(
            bounded_value(dict(preview or {}), MAX_INTERACTION_PREVIEW_CHARS),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        if serialized_size(preview_json) > MAX_INTERACTION_PREVIEW_CHARS:
            raise ValueError("operation preview exceeds the Agent payload limit")
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_v2_operations
                (operation_id, project_id, turn_id, attempt_id, tool_call_id, tool_name, args_hash,
                 preview_json, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(operation_id) DO NOTHING
                """,
                (
                    operation_id,
                    self.project_id,
                    turn_id,
                    attempt_id,
                    tool_call_id,
                    tool_name,
                    args_hash,
                    preview_json,
                    status,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE operation_id = ? AND project_id = ?",
                (operation_id, self.project_id),
            ).fetchone()
            if row is not None and any(
                str(row[key]) != str(expected)
                for key, expected in (
                    ("turn_id", turn_id),
                    ("attempt_id", attempt_id),
                    ("tool_call_id", tool_call_id),
                    ("tool_name", tool_name),
                    ("args_hash", args_hash),
                )
            ):
                raise AgentConflict("operation identity conflict")
        return self._operation_row(row)

    @staticmethod
    def _operation_row(row: sqlite3.Row | None) -> dict[str, Any]:
        if row is None:
            return {}
        item = dict(row)
        item["preview"] = _json(item.pop("preview_json", "{}"), {})
        item["result"] = _json(item.pop("result_json", None), None)
        item["error"] = _json(item.pop("error_json", None), None)
        return item

    def get_operation(self, operation_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE operation_id = ? AND project_id = ?",
                (operation_id, self.project_id),
            ).fetchone()
        return self._operation_row(row) if row is not None else None

    def list_operations(self, turn_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE turn_id = ? AND project_id = ? ORDER BY created_at, operation_id",
                (turn_id, self.project_id),
            ).fetchall()
        return [self._operation_row(row) for row in rows]

    def find_applied_operation(
        self,
        *,
        turn_id: str,
        tool_name: str,
        args_hash: str,
    ) -> dict[str, Any] | None:
        """Find an exact applied intent without relying on provider call IDs.

        Matching requires the registered tool name and the complete argument
        fingerprint; a name or entity label alone must never merge intents.
        """

        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE project_id = ? AND turn_id = ? "
                "AND tool_name = ? AND args_hash = ? AND status IN ('applied', 'reconciled') "
                "ORDER BY updated_at DESC, operation_id DESC",
                (self.project_id, turn_id, tool_name, args_hash),
            ).fetchall()
        for row in rows:
            operation = self._operation_row(row)
            if operation.get("status") == "applied":
                return operation
            result = operation.get("result")
            if isinstance(result, Mapping) and result.get("reconciled_as") == "applied":
                return operation
        return None

    def update_operation(
        self,
        operation_id: str,
        *,
        status: str,
        result: Any = None,
        error: Any = None,
        attempt_id: str | None = None,
        worker_id: str | None = None,
        lease_token: str | None = None,
        expected_statuses: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        allowed_statuses = {"planned", "running", "applied", "failed", "outcome_unknown", "reconciled", "stale"}
        if status not in allowed_statuses:
            raise ValueError("invalid Agent operation status")
        now = _now()
        with self._lock, self._connect() as connection:
            current_row = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE operation_id = ? AND project_id = ?",
                (operation_id, self.project_id),
            ).fetchone()
            if current_row is None:
                raise KeyError("agent operation not found")
            current_status = str(current_row["status"])
            if expected_statuses is not None and current_status not in set(expected_statuses):
                raise AgentConflict("agent operation status changed before the update")
            if current_status == "outcome_unknown":
                if status == "outcome_unknown":
                    return self._operation_row(current_row)
                raise AgentConflict("operation outcome is unknown and must be reconciled")
            if current_status in {"applied", "reconciled"} and status == current_status:
                return self._operation_row(current_row)
            if current_status == "stale" and status == current_status:
                return self._operation_row(current_row)
            if current_status in {"applied", "reconciled"} and status != current_status:
                raise AgentConflict("agent operation is already terminal")
            if current_status == "stale" and status != current_status:
                if attempt_id or worker_id or lease_token:
                    raise AgentConflict("stale operation requires a new preview")
                # Preserve compatibility for direct, non-service registry
                # tests that explicitly record their own terminal failure.
                if status != "failed":
                    raise AgentConflict("stale operation requires a new preview")
            if current_status in {"planned", "running"} and status != current_status:
                if attempt_id or worker_id or lease_token:
                    if not attempt_id or not worker_id or not lease_token:
                        raise AgentConflict("a complete Agent lease is required for operation updates")
                    attempt = self._lease_matches(
                        connection,
                        attempt_id,
                        worker_id=worker_id,
                        lease_token=lease_token,
                    )
                    if attempt is None or str(current_row["attempt_id"]) != attempt_id or attempt["status"] != "running":
                        raise AgentConflict("agent operation lease is no longer active")
                # Direct registry tests can use a store journal without a
                # worker token.  Production AgentService always supplies the
                # lease below; the status CAS still protects stale recovery.
            elif attempt_id is not None or worker_id is not None or lease_token is not None:
                if not attempt_id or not worker_id or not lease_token:
                    raise AgentConflict("a complete Agent lease is required for operation updates")
                attempt = self._lease_matches(
                    connection,
                    attempt_id,
                    worker_id=worker_id,
                    lease_token=lease_token,
                )
                if attempt is None or str(current_row["attempt_id"]) != attempt_id:
                    raise AgentConflict("agent operation lease is no longer active")
            cursor = connection.execute(
                "UPDATE agent_v2_operations SET status = ?, result_json = ?, error_json = ?, updated_at = ? WHERE operation_id = ? AND project_id = ? AND status = ?",
                (
                    status,
                    json.dumps(bounded_value(result, 12_000), ensure_ascii=False, separators=(",", ":")) if result is not None else None,
                    json.dumps(bounded_value(error, 4_000), ensure_ascii=False, separators=(",", ":")) if error is not None else None,
                    now,
                    operation_id,
                    self.project_id,
                    current_status,
                ),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("agent operation status changed before the update")
            row = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE operation_id = ? AND project_id = ?",
                (operation_id, self.project_id),
            ).fetchone()
        return self._operation_row(row)

    def reconcile_operation(
        self,
        operation_id: str,
        *,
        decision: str,
        current_hash: str | None,
        current_revision_id: str | None = None,
        result: Any = None,
    ) -> dict[str, Any]:
        """Reconcile a mutating operation only when durable state proves it."""

        if decision not in {"applied", "not_applied"}:
            raise ValueError("unsupported operation reconcile decision")
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE operation_id = ? AND project_id = ?",
                (operation_id, self.project_id),
            ).fetchone()
            if row is None:
                raise KeyError("agent operation not found")
            if str(row["status"]) != "outcome_unknown":
                raise AgentConflict("only unknown operations can be reconciled")
            tool_name = str(row["tool_name"])
            external_binding = _json(row["preview_json"], {}).get("mcp_binding") if isinstance(
                _json(row["preview_json"], {}), Mapping
            ) else None
            if isinstance(external_binding, Mapping):
                # 外部（MCP）operation：本地没有可读的目标文件，证据就是调用方带回来的
                # 只读业务观察。这里只做两件事：拒绝没有证据的收敛，以及在 `outcome_unknown`
                # 上做 CAS。证据与操作身份的绑定由 `mcp_reconciliation` 在调用前核对。
                if not isinstance(result, Mapping) or result.get("reconciled_as") != decision:
                    raise AgentConflict(
                        "external reconciliation requires the bound evidence payload"
                    )
                reconciled_result = {
                    "reconciled_as": decision,
                    "verified": True,
                    "evidence": bounded_value(dict(result.get("evidence") or {}), 12_000),
                    "mcp_binding": bounded_value(dict(external_binding), 4_000),
                    "source": "mcp_read_only_verification",
                }
            elif tool_name == "apply_story_proposals" and decision == "not_applied":
                reconciled_result = self._verify_story_changeset_not_applied(
                    row,
                    operation_id=operation_id,
                    current_hash=current_hash,
                )
            elif tool_name == "apply_story_proposals":
                preview = _json(row["preview_json"], {})
                proposal_ids = preview.get("proposal_ids") if isinstance(preview, Mapping) else None
                baseline = preview.get("approval_baseline") if isinstance(preview, Mapping) else None
                versions = baseline.get("proposal_versions") if isinstance(baseline, Mapping) else None
                if (
                    not isinstance(proposal_ids, list)
                    or len(proposal_ids) != 1
                    or not isinstance(versions, Mapping)
                    or set(versions) != {str(proposal_ids[0])}
                ):
                    raise AgentConflict("only one confirmed story changeset can be reconciled")
                proposal_id = str(proposal_ids[0])
                proposal = self.story_store.get_proposal(proposal_id)
                if (
                    proposal is None
                    or proposal.get("kind") != "story_changeset"
                    or proposal.get("status") != "committed"
                    or str(versions.get(proposal_id) or "") != str(proposal.get("payload_hash") or "")
                ):
                    raise AgentConflict("the confirmed story changeset is not committed at its approved version")
                from .document_store import DocumentStore
                from .story_material_operations import get_operation as get_story_operation

                receipt = get_story_operation(self.story_store, f"story_changeset:{proposal_id}")
                receipt_result = receipt.get("result") if isinstance(receipt, Mapping) else None
                if (
                    not isinstance(receipt, Mapping)
                    or receipt.get("status") != "completed"
                    or not isinstance(receipt_result, Mapping)
                ):
                    raise AgentConflict("the story changeset has no completed business receipt")
                expected_args_hash = str(row["args_hash"] or "")
                if (
                    str(current_hash or "") != expected_args_hash
                    or str(receipt_result.get("agent_operation_id") or "") != operation_id
                    or str(receipt_result.get("agent_operation_args_hash") or "") != expected_args_hash
                    or str(receipt_result.get("proposal_id") or "") != proposal_id
                ):
                    raise AgentConflict("the story receipt does not match this Agent operation")
                commit_id = str(receipt_result.get("commit_id") or "")
                commit = self.story_store.get_commit(commit_id) if commit_id else None
                if commit is None:
                    raise AgentConflict("the story changeset receipt has no readable Story Commit")
                batch_id = f"story_engine_documents:{proposal_id}"
                batch = DocumentStore(self.story_store).get_story_engine_batch(batch_id)
                document_sync_required = receipt_result.get("document_sync_required") is True
                if document_sync_required:
                    manifest = batch.get("manifest") if isinstance(batch, Mapping) else None
                    database_result = manifest.get("database_result") if isinstance(manifest, Mapping) else None
                    manifest_commit = (
                        database_result.get("commit")
                        if isinstance(database_result, Mapping)
                        else None
                    )
                    if (
                        batch is None
                        or batch.get("status") != "applied"
                        or not isinstance(manifest, Mapping)
                        or manifest.get("agent_operation_id") != operation_id
                        or manifest.get("agent_operation_args_hash") != expected_args_hash
                        or not isinstance(manifest_commit, Mapping)
                        or str(manifest_commit.get("id") or "") != commit_id
                    ):
                        raise AgentConflict("story documents are not durably synchronized for this operation")
                    sync_status = "applied"
                    sync_operation_id = batch_id
                else:
                    if batch is not None:
                        raise AgentConflict("an unexpected document batch prevents story operation reconciliation")
                    sync_status = "not_required"
                    sync_operation_id = None
                reconciled_result = {
                    "reconciled_as": "applied",
                    "verified": True,
                    "project_id": self.project_id,
                    "applied": [{
                        "proposal_id": proposal_id,
                        "kind": "story_changeset",
                        "status": "committed",
                        "commit_id": commit_id,
                    }],
                    "failed": None,
                    "requested_count": 1,
                    "committed_count": 1,
                    "already_committed_count": 0,
                    "failed_count": 0,
                    "not_attempted_proposal_ids": [],
                    "complete": True,
                    "document_sync": {
                        "operation_id": sync_operation_id,
                        "sync_status": sync_status,
                        "error_code": "",
                    },
                    "commit": commit,
                    "message": "Story Commit 与文档回执均已核实；没有重复写入。",
                }
            elif tool_name not in {"write_file", "apply_patch", "write_chapter"}:
                raise AgentConflict("this operation type cannot be reconciled automatically")
            else:
                preview = _json(row["preview_json"], {})
                expected_hash = preview.get("after_hash") if decision == "applied" else preview.get("before_hash")
                if expected_hash is None:
                    hash_matches = current_hash is None
                else:
                    hash_matches = str(current_hash or "") == str(expected_hash)
                if not hash_matches:
                    raise AgentConflict("current target hash does not prove the requested reconcile decision")
                if tool_name == "write_chapter":
                    expected_revision_id = str(preview.get("expected_revision_id") or "").strip()
                    actual_revision_id = str(current_revision_id or "").strip()
                    if not expected_revision_id or not actual_revision_id:
                        raise AgentConflict("chapter revision evidence is required to reconcile write_chapter")
                    if decision == "applied" and actual_revision_id == expected_revision_id:
                        raise AgentConflict("current chapter revision does not prove write_chapter was applied")
                    if decision == "not_applied" and actual_revision_id != expected_revision_id:
                        raise AgentConflict("current chapter revision does not prove write_chapter was not applied")
            now = _now()
            if tool_name != "apply_story_proposals":
                reconciled_result = {
                    "reconciled_as": decision,
                    "verified": True,
                }
                if isinstance(result, Mapping):
                    reconciled_result.update(bounded_value(dict(result), 12_000))
            cursor = connection.execute(
                "UPDATE agent_v2_operations SET status = 'reconciled', result_json = ?, error_json = NULL, updated_at = ? WHERE operation_id = ? AND project_id = ? AND status = 'outcome_unknown'",
                (
                    json.dumps(
                        reconciled_result,
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                    now,
                    operation_id,
                    self.project_id,
                ),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("operation status changed before reconcile")
            result = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE operation_id = ? AND project_id = ?",
                (operation_id, self.project_id),
            ).fetchone()
            turn = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (row["turn_id"], self.project_id),
            ).fetchone()
            attempt = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (row["attempt_id"], self.project_id),
            ).fetchone()
            event = self._append_event_connection(
                connection,
                str(turn["session_id"] if turn is not None else ""),
                turn_id=str(row["turn_id"]),
                run_id=str(attempt["run_id"] if attempt is not None else f"agent_run_reconcile_{uuid.uuid4().hex}"),
                attempt_id=str(row["attempt_id"]),
                event_type="operation_reconciled",
                status="reconciled",
                payload={"operation_id": operation_id, "tool_name": tool_name, "decision": decision},
                created_at=now,
            ) if turn is not None else None
        operation = self._operation_row(result)
        operation["event"] = self._event_row(event) if event is not None else None
        return operation

    def _verify_story_changeset_not_applied(
        self,
        operation: sqlite3.Row,
        *,
        operation_id: str,
        current_hash: str | None,
    ) -> dict[str, Any]:
        expected_args_hash = str(operation["args_hash"] or "")
        if not expected_args_hash or str(current_hash or "") != expected_args_hash:
            raise AgentConflict("the Agent operation hash does not match the unknown operation")
        preview = _json(operation["preview_json"], {})
        proposal_ids = preview.get("proposal_ids") if isinstance(preview, Mapping) else None
        baseline = preview.get("approval_baseline") if isinstance(preview, Mapping) else None
        versions = baseline.get("proposal_versions") if isinstance(baseline, Mapping) else None
        if (
            not isinstance(proposal_ids, list)
            or len(proposal_ids) != 1
            or not isinstance(versions, Mapping)
            or set(versions) != {str(proposal_ids[0])}
        ):
            raise AgentConflict("only one confirmed story changeset can be reconciled")
        proposal_id = str(proposal_ids[0])
        proposal = self.story_store.get_proposal(proposal_id)
        if (
            proposal is None
            or proposal.get("kind") != "story_changeset"
            or proposal.get("status") != "pending"
            or str(versions.get(proposal_id) or "") != str(proposal.get("payload_hash") or "")
        ):
            raise AgentConflict("the story changeset is not pending at its approved version")

        from .document_store import DocumentStore
        from .story_material_operations import get_operation as get_story_operation

        if get_story_operation(self.story_store, f"story_changeset:{proposal_id}") is not None:
            raise AgentConflict("a story changeset business receipt prevents not-applied reconciliation")
        batch_id = f"story_engine_documents:{proposal_id}"
        batch = DocumentStore(self.story_store).get_story_engine_batch(batch_id)
        manifest = batch.get("manifest") if isinstance(batch, Mapping) else None
        files = manifest.get("files") if isinstance(manifest, Mapping) else None
        database_result = manifest.get("database_result") if isinstance(manifest, Mapping) else None
        if (
            batch is None
            or batch.get("status") != "failed"
            or batch.get("error_code") != "database_not_committed"
            or not isinstance(manifest, Mapping)
            or manifest.get("database_committed") is not False
            or not isinstance(database_result, Mapping)
            or bool(database_result)
            or manifest.get("agent_operation_id") != operation_id
            or manifest.get("agent_operation_args_hash") != expected_args_hash
            or not isinstance(files, list)
            or not files
            or any(
                not isinstance(item, Mapping)
                or item.get("status") != "pending"
                or item.get("attempts") != 0
                for item in files
            )
        ):
            raise AgentConflict("the story document journal does not prove a pre-commit no-op")
        return {
            "reconciled_as": "not_applied",
            "verified": True,
            "project_id": self.project_id,
            "proposal_id": proposal_id,
            "proposal_status": "pending",
            "document_sync": {
                "operation_id": batch_id,
                "sync_status": "not_committed",
                "error_code": "database_not_committed",
            },
            "message": "已核实数据库事务未提交；故事变更集仍是待审候选。",
        }

    def has_unknown_outcome_operation(self, turn_id: str) -> bool:
        """True when this turn holds an operation whose effect is explicitly unknown.

        This is the dispatch barrier used by the tool gateway: until business evidence
        settles it, no further mutation (local or external) may be dispatched on top.
        A *reconciled* row is not unknown any more and does not block.
        """

        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM agent_v2_operations WHERE turn_id = ? AND project_id = ? "
                "AND status = 'outcome_unknown' LIMIT 1",
                (turn_id, self.project_id),
            ).fetchone()
        return row is not None

    def has_unknown_mutating_operation(self, turn_id: str) -> bool:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT status, result_json FROM agent_v2_operations WHERE turn_id = ? AND project_id = ? AND status IN ('planned', 'running', 'outcome_unknown', 'reconciled')",
                (turn_id, self.project_id),
            ).fetchall()
        for row in rows:
            if str(row["status"]) != "reconciled":
                return True
            result = _json(row["result_json"], {})
            if isinstance(result, Mapping) and result.get("reconciled_as") == "applied":
                return True
        return False

    def has_reconciled_applied_operation(self, turn_id: str) -> bool:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT result_json FROM agent_v2_operations WHERE turn_id = ? AND project_id = ? AND status = 'reconciled'",
                (turn_id, self.project_id),
            ).fetchall()
        return any((_json(row["result_json"], {}) or {}).get("reconciled_as") == "applied" for row in rows)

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

    @staticmethod
    def _recovery_candidate_spec(turn: sqlite3.Row, *, failure_code: str) -> dict[str, Any] | None:
        context = _json(turn["context_json"], {})
        context = context if isinstance(context, Mapping) else {}
        # New ordinary-chat turns persist an explicit null to distinguish "no draft
        # artifact was intended" from older turn rows that predate this marker.
        if "recovery_artifact_spec" in context and context.get("recovery_artifact_spec") is None:
            return None
        raw_snapshot = context.get("recovery_source_snapshot")
        raw_snapshot = raw_snapshot if isinstance(raw_snapshot, Mapping) else {}
        raw_schema_version = raw_snapshot.get("schema_version")
        source_snapshot: dict[str, Any] = {
            "schema_version": raw_schema_version
            if isinstance(raw_schema_version, int) and not isinstance(raw_schema_version, bool)
            else 1,
            "availability": str(raw_snapshot.get("availability") or "captured")[:20]
            if raw_snapshot
            else "unavailable",
        }
        for key, limit in (
            ("chapter_id", 128),
            ("chapter_revision_id", 128),
            ("chapter_content_hash", 128),
            ("target_chapter_id", 128),
            ("target_document_id", 128),
            ("base_fingerprint", 128),
            ("context_preparation_id", 128),
            ("context_fingerprint", 128),
            ("source_versions_fingerprint", 128),
        ):
            value = raw_snapshot.get(key)
            if value is not None and str(value).strip():
                source_snapshot[key] = str(value).strip()[:limit]
        count = raw_snapshot.get("source_version_count")
        if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
            source_snapshot["source_version_count"] = count

        raw_spec = context.get("recovery_artifact_spec") or raw_snapshot.get("artifact_spec")
        raw_spec = raw_spec if isinstance(raw_spec, Mapping) else {}
        kind = str(raw_spec.get("kind") or "assistant_answer").strip()
        if not _ARTIFACT_KIND_RE.fullmatch(kind):
            kind = "assistant_answer"
        spec: dict[str, Any] = {"kind": kind}
        for key in ("target_document_id", "target_chapter_id", "base_fingerprint"):
            value = raw_spec.get(key)
            if value is not None and str(value).strip():
                spec[key] = str(value).strip()[:128]
        raw_manifest = raw_spec.get("source_manifest")
        raw_manifest = raw_manifest if isinstance(raw_manifest, Mapping) else {}
        manifest: dict[str, Any] = {}
        if raw_manifest.get("source") is not None:
            manifest["source"] = str(raw_manifest.get("source") or "")[:40]
        if raw_manifest.get("path") is not None:
            manifest["path"] = str(raw_manifest.get("path") or "")[:512]
        for key in ("start", "end"):
            value = raw_manifest.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                manifest[key] = value
        if raw_manifest.get("chapter_id") is not None:
            manifest["chapter_id"] = str(raw_manifest.get("chapter_id") or "")[:128]
        if not spec.get("target_chapter_id") and turn["chapter_id"]:
            spec["target_chapter_id"] = str(turn["chapter_id"])[:128]
        if not manifest:
            manifest["source"] = "recovery"
        manifest["recovery"] = {
            "failure_code": str(failure_code or "service_restarted")[:80],
            "resolution_state": "open",
            "source_snapshot": source_snapshot,
        }
        spec["source_manifest"] = manifest
        return spec

    def recover_incomplete_turns(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """Boundedly reclaim expired leases and record each transition atomically."""

        batch_limit = max(1, min(200, int(limit)))
        now = _now()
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
                visible_text = str(turn["assistant_text"] or "")
                if visible_text.strip():
                    recovery_spec = self._recovery_candidate_spec(turn, failure_code="service_restarted")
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
                    "UPDATE agent_v2_attempts SET status = 'outcome_unknown', error_code = 'service_restarted', "
                    "error_message = '服务重启时运行结果未知，请核对后继续。', completed_at = ?, lease_token = NULL, "
                    "lease_expires_at = NULL, version = version + 1 WHERE id = ? AND project_id = ? "
                    "AND status = 'running' AND (lease_expires_at IS NULL OR lease_expires_at <= ?) "
                    "AND version = ?",
                    (now, attempt["id"], self.project_id, now, attempt["version"]),
                )
                if transitioned.rowcount != 1:
                    continue
                connection.execute(
                    "UPDATE agent_v2_operations SET status = 'outcome_unknown', error_json = ?, updated_at = ? "
                    "WHERE attempt_id = ? AND status IN ('planned', 'running')",
                    (
                        json.dumps({"code": "service_restarted", "message": "副作用结果未知，请先核对工作区。"}, ensure_ascii=False, separators=(",", ":")),
                        now,
                        attempt["id"],
                    ),
                )
                connection.execute(
                    "UPDATE agent_v2_turns SET status = 'outcome_unknown', "
                    "assistant_text = CASE WHEN EXISTS (SELECT 1 FROM agent_v2_artifacts artifact "
                    "WHERE artifact.project_id = agent_v2_turns.project_id AND artifact.turn_id = agent_v2_turns.id "
                    "AND artifact.attempt_id = agent_v2_turns.current_attempt_id AND artifact.incomplete = 1) "
                    "THEN '' ELSE assistant_text END, error_code = 'service_restarted', "
                    "error_message = '服务重启时运行结果未知，请核对后继续。', pending_json = '', "
                    "version = version + 1, updated_at = ? WHERE id = ? AND project_id = ? "
                    "AND current_attempt_id = ? AND status = 'running'",
                    (now, attempt["turn_id"], self.project_id, attempt["id"]),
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
                    payload={"code": "service_restarted", "retryable": True},
                    created_at=now,
                )
                updated_turn = connection.execute(
                    "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                    (attempt["turn_id"], self.project_id),
                ).fetchone()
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
                    updated_turn = connection.execute(
                        "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                        (turn["id"], self.project_id),
                    ).fetchone()
                    projected = self._turn_row(updated_turn) or {}
                    projected["_recovery_event"] = self._event_row(event)
                    recovered.append(projected)
        return recovered

    def list_queued_attempts(self, *, session_id: str | None = None) -> list[dict[str, Any]]:
        clauses = [
            "project_id = ?",
            "status = 'queued'",
            # planstep 是计划步骤的产品投影：它的恢复由计划驱动持有，普通 Agent
            # 排程/admission 不能领它，否则同一个步骤会出现第二条执行者。
            "turn_id NOT IN (SELECT id FROM agent_v2_turns WHERE project_id = ? "
            "AND json_extract(context_json, '$.kind') = 'planstep')",
        ]
        values: list[Any] = [self.project_id, self.project_id]
        if session_id is not None:
            clauses.append("session_id = ?")
            values.append(session_id)
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM agent_v2_attempts WHERE {' AND '.join(clauses)} ORDER BY created_at, id",
                values,
            ).fetchall()
        return [self._attempt_row(row) for row in rows if row is not None]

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
                _now(),
            ),
        )
        row = connection.execute(
            "SELECT * FROM agent_v2_event_state WHERE project_id = ? AND session_id = ?",
            (self.project_id, session_id),
        ).fetchone()
        if row is None:
            raise AgentConflict("Agent event state could not be initialized")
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
            raise AgentConflict("persisted capability status context is malformed")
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
                raise AgentConflict("persisted capability status row is malformed")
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
                    raise AgentConflict("terminal capability status could not be projected")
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
                raise AgentConflict("terminal capability status could not update its turn")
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
        now = _now()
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
                    raise AgentConflict("a complete Agent lease is required for event writes")
                attempt = self._lease_matches(
                    connection,
                    attempt_id,
                    worker_id=worker_id,
                    lease_token=lease_token,
                )
                if attempt is None or str(attempt["turn_id"]) != turn_id or attempt["status"] != "running":
                    raise AgentConflict("agent event lease is no longer active")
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

        now = _now()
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
                raise AgentConflict("capability status lease is no longer active")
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
                raise AgentConflict("capability status turn is no longer writable")
            context = dict(turn.get("context") or {})
            stored_value = context.get(CAPABILITY_STATUS_CONTEXT_KEY, [])
            if not isinstance(stored_value, list):
                raise AgentConflict("persisted capability status context is malformed")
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
                    raise AgentConflict("persisted capability status row is malformed")
                stored_rows.append(row)
            by_id = {row["request_id"]: row for row in stored_rows}
            if len(by_id) != len(stored_rows):
                raise AgentConflict("persisted capability status rows have duplicate identities")

            for row in normalized:
                previous = by_id.get(row["request_id"])
                if previous is not None and (
                    previous["capability"] != row["capability"]
                    or previous["source_tool_call_id"] != row["source_tool_call_id"]
                ):
                    raise AgentConflict("capability status identity binding changed")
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
                raise AgentConflict("persisted capability status rows exceed the per-turn limit")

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
                    raise AgentConflict("capability status could not be projected")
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
                    raise AgentConflict("capability status turn lease is no longer writable")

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
                    raise AgentConflict("a complete Agent lease is required for event writes")
                attempt = self._lease_matches(
                    connection,
                    identity[2],
                    worker_id=worker_id,
                    lease_token=lease_token,
                )
                if attempt is None or str(attempt["turn_id"]) != identity[0] or attempt["status"] != "running":
                    raise AgentConflict("agent event lease is no longer active")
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
                    created_at=_now(),
                )
                if row is None:
                    raise AgentConflict("agent event append did not produce a durable row")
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
            (self.project_id, session_id, MAX_AGENT_EVENT_RECOVERY_TURNS + 1),
        ).fetchall()
        if len(turns_rows) > MAX_AGENT_EVENT_RECOVERY_TURNS:
            raise AgentConflict(
                f"event recovery snapshot exceeds the {MAX_AGENT_EVENT_RECOVERY_TURNS}-turn limit"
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
        child_runs_by_turn = self._child_runs_for_turns(
            [str(row["id"]) for row in turns_rows]
        ) if turns_rows else {}
        for turn_row in turns_rows:
            turn = self._turn_row(turn_row)
            if turn is None:
                continue
            attempt_rows = connection.execute(
                """SELECT * FROM agent_v2_attempts
                WHERE project_id = ? AND turn_id = ? ORDER BY created_at, id""",
                (self.project_id, str(turn["id"])),
            ).fetchall()
            attempts = [
                value
                for row in attempt_rows
                if (value := self._attempt_row(row)) is not None
            ]
            projected = public_turn(turn) or {}
            public_attempts = []
            for attempt in attempts:
                safe_attempt = public_attempt(attempt)
                if safe_attempt is None:
                    continue
                safe_attempt["feedback"] = feedback_by_attempt.get(str(attempt["id"]))
                public_attempts.append(safe_attempt)
            projected["attempts"] = public_attempts
            projected["usage"] = _aggregate_attempt_usage(attempts)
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
        if timeline_bytes > MAX_AGENT_EVENT_SNAPSHOT_BYTES:
            raise AgentConflict("event recovery snapshot exceeds the 10 MiB safety limit")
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
            "automatic_cleanup_enabled": AGENT_EVENT_RETENTION_AUTO_ENABLED,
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
                raise AgentEventCursorExpired(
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
                    raise AgentConflict(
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
                raise AgentConflict("event compaction must snapshot the current durable watermark")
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
            placeholders = ", ".join("?" for _ in COMPRESSIBLE_AGENT_EVENT_TYPES)
            eligible = connection.execute(
                f"""SELECT id, sequence, type FROM agent_v2_events
                WHERE project_id = ? AND session_id = ? AND sequence <= ?
                  AND type IN ({placeholders}) ORDER BY sequence""",
                (self.project_id, session_id, watermark, *sorted(COMPRESSIBLE_AGENT_EVENT_TYPES)),
            ).fetchall()
            storage_before = self._event_storage_stats(connection, self.story_store.db_path)
            blocked_reason = "active_or_unresolved_turn" if active is not None else None
            candidate_count = 0 if blocked_reason else len(eligible)
            result: dict[str, Any] = {
                "dry_run": bool(dry_run),
                "automatic_cleanup_enabled": AGENT_EVENT_RETENTION_AUTO_ENABLED,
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
                "snapshot_schema_version": AGENT_EVENT_SNAPSHOT_SCHEMA_VERSION,
                "project_id": self.project_id,
                "session_id": session_id,
                "epoch": str(state["epoch"]),
                "watermark": watermark,
                "timeline": timeline,
            }
            projection_json = json.dumps(
                projection, ensure_ascii=False, separators=(",", ":")
            )
            if len(projection_json.encode("utf-8")) > MAX_AGENT_EVENT_SNAPSHOT_BYTES:
                raise AgentConflict("event recovery snapshot exceeds 10 MiB; no events were compacted")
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
                    AGENT_EVENT_SNAPSHOT_SCHEMA_VERSION,
                    watermark,
                    projection_json,
                    _now(),
                ),
            )
            deleted = connection.execute(
                f"""DELETE FROM agent_v2_events
                WHERE project_id = ? AND session_id = ? AND sequence <= ?
                  AND type IN ({placeholders})""",
                (self.project_id, session_id, watermark, *sorted(COMPRESSIBLE_AGENT_EVENT_TYPES)),
            )
            self._after_event_compaction_delete()
            deleted_count = int(deleted.rowcount or 0)
            if deleted_count:
                connection.execute(
                    """UPDATE agent_v2_event_state SET
                        earliest_replayable_sequence = ?, snapshot_watermark = ?,
                        cleanup_enabled = 1, updated_at = ?
                    WHERE project_id = ? AND session_id = ?""",
                    (watermark + 1, watermark, _now(), self.project_id, session_id),
                )
            connection.commit()
            storage_after = self._event_storage_stats(connection, self.story_store.db_path)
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

    def task_id_for_turn(self, turn_id: str) -> str:
        """这个回合属于哪个通用任务（`agent_v2_tasks.task_id`）；没有绑定就是空串。

        「写作任务」用的就是这个 id：它跨 run/attempt 稳定，不能拿某次 run 当永久归属。
        """

        if not turn_id:
            return ""
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT task_id FROM agent_v2_task_batch_items "
                "WHERE project_id = ? AND turn_id = ? LIMIT 1",
                (self.project_id, str(turn_id)),
            ).fetchone()
        return str(row["task_id"]) if row is not None else ""

    def _child_runs_for_turns(self, turn_ids: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
        """这些回合各自的只读子任务（一次查询分组，避免时间线 N+1）。"""

        wanted = [str(item) for item in turn_ids if item]
        if not wanted:
            return {}
        placeholders = ", ".join("?" for _ in wanted)
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? "
                f"AND parent_turn_id IN ({placeholders}) ORDER BY created_at, child_run_id",
                (self.project_id, *wanted),
            ).fetchall()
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
        now = _now()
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
        child_runs_by_turn = self._child_runs_for_turns([str(turn["id"]) for turn in timeline_turns])
        turns = []
        for turn in timeline_turns:
            projected = public_turn(turn) or {}
            children = child_runs_by_turn.get(str(turn["id"]))
            if children:
                # 作者侧的只读子任务状态/结果：投影在 `public_child_run` 里定形状，这里只挂上去。
                projected["child_runs"] = children
            attempts = self.list_attempts(str(turn["id"]))
            public_attempts = []
            for attempt in attempts:
                safe_attempt = public_attempt(attempt)
                if safe_attempt is None:
                    continue
                safe_attempt["feedback"] = feedback_by_attempt.get(str(attempt["id"]))
                public_attempts.append(safe_attempt)
            projected["attempts"] = public_attempts
            projected["usage"] = _aggregate_attempt_usage(attempts)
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
