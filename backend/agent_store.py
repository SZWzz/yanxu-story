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
from pathlib import Path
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
from .agent_store_compaction import (
    decode_transcript_inline_payload,
    prune_turn_superseded_noise_connection,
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
    NULL AS task_id, NULL AS item_id
    FROM agent_v2_artifacts AS artifact"""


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


def _strip_suspend_detail(details: Any) -> Any:
    if not isinstance(details, Mapping) or "storyide_suspend" not in details:
        return details
    cleaned = dict(details)
    cleaned.pop("storyide_suspend", None)
    return cleaned


def _sanitize_failed_turn_history(
    connection: sqlite3.Connection,
    *,
    project_id: str,
    turn_id: str,
    history: Any,
) -> list[Any]:
    """Prepare a failed/unknown turn's durable history for a subsequent submit turn.

    - Reconciles any suspended ``toolResult`` placeholders against ``agent_v2_interactions``
      so answered questions carry the author's real answer and unanswered/unexecuted calls
      are explicitly marked as not executed (without ``storyide_suspend``).
    - Strips trailing provider ``error``/``aborted`` assistant frames so the next turn
      starts cleanly from the last valid tool/message boundary.
    """
    if not isinstance(history, list):
        return []
    interactions = connection.execute(
        "SELECT tool_call_id, kind, status, decision_json FROM agent_v2_interactions"
        " WHERE turn_id = ? AND project_id = ?",
        (turn_id, project_id),
    ).fetchall()
    interaction_by_call: dict[str, sqlite3.Row] = {
        str(row["tool_call_id"] or ""): row
        for row in interactions
        if str(row["tool_call_id"] or "")
    }
    rewritten: list[Any] = []
    for item in history:
        if isinstance(item, Mapping) and str(item.get("role") or "") == "toolResult":
            call_id = str(item.get("tool_call_id") or "")
            details = item.get("details")
            is_suspended = isinstance(details, Mapping) and bool(details.get("storyide_suspend"))
            row = interaction_by_call.get(call_id)
            if row is not None and (is_suspended or str(row["status"]) in {"expired", "canceled", "pending"}):
                status = str(row["status"] or "")
                kind = str(row["kind"] or "")
                decision = _json(row["decision_json"], {})
                if not isinstance(decision, Mapping):
                    decision = {}
                entry = dict(item)
                cleaned_details = _strip_suspend_detail(details)
                if cleaned_details is not None:
                    entry["details"] = cleaned_details
                if status == "resolved" and kind == "question" and "answer" in decision:
                    answer_payload = json.dumps(
                        {"status": "answered", "answer": decision["answer"]},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    content = entry.get("content")
                    if isinstance(content, str) or content is None:
                        entry["content"] = answer_payload
                    else:
                        entry["content"] = [{"type": "text", "text": answer_payload}]
                    entry["is_error"] = False
                elif status == "resolved" and is_suspended:
                    interrupted_text = "作者已处理确认，但该回合随后中断，此工具未执行。"
                    content = entry.get("content")
                    if isinstance(content, str) or content is None:
                        entry["content"] = interrupted_text
                    else:
                        entry["content"] = [{"type": "text", "text": interrupted_text}]
                    entry["is_error"] = True
                else:
                    content = entry.get("content")
                    if isinstance(content, str) or content is None:
                        entry["content"] = UNANSWERED_TOOL_RESULT_TEXT
                    else:
                        entry["content"] = [{"type": "text", "text": UNANSWERED_TOOL_RESULT_TEXT}]
                    entry["is_error"] = True
                rewritten.append(entry)
                continue
        rewritten.append(item)
    while rewritten:
        tail = rewritten[-1]
        if (
            isinstance(tail, Mapping)
            and str(tail.get("role") or "") == "assistant"
            and str(tail.get("stop_reason") or "").lower() in {"error", "aborted"}
        ):
            rewritten.pop()
            continue
        if isinstance(tail, Mapping) and str(tail.get("role") or "") == "user":
            rewritten.pop()
            continue
        break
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


from .agent_store_compression import AgentCompressionStoreMixin
from .agent_store_child_runs import AgentChildRunStoreMixin
from .agent_store_budgets import AgentBudgetStoreMixin
from .agent_store_operations import AgentOperationStoreMixin
from .agent_store_events import AgentEventStoreMixin


class AgentStore(AgentCompressionStoreMixin, AgentChildRunStoreMixin, AgentBudgetStoreMixin, AgentOperationStoreMixin, AgentEventStoreMixin):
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
            try:
                payload = decode_transcript_inline_payload(str(row["payload_json"]))
            except ValueError as exc:
                raise AgentConflict("原始记录无法解压") from exc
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
            }
            ensure_payload_within_limit(execution_payload)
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
                    json.dumps(base_history_value, ensure_ascii=False),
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
                    turn.id IS NULL OR turn.status NOT IN (
                        'succeeded', 'completed', 'failed', 'canceled', 'expired', 'outcome_unknown'
                    )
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
                updated_row = connection.execute(
                    "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                    (str(qrow["id"]), self.project_id),
                ).fetchone()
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
            execution_payload = {
                "prompt": prompt,
                "context": context_value,
                "config": dict(config or {}),
                "base_history_ref": {
                    "project_id": self.project_id,
                    "session_id": session_id,
                },
                "chapter_id": chapter_id or session.get("chapter_id"),
            }
            ensure_payload_within_limit(execution_payload)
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
            self._ensure_recovery_work_capacity_connection(connection)
            ensure_queue_capacity(
                connection,
                project_id=self.project_id,
                session_id=session_id,
                agent_connection=connection,
                story_connection=story_connection,
            )
            base_history_value = list(session.get("message_history") or [])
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
                    json.dumps(base_history_value, ensure_ascii=False),
                    json.dumps(dict(config or {}), ensure_ascii=False, separators=(",", ":")),
                    now,
                ),
            )
            connection.execute(
                "UPDATE agent_v2_sessions SET updated_at = ? WHERE id = ? AND project_id = ?",
                (now, session_id, self.project_id),
            )
            created_row = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
            return (self._turn_row(created_row) or {}, "created")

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
        items = list(pending.get("items") or [])
        if not items or len(items) > MAX_INTERACTION_ITEMS:
            raise ValueError("deferred interaction payload exceeds the item limit")
        item_kinds = [str(item.get("kind") or pending.get("kind") or "approval") for item in items]
        all_child_wait = bool(item_kinds) and all(kind == "child_wait" for kind in item_kinds)
        # `child_wait` 等待的是服务端驱动的后台子任务，不套用 30 分钟作者审批超时。
        expiry: str | None = None if all_child_wait else self._lease_expiry(expires_in_seconds)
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

        previous_attempt_id = str(turn["current_attempt_id"] or interaction.get("attempt_id") or "")
        previous_attempt = connection.execute(
            "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
            (previous_attempt_id, self.project_id),
        ).fetchone()
        # Idempotency is scoped to this interaction. A turn can contain
        # several sequential question/approval pauses, so an older
        # ``approval_resume`` attempt must not block a new one.
        existing_resume_id = str(interaction.get("resume_attempt_id") or "")
        if existing_resume_id:
            existing_resume = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (existing_resume_id, self.project_id),
            ).fetchone()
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
            prune_turn_superseded_noise_connection(
                connection,
                project_id=self.project_id,
                session_id=session_id,
                turn_id=turn_id,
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
            if status in {"failed", "canceled", "cancelled"}:
                prune_turn_superseded_noise_connection(
                    connection,
                    project_id=self.project_id,
                    session_id=str(attempt["session_id"]),
                    turn_id=str(attempt["turn_id"]),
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

    def recover_incomplete_turns(
        self,
        *,
        limit: int = 50,
        current_worker_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Boundedly reclaim expired leases and record each transition atomically."""

        batch_limit = max(1, min(200, int(limit)))
        normalized_current_worker = str(current_worker_id or "").strip()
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
