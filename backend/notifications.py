"""Project-scoped notification inbox.

Notifications are durable, author-facing events derived from the project's
existing durable facts.  They are not a second task queue: reading or marking
one never advances a turn, adopts a proposal, or writes prose.

The inbox is materialized lazily from the same authoritative rows the rest of
the app reads:

* the latest turn of each non-archived Agent session (waiting / unknown /
  failed / newly succeeded);
* pending blueprint drafts and pending canon proposals.

``dedupe_key`` makes repeated syncs idempotent.  Read and dismiss state lives
in the same project database, so a restart or another browser tab sees the
same unread count.
"""

from __future__ import annotations

import base64
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from .agent_store_util import task_status_for_author
from .story_state_base import StoryRevisionError, StoryStateError


ACTIONABLE_TASK_STATUSES = frozenset({"waiting_user", "outcome_unknown", "failed"})
TERMINAL_TASK_STATUSES = frozenset({"succeeded", "failed", "outcome_unknown", "canceled", "expired"})
NOTIFICATION_TONES = frozenset({"info", "success", "warning", "error"})
MAX_NOTIFICATION_LIMIT = 100

# Proposal kinds are stored as identifiers, including custom values from extensions.
# Keep those identifiers out of the inbox without changing navigation targets.
_PROPOSAL_LABELS = {
    "entity": "故事设定",
    "relationship": "关系设定",
    "fact": "故事事实",
    "thread": "故事线",
    "entity_create": "新增设定",
    "entity_update": "修改设定",
    "entity_delete": "删除设定",
    "relationship_create": "新增关系",
    "relationship_update": "修改关系",
    "relationship_delete": "删除关系",
    "fact_create": "新增事实",
    "fact_update": "修改事实",
    "fact_delete": "删除事实",
    "thread_create": "新增故事线",
    "thread_update": "修改故事线",
    "thread_delete": "删除故事线",
    "material_change": "修改故事资料",
    "material_update": "修改故事资料",
    "chapter_create": "新建章节",
    "chapter_update": "修改章节信息",
    "semantic_refactor": "统一修改文中引用",
    "story_changeset": "批量修改故事资料",
    "story_change": "修改设定",
    "story_time_model_update": "调整故事时间规则",
    "story_position_create": "新增故事时点",
    "story_position_precedence_create": "调整事件先后顺序",
}

_TASK_FAILURE_HINTS = {
    "provider_timeout": "模型连接超时，请检查网络后再试。",
    "provider_unavailable": "模型服务暂不可用，请检查连接和模型设置。",
    "provider_auth_failed": "模型服务验证失败，请检查密钥和模型访问权限。",
    "provider_rate_limited": "模型服务收到的请求过多，请稍后再试。",
    "invalid_model_output": "模型的回复格式不符合要求，请在对话中查看详情。",
    "approval_stale": "原文或资料已变化，请重新核对修改建议。",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _decode(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        parsed = json.loads(str(value))
    except (TypeError, ValueError):
        return default
    return parsed if parsed is not None else default


def _encode_cursor(created_at: str, notification_id: str) -> str:
    raw = json.dumps(
        {"v": 1, "created_at": created_at, "id": notification_id},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str) -> tuple[str, str]:
    try:
        padded = str(cursor) + "=" * (-len(str(cursor)) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - malformed cursors share one refusal
        raise StoryStateError("invalid notification cursor") from exc
    if (
        not isinstance(payload, dict)
        or payload.get("v") != 1
        or not isinstance(payload.get("created_at"), str)
        or not isinstance(payload.get("id"), str)
    ):
        raise StoryStateError("invalid notification cursor")
    return str(payload["created_at"]), str(payload["id"])


def _notification(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    target = _decode(item.pop("target_json", None), {})
    if not isinstance(target, dict):
        target = {}
    read_at = item.get("read_at")
    return {
        "id": str(item["id"]),
        "project_id": str(item["project_id"]),
        "kind": str(item["kind"]),
        "title": str(item["title"]),
        "body": str(item.get("body") or ""),
        "tone": str(item.get("tone") or "info"),
        "target": target,
        "created_at": str(item["created_at"]),
        "read_at": str(read_at) if read_at else None,
        "read": bool(read_at),
    }


class NotificationService:
    """Read/write the notification inbox for one project store."""

    def __init__(self, store: Any) -> None:
        self.store = store

    # --- source materialization -------------------------------------------------

    def _latest_agent_turns(self) -> list[dict[str, Any]]:
        """Read the latest turn per session without initializing the Agent DB.

        The notification inbox is often opened before any Agent session exists.
        Opening a missing Agent database here would create an empty file and
        could contend with the Story DB write lock, so a missing file simply
        means there are no task notifications yet.
        """

        path = self.store.agent_db_path
        if not path.is_file():
            return []
        # The Agent store owns its database. Going through a connection helper
        # keeps transactional reads inside that persistence layer and lets the
        # inbox distinguish "no tasks" from "source temporarily unreadable".
        connection = self.store._open_agent_connection()
        try:
            rows = connection.execute(
                    """
                    SELECT t.id AS turn_id, t.session_id, t.status, t.updated_at,
                           CASE WHEN t.status = 'waiting_user' THEN t.pending_json END AS pending,
                           t.error_code, s.title, s.archived, s.id AS session_record_id
                    FROM agent_v2_turns AS t
                    JOIN agent_v2_sessions AS s
                      ON s.id = t.session_id AND s.project_id = t.project_id
                    WHERE t.project_id = ?
                      AND t.rowid = (
                          SELECT MAX(t2.rowid) FROM agent_v2_turns AS t2
                          WHERE t2.session_id = t.session_id
                            AND t2.project_id = t.project_id
                      )
                    """,
                    (self.store.project_id,),
                ).fetchall()
        finally:
            connection.close()
        return [dict(row) for row in rows]

    def _upsert(
        self,
        connection: sqlite3.Connection,
        *,
        dedupe_key: str,
        kind: str,
        title: str,
        body: str,
        tone: str,
        target: Mapping[str, Any],
        created_at: str,
    ) -> str:
        existing = connection.execute(
            "SELECT id FROM notifications WHERE project_id = ? AND dedupe_key = ?",
            (self.store.project_id, dedupe_key),
        ).fetchone()
        target_json = json.dumps(dict(target), ensure_ascii=False, separators=(",", ":"))
        if existing is not None:
            notification_id = str(existing["id"])
            connection.execute(
                """
                UPDATE notifications
                SET kind = ?, title = ?, body = ?, tone = ?, target_json = ?
                WHERE project_id = ? AND id = ?
                """,
                (kind, title, body, tone, target_json, self.store.project_id, notification_id),
            )
            return notification_id
        notification_id = self.store._new_id("notification")
        connection.execute(
            """
            INSERT INTO notifications
            (id, project_id, kind, title, body, tone, target_json, dedupe_key, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                notification_id,
                self.store.project_id,
                kind,
                title,
                body,
                tone if tone in NOTIFICATION_TONES else "info",
                target_json,
                dedupe_key,
                created_at,
            ),
        )
        return notification_id

    def _mark_task_notifications_read(
        self,
        connection: sqlite3.Connection,
        session_id: str,
        *,
        keep_dedupe_key: str | None,
        now: str,
    ) -> None:
        escaped_session = session_id.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        prefix = f"task:{escaped_session}:%"
        if keep_dedupe_key:
            connection.execute(
                """
                UPDATE notifications
                SET read_at = COALESCE(read_at, ?)
                WHERE project_id = ? AND dedupe_key LIKE ? ESCAPE '\\' AND dedupe_key <> ?
                  AND read_at IS NULL
                """,
                (now, self.store.project_id, prefix, keep_dedupe_key),
            )
        else:
            connection.execute(
                """
                UPDATE notifications
                SET read_at = COALESCE(read_at, ?)
                WHERE project_id = ? AND dedupe_key LIKE ? ESCAPE '\\' AND read_at IS NULL
                """,
                (now, self.store.project_id, prefix),
            )

    def _sync_agent_tasks(
        self,
        connection: sqlite3.Connection,
        rows: list[dict[str, Any]],
        *,
        previous_sync: str | None,
        now: str,
    ) -> None:
        recent_cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(
            timespec="microseconds"
        )
        recent_successes = 0
        for row in rows:
            session_id = str(row.get("session_id") or "")
            turn_id = str(row.get("turn_id") or "")
            status = task_status_for_author(str(row.get("status") or ""), row.get("pending"))
            if not session_id or not turn_id:
                continue
            archived = bool(row.get("archived"))
            title = str(row.get("title") or "").strip() or "未命名对话"
            if archived or status not in ACTIONABLE_TASK_STATUSES | {"succeeded"}:
                self._mark_task_notifications_read(
                    connection, session_id, keep_dedupe_key=None, now=now
                )
                continue
            if status == "succeeded":
                updated_at = str(row.get("updated_at") or "")
                dedupe_key = f"task:{session_id}:{turn_id}:succeeded"
                existing = connection.execute(
                    "SELECT 1 FROM notifications WHERE project_id = ? AND dedupe_key = ?",
                    (self.store.project_id, dedupe_key),
                ).fetchone()
                # First sync establishes a baseline instead of replaying every
                # historical success as a fresh notification. Once materialized,
                # later syncs must keep the row (and its read state) untouched.
                if existing is None and (previous_sync is None or updated_at <= previous_sync):
                    # On the very first sync, keep recent completions (last 24h,
                    # capped) so a task that finished while the app was closed is
                    # not silently lost. Older history stays quiet.
                    if not (
                        previous_sync is None
                        and updated_at >= recent_cutoff
                        and recent_successes < 20
                    ):
                        self._mark_task_notifications_read(
                            connection, session_id, keep_dedupe_key=None, now=now
                        )
                        continue
                    recent_successes += 1
                self._upsert(
                    connection,
                    dedupe_key=dedupe_key,
                    kind="task_completed",
                    title="任务已完成",
                    body=f"打开「{title}」查看结果。",
                    tone="success",
                    target={"section": "task", "taskId": session_id, "turnId": turn_id},
                    created_at=now,
                )
                self._mark_task_notifications_read(
                    connection, session_id, keep_dedupe_key=dedupe_key, now=now
                )
                continue
            dedupe_key = f"task:{session_id}:{turn_id}:{status}"
            if status == "waiting_user":
                title_text = "助手在等你回复"
                body = f"打开「{title}」，回答问题或确认下一步操作。"
                tone = "warning"
            elif status == "outcome_unknown":
                title_text = "任务结果待核对"
                body = f"「{title}」的结果还不确定。请先核对对话和作品，再决定是否重试。"
                tone = "error"
            else:
                title_text = "任务未能完成"
                hint = _TASK_FAILURE_HINTS.get(row.get("error_code"))
                body = f"「{title}」中断了。{hint}" if hint else f"打开「{title}」查看失败原因和已完成的步骤。"
                tone = "error"
            self._upsert(
                connection,
                dedupe_key=dedupe_key,
                kind="task_attention",
                title=title_text,
                body=body,
                tone=tone,
                target={"section": "task", "taskId": session_id, "turnId": turn_id},
                created_at=now,
            )
            self._mark_task_notifications_read(
                connection, session_id, keep_dedupe_key=dedupe_key, now=now
            )

    def _retire_missing_task_sessions(
        self, connection: sqlite3.Connection, rows: list[dict[str, Any]], now: str
    ) -> None:
        live_sessions = {str(row.get("session_id") or "") for row in rows}
        for row in connection.execute(
            "SELECT dedupe_key FROM notifications WHERE project_id = ? "
            "AND dedupe_key LIKE 'task:%' AND read_at IS NULL",
            (self.store.project_id,),
        ).fetchall():
            parts = str(row["dedupe_key"]).split(":")
            session_id = parts[1] if len(parts) > 1 else ""
            if session_id and session_id not in live_sessions:
                self._mark_task_notifications_read(
                    connection, session_id, keep_dedupe_key=None, now=now
                )

    def _sync_proposals(self, connection: sqlite3.Connection, now: str) -> None:
        chapters = {
            str(row["id"]): str(row["title"] or "")
            for row in connection.execute(
                "SELECT id, title FROM chapters WHERE project_id = ?",
                (self.store.project_id,),
            ).fetchall()
        }
        active_keys: set[str] = set()
        blueprint_rows = connection.execute(
            """
            SELECT id, scope_key FROM story_blueprint_drafts
            WHERE project_id = ? AND status = 'proposed'
            """,
            (self.store.project_id,),
        ).fetchall()
        for row in blueprint_rows:
            draft_id = str(row["id"])
            scope_key = str(row["scope_key"] or "")
            if scope_key == "book":
                scope_label = "全书蓝图"
            else:
                chapter_id = scope_key.split(":", 1)[1] if ":" in scope_key else scope_key
                scope_label = chapters.get(chapter_id) or "章节蓝图"
            dedupe_key = f"proposal:blueprint:{draft_id}"
            active_keys.add(dedupe_key)
            self._upsert(
                connection,
                dedupe_key=dedupe_key,
                kind="proposal_pending",
                title="蓝图提案等待审阅",
                body=f"查看「{scope_label}」的新提案，再决定采用或驳回。",
                tone="info",
                target={
                    "section": "version",
                    "tab": "proposals",
                    "proposalId": draft_id,
                    "proposalKind": "blueprint",
                },
                created_at=now,
            )
        canon_rows = connection.execute(
            """
            SELECT id, kind FROM proposals
            WHERE project_id = ? AND status = 'pending'
            """,
            (self.store.project_id,),
        ).fetchall()
        for row in canon_rows:
            proposal_id = str(row["id"])
            label = _PROPOSAL_LABELS.get(row["kind"])
            proposal = f"「{label}」提案" if label else "这份设定提案"
            dedupe_key = f"proposal:canon:{proposal_id}"
            active_keys.add(dedupe_key)
            self._upsert(
                connection,
                dedupe_key=dedupe_key,
                kind="proposal_pending",
                title="设定提案等待审阅",
                body=f"查看{proposal}，再决定是否采用。",
                tone="info",
                target={
                    "section": "version",
                    "tab": "proposals",
                    "proposalId": proposal_id,
                    "proposalKind": "canon",
                },
                created_at=now,
            )
        # A proposal that was adopted/rejected no longer needs attention. Keep
        # the row as history, but clear its unread state.
        if active_keys:
            placeholders = ", ".join("?" for _ in active_keys)
            connection.execute(
                f"""
                UPDATE notifications
                SET read_at = COALESCE(read_at, ?)
                WHERE project_id = ? AND dedupe_key LIKE 'proposal:%'
                  AND dedupe_key NOT IN ({placeholders}) AND read_at IS NULL
                """,
                (now, self.store.project_id, *sorted(active_keys)),
            )
        else:
            connection.execute(
                """
                UPDATE notifications
                SET read_at = COALESCE(read_at, ?)
                WHERE project_id = ? AND dedupe_key LIKE 'proposal:%' AND read_at IS NULL
                """,
                (now, self.store.project_id),
            )

    def sync_from_sources(self) -> None:
        """Materialize durable facts into notifications without side effects."""

        agent_rows = self._latest_agent_turns()
        with self.store.transaction(immediate=True) as connection:
            previous_row = connection.execute(
                "SELECT value FROM schema_meta WHERE key = ?",
                (f"notifications_synced_at:{self.store.project_id}",),
            ).fetchone()
            previous_sync = str(previous_row[0]) if previous_row else None
            now = _now()
            self._sync_agent_tasks(
                connection, agent_rows, previous_sync=previous_sync, now=now
            )
            self._retire_missing_task_sessions(connection, agent_rows, now)
            self._sync_proposals(connection, now)
            connection.execute(
                """
                INSERT INTO schema_meta (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (f"notifications_synced_at:{self.store.project_id}", now),
            )

    # --- inbox reads and author actions -----------------------------------------

    def list(
        self,
        *,
        limit: int = 50,
        cursor: str | None = None,
        unread_only: bool = False,
    ) -> dict[str, Any]:
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_NOTIFICATION_LIMIT:
            raise StoryStateError(f"limit must be between 1 and {MAX_NOTIFICATION_LIMIT}")
        self.sync_from_sources()
        clauses = ["project_id = ?", "dismissed_at IS NULL"]
        params: list[Any] = [self.store.project_id]
        if unread_only:
            clauses.append("read_at IS NULL")
        if cursor:
            created_at, notification_id = _decode_cursor(cursor)
            clauses.append("(created_at < ? OR (created_at = ? AND id < ?))")
            params.extend([created_at, created_at, notification_id])
        params.append(limit + 1)
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM notifications WHERE {' AND '.join(clauses)} "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
            unread_count = int(
                connection.execute(
                    "SELECT COUNT(*) FROM notifications WHERE project_id = ? "
                    "AND read_at IS NULL AND dismissed_at IS NULL",
                    (self.store.project_id,),
                ).fetchone()[0]
            )
        has_more = len(rows) > limit
        page = rows[:limit]
        next_cursor = None
        if has_more and page:
            last = page[-1]
            next_cursor = _encode_cursor(str(last["created_at"]), str(last["id"]))
        return {
            "project_id": self.store.project_id,
            "notifications": [_notification(row) for row in page],
            "unread_count": unread_count,
            "next_cursor": next_cursor,
            "has_more": has_more,
        }

    def mark_read(self, notification_id: str) -> dict[str, Any]:
        now = _now()
        with self.store._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE notifications
                SET read_at = COALESCE(read_at, ?)
                WHERE project_id = ? AND id = ? AND dismissed_at IS NULL
                """,
                (now, self.store.project_id, str(notification_id)),
            )
            row = connection.execute(
                "SELECT * FROM notifications WHERE project_id = ? AND id = ? AND dismissed_at IS NULL",
                (self.store.project_id, str(notification_id)),
            ).fetchone()
        if row is None or cursor.rowcount == 0:
            raise StoryRevisionError(
                "notification_not_found", "通知不存在或已被移除。", status=404
            )
        return _notification(row)

    def mark_all_read(self) -> dict[str, Any]:
        now = _now()
        with self.store._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE notifications
                SET read_at = COALESCE(read_at, ?)
                WHERE project_id = ? AND read_at IS NULL AND dismissed_at IS NULL
                """,
                (now, self.store.project_id),
            )
            unread_count = int(
                connection.execute(
                    "SELECT COUNT(*) FROM notifications WHERE project_id = ? "
                    "AND read_at IS NULL AND dismissed_at IS NULL",
                    (self.store.project_id,),
                ).fetchone()[0]
            )
        return {"marked": int(cursor.rowcount), "unread_count": unread_count}

    def dismiss(self, notification_id: str) -> dict[str, Any]:
        now = _now()
        with self.store._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE notifications
                SET dismissed_at = COALESCE(dismissed_at, ?),
                    read_at = COALESCE(read_at, ?)
                WHERE project_id = ? AND id = ? AND dismissed_at IS NULL
                """,
                (now, now, self.store.project_id, str(notification_id)),
            )
        if cursor.rowcount != 1:
            raise StoryRevisionError(
                "notification_not_found", "通知不存在或已被移除。", status=404
            )
        return {"dismissed": True, "id": str(notification_id)}
