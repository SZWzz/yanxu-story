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
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

from .agent_authorization import normalize_authorization_mode
from .agent_contracts import public_event, public_operation, public_session, public_turn
from .agent_limits import bounded_value, serialized_size
from .story_state import StoryStateError, StoryStateStore


SESSION_ARCHIVES = ("active", "archived", "all")
CURSOR_SEPARATOR = "|"

# A kind is a machine token the workflow chooses (`draft`, `outline`, `audit`), not free
# text: the UI maps it to a label and a target binding, so a stray kind would render as
# an unlabeled object nobody can apply.
_ARTIFACT_KIND_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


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


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json(value: Any, default: Any) -> Any:
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


class AgentConflict(ValueError):
    """A durable Agent state change lost a version/lease/CAS race."""

    status_code = 409


class AgentExpired(AgentConflict):
    status_code = 410


TERMINAL_TURN_STATUSES = {"succeeded", "failed", "canceled", "expired", "outcome_unknown"}
ACTIVE_ATTEMPT_STATUSES = {"queued", "running", "waiting_user"}
ATTEMPT_TERMINAL_STATUSES = TERMINAL_TURN_STATUSES | {"expired"}
MAX_ASSISTANT_TEXT_CHARS = 80_000
MAX_INTERACTION_ITEMS = 48
MAX_INTERACTION_ARGS_CHARS = 40_000
MAX_INTERACTION_PREVIEW_CHARS = 24_000
MAX_PENDING_BATCH_CHARS = 64_000
# Provider context windows are expressed in tokens, while the durable
# message-history boundary is measured in serialized UTF-8 characters.  Keep
# enough room for a known large context window without allowing unbounded
# history growth; the service still applies the per-run provider-derived cap.
MAX_AGENT_HISTORY_STORAGE_CHARS = 480_000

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
    "waiting_user": {"queued", "canceled", "expired"},
    "outcome_unknown": {"reconciled"},
    "succeeded": set(),
    "failed": set(),
    "canceled": set(),
    "expired": set(),
    "reconciled": set(),
    }


class AgentStore:
    """Persist one agent data view while enforcing the bound project's id."""

    def __init__(self, story_store: StoryStateStore) -> None:
        self.story_store = story_store
        self.project_id = story_store.project_id
        self._lock = threading.RLock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = self.story_store._connect()
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialize(self) -> None:
        with self._lock, self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS agent_v2_sessions (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL DEFAULT '',
                    chapter_id TEXT,
                    context_json TEXT NOT NULL DEFAULT '{}',
                    title TEXT NOT NULL DEFAULT '',
                    authorization_mode TEXT NOT NULL DEFAULT 'ask',
                    message_history_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_v2_turns (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    chapter_id TEXT,
                    context_json TEXT NOT NULL DEFAULT '{}',
                    provider TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    reasoning_effort TEXT NOT NULL DEFAULT 'none',
                    status TEXT NOT NULL DEFAULT 'queued',
                    assistant_text TEXT NOT NULL DEFAULT '',
                    message_history_json TEXT NOT NULL DEFAULT '[]',
                    pending_json TEXT NOT NULL DEFAULT '',
                    error_code TEXT,
                    error_message TEXT,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    current_attempt_id TEXT,
                    version INTEGER NOT NULL DEFAULT 1,
                    usage_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(session_id, request_id),
                    FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS agent_v2_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    turn_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    attempt_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    UNIQUE(session_id, sequence),
                    FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE,
                    FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_agent_v2_turns_session
                    ON agent_v2_turns(project_id, session_id, created_at, id);
                CREATE INDEX IF NOT EXISTS idx_agent_v2_events_session_sequence
                    ON agent_v2_events(project_id, session_id, sequence);

                CREATE TABLE IF NOT EXISTS agent_v2_attempts (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    turn_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    attempt_no INTEGER NOT NULL,
                    trigger TEXT NOT NULL DEFAULT 'submit',
                    status TEXT NOT NULL DEFAULT 'queued',
                    base_history_json TEXT NOT NULL DEFAULT '[]',
                    result_history_json TEXT NOT NULL DEFAULT '[]',
                    deferred_results_json TEXT NOT NULL DEFAULT '{}',
                    config_json TEXT NOT NULL DEFAULT '{}',
                    worker_id TEXT,
                    lease_token TEXT,
                    lease_expires_at TEXT,
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    error_code TEXT,
                    error_message TEXT,
                    version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT,
                    UNIQUE(turn_id, attempt_no),
                    FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_agent_v2_attempts_claim
                    ON agent_v2_attempts(project_id, status, created_at, id);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_attempts_one_active
                    ON agent_v2_attempts(turn_id)
                    WHERE status IN ('queued', 'running', 'waiting_user');

                CREATE TABLE IF NOT EXISTS agent_v2_interactions (
                    id TEXT PRIMARY KEY,
                    batch_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    turn_id TEXT NOT NULL,
                    attempt_id TEXT NOT NULL,
                    tool_call_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    args_json TEXT NOT NULL DEFAULT '{}',
                    args_hash TEXT NOT NULL,
                    preview_json TEXT NOT NULL DEFAULT '{}',
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    version INTEGER NOT NULL DEFAULT 1,
                    expires_at TEXT,
                    decision_json TEXT,
                    resume_attempt_id TEXT,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT,
                    UNIQUE(project_id, turn_id, tool_call_id),
                    FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE,
                    FOREIGN KEY(attempt_id) REFERENCES agent_v2_attempts(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_agent_v2_interactions_pending
                    ON agent_v2_interactions(project_id, turn_id, status, expires_at);

                CREATE TABLE IF NOT EXISTS agent_v2_operations (
                    operation_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    turn_id TEXT NOT NULL,
                    attempt_id TEXT NOT NULL,
                    tool_call_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    args_hash TEXT NOT NULL,
                    preview_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'planned',
                    result_json TEXT,
                    error_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE,
                    FOREIGN KEY(attempt_id) REFERENCES agent_v2_attempts(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_agent_v2_operations_turn
                    ON agent_v2_operations(project_id, turn_id, created_at);

                CREATE TABLE IF NOT EXISTS agent_v2_artifacts (
                    artifact_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    turn_id TEXT NOT NULL,
                    attempt_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    artifact_version INTEGER NOT NULL DEFAULT 1,
                    target_document_id TEXT,
                    target_chapter_id TEXT,
                    base_fingerprint TEXT,
                    content_text TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL,
                    content_chars INTEGER NOT NULL,
                    source_manifest_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'staged',
                    incomplete INTEGER NOT NULL DEFAULT 0,
                    applied_operation_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(project_id, artifact_id),
                    FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_agent_v2_artifacts_session
                    ON agent_v2_artifacts(project_id, session_id, created_at, artifact_id);
                CREATE INDEX IF NOT EXISTS idx_agent_v2_artifacts_target
                    ON agent_v2_artifacts(project_id, session_id, kind, status);
                """
            )
            # The Agent v2 tables were introduced while the development
            # service was already running.  Keep upgrades idempotent so an
            # existing local project gains conversation history without a
            # destructive migration or a second database.
            columns = {
                str(row[1])
                for row in connection.execute("PRAGMA table_info(agent_v2_sessions)").fetchall()
            }
            for name, definition in (
                ("agent_id", "TEXT NOT NULL DEFAULT ''"),
                ("title", "TEXT NOT NULL DEFAULT ''"),
                ("authorization_mode", "TEXT NOT NULL DEFAULT 'ask'"),
                ("message_history_json", "TEXT NOT NULL DEFAULT '[]'"),
                # T13: a task stays a session, so archiving is one more column on
                # the same row rather than a second store or a status value that would
                # collide with the turn lifecycle.
                ("archived", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if name not in columns:
                    connection.execute(f"ALTER TABLE agent_v2_sessions ADD COLUMN {name} {definition}")
            agent_profile = connection.execute(
                "SELECT id FROM agent_profiles WHERE project_id = ?",
                (self.project_id,),
            ).fetchone()
            if agent_profile is not None:
                connection.execute(
                    """
                    UPDATE agent_v2_sessions
                    SET agent_id = ?
                    WHERE project_id = ? AND (agent_id IS NULL OR agent_id = '')
                    """,
                    (str(agent_profile[0]), self.project_id),
                )
            turn_columns = {
                str(row[1])
                for row in connection.execute("PRAGMA table_info(agent_v2_turns)").fetchall()
            }
            for name, definition in (
                ("current_attempt_id", "TEXT"),
                ("version", "INTEGER NOT NULL DEFAULT 1"),
                ("usage_json", "TEXT NOT NULL DEFAULT '{}'"),
            ):
                if name not in turn_columns:
                    connection.execute(f"ALTER TABLE agent_v2_turns ADD COLUMN {name} {definition}")
            attempt_columns = {
                str(row[1])
                for row in connection.execute("PRAGMA table_info(agent_v2_attempts)").fetchall()
            }
            if "config_json" not in attempt_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_attempts ADD COLUMN config_json TEXT NOT NULL DEFAULT '{}'"
                )
            if "cancel_requested" not in attempt_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_attempts ADD COLUMN cancel_requested INTEGER NOT NULL DEFAULT 0"
                )
            operation_columns = {
                str(row[1])
                for row in connection.execute("PRAGMA table_info(agent_v2_operations)").fetchall()
            }
            if "preview_json" not in operation_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_operations ADD COLUMN preview_json TEXT NOT NULL DEFAULT '{}'"
                )

    @staticmethod
    def _id(prefix: str) -> str:
        return f"{prefix}_{uuid.uuid4().hex}"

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
        authorization_mode: str = "ask",
    ) -> dict[str, Any]:
        from .agent_authorization import normalize_authorization_mode

        session_id = self._id("agent_session")
        # Preserve the Agent v2 store's historical implicit-project behavior:
        # direct Python callers may construct a project-scoped store before
        # the catalog has been touched.  The project creation and its stable
        # Agent profile happen together here.
        self.story_store.get_project()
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
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_sessions"
                " WHERE " + " AND ".join(where)
                + " ORDER BY updated_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()

        has_more = len(rows) > limit
        page = list(rows[:limit])
        last = page[-1] if has_more else None
        return {
            "sessions": [
                session
                for session in (self.public_session(self._session_row(row)) for row in page)
                if session is not None
            ],
            "next_cursor": (
                _encode_session_cursor(str(last["updated_at"]), str(last["id"]))
                if last is not None
                else None
            ),
            "has_more": has_more,
        }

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

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
        return self._session_row(row)

    def update_session_history(
        self,
        session_id: str,
        message_history: list[Any],
    ) -> dict[str, Any]:
        serialized = json.dumps(message_history, ensure_ascii=False, separators=(",", ":"))
        if len(serialized) > MAX_AGENT_HISTORY_STORAGE_CHARS:
            raise ValueError("agent conversation history exceeds the storage limit")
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
    ) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session is None:
            raise KeyError("agent session not found")
        turn_id = self._id("agent_turn")
        now = _now()
        attempt_id = self._id("agent_attempt")
        run_id = self._id("agent_run")
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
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
                    json.dumps(dict(context or session.get("context") or {}), ensure_ascii=False),
                    provider,
                    model,
                    reasoning_effort,
                    attempt_id,
                    now,
                    now,
                ),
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
            connection.execute(
                "UPDATE agent_v2_sessions SET updated_at = ? WHERE id = ? AND project_id = ?",
                (now, session_id, self.project_id),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (turn_id, self.project_id),
            ).fetchone()
        return self._turn_row(row)  # type: ignore[return-value]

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
                "message_history": "message_history_json",
                "pending_interaction": "pending_json",
                "usage": "usage_json",
            }.get(key, key)
            if key in {"message_history", "pending_interaction", "usage"}:
                value = "" if value is None and key == "pending_interaction" else json.dumps(
                    value if value is not None else [], ensure_ascii=False
                )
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
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, self.project_id),
            ).fetchone()
            if attempt is None or str(attempt["status"]) != "queued":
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
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE agent_v2_attempts
                SET lease_expires_at = ?, version = version + 1
                WHERE id = ? AND project_id = ? AND status = 'running'
                  AND worker_id = ? AND lease_token = ?
                """,
                (self._lease_expiry(lease_seconds), attempt_id, self.project_id, worker_id, lease_token),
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
        if row["status"] == "running" and row["lease_expires_at"] and row["lease_expires_at"] <= _now():
            return None
        return row

    def save_attempt_history(
        self,
        attempt_id: str,
        *,
        result_history: list[Any] | None = None,
        deferred_results: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        changes: list[str] = []
        values: list[Any] = []
        if result_history is not None:
            serialized = json.dumps(result_history, ensure_ascii=False, separators=(",", ":"))
            if len(serialized) > MAX_AGENT_HISTORY_STORAGE_CHARS:
                raise ValueError("agent attempt history exceeds the storage limit")
            changes.append("result_history_json = ?")
            values.append(serialized)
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
        values.extend([attempt_id, self.project_id])
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                f"UPDATE agent_v2_attempts SET {', '.join(changes)}, version = version + 1 WHERE id = ? AND project_id = ?",
                values,
            )
            if cursor.rowcount != 1:
                raise KeyError("agent attempt not found")
            row = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, self.project_id),
            ).fetchone()
        return self._attempt_row(row)  # type: ignore[return-value]

    def persist_deferred_interaction(
        self,
        *,
        turn_id: str,
        attempt_id: str,
        pending: Mapping[str, Any],
        result_history: list[Any],
        expires_in_seconds: float = 1800.0,
        required_events: Sequence[Mapping[str, Any]] | None = None,
        worker_id: str | None = None,
        lease_token: str | None = None,
    ) -> dict[str, Any]:
        """Persist waiting state, history, and every deferred item atomically."""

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
            if len(history_json) > MAX_AGENT_HISTORY_STORAGE_CHARS:
                raise ValueError("agent attempt history exceeds the storage limit")
            attempt_cursor = connection.execute(
                "UPDATE agent_v2_attempts SET status = 'waiting_user', result_history_json = ?, lease_token = NULL, lease_expires_at = NULL, version = version + 1 WHERE id = ? AND status = 'running'",
                (history_json, attempt_id),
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
            event_rows.append(
                self._append_event_connection(
                    connection,
                    str(attempt["session_id"]),
                    turn_id=turn_id,
                    run_id=str(attempt["run_id"]),
                    attempt_id=attempt_id,
                    event_type="run_waiting",
                    status="waiting_user",
                    payload={"kind": pending_public.get("kind")},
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
            pending_count = connection.execute(
                "SELECT COUNT(*) AS count FROM agent_v2_interactions WHERE turn_id = ? AND project_id = ? AND status = 'pending'",
                (turn_id, self.project_id),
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
                "SELECT status FROM agent_v2_interactions WHERE turn_id = ? AND project_id = ? AND status IN ('expired', 'canceled', 'stale') LIMIT 1",
                (turn_id, self.project_id),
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
        if len(history_json) > MAX_AGENT_HISTORY_STORAGE_CHARS:
            raise ValueError("agent attempt history exceeds the storage limit")
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = self._lease_matches(connection, attempt_id, worker_id=worker_id, lease_token=lease_token)
            if attempt is None or attempt["status"] != "running":
                raise AgentConflict("agent attempt is no longer writable")
            turn_id = str(attempt["turn_id"])
            session_id = str(attempt["session_id"])
            cursor = connection.execute(
                "UPDATE agent_v2_attempts SET status = 'succeeded', result_history_json = ?, completed_at = ?, error_code = NULL, error_message = NULL, version = version + 1 WHERE id = ? AND status = 'running' AND version = ?",
                (history_json, now, attempt_id, attempt["version"]),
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
            session_cursor = connection.execute(
                "UPDATE agent_v2_sessions SET message_history_json = ?, updated_at = ? WHERE id = ? AND project_id = ?",
                (history_json, now, session_id, self.project_id),
            )
            if session_cursor.rowcount != 1:
                raise AgentConflict("agent session is no longer writable")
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
                payload=event_payload or {"has_answer": bool(assistant_text)},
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
            "SELECT rowid, * FROM agent_v2_artifacts WHERE project_id = ? AND artifact_id = ?",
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

    def get_artifact(self, artifact_id: str, *, session_id: str | None = None) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT rowid, * FROM agent_v2_artifacts WHERE project_id = ? AND artifact_id = ?",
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
        clauses = ["project_id = ?", "session_id = ?", "rowid > ?"]
        params: list[Any] = [self.project_id, session_id, after]
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        if status:
            clauses.append("status = ?")
            params.append(status)
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT rowid, * FROM agent_v2_artifacts WHERE "
                + " AND ".join(clauses)
                + " ORDER BY rowid ASC LIMIT ?",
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
                "SELECT rowid, * FROM agent_v2_artifacts WHERE project_id = ? AND artifact_id = ?",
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
                "target_document_id = COALESCE(?, target_document_id), updated_at = ? "
                "WHERE project_id = ? AND artifact_id = ?",
                (
                    operation_id,
                    result.get("document_id"),
                    now,
                    self.project_id,
                    artifact_id,
                ),
            )
            updated = connection.execute(
                "SELECT rowid, * FROM agent_v2_artifacts WHERE project_id = ? AND artifact_id = ?",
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
            "base_fingerprint", "source_manifest", "status",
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
                "SELECT rowid, * FROM agent_v2_artifacts WHERE project_id = ? AND artifact_id = ?",
                (self.project_id, artifact_id),
            ).fetchone()
            if row is None:
                raise KeyError("artifact not found")
            current = self._artifact_dict(row)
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
            if status is not None:
                proposed["status"] = str(status)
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
            connection.execute(
                "UPDATE agent_v2_artifacts SET title = ?, kind = ?, content_text = ?, "
                "content_sha256 = ?, content_chars = ?, target_document_id = ?, "
                "target_chapter_id = ?, base_fingerprint = ?, source_manifest_json = ?, "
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
                    proposed["status"],
                    now,
                    self.project_id,
                    artifact_id,
                    int(expected_artifact_version),
                ),
            )
            updated = connection.execute(
                "SELECT rowid, * FROM agent_v2_artifacts WHERE project_id = ? AND artifact_id = ?",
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
        incomplete_artifact: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Commit a terminal state, and optionally the unfinished text it left behind.

        A degraded run keeps whatever the model managed to write. Staging it as an
        artifact is only honest while it is marked ``incomplete``: it is material to
        read, and it is not something T16 may apply.
        """
        if status not in {"failed", "canceled", "outcome_unknown"}:
            raise ValueError("invalid terminal Agent status")
        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = self._lease_matches(connection, attempt_id, worker_id=worker_id, lease_token=lease_token)
            if attempt is None or attempt["status"] not in {"running", "queued", "waiting_user"}:
                raise AgentConflict("agent attempt is no longer writable")
            cursor = connection.execute(
                "UPDATE agent_v2_attempts SET status = ?, error_code = ?, error_message = ?, completed_at = ?, lease_token = NULL, lease_expires_at = NULL, version = version + 1 WHERE id = ? AND project_id = ? AND version = ?",
                (status, error_code, error_message, now, attempt_id, self.project_id, attempt["version"]),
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
                "UPDATE agent_v2_turns SET status = ?, error_code = ?, error_message = ?, pending_json = CASE WHEN ? = 'canceled' THEN '' ELSE pending_json END, version = version + 1, updated_at = ? WHERE id = ? AND project_id = ? AND current_attempt_id = ? AND status NOT IN ('succeeded', 'failed', 'canceled', 'outcome_unknown')",
                (status, error_code, error_message, status, now, attempt["turn_id"], self.project_id, attempt_id),
            )
            if turn_cursor.rowcount != 1:
                raise AgentConflict("agent turn is no longer writable")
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
            event = self._append_event_connection(
                connection,
                str(attempt["session_id"]),
                turn_id=str(attempt["turn_id"]),
                run_id=run_id or str(attempt["run_id"]),
                attempt_id=attempt_id,
                event_type=event_type or ("run_unknown" if status == "outcome_unknown" else f"run_{status}"),
                status=status,
                payload=payload or {"code": error_code, "message": error_message},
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
                cursor = connection.execute(
                    "UPDATE agent_v2_attempts SET cancel_requested = 1, version = version + 1 WHERE id = ? AND project_id = ? AND status = 'running'",
                    (attempt_id, self.project_id),
                )
                if cursor.rowcount != 1:
                    raise AgentConflict("agent attempt changed before cancellation")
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
                    "event": None,
                    "requested": True,
                }
            if status in ATTEMPT_TERMINAL_STATUSES:
                row = connection.execute(
                    "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                    (attempt["turn_id"], self.project_id),
                ).fetchone()
                return {"turn": self._turn_row(row), "attempt": self._attempt_row(attempt), "event": None}
            if status not in {"queued", "waiting_user"}:
                raise AgentConflict("agent attempt cannot be canceled from its current state")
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

    def create_retry_attempt(self, turn_id: str, *, trigger: str = "retry") -> dict[str, Any]:
        """Create exactly one new queued attempt for an explicitly retried turn."""

        now = _now()
        with self._lock, self._connect() as connection:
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
                if str(existing["trigger"]) in {"retry", "approval_resume"}:
                    return self._attempt_row(existing)  # type: ignore[return-value]
                connection.execute(
                    "UPDATE agent_v2_attempts SET status = 'canceled', completed_at = ?, error_code = 'canceled', error_message = '已取消', version = version + 1 WHERE id = ? AND status = 'queued'",
                    (now, existing["id"]),
                )
            if str(turn["status"]) not in {"failed", "canceled", "expired", "outcome_unknown"}:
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
            # A retry is a new execution attempt. Preserve the original
            # provider/history snapshot, but take the current session's
            # explicit authorization grant so a user who switched to
            # ``full`` can retry a failed turn without inheriting stale
            # ``ask`` approval behavior.
            if session is not None:
                config["authorization_mode"] = normalize_authorization_mode(session["authorization_mode"])
            base_history_value = _json(turn["message_history_json"], [])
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
            connection.execute(
                "UPDATE agent_v2_turns SET status = 'queued', assistant_text = '', pending_json = '', error_code = NULL, error_message = NULL, current_attempt_id = ?, attempt_count = ?, version = version + 1, updated_at = ? WHERE id = ? AND project_id = ? AND version = ?",
                (attempt_id, attempt_no, now, turn_id, self.project_id, turn["version"]),
            )
            connection.execute(
                "INSERT INTO agent_v2_attempts (id, project_id, session_id, turn_id, run_id, attempt_no, trigger, status, base_history_json, deferred_results_json, config_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?)"
                , (attempt_id, self.project_id, turn["session_id"], turn_id, run_id, attempt_no, trigger,
                   json.dumps(base_history_value, ensure_ascii=False, separators=(",", ":")),
                   json.dumps(deferred_results, ensure_ascii=False, separators=(",", ":")),
                   json.dumps(config, ensure_ascii=False, separators=(",", ":")), now))
            row = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (attempt_id, self.project_id),
            ).fetchone()
        return self._attempt_row(row)  # type: ignore[return-value]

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
            if tool_name not in {"write_file", "apply_patch", "write_chapter"}:
                raise AgentConflict("this operation type cannot be reconciled automatically")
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
            reconciled_result: dict[str, Any] = {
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

    def list_timeline_turns(self, session_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        """Read only the newest bounded window for a public timeline."""

        bounded_limit = max(1, min(int(limit), 100))
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM agent_v2_turns
                WHERE session_id = ? AND project_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (session_id, self.project_id, bounded_limit),
            ).fetchall()
        return [self._turn_row(row) for row in reversed(rows) if row is not None]

    def recover_incomplete_turns(self) -> list[dict[str, Any]]:
        """Recover only work whose running lease expired; queued work is retryable."""

        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            expired_attempts = connection.execute(
                """
                SELECT * FROM agent_v2_attempts
                WHERE project_id = ? AND status = 'running'
                  AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
                """,
                (self.project_id, now),
            ).fetchall()
            for attempt in expired_attempts:
                connection.execute(
                    "UPDATE agent_v2_attempts SET status = 'outcome_unknown', error_code = 'service_restarted', error_message = '服务重启时运行结果未知，请重试。', completed_at = ?, lease_token = NULL, lease_expires_at = NULL, version = version + 1 WHERE id = ? AND status = 'running'",
                    (now, attempt["id"]),
                )
                connection.execute(
                    "UPDATE agent_v2_operations SET status = 'outcome_unknown', error_json = ?, updated_at = ? WHERE attempt_id = ? AND status IN ('planned', 'running')",
                    (
                        json.dumps({"code": "service_restarted", "message": "副作用结果未知，请先核对工作区。"}, ensure_ascii=False, separators=(",", ":")),
                        now,
                        attempt["id"],
                    ),
                )
            connection.execute(
                """
                UPDATE agent_v2_turns
                SET status = 'outcome_unknown',
                    error_code = 'service_restarted',
                    error_message = '服务重启时运行结果未知，请重试。',
                    pending_json = '',
                    version = version + 1,
                    updated_at = ?
                WHERE project_id = ? AND status = 'running'
                  AND (current_attempt_id IS NULL OR NOT EXISTS (
                    SELECT 1 FROM agent_v2_attempts a
                    WHERE a.id = agent_v2_turns.current_attempt_id AND a.status = 'running'
                  ))
                """,
                (now, self.project_id),
            )
            # Legacy v2 rows created before attempts existed have no durable
            # owner. They are not safe to replay, so preserve the explicit
            # unknown state for those rows only.
            connection.execute(
                """
                UPDATE agent_v2_turns
                SET status = 'outcome_unknown', error_code = 'service_restarted',
                    error_message = '服务重启时运行结果未知，请重试。', pending_json = '',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND status = 'running' AND current_attempt_id IS NULL
                """,
                (now, self.project_id),
            )
            rows = connection.execute(
                """
                SELECT * FROM agent_v2_turns
                WHERE project_id = ? AND status = 'outcome_unknown'
                  AND error_code = 'service_restarted'
                  AND updated_at = ?
                ORDER BY created_at, id
                """,
                (self.project_id, now),
            ).fetchall()
        return [self._turn_row(row) for row in rows if row is not None]

    def list_queued_attempts(self, *, session_id: str | None = None) -> list[dict[str, Any]]:
        clauses = ["project_id = ?", "status = 'queued'"]
        values: list[Any] = [self.project_id]
        if session_id is not None:
            clauses.append("session_id = ?")
            values.append(session_id)
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM agent_v2_attempts WHERE {' AND '.join(clauses)} ORDER BY created_at, id",
                values,
            ).fetchall()
        return [self._attempt_row(row) for row in rows if row is not None]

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

        row = connection.execute(
            "SELECT COALESCE(MAX(sequence), 0) + 1 AS next_sequence FROM agent_v2_events WHERE session_id = ? AND project_id = ?",
            (session_id, self.project_id),
        ).fetchone()
        sequence = int(row["next_sequence"] if row else 1)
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
            "UPDATE agent_v2_sessions SET updated_at = ? WHERE id = ? AND project_id = ?",
            (created_at, session_id, self.project_id),
        )
        return connection.execute(
            "SELECT * FROM agent_v2_events WHERE id = ? AND project_id = ?",
            (cursor.lastrowid, self.project_id),
        ).fetchone()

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
            event = self._append_event_connection(
                connection,
                session_id,
                turn_id=turn_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type=event_type,
                status=status,
                payload=payload,
                created_at=now,
            )
        return self._event_row(event)  # type: ignore[arg-type]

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

    def get_timeline(self, session_id: str, *, after: int = 0, limit: int = 200) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session is None:
            raise KeyError("agent session not found")
        events = self.list_events(session_id, after=after, limit=limit, public=True)
        turns = [
            public_turn(turn)
            for turn in self.list_timeline_turns(session_id, limit=100)
        ]
        has_more = len(events) >= max(1, min(int(limit), 500))
        return {
            "session": self.public_session(session),
            "turns": turns,
            "events": events,
            "last_sequence": events[-1]["sequence"] if events else max(0, int(after)),
            "has_more": has_more,
            "next_cursor": events[-1]["sequence"] if events else max(0, int(after)),
        }
