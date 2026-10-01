"""Project-scoped StoryIDE state layered on top of the document vault.

This module deliberately has no FastAPI or frontend dependencies.  It is the
small storage boundary for the 0.2.0 story-settings slice: canonical entities
and relationships are written explicitly, while AI-shaped results are stored
as pending proposals until an author reviews them.
"""

from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from .story_timeline_rules import (
    EPISODE_OCCURRENCES,
    EPISODE_ORIGINS,
    POSITION_EDGE_KINDS,
    THREAD_NODE_STAGES,
    THREAD_NODE_STAGE_ALIASES,
    THREAD_NODE_STAGE_LABELS,
    StoryTimelineRuleError,
    interval_for_episode,
    intervals_conflict,
    resolve_thread_node_stage,
)
from .story_schema import initialize_extension_schema
from .story_graph_rules import build_story_graph
from .schema_versions import AGENT_SCHEMA_VERSION, STORY_SCHEMA_VERSION
from .sqlite_support import open_readonly


PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
ENTITY_KINDS = {
    "world",
    "character",
    "organization",
    "faction",
    "place",
    "location",
    "term",
    "world_rule",
    "object",
    "item",
    "event",
    "thread",
    "fact",
}
ENTITY_STATUSES = {"active", "archived", "stale"}
STORY_ENTITY_NAME_MAX_CHARS = 160
STORY_ENTITY_SUMMARY_MAX_CHARS = 20_000
STORY_QUERY_MAX_CHARS = 500
# ``accepted`` means the author reviewed the proposal and staged it for the
# explicit Story Control commit. ``committed`` is the terminal state after the
# canonical mutation has actually been applied. Keeping those states separate
# prevents a review click from looking like a canon write.
PROPOSAL_STATUSES = {"pending", "accepted", "committed", "rejected", "stale"}
RELATION_STATUSES = {"active", "ended", "rumored", "secret", "disputed", "unknown"}
RELATION_VISIBILITIES = {"public", "private", "pov-limited"}
RELATION_SOURCES = {"author", "text-explicit", "text-inferred", "ai-proposal"}
RELATION_CONFIDENCES = {"confirmed", "probable", "uncertain"}
# The compatibility facade re-exports timeline enums and delegates pure rule
# decisions to `story_timeline_rules`; persistence stays in this module.
# K04 §4.2：谁知道 / 相信 / 误解 / 怀疑，以及作者**显式写过**"他还不知道"。
# `unaware` 与"没有认知行"必须分开：后者是覆盖不足，前者是作者裁定过的事实，两者都不能当"已知"。
COGNITION_STANCES = {"knows", "believes", "misbelieves", "doubts", "unaware"}
COGNITION_STANCE_ALIASES = {
    "知道": "knows",
    "相信": "believes",
    "误解": "misbelieves",
    "误会": "misbelieves",
    "怀疑": "doubts",
    "不知道": "unaware",
    "不知情": "unaware",
}
# 信念读法到"这一条材料此刻是什么性质"的映射（写给范围判定用）。
COGNITION_STANCE_EPISTEMICS = {
    "knows": "confirmed",
    "believes": "believed",
    "misbelieves": "misbelieved",
    "doubts": "doubted",
    "unaware": "unaware",
}
# 有类型的 record_ref 能指向哪些权威记录（K04 的认知与披露用这一张表）。
SCOPE_RECORD_TYPES = {
    "entity": "entities",
    "fact": "facts",
    "relationship": "relationships",
    "relationship_episode": "relationship_episodes",
    "event": "story_events",
    "thread": "threads",
    "thread_node": "story_thread_nodes",
    "chapter": "chapters",
}
# §4.3 的原话是「**断言**认知与披露」：能被判"他不知道"的只有一条条断言。
# `entity` 与 `chapter` 是"故事讲谁、讲在哪"的载体 —— 给它们套认知轴等于要求作者为每个名词
# 各写一条"某人知道自己存在"。K06 把视角过滤翻到现役链上时实测到的形状就是：
# POV 生成包里连"本章视角人物自己的卡片"和"正在写的这一章"都被挡下，包被掏空。
# 载体仍然受披露轴与证据新鲜度约束，只是不参加"谁知道什么"这一判。
COGNITION_BEARING_RECORD_TYPES = frozenset(
    {"fact", "relationship", "relationship_episode", "event", "thread", "thread_node"}
)
# `visibility` 这一列今天只长在 `relationships` 上（全库唯一的持久化可见性列，实测）。
# 判定与名单都按 (record_type, record_id) 走 ⇒ 别的记录类型以后要带可见性，扩这一处就够了，
# 不在判定里再抄一遍表名。
VISIBILITY_CARRIER_TABLES = {"relationship": "relationships"}
CHAPTER_STATUSES = {"planned", "drafting", "review", "completed", "archived"}
FACT_STATUSES = {"active", "superseded", "disputed", "archived"}
THREAD_STATUSES = {"open", "resolved", "dormant", "archived"}
SCHEMA_NAME = "storyide-story-state"
SCHEMA_VERSION = STORY_SCHEMA_VERSION
RELATION_TYPES = {
    "romantic": {"label": "Romantic", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "spouse": {"label": "Spouse", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "engaged": {"label": "Engaged", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "ex_spouse": {"label": "Ex-spouse", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "parent_child": {"label": "Parent / child", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("character",)},
    "siblings": {"label": "Siblings", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "friend": {"label": "Friend", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "rival": {"label": "Rival", "direction": "directed"},
    "mentor": {"label": "Mentor", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("character",)},
    "member_of": {"label": "Member of", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("organization", "faction")},
    "leader_of": {"label": "Leader of", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("organization", "faction")},
    "allied_with": {"label": "Allied with", "direction": "symmetric", "source_kinds": ("character", "organization", "faction"), "target_kinds": ("character", "organization", "faction")},
    "hostile_to": {"label": "Hostile to", "direction": "directed"},
    "informant_of": {"label": "Informant of", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("character", "organization", "faction")},
    "former_member_of": {"label": "Former member of", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("organization", "faction")},
    # K02 §4.2 的最小词表增量：位置包含与"谁参与了哪件事"。目录归类**不走**这些语义类型
    # （导航在 story_catalogs / story_catalog_members 里），这两组只是故事内的多对多关系。
    "located_in": {
        "label": "Located in",
        "direction": "directed",
        "source_kinds": ("character", "place", "organization", "faction", "object", "event"),
        "target_kinds": ("place", "world"),
    },
    "contains": {
        "label": "Contains",
        "direction": "directed",
        "source_kinds": ("place", "world", "organization", "faction"),
        "target_kinds": ("character", "place", "organization", "faction", "object", "event", "world"),
    },
    "participates_in": {
        "label": "Participates in",
        "direction": "directed",
        "source_kinds": ("character", "organization", "faction", "place"),
        "target_kinds": ("event", "organization", "faction", "world"),
    },
}

# The structured graph stores stable English IDs, while the author-facing
# documents and model responses are commonly written in Chinese. Keep the
# translation at the state boundary so the API, Agent tools, and Markdown
# synchronizer cannot drift into separate relation vocabularies.
RELATION_TYPE_ALIASES_BY_ID = {
    "romantic": ("恋爱", "恋爱关系", "恋人", "情侣"),
    "spouse": ("夫妻", "配偶", "夫妻关系", "夫妇"),
    "engaged": ("订婚", "订婚关系", "未婚夫妻"),
    "ex_spouse": ("前任", "前配偶", "前夫妻"),
    "parent_child": ("亲子", "亲子关系", "父子", "父女", "母子", "母女", "家长与子女"),
    "siblings": ("兄弟姐妹", "兄妹", "姐弟", "姐妹", "兄弟"),
    "friend": ("朋友", "好友", "友人"),
    "rival": ("对手", "竞争", "竞争对手"),
    "mentor": ("导师", "师徒", "师生"),
    "member_of": ("成员", "属于", "隶属", "成员属于"),
    "leader_of": ("领导", "领导者属于", "负责"),
    "allied_with": ("盟友", "同盟", "盟友关系"),
    "hostile_to": ("敌对", "敌人", "敌对关系"),
    "informant_of": ("线人", "线人关系", "情报提供者"),
    "former_member_of": ("曾属于", "前成员", "曾是成员"),
    "located_in": ("位于", "坐落于", "地处"),
    "contains": ("包含", "内含", "下辖"),
    "participates_in": ("参与", "参加", "参与事件"),
}


def _normalized_relation_key(value: Any) -> str:
    return re.sub(r"[\s_\-/]+", "", str(value or "").strip().casefold())


RELATION_TYPE_ALIASES = {
    _normalized_relation_key(alias): relation_id
    for relation_id, aliases in RELATION_TYPE_ALIASES_BY_ID.items()
    for alias in aliases
}


def canonical_relation_type(value: Any) -> str:
    """Return the stored relation ID for an ID, label, or author-facing alias."""

    raw = str(value or "").strip()
    normalized = _normalized_relation_key(raw)
    for relation_id, definition in RELATION_TYPES.items():
        if normalized in {
            _normalized_relation_key(relation_id),
            _normalized_relation_key(definition.get("label")),
        }:
            return relation_id
    mapped = RELATION_TYPE_ALIASES.get(normalized)
    if mapped in RELATION_TYPES:
        return mapped
    raise StoryStateError(f"unregistered relation type: {raw}")


class StoryStateError(ValueError):
    """Raised when a StoryIDE state operation violates a domain boundary."""


class StoryRevisionError(StoryStateError):
    """A stable, typed response for missing, stale, or caller-forged row versions."""

    def __init__(self, code: str, message: str, *, status: int = 400) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.status = status

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json_value(value: Any, default: Any) -> Any:
    if value is None:
        return default
    return json.loads(value)


def _pagination_window(limit: int | None, offset: int) -> tuple[str, tuple[int, ...]]:
    """Validate the bounded story-list window and return its SQL suffix/values."""
    if limit is not None and (not isinstance(limit, int) or not 1 <= limit <= 200):
        raise StoryStateError("limit must be between 1 and 200")
    if not isinstance(offset, int) or offset < 0:
        raise StoryStateError("offset must be a non-negative integer")
    if limit is not None:
        return " LIMIT ? OFFSET ?", (limit, offset)
    if offset:
        return " LIMIT -1 OFFSET ?", (offset,)
    return "", ()


def _schema_shape(db_path: Path) -> dict[str, Any]:
    """一座库现在的形状：表→列集合、索引、每张表的行数、`schema_meta` 全部键。"""

    connection = sqlite3.connect(db_path, factory=_ClosingConnection)
    try:
        tables = {
            str(row[0]): {
                str(column[1])
                for column in connection.execute(f'PRAGMA table_info("{row[0]}")')
            }
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        indexes = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND name NOT LIKE 'sqlite_%'"
            )
        }
        counts = {
            name: int(connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0])
            for name in tables
            if name != "schema_meta"
        }
    finally:
        connection.close()
    return {"tables": tables, "indexes": indexes, "counts": counts}


def _schema_pending_work(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """两份形状差 → "下一次开库会改什么"的名字清单（建表、加列、建索引、补写的行）。

    新建的表也要报行数：K03 那条"给旧关系补一段无时点的 episode"落在一张刚建出来的表里，
    只报 `create_table` 会让人以为开库只是多了几张空表。
    """

    pending: list[str] = []
    for name in sorted(set(after["tables"]) - set(before["tables"])):
        pending.append(f"create_table:{name}")
        created_rows = int(after["counts"].get(name) or 0)
        if created_rows > 0:
            pending.append(f"backfill_rows:{name}+{created_rows}")
    for table in sorted(set(before["tables"]) & set(after["tables"])):
        for column in sorted(after["tables"][table] - before["tables"][table]):
            pending.append(f"add_column:{table}.{column}")
    for name in sorted(after["indexes"] - before["indexes"]):
        pending.append(f"create_index:{name}")
    for table in sorted(set(before["counts"]) & set(after["counts"])):
        delta = int(after["counts"][table]) - int(before["counts"][table])
        if delta > 0:
            pending.append(f"backfill_rows:{table}+{delta}")
    return pending


class _ClosingConnection(sqlite3.Connection):
    """`with conn:` 只提交、不关闭 —— 于是每次调用都留下一条要等垃圾回收才关的句柄。

    POSIX 允许改名"里面还有打开文件"的目录，Windows 不许（WinError 5）：备份恢复的
    发布那一步正是被这种句柄挡住的。这里把"用完即关"从回收时机交还给代码本身。
    事务那一支拿到的是 `_TransactionConnectionProxy`，`__exit__` 走代理（外层拥有
    commit/rollback/close），不会被这里提前关掉。
    """

    def __exit__(  # type: ignore[override]
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        exc_traceback: Any,
    ) -> bool:
        try:
            if exc_type is None:
                self.commit()
            else:
                self.rollback()
        finally:
            self.close()
        return False


class _TransactionConnectionProxy:
    """Keep existing store helpers on the active transaction connection.

    The store historically opened a short-lived connection in every method.
    A proxy lets those methods participate in an outer transaction without
    duplicating every SQL helper or accidentally committing halfway through a
    multi-record Story Commit.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)

    def __enter__(self) -> sqlite3.Connection:
        return self._connection

    def __exit__(self, _exc_type: Any, _exc_value: Any, _traceback: Any) -> bool:
        # The outer transaction owns commit, rollback, and close.
        return False

    def close(self) -> None:
        # Short-lived store helpers retain their historical `finally: close()`;
        # closing this proxy must not tear down the transaction they joined.
        return None


class _ConnectionScopeProxy:
    """Reuse a scoped connection while keeping each helper's commit boundary.

    Unlike `_TransactionConnectionProxy`, this proxy does not join an outer
    transaction. A helper's `with store._connect()` still commits or rolls
    back when that helper exits, but the underlying connection remains open
    until the surrounding `connection_scope()` ends.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)

    def __enter__(self) -> sqlite3.Connection:
        return self._connection

    def __exit__(self, exc_type: Any, _exc_value: Any, _traceback: Any) -> bool:
        if exc_type is None:
            self._connection.commit()
        else:
            self._connection.rollback()
        return False

    def close(self) -> None:
        # Preserve sqlite's close-with-pending-work behavior without closing
        # the connection owned by the surrounding scope.
        if self._connection.in_transaction:
            self._connection.rollback()


class StoryStateStore:
    """SQLite store scoped to one vault root and one project id."""

    def __init__(
        self,
        vault_root: str | Path,
        project_id: str = "default",
        *,
        default_project_id: str = "default",
    ) -> None:
        self.vault_root = Path(vault_root).expanduser().resolve()
        self.state_dir = self.vault_root / ".storyide"
        self.db_path = self.state_dir / "story.sqlite3"
        self.project_id = self._validate_project_id(project_id)
        self.default_project_id = self._validate_project_id(default_project_id)
        if self.db_path.is_file():
            self._assert_supported_schema_before_write(self.db_path)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._transaction_connection: ContextVar[sqlite3.Connection | None] = ContextVar(
            f"storyide_transaction_{id(self)}", default=None
        )
        self._connection_scope: ContextVar[sqlite3.Connection | None] = ContextVar(
            f"storyide_connection_scope_{id(self)}", default=None
        )
        self._initialize()

    @staticmethod
    def _assert_supported_schema_before_write(database: Path) -> None:
        """Reject databases owned by a newer or malformed schema before opening RW."""

        try:
            connection = open_readonly(database, timeout=5)
            try:
                tables = {
                    str(row[0])
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    ).fetchall()
                }
                if "schema_meta" in tables:
                    columns = {
                        str(row[1])
                        for row in connection.execute('PRAGMA table_info("schema_meta")')
                    }
                    if not {"key", "value"}.issubset(columns):
                        raise StoryStateError("story schema metadata is invalid; refusing to modify this database")
                    values = dict(connection.execute("SELECT key, value FROM schema_meta").fetchall())
                    schema_name = values.get("schema_name")
                    if schema_name is not None and schema_name != SCHEMA_NAME:
                        raise StoryStateError(
                            f"unsupported story schema name: {schema_name!r}; refusing to modify this database"
                        )
                    try:
                        story_version = int(values.get("schema_version", 0))
                    except (TypeError, ValueError) as exc:
                        raise StoryStateError(
                            "story schema version is invalid; refusing to modify this database"
                        ) from exc
                    if story_version > SCHEMA_VERSION:
                        raise StoryStateError(
                            f"unsupported story state schema version: {story_version}"
                        )

                if "agent_v2_schema_meta" in tables:
                    columns = {
                        str(row[1])
                        for row in connection.execute('PRAGMA table_info("agent_v2_schema_meta")')
                    }
                    if not {"id", "schema_version"}.issubset(columns):
                        raise StoryStateError("Agent schema metadata is invalid; refusing to modify this database")
                    row = connection.execute(
                        "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
                    ).fetchone()
                    if row is None:
                        raise StoryStateError("Agent schema metadata is incomplete; refusing to modify this database")
                    try:
                        agent_version = int(row[0])
                    except (TypeError, ValueError) as exc:
                        raise StoryStateError(
                            "Agent schema metadata is invalid; refusing to modify this database"
                        ) from exc
                    if agent_version > AGENT_SCHEMA_VERSION:
                        raise StoryStateError(
                            f"unsupported Agent schema version: {agent_version} "
                            f"(supported: {AGENT_SCHEMA_VERSION})"
                        )
                # Keep Agent's detailed partial-shape checks ahead of Story DDL too.
                # AgentStore performs the same gate before its own writes, but the
                # Story store is initialized first in the runtime.
                from .agent_store import AgentStore

                AgentStore._preflight_task_schema(connection)
            finally:
                connection.close()
        except StoryStateError:
            raise
        except sqlite3.DatabaseError as exc:
            raise StoryStateError(f"database schema preflight failed: {exc}") from exc

    def _open_connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, factory=_ClosingConnection)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _connect(self) -> sqlite3.Connection | _TransactionConnectionProxy | _ConnectionScopeProxy:
        active = self._transaction_connection.get()
        if active is not None:
            return _TransactionConnectionProxy(active)
        scoped = self._connection_scope.get()
        if scoped is not None:
            return _ConnectionScopeProxy(scoped)
        return self._open_connection()

    @contextmanager
    def connection_scope(self) -> Iterator[sqlite3.Connection]:
        """Reuse one connection without changing helper-level transactions.

        This scope only avoids repeatedly opening the same project database.
        Each helper that uses `with self._connect()` retains its own commit or
        rollback boundary. Explicit `transaction()` blocks still provide the
        existing multi-operation atomicity contract.
        """

        active_transaction = self._transaction_connection.get()
        if active_transaction is not None:
            yield active_transaction
            return
        active_scope = self._connection_scope.get()
        if active_scope is not None:
            yield active_scope
            return

        connection = self._open_connection()
        token = self._connection_scope.set(connection)
        try:
            yield connection
        finally:
            self._connection_scope.reset(token)
            connection.close()

    @contextmanager
    def transaction(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        """Run multiple store operations as one SQLite transaction.

        Nested callers reuse the same transaction.  This is intentionally a
        small storage primitive so canonical mutation, proposal status, and
        the Story Commit snapshot either all persist or all roll back.  Callers
        coordinating a SQLite mutation with an external file write may request
        ``immediate`` to serialize against other database writers before
        validating their inputs.
        """

        active = self._transaction_connection.get()
        if active is not None:
            yield active
            return

        connection = self._connection_scope.get()
        owns_connection = connection is None
        if connection is None:
            connection = self._open_connection()
        token = self._transaction_connection.set(connection)
        try:
            connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            self._transaction_connection.reset(token)
            if owns_connection:
                connection.close()

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS schema_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    is_implicit INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_profiles (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL DEFAULT 'StoryIDE Agent',
                    memory_revision INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_agent_profiles_project
                    ON agent_profiles(project_id, id);

                CREATE TABLE IF NOT EXISTS chapters (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    note_path TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'planned',
                    pov_entity_id TEXT,
                    participant_entity_ids_json TEXT NOT NULL DEFAULT '[]',
                    contract_json TEXT NOT NULL DEFAULT '{}',
                    current_revision_id TEXT NOT NULL,
                    content_hash TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(project_id, note_path)
                );

                CREATE TABLE IF NOT EXISTS chapter_revisions (
                    id TEXT PRIMARY KEY,
                    chapter_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    base_revision_id TEXT,
                    content_hash TEXT NOT NULL DEFAULT '',
                    content_length INTEGER NOT NULL DEFAULT 0,
                    author TEXT NOT NULL DEFAULT 'author',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(chapter_id) REFERENCES chapters(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS entities (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    name TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    aliases_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'active',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    revision_id TEXT NOT NULL,
                    source_stamp TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS facts (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    subject_entity_id TEXT NOT NULL,
                    predicate TEXT NOT NULL,
                    object_entity_id TEXT,
                    object_value TEXT,
                    status TEXT NOT NULL DEFAULT 'active',
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    valid_from TEXT,
                    valid_to TEXT,
                    source TEXT NOT NULL DEFAULT 'author',
                    confidence TEXT NOT NULL DEFAULT 'confirmed',
                    revision_id TEXT NOT NULL DEFAULT 'initial',
                    source_stamp TEXT,
                    notes TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(subject_entity_id) REFERENCES entities(id) ON DELETE CASCADE,
                    FOREIGN KEY(object_entity_id) REFERENCES entities(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS threads (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'open',
                    entity_ids_json TEXT NOT NULL DEFAULT '[]',
                    chapter_ids_json TEXT NOT NULL DEFAULT '[]',
                    revision_id TEXT NOT NULL DEFAULT 'initial',
                    source_stamp TEXT,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS relationships (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    source_entity_id TEXT NOT NULL,
                    target_entity_id TEXT NOT NULL,
                    relation_type TEXT NOT NULL,
                    direction TEXT NOT NULL DEFAULT 'directed',
                    status TEXT NOT NULL DEFAULT 'active',
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    valid_from TEXT,
                    valid_to TEXT,
                    visibility TEXT NOT NULL DEFAULT 'public',
                    source TEXT NOT NULL DEFAULT 'author',
                    confidence TEXT NOT NULL DEFAULT 'confirmed',
                    revision_id TEXT NOT NULL DEFAULT 'initial',
                    source_stamp TEXT,
                    notes TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(source_entity_id) REFERENCES entities(id) ON DELETE CASCADE,
                    FOREIGN KEY(target_entity_id) REFERENCES entities(id) ON DELETE CASCADE,
                    UNIQUE(project_id, source_entity_id, target_entity_id, relation_type)
                );

                CREATE TABLE IF NOT EXISTS proposals (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    source_revision TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS story_commits (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    message TEXT NOT NULL,
                    author TEXT NOT NULL DEFAULT 'author',
                    parent_id TEXT,
                    snapshot_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                /* K02 §4.1 的导航层级：目录树与成员引用。
                   目录是**投影**，不是第二套事实 —— 成员只存 `record_type + record_id`，
                   同一条记录可以出现在多个目录下，权威行仍然只有一份。
                   目录归类与故事内的"位于/包含"是分开的两件事：后者在 relationships 里。 */
                CREATE TABLE IF NOT EXISTS story_catalogs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    parent_id TEXT,
                    name TEXT NOT NULL,
                    position INTEGER NOT NULL DEFAULT 0,
                    revision_id TEXT NOT NULL DEFAULT '1',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(parent_id) REFERENCES story_catalogs(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS story_catalog_members (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    catalog_id TEXT NOT NULL,
                    record_type TEXT NOT NULL,
                    record_id TEXT NOT NULL,
                    position INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(catalog_id, record_type, record_id),
                    FOREIGN KEY(catalog_id) REFERENCES story_catalogs(id) ON DELETE CASCADE
                );

                /* K03 §4.2 的故事位置：显式顺序 + 可选虚构日历标签。
                   ordinal 允许为空 —— "不知道发生在第几"是合法答案，
                   拿现实日期或章节序去顶就是编造（三条轴各归各：故事发生、读者披露、数据库修订）。 */
                CREATE TABLE IF NOT EXISTS story_positions (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    label TEXT NOT NULL,
                    chapter_id TEXT,
                    ordinal REAL,
                    calendar_label TEXT NOT NULL DEFAULT '',
                    revision_id TEXT NOT NULL DEFAULT '1',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(chapter_id) REFERENCES chapters(id) ON DELETE SET NULL
                );

                /* 先后边与因果边**分开存**，同一张表用 kind 分栏：
                   "A 早于 B"不等于"A 导致 B"。两类边各自拒绝成环。 */
                CREATE TABLE IF NOT EXISTS story_position_edges (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    from_position_id TEXT NOT NULL,
                    to_position_id TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    UNIQUE(kind, from_position_id, to_position_id),
                    FOREIGN KEY(from_position_id) REFERENCES story_positions(id) ON DELETE CASCADE,
                    FOREIGN KEY(to_position_id) REFERENCES story_positions(id) ON DELETE CASCADE
                );

                /* 关系阶段：原关系行保留稳定身份与 current 投影，多阶段挂在这里。
                   旧的一条关系迁移成 origin='legacy' 且**时点留空**的一段。 */
                CREATE TABLE IF NOT EXISTS relationship_episodes (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    relationship_id TEXT NOT NULL,
                    start_position_id TEXT,
                    end_position_id TEXT,
                    status TEXT NOT NULL,
                    occurrence TEXT NOT NULL DEFAULT 'occurred',
                    origin TEXT NOT NULL DEFAULT 'authored',
                    overlap_accepted INTEGER NOT NULL DEFAULT 0,
                    notes TEXT NOT NULL DEFAULT '',
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    revision_id TEXT NOT NULL DEFAULT '1',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(relationship_id) REFERENCES relationships(id) ON DELETE CASCADE,
                    FOREIGN KEY(start_position_id) REFERENCES story_positions(id) ON DELETE SET NULL,
                    FOREIGN KEY(end_position_id) REFERENCES story_positions(id) ON DELETE SET NULL
                );

                /* 事件详情与故事线节点（§6 K03"同一事件推进多条线"、"埋设→推进→兑现"）：
                   事件是**一条记录**，多条线各挂一个节点指回它，而不是每条线各抄一份事件；
                   occurrence 与 episode 同义 —— 计划中的事件不能当既成事实回给续写。 */
                CREATE TABLE IF NOT EXISTS story_events (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    position_id TEXT,
                    occurrence TEXT NOT NULL DEFAULT 'occurred',
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    revision_id TEXT NOT NULL DEFAULT '1',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(position_id) REFERENCES story_positions(id) ON DELETE SET NULL
                );

                /* 节点上不放唯一键：一条线在同一个事件上再推进一次是合法叙事，
                   身份只由 id 承担 —— 名字与组合都不该替身份背书。 */
                CREATE TABLE IF NOT EXISTS story_thread_nodes (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    thread_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    event_id TEXT,
                    position_id TEXT,
                    occurrence TEXT NOT NULL DEFAULT 'occurred',
                    note TEXT NOT NULL DEFAULT '',
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    revision_id TEXT NOT NULL DEFAULT '1',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(thread_id) REFERENCES threads(id) ON DELETE CASCADE,
                    FOREIGN KEY(event_id) REFERENCES story_events(id) ON DELETE SET NULL,
                    FOREIGN KEY(position_id) REFERENCES story_positions(id) ON DELETE SET NULL
                );

                /* K04 §4.2「断言认知与披露」：人物的信念挂在**谁**身上，
                   针对**哪一条**记录（有类型的 record_ref），相信成什么样，以及从哪一幕到哪一幕。
                   正典与信念是两回事：`content` 只住在这张表里，永不写回 fact/relationship。 */
                CREATE TABLE IF NOT EXISTS story_cognitions (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    knower_entity_id TEXT NOT NULL,
                    record_type TEXT NOT NULL,
                    record_id TEXT NOT NULL,
                    stance TEXT NOT NULL,
                    content TEXT NOT NULL DEFAULT '',
                    from_position_id TEXT,
                    until_position_id TEXT,
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    revision_id TEXT NOT NULL DEFAULT '1',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(knower_entity_id) REFERENCES entities(id) ON DELETE CASCADE,
                    FOREIGN KEY(from_position_id) REFERENCES story_positions(id) ON DELETE SET NULL,
                    FOREIGN KEY(until_position_id) REFERENCES story_positions(id) ON DELETE SET NULL
                );

                /* 读者被告知的位置与事情发生的位置**各自独立** —— 插叙就是靠这一格分开的：
                   第 3 章可以让读者知道第 20 章那一幕才发生的事。 */
                CREATE TABLE IF NOT EXISTS story_disclosures (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    record_type TEXT NOT NULL,
                    record_id TEXT NOT NULL,
                    audience TEXT NOT NULL DEFAULT 'reader',
                    position_id TEXT,
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    revision_id TEXT NOT NULL DEFAULT '1',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(position_id) REFERENCES story_positions(id) ON DELETE SET NULL
                );

                /* DEC-007（OPEN-024 选 B）：`pov-limited` 要的是一份**显式名单**。
                   形状跟着认知/披露那两张表：按 (record_type, record_id) 指回权威记录，
                   人物是 `entities` 引用并随它 CASCADE —— 人没了，点过的许可也跟着没。
                   记录那一侧是间接引用（今天 `delete_relationship` 不清认知/披露子表，实测），
                   所以孤儿许可不会再给谁放行：id 是一次性 uuid，永不重用。 */
                CREATE TABLE IF NOT EXISTS story_visibility_grants (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    record_type TEXT NOT NULL,
                    record_id TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(project_id, record_type, record_id, entity_id),
                    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_story_visibility_grants_project_record
                    ON story_visibility_grants(project_id, record_type, record_id, entity_id);

                /* V08 形象图：一个槽一条（人物立绘 / 地点场景图 / 世界设定示意图 / 组织徽记）。
                   像素文件不在库里 —— 那一列存的是 `POST /upload-media` 回来的相对路径，
                   与文稿同一套路径纪律。`role` 决定比例，所以「同一个槽只有一个」写成唯一约束。 */
                CREATE TABLE IF NOT EXISTS story_assets (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    record_type TEXT NOT NULL,
                    record_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    media_path TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(project_id, record_type, record_id, role)
                );

                CREATE INDEX IF NOT EXISTS idx_story_assets_project_record
                    ON story_assets(project_id, record_type, record_id);

                CREATE INDEX IF NOT EXISTS idx_entities_project_kind
                    ON entities(project_id, kind, name);
                CREATE INDEX IF NOT EXISTS idx_facts_project_subject
                    ON facts(project_id, subject_entity_id, predicate, updated_at);
                CREATE INDEX IF NOT EXISTS idx_threads_project_updated
                    ON threads(project_id, updated_at, id);
                CREATE INDEX IF NOT EXISTS idx_chapters_project_order
                    ON chapters(project_id, updated_at, id);
                CREATE INDEX IF NOT EXISTS idx_chapter_revisions_chapter_created
                    ON chapter_revisions(project_id, chapter_id, created_at, id);
                CREATE INDEX IF NOT EXISTS idx_relationships_project
                    ON relationships(project_id, source_entity_id, target_entity_id);
                CREATE INDEX IF NOT EXISTS idx_relationships_project_target
                    ON relationships(project_id, target_entity_id, source_entity_id, id);
                CREATE INDEX IF NOT EXISTS idx_facts_project_object
                    ON facts(project_id, object_entity_id, subject_entity_id, id);
                CREATE INDEX IF NOT EXISTS idx_proposals_project_status
                    ON proposals(project_id, status, updated_at);
                CREATE INDEX IF NOT EXISTS idx_story_commits_project_created
                    ON story_commits(project_id, created_at, id);
                CREATE INDEX IF NOT EXISTS idx_story_catalogs_project_parent
                    ON story_catalogs(project_id, parent_id, position, id);
                CREATE INDEX IF NOT EXISTS idx_story_catalog_members_project_catalog
                    ON story_catalog_members(project_id, catalog_id, position, id);
                CREATE INDEX IF NOT EXISTS idx_story_positions_project_ordinal
                    ON story_positions(project_id, ordinal, id);
                CREATE INDEX IF NOT EXISTS idx_story_position_edges_project_kind
                    ON story_position_edges(project_id, kind, from_position_id, to_position_id);
                CREATE INDEX IF NOT EXISTS idx_relationship_episodes_project_relationship
                    ON relationship_episodes(project_id, relationship_id, start_position_id, id);
                CREATE INDEX IF NOT EXISTS idx_story_events_project_position
                    ON story_events(project_id, position_id, id);
                CREATE INDEX IF NOT EXISTS idx_story_thread_nodes_project_thread
                    ON story_thread_nodes(project_id, thread_id, stage, id);
                CREATE INDEX IF NOT EXISTS idx_story_cognitions_project_knower
                    ON story_cognitions(project_id, knower_entity_id, record_type, record_id, id);
                CREATE INDEX IF NOT EXISTS idx_story_disclosures_project_record
                    ON story_disclosures(project_id, record_type, record_id, position_id, id);
                """
            )
            connection.execute(
                """
                INSERT INTO schema_meta (key, value)
                VALUES ('schema_name', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (SCHEMA_NAME,),
            )
            existing_schema_row = connection.execute(
                "SELECT value FROM schema_meta WHERE key = 'schema_version'"
            ).fetchone()
            existing_schema_version = int(existing_schema_row[0]) if existing_schema_row else 0
            if existing_schema_version > SCHEMA_VERSION:
                raise StoryStateError(
                    f"unsupported story state schema version: {existing_schema_version}"
                )
            # Rich proposal metadata is additive so existing story databases
            # keep their old proposals while the review pipeline can record the
            # before/after, affected resources and idempotency facts required
            # by an apply Saga.
            proposal_columns = {row[1] for row in connection.execute("PRAGMA table_info(proposals)")}
            proposal_additions = {
                "payload_hash": "TEXT NOT NULL DEFAULT ''",
                "before_json": "TEXT NOT NULL DEFAULT '{}'",
                "after_json": "TEXT NOT NULL DEFAULT '{}'",
                "affected_json": "TEXT NOT NULL DEFAULT '{}'",
                "conflicts_json": "TEXT NOT NULL DEFAULT '[]'",
                "risks_json": "TEXT NOT NULL DEFAULT '[]'",
                "source_fingerprint": "TEXT NOT NULL DEFAULT ''",
                "idempotency_key": "TEXT NOT NULL DEFAULT ''",
                "commit_message": "TEXT NOT NULL DEFAULT ''",
                "actor": "TEXT NOT NULL DEFAULT 'author'",
                "operation_id": "TEXT",
            }
            for column, definition in proposal_additions.items():
                if column not in proposal_columns:
                    connection.execute(f"ALTER TABLE proposals ADD COLUMN {column} {definition}")
            connection.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_proposals_project_idempotency "
                "ON proposals(project_id, idempotency_key) WHERE idempotency_key <> ''"
            )
            # Keep the local-first store upgradeable while it is still young.
            # SQLite's CREATE TABLE IF NOT EXISTS does not add columns to a
            # database created by an earlier development build.
            project_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(projects)")
            }
            if "is_implicit" not in project_columns:
                connection.execute(
                    "ALTER TABLE projects ADD COLUMN is_implicit INTEGER NOT NULL DEFAULT 0"
                )
            # A legacy default row was created for API compatibility before the
            # project catalog became an explicit author boundary. Mark it once,
            # preserving all of its story data for the later claim flow.
            migration_marker = "legacy_default_project_marked"
            marker = connection.execute(
                "SELECT 1 FROM schema_meta WHERE key = ?", (migration_marker,)
            ).fetchone()
            if marker is None:
                connection.execute(
                    """
                    UPDATE projects
                    SET is_implicit = 1
                    WHERE id = ?
                      AND name = 'Untitled Story'
                      AND trim(description) = ''
                      AND is_implicit = 0
                    """,
                    (self.default_project_id,),
                )
                connection.execute(
                    """
                    INSERT INTO schema_meta (key, value)
                    VALUES (?, '1')
                    ON CONFLICT(key) DO NOTHING
                    """,
                    (migration_marker,),
                )
            relationship_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(relationships)")
            }
            for column, definition in {
                "direction": "TEXT NOT NULL DEFAULT 'directed'",
                "visibility": "TEXT NOT NULL DEFAULT 'public'",
                "source": "TEXT NOT NULL DEFAULT 'author'",
                "confidence": "TEXT NOT NULL DEFAULT 'confirmed'",
                "revision_id": "TEXT NOT NULL DEFAULT 'initial'",
            }.items():
                if column not in relationship_columns:
                    connection.execute(f"ALTER TABLE relationships ADD COLUMN {column} {definition}")
            for table in ("facts", "threads"):
                columns = {
                    row[1] for row in connection.execute(f"PRAGMA table_info({table})")
                }
                if "metadata_json" not in columns:
                    connection.execute(
                        f"ALTER TABLE {table} ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{{}}'"
                    )
            relationship_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(relationships)")
            }
            if "metadata_json" not in relationship_columns:
                connection.execute(
                    "ALTER TABLE relationships ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'"
                )

            # The K02 version/source migration rebuilds entities to remove its old natural-key
            # UNIQUE constraint. Commit earlier additive migrations, then let the rebuild use
            # a foreign-keys-off savepoint so a failed swap restores the original table intact.
            connection.commit()
            self._migrate_knowledge_revisions(connection)

            # K03 §6：旧的一条关系迁移成**一段没有时点的 legacy episode**。
            # 每次打开都跑，靠"这条关系一段阶段都没有"当条件，因此重跑不会长出第二段。
            # 不拿 valid_from 那串裸 ISO 去顶故事位置 —— 未知就是未知（K 计划 §6 K03）。
            unphased = connection.execute(
                """
                SELECT r.id, r.status FROM relationships r
                WHERE NOT EXISTS (
                    SELECT 1 FROM relationship_episodes e WHERE e.relationship_id = r.id
                )
                """
            ).fetchall()
            for row in unphased:
                self._insert_legacy_relationship_episode(connection, str(row[0]), str(row[1] or "active"))

            # Every project owns exactly one Agent identity.  This is an
            # additive migration for existing vaults; the profile is not a
            # session and remains stable when the author starts a new chat.
            for project in connection.execute("SELECT id FROM projects").fetchall():
                self._ensure_agent_profile(connection, str(project[0]))
            initialize_extension_schema(connection)
            connection.execute(
                """
                INSERT INTO schema_meta (key, value)
                VALUES ('schema_version', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (str(SCHEMA_VERSION),),
            )

    def _migrate_knowledge_revisions(self, connection: sqlite3.Connection) -> None:
        """Split source provenance from opaque write tokens without changing record IDs.

        Older facts, relationships, and threads used ``revision_id`` as both a source
        marker and a weak concurrency token. Their exact old value becomes ``source_stamp``
        before every row receives a fresh opaque revision. Entities had no revision field
        and carried source identity in metadata, so their new ``source_stamp`` starts null.
        The entity table is rebuilt once to remove the old project/kind/name uniqueness rule.
        """
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("SAVEPOINT k02_knowledge_revision_migration")
        try:
            entity_columns = {row[1] for row in connection.execute("PRAGMA table_info(entities)")}
            has_name_unique = False
            for index in connection.execute("PRAGMA index_list(entities)"):
                if not int(index["unique"]):
                    continue
                quoted_name = str(index["name"]).replace('"', '""')
                index_columns = [
                    row[2]
                    for row in connection.execute(f'PRAGMA index_info("{quoted_name}")')
                ]
                if index_columns == ["project_id", "kind", "name"]:
                    has_name_unique = True
                    break

            if not {"revision_id", "source_stamp"}.issubset(entity_columns) or has_name_unique:
                rows = connection.execute("SELECT * FROM entities ORDER BY id").fetchall()
                connection.execute("DROP TABLE IF EXISTS entities_k02_new")
                connection.execute(
                    """
                    CREATE TABLE entities_k02_new (
                        id TEXT PRIMARY KEY,
                        project_id TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        name TEXT NOT NULL,
                        summary TEXT NOT NULL DEFAULT '',
                        aliases_json TEXT NOT NULL DEFAULT '[]',
                        status TEXT NOT NULL DEFAULT 'active',
                        metadata_json TEXT NOT NULL DEFAULT '{}',
                        revision_id TEXT NOT NULL,
                        source_stamp TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                for row in rows:
                    item = dict(row)
                    legacy_revision = item.get("revision_id")
                    source_stamp = item.get(
                        "source_stamp",
                        legacy_revision if legacy_revision is not None else None,
                    )
                    revision_id = legacy_revision or self._new_id("rev")
                    connection.execute(
                        """
                        INSERT INTO entities_k02_new (
                            id, project_id, kind, name, summary, aliases_json, status,
                            metadata_json, revision_id, source_stamp, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            item["id"], item["project_id"], item["kind"], item["name"],
                            item.get("summary", ""), item.get("aliases_json", "[]"),
                            item.get("status", "active"), item.get("metadata_json", "{}"),
                            revision_id, source_stamp, item["created_at"], item["updated_at"],
                        ),
                    )
                connection.execute("DROP TABLE entities")
                connection.execute("ALTER TABLE entities_k02_new RENAME TO entities")
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_entities_project_kind ON entities(project_id, kind, name)"
                )

            for table in ("facts", "relationships", "threads"):
                columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
                if "revision_id" not in columns:
                    connection.execute(
                        f"ALTER TABLE {table} ADD COLUMN revision_id TEXT NOT NULL DEFAULT 'initial'"
                    )
                    columns.add("revision_id")
                if "source_stamp" in columns:
                    continue
                connection.execute(f"ALTER TABLE {table} ADD COLUMN source_stamp TEXT")
                records = connection.execute(
                    f"SELECT id, project_id, revision_id FROM {table} ORDER BY project_id, id"
                ).fetchall()
                for record in records:
                    connection.execute(
                        f"UPDATE {table} SET source_stamp = ?, revision_id = ? WHERE project_id = ? AND id = ?",
                        (record["revision_id"], self._new_id("rev"), record["project_id"], record["id"]),
                    )

            connection.execute("RELEASE SAVEPOINT k02_knowledge_revision_migration")
        except BaseException:
            connection.execute("ROLLBACK TO SAVEPOINT k02_knowledge_revision_migration")
            connection.execute("RELEASE SAVEPOINT k02_knowledge_revision_migration")
            raise
        finally:
            connection.execute("PRAGMA foreign_keys = ON")

    def schema_info(self) -> dict[str, Any]:
        """Return the versioned schema contract for this project database."""
        with self._connect() as connection:
            rows = dict(
                connection.execute("SELECT key, value FROM schema_meta").fetchall()
            )
        return {
            "schema_name": rows.get("schema_name", SCHEMA_NAME),
            "schema_version": int(rows.get("schema_version", SCHEMA_VERSION)),
            "target_version": SCHEMA_VERSION,
            "project_id": self.project_id,
            "path": str(self.db_path),
        }

    @classmethod
    def probe_schema(
        cls,
        vault_root: str | Path,
        project_id: str = "default",
        *,
        default_project_id: str = "default",
    ) -> dict[str, Any]:
        """不动用户那座库，量"下一次开库会改什么"。

        为什么不能用版本号比：`SCHEMA_VERSION` 自 0.3.0 重建起一直是 1，前进兼容全部由
        `_initialize` 每次开库跑一遍幂等建表/加列/marker 承担 —— 于是"整数相等"对一座
        **形状落后**的库也会回一句 `up_to_date`，那是句没量过的话。
        这里的做法是把**真迁移**放到一份临时副本上跑，再把两份形状差回来报：
        以后多一步迁移不需要有人记得回来改这张清单（那份"记得改"的清单本身就会腐烂）。
        代价是一份库副本 + 一遍开库；预检是运维/恢复前的动作，不挂在每次开库上。
        """

        root = Path(vault_root).expanduser().resolve()
        database = root / ".storyide" / "story.sqlite3"
        probe_root = Path(tempfile.mkdtemp(prefix="storyide-schema-probe-"))
        try:
            staged = probe_root / ".storyide" / "story.sqlite3"
            staged.parent.mkdir(parents=True, exist_ok=True)
            if not database.exists():
                return {
                    "status": "new_vault",
                    "pending": ["create_database"],
                    "schema_name": SCHEMA_NAME,
                    "current_version": None,
                    "target_version": SCHEMA_VERSION,
                    "project_id": cls._validate_project_id(project_id),
                    "path": str(database),
                }
            source = sqlite3.connect(database, factory=_ClosingConnection)
            copy = sqlite3.connect(staged, factory=_ClosingConnection)
            try:
                with copy:
                    source.backup(copy)
            finally:
                copy.close()
                source.close()
            before = _schema_shape(staged)
            # 构造这份副本就是把真迁移跑一遍：库比代码新那一句仍由 `_initialize` 拒开
            migrated = cls(probe_root, project_id=project_id, default_project_id=default_project_id)
            pending = _schema_pending_work(before, _schema_shape(migrated.db_path))
            current_version = int(migrated.schema_info()["schema_version"])
            return {
                "status": "up_to_date" if not pending else "upgrade_required",
                "pending": pending,
                "schema_name": SCHEMA_NAME,
                "current_version": current_version,
                "target_version": SCHEMA_VERSION,
                "project_id": migrated.project_id,
                "path": str(database),
            }
        finally:
            shutil.rmtree(probe_root, ignore_errors=True)

    def dry_run_migration(self) -> dict[str, Any]:
        """这座**已经开着**的库还要不要迁移 —— 由 `probe_schema` 量出来，不是比常量。

        构造本对象时 `_initialize` 已经跑完，所以这里通常回 `up_to_date`；区别在于这句现在是
        观察值：另一份构建把库留在旧形状时（多构建共用一个 vault 目录、或从旧包恢复出来的库），
        它会点名待迁移的那几项。
        """

        return type(self).probe_schema(
            self.vault_root,
            self.project_id,
            default_project_id=self.default_project_id,
        )

    def backup_to(self, destination: str | Path) -> dict[str, Any]:
        """Create an atomic SQLite state backup without touching the source DB."""
        destination_path = Path(destination).expanduser().resolve()
        if destination_path == self.db_path.resolve():
            raise StoryStateError("backup destination must differ from the source database")
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = destination_path.with_name(
            f".{destination_path.name}.tmp-{uuid.uuid4().hex}"
        )
        source = self._connect()
        target = sqlite3.connect(temporary_path)
        try:
            with target:
                source.backup(target)
            integrity = target.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise StoryStateError(f"backup integrity check failed: {integrity}")
            target.commit()
            # Close before the rename: the copied database inherits the source's WAL
            # mode, and `with sqlite3.connect(...)` only commits — the open connection
            # keeps the newest frames in a sidecar that the moved file cannot use, so a
            # backup taken that way can omit work the source had already committed.
            target.close()
            os.replace(temporary_path, destination_path)
        finally:
            source.close()
            target.close()
            for leftover in (
                temporary_path,
                Path(f"{temporary_path}-wal"),
                Path(f"{temporary_path}-shm"),
            ):
                if leftover.exists():
                    leftover.unlink()
        return {
            "path": str(destination_path),
            "schema_name": SCHEMA_NAME,
            "schema_version": SCHEMA_VERSION,
            "project_id": self.project_id,
        }

    def get_project(self, *, create_if_missing: bool = True) -> dict[str, Any]:
        now = _now()
        with self._connect() as connection:
            if create_if_missing:
                connection.execute(
                    """
                    INSERT INTO projects (id, name, is_implicit, created_at, updated_at)
                    VALUES (?, ?, 1, ?, ?)
                    ON CONFLICT(id) DO NOTHING
                    """,
                    (self.project_id, "Untitled Story", now, now),
                )
            row = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (self.project_id,)
            ).fetchone()
            if row is None:
                raise StoryStateError(f"project not found: {self.project_id}")
            # Only provision the child Agent after the owning project exists.
            # This keeps reads after project deletion a stable domain error
            # instead of an SQLite foreign-key exception.
            self._ensure_agent_profile(connection, self.project_id)
        return dict(row)

    @classmethod
    def _ensure_agent_profile(
        cls,
        connection: sqlite3.Connection,
        project_id: str,
    ) -> dict[str, Any]:
        """Create the one stable Agent identity owned by a project."""

        row = connection.execute(
            "SELECT * FROM agent_profiles WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        if row is None:
            now = _now()
            connection.execute(
                """
                INSERT INTO agent_profiles
                    (id, project_id, name, memory_revision, created_at, updated_at)
                VALUES (?, ?, 'StoryIDE Agent', 0, ?, ?)
                ON CONFLICT(project_id) DO NOTHING
                """,
                (cls._new_id("agent"), project_id, now, now),
            )
            row = connection.execute(
                "SELECT * FROM agent_profiles WHERE project_id = ?",
                (project_id,),
            ).fetchone()
        if row is None:
            raise StoryStateError(f"agent profile could not be created: {project_id}")
        return dict(row)

    def get_agent_profile(self, project_id: str | None = None) -> dict[str, Any]:
        """Return the stable Agent identity for one known project."""

        target = self._validate_project_id(project_id or self.project_id)
        with self._connect() as connection:
            project = connection.execute(
                "SELECT 1 FROM projects WHERE id = ?",
                (target,),
            ).fetchone()
            if project is None:
                raise StoryStateError(f"project not found: {target}")
            return self._ensure_agent_profile(connection, target)

    def bump_agent_memory_revision(
        self,
        *,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Advance the Agent memory CAS revision after a successful mutation."""

        now = _now()
        with self._connect() as connection:
            profile = self._ensure_agent_profile(connection, self.project_id)
            current = int(profile.get("memory_revision") or 0)
            if expected_revision is not None and current != int(expected_revision):
                raise StoryStateError(
                    f"agent memory revision conflict: expected {expected_revision}, current {current}"
                )
            cursor = connection.execute(
                """
                UPDATE agent_profiles
                SET memory_revision = ?, updated_at = ?
                WHERE id = ? AND project_id = ? AND memory_revision = ?
                """,
                (current + 1, now, profile["id"], self.project_id, current),
            )
            if cursor.rowcount != 1:
                raise StoryStateError("agent memory revision changed before it was saved")
            updated = connection.execute(
                "SELECT * FROM agent_profiles WHERE id = ? AND project_id = ?",
                (profile["id"], self.project_id),
            ).fetchone()
        if updated is None:
            raise StoryStateError("agent profile disappeared during memory update")
        return dict(updated)

    @staticmethod
    def _validate_project_id(project_id: Any) -> str:
        if not isinstance(project_id, str) or not PROJECT_ID_RE.fullmatch(project_id):
            raise StoryStateError(
                "project_id must start with a letter or number and contain only "
                "letters, numbers, '.', '_' or '-'."
            )
        return project_id

    def list_projects(self, *, ensure_default: bool = True) -> list[dict[str, Any]]:
        """List the project catalog without exposing another project's state.

        Direct callers keep the legacy ``ensure_default`` behavior by default.
        HTTP discovery and startup recovery pass ``False`` so a read-only
        first run does not manufacture ``default / Untitled Story``.
        """
        if ensure_default:
            self.get_project()
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM projects ORDER BY lower(name), id"
            ).fetchall()
        return [dict(row) for row in rows]

    def project_has_story_data(self, project_id: str | None = None) -> bool:
        """Return whether a project contains intentional Story state.

        This lets the HTTP catalog offer recovery for an implicit legacy row
        without exposing its story content as an author-created project.
        """
        target = self._validate_project_id(project_id or self.project_id)
        tables = (
            "chapters",
            "entities",
            "facts",
            "threads",
            "relationships",
            "proposals",
            "story_commits",
        )
        with self._connect() as connection:
            return any(
                connection.execute(
                    f"SELECT 1 FROM {table} WHERE project_id = ? LIMIT 1",
                    (target,),
                ).fetchone()
                is not None
                for table in tables
            )

    def create_project(
        self,
        *,
        project_id: str,
        name: str,
        description: str = "",
    ) -> dict[str, Any]:
        project_id = self._validate_project_id(project_id)
        name = self._required_text(name, "name")
        now = _now()
        try:
            with self._connect() as connection:
                try:
                    connection.execute(
                        """
                        INSERT INTO projects (id, name, description, is_implicit, created_at, updated_at)
                        VALUES (?, ?, ?, 0, ?, ?)
                        """,
                        (project_id, name, str(description or "").strip(), now, now),
                    )
                except sqlite3.IntegrityError:
                    legacy = connection.execute(
                        "SELECT * FROM projects WHERE id = ?", (project_id,)
                    ).fetchone()
                    if legacy is None or not bool(legacy["is_implicit"]):
                        raise
                    connection.execute(
                        """
                        UPDATE projects
                        SET name = ?, description = ?, is_implicit = 0, updated_at = ?
                        WHERE id = ?
                        """,
                        (name, str(description or "").strip(), now, project_id),
                    )
                self._ensure_agent_profile(connection, project_id)
                row = connection.execute(
                    "SELECT * FROM projects WHERE id = ?", (project_id,)
                ).fetchone()
        except sqlite3.IntegrityError as exc:
            raise StoryStateError(f"project already exists: {project_id}") from exc
        return dict(row)

    def claim_project(self, *, name: str, description: str = "") -> dict[str, Any]:
        """Turn a legacy implicit project into an explicitly named project."""
        name = self._required_text(name, "name")
        now = _now()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (self.project_id,)
            ).fetchone()
            if row is None:
                raise StoryStateError(f"project not found: {self.project_id}")
            if not bool(row["is_implicit"]):
                return dict(row)
            connection.execute(
                """
                UPDATE projects
                SET name = ?, description = ?, is_implicit = 0, updated_at = ?
                WHERE id = ?
                """,
                (name, str(description or "").strip(), now, self.project_id),
            )
            self._ensure_agent_profile(connection, self.project_id)
            claimed = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (self.project_id,)
            ).fetchone()
        return dict(claimed)

    def update_project(self, *, name: str | None = None, description: str | None = None) -> dict[str, Any]:
        self.get_project(create_if_missing=False)
        values: dict[str, Any] = {}
        if name is not None:
            values["name"] = self._required_text(name, "name")
        if description is not None:
            values["description"] = str(description).strip()
        if values:
            values["updated_at"] = _now()
            assignments = ", ".join(f"{key} = ?" for key in values)
            with self._connect() as connection:
                connection.execute(
                    f"UPDATE projects SET {assignments} WHERE id = ?",
                    (*values.values(), self.project_id),
                )
        return self.get_project()

    def _project_scoped_tables(self, connection: sqlite3.Connection) -> list[str]:
        """Return current and optional tables that carry project-scoped rows.

        Review and job tables are created lazily by their services. Discovering
        the column instead of maintaining a second hard-coded list means a
        later project-scoped table is removed by the same operation, while the
        database metadata and global settings remain untouched.
        """
        table_names = [
            row[0]
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                ORDER BY name
                """
            ).fetchall()
        ]
        scoped: list[str] = []
        for table in table_names:
            quoted_table = '"' + table.replace('"', '""') + '"'
            columns = connection.execute(f"PRAGMA table_info({quoted_table})").fetchall()
            if any(column[1] == "project_id" for column in columns):
                scoped.append(table)
        return scoped

    def delete_project(self, project_id: str | None = None) -> dict[str, Any]:
        """Delete one explicit project and all of its project-scoped state.

        The default document workspace is deliberately protected. The caller
        that owns the filesystem root removes the matching project directory
        after this database transaction succeeds.
        """
        target = self._validate_project_id(project_id or self.project_id)
        if target == self.default_project_id:
            raise StoryStateError("default project cannot be deleted")

        deletion_priority = (
            # K04 的认知与披露挂在实体、位置与任意权威记录上，先于它们删。
            "story_cognitions",
            "story_disclosures",
            # DEC-007 的 POV 名单：与认知同侧，先于实体与关系删，逐表计数才说实话。
            "story_visibility_grants",
            # V08 形象图：挂在任意权威记录上，也先于它们删，否则计数会少报一张。
            "story_assets",
            # K03 的关系阶段与故事位置：episode 先于关系，边先于位置（外键是刻意保留的 ——
            # 阶段不能比它所依附的关系活得久）。节点先于事件与故事线。
            "story_thread_nodes",
            "story_events",
            "relationship_episodes",
            "story_position_edges",
            "story_positions",
            # K02 的导航层级：成员引用先于目录本身，目录又先于被引用的权威记录。
            # 为什么顺序要紧 —— 实测（DEV-20260927-025，`E:\tmp\fk_order_probe.py`）不是"反过来删会撞外键报错"：
            # 这些子表的外键是 `ON DELETE CASCADE` / `ON DELETE SET NULL`，父表先删**不会抛错**，
            # 而是把子表静默清空（于是 `deleted_rows` 少报一张）或把引用悄悄摘成 NULL。
            # 先删子表要的正是这两件：逐表计数说实话，链接不在没人看见的情况下断掉。
            "story_catalog_members",
            "story_catalogs",
            # Agent v2 rows are durable runtime state, but remain project
            # scoped.  Delete children before turns/sessions when foreign-key
            # enforcement is enabled on an existing database.
            # N02/N03 task projections reference tasks/items/turns/attempts;
            # remove batch bindings and task children first so deleted_rows
            # reports each table's actual direct deletion count.
            "agent_v2_task_batch_controls",
            "agent_v2_task_batch_items",
            "agent_v2_task_batches",
            "agent_v2_task_sessions",
            "agent_v2_task_summaries",
            "agent_v2_task_decisions",
            "agent_v2_task_items",
            "agent_v2_tasks",
            "agent_v2_event_snapshots",
            "agent_v2_event_state",
            "agent_v2_events",
            "agent_v2_interactions",
            "agent_v2_operations",
            "agent_v2_checkpoints",
            "agent_v2_artifacts",
            "agent_v2_attempts",
            "agent_v2_turns",
            "agent_v2_sessions",
            "story_job_events",
            "story_findings",
            "story_waivers",
            "story_proposal_meta",
            "story_review_idempotency",
            "story_job_idempotency",
            "story_audits",
            "story_jobs",
            "narrative_runs",
            "draft_candidates",
            "setting_candidates",
            "story_cards",
            "card_sets",
            "delivery_artifacts",
            "facts",
            "relationships",
            "threads",
            "chapter_revisions",
            "chapters",
            "proposals",
            "story_commits",
            "entities",
            "story_rag_settings",
            "agent_memory_events",
            "agent_memory_chunks",
            "agent_memory_items",
            "agent_profiles",
        )

        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (target,)
            ).fetchone()
            if row is None:
                raise StoryStateError(f"project not found: {target}")
            if bool(row["is_implicit"]):
                raise StoryStateError("implicit project cannot be deleted")

            tables = self._project_scoped_tables(connection)
            ordered_tables = [
                table for table in deletion_priority if table in tables
            ]
            ordered_tables.extend(
                table for table in tables if table not in ordered_tables
            )
            deleted_rows: dict[str, int] = {}
            for table in ordered_tables:
                quoted_table = '"' + table.replace('"', '""') + '"'
                cursor = connection.execute(
                    f"DELETE FROM {quoted_table} WHERE project_id = ?",
                    (target,),
                )
                deleted_rows[table] = max(0, int(cursor.rowcount))
            connection.execute("DELETE FROM projects WHERE id = ?", (target,))

        return {
            "deleted": True,
            "id": target,
            "name": row["name"],
            "description": row["description"],
            "deleted_rows": deleted_rows,
        }

    @staticmethod
    def _required_text(value: Any, field: str) -> str:
        text = str(value or "").strip()
        if not text:
            raise StoryStateError(f"{field} is required")
        return text

    @classmethod
    def _normalize_entity_ids(
        cls,
        entity_ids: Iterable[str] | None,
        field: str,
    ) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for raw_id in entity_ids or []:
            entity_id = cls._required_text(raw_id, field)
            if entity_id in seen:
                continue
            seen.add(entity_id)
            normalized.append(entity_id)
        return normalized

    def _validate_chapter_entity_ids(
        self,
        *,
        pov_entity_id: str | None,
        participant_entity_ids: Iterable[str] | None,
    ) -> list[str]:
        participant_ids = self._normalize_entity_ids(
            participant_entity_ids,
            "participant_entity_id",
        )
        all_ids = set(participant_ids)
        if pov_entity_id is not None:
            all_ids.add(self._required_text(pov_entity_id, "pov_entity_id"))
        if not all_ids:
            return participant_ids
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id FROM entities WHERE project_id = ? AND id IN ({})".format(
                    ",".join("?" for _ in all_ids)
                ),
                (self.project_id, *sorted(all_ids)),
            ).fetchall()
        found = {row["id"] for row in rows}
        missing = sorted(all_ids - found)
        if missing:
            raise StoryStateError(
                "chapter entity references must belong to this project: "
                + ", ".join(missing)
            )
        return participant_ids

    @staticmethod
    def _chapter(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["participant_entity_ids"] = _json_value(
            item.pop("participant_entity_ids_json"), []
        )
        item["contract"] = _json_value(item.pop("contract_json"), {})
        return item

    @staticmethod
    def _chapter_revision(row: sqlite3.Row) -> dict[str, Any]:
        return dict(row)

    def create_chapter(
        self,
        *,
        note_path: str,
        title: str,
        content_hash: str = "",
        content_length: int = 0,
        status: str = "planned",
        pov_entity_id: str | None = None,
        participant_entity_ids: Iterable[str] | None = None,
        contract: Mapping[str, Any] | None = None,
        author: str = "author",
    ) -> dict[str, Any]:
        note_path = self._required_text(note_path, "note_path").replace("\\", "/")
        title = self._required_text(title, "title")
        if status not in CHAPTER_STATUSES:
            raise StoryStateError(f"unsupported chapter status: {status}")
        if not isinstance(content_length, int) or content_length < 0:
            raise StoryStateError("content_length must be a non-negative integer")
        participant_ids = self._validate_chapter_entity_ids(
            pov_entity_id=pov_entity_id,
            participant_entity_ids=participant_entity_ids,
        )
        normalized_pov = (
            self._required_text(pov_entity_id, "pov_entity_id")
            if pov_entity_id is not None
            else None
        )
        normalized_contract = dict(contract or {})
        normalized_author = self._required_text(author, "author")
        chapter_id = self._new_id("chapter")
        revision_id = self._new_id("chapter_rev")
        now = _now()
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO chapters
                    (id, project_id, note_path, title, status, pov_entity_id,
                     participant_entity_ids_json, contract_json, current_revision_id,
                     content_hash, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chapter_id,
                        self.project_id,
                        note_path,
                        title,
                        status,
                        normalized_pov,
                        json.dumps(participant_ids, ensure_ascii=False),
                        json.dumps(normalized_contract, ensure_ascii=False),
                        revision_id,
                        str(content_hash or ""),
                        now,
                        now,
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO chapter_revisions
                    (id, chapter_id, project_id, base_revision_id, content_hash,
                     content_length, author, created_at)
                    VALUES (?, ?, ?, NULL, ?, ?, ?, ?)
                    """,
                    (
                        revision_id,
                        chapter_id,
                        self.project_id,
                        str(content_hash or ""),
                        content_length,
                        normalized_author,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise StoryStateError("chapter already exists for this note path") from exc
        return self.get_chapter(chapter_id)  # type: ignore[return-value]

    def get_chapter(self, chapter_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM chapters WHERE id = ? AND project_id = ?",
                (chapter_id, self.project_id),
            ).fetchone()
        return self._chapter(row) if row else None

    def find_chapter_by_note_path(self, note_path: str) -> dict[str, Any] | None:
        """The chapter whose body lives at this path, if any owns it.

        `UNIQUE(project_id, note_path)` makes this an indexed point lookup, which is
        what lets the write layer ask "am I about to edit a chapter?" on every save.
        """
        normalized = str(note_path or "").strip().replace("\\", "/")
        if not normalized:
            return None
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM chapters WHERE project_id = ? AND note_path = ?",
                (self.project_id, normalized),
            ).fetchone()
        return self._chapter(row) if row else None

    def list_chapters(self, *, status: str | None = None) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if status:
            if status not in CHAPTER_STATUSES:
                raise StoryStateError(f"unsupported chapter status: {status}")
            clauses.append("status = ?")
            params.append(status)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM chapters WHERE {' AND '.join(clauses)} "
                "ORDER BY updated_at, id",
                params,
            ).fetchall()
        return [self._chapter(row) for row in rows]

    @staticmethod
    def _note_path_key(value: str) -> list[Any]:
        # 路径里的数字段按数值比：`0010` 要排在 `0002` 之后，字符串序会把它排到前面。
        return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", value)]

    def chapter_sequence(self, *, status: str | None = None) -> list[dict[str, Any]]:
        """章节的**稿件顺序**（`note_path` 的自然序），与"最后动过哪一篇"无关。

        `list_chapters()` 排的是 `updated_at, id` —— 那是"最近改动"这一问的答案。
        两问共用一个读法会出事：打包层原先拿列表位置当"这一章之前的正文"，
        于是作者重排（改名 + `update_chapter_note_path`）之后，"前文"会随最后编辑的那一篇漂，
        实测能把前文漂成空集（DEV-20260926-019）。
        """

        return sorted(
            self.list_chapters(status=status),
            key=lambda item: self._note_path_key(str(item.get("note_path") or item["id"])),
        )

    def chapter_id_by_note_path(self) -> dict[str, str]:
        """笔记路径 → 章节 id。正文有两条入口（按章读、按文件读），身份只能在这一处认。

        检索与打包回来的笔记块只带 `path`，没有记录身份；不给它补上"这是哪一章"，
        同一份正文就会绕开按章那道闸 —— DEV-20260926-027 在工具面和打包层各实测到一处。
        """

        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, note_path FROM chapters WHERE project_id = ?", (self.project_id,)
            ).fetchall()
        index: dict[str, str] = {}
        for row in rows:
            note_path = str(row["note_path"] or "").strip().replace("\\", "/")
            if note_path:
                index[note_path] = str(row["id"])
        return index

    def list_chapter_revisions(self, chapter_id: str) -> list[dict[str, Any]]:
        if self.get_chapter(chapter_id) is None:
            raise StoryStateError("chapter not found")
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, chapter_id, project_id, base_revision_id, content_hash,
                       content_length, author, created_at
                FROM chapter_revisions
                WHERE chapter_id = ? AND project_id = ?
                ORDER BY created_at, id
                """,
                (chapter_id, self.project_id),
            ).fetchall()
        return [self._chapter_revision(row) for row in rows]

    def update_chapter_note_path(self, chapter_id: str, new_note_path: str) -> dict[str, Any] | None:
        """Re-point a chapter at its file after an application-initiated move/rename.

        `chapters.note_path` is what the chapter adapter opens, and the table has
        `UNIQUE(project_id, note_path)`. Nothing used to update it, so moving a
        chapter file left the chapter reading a path that no longer existed
        (audit F04: `content_available` flipped to false). This changes only the
        location; the chapter id, its revisions and its content hash are untouched.
        """
        normalized = str(new_note_path or "").strip().replace("\\", "/")
        if not normalized:
            raise StoryStateError("note_path is required")
        with self.transaction() as connection:
            existing = connection.execute(
                "SELECT id FROM chapters WHERE project_id = ? AND note_path = ?",
                (self.project_id, normalized),
            ).fetchone()
            if existing is not None and existing["id"] != chapter_id:
                raise StoryStateError(f"chapter already owns note_path: {normalized}")
            cursor = connection.execute(
                "UPDATE chapters SET note_path = ?, updated_at = ? "
                "WHERE project_id = ? AND id = ?",
                (normalized, _now(), self.project_id, chapter_id),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute(
                "SELECT * FROM chapters WHERE project_id = ? AND id = ?",
                (self.project_id, chapter_id),
            ).fetchone()
        return dict(row) if row else None

    def update_chapter(
        self,
        chapter_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
        content_hash: str | None = None,
        content_length: int | None = None,
        author: str = "author",
        **changes: Any,
    ) -> dict[str, Any]:
        allowed = {
            "title",
            "status",
            "pov_entity_id",
            "participant_entity_ids",
            "contract",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported chapter fields: {', '.join(sorted(unknown))}")
        current = self.get_chapter(chapter_id)
        if current is None:
            raise StoryStateError("chapter not found")
        if expected_revision_id is not None and expected_revision_id != current["current_revision_id"]:
            raise StoryStateError(
                f"revision conflict: expected {expected_revision_id}, current {current['current_revision_id']}"
            )
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the fact row is stale", status=409
            )

        merged = {
            "title": current["title"],
            "status": current["status"],
            "pov_entity_id": current["pov_entity_id"],
            "participant_entity_ids": current["participant_entity_ids"],
            "contract": current["contract"],
        }
        merged.update(changes)
        merged["title"] = self._required_text(merged["title"], "title")
        if merged["status"] not in CHAPTER_STATUSES:
            raise StoryStateError(f"unsupported chapter status: {merged['status']}")
        participants = self._validate_chapter_entity_ids(
            pov_entity_id=merged["pov_entity_id"],
            participant_entity_ids=merged["participant_entity_ids"],
        )
        normalized_pov = (
            self._required_text(merged["pov_entity_id"], "pov_entity_id")
            if merged["pov_entity_id"] is not None
            else None
        )
        normalized_contract = dict(merged["contract"] or {})
        updated_at = _now()
        assignments = [
            "title = ?",
            "status = ?",
            "pov_entity_id = ?",
            "participant_entity_ids_json = ?",
            "contract_json = ?",
            "updated_at = ?",
        ]
        values: list[Any] = [
            merged["title"],
            merged["status"],
            normalized_pov,
            json.dumps(participants, ensure_ascii=False),
            json.dumps(normalized_contract, ensure_ascii=False),
            updated_at,
        ]
        new_revision_id: str | None = None
        if content_hash is not None:
            if content_length is None:
                raise StoryStateError("content_length is required with content_hash")
            if not isinstance(content_length, int) or content_length < 0:
                raise StoryStateError("content_length must be a non-negative integer")
            normalized_author = self._required_text(author, "author")
            new_revision_id = self._new_id("chapter_rev")
            assignments[0:0] = [
                "current_revision_id = ?",
                "content_hash = ?",
            ]
            values[0:0] = [new_revision_id, str(content_hash)]

        where = "id = ? AND project_id = ?"
        where_values: list[Any] = [chapter_id, self.project_id]
        if expected_revision_id is not None:
            where += " AND current_revision_id = ?"
            where_values.append(expected_revision_id)
        if expected_updated_at is not None:
            where += " AND updated_at = ?"
            where_values.append(expected_updated_at)

        with self._connect() as connection:
            if new_revision_id is not None:
                connection.execute(
                    """
                    INSERT INTO chapter_revisions
                    (id, chapter_id, project_id, base_revision_id, content_hash,
                     content_length, author, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_revision_id,
                        chapter_id,
                        self.project_id,
                        current["current_revision_id"],
                        str(content_hash),
                        content_length,
                        normalized_author,
                        updated_at,
                    ),
                )
            cursor = connection.execute(
                f"UPDATE chapters SET {', '.join(assignments)} WHERE {where}",
                (*values, *where_values),
            )
            if cursor.rowcount != 1:
                raise StoryStateError("revision conflict: chapter changed before it was saved")
        return self.get_chapter(chapter_id)  # type: ignore[return-value]

    @classmethod
    def _normalize_evidence(
        cls,
        evidence: Iterable[Mapping[str, Any]] | None,
    ) -> list[dict[str, str]]:
        """Normalize author-facing source references before persisting them.

        Evidence is deliberately small and explicit: every reference names its
        source, while locator/quote/revision_id provide optional precision for
        a note, imported document, or later text revision.
        """
        normalized: list[dict[str, str]] = []
        for raw_item in evidence or []:
            if not isinstance(raw_item, Mapping):
                raise StoryStateError("evidence entries must be objects")
            item = {"source": cls._required_text(raw_item.get("source"), "evidence source")}
            for field in ("locator", "quote", "revision_id", "start", "end"):
                value = raw_item.get(field)
                if value is None:
                    continue
                text = str(value).strip()
                if text:
                    item[field] = text
            normalized.append(item)
        return normalized

    def _validate_entity_reference(self, entity_id: str | None, field: str) -> str | None:
        if entity_id is None:
            return None
        normalized = self._required_text(entity_id, field)
        with self._connect() as connection:
            exists = connection.execute(
                "SELECT 1 FROM entities WHERE id = ? AND project_id = ?",
                (normalized, self.project_id),
            ).fetchone()
        if exists is None:
            raise StoryStateError(f"{field} must belong to this project")
        return normalized

    @staticmethod
    def _fact(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["evidence"] = _json_value(item.pop("evidence_json"), [])
        item["metadata"] = _json_value(item.pop("metadata_json"), {})
        return item

    @staticmethod
    def _thread(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["entity_ids"] = _json_value(item.pop("entity_ids_json"), [])
        item["chapter_ids"] = _json_value(item.pop("chapter_ids_json"), [])
        item["metadata"] = _json_value(item.pop("metadata_json"), {})
        return item

    def _validate_fact_values(
        self,
        *,
        subject_entity_id: str,
        predicate: str,
        object_entity_id: str | None,
        object_value: str | None,
        status: str,
        evidence: Iterable[Mapping[str, Any]] | None,
        valid_from: str | None,
        valid_to: str | None,
        source: str,
        confidence: str,
        revision_id: str | None = None,
        source_stamp: str | None = None,
        notes: str,
    ) -> tuple[str, str, str | None, str | None, str, list[dict[str, str]], str | None, str | None, str, str, str, str]:
        subject_entity_id = self._validate_entity_reference(
            self._required_text(subject_entity_id, "subject_entity_id"),
            "subject_entity_id",
        )
        predicate = self._required_text(predicate, "predicate").lower()
        object_entity_id = self._validate_entity_reference(object_entity_id, "object_entity_id")
        object_value = str(object_value or "").strip() or None
        if object_entity_id is None and object_value is None:
            raise StoryStateError("fact requires object_entity_id or object_value")
        if object_entity_id == subject_entity_id:
            raise StoryStateError("fact subject and object must be different")
        if status not in FACT_STATUSES:
            raise StoryStateError(f"unsupported fact status: {status}")
        if source not in RELATION_SOURCES:
            raise StoryStateError(f"unsupported fact source: {source}")
        if confidence not in RELATION_CONFIDENCES:
            raise StoryStateError(f"unsupported fact confidence: {confidence}")
        for field, value in (("valid_from", valid_from), ("valid_to", valid_to)):
            if value is not None:
                try:
                    datetime.fromisoformat(value)
                except (TypeError, ValueError) as exc:
                    raise StoryStateError(f"{field} must be an ISO date/time") from exc
        if valid_from and valid_to and datetime.fromisoformat(valid_from) > datetime.fromisoformat(valid_to):
            raise StoryStateError("valid_from cannot be after valid_to")
        revision_id = self._required_text(revision_id or "validation", "revision_id")
        evidence_list = self._normalize_evidence(evidence)
        return (
            subject_entity_id,
            predicate,
            object_entity_id,
            object_value,
            status,
            evidence_list,
            valid_from,
            valid_to,
            source,
            confidence,
            revision_id,
            str(notes or "").strip(),
        )

    def validate_fact_input(self, **values: Any) -> None:
        """Validate a fact payload without opening a write transaction."""
        self._validate_fact_values(**values)

    def create_fact(
        self,
        *,
        subject_entity_id: str,
        predicate: str,
        object_entity_id: str | None = None,
        object_value: str | None = None,
        status: str = "active",
        evidence: Iterable[Mapping[str, Any]] | None = None,
        valid_from: str | None = None,
        valid_to: str | None = None,
        source: str = "author",
        confidence: str = "confirmed",
        revision_id: str | None = None,
        source_stamp: str | None = None,
        notes: str = "",
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if revision_id is not None:
            raise StoryRevisionError(
                "revision_id_is_server_managed", "revision_id is assigned by the server"
            )
        revision_id = self._new_id("rev")
        (
            subject_entity_id,
            predicate,
            object_entity_id,
            object_value,
            status,
            evidence_list,
            valid_from,
            valid_to,
            source,
            confidence,
            revision_id,
            notes,
        ) = self._validate_fact_values(
            subject_entity_id=subject_entity_id,
            predicate=predicate,
            object_entity_id=object_entity_id,
            object_value=object_value,
            status=status,
            evidence=evidence,
            valid_from=valid_from,
            valid_to=valid_to,
            source=source,
            confidence=confidence,
            revision_id=revision_id,
            notes=notes,
        )
        fact_id = self._new_id("fact")
        now = _now()
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO facts
                    (id, project_id, subject_entity_id, predicate, object_entity_id,
                     object_value, status, evidence_json, valid_from, valid_to,
                     source, confidence, revision_id, source_stamp, notes, metadata_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fact_id,
                        self.project_id,
                        subject_entity_id,
                        predicate,
                        object_entity_id,
                        object_value,
                        status,
                        json.dumps(evidence_list, ensure_ascii=False),
                        valid_from,
                        valid_to,
                        source,
                        confidence,
                        revision_id,
                        source_stamp,
                        notes,
                        json.dumps(dict(metadata or {}), ensure_ascii=False),
                        now,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise StoryStateError("fact could not be stored") from exc
        return self.get_fact(fact_id)  # type: ignore[return-value]

    def get_fact(self, fact_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM facts WHERE id = ? AND project_id = ?",
                (fact_id, self.project_id),
            ).fetchone()
        return self._fact(row) if row else None

    def list_facts(
        self,
        *,
        entity_id: str | None = None,
        predicate: str | None = None,
        status: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if entity_id:
            clauses.append("(subject_entity_id = ? OR object_entity_id = ?)")
            params.extend([entity_id, entity_id])
        if predicate:
            clauses.append("predicate = ?")
            params.append(predicate.lower())
        if status:
            if status not in FACT_STATUSES:
                raise StoryStateError(f"unsupported fact status: {status}")
            clauses.append("status = ?")
            params.append(status)
        window, window_params = _pagination_window(limit, offset)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM facts WHERE {' AND '.join(clauses)} ORDER BY created_at, id{window}",
                (*params, *window_params),
            ).fetchall()
        return [self._fact(row) for row in rows]

    def update_fact(
        self,
        fact_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        """Update one fact with a required server-issued revision CAS.

        ``expected_updated_at`` is an optional secondary guard for callers that
        also track timestamps. The opaque ``revision_id`` is rotated by the
        server in the same conditional UPDATE that persists the change.
        """
        if "revision_id" in changes:
            raise StoryRevisionError(
                "revision_id_is_server_managed", "revision_id is assigned by the server"
            )
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        if not changes:
            raise StoryRevisionError("empty_patch", "PATCH must contain at least one change")

        allowed = {
            "subject_entity_id",
            "predicate",
            "object_entity_id",
            "object_value",
            "status",
            "evidence",
            "valid_from",
            "valid_to",
            "source",
            "confidence",
            "source_stamp",
            "notes",
            "metadata",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported fact fields: {', '.join(sorted(unknown))}")
        current = self.get_fact(fact_id)
        if current is None:
            raise StoryStateError("fact not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the fact version is stale", status=409
            )
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the thread row is stale", status=409
            )
        merged = {
            "subject_entity_id": current["subject_entity_id"],
            "predicate": current["predicate"],
            "object_entity_id": current["object_entity_id"],
            "object_value": current["object_value"],
            "status": current["status"],
            "evidence": current["evidence"],
            "valid_from": current["valid_from"],
            "valid_to": current["valid_to"],
            "source": current["source"],
            "confidence": current["confidence"],
            "revision_id": current["revision_id"],
            "source_stamp": current["source_stamp"],
            "notes": current["notes"],
            "metadata": current["metadata"],
        }
        merged.update(changes)
        return self._replace_fact(fact_id, current, merged, expected_revision_id, expected_updated_at)

    def _replace_fact(
        self,
        fact_id: str,
        current: Mapping[str, Any],
        merged: Mapping[str, Any],
        expected_revision_id: str | None,
        expected_updated_at: str | None = None,
    ) -> dict[str, Any]:
        subject = self._validate_entity_reference(merged["subject_entity_id"], "subject_entity_id")
        object_entity = self._validate_entity_reference(merged["object_entity_id"], "object_entity_id")
        object_value = str(merged["object_value"] or "").strip() or None
        if object_entity is None and object_value is None:
            raise StoryStateError("fact requires object_entity_id or object_value")
        if subject == object_entity:
            raise StoryStateError("fact subject and object must be different")
        predicate = self._required_text(merged["predicate"], "predicate").lower()
        if merged["status"] not in FACT_STATUSES:
            raise StoryStateError(f"unsupported fact status: {merged['status']}")
        if merged["source"] not in RELATION_SOURCES:
            raise StoryStateError(f"unsupported fact source: {merged['source']}")
        if merged["confidence"] not in RELATION_CONFIDENCES:
            raise StoryStateError(f"unsupported fact confidence: {merged['confidence']}")
        evidence = self._normalize_evidence(merged["evidence"])
        revision_id = self._new_id("rev")
        source_stamp = merged.get("source_stamp")
        metadata = dict(merged.get("metadata") or {})
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE facts SET subject_entity_id = ?, predicate = ?, object_entity_id = ?,
                    object_value = ?, status = ?, evidence_json = ?, valid_from = ?,
                    valid_to = ?, source = ?, confidence = ?, revision_id = ?, notes = ?,
                    source_stamp = ?, metadata_json = ?,
                    updated_at = ?
                WHERE id = ? AND project_id = ?
                  AND (? IS NULL OR revision_id = ?)
                  AND (? IS NULL OR updated_at = ?)
                """,
                (
                    subject, predicate, object_entity, object_value, merged["status"],
                    json.dumps(evidence, ensure_ascii=False), merged["valid_from"],
                    merged["valid_to"], merged["source"], merged["confidence"],
                    revision_id, str(merged["notes"] or "").strip(),
                    source_stamp, json.dumps(metadata, ensure_ascii=False), _now(), fact_id,
                    self.project_id, expected_revision_id, expected_revision_id,
                    expected_updated_at, expected_updated_at,
                ),
            )
            if cursor.rowcount != 1:
                raise StoryRevisionError(
                    "revision_conflict", "revision conflict: fact changed before it was saved", status=409
                )
        return self.get_fact(fact_id)  # type: ignore[return-value]

    def delete_fact(
        self,
        fact_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
    ) -> dict[str, Any]:
        """Delete one fact after a required opaque revision compare-and-swap."""
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        current = self.get_fact(fact_id)
        if current is None:
            raise StoryStateError("fact not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError("revision_conflict", "revision conflict: the fact version is stale", status=409)
        with self._connect() as connection:
            cursor = connection.execute(
                """
                DELETE FROM facts
                WHERE id = ? AND project_id = ?
                  AND revision_id = ?
                  AND (? IS NULL OR updated_at = ?)
                """,
                (
                    fact_id,
                    self.project_id,
                    expected_revision_id,
                    expected_updated_at,
                    expected_updated_at,
                ),
            )
        if cursor.rowcount != 1:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: fact changed before it was deleted", status=409
            )
        return current

    def create_thread(
        self,
        *,
        title: str,
        summary: str = "",
        status: str = "open",
        entity_ids: Iterable[str] | None = None,
        chapter_ids: Iterable[str] | None = None,
        revision_id: str | None = None,
        source_stamp: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if revision_id is not None:
            raise StoryRevisionError(
                "revision_id_is_server_managed", "revision_id is assigned by the server"
            )
        title = self._required_text(title, "title")
        if status not in THREAD_STATUSES:
            raise StoryStateError(f"unsupported thread status: {status}")
        entity_ids = self._normalize_entity_ids(entity_ids, "entity_id")
        chapter_ids = self._normalize_entity_ids(chapter_ids, "chapter_id")
        self._validate_chapter_ids(chapter_ids)
        for entity_id in entity_ids:
            self._validate_entity_reference(entity_id, "entity_id")
        revision_id = self._new_id("rev")
        thread_id = self._new_id("thread")
        now = _now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO threads
                (id, project_id, title, summary, status, entity_ids_json,
                 chapter_ids_json, revision_id, source_stamp, metadata_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    thread_id, self.project_id, title, str(summary or "").strip(), status,
                    json.dumps(entity_ids, ensure_ascii=False),
                    json.dumps(chapter_ids, ensure_ascii=False), revision_id, source_stamp,
                    json.dumps(dict(metadata or {}), ensure_ascii=False), now, now,
                ),
            )
        return self.get_thread(thread_id)  # type: ignore[return-value]

    def _validate_chapter_ids(self, chapter_ids: Iterable[str] | None) -> None:
        ids = self._normalize_entity_ids(chapter_ids, "chapter_id")
        if not ids:
            return
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id FROM chapters WHERE project_id = ? AND id IN ({})".format(
                    ",".join("?" for _ in ids)
                ),
                (self.project_id, *sorted(ids)),
            ).fetchall()
        found = {row["id"] for row in rows}
        missing = sorted(set(ids) - found)
        if missing:
            raise StoryStateError(
                "thread chapter references must belong to this project: "
                + ", ".join(missing)
            )

    def get_thread(self, thread_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM threads WHERE id = ? AND project_id = ?",
                (thread_id, self.project_id),
            ).fetchone()
        return self._thread(row) if row else None

    def list_threads(
        self, *, status: str | None = None, limit: int | None = None, offset: int = 0
    ) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if status:
            if status not in THREAD_STATUSES:
                raise StoryStateError(f"unsupported thread status: {status}")
            clauses.append("status = ?")
            params.append(status)
        window, window_params = _pagination_window(limit, offset)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM threads WHERE {' AND '.join(clauses)} ORDER BY updated_at, id{window}",
                (*params, *window_params),
            ).fetchall()
        return [self._thread(row) for row in rows]

    def update_thread(
        self,
        thread_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        """Update a story line with a required opaque revision compare-and-swap."""

        if "revision_id" in changes:
            raise StoryRevisionError(
                "revision_id_is_server_managed", "revision_id is assigned by the server"
            )
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        if not changes:
            raise StoryRevisionError("empty_patch", "PATCH must contain at least one change")

        allowed = {
            "title",
            "summary",
            "status",
            "entity_ids",
            "chapter_ids",
            "source_stamp",
            "metadata",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported thread fields: {', '.join(sorted(unknown))}")
        current = self.get_thread(thread_id)
        if current is None:
            raise StoryStateError("thread not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the thread version is stale", status=409
            )
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the relationship row is stale", status=409
            )

        merged = {
            "title": current["title"],
            "summary": current["summary"],
            "status": current["status"],
            "entity_ids": current["entity_ids"],
            "chapter_ids": current["chapter_ids"],
            "source_stamp": current["source_stamp"],
            "metadata": current["metadata"],
        }
        merged.update(changes)
        title = self._required_text(merged["title"], "title")
        summary = str(merged["summary"] or "").strip()
        status = merged["status"]
        if status not in THREAD_STATUSES:
            raise StoryStateError(f"unsupported thread status: {status}")
        entity_ids = self._normalize_entity_ids(merged["entity_ids"], "entity_id")
        chapter_ids = self._normalize_entity_ids(merged["chapter_ids"], "chapter_id")
        self._validate_chapter_ids(chapter_ids)
        for entity_id in entity_ids:
            self._validate_entity_reference(entity_id, "entity_id")
        revision_id = self._new_id("rev")

        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE threads SET title = ?, summary = ?, status = ?,
                    entity_ids_json = ?, chapter_ids_json = ?, revision_id = ?, source_stamp = ?,
                    metadata_json = ?,
                    updated_at = ?
                WHERE id = ? AND project_id = ?
                  AND revision_id = ?
                  AND (? IS NULL OR updated_at = ?)
                """,
                (
                    title,
                    summary,
                    status,
                    json.dumps(entity_ids, ensure_ascii=False),
                    json.dumps(chapter_ids, ensure_ascii=False),
                    revision_id,
                    merged["source_stamp"],
                    json.dumps(dict(merged.get("metadata") or {}), ensure_ascii=False),
                    _now(),
                    thread_id,
                    self.project_id,
                    expected_revision_id,
                    expected_updated_at,
                    expected_updated_at,
                ),
            )
            if cursor.rowcount != 1:
                # 读后预检挡不住"预检之后、写入之前"这一段的并发写，守卫在 SQL 这一层，
                # 没命中就是冲突 —— 不能把没写进去当成成功返回。
                raise StoryRevisionError(
                    "revision_conflict", "revision conflict: story line changed before it was saved", status=409
                )
        return self.get_thread(thread_id)  # type: ignore[return-value]

    def delete_thread(
        self,
        thread_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
    ) -> dict[str, Any]:
        """Delete one story line after a required opaque revision compare-and-swap."""
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        current = self.get_thread(thread_id)
        if current is None:
            raise StoryStateError("thread not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError("revision_conflict", "revision conflict: the thread version is stale", status=409)
        with self._connect() as connection:
            cursor = connection.execute(
                """
                DELETE FROM threads
                WHERE id = ? AND project_id = ?
                  AND revision_id = ?
                  AND (? IS NULL OR updated_at = ?)
                """,
                (
                    thread_id,
                    self.project_id,
                    expected_revision_id,
                    expected_updated_at,
                    expected_updated_at,
                ),
            )
        if cursor.rowcount != 1:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: story line changed before it was deleted", status=409
            )
        return current

    # —— K02 §4.1 导航层级：目录与成员 ——————————————————————————————————————
    #
    # 目录树是**投影**：成员行只存 `record_type + record_id`，指向已有的权威记录。
    # 同一条记录可以挂在两个目录下，权威行仍是一份；移动/删除导航引用一律不碰正典，
    # 也不往 `relationships` 写任何行（目录归类与故事内的"位于/包含"是两件事）。
    # 新表的服务端版本从 '1' 起自增：调用方**不能**自填，所以这里不受
    # "`revision_id` 语义待裁"那一格的影响（盘点文档 §8 第 2 条）。

    CATALOG_RECORD_TYPES = ("entity", "fact", "relationship", "thread")

    def _next_catalog_revision(current: Any) -> str:
        try:
            return str(int(str(current)) + 1)
        except (TypeError, ValueError):
            return "1"

    def _catalog(self, connection: sqlite3.Connection, catalog_id: str) -> dict[str, Any] | None:
        row = connection.execute(
            "SELECT * FROM story_catalogs WHERE id = ? AND project_id = ?",
            (catalog_id, self.project_id),
        ).fetchone()
        return self._catalog_row(row) if row is not None else None

    def _catalog_row(self, row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "parent_id": row["parent_id"],
            "name": row["name"],
            "position": int(row["position"]),
            "revision_id": row["revision_id"],
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _member_row(self, row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "catalog_id": row["catalog_id"],
            "record_type": row["record_type"],
            "record_id": row["record_id"],
            "position": int(row["position"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _resolve_navigation_reference(
        self, connection: sqlite3.Connection, record_type: str, record_id: str
    ) -> None:
        """有类型的 record_ref：类型与所指记录必须对得上，且必须在本项目内。"""
        if record_type not in self.CATALOG_RECORD_TYPES:
            raise StoryStateError(
                f"unsupported navigation record type: {record_type} "
                f"(expected one of {', '.join(self.CATALOG_RECORD_TYPES)})"
            )
        clean_id = self._required_text(record_id, "record_id")
        table = {"entity": "entities", "fact": "facts", "relationship": "relationships", "thread": "threads"}[
            record_type
        ]
        row = connection.execute(
            f"SELECT project_id FROM {table} WHERE id = ?",  # noqa: S608 - 表名来自上面的白名单
            (clean_id,),
        ).fetchone()
        if row is None:
            raise StoryStateError(f"navigation reference points at a missing record: {record_type}:{clean_id}")
        if row["project_id"] != self.project_id:
            raise StoryStateError(
                f"navigation reference crosses projects: {record_type}:{clean_id} belongs to another project"
            )

    def create_catalog(
        self,
        *,
        name: str,
        parent_id: str | None = None,
        position: int | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        title = self._required_text(name, "name")
        with self._connect() as connection:
            parent: str | None = None
            if parent_id is not None and str(parent_id).strip():
                parent = self._required_text(parent_id, "parent_id")
                if self._catalog(connection, parent) is None:
                    raise StoryStateError("parent catalog not found in this project")
            resolved_position = (
                int(position)
                if position is not None
                else int(
                    connection.execute(
                        "SELECT COALESCE(MAX(position), 0) + 1 FROM story_catalogs"
                        " WHERE project_id = ? AND parent_id IS ?",
                        (self.project_id, parent),
                    ).fetchone()[0]
                )
            )
            catalog_id = self._new_id("cat")
            now = _now()
            connection.execute(
                """
                INSERT INTO story_catalogs (
                    id, project_id, parent_id, name, position, revision_id, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, '1', ?, ?, ?)
                """,
                (
                    catalog_id,
                    self.project_id,
                    parent,
                    title,
                    resolved_position,
                    json.dumps(dict(metadata or {}), ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return self.get_catalog(catalog_id)  # type: ignore[return-value]

    def get_catalog(self, catalog_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            return self._catalog(connection, catalog_id)

    def list_catalogs(self, *, limit: int | None = None, offset: int = 0) -> list[dict[str, Any]]:
        window, window_params = _pagination_window(limit, offset)
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_catalogs WHERE project_id = ? ORDER BY position, id" + window,
                (self.project_id, *window_params),
            ).fetchall()
        return [self._catalog_row(row) for row in rows]

    def move_catalog(
        self,
        catalog_id: str,
        *,
        parent_id: str | None,
        position: int | None = None,
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        """重新挂父。目录层级**必须无环**（计划 §4.2：目录/层级包含拒绝环）。"""
        with self._connect() as connection:
            current = self._catalog(connection, catalog_id)
            if current is None:
                raise StoryStateError("catalog not found")
            if expected_revision_id is not None and expected_revision_id != current["revision_id"]:
                raise StoryStateError(
                    f"revision conflict: expected {expected_revision_id}, current {current['revision_id']}"
                )
            target_parent: str | None = None
            if parent_id is not None and str(parent_id).strip():
                target_parent = self._required_text(parent_id, "parent_id")
                if self._catalog(connection, target_parent) is None:
                    raise StoryStateError("parent catalog not found in this project")
                # 从新父亲往上走：撞上自己（或自己的子孙）就是成环
                walker: str | None = target_parent
                seen: set[str] = set()
                while walker is not None:
                    if walker == catalog_id:
                        raise StoryStateError("catalog cycle refused: a catalog cannot nest under itself")
                    if walker in seen:
                        raise StoryStateError("catalog cycle refused: the existing parent chain already loops")
                    seen.add(walker)
                    ancestor = self._catalog(connection, walker)
                    if ancestor is None:
                        raise StoryStateError("catalog cycle check stopped at a missing catalog")
                    walker = ancestor["parent_id"]
            cursor = connection.execute(
                """
                UPDATE story_catalogs SET parent_id = ?, position = ?, revision_id = ?, updated_at = ?
                WHERE id = ? AND project_id = ?
                  AND (? IS NULL OR revision_id = ?)
                """,
                (
                    target_parent,
                    int(position) if position is not None else current["position"],
                    self._next_catalog_revision(current["revision_id"]),
                    _now(),
                    catalog_id,
                    self.project_id,
                    expected_revision_id,
                    expected_revision_id,
                ),
            )
            if cursor.rowcount != 1:
                raise StoryStateError("revision conflict: catalog changed before it was moved")
        return self.get_catalog(catalog_id)  # type: ignore[return-value]

    def delete_catalog(self, catalog_id: str, *, expected_revision_id: str | None = None) -> dict[str, Any]:
        """删目录就是删导航投影：子目录、成员引用都还在权威侧，绝不级联删记录。"""
        with self._connect() as connection:
            current = self._catalog(connection, catalog_id)
            if current is None:
                raise StoryStateError("catalog not found")
            if expected_revision_id is not None and expected_revision_id != current["revision_id"]:
                raise StoryStateError(
                    f"revision conflict: expected {expected_revision_id}, current {current['revision_id']}"
                )
            children = int(
                connection.execute(
                    "SELECT COUNT(*) FROM story_catalogs WHERE project_id = ? AND parent_id = ?",
                    (self.project_id, catalog_id),
                ).fetchone()[0]
            )
            members = int(
                connection.execute(
                    "SELECT COUNT(*) FROM story_catalog_members WHERE project_id = ? AND catalog_id = ?",
                    (self.project_id, catalog_id),
                ).fetchone()[0]
            )
            if children or members:
                raise StoryStateError(
                    f"catalog still holds {children} sub-catalog(s) and {members} navigation reference(s); "
                    "move them elsewhere before deleting the catalog"
                )
            cursor = connection.execute(
                "DELETE FROM story_catalogs WHERE id = ? AND project_id = ? AND (? IS NULL OR revision_id = ?)",
                (catalog_id, self.project_id, expected_revision_id, expected_revision_id),
            )
            if cursor.rowcount != 1:
                raise StoryStateError("revision conflict: catalog changed before it was deleted")
        return current

    def add_catalog_member(
        self, catalog_id: str, *, record_type: str, record_id: str, position: int | None = None
    ) -> dict[str, Any]:
        """挂一条导航引用。同一 (目录, 类型, 记录) 重复挂不产生第二行（迁移可重跑）。"""
        clean_type = self._required_text(record_type, "record_type").lower()
        with self._connect() as connection:
            catalog = self._catalog(connection, catalog_id)
            if catalog is None:
                raise StoryStateError("catalog not found in this project")
            self._resolve_navigation_reference(connection, clean_type, record_id)
            existing = connection.execute(
                "SELECT * FROM story_catalog_members WHERE catalog_id = ? AND record_type = ? AND record_id = ?",
                (catalog_id, clean_type, record_id.strip()),
            ).fetchone()
            if existing is not None:
                return self._member_row(existing)
            resolved_position = (
                int(position)
                if position is not None
                else int(
                    connection.execute(
                        "SELECT COALESCE(MAX(position), 0) + 1 FROM story_catalog_members WHERE catalog_id = ?",
                        (catalog_id,),
                    ).fetchone()[0]
                )
            )
            member_id = self._new_id("catm")
            now = _now()
            connection.execute(
                """
                INSERT INTO story_catalog_members (
                    id, project_id, catalog_id, record_type, record_id, position, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (member_id, self.project_id, catalog_id, clean_type, record_id.strip(), resolved_position, now, now),
            )
            row = connection.execute(
                "SELECT * FROM story_catalog_members WHERE id = ?", (member_id,)
            ).fetchone()
        return self._member_row(row)  # type: ignore[arg-type]

    def list_catalog_members(
        self, catalog_id: str, *, limit: int | None = None, offset: int = 0
    ) -> list[dict[str, Any]]:
        window, window_params = _pagination_window(limit, offset)
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_catalog_members WHERE project_id = ? AND catalog_id = ? ORDER BY position, id" + window,
                (self.project_id, catalog_id, *window_params),
            ).fetchall()
        return [self._member_row(row) for row in rows]

    def _all_catalog_members(self) -> list[dict[str, Any]]:
        """整份投影的行，供 Story 提交快照用（作者改动要能在历史里看见并随恢复回来）。"""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_catalog_members WHERE project_id = ? ORDER BY catalog_id, position, id",
                (self.project_id,),
            ).fetchall()
        return [self._member_row(row) for row in rows]

    def move_catalog_member(
        self, member_id: str, *, target_catalog_id: str, position: int | None = None
    ) -> dict[str, Any]:
        """把引用挪到另一个目录下 —— 只动投影，权威行与 relationships 都不碰。"""
        with self._connect() as connection:
            member = connection.execute(
                "SELECT * FROM story_catalog_members WHERE id = ? AND project_id = ?", (member_id, self.project_id)
            ).fetchone()
            if member is None:
                raise StoryStateError("navigation reference not found")
            target = self._catalog(connection, target_catalog_id)
            if target is None:
                raise StoryStateError("target catalog not found in this project")
            clash = connection.execute(
                "SELECT id FROM story_catalog_members WHERE catalog_id = ? AND record_type = ? AND record_id = ?",
                (target_catalog_id, member["record_type"], member["record_id"]),
            ).fetchone()
            if clash is not None and clash["id"] != member_id:
                raise StoryStateError("target catalog already holds this navigation reference")
            cursor = connection.execute(
                """
                UPDATE story_catalog_members SET catalog_id = ?, position = ?, updated_at = ?
                WHERE id = ? AND project_id = ?
                """,
                (
                    target_catalog_id,
                    int(position) if position is not None else int(member["position"]),
                    _now(),
                    member_id,
                    self.project_id,
                ),
            )
            if cursor.rowcount != 1:
                raise StoryStateError("navigation reference changed before it was moved")
            row = connection.execute("SELECT * FROM story_catalog_members WHERE id = ?", (member_id,)).fetchone()
        return self._member_row(row)  # type: ignore[arg-type]

    def remove_catalog_member(self, member_id: str) -> dict[str, Any]:
        """删导航引用：权威记录必须原样留着。"""
        with self._connect() as connection:
            member = connection.execute(
                "SELECT * FROM story_catalog_members WHERE id = ? AND project_id = ?", (member_id, self.project_id)
            ).fetchone()
            if member is None:
                raise StoryStateError("navigation reference not found")
            removed = self._member_row(member)
            connection.execute(
                "DELETE FROM story_catalog_members WHERE id = ? AND project_id = ?", (member_id, self.project_id)
            )
        return removed

    def _restore_catalog_rows(self, connection: sqlite3.Connection, snapshot: Mapping[str, Any]) -> None:
        """把导航投影恢复到提交时那一版。

        两件事不能省：目录要按父在子先的顺序回来（自引用外键），
        而每条引用都必须指向**这一次恢复出来的**权威记录 —— 恢复出一个悬空引用，
        等于给作者一个点开就报错的目录。
        """
        catalogs = [dict(item) for item in snapshot.get("catalogs", []) or []]
        members = [dict(item) for item in snapshot.get("catalog_members", []) or []]

        placed: set[str] = set()
        pending = catalogs
        while pending:
            progressed = False
            for catalog in list(pending):
                if catalog.get("project_id") != self.project_id:
                    raise StoryStateError("commit contains a cross-project catalog")
                parent = catalog.get("parent_id") or None
                if parent is not None and parent not in placed:
                    continue
                catalog_id = self._required_text(catalog.get("id"), "catalog.id")
                connection.execute(
                    """
                    INSERT INTO story_catalogs (
                        id, project_id, parent_id, name, position, revision_id, metadata_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        catalog_id,
                        self.project_id,
                        parent,
                        self._required_text(catalog.get("name"), "catalog.name"),
                        int(catalog.get("position") or 0),
                        str(catalog.get("revision_id") or "1"),
                        json.dumps(dict(catalog.get("metadata") or {}), ensure_ascii=False),
                        catalog.get("created_at", _now()),
                        catalog.get("updated_at", _now()),
                    ),
                )
                placed.add(catalog_id)
                pending.remove(catalog)
                progressed = True
            if not progressed:
                raise StoryStateError("commit contains a catalog cycle; the projection cannot be restored")

        for member in members:
            if member.get("project_id") != self.project_id:
                raise StoryStateError("commit contains a cross-project navigation reference")
            record_type = self._required_text(member.get("record_type"), "member.record_type").lower()
            if record_type not in self.CATALOG_RECORD_TYPES:
                raise StoryStateError(f"commit contains an unsupported navigation record type: {record_type}")
            record_id = self._required_text(member.get("record_id"), "member.record_id")
            table = {"entity": "entities", "fact": "facts", "relationship": "relationships", "thread": "threads"}[
                record_type
            ]
            if (
                connection.execute(
                    f"SELECT 1 FROM {table} WHERE id = ? AND project_id = ?",  # noqa: S608 - 表名来自上面的白名单
                    (record_id, self.project_id),
                ).fetchone()
                is None
            ):
                raise StoryStateError(f"commit contains a dangling navigation reference: {record_type}:{record_id}")
            catalog_id = self._required_text(member.get("catalog_id"), "member.catalog_id")
            if catalog_id not in placed:
                raise StoryStateError("commit contains a navigation reference for a missing catalog")
            connection.execute(
                """
                INSERT INTO story_catalog_members (
                    id, project_id, catalog_id, record_type, record_id, position, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self._required_text(member.get("id"), "member.id"),
                    self.project_id,
                    catalog_id,
                    record_type,
                    record_id,
                    int(member.get("position") or 0),
                    member.get("created_at", _now()),
                    member.get("updated_at", _now()),
                ),
            )

    def story_graph(self) -> dict[str, list[dict[str, Any]]]:
        entities = self.list_entities(status=None)
        chapters = self.list_chapters()
        threads = self.list_threads()
        relationships = self.list_relationships()
        facts = self.list_facts()
        return build_story_graph(
            entities=entities,
            chapters=chapters,
            threads=threads,
            relationships=relationships,
            facts=facts,
        )

    def story_graph_neighborhood(
        self,
        *,
        focus_type: str,
        focus_id: str,
        relationship_type: str | None = None,
        at_position_id: str | None = None,
        reader_position_id: str | None = None,
        viewer_entity_id: str | None = None,
        depth: int = 1,
        node_limit: int = 100,
        edge_limit: int = 200,
    ) -> dict[str, Any]:
        """Return a bounded, stable neighborhood without loading the whole project graph.

        Focused API reads use the adjacency columns and project predicates directly. The old
        ``story_graph`` DTO remains available to existing readers; callers opt into this
        projection by supplying a focus. POV judgments happen in the store before the response
        is clipped, and withheld identities are never copied into the public projection.
        """
        clean_type = str(focus_type or "").strip().lower()
        clean_id = self._required_text(focus_id, "focus_id")
        if clean_type not in {"entity", "chapter", "thread"}:
            raise StoryStateError("focus_type must be entity, chapter, or thread")
        if not isinstance(depth, int) or isinstance(depth, bool) or depth not in {1, 2}:
            raise StoryStateError("depth must be 1 or 2")
        if not isinstance(node_limit, int) or isinstance(node_limit, bool) or not 1 <= node_limit <= 100:
            raise StoryStateError("node_limit must be between 1 and 100")
        if not isinstance(edge_limit, int) or isinstance(edge_limit, bool) or not 1 <= edge_limit <= 200:
            raise StoryStateError("edge_limit must be between 1 and 200")
        clean_relationship_type = (
            canonical_relation_type(relationship_type) if str(relationship_type or "").strip() else None
        )
        clean_at = str(at_position_id or "").strip() or None
        clean_reader = str(reader_position_id or "").strip() or None
        clean_viewer = str(viewer_entity_id or "").strip() or None

        table_info = {
            "entity": ("entities", self._entity),
            "chapter": ("chapters", self._chapter),
            "thread": ("threads", self._thread),
        }

        def load_node(connection: sqlite3.Connection, kind: str, ident: str) -> dict[str, Any] | None:
            table, decoder = table_info[kind]
            row = connection.execute(
                f"SELECT * FROM {table} WHERE project_id = ? AND id = ?",  # noqa: S608 - allowlisted table
                (self.project_id, ident),
            ).fetchone()
            if row is None:
                return None
            record = decoder(row)
            if kind == "entity":
                return {"id": ident, "type": kind, "kind": record["kind"], "label": record["name"], "status": record["status"]}
            return {"id": ident, "type": kind, "label": record["title"], "status": record["status"]}

        def adjacent(
            connection: sqlite3.Connection, kind: str, ident: str, limit: int
        ) -> tuple[list[dict[str, Any]], bool]:
            if kind == "thread":
                row = connection.execute(
                    "SELECT * FROM threads WHERE project_id = ? AND id = ?", (self.project_id, ident)
                ).fetchone()
                if row is None:
                    return [], False
                thread = self._thread(row)
                related = [
                    ("entity", member, "人物") for member in thread["entity_ids"]
                ] + [("chapter", member, "章节") for member in thread["chapter_ids"]]
                edges = [
                    {
                        "id": f"{ident}:{member}", "family": "thread", "source": ident,
                        "target": member, "source_type": "thread", "target_type": target_type,
                        "type": "thread", "label": label, "status": thread["status"],
                    }
                    for target_type, member, label in related[: limit + 1]
                ]
                return edges[:limit], len(related) > limit

            params: list[Any] = [self.project_id]
            if kind == "entity":
                params = [
                    self.project_id, ident, ident, clean_relationship_type, clean_relationship_type,
                    self.project_id, ident, ident,
                    ident, ident, self.project_id, f'%"{ident}"%', limit + 1,
                ]
                sql = """
                    SELECT * FROM (
                      SELECT id, 'relationship' AS family, source_entity_id AS source,
                        target_entity_id AS target, 'entity' AS source_type, 'entity' AS target_type,
                        relation_type AS type, relation_type AS label, status
                      FROM relationships WHERE project_id = ? AND (source_entity_id = ? OR target_entity_id = ?)
                        AND (? IS NULL OR relation_type = ?)
                      UNION ALL
                      SELECT id, 'fact' AS family, subject_entity_id AS source, object_entity_id AS target,
                        'entity' AS source_type, 'entity' AS target_type, 'fact' AS type, predicate AS label, status
                      FROM facts WHERE project_id = ? AND object_entity_id IS NOT NULL
                        AND (subject_entity_id = ? OR object_entity_id = ?)
                      UNION ALL
                      SELECT id || ':' || ? AS id, 'thread' AS family, id AS source, ? AS target,
                        'thread' AS source_type, 'entity' AS target_type, 'thread' AS type, '人物' AS label, status
                      FROM threads WHERE project_id = ? AND entity_ids_json LIKE ?
                    ) ORDER BY id LIMIT ?
                """
            else:
                params = [ident, ident, self.project_id, f'%"{ident}"%', limit + 1]
                sql = """
                    SELECT * FROM (
                      SELECT id || ':' || ? AS id, 'thread' AS family, id AS source, ? AS target,
                        'thread' AS source_type, 'chapter' AS target_type, 'thread' AS type, '章节' AS label, status
                      FROM threads WHERE project_id = ? AND chapter_ids_json LIKE ?
                    ) ORDER BY id LIMIT ?
                """
            rows = [dict(row) for row in connection.execute(sql, params).fetchall()]
            overflow = len(rows) > limit
            return rows[:limit], overflow

        # The scan is bounded even for a large hub. A second ring is only queried for nodes
        # discovered in the first ring, and no response can contain more than the public caps.
        scan_limit = min(max(edge_limit * 2 + 20, node_limit + 1), 420)
        candidates: dict[str, tuple[dict[str, Any], str, int]] = {}
        nodes_by_key: dict[tuple[str, str], tuple[dict[str, Any], int]] = {}
        scan_truncated = False
        with self._connect() as connection:
            focus_node = load_node(connection, clean_type, clean_id)
            if focus_node is None:
                raise StoryStateError("story graph focus not found in this project")
            nodes_by_key[(clean_type, clean_id)] = (focus_node, 0)
            for position_id in (clean_at, clean_reader):
                if position_id and self._position(connection, position_id) is None:
                    raise StoryStateError(f"story graph position not found in this project: {position_id}")
            if clean_viewer and connection.execute(
                "SELECT 1 FROM entities WHERE project_id = ? AND id = ?", (self.project_id, clean_viewer)
            ).fetchone() is None:
                raise StoryStateError("story graph viewer not found in this project")

            frontier = [(clean_type, clean_id, 0)]
            for level in range(depth):
                next_frontier: list[tuple[str, str, int]] = []
                for current_type, current_id, current_level in frontier:
                    remaining = scan_limit - len(candidates)
                    if remaining <= 0:
                        scan_truncated = True
                        break
                    rows, overflow = adjacent(connection, current_type, current_id, remaining)
                    scan_truncated = scan_truncated or overflow
                    for edge in rows:
                        edge_id = str(edge["id"])
                        if edge_id in candidates:
                            continue
                        if len(candidates) >= scan_limit:
                            scan_truncated = True
                            break
                        family = str(edge["family"])
                        edge["level"] = current_level + 1
                        candidates[edge_id] = (edge, family, current_level + 1)
                        for endpoint_kind, endpoint_id in (
                            (str(edge["source_type"]), str(edge["source"])),
                            (str(edge["target_type"]), str(edge["target"])),
                        ):
                            key = (endpoint_kind, endpoint_id)
                            if key in nodes_by_key:
                                continue
                            node = load_node(connection, endpoint_kind, endpoint_id)
                            if node is None:
                                continue
                            nodes_by_key[key] = (node, current_level + 1)
                            if level + 1 < depth:
                                next_frontier.append((endpoint_kind, endpoint_id, current_level + 1))
                    if len(candidates) >= scan_limit:
                        scan_truncated = True
                        break
                frontier = next_frontier
                if not frontier or (scan_truncated and len(candidates) >= scan_limit):
                    break

        if clean_at:
            for edge, family, _ in candidates.values():
                if family != "relationship":
                    continue
                phase = self.relationship_episode_at(str(edge["id"]), at_position_id=clean_at)
                edge["current_status"] = edge["status"]
                edge["status"] = phase["status"]
                edge["phase"] = {
                    "status": phase["status"],
                    "occurrence": phase.get("occurrence"),
                    "reason": phase.get("reason", ""),
                }

        scope_by_record: dict[tuple[str, str], dict[str, Any]] = {}
        excluded_records: set[tuple[str, str]] = set()
        if clean_viewer:
            records = [(kind, ident) for kind, ident in nodes_by_key]
            records.extend(
                (family, edge_id)
                for edge_id, (_edge, family, _level) in candidates.items()
                if family in {"relationship", "fact"}
            )
            judged = self.filter_records_for_scope(
                records,
                viewer_entity_id=clean_viewer,
                at_position_id=clean_at,
                reader_position_id=clean_reader,
            )
            scope_by_record = {
                (str(row["record_type"]), str(row["record_id"])): row
                for row in judged["allowed"]
            }
            excluded_records = {
                (str(row["record_type"]), str(row["record_id"]))
                for row in judged["excluded"]
            }

        focus_key = (clean_type, clean_id)
        if clean_viewer and focus_key not in scope_by_record:
            return {
                "project_id": self.project_id,
                "nodes": [],
                "edges": [],
                "scope": {
                    "purpose": "pov_generation",
                    "viewer_entity_id": clean_viewer,
                    "at_position_id": clean_at,
                    "reader_position_id": clean_reader,
                    "filtered": True,
                    "limited": True,
                },
                "page": {
                    "depth": depth,
                    "node_limit": node_limit,
                    "edge_limit": edge_limit,
                    "truncated": False,
                    "can_continue": False,
                    "continuation": None,
                },
            }

        visible_nodes: list[tuple[dict[str, Any], int, tuple[str, str]]] = []
        for key, (node, level) in nodes_by_key.items():
            verdict = scope_by_record.get(key) if clean_viewer else None
            if clean_viewer and verdict is None:
                continue
            if verdict is not None:
                node = {**node, "scope": verdict}
            node = {**node, "level": level}
            visible_nodes.append((node, level, key))
        visible_nodes.sort(key=lambda item: (item[1], item[0]["type"], item[0]["id"]))

        visible_edges: list[tuple[dict[str, Any], int]] = []
        for edge_id, (edge, family, level) in candidates.items():
            source_key = (str(edge["source_type"]), str(edge["source"]))
            target_key = (str(edge["target_type"]), str(edge["target"]))
            if source_key not in nodes_by_key or target_key not in nodes_by_key:
                continue
            if clean_viewer and (source_key not in scope_by_record or target_key not in scope_by_record):
                continue
            if clean_viewer and family in {"relationship", "fact"}:
                verdict = scope_by_record.get((family, edge_id))
                if verdict is None:
                    continue
                edge = {**edge, "scope": verdict}
            visible_edges.append((edge, level))
        visible_edges.sort(key=lambda item: (item[1], item[0]["id"]))
        edge_truncated = len(visible_edges) > edge_limit
        selected_edges = [edge for edge, _level in visible_edges[:edge_limit]]
        connected_keys = {focus_key}
        for edge in selected_edges:
            connected_keys.add((str(edge["source_type"]), str(edge["source"])))
            connected_keys.add((str(edge["target_type"]), str(edge["target"])))
        connected_nodes = [item for item in visible_nodes if item[2] in connected_keys]
        node_truncated = len(connected_nodes) > node_limit
        selected_node_rows = connected_nodes[:node_limit]
        selected_node_keys = {item[2] for item in selected_node_rows}
        selected_edges = [
            edge for edge in selected_edges
            if (str(edge["source_type"]), str(edge["source"])) in selected_node_keys
            and (str(edge["target_type"]), str(edge["target"])) in selected_node_keys
        ]
        truncated = node_truncated or edge_truncated or (scan_truncated and not clean_viewer)
        can_continue = truncated or (depth == 1 and bool(selected_node_rows))
        continuation = "focus-visible-node" if truncated else "increase-depth" if depth == 1 and can_continue else None

        return {
            "project_id": self.project_id,
            "nodes": [node for node, _level, _key in selected_node_rows],
            "edges": selected_edges,
            "scope": {
                "purpose": "pov_generation" if clean_viewer else "author_view",
                "viewer_entity_id": clean_viewer,
                "at_position_id": clean_at,
                "reader_position_id": clean_reader,
                "filtered": bool(clean_viewer),
                "limited": bool(excluded_records),
            },
            "page": {
                "depth": depth,
                "node_limit": node_limit,
                "edge_limit": edge_limit,
                "truncated": truncated,
                "can_continue": can_continue,
                "continuation": continuation,
            },
        }

    def story_graph_for_scope(
        self,
        *,
        viewer_entity_id: str | None = None,
        at_position_id: str | None = None,
        reader_position_id: str | None = None,
        node_limit: int | None = None,
        edge_limit: int | None = None,
    ) -> dict[str, Any]:
        """Build the scoped graph from one stable database snapshot."""
        with self.transaction():
            return self._story_graph_for_scope_snapshot(
                viewer_entity_id=viewer_entity_id,
                at_position_id=at_position_id,
                reader_position_id=reader_position_id,
                node_limit=node_limit,
                edge_limit=edge_limit,
            )

    def _story_graph_for_scope_snapshot(
        self,
        *,
        viewer_entity_id: str | None = None,
        at_position_id: str | None = None,
        reader_position_id: str | None = None,
        node_limit: int | None = None,
        edge_limit: int | None = None,
    ) -> dict[str, Any]:
        """Build a graph DTO with every record judged by the shared scope function.

        Kept graph rows carry their full scope verdict (time, evidence and epistemic
        state). Excluded rows carry only the same safe identity/reason stub used by
        ``filter_records_for_scope``; their labels and endpoints never leave here.
        Structural thread edges are retained only when both endpoint nodes survived.
        """
        graph = self.story_graph()
        nodes = graph["nodes"]
        edges = graph["edges"]
        judgeable: list[tuple[str, str]] = [
            (str(row.get("type") or ""), str(row.get("id") or ""))
            for row in nodes
            if row.get("type") in {"entity", "chapter", "thread"} and row.get("id")
        ]
        edge_types: dict[str, str] = {}
        structural: list[dict[str, Any]] = []
        for row in edges:
            ident = str(row.get("id") or "")
            if not ident or ":" in ident:
                structural.append(row)
                continue
            record_type = "fact" if str(row.get("type") or "") == "fact" else "relationship"
            edge_types[ident] = record_type
            judgeable.append((record_type, ident))

        judged = self.filter_records_for_scope(
            judgeable,
            viewer_entity_id=viewer_entity_id,
            at_position_id=at_position_id,
            reader_position_id=reader_position_id,
        )
        allowed = {
            (str(item["record_type"]), str(item["record_id"])): item
            for item in judged["allowed"]
        }
        excluded = {
            (str(item["record_type"]), str(item["record_id"])): item
            for item in judged["excluded"]
        }
        withheld_nodes: list[dict[str, Any]] = []
        visible_nodes: list[dict[str, Any]] = []
        for row in nodes:
            record_type = str(row.get("type") or "")
            record_id = str(row.get("id") or "")
            verdict = allowed.get((record_type, record_id))
            if verdict is not None:
                visible_nodes.append({**row, "scope": verdict})
                continue
            verdict = excluded.get((record_type, record_id))
            if verdict is not None:
                withheld_nodes.append({**verdict, "graph_kind": "node"})

        if node_limit is not None:
            visible_nodes = visible_nodes[:node_limit]
            withheld_nodes = withheld_nodes[:node_limit]
        visible_node_ids = {str(row["id"]) for row in visible_nodes}

        withheld_edges: list[dict[str, Any]] = []
        visible_edges: list[dict[str, Any]] = []
        for row in edges:
            record_id = str(row.get("id") or "")
            if not record_id or ":" in record_id:
                continue
            record_type = edge_types.get(record_id, "relationship")
            verdict = allowed.get((record_type, record_id))
            if verdict is not None:
                visible_edges.append({**row, "scope": verdict})
                continue
            verdict = excluded.get((record_type, record_id))
            if verdict is not None:
                withheld_edges.append({**verdict, "graph_kind": "edge"})

        visible_edges.extend(
            row
            for row in structural
            if str(row.get("source") or "") in visible_node_ids
            and str(row.get("target") or "") in visible_node_ids
        )
        visible_edges = [
            row for row in visible_edges
            if str(row.get("source") or "") in visible_node_ids
            and str(row.get("target") or "") in visible_node_ids
        ]
        if edge_limit is not None:
            visible_edges = visible_edges[:edge_limit]
            withheld_edges = withheld_edges[:edge_limit]
        withheld = [*withheld_nodes, *withheld_edges]
        clean_viewer = str(viewer_entity_id or "").strip() or None
        return {
            "project_id": self.project_id,
            "nodes": visible_nodes,
            "edges": visible_edges,
            "scope": {
                "purpose": "pov_generation" if clean_viewer else "author_view",
                "viewer_entity_id": clean_viewer,
                "at_position_id": str(at_position_id or "").strip() or None,
                "reader_position_id": str(reader_position_id or "").strip() or None,
            },
            "withheld": withheld,
        }

    def search_story(self, query: str, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        """四张表按各自的顺序拼成一列命中。

        `offset` 是给"先判范围再截断"那条链往下走的：命中列是**确定顺序**（实体、章节、事实、伏线，
        各按各表的排序键），同一趟里翻页不重不漏。视角档被挡下的那条不许占掉可给那条的名额。
        """
        needle = str(query or "").strip().casefold()
        if not needle:
            return []
        if not isinstance(limit, int) or not 1 <= limit <= 200:
            raise StoryStateError("limit must be between 1 and 200")
        if not isinstance(offset, int) or offset < 0:
            raise StoryStateError("offset must be a non-negative integer")
        results: list[dict[str, Any]] = []
        for entity in self.list_entities(status=None):
            haystack = " ".join([entity["name"], entity["summary"], *entity["aliases"]]).casefold()
            if needle in haystack:
                results.append({
                    "id": entity["id"], "type": "entity", "kind": entity["kind"],
                    "label": entity["name"], "summary": entity["summary"],
                })
        for chapter in self.list_chapters():
            if needle in " ".join([chapter["title"], chapter["note_path"]]).casefold():
                results.append({
                    "id": chapter["id"], "type": "chapter", "label": chapter["title"],
                    "note_path": chapter["note_path"],
                })
        for fact in self.list_facts():
            haystack = " ".join([fact["predicate"], fact["object_value"] or "", fact["notes"]]).casefold()
            if needle in haystack:
                results.append({
                    "id": fact["id"], "type": "fact", "label": fact["predicate"],
                    "subject_entity_id": fact["subject_entity_id"],
                    "object_entity_id": fact["object_entity_id"],
                })
        for thread in self.list_threads():
            if needle in " ".join([thread["title"], thread["summary"]]).casefold():
                results.append({
                    "id": thread["id"], "type": "thread", "label": thread["title"],
                    "summary": thread["summary"],
                })
        return results[offset : offset + limit]

    @staticmethod
    def _new_id(prefix: str) -> str:
        return f"{prefix}_{uuid.uuid4().hex}"

    @staticmethod
    def _entity(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["aliases"] = _json_value(item.pop("aliases_json"), [])
        item["metadata"] = _json_value(item.pop("metadata_json"), {})
        return item

    @staticmethod
    def _relationship(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["evidence"] = _json_value(item.pop("evidence_json"), [])
        item["metadata"] = _json_value(item.pop("metadata_json"), {})
        return item

    @staticmethod
    def _proposal(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["payload"] = _json_value(item.pop("payload_json"), {})
        for raw, public in (
            ("before_json", "before"),
            ("after_json", "after"),
            ("affected_json", "affected"),
            ("conflicts_json", "conflicts"),
            ("risks_json", "risks"),
        ):
            if raw in item:
                item[public] = _json_value(item.pop(raw), [] if public in {"conflicts", "risks"} else {})
        return item

    def create_entity(
        self,
        *,
        kind: str,
        name: str,
        summary: str = "",
        aliases: Iterable[str] | None = None,
        status: str = "active",
        metadata: Mapping[str, Any] | None = None,
        source_stamp: str | None = None,
    ) -> dict[str, Any]:
        kind = self._required_text(kind, "kind").lower()
        if kind not in ENTITY_KINDS:
            raise StoryStateError(f"unsupported entity kind: {kind}")
        name = self._required_text(name, "name")
        if len(name) > STORY_ENTITY_NAME_MAX_CHARS:
            raise StoryStateError(f"entity name must be at most {STORY_ENTITY_NAME_MAX_CHARS} characters")
        normalized_summary = str(summary or "").strip()
        if len(normalized_summary) > STORY_ENTITY_SUMMARY_MAX_CHARS:
            raise StoryStateError(
                f"entity summary must be at most {STORY_ENTITY_SUMMARY_MAX_CHARS} characters"
            )
        if status not in ENTITY_STATUSES:
            raise StoryStateError(f"unsupported entity status: {status}")
        normalized_aliases = [str(alias).strip() for alias in (aliases or []) if str(alias).strip()]
        entity_id = self._new_id("ent")
        now = _now()
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO entities
                    (id, project_id, kind, name, summary, aliases_json, status,
                     metadata_json, revision_id, source_stamp, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entity_id,
                        self.project_id,
                        kind,
                        name,
                        normalized_summary,
                        json.dumps(normalized_aliases, ensure_ascii=False),
                        status,
                        json.dumps(dict(metadata or {}), ensure_ascii=False),
                        self._new_id("rev"),
                        source_stamp,
                        now,
                        now,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM entities WHERE id = ?", (entity_id,)
                ).fetchone()
        except sqlite3.IntegrityError as exc:
            raise StoryStateError(f"entity already exists: {kind}/{name}") from exc
        return self._entity(row)

    def get_entity(self, entity_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM entities WHERE id = ? AND project_id = ?",
                (entity_id, self.project_id),
            ).fetchone()
        return self._entity(row) if row else None

    def list_entities(
        self,
        *,
        kind: str | None = None,
        query: str | None = None,
        status: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """按 `lower(name), id` 取人物。

        `offset` 是给"先判范围再截断"那条链用的（`agent_tools._scope_window`）：视角档里被挡下的行
        不占名额，所以要能继续往下走，而不是只把前 N 条拿去过闸。排序键稳定，翻页不会重也不会漏。
        """
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if kind:
            clauses.append("kind = ?")
            params.append(kind.lower())
        if status:
            if status not in ENTITY_STATUSES:
                raise StoryStateError(f"unsupported entity status: {status}")
            clauses.append("status = ?")
            params.append(status)
        if query and query.strip():
            if len(query) > STORY_QUERY_MAX_CHARS:
                raise StoryStateError(f"query must be at most {STORY_QUERY_MAX_CHARS} characters")
            clauses.append("(name LIKE ? OR summary LIKE ? OR aliases_json LIKE ?)")
            pattern = f"%{query.strip()}%"
            params.extend([pattern, pattern, pattern])
        if limit is not None and (not isinstance(limit, int) or not 1 <= limit <= 200):
            raise StoryStateError("limit must be between 1 and 200")
        if not isinstance(offset, int) or offset < 0:
            raise StoryStateError("offset must be a non-negative integer")
        window = ""
        if limit is not None:
            window = f" LIMIT {limit}" + (f" OFFSET {offset}" if offset else "")
        elif offset:
            # SQLite 要 OFFSET 就必须同时给 LIMIT：-1 就是"不限"，只往后挪那一格
            window = f" LIMIT -1 OFFSET {offset}"
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM entities WHERE {' AND '.join(clauses)} ORDER BY lower(name), id{window}",
                params,
            ).fetchall()
        return [self._entity(row) for row in rows]

    def list_entity_options(
        self,
        *,
        query: str | None = None,
        kind: str | None = None,
        status: str | None = "active",
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Return the stable-ID option shape shared by all association fields."""
        entities = self.list_entities(kind=kind, query=query, status=status, limit=limit, offset=offset)
        needle = (query or "").strip().lower()
        options = []
        for entity in entities:
            if needle and needle in entity["name"].lower():
                matched_by = "label"
            elif needle and any(needle in alias.lower() for alias in entity["aliases"]):
                matched_by = "alias"
            else:
                matched_by = "definition"
            options.append(
                {
                    "id": entity["id"],
                    "project_id": entity["project_id"],
                    "kind": entity["kind"],
                    "label": entity["name"],
                    "aliases": entity["aliases"],
                    "definition": entity["summary"],
                    "status": entity["status"],
                    "matched_by": matched_by,
                }
            )
        return options

    def update_entity(
        self,
        entity_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        if "revision_id" in changes:
            raise StoryRevisionError(
                "revision_id_is_server_managed", "revision_id is assigned by the server"
            )
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        if not changes:
            raise StoryRevisionError("empty_patch", "PATCH must contain at least one change")
        allowed = {"kind", "name", "summary", "aliases", "status", "metadata", "source_stamp"}
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported entity fields: {', '.join(sorted(unknown))}")
        current = self.get_entity(entity_id)
        if current is None:
            raise StoryStateError("entity not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the entity version is stale", status=409
            )
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: entity changed before it was saved", status=409
            )
        values: dict[str, Any] = {}
        for field, value in changes.items():
            if field == "kind":
                value = self._required_text(value, field).lower()
                if value not in ENTITY_KINDS:
                    raise StoryStateError(f"unsupported entity kind: {value}")
                values[field] = value
            elif field == "name":
                name = self._required_text(value, field)
                if len(name) > STORY_ENTITY_NAME_MAX_CHARS:
                    raise StoryStateError(f"entity name must be at most {STORY_ENTITY_NAME_MAX_CHARS} characters")
                values[field] = name
            elif field in {"summary", "status"}:
                if field == "status" and value not in ENTITY_STATUSES:
                    raise StoryStateError(f"unsupported entity status: {value}")
                normalized = str(value or "").strip()
                if field == "summary" and len(normalized) > STORY_ENTITY_SUMMARY_MAX_CHARS:
                    raise StoryStateError(
                        f"entity summary must be at most {STORY_ENTITY_SUMMARY_MAX_CHARS} characters"
                    )
                values[field] = normalized
            elif field == "aliases":
                values["aliases_json"] = json.dumps(
                    [str(alias).strip() for alias in (value or []) if str(alias).strip()],
                    ensure_ascii=False,
                )
            elif field == "metadata":
                values["metadata_json"] = json.dumps(dict(value or {}), ensure_ascii=False)
            elif field == "source_stamp":
                values["source_stamp"] = value
        if not values:
            raise StoryRevisionError("empty_patch", "PATCH must contain at least one supported change")
        values["revision_id"] = self._new_id("rev")
        values["updated_at"] = _now()
        assignments = ", ".join(f"{key} = ?" for key in values)
        try:
            with self._connect() as connection:
                cursor = connection.execute(
                    f"UPDATE entities SET {assignments} WHERE id = ? AND project_id = ?"
                    " AND revision_id = ? AND (? IS NULL OR updated_at = ?)",
                    (*values.values(), entity_id, self.project_id, expected_revision_id, expected_updated_at, expected_updated_at),
                )
                if cursor.rowcount != 1:
                    raise StoryRevisionError(
                        "revision_conflict", "revision conflict: entity changed before it was saved", status=409
                    )
        except sqlite3.IntegrityError as exc:
            raise StoryStateError("entity update would create a duplicate") from exc
        return self.get_entity(entity_id)  # type: ignore[return-value]

    def delete_entity(
        self,
        entity_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
    ) -> dict[str, Any]:
        """Delete one entity after a required opaque revision compare-and-swap."""
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        current = self.get_entity(entity_id)
        if current is None:
            raise StoryStateError("entity not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError("revision_conflict", "revision conflict: the entity version is stale", status=409)
        with self._connect() as connection:
            cursor = connection.execute(
                """
                DELETE FROM entities
                WHERE id = ? AND project_id = ?
                  AND revision_id = ?
                  AND (? IS NULL OR updated_at = ?)
                """,
                (entity_id, self.project_id, expected_revision_id, expected_updated_at, expected_updated_at),
            )
        if cursor.rowcount != 1:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: entity changed before it was deleted", status=409
            )
        return current

    def get_relationship(self, relationship_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM relationships WHERE id = ? AND project_id = ?",
                (relationship_id, self.project_id),
            ).fetchone()
        return self._relationship(row) if row else None

    def _validate_relationship_values(
        self,
        *,
        source_entity_id: str,
        target_entity_id: str,
        relation_type: str,
        direction: str | None,
        evidence: Iterable[Mapping[str, Any]] | None,
        status: str,
        valid_from: str | None,
        valid_to: str | None,
        visibility: str,
        source: str,
        confidence: str,
        revision_id: str | None = None,
        notes: str,
        source_stamp: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> tuple[str, str, list[dict[str, Any]], str, str | None, str | None, str, str, str, str, str]:
        source_entity_id = self._validate_entity_reference(
            self._required_text(source_entity_id, "source_entity_id"),
            "source_entity_id",
        )
        target_entity_id = self._validate_entity_reference(
            self._required_text(target_entity_id, "target_entity_id"),
            "target_entity_id",
        )
        relation_type = canonical_relation_type(relation_type)
        relation_spec = RELATION_TYPES[relation_type]
        direction = direction or relation_spec["direction"]
        if direction not in {"directed", "symmetric"}:
            raise StoryStateError(f"unsupported relationship direction: {direction}")
        if direction != relation_spec["direction"]:
            raise StoryStateError(
                f"relation type {relation_type} requires {relation_spec['direction']} direction"
            )
        if status not in RELATION_STATUSES:
            raise StoryStateError(f"unsupported relationship status: {status}")
        if visibility not in RELATION_VISIBILITIES:
            raise StoryStateError(f"unsupported relationship visibility: {visibility}")
        if source not in RELATION_SOURCES:
            raise StoryStateError(f"unsupported relationship source: {source}")
        if confidence not in RELATION_CONFIDENCES:
            raise StoryStateError(f"unsupported relationship confidence: {confidence}")
        for field, value in (("valid_from", valid_from), ("valid_to", valid_to)):
            if value is not None:
                try:
                    datetime.fromisoformat(value)
                except (TypeError, ValueError) as exc:
                    raise StoryStateError(f"{field} must be an ISO date/time") from exc
        if valid_from and valid_to and datetime.fromisoformat(valid_from) > datetime.fromisoformat(valid_to):
            raise StoryStateError("valid_from cannot be after valid_to")
        if source_entity_id == target_entity_id:
            raise StoryStateError("relationship endpoints must be different")
        evidence_list = self._normalize_evidence(evidence)
        revision_id = self._required_text(revision_id or "validation", "revision_id")
        notes = str(notes).strip()
        with self._connect() as connection:
            endpoint_rows = connection.execute(
                """
                SELECT id, kind FROM entities
                WHERE project_id = ? AND id IN (?, ?)
                """,
                (self.project_id, source_entity_id, target_entity_id),
            ).fetchall()
        if len(endpoint_rows) != 2:
            raise StoryStateError("relationship endpoints must belong to this project")
        endpoint_kinds = {row["id"]: row["kind"] for row in endpoint_rows}
        source_kinds = relation_spec.get("source_kinds")
        target_kinds = relation_spec.get("target_kinds")
        if source_kinds and (
            endpoint_kinds[source_entity_id] not in source_kinds
            or endpoint_kinds[target_entity_id] not in target_kinds
        ):
            raise StoryStateError(
                f"relationship {relation_type} has incompatible endpoint kinds: "
                f"{endpoint_kinds[source_entity_id]} -> {endpoint_kinds[target_entity_id]}"
            )
        return (
            relation_type,
            direction,
            evidence_list,
            status,
            valid_from,
            valid_to,
            visibility,
            source,
            confidence,
            revision_id,
            notes,
        )

    def validate_relationship_input(self, **values: Any) -> None:
        """Validate a relationship payload without opening a write transaction."""
        self._validate_relationship_values(**values)

    def create_relationship(
        self,
        *,
        source_entity_id: str,
        target_entity_id: str,
        relation_type: str,
        direction: str | None = None,
        evidence: Iterable[Mapping[str, Any]] | None = None,
        status: str = "active",
        valid_from: str | None = None,
        valid_to: str | None = None,
        visibility: str = "public",
        source: str = "author",
        confidence: str = "confirmed",
        revision_id: str | None = None,
        source_stamp: str | None = None,
        notes: str = "",
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if revision_id is not None:
            raise StoryRevisionError(
                "revision_id_is_server_managed", "revision_id is assigned by the server"
            )
        revision_id = self._new_id("rev")
        (
            relation_type,
            direction,
            evidence_list,
            status,
            valid_from,
            valid_to,
            visibility,
            source,
            confidence,
            revision_id,
            notes,
        ) = self._validate_relationship_values(
            source_entity_id=source_entity_id,
            target_entity_id=target_entity_id,
            relation_type=relation_type,
            direction=direction,
            evidence=evidence,
            status=status,
            valid_from=valid_from,
            valid_to=valid_to,
            visibility=visibility,
            source=source,
            confidence=confidence,
            revision_id=revision_id,
            notes=notes,
        )
        with self._connect() as connection:
            relationship_id = self._new_id("rel")
            now = _now()
            try:
                connection.execute(
                    """
                    INSERT INTO relationships
                    (id, project_id, source_entity_id, target_entity_id, relation_type,
                     direction, status, evidence_json, valid_from, valid_to, visibility,
                     source, confidence, revision_id, source_stamp, notes, metadata_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        relationship_id,
                        self.project_id,
                        source_entity_id,
                        target_entity_id,
                        relation_type,
                        direction,
                        status,
                        json.dumps(evidence_list, ensure_ascii=False),
                        valid_from,
                        valid_to,
                        visibility,
                        source,
                        confidence,
                        revision_id,
                        source_stamp,
                        str(notes).strip(),
                        json.dumps(dict(metadata or {}), ensure_ascii=False),
                        now,
                        now,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM relationships WHERE id = ?", (relationship_id,)
                ).fetchone()
                # 新建的关系同样带一段无时点的基线阶段：有阶段可问不等于作者必须写阶段。
                self._insert_legacy_relationship_episode(connection, relationship_id, status)
            except sqlite3.IntegrityError as exc:
                raise StoryStateError("relationship already exists") from exc
        return self._relationship(row)

    def update_relationship(
        self,
        relationship_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        """Update one relationship with a required opaque revision compare-and-swap."""

        if "revision_id" in changes:
            raise StoryRevisionError(
                "revision_id_is_server_managed", "revision_id is assigned by the server"
            )
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        if not changes:
            raise StoryRevisionError("empty_patch", "PATCH must contain at least one change")

        allowed = {
            "source_entity_id",
            "target_entity_id",
            "relation_type",
            "direction",
            "evidence",
            "status",
            "valid_from",
            "valid_to",
            "visibility",
            "source",
            "confidence",
            "source_stamp",
            "notes",
            "metadata",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported relationship fields: {', '.join(sorted(unknown))}")
        current = self.get_relationship(relationship_id)
        if current is None:
            raise StoryStateError("relationship not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the relationship version is stale", status=409
            )
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryStateError(
                f"revision conflict: expected {expected_updated_at}, current {current['updated_at']}"
            )
        merged = {
            "source_entity_id": current["source_entity_id"],
            "target_entity_id": current["target_entity_id"],
            "relation_type": current["relation_type"],
            "direction": current["direction"],
            "evidence": current["evidence"],
            "status": current["status"],
            "valid_from": current["valid_from"],
            "valid_to": current["valid_to"],
            "visibility": current["visibility"],
            "source": current["source"],
            "confidence": current["confidence"],
            "revision_id": current["revision_id"],
            "source_stamp": current["source_stamp"],
            "notes": current["notes"],
            "metadata": current["metadata"],
        }
        merged.update(changes)
        (
            relation_type,
            direction,
            evidence_list,
            status,
            valid_from,
            valid_to,
            visibility,
            source,
            confidence,
            revision_id,
            notes,
        ) = self._validate_relationship_values(**merged)
        revision_id = self._new_id("rev")
        with self._connect() as connection:
            try:
                cursor = connection.execute(
                    """
                    UPDATE relationships SET
                        source_entity_id = ?, target_entity_id = ?, relation_type = ?,
                        direction = ?, status = ?, evidence_json = ?, valid_from = ?,
                        valid_to = ?, visibility = ?, source = ?, confidence = ?,
                        revision_id = ?, source_stamp = ?, notes = ?, metadata_json = ?, updated_at = ?
                    WHERE id = ? AND project_id = ?
                      AND revision_id = ?
                      AND (? IS NULL OR updated_at = ?)
                    """,
                    (
                        merged["source_entity_id"],
                        merged["target_entity_id"],
                        relation_type,
                        direction,
                        status,
                        json.dumps(evidence_list, ensure_ascii=False),
                        valid_from,
                        valid_to,
                        visibility,
                        source,
                        confidence,
                        revision_id,
                        merged["source_stamp"],
                        notes,
                        json.dumps(dict(merged.get("metadata") or {}), ensure_ascii=False),
                        _now(),
                        relationship_id,
                        self.project_id,
                        expected_revision_id,
                        expected_updated_at,
                        expected_updated_at,
                    ),
                )
                if cursor.rowcount != 1:
                    raise StoryRevisionError(
                        "revision_conflict", "revision conflict: relationship changed before it was saved", status=409
                    )
            except sqlite3.IntegrityError as exc:
                raise StoryStateError("relationship update would create a duplicate") from exc
        return self.get_relationship(relationship_id)  # type: ignore[return-value]

    def delete_relationship(
        self,
        relationship_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
    ) -> dict[str, Any]:
        """Delete one relationship after a required opaque revision compare-and-swap."""
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        current = self.get_relationship(relationship_id)
        if current is None:
            raise StoryStateError("relationship not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError("revision_conflict", "revision conflict: the relationship version is stale", status=409)
        with self._connect() as connection:
            cursor = connection.execute(
                """
                DELETE FROM relationships
                WHERE id = ? AND project_id = ?
                  AND revision_id = ?
                  AND (? IS NULL OR updated_at = ?)
                """,
                (
                    relationship_id,
                    self.project_id,
                    expected_revision_id,
                    expected_updated_at,
                    expected_updated_at,
                ),
            )
        if cursor.rowcount != 1:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: relationship changed before it was deleted", status=409
            )
        return current

    def list_relationships(
        self,
        *,
        entity_id: str | None = None,
        source_entity_id: str | None = None,
        target_entity_id: str | None = None,
        relation_type: str | None = None,
        status: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if entity_id:
            clauses.append("(source_entity_id = ? OR target_entity_id = ?)")
            params.extend([entity_id, entity_id])
        if source_entity_id:
            clauses.append("source_entity_id = ?")
            params.append(source_entity_id)
        if target_entity_id:
            clauses.append("target_entity_id = ?")
            params.append(target_entity_id)
        if relation_type:
            clauses.append("relation_type = ?")
            params.append(canonical_relation_type(relation_type))
        if status:
            if status not in RELATION_STATUSES:
                raise StoryStateError(f"unsupported relationship status: {status}")
            clauses.append("status = ?")
            params.append(status)
        window, window_params = _pagination_window(limit, offset)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM relationships WHERE {' AND '.join(clauses)} ORDER BY created_at, id{window}",
                (*params, *window_params),
            ).fetchall()
        return [self._relationship(row) for row in rows]

    # ---------------------------------------------------------------------------
    # K03 §4.2：故事位置（显式顺序）与关系阶段（episode）
    # ---------------------------------------------------------------------------

    def _position_row(self, row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "label": row["label"],
            "chapter_id": row["chapter_id"],
            "ordinal": None if row["ordinal"] is None else float(row["ordinal"]),
            "calendar_label": row["calendar_label"],
            "revision_id": row["revision_id"],
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _episode_row(self, row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "relationship_id": row["relationship_id"],
            "start_position_id": row["start_position_id"],
            "end_position_id": row["end_position_id"],
            "status": row["status"],
            "occurrence": row["occurrence"],
            "origin": row["origin"],
            "overlap_accepted": bool(row["overlap_accepted"]),
            "notes": row["notes"],
            "evidence": json.loads(row["evidence_json"] or "[]"),
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "revision_id": row["revision_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _position(self, connection: sqlite3.Connection, position_id: str) -> dict[str, Any] | None:
        row = connection.execute(
            "SELECT * FROM story_positions WHERE id = ? AND project_id = ?",
            (position_id, self.project_id),
        ).fetchone()
        return self._position_row(row) if row is not None else None

    def _episode(self, connection: sqlite3.Connection, episode_id: str) -> dict[str, Any] | None:
        row = connection.execute(
            "SELECT * FROM relationship_episodes WHERE id = ? AND project_id = ?",
            (episode_id, self.project_id),
        ).fetchone()
        return self._episode_row(row) if row is not None else None

    def _episode_rows(
        self,
        connection: sqlite3.Connection,
        relationship_id: str,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        window, window_params = _pagination_window(limit, offset)
        rows = connection.execute(
            "SELECT * FROM relationship_episodes WHERE project_id = ? AND relationship_id = ?"
            " ORDER BY created_at, id" + window,
            (self.project_id, relationship_id, *window_params),
        ).fetchall()
        return [self._episode_row(row) for row in rows]

    def _ordinals(self, connection: sqlite3.Connection, position_ids: Iterable[str]) -> dict[str, float]:
        """没排序号的位置**不出现**在结果里：未知不是 0。"""
        clean = sorted({str(item) for item in position_ids if item})
        if not clean:
            return {}
        rows = connection.execute(
            "SELECT id, ordinal FROM story_positions WHERE project_id = ? AND id IN ({})".format(
                ",".join("?" for _ in clean)
            ),
            (self.project_id, *clean),
        ).fetchall()
        return {row["id"]: float(row["ordinal"]) for row in rows if row["ordinal"] is not None}

    @staticmethod
    def _interval(
        start_position_id: Any,
        end_position_id: Any,
        ordinals: Mapping[str, float],
    ) -> tuple[float, float | None] | None:
        """Compatibility facade for the pure story interval rule."""
        return interval_for_episode(start_position_id, end_position_id, ordinals)

    @staticmethod
    def _intervals_conflict(
        left: tuple[float, float | None], right: tuple[float, float | None]
    ) -> bool:
        """Compatibility facade for the pure half-open overlap rule."""
        return intervals_conflict(left, right)

    def _insert_legacy_relationship_episode(
        self, connection: sqlite3.Connection, relationship_id: str, status: str
    ) -> None:
        """一条关系至少有一段"无时点"的基线阶段。

        `origin='legacy'` 记的是"这条关系还没被分成若干故事阶段"，不是作者写的阶段；
        两端留 NULL —— 旧数据里那串 `valid_from` 是历史遗留值，不映射成故事位置。
        """
        now = _now()
        connection.execute(
            """
            INSERT INTO relationship_episodes (
                id, project_id, relationship_id, start_position_id, end_position_id,
                status, occurrence, origin, overlap_accepted, notes, evidence_json,
                metadata_json, revision_id, created_at, updated_at
            ) VALUES (?, ?, ?, NULL, NULL, ?, 'occurred', 'legacy', 0, '', '[]', '{}', '1', ?, ?)
            """,
            (self._new_id("ep"), self.project_id, relationship_id, status, now, now),
        )

    def create_position(
        self,
        *,
        label: str,
        chapter_id: str | None = None,
        ordinal: float | None = None,
        calendar_label: str = "",
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """登记一个故事位置。`ordinal` 允许为空：不知道排在第几是合法答案，
        不拿章节序号或虚构日历顶上去（三条轴各归各）。"""
        text = self._required_text(label, "label")
        chapter: str | None = None
        if chapter_id is not None and str(chapter_id).strip():
            chapter = self._required_text(chapter_id, "chapter_id")
        rank: float | None = None
        if ordinal is not None:
            try:
                rank = float(ordinal)
            except (TypeError, ValueError) as exc:
                raise StoryStateError("ordinal must be a number or None") from exc
        position_id = self._new_id("pos")
        now = _now()
        with self._connect() as connection:
            if chapter is not None and connection.execute(
                "SELECT 1 FROM chapters WHERE id = ? AND project_id = ?", (chapter, self.project_id)
            ).fetchone() is None:
                raise StoryStateError(f"story position chapter reference is not in this project: {chapter}")
            connection.execute(
                """
                INSERT INTO story_positions (
                    id, project_id, label, chapter_id, ordinal, calendar_label,
                    revision_id, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, '1', ?, ?, ?)
                """,
                (
                    position_id,
                    self.project_id,
                    text,
                    chapter,
                    rank,
                    str(calendar_label or "").strip(),
                    json.dumps(dict(metadata or {}), ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return self.get_position(position_id)  # type: ignore[return-value]

    def get_position(self, position_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            return self._position(connection, position_id)

    def list_positions(self, *, limit: int | None = None, offset: int = 0) -> list[dict[str, Any]]:
        window, window_params = _pagination_window(limit, offset)
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_positions WHERE project_id = ?"
                " ORDER BY (ordinal IS NULL), ordinal, id" + window,
                (self.project_id, *window_params),
            ).fetchall()
        return [self._position_row(row) for row in rows]

    def _connected(
        self, connection: sqlite3.Connection, *, kind: str, start: str, direction: str
    ) -> set[str]:
        """沿同一类边传递可达的位置集合；`direction='out'` 顺着边看，`'in'` 逆着边看。

        用去重的 `UNION` 而不是 `UNION ALL`：图里万一已经有环，递归也收得住。
        """
        head, tail = (
            ("from_position_id", "to_position_id")
            if direction == "out"
            else ("to_position_id", "from_position_id")
        )
        rows = connection.execute(
            f"""
            WITH RECURSIVE reach(id) AS (
                SELECT {tail} FROM story_position_edges
                 WHERE project_id = ? AND kind = ? AND {head} = ?
                UNION
                SELECT e.{tail} FROM story_position_edges e
                  JOIN reach r ON e.{head} = r.id
                 WHERE e.project_id = ? AND e.kind = ?
            )
            SELECT id FROM reach
            """,  # noqa: S608 - 列名来自上面两个固定值，不来自调用方
            (self.project_id, kind, start, self.project_id, kind),
        ).fetchall()
        return {str(row[0]) for row in rows}

    def _load_positions(
        self, connection: sqlite3.Connection, position_ids: set[str]
    ) -> list[dict[str, Any]]:
        if not position_ids:
            return []
        rows = connection.execute(
            "SELECT * FROM story_positions WHERE project_id = ? AND id IN ({})".format(
                ",".join("?" for _ in position_ids)
            ),
            (self.project_id, *sorted(position_ids)),
        ).fetchall()
        found = {row["id"]: self._position_row(row) for row in rows}
        return [
            found[key]
            for key in sorted(
                found,
                key=lambda key: (found[key]["ordinal"] is None, found[key]["ordinal"], key),
            )
        ]

    def _add_position_edge(
        self, *, kind: str, from_position_id: str, to_position_id: str, note: str = ""
    ) -> dict[str, Any]:
        if kind not in POSITION_EDGE_KINDS:
            raise StoryStateError(f"unsupported position edge kind: {kind}")
        source = self._required_text(from_position_id, "from_position_id")
        target = self._required_text(to_position_id, "to_position_id")
        if source == target:
            raise StoryStateError(f"position {kind} cycle refused: a position cannot point at itself")
        with self._connect() as connection:
            for value in (source, target):
                if self._position(connection, value) is None:
                    raise StoryStateError(f"position edge endpoint is not in this project: {value}")
            if source in self._connected(connection, kind=kind, start=target, direction="out"):
                raise StoryStateError(
                    f"position {kind} cycle refused: {target} already reaches {source}"
                )
            connection.execute(
                """
                INSERT INTO story_position_edges (
                    id, project_id, kind, from_position_id, to_position_id, note, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(kind, from_position_id, to_position_id) DO NOTHING
                """,
                (
                    self._new_id("edge"),
                    self.project_id,
                    kind,
                    source,
                    target,
                    str(note or "").strip(),
                    _now(),
                ),
            )
            row = connection.execute(
                "SELECT * FROM story_position_edges WHERE project_id = ? AND kind = ?"
                " AND from_position_id = ? AND to_position_id = ?",
                (self.project_id, kind, source, target),
            ).fetchone()
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "kind": row["kind"],
            "from_position_id": row["from_position_id"],
            "to_position_id": row["to_position_id"],
            "note": row["note"],
            "created_at": row["created_at"],
        }

    def add_position_precedence(
        self, *, before_position_id: str, after_position_id: str, note: str = ""
    ) -> dict[str, Any]:
        """"A 早于 B"：先后边是显式约束，成环要拒（§4.2）。"""
        return self._add_position_edge(
            kind="precedence",
            from_position_id=before_position_id,
            to_position_id=after_position_id,
            note=note,
        )

    def add_position_cause(
        self, *, source_position_id: str, target_position_id: str, note: str = ""
    ) -> dict[str, Any]:
        """"A 导致 B"：与先后边分开存、各自查环 —— 早于不等于导致。"""
        return self._add_position_edge(
            kind="cause",
            from_position_id=source_position_id,
            to_position_id=target_position_id,
            note=note,
        )

    def position_order(self, position_id: str) -> dict[str, Any]:
        """一个位置的显式故事顺序，返回**传递闭包**而不是直接邻居：
        作者问"这件事之前发生过什么"，要的是一条链上的全部。"""
        clean = self._required_text(position_id, "position_id")
        with self._connect() as connection:
            current = self._position(connection, clean)
            if current is None:
                raise StoryStateError("story position not found")
            return {
                "position": current,
                "before": self._load_positions(
                    connection,
                    self._connected(connection, kind="precedence", start=clean, direction="in"),
                ),
                "after": self._load_positions(
                    connection,
                    self._connected(connection, kind="precedence", start=clean, direction="out"),
                ),
                "causes": self._load_positions(
                    connection,
                    self._connected(connection, kind="cause", start=clean, direction="out"),
                ),
            }

    def add_relationship_episode(
        self,
        relationship_id: str,
        *,
        status: str,
        start_position_id: str | None = None,
        end_position_id: str | None = None,
        occurrence: str = "occurred",
        notes: str = "",
        evidence: Iterable[Mapping[str, Any]] | None = None,
        metadata: Mapping[str, Any] | None = None,
        allow_overlap: bool = False,
    ) -> dict[str, Any]:
        """给一条关系挂一段故事阶段（结盟→决裂→再结盟就是三段）。

        区间是**左闭右开** `[start, end)`：第一段到"决裂"那一幕为止，那一幕本身归第二段，
        两段不会在边界上互相指认。同一条关系上区间重叠而状态不同的阶段，要么拒，
        要么由作者显式 `allow_overlap` 承认它是争议 —— 不能悄悄并存让读取端随便挑一答。
        """
        clean_relationship = self._required_text(relationship_id, "relationship_id")
        if status not in RELATION_STATUSES:
            raise StoryStateError(f"unsupported episode status: {status}")
        if occurrence not in EPISODE_OCCURRENCES:
            raise StoryStateError(f"unsupported episode occurrence: {occurrence}")
        start = str(start_position_id).strip() if start_position_id else None
        end = str(end_position_id).strip() if end_position_id else None
        episode_id = self._new_id("ep")
        now = _now()
        payload = dict(metadata or {})
        if allow_overlap:
            payload["overlap_accepted"] = True
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM relationships WHERE id = ? AND project_id = ?",
                (clean_relationship, self.project_id),
            ).fetchone()
            if row is None:
                raise StoryStateError("relationship not found")
            for value in (start, end):
                if value is not None and self._position(connection, value) is None:
                    raise StoryStateError(f"episode position reference is not in this project: {value}")

            existing = self._episode_rows(connection, clean_relationship)
            ordinals = self._ordinals(
                connection,
                [
                    start,
                    end,
                    *(item["start_position_id"] for item in existing),
                    *(item["end_position_id"] for item in existing),
                ],
            )
            new_interval = self._interval(start, end, ordinals)
            if new_interval is not None:
                lower, upper = new_interval
                if upper is not None and upper <= lower:
                    raise StoryStateError(
                        "episode interval is inverted: its end position is not after its start position"
                    )
                if not allow_overlap:
                    for item in existing:
                        other = self._interval(
                            item["start_position_id"], item["end_position_id"], ordinals
                        )
                        if other is None or item["status"] == status:
                            continue
                        if self._intervals_conflict(new_interval, other):
                            raise StoryStateError(
                                f"episode overlap refused: it contradicts existing episode {item['id']} "
                                f"({item['status']}) over the same story range; "
                                "pass allow_overlap to record it as disputed"
                            )
            connection.execute(
                """
                INSERT INTO relationship_episodes (
                    id, project_id, relationship_id, start_position_id, end_position_id,
                    status, occurrence, origin, overlap_accepted, notes, evidence_json,
                    metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'authored', ?, ?, ?, ?, '1', ?, ?)
                """,
                (
                    episode_id,
                    self.project_id,
                    clean_relationship,
                    start,
                    end,
                    status,
                    occurrence,
                    1 if allow_overlap else 0,
                    str(notes or "").strip(),
                    json.dumps(list(evidence or []), ensure_ascii=False),
                    json.dumps(payload, ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return self.get_relationship_episode(episode_id)  # type: ignore[return-value]

    def get_relationship_episode(self, episode_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            return self._episode(connection, episode_id)

    def list_relationship_episodes(
        self, relationship_id: str, *, limit: int | None = None, offset: int = 0
    ) -> list[dict[str, Any]]:
        with self._connect() as connection:
            return self._episode_rows(
                connection,
                self._required_text(relationship_id, "relationship_id"),
                limit=limit,
                offset=offset,
            )

    def remove_relationship_episode(self, episode_id: str) -> dict[str, Any]:
        clean = self._required_text(episode_id, "episode_id")
        with self._connect() as connection:
            current = self._episode(connection, clean)
            if current is None:
                raise StoryStateError("relationship episode not found")
            connection.execute(
                "DELETE FROM relationship_episodes WHERE id = ? AND project_id = ?",
                (clean, self.project_id),
            )
        return current

    def relationship_episode_at(
        self,
        relationship_id: str,
        *,
        at_position_id: str,
        only_occurred: bool = False,
    ) -> dict[str, Any]:
        """按故事位置问"这一刻这条关系是什么状态"。

        没有时点的阶段（包括迁移出来的 legacy 基线）**不参与**这一答：拿"最早那段"或
        "最后一段"顶替未知就是编造。作者显式承认的争议带着全部候选返回，交给 K04 的
        范围判定和界面核查，这里不替作者挑一答。
        """
        clean_relationship = self._required_text(relationship_id, "relationship_id")
        clean_position = self._required_text(at_position_id, "at_position_id")
        with self._connect() as connection:
            target = self._position(connection, clean_position)
            if target is None:
                raise StoryStateError("story position not found")
            episodes = self._episode_rows(connection, clean_relationship)
            ordinals = self._ordinals(
                connection,
                [
                    clean_position,
                    *(item["start_position_id"] for item in episodes),
                    *(item["end_position_id"] for item in episodes),
                ],
            )

        def unknown(reason: str) -> dict[str, Any]:
            return {
                "relationship_id": clean_relationship,
                "at_position_id": clean_position,
                "status": "unknown",
                "episode": None,
                "candidates": [],
                "occurrence": None,
                "reason": reason,
            }

        if target["ordinal"] is None:
            return unknown("position has no story order")
        rank = float(target["ordinal"])
        candidates: list[dict[str, Any]] = []
        for item in episodes:
            if only_occurred and item["occurrence"] != "occurred":
                continue
            interval = self._interval(item["start_position_id"], item["end_position_id"], ordinals)
            if interval is None:
                continue
            lower, upper = interval
            if lower <= rank and (upper is None or rank < upper):
                candidates.append(item)
        if not candidates:
            return unknown("no episode covers this position")
        statuses = {item["status"] for item in candidates}
        if len(statuses) > 1 or "disputed" in statuses:
            return {
                "relationship_id": clean_relationship,
                "at_position_id": clean_position,
                "status": "disputed",
                "episode": None,
                "candidates": candidates,
                "occurrence": None,
                "reason": "several episodes cover this position with different statuses",
            }
        head = candidates[0]
        return {
            "relationship_id": clean_relationship,
            "at_position_id": clean_position,
            "status": head["status"],
            "episode": head,
            "candidates": candidates,
            "occurrence": head["occurrence"],
            "reason": "",
        }

    def _all_relationship_episodes(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM relationship_episodes WHERE project_id = ? ORDER BY created_at, id",
                (self.project_id,),
            ).fetchall()
        return [self._episode_row(row) for row in rows]

    def _all_position_edges(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_position_edges WHERE project_id = ? ORDER BY kind, created_at, id",
                (self.project_id,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "project_id": row["project_id"],
                "kind": row["kind"],
                "from_position_id": row["from_position_id"],
                "to_position_id": row["to_position_id"],
                "note": row["note"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def _restore_story_phase_rows(
        self, connection: sqlite3.Connection, snapshot: Mapping[str, Any]
    ) -> None:
        """故事位置、顺序边与关系阶段按提交那一版回来（位置 → 边 → 阶段）。

        每一步都核对"指向的记录就在这一次恢复出来的集合里"，否则作者恢复完会得到
        一条点开就报错的历史。
        """
        restored_positions: set[str] = set()
        for item in snapshot.get("positions", []) or []:
            position = dict(item)
            if position.get("project_id") != self.project_id:
                raise StoryStateError("commit contains a cross-project story position")
            position_id = self._required_text(position.get("id"), "position.id")
            chapter = position.get("chapter_id") or None
            if chapter is not None and connection.execute(
                "SELECT 1 FROM chapters WHERE id = ? AND project_id = ?", (chapter, self.project_id)
            ).fetchone() is None:
                raise StoryStateError(f"commit contains a dangling story position chapter: {chapter}")
            ordinal = position.get("ordinal")
            connection.execute(
                """
                INSERT INTO story_positions (
                    id, project_id, label, chapter_id, ordinal, calendar_label,
                    revision_id, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    position_id,
                    self.project_id,
                    self._required_text(position.get("label"), "position.label"),
                    chapter,
                    None if ordinal is None else float(ordinal),
                    str(position.get("calendar_label") or ""),
                    str(position.get("revision_id") or "1"),
                    json.dumps(dict(position.get("metadata") or {}), ensure_ascii=False),
                    position.get("created_at", _now()),
                    position.get("updated_at", _now()),
                ),
            )
            restored_positions.add(position_id)

        for item in snapshot.get("position_edges", []) or []:
            edge = dict(item)
            if edge.get("project_id") != self.project_id:
                raise StoryStateError("commit contains a cross-project position edge")
            kind = self._required_text(edge.get("kind"), "edge.kind")
            if kind not in POSITION_EDGE_KINDS:
                raise StoryStateError(f"commit contains an unsupported position edge kind: {kind}")
            from_id = self._required_text(edge.get("from_position_id"), "edge.from_position_id")
            to_id = self._required_text(edge.get("to_position_id"), "edge.to_position_id")
            if not {from_id, to_id}.issubset(restored_positions):
                raise StoryStateError(
                    f"commit contains a dangling position edge: {kind} {from_id}->{to_id}"
                )
            connection.execute(
                """
                INSERT INTO story_position_edges (
                    id, project_id, kind, from_position_id, to_position_id, note, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self._required_text(edge.get("id"), "edge.id"),
                    self.project_id,
                    kind,
                    from_id,
                    to_id,
                    str(edge.get("note") or ""),
                    edge.get("created_at", _now()),
                ),
            )

        restored_relationships: set[str] | None = None
        for item in snapshot.get("relationship_episodes", []) or []:
            episode = dict(item)
            if episode.get("project_id") != self.project_id:
                raise StoryStateError("commit contains a cross-project relationship episode")
            if restored_relationships is None:
                restored_relationships = {
                    str(row[0])
                    for row in connection.execute(
                        "SELECT id FROM relationships WHERE project_id = ?", (self.project_id,)
                    )
                }
            relationship_id = self._required_text(
                episode.get("relationship_id"), "episode.relationship_id"
            )
            if relationship_id not in restored_relationships:
                raise StoryStateError(
                    f"commit contains an episode for a missing relationship: {relationship_id}"
                )
            status = self._required_text(episode.get("status"), "episode.status")
            if status not in RELATION_STATUSES:
                raise StoryStateError(f"commit contains an unsupported episode status: {status}")
            origin = str(episode.get("origin") or "authored")
            if origin not in EPISODE_ORIGINS:
                raise StoryStateError(f"commit contains an unsupported episode origin: {origin}")
            occurrence = str(episode.get("occurrence") or "occurred")
            if occurrence not in EPISODE_OCCURRENCES:
                raise StoryStateError(
                    f"commit contains an unsupported episode occurrence: {occurrence}"
                )
            for field in ("start_position_id", "end_position_id"):
                value = episode.get(field) or None
                if value is not None and value not in restored_positions:
                    raise StoryStateError(
                        f"commit contains an episode pointing at a missing position: {value}"
                    )
            connection.execute(
                """
                INSERT INTO relationship_episodes (
                    id, project_id, relationship_id, start_position_id, end_position_id,
                    status, occurrence, origin, overlap_accepted, notes, evidence_json,
                    metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self._required_text(episode.get("id"), "episode.id"),
                    self.project_id,
                    relationship_id,
                    episode.get("start_position_id") or None,
                    episode.get("end_position_id") or None,
                    status,
                    occurrence,
                    origin,
                    1 if episode.get("overlap_accepted") else 0,
                    str(episode.get("notes") or ""),
                    json.dumps(list(episode.get("evidence") or []), ensure_ascii=False),
                    json.dumps(dict(episode.get("metadata") or {}), ensure_ascii=False),
                    str(episode.get("revision_id") or "1"),
                    episode.get("created_at", _now()),
                    episode.get("updated_at", _now()),
                ),
            )

        restored_events: set[str] = set()
        for item in snapshot.get("events", []) or []:
            event = dict(item)
            if event.get("project_id") != self.project_id:
                raise StoryStateError("commit contains a cross-project story event")
            occurrence = str(event.get("occurrence") or "occurred")
            if occurrence not in EPISODE_OCCURRENCES:
                raise StoryStateError(f"commit contains an unsupported event occurrence: {occurrence}")
            position = event.get("position_id") or None
            if position is not None and position not in restored_positions:
                raise StoryStateError(
                    f"commit contains an event pointing at a missing position: {position}"
                )
            event_id = self._required_text(event.get("id"), "event.id")
            connection.execute(
                """
                INSERT INTO story_events (
                    id, project_id, title, summary, position_id, occurrence,
                    evidence_json, metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    self.project_id,
                    self._required_text(event.get("title"), "event.title"),
                    str(event.get("summary") or ""),
                    position,
                    occurrence,
                    json.dumps(list(event.get("evidence") or []), ensure_ascii=False),
                    json.dumps(dict(event.get("metadata") or {}), ensure_ascii=False),
                    str(event.get("revision_id") or "1"),
                    event.get("created_at", _now()),
                    event.get("updated_at", _now()),
                ),
            )
            restored_events.add(event_id)

        for item in snapshot.get("thread_nodes", []) or []:
            node = dict(item)
            if node.get("project_id") != self.project_id:
                raise StoryStateError("commit contains a cross-project storyline node")
            if node.get("stage") not in THREAD_NODE_STAGES:
                raise StoryStateError(f"commit contains an unsupported storyline stage: {node.get('stage')}")
            occurrence = str(node.get("occurrence") or "occurred")
            if occurrence not in EPISODE_OCCURRENCES:
                raise StoryStateError(
                    f"commit contains an unsupported storyline node occurrence: {occurrence}"
                )
            thread_id = self._required_text(node.get("thread_id"), "node.thread_id")
            if (
                connection.execute(
                    "SELECT 1 FROM threads WHERE id = ? AND project_id = ?", (thread_id, self.project_id)
                ).fetchone()
                is None
            ):
                raise StoryStateError(f"commit contains a node for a missing thread: {thread_id}")
            event_id = node.get("event_id") or None
            if event_id is not None and event_id not in restored_events:
                raise StoryStateError(
                    f"commit contains a node pointing at a missing event: {event_id}"
                )
            position = node.get("position_id") or None
            if position is not None and position not in restored_positions:
                raise StoryStateError(
                    f"commit contains a node pointing at a missing position: {position}"
                )
            connection.execute(
                """
                INSERT INTO story_thread_nodes (
                    id, project_id, thread_id, stage, event_id, position_id, occurrence,
                    note, evidence_json, metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self._required_text(node.get("id"), "node.id"),
                    self.project_id,
                    thread_id,
                    node["stage"],
                    event_id,
                    position,
                    occurrence,
                    str(node.get("note") or ""),
                    json.dumps(list(node.get("evidence") or []), ensure_ascii=False),
                    json.dumps(dict(node.get("metadata") or {}), ensure_ascii=False),
                    str(node.get("revision_id") or "1"),
                    node.get("created_at", _now()),
                    node.get("updated_at", _now()),
                ),
            )

    def _event_row(self, row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "title": row["title"],
            "summary": row["summary"],
            "position_id": row["position_id"],
            "occurrence": row["occurrence"],
            "evidence": json.loads(row["evidence_json"] or "[]"),
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "revision_id": row["revision_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _node_row(self, row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "thread_id": row["thread_id"],
            "stage": row["stage"],
            "event_id": row["event_id"],
            "position_id": row["position_id"],
            "occurrence": row["occurrence"],
            "note": row["note"],
            "evidence": json.loads(row["evidence_json"] or "[]"),
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "revision_id": row["revision_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _event(self, connection: sqlite3.Connection, event_id: str) -> dict[str, Any] | None:
        row = connection.execute(
            "SELECT * FROM story_events WHERE id = ? AND project_id = ?", (event_id, self.project_id)
        ).fetchone()
        return self._event_row(row) if row is not None else None

    def _node_rows(
        self,
        connection: sqlite3.Connection,
        thread_id: str,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        window, window_params = _pagination_window(limit, offset)
        rows = connection.execute(
            "SELECT * FROM story_thread_nodes WHERE project_id = ? AND thread_id = ? ORDER BY created_at, id" + window,
            (self.project_id, thread_id, *window_params),
        ).fetchall()
        return [self._node_row(row) for row in rows]

    def _thread_row(self, connection: sqlite3.Connection, thread_id: str) -> dict[str, Any] | None:
        row = connection.execute(
            "SELECT * FROM threads WHERE id = ? AND project_id = ?", (thread_id, self.project_id)
        ).fetchone()
        return self._thread(row) if row is not None else None

    def create_event(
        self,
        *,
        title: str,
        summary: str = "",
        position_id: str | None = None,
        occurrence: str = "occurred",
        evidence: Iterable[Mapping[str, Any]] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """一条事件记录。多条故事线可以各挂一个节点指回**同一条**事件，而不是各抄一份。

        `position_id` 允许为空：事件已经写下但还没定发生在哪一幕是常态，空就是空。
        """
        text = self._required_text(title, "title")
        position: str | None = None
        if position_id is not None and str(position_id).strip():
            position = self._required_text(position_id, "position_id")
        if occurrence not in EPISODE_OCCURRENCES:
            raise StoryStateError(f"unsupported event occurrence: {occurrence}")
        event_id = self._new_id("evt")
        now = _now()
        with self._connect() as connection:
            if position is not None and self._position(connection, position) is None:
                raise StoryStateError(f"event position reference is not in this project: {position}")
            connection.execute(
                """
                INSERT INTO story_events (
                    id, project_id, title, summary, position_id, occurrence,
                    evidence_json, metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '1', ?, ?)
                """,
                (
                    event_id,
                    self.project_id,
                    text,
                    str(summary or "").strip(),
                    position,
                    occurrence,
                    json.dumps(list(evidence or []), ensure_ascii=False),
                    json.dumps(dict(metadata or {}), ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return self.get_event(event_id)  # type: ignore[return-value]

    def update_event(
        self,
        event_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        """Author-edit one event with a required revision CAS.

        Nodes that point at this event inherit its occurred/planned state. Changing the
        event must rotate those node revisions in the same transaction so a planned
        event cannot remain presented as an occurred payoff (or the reverse).
        """
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
        allowed = {"title", "summary", "position_id", "occurrence", "evidence", "metadata"}
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported event fields: {', '.join(sorted(unknown))}")
        if not changes:
            raise StoryRevisionError("empty_patch", "PATCH must contain at least one change")

        clean_id = self._required_text(event_id, "event_id")
        with self.transaction(immediate=True):
            current = self.get_event(clean_id)
            if current is None:
                raise StoryStateError("story event not found")
            if expected_revision_id != current["revision_id"]:
                raise StoryRevisionError("revision_conflict", "revision conflict: event version is stale", status=409)
            if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
                raise StoryRevisionError("revision_conflict", "revision conflict: event row is stale", status=409)

            merged = {
                "title": current["title"],
                "summary": current["summary"],
                "position_id": current["position_id"],
                "occurrence": current["occurrence"],
                "evidence": current["evidence"],
                "metadata": current["metadata"],
            }
            merged.update(changes)
            title = self._required_text(merged["title"], "title")
            summary = str(merged["summary"] or "").strip()
            position_id = self._required_text(merged["position_id"], "position_id") if merged["position_id"] else None
            occurrence = str(merged["occurrence"] or "")
            if occurrence not in EPISODE_OCCURRENCES:
                raise StoryStateError(f"unsupported event occurrence: {occurrence}")
            evidence = list(merged["evidence"] or [])
            metadata = dict(merged["metadata"] or {})

            now = _now()
            revision_id = self._new_id("rev")
            with self._connect() as connection:
                if position_id is not None and self._position(connection, position_id) is None:
                    raise StoryStateError(f"event position reference is not in this project: {position_id}")
                cursor = connection.execute(
                    """
                    UPDATE story_events SET title = ?, summary = ?, position_id = ?, occurrence = ?,
                        evidence_json = ?, metadata_json = ?, revision_id = ?, updated_at = ?
                    WHERE id = ? AND project_id = ? AND revision_id = ?
                      AND (? IS NULL OR updated_at = ?)
                    """,
                    (
                        title, summary, position_id, occurrence,
                        json.dumps(evidence, ensure_ascii=False),
                        json.dumps(metadata, ensure_ascii=False), revision_id, now,
                        clean_id, self.project_id, expected_revision_id,
                        expected_updated_at, expected_updated_at,
                    ),
                )
                if cursor.rowcount != 1:
                    raise StoryRevisionError("revision_conflict", "revision conflict: event changed before it was saved", status=409)
                if occurrence != current["occurrence"]:
                    linked = connection.execute(
                        "SELECT id, revision_id FROM story_thread_nodes WHERE project_id = ? AND event_id = ?",
                        (self.project_id, clean_id),
                    ).fetchall()
                    for node in linked:
                        node_update = connection.execute(
                            """
                            UPDATE story_thread_nodes
                            SET occurrence = ?, revision_id = ?, updated_at = ?
                            WHERE id = ? AND project_id = ? AND revision_id = ?
                            """,
                            (occurrence, self._new_id("rev"), now, node["id"], self.project_id, node["revision_id"]),
                        )
                        if node_update.rowcount != 1:
                            raise StoryRevisionError(
                                "revision_conflict",
                                "revision conflict: linked storyline node changed before event update",
                                status=409,
                            )
        return self.get_event(clean_id)  # type: ignore[return-value]

    def delete_event(
        self,
        event_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
    ) -> dict[str, Any]:
        """Remove one event after a required revision CAS; linked nodes detach with new CAS tokens."""
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
        clean_id = self._required_text(event_id, "event_id")
        with self.transaction(immediate=True):
            current = self.get_event(clean_id)
            if current is None:
                raise StoryStateError("story event not found")
            if expected_revision_id != current["revision_id"]:
                raise StoryRevisionError("revision_conflict", "revision conflict: event version is stale", status=409)
            if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
                raise StoryRevisionError("revision_conflict", "revision conflict: event row is stale", status=409)
            with self._connect() as connection:
                linked_nodes = connection.execute(
                    "SELECT id, revision_id FROM story_thread_nodes WHERE project_id = ? AND event_id = ?",
                    (self.project_id, clean_id),
                ).fetchall()
                now = _now()
                for node in linked_nodes:
                    detached = connection.execute(
                        """
                        UPDATE story_thread_nodes
                        SET event_id = NULL, revision_id = ?, updated_at = ?
                        WHERE id = ? AND project_id = ? AND event_id = ? AND revision_id = ?
                        """,
                        (
                            self._new_id("rev"), now, node["id"], self.project_id,
                            clean_id, node["revision_id"],
                        ),
                    )
                    if detached.rowcount != 1:
                        raise StoryRevisionError(
                            "revision_conflict", "revision conflict: linked storyline node changed before event removal", status=409
                        )
                cursor = connection.execute(
                    """
                    DELETE FROM story_events
                    WHERE id = ? AND project_id = ? AND revision_id = ?
                      AND (? IS NULL OR updated_at = ?)
                    """,
                    (
                        clean_id, self.project_id, expected_revision_id,
                        expected_updated_at, expected_updated_at,
                    ),
                )
                if cursor.rowcount != 1:
                    raise StoryRevisionError("revision_conflict", "revision conflict: event changed before it was removed", status=409)
        return current

    def get_event(self, event_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            return self._event(connection, event_id)

    def list_events(self, *, limit: int | None = None, offset: int = 0) -> list[dict[str, Any]]:
        window, window_params = _pagination_window(limit, offset)
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_events WHERE project_id = ? ORDER BY created_at, id" + window,
                (self.project_id, *window_params),
            ).fetchall()
        return [self._event_row(row) for row in rows]

    def _resolve_thread_node_stage(self, value: Any) -> str:
        try:
            return resolve_thread_node_stage(value)
        except StoryTimelineRuleError as exc:
            raise StoryStateError(str(exc)) from exc

    def add_thread_node(
        self,
        thread_id: str,
        *,
        stage: str,
        event_id: str | None = None,
        position_id: str | None = None,
        occurrence: str | None = None,
        note: str = "",
        evidence: Iterable[Mapping[str, Any]] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """给一条故事线挂一个节点（埋设 / 推进 / 兑现）。

        `occurrence` 不给时**跟随所连事件**的存否状态；给了而与事件不一致则拒 ——
        把计划中的事件登记成"已发生的兑现"就是编造，悄悄改成作者没要的那一档也一样。
        """
        clean_thread = self._required_text(thread_id, "thread_id")
        resolved_stage = self._resolve_thread_node_stage(stage)
        event: str | None = None
        if event_id is not None and str(event_id).strip():
            event = self._required_text(event_id, "event_id")
        position: str | None = None
        if position_id is not None and str(position_id).strip():
            position = self._required_text(position_id, "position_id")
        if occurrence is not None and occurrence not in EPISODE_OCCURRENCES:
            raise StoryStateError(f"unsupported storyline node occurrence: {occurrence}")
        node_id = self._new_id("node")
        now = _now()
        with self._connect() as connection:
            if self._thread_row(connection, clean_thread) is None:
                raise StoryStateError("thread not found")
            if position is not None and self._position(connection, position) is None:
                raise StoryStateError(f"storyline node position reference is not in this project: {position}")
            linked_event: dict[str, Any] | None = None
            if event is not None:
                linked_event = self._event(connection, event)
                if linked_event is None:
                    raise StoryStateError(f"storyline node event reference is not in this project: {event}")
            resolved_occurrence = str(occurrence or (linked_event or {}).get("occurrence") or "occurred")
            if linked_event is not None and occurrence is not None and occurrence != linked_event["occurrence"]:
                raise StoryStateError(
                    f"storyline node cannot claim a {linked_event['occurrence']} event as {occurrence}: "
                    "a planned event is not something that already happened"
                )
            connection.execute(
                """
                INSERT INTO story_thread_nodes (
                    id, project_id, thread_id, stage, event_id, position_id, occurrence,
                    note, evidence_json, metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '1', ?, ?)
                """,
                (
                    node_id,
                    self.project_id,
                    clean_thread,
                    resolved_stage,
                    event,
                    position,
                    resolved_occurrence,
                    str(note or "").strip(),
                    json.dumps(list(evidence or []), ensure_ascii=False),
                    json.dumps(dict(metadata or {}), ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return self.get_thread_node(node_id)  # type: ignore[return-value]

    def get_thread_node(self, node_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_thread_nodes WHERE id = ? AND project_id = ?", (node_id, self.project_id)
            ).fetchone()
        return self._node_row(row) if row is not None else None

    def list_thread_nodes(
        self, thread_id: str, *, limit: int | None = None, offset: int = 0
    ) -> list[dict[str, Any]]:
        with self._connect() as connection:
            return self._node_rows(
                connection,
                self._required_text(thread_id, "thread_id"),
                limit=limit,
                offset=offset,
            )

    def update_thread_node(
        self,
        node_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        """Author-edit a storyline node with revision CAS and event-state validation."""
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
        if not isinstance(expected_updated_at, str) or not expected_updated_at.strip():
            raise StoryRevisionError("expected_updated_at_required", "expected_updated_at is required")
        allowed = {"stage", "event_id", "position_id", "occurrence", "note", "evidence", "metadata"}
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported storyline node fields: {', '.join(sorted(unknown))}")
        if not changes:
            raise StoryRevisionError("empty_patch", "PATCH must contain at least one change")

        clean_id = self._required_text(node_id, "node_id")
        with self.transaction(immediate=True):
            with self._connect() as connection:
                raw = connection.execute(
                    "SELECT * FROM story_thread_nodes WHERE id = ? AND project_id = ?",
                    (clean_id, self.project_id),
                ).fetchone()
                if raw is None:
                    raise StoryStateError("storyline node not found")
                current = self._node_row(raw)
                if expected_revision_id != current["revision_id"] or expected_updated_at != current["updated_at"]:
                    raise StoryRevisionError("revision_conflict", "revision conflict: storyline node is stale", status=409)

                merged = {
                    "stage": current["stage"],
                    "event_id": current["event_id"],
                    "position_id": current["position_id"],
                    "occurrence": current["occurrence"],
                    "note": current["note"],
                    "evidence": current["evidence"],
                    "metadata": current["metadata"],
                }
                merged.update(changes)
                stage = self._resolve_thread_node_stage(str(merged["stage"] or ""))
                event_id = self._required_text(merged["event_id"], "event_id") if merged["event_id"] else None
                position_id = self._required_text(merged["position_id"], "position_id") if merged["position_id"] else None
                occurrence = str(merged["occurrence"] or "")
                if occurrence not in EPISODE_OCCURRENCES:
                    raise StoryStateError(f"unsupported storyline node occurrence: {occurrence}")
                note = str(merged["note"] or "").strip()
                evidence = list(merged["evidence"] or [])
                metadata = dict(merged["metadata"] or {})

                with self._connect() as connection:
                    if position_id is not None and self._position(connection, position_id) is None:
                        raise StoryStateError(f"storyline node position reference is not in this project: {position_id}")
                    linked_event = self._event(connection, event_id) if event_id is not None else None
                    if event_id is not None and linked_event is None:
                        raise StoryStateError(f"storyline node event reference is not in this project: {event_id}")
                    if linked_event is not None:
                        if "event_id" in changes and "occurrence" not in changes:
                            occurrence = linked_event["occurrence"]
                        if occurrence != linked_event["occurrence"]:
                            raise StoryStateError(
                                f"storyline node cannot claim a {linked_event['occurrence']} event as {occurrence}"
                            )
                    now = _now()
                    revision_id = self._new_id("rev")
                    cursor = connection.execute(
                        """
                        UPDATE story_thread_nodes
                        SET stage = ?, event_id = ?, position_id = ?, occurrence = ?, note = ?,
                            evidence_json = ?, metadata_json = ?, revision_id = ?, updated_at = ?
                        WHERE id = ? AND project_id = ? AND revision_id = ? AND updated_at = ?
                        """,
                        (
                            stage, event_id, position_id, occurrence, note,
                            json.dumps(evidence, ensure_ascii=False), json.dumps(metadata, ensure_ascii=False),
                            revision_id, now, clean_id, self.project_id, expected_revision_id, expected_updated_at,
                        ),
                    )
                    if cursor.rowcount != 1:
                        raise StoryRevisionError(
                            "revision_conflict", "revision conflict: storyline node changed before it was saved", status=409
                        )
        return self.get_thread_node(clean_id)  # type: ignore[return-value]

    def remove_thread_node(
        self,
        node_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
    ) -> dict[str, Any]:
        clean = self._required_text(node_id, "node_id")
        if (expected_revision_id is None) != (expected_updated_at is None):
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id and expected_updated_at must be provided together"
            )
        with self.transaction(immediate=True):
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT * FROM story_thread_nodes WHERE id = ? AND project_id = ?", (clean, self.project_id)
                ).fetchone()
                if row is None:
                    raise StoryStateError("storyline node not found")
                removed = self._node_row(row)
                if expected_revision_id is not None and (
                    expected_revision_id != removed["revision_id"] or expected_updated_at != removed["updated_at"]
                ):
                    raise StoryRevisionError("revision_conflict", "revision conflict: storyline node is stale", status=409)
                cursor = connection.execute(
                    """
                    DELETE FROM story_thread_nodes
                    WHERE id = ? AND project_id = ?
                      AND (? IS NULL OR revision_id = ?)
                      AND (? IS NULL OR updated_at = ?)
                    """,
                    (clean, self.project_id, expected_revision_id, expected_revision_id, expected_updated_at, expected_updated_at),
                )
                if cursor.rowcount != 1:
                    raise StoryRevisionError(
                        "revision_conflict", "revision conflict: storyline node changed before it was removed", status=409
                    )
        return removed

    def thread_roadmap(self, thread_id: str) -> dict[str, Any]:
        """这条线走到哪一格了：三档各自有哪些节点、还缺哪几档。"""
        clean = self._required_text(thread_id, "thread_id")
        with self._connect() as connection:
            if self._thread_row(connection, clean) is None:
                raise StoryStateError("thread not found")
            nodes = self._node_rows(connection, clean)
        stages: dict[str, list[str]] = {stage: [] for stage in THREAD_NODE_STAGES}
        for node in nodes:
            stages[node["stage"]].append(node["id"])
        return {
            "thread_id": clean,
            "nodes": nodes,
            "stages": stages,
            "missing_stages": sorted(stage for stage, ids in stages.items() if not ids),
            "labels": dict(THREAD_NODE_STAGE_LABELS),
        }

    def thread_progress_at(
        self,
        thread_id: str,
        *,
        at_position_id: str,
        only_occurred: bool = False,
    ) -> dict[str, Any]:
        """问到某个故事位置，这条线已经推进到哪几档。

        没有时点（或时点没排序号）的节点进 `unranked` 单独报，**不顶替**这一答；
        被 `only_occurred` 挡下的计划节点进 `deferred`，让作者看得见"这里有但还没发生"。
        """
        clean_thread = self._required_text(thread_id, "thread_id")
        clean_position = self._required_text(at_position_id, "at_position_id")
        with self._connect() as connection:
            if self._thread_row(connection, clean_thread) is None:
                raise StoryStateError("thread not found")
            target = self._position(connection, clean_position)
            if target is None:
                raise StoryStateError("story position not found")
            nodes = self._node_rows(connection, clean_thread)
            ordinals = self._ordinals(
                connection, [clean_position, *(node["position_id"] for node in nodes)]
            )
        reached: list[dict[str, Any]] = []
        unranked: list[str] = []
        deferred: list[str] = []
        if target["ordinal"] is None:
            return {
                "thread_id": clean_thread,
                "at_position_id": clean_position,
                "status": "unknown",
                "reason": "position has no story order",
                "reached": [],
                "stages_present": [],
                "unranked": [node["id"] for node in nodes],
                "deferred": [],
            }
        rank = float(target["ordinal"])
        for node in nodes:
            node_rank = ordinals.get(str(node["position_id"] or ""))
            if node_rank is None:
                unranked.append(node["id"])
                continue
            if node_rank > rank:
                continue
            if only_occurred and node["occurrence"] != "occurred":
                deferred.append(node["id"])
                continue
            reached.append(node)
        return {
            "thread_id": clean_thread,
            "at_position_id": clean_position,
            "status": "answered" if reached else "unknown",
            "reason": "" if reached else "no occurred node covers this position",
            "reached": reached,
            "stages_present": sorted({node["stage"] for node in reached}),
            "unranked": unranked,
            "deferred": deferred,
        }

    def _all_events(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_events WHERE project_id = ? ORDER BY created_at, id",
                (self.project_id,),
            ).fetchall()
        return [self._event_row(row) for row in rows]

    def _all_thread_nodes(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_thread_nodes WHERE project_id = ? ORDER BY created_at, id",
                (self.project_id,),
            ).fetchall()
        return [self._node_row(row) for row in rows]

    # ---------------------------------------------------------------------------
    # K04 §4.2/§4.3：认知、披露与**一处**统一范围判定
    # ---------------------------------------------------------------------------

    def _cognition_row(self, row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "knower_entity_id": row["knower_entity_id"],
            "record_type": row["record_type"],
            "record_id": row["record_id"],
            "stance": row["stance"],
            "content": row["content"],
            "from_position_id": row["from_position_id"],
            "until_position_id": row["until_position_id"],
            "evidence": json.loads(row["evidence_json"] or "[]"),
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "revision_id": row["revision_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _disclosure_row(self, row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "record_type": row["record_type"],
            "record_id": row["record_id"],
            "audience": row["audience"],
            "position_id": row["position_id"],
            "evidence": json.loads(row["evidence_json"] or "[]"),
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "revision_id": row["revision_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _resolve_scope_reference(
        self, connection: sqlite3.Connection, record_type: Any, record_id: Any
    ) -> tuple[str, str]:
        """有类型的 record_ref：类型、所指、本项目三样都要对上才对。"""
        clean_type = str(record_type or "").strip().lower()
        if clean_type not in SCOPE_RECORD_TYPES:
            raise StoryStateError(
                f"unsupported record type: {record_type} "
                f"(expected one of {', '.join(sorted(SCOPE_RECORD_TYPES))})"
            )
        clean_id = self._required_text(record_id, "record_id")
        table = SCOPE_RECORD_TYPES[clean_type]
        row = connection.execute(
            f"SELECT project_id FROM {table} WHERE id = ?", (clean_id,)  # noqa: S608 - 表名来自白名单
        ).fetchone()
        if row is None:
            raise StoryStateError(
                f"scope reference points at a missing record: {clean_type}:{clean_id}"
            )
        if row["project_id"] != self.project_id:
            raise StoryStateError(
                f"scope reference crosses projects: {clean_type}:{clean_id} belongs to another project"
            )
        return clean_type, clean_id

    def _resolve_cognition_stance(self, value: Any) -> str:
        raw = str(value or "").strip()
        if raw in COGNITION_STANCES:
            return raw
        mapped = COGNITION_STANCE_ALIASES.get(raw) or COGNITION_STANCE_ALIASES.get(raw.lower())
        if mapped:
            return mapped
        raise StoryStateError(
            f"unsupported cognition stance: {value} "
            f"(expected one of {', '.join(sorted(COGNITION_STANCES))} or their Chinese labels)"
        )

    def _record_evidence(self, connection: sqlite3.Connection, table: str, record_id: str) -> list[Any]:
        columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        if "evidence_json" not in columns:
            return []
        row = connection.execute(
            f"SELECT evidence_json FROM {table} WHERE id = ?",  # noqa: S608 - 表名来自白名单
            (record_id,),
        ).fetchone()
        return json.loads(row["evidence_json"] or "[]") if row else []

    def _record_position(self, connection: sqlite3.Connection, record_type: str, record_id: str) -> str | None:
        """记录自己在故事时间上的位置（事件、节点、阶段各有；fact/entity 没有就是没有）。"""
        column = {
            "event": "position_id",
            "thread_node": "position_id",
            "relationship_episode": "start_position_id",
        }.get(record_type)
        if column is None:
            return None
        row = connection.execute(
            f"SELECT {column} FROM {SCOPE_RECORD_TYPES[record_type]} WHERE id = ?",  # noqa: S608
            (record_id,),
        ).fetchone()
        return str(row[column]) if row and row[column] else None

    def _evidence_state(self, connection: sqlite3.Connection, blobs: Iterable[Iterable[Mapping[str, Any]]]) -> str:
        """证据还能不能用，逐条量出来：`chapter:<id>` 比的是章节当前修订号。

        探测不到（来源不是章节、没记修订号、章节已不在）算 `unverifiable`，**不算 fresh**；
        章节改过一版就是 `stale`，不能继续当最新事实。
        """
        states: list[str] = []
        for entries in blobs:
            for entry in entries or []:
                source = str(entry.get("source") or "")
                revision = str(entry.get("revision_id") or "").strip()
                if not source.startswith("chapter:") or not revision:
                    states.append("unverifiable")
                    continue
                row = connection.execute(
                    "SELECT current_revision_id FROM chapters WHERE id = ?",
                    (source[len("chapter:"):].strip(),),
                ).fetchone()
                if row is None:
                    states.append("unverifiable")
                    continue
                states.append("fresh" if str(row["current_revision_id"] or "") == revision else "stale")
        if not states:
            return "none"
        if "stale" in states:
            return "stale"
        if "unverifiable" in states:
            return "unverifiable"
        return "fresh"

    def record_cognition(
        self,
        knower_entity_id: str,
        *,
        record_type: str,
        record_id: str,
        stance: str,
        content: str = "",
        from_position_id: str | None = None,
        until_position_id: str | None = None,
        evidence: Iterable[Mapping[str, Any]] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """记下"某个人物在此刻相信什么"。

        信念不改写正典：`content` 只住在这张表里，误解与真相可以并存。
        两端位置都可为空 —— 空表示作者没写过他什么时候开始/结束这样想，
        读取时按"无时区的认知"处理，不拿创建时间冒充故事时间。
        """
        knower = self._required_text(knower_entity_id, "knower_entity_id")
        resolved_stance = self._resolve_cognition_stance(stance)
        start = str(from_position_id).strip() if from_position_id else None
        stop = str(until_position_id).strip() if until_position_id else None
        cognition_id = self._new_id("cog")
        now = _now()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM entities WHERE id = ? AND project_id = ?", (knower, self.project_id)
            ).fetchone()
            if row is None:
                raise StoryStateError(f"knower entity reference is not in this project: {knower}")
            resolved_type, resolved_id = self._resolve_scope_reference(connection, record_type, record_id)
            for value in (start, stop):
                if value is not None and self._position(connection, value) is None:
                    raise StoryStateError(f"cognition position reference is not in this project: {value}")
            connection.execute(
                """
                INSERT INTO story_cognitions (
                    id, project_id, knower_entity_id, record_type, record_id, stance, content,
                    from_position_id, until_position_id, evidence_json, metadata_json,
                    revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '1', ?, ?)
                """,
                (
                    cognition_id,
                    self.project_id,
                    knower,
                    resolved_type,
                    resolved_id,
                    resolved_stance,
                    str(content or "").strip(),
                    start,
                    stop,
                    json.dumps(self._normalize_evidence(evidence), ensure_ascii=False),
                    json.dumps(dict(metadata or {}), ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return self.get_cognition(cognition_id)  # type: ignore[return-value]

    def get_cognition(self, cognition_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_cognitions WHERE id = ? AND project_id = ?",
                (cognition_id, self.project_id),
            ).fetchone()
        return self._cognition_row(row) if row is not None else None

    def list_cognitions(
        self,
        *,
        knower_entity_id: str | None = None,
        record_type: str | None = None,
        record_id: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        if limit is not None and (not isinstance(limit, int) or not 1 <= limit <= 200):
            raise StoryStateError("limit must be between 1 and 200")
        if not isinstance(offset, int) or offset < 0:
            raise StoryStateError("offset must be a non-negative integer")
        with self._connect() as connection:
            cognitions = [
                self._cognition_row(row)
                for row in self._cognition_rows(
                    connection,
                    knower_entity_id=knower_entity_id,
                    record_type=record_type,
                    record_id=record_id,
                    limit=limit,
                    offset=offset,
                )
            ]
            if not cognitions:
                return cognitions
            knower_ids = sorted({row["knower_entity_id"] for row in cognitions})
            placeholders = ", ".join("?" for _ in knower_ids)
            names = connection.execute(
                f"SELECT id, name FROM entities WHERE project_id = ? AND id IN ({placeholders})",
                [self.project_id, *knower_ids],
            ).fetchall()
            names_by_id = {row["id"]: row["name"] for row in names}
            for cognition in cognitions:
                cognition["knower_name"] = names_by_id.get(cognition["knower_entity_id"], "")
            return cognitions

    def _cognition_rows(
        self,
        connection: sqlite3.Connection,
        *,
        knower_entity_id: str | None = None,
        record_type: str | None = None,
        record_id: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[sqlite3.Row]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if knower_entity_id:
            clauses.append("knower_entity_id = ?")
            params.append(knower_entity_id)
        if record_type:
            clauses.append("record_type = ?")
            params.append(record_type)
        if record_id:
            clauses.append("record_id = ?")
            params.append(record_id)
        statement = f"SELECT * FROM story_cognitions WHERE {' AND '.join(clauses)} ORDER BY created_at, id"
        if limit is not None:
            statement += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
        elif offset:
            statement += " LIMIT -1 OFFSET ?"
            params.append(offset)
        return connection.execute(statement, params).fetchall()

    def remove_cognition(self, cognition_id: str) -> dict[str, Any]:
        clean = self._required_text(cognition_id, "cognition_id")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_cognitions WHERE id = ? AND project_id = ?", (clean, self.project_id)
            ).fetchone()
            if row is None:
                raise StoryStateError("cognition record not found")
            removed = self._cognition_row(row)
            connection.execute(
                "DELETE FROM story_cognitions WHERE id = ? AND project_id = ?", (clean, self.project_id)
            )
        return removed

    def record_disclosure(
        self,
        *,
        record_type: str,
        record_id: str,
        audience: str = "reader",
        position_id: str | None = None,
        evidence: Iterable[Mapping[str, Any]] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """读者（或某个人物）在第几幕被告知这条资料。

        这一格与"事情发生在第几幕"**各存各的**：插叙就是靠这两列分开才成立。
        """
        clean_audience = str(audience or "").strip() or "reader"
        position = str(position_id).strip() if position_id else None
        disclosure_id = self._new_id("disc")
        now = _now()
        with self._connect() as connection:
            resolved_type, resolved_id = self._resolve_scope_reference(connection, record_type, record_id)
            if clean_audience != "reader":
                if connection.execute(
                    "SELECT 1 FROM entities WHERE id = ? AND project_id = ?", (clean_audience, self.project_id)
                ).fetchone() is None:
                    raise StoryStateError(
                        f"disclosure audience must be 'reader' or an entity in this project: {clean_audience}"
                    )
            if position is not None and self._position(connection, position) is None:
                raise StoryStateError(f"disclosure position reference is not in this project: {position}")
            connection.execute(
                """
                INSERT INTO story_disclosures (
                    id, project_id, record_type, record_id, audience, position_id,
                    evidence_json, metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '1', ?, ?)
                """,
                (
                    disclosure_id,
                    self.project_id,
                    resolved_type,
                    resolved_id,
                    clean_audience,
                    position,
                    json.dumps(self._normalize_evidence(evidence), ensure_ascii=False),
                    json.dumps(dict(metadata or {}), ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return self.get_disclosure(disclosure_id)  # type: ignore[return-value]

    def get_disclosure(self, disclosure_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_disclosures WHERE id = ? AND project_id = ?",
                (disclosure_id, self.project_id),
            ).fetchone()
        return self._disclosure_row(row) if row is not None else None

    def list_disclosures(
        self,
        *,
        record_type: str | None = None,
        record_id: str | None = None,
        audience: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if record_type:
            clauses.append("record_type = ?")
            params.append(record_type)
        if record_id:
            clauses.append("record_id = ?")
            params.append(record_id)
        if audience:
            clauses.append("audience = ?")
            params.append(audience)
        window, window_params = _pagination_window(limit, offset)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM story_disclosures WHERE {' AND '.join(clauses)} ORDER BY created_at, id{window}",
                (*params, *window_params),
            ).fetchall()
        return [self._disclosure_row(row) for row in rows]

    def remove_disclosure(self, disclosure_id: str) -> dict[str, Any]:
        clean = self._required_text(disclosure_id, "disclosure_id")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_disclosures WHERE id = ? AND project_id = ?", (clean, self.project_id)
            ).fetchone()
            if row is None:
                raise StoryStateError("disclosure record not found")
            removed = self._disclosure_row(row)
            connection.execute(
                "DELETE FROM story_disclosures WHERE id = ? AND project_id = ?", (clean, self.project_id)
            )
        return removed

    def _cognition_is_active(
        self, cognition: Mapping[str, Any], at_rank: float | None, ordinals: Mapping[str, float]
    ) -> bool | None:
        """True=此刻他知道；False=此刻不在区间内；None=排不出来，不能猜。

        两端都没位置的认知是"无时区"的：作者没写过起点终点，就当一直成立。
        """
        start_id = str(cognition.get("from_position_id") or "")
        stop_id = str(cognition.get("until_position_id") or "")
        if not start_id and not stop_id:
            return True
        if at_rank is None:
            return None
        start = ordinals.get(start_id) if start_id else None
        stop = ordinals.get(stop_id) if stop_id else None
        if start_id and start is None:
            return None
        if stop_id and stop is None:
            return None
        lower = float("-inf") if start is None else start
        return lower <= at_rank and (stop is None or at_rank < stop)

    def record_scope(
        self,
        *,
        record_type: str,
        record_id: str,
        viewer_entity_id: str | None = None,
        at_position_id: str | None = None,
        reader_position_id: str | None = None,
    ) -> dict[str, Any]:
        """**唯一**的范围判定：这条材料在这个视角、这两个位置上能不能进模型输入。

        两条轴分开传：`at_position_id` 是故事发生/写到哪一幕（管认知区间），
        `reader_position_id` 是读者读到哪（管披露进度）。§4.3 的三条硬规则都在这里：
        缺认知标注 **不等于** 人物已知；证据过期不当最新事实；
        排除项只带类型与理由，**不带秘密正文**。
        """
        clean_viewer = str(viewer_entity_id or "").strip() or None
        clean_at = str(at_position_id or "").strip() or None
        clean_reader = str(reader_position_id or "").strip() or None
        with self._connect() as connection:
            resolved_type, resolved_id = self._resolve_scope_reference(connection, record_type, record_id)
            own_cognitions = [
                self._cognition_row(row)
                for row in self._cognition_rows(
                    connection,
                    knower_entity_id=clean_viewer,
                    record_type=resolved_type,
                    record_id=resolved_id,
                )
            ]
            every_cognition = (
                own_cognitions
                if clean_viewer
                else [
                    self._cognition_row(row)
                    for row in self._cognition_rows(
                        connection, record_type=resolved_type, record_id=resolved_id
                    )
                ]
            )
            disclosures = [
                self._disclosure_row(row)
                for row in connection.execute(
                    "SELECT * FROM story_disclosures WHERE project_id = ? AND record_type = ? AND record_id = ?"
                    " ORDER BY created_at, id",
                    (self.project_id, resolved_type, resolved_id),
                ).fetchall()
            ]
            if clean_viewer and connection.execute(
                "SELECT 1 FROM entities WHERE id = ? AND project_id = ?", (clean_viewer, self.project_id)
            ).fetchone() is None:
                raise StoryStateError(f"viewer entity reference is not in this project: {clean_viewer}")
            evidence_state = self._evidence_state(
                connection,
                [
                    self._record_evidence(connection, SCOPE_RECORD_TYPES[resolved_type], resolved_id),
                    *(cognition["evidence"] for cognition in every_cognition),
                    *(disclosure["evidence"] for disclosure in disclosures),
                ],
            )
            own_position = self._record_position(connection, resolved_type, resolved_id)
            # DEC-007 的第三道门：`visibility` 与它那份显式名单，跟两轴一起在这里问（判定只此一处）
            visibility = self._record_visibility(connection, resolved_type, resolved_id)
            pov_grants = (
                self._visibility_grant_entities(connection, resolved_type, resolved_id)
                if visibility == "pov-limited"
                else []
            )
            # V08：形象图与名单同一纪律 —— 报数不报路径，图片永进 prompt。
            asset_total = connection.execute(
                "SELECT COUNT(*) AS total FROM story_assets WHERE project_id = ? AND record_type = ?"
                " AND record_id = ?",
                (self.project_id, resolved_type, resolved_id),
            ).fetchone()
            ordinals = self._ordinals(
                connection,
                [
                    clean_at,
                    clean_reader,
                    own_position,
                    *(cognition["from_position_id"] for cognition in own_cognitions),
                    *(cognition["until_position_id"] for cognition in own_cognitions),
                    *(disclosure["position_id"] for disclosure in disclosures),
                ],
            )
        at_rank = ordinals.get(clean_at) if clean_at else None
        reader_rank = ordinals.get(clean_reader) if clean_reader else None
        disclosed_at = next(
            (disclosure["position_id"] for disclosure in disclosures if disclosure["position_id"]), None
        )
        answer: dict[str, Any] = {
            "record_type": resolved_type,
            "record_id": resolved_id,
            "viewer_entity_id": clean_viewer,
            "purpose": "author_view" if clean_viewer is None else "pov_generation",
            "at_position_id": clean_at,
            "reader_position_id": clean_reader,
            "occurred_at_position_id": own_position,
            "disclosed_at_position_id": disclosed_at,
            "evidence_state": evidence_state,
            "degraded": evidence_state in {"stale", "unverifiable"},
            # 这道门自己报得出来：哪一档可见性、名单上有几个人（0 就是"作者还没点名"）
            "visibility": visibility or "",
            "pov_grant_count": len(pov_grants),
            # 形象图只报张数；路径不在这一答复里，也就无从进模型输入。
            "asset_count": int(asset_total["total"]) if asset_total is not None else 0,
            "coverage_gap": False,
            "reason": "",
            "reasons": [],
        }

        # `private` 与未知值这一档连作者档也不给进模型（DEC-007 明写"含作者档模型"）；
        # `pov-limited` 在无视角那一支按"名单管的是视角"放行，并把这件事登记成待裁（OPEN-032），
        # 不自己发明第三种读法。
        visibility_block = self._visibility_gate_reason(visibility)
        if clean_viewer is None:
            beliefs: list[str] = []
            for cognition in every_cognition:
                label = COGNITION_STANCE_EPISTEMICS[cognition["stance"]]
                if label not in beliefs:
                    beliefs.append(label)
            if own_position is None:
                answer["occurred_at_position_id"] = next(
                    (
                        cognition["from_position_id"]
                        for cognition in every_cognition
                        if cognition["from_position_id"]
                    ),
                    None,
                )
            author_reasons = list(visibility_block)
            answer.update(
                {
                    # 作者档只被 `visibility` 这道门挡；证据过期在那一支只是说出来，不撤读（既有语义，
                    # 由 `tests/test_story_cognition_scope.py` 钉着："作者视图仍然看得见这条正典"）
                    "allowed": not author_reasons,
                    "epistemic": "canon",
                    "viewer_beliefs": beliefs,
                    "reasons": author_reasons
                    + ([f"evidence is {evidence_state}"] if answer["degraded"] else []),
                }
            )
            answer["reason"] = "; ".join(answer["reasons"])
            return answer

        reasons: list[str] = list(visibility_block)
        reasons.extend(self._pov_grant_reasons(visibility, pov_grants, clean_viewer))
        # 门关着的时候不再问两轴：交集里已经有一项为假，再报一次"缺认知标注"会把作者点过的
        # 限制混进缺标注那个计数里（那格是 K04 的账，`coverage_gap`）。
        gate_blocked = bool(reasons)
        # 读者披露轴：只有作者显式管过这件事才设闸
        if not gate_blocked and disclosures:
            told = [
                rank
                for rank in (
                    ordinals.get(str(disclosure["position_id"] or "")) for disclosure in disclosures
                )
                if rank is not None
            ]
            if reader_rank is None:
                reasons.append("reader disclosure position is unknown")
            elif not any(rank <= reader_rank for rank in told):
                reasons.append("not disclosed to the reader at this position")
        # 认知轴（只作用于断言，见 `COGNITION_BEARING_RECORD_TYPES`）
        epistemic = "unknown"
        believed_content = ""
        active: list[dict[str, Any]] = []
        undeterminable = False
        if gate_blocked:
            # 门已经关上：认知状态无从谈起，也不谎称"载体默认可给"
            pass
        elif resolved_type in COGNITION_BEARING_RECORD_TYPES:
            for cognition in own_cognitions:
                verdict = self._cognition_is_active(cognition, at_rank, ordinals)
                if verdict is None:
                    undeterminable = True
                elif verdict:
                    active.append(cognition)
            if not own_cognitions:
                reasons.append("no cognition recorded for this viewer")
                answer["coverage_gap"] = True
            elif active:
                head = active[0]
                epistemic = COGNITION_STANCE_EPISTEMICS[head["stance"]]
                believed_content = head["content"]
                if head["stance"] == "unaware":
                    reasons.append("the author recorded this viewer as unaware")
            elif undeterminable:
                reasons.append("cognition interval cannot be resolved at this position")
            else:
                reasons.append("no active cognition at this position")
        else:
            # 载体（人物/章节）：作者没写、也不该写"某人知道自己存在"这类认知行
            epistemic = "canon"
        if evidence_state == "stale" and not gate_blocked:
            reasons.append("evidence is stale")
        if own_position is None and active:
            answer["occurred_at_position_id"] = active[0]["from_position_id"]

        answer.update(
            {
                "allowed": not reasons,
                "epistemic": epistemic,
                "believed_content": believed_content,
                "reasons": reasons,
            }
        )
        answer["reason"] = "; ".join(reasons)
        return answer

    def filter_records_for_scope(
        self,
        records: Iterable[tuple[str, str]],
        *,
        viewer_entity_id: str | None = None,
        at_position_id: str | None = None,
        reader_position_id: str | None = None,
    ) -> dict[str, Any]:
        """按统一范围判定把候选切成两堆。

        排除那一堆**只带类型、id 与理由**，不带正文 —— §4.3 要的是"不要揭露"的约束
        尽量不把秘密本身塞进上下文，连"顺带回声"都不该有。
        """
        allowed: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []
        gaps = 0
        for record_type, record_id in records:
            scope = self.record_scope(
                record_type=record_type,
                record_id=record_id,
                viewer_entity_id=viewer_entity_id,
                at_position_id=at_position_id,
                reader_position_id=reader_position_id,
            )
            if scope["allowed"]:
                allowed.append(scope)
            else:
                gaps += 1 if scope["coverage_gap"] else 0
                excluded.append(
                    {
                        key: scope[key]
                        for key in (
                            "record_type",
                            "record_id",
                            "epistemic",
                            "reason",
                            "evidence_state",
                            "coverage_gap",
                        )
                    }
                )
        return {"allowed": allowed, "excluded": excluded, "coverage_gaps": gaps}

    def add_visibility_grant(
        self, *, record_type: str, record_id: str, entity_id: str
    ) -> dict[str, Any]:
        """把一条 `pov-limited` 资料点名给某个人物 —— DEC-007 里那份"显式名单"的一项。

        只有**断言类**记录能进名单：`entity` / `chapter` 是载体，给它们点名等于要求作者
        为每个名词各写一份"谁能看见他存在"（与 `COGNITION_BEARING_RECORD_TYPES` 同一句理由）。
        重复点名同一个人不产生第二行 —— 许可的身份是 (记录, 人物)，不是"第几次点"。
        """

        clean_entity = self._required_text(entity_id, "entity_id")
        now = _now()
        with self._connect() as connection:
            resolved_type, resolved_id = self._resolve_scope_reference(connection, record_type, record_id)
            if resolved_type not in COGNITION_BEARING_RECORD_TYPES:
                raise StoryStateError(
                    f"{resolved_type} is not a judgement-bearing record, so a POV grant list has nothing to gate"
                )
            if connection.execute(
                "SELECT 1 FROM entities WHERE id = ? AND project_id = ?", (clean_entity, self.project_id)
            ).fetchone() is None:
                raise StoryStateError(f"POV grant entity is not in this project: {clean_entity}")
            existing = connection.execute(
                "SELECT * FROM story_visibility_grants WHERE project_id = ? AND record_type = ?"
                " AND record_id = ? AND entity_id = ?",
                (self.project_id, resolved_type, resolved_id, clean_entity),
            ).fetchone()
            if existing is not None:
                return self._visibility_grant_row(existing)
            grant_id = self._new_id("grant")
            connection.execute(
                """
                INSERT INTO story_visibility_grants (
                    id, project_id, record_type, record_id, entity_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (grant_id, self.project_id, resolved_type, resolved_id, clean_entity, now, now),
            )
            row = connection.execute(
                "SELECT * FROM story_visibility_grants WHERE id = ?", (grant_id,)
            ).fetchone()
        return self._visibility_grant_row(row)

    def list_visibility_grants(
        self,
        *,
        record_type: str | None = None,
        record_id: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clean_type = str(record_type or "").strip() or None
        clean_id = str(record_id or "").strip() or None
        window, window_params = _pagination_window(limit, offset)
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM story_visibility_grants WHERE project_id = ?
                  AND (? IS NULL OR record_type = ?) AND (? IS NULL OR record_id = ?)
                ORDER BY created_at, id
                """ + window,
                (self.project_id, clean_type, clean_type, clean_id, clean_id, *window_params),
            ).fetchall()
        return [self._visibility_grant_row(row) for row in rows]

    def remove_visibility_grant(self, grant_id: str) -> dict[str, Any] | None:
        """撤回一次点名；没这一条就回 None —— 撤回一个不存在的许可不是数据事故。"""

        clean = self._required_text(grant_id, "grant_id")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_visibility_grants WHERE id = ? AND project_id = ?",
                (clean, self.project_id),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                "DELETE FROM story_visibility_grants WHERE id = ? AND project_id = ?",
                (clean, self.project_id),
            )
        return self._visibility_grant_row(row)

    @staticmethod
    def _visibility_grant_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "record_type": row["record_type"],
            "record_id": row["record_id"],
            "entity_id": row["entity_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _all_visibility_grants(self) -> list[dict[str, Any]]:
        return self.list_visibility_grants()

    # ------------------------------------------------------------------
    # V08 形象图：一个槽一条挂靠。像素文件在文稿目录里，库里只存相对路径；
    # 角色（role）决定比例，也决定「同一个槽只有一个」。
    # ------------------------------------------------------------------

    def add_asset(
        self,
        *,
        record_type: str,
        record_id: str,
        role: str,
        media_path: str,
        label: str = "",
    ) -> dict[str, Any]:
        """把一个已上传的图片挂到某个槽上；同一个槽重复挂就是换图，不是多一张。"""

        clean_role = self._required_text(role, "role")
        clean_path = self._required_text(media_path, "media_path")
        now = _now()
        with self._connect() as connection:
            resolved_type, resolved_id = self._resolve_scope_reference(connection, record_type, record_id)
            existing = connection.execute(
                "SELECT * FROM story_assets WHERE project_id = ? AND record_type = ? AND record_id = ?"
                " AND role = ?",
                (self.project_id, resolved_type, resolved_id, clean_role),
            ).fetchone()
            if existing is not None:
                asset_id = existing["id"]
                connection.execute(
                    "UPDATE story_assets SET media_path = ?, label = ?, updated_at = ? WHERE id = ?",
                    (clean_path, str(label or ""), now, asset_id),
                )
            else:
                asset_id = self._new_id("asset")
                connection.execute(
                    """
                    INSERT INTO story_assets (
                        id, project_id, record_type, record_id, role, media_path, label,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        asset_id, self.project_id, resolved_type, resolved_id, clean_role,
                        clean_path, str(label or ""), now, now,
                    ),
                )
            row = connection.execute("SELECT * FROM story_assets WHERE id = ?", (asset_id,)).fetchone()
        return self._asset_row(row)

    def list_assets(
        self,
        *,
        record_type: str | None = None,
        record_id: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clean_type = str(record_type or "").strip() or None
        clean_id = str(record_id or "").strip() or None
        window, window_params = _pagination_window(limit, offset)
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM story_assets WHERE project_id = ?
                  AND (? IS NULL OR record_type = ?) AND (? IS NULL OR record_id = ?)
                ORDER BY created_at, id
                """ + window,
                (self.project_id, clean_type, clean_type, clean_id, clean_id, *window_params),
            ).fetchall()
        return [self._asset_row(row) for row in rows]

    def remove_asset(self, asset_id: str) -> dict[str, Any] | None:
        """摘掉一个槽里的图；没这一条就回 None（没图可摘不是数据事故）。"""

        clean = self._required_text(asset_id, "asset_id")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_assets WHERE id = ? AND project_id = ?", (clean, self.project_id)
            ).fetchone()
            if row is None:
                return None
            removed = self._asset_row(row)
            connection.execute(
                "DELETE FROM story_assets WHERE id = ? AND project_id = ?", (clean, self.project_id)
            )
        return removed

    def asset_count(self, *, record_type: str, record_id: str) -> int:
        """只报数，不报路径：模型那一面拿到的就是这个整数。"""

        with self._connect() as connection:
            resolved_type, resolved_id = self._resolve_scope_reference(connection, record_type, record_id)
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM story_assets WHERE project_id = ? AND record_type = ?"
                " AND record_id = ?",
                (self.project_id, resolved_type, resolved_id),
            ).fetchone()
        return int(row["total"]) if row is not None else 0

    @staticmethod
    def _asset_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "record_type": row["record_type"],
            "record_id": row["record_id"],
            "role": row["role"],
            "media_path": row["media_path"],
            "label": row["label"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _all_assets(self) -> list[dict[str, Any]]:
        return self.list_assets()

    def _record_visibility(
        self, connection: sqlite3.Connection, record_type: str, record_id: str
    ) -> str | None:
        """这条材料自己写着给谁看；没有这一列的记录类型回 None（＝这道门不适用，照两轴判）。"""

        table = VISIBILITY_CARRIER_TABLES.get(record_type)
        if table is None:
            return None
        row = connection.execute(
            f"SELECT visibility FROM {table} WHERE id = ? AND project_id = ?",  # noqa: S608
            (record_id, self.project_id),
        ).fetchone()
        return None if row is None else str(row["visibility"] or "")

    def _visibility_grant_entities(
        self, connection: sqlite3.Connection, record_type: str, record_id: str
    ) -> list[str]:
        return [
            row["entity_id"]
            for row in connection.execute(
                "SELECT entity_id FROM story_visibility_grants WHERE project_id = ? AND record_type = ?"
                " AND record_id = ? ORDER BY created_at, id",
                (self.project_id, record_type, record_id),
            ).fetchall()
        ]

    @staticmethod
    def _visibility_gate_reason(visibility: str | None) -> list[str]:
        """`visibility` 那道门自己说得出为什么挡；`public` 与没有这一列的记录类型＝不挡。"""

        if visibility == "private":
            return ["visibility is private: it never enters model input, author scope included"]
        if visibility is not None and visibility not in RELATION_VISIBILITIES:
            return [
                f"visibility value is not recognised ({visibility}): unknown values are refused instead of"
                " being read as permission"
            ]
        return []

    @staticmethod
    def _pov_grant_reasons(
        visibility: str | None, grants: list[str], viewer_entity_id: str | None
    ) -> list[str]:
        """`pov-limited` 要的是**显式名单**：端点身份不自动授予知情（DEC-007 选 B 的那句）。"""

        if visibility != "pov-limited":
            return []
        if not grants:
            return [
                "this record is pov-limited but nobody is named on its POV grant list: the author has to mark"
                " who may see it (no inference from endpoints, no fallback to public)"
            ]
        if viewer_entity_id not in grants:
            return ["this viewer is not named on the record's POV grant list"]
        return []

    def _all_cognitions(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            return [self._cognition_row(row) for row in self._cognition_rows(connection)]

    def _all_disclosures(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_disclosures WHERE project_id = ? ORDER BY created_at, id",
                (self.project_id,),
            ).fetchall()
        return [self._disclosure_row(row) for row in rows]

    def _restore_visibility_grant_rows(
        self, connection: sqlite3.Connection, snapshot: Mapping[str, Any]
    ) -> None:
        """名单随提交历史回来，且引用必须指向**这一次恢复出来的**记录（与认知行同一句理由）。"""

        def present(table: str, record_id: str) -> bool:
            return (
                connection.execute(
                    f"SELECT 1 FROM {table} WHERE id = ? AND project_id = ?",  # noqa: S608
                    (record_id, self.project_id),
                ).fetchone()
                is not None
            )

        for item in snapshot.get("visibility_grants", []) or []:
            grant = dict(item)
            if grant.get("project_id") != self.project_id:
                raise StoryStateError("commit contains a cross-project POV grant")
            entity_id = self._required_text(grant.get("entity_id"), "grant.entity_id")
            if not present("entities", entity_id):
                raise StoryStateError(f"commit contains a POV grant for a missing entity: {entity_id}")
            record_type = self._required_text(grant.get("record_type"), "grant.record_type")
            if record_type not in COGNITION_BEARING_RECORD_TYPES:
                raise StoryStateError(
                    f"commit contains an unsupported POV grant record type: {record_type}"
                )
            record_id = self._required_text(grant.get("record_id"), "grant.record_id")
            if not present(SCOPE_RECORD_TYPES[record_type], record_id):
                raise StoryStateError(
                    f"commit contains a POV grant about a missing record: {record_type}:{record_id}"
                )
            connection.execute(
                """
                INSERT INTO story_visibility_grants (
                    id, project_id, record_type, record_id, entity_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self._required_text(grant.get("id"), "grant.id"),
                    self.project_id,
                    record_type,
                    record_id,
                    entity_id,
                    grant.get("created_at", _now()),
                    grant.get("updated_at", _now()),
                ),
            )

    def _restore_asset_rows(
        self, connection: sqlite3.Connection, snapshot: Mapping[str, Any]
    ) -> None:
        """形象图的挂靠随提交历史回来；引用必须指向**这一次恢复出来的**记录。"""

        for item in snapshot.get("assets", []) or []:
            asset = dict(item)
            if asset.get("project_id") != self.project_id:
                raise StoryStateError("commit contains a cross-project asset")
            record_type = self._required_text(asset.get("record_type"), "asset.record_type")
            if record_type not in SCOPE_RECORD_TYPES:
                raise StoryStateError(f"commit contains an unsupported asset record type: {record_type}")
            record_id = self._required_text(asset.get("record_id"), "asset.record_id")
            table = SCOPE_RECORD_TYPES[record_type]
            if connection.execute(
                f"SELECT 1 FROM {table} WHERE id = ? AND project_id = ?",  # noqa: S608
                (record_id, self.project_id),
            ).fetchone() is None:
                raise StoryStateError(
                    f"commit contains an asset about a missing record: {record_type}:{record_id}"
                )
            connection.execute(
                """
                INSERT INTO story_assets (
                    id, project_id, record_type, record_id, role, media_path, label,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self._required_text(asset.get("id"), "asset.id"),
                    self.project_id,
                    record_type,
                    record_id,
                    self._required_text(asset.get("role"), "asset.role"),
                    self._required_text(asset.get("media_path"), "asset.media_path"),
                    str(asset.get("label") or ""),
                    asset.get("created_at", _now()),
                    asset.get("updated_at", _now()),
                ),
            )

    def _restore_cognition_rows(
        self, connection: sqlite3.Connection, snapshot: Mapping[str, Any]
    ) -> None:
        """认知与披露随提交历史一起回来。

        恢复出来的引用必须指向**这一次恢复出来的**记录：人物的信念挂到一条已经不存在的
        事实上，等于凭空造出一段他从未有过的认知。
        """

        def present(table: str, record_id: str) -> bool:
            return (
                connection.execute(
                    f"SELECT 1 FROM {table} WHERE id = ? AND project_id = ?",  # noqa: S608
                    (record_id, self.project_id),
                ).fetchone()
                is not None
            )

        for item in snapshot.get("cognitions", []) or []:
            cognition = dict(item)
            if cognition.get("project_id") != self.project_id:
                raise StoryStateError("commit contains a cross-project cognition record")
            knower = self._required_text(cognition.get("knower_entity_id"), "cognition.knower_entity_id")
            if not present("entities", knower):
                raise StoryStateError(f"commit contains a cognition for a missing knower: {knower}")
            record_type = self._required_text(cognition.get("record_type"), "cognition.record_type")
            if record_type not in SCOPE_RECORD_TYPES:
                raise StoryStateError(
                    f"commit contains an unsupported cognition record type: {record_type}"
                )
            record_id = self._required_text(cognition.get("record_id"), "cognition.record_id")
            if not present(SCOPE_RECORD_TYPES[record_type], record_id):
                raise StoryStateError(
                    f"commit contains a cognition about a missing record: {record_type}:{record_id}"
                )
            stance = self._required_text(cognition.get("stance"), "cognition.stance")
            if stance not in COGNITION_STANCES:
                raise StoryStateError(f"commit contains an unsupported cognition stance: {stance}")
            for field in ("from_position_id", "until_position_id"):
                value = cognition.get(field) or None
                if value is not None and not present("story_positions", value):
                    raise StoryStateError(
                        f"commit contains a cognition pointing at a missing position: {value}"
                    )
            connection.execute(
                """
                INSERT INTO story_cognitions (
                    id, project_id, knower_entity_id, record_type, record_id, stance, content,
                    from_position_id, until_position_id, evidence_json, metadata_json,
                    revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self._required_text(cognition.get("id"), "cognition.id"),
                    self.project_id,
                    knower,
                    record_type,
                    record_id,
                    stance,
                    str(cognition.get("content") or ""),
                    cognition.get("from_position_id") or None,
                    cognition.get("until_position_id") or None,
                    json.dumps(list(cognition.get("evidence") or []), ensure_ascii=False),
                    json.dumps(dict(cognition.get("metadata") or {}), ensure_ascii=False),
                    str(cognition.get("revision_id") or "1"),
                    cognition.get("created_at", _now()),
                    cognition.get("updated_at", _now()),
                ),
            )

        for item in snapshot.get("disclosures", []) or []:
            disclosure = dict(item)
            if disclosure.get("project_id") != self.project_id:
                raise StoryStateError("commit contains a cross-project disclosure record")
            record_type = self._required_text(disclosure.get("record_type"), "disclosure.record_type")
            if record_type not in SCOPE_RECORD_TYPES:
                raise StoryStateError(
                    f"commit contains an unsupported disclosure record type: {record_type}"
                )
            record_id = self._required_text(disclosure.get("record_id"), "disclosure.record_id")
            if not present(SCOPE_RECORD_TYPES[record_type], record_id):
                raise StoryStateError(
                    f"commit contains a disclosure of a missing record: {record_type}:{record_id}"
                )
            audience = str(disclosure.get("audience") or "reader")
            if audience != "reader" and not present("entities", audience):
                raise StoryStateError(f"commit contains a disclosure to a missing audience: {audience}")
            position = disclosure.get("position_id") or None
            if position is not None and not present("story_positions", position):
                raise StoryStateError(
                    f"commit contains a disclosure at a missing position: {position}"
                )
            connection.execute(
                """
                INSERT INTO story_disclosures (
                    id, project_id, record_type, record_id, audience, position_id,
                    evidence_json, metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self._required_text(disclosure.get("id"), "disclosure.id"),
                    self.project_id,
                    record_type,
                    record_id,
                    audience,
                    position,
                    json.dumps(list(disclosure.get("evidence") or []), ensure_ascii=False),
                    json.dumps(dict(disclosure.get("metadata") or {}), ensure_ascii=False),
                    str(disclosure.get("revision_id") or "1"),
                    disclosure.get("created_at", _now()),
                    disclosure.get("updated_at", _now()),
                ),
            )

    def record_types_for_ids(self, record_ids: list[str]) -> dict[str, str]:
        """这些 id 里哪些**确实是一条可判记录**、是哪一类。

        给"整行嵌在别人快照里"的形状用的：审计报告的 `context.entities` / `.facts`
        端的是存储层原始行，只有 `id` 没有 `type` —— 通用过滤器原本认不出那是一条事实还是一个人物，
        认不出就等于不判（DEV-20260926-033 实测到未登场人物的名字这样从审计里回来）。
        类型只能在这一处回答：按 id 前缀猜会把实现细节写进判定，前缀一改判据就漂。
        """

        wanted = {str(item or "").strip() for item in record_ids} - {""}
        if not wanted:
            return {}
        found: dict[str, str] = {}
        placeholders = ", ".join("?" for _ in wanted)
        values = tuple(sorted(wanted))
        with self._connect() as connection:
            for record_type, table in SCOPE_RECORD_TYPES.items():
                rows = connection.execute(
                    f"SELECT id FROM {table} WHERE project_id = ? AND id IN ({placeholders})",  # noqa: S608 - 表名来自 SCOPE_RECORD_TYPES 白名单
                    (self.project_id, *values),
                ).fetchall()
                for row in rows:
                    found.setdefault(str(row["id"]), record_type)
        return found

    def judgeable_records(self, records: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
        """这些引用里哪些**确实是本项目的一条可判记录**。

        回包与记忆里会出现复合 id、别的项目的 id、已被删掉的引用 —— 那些拿去问
        `#record_scope` 不会得到"挡下"，而是直接抛错：一次读或一次打包不该被一条旧引用炸掉。
        判不动的引用留在原处（它们不带正文），真正要判的那几条仍然一条条过判定。
        """

        out: list[tuple[str, str]] = []
        for record_type, record_id in sorted(set(records)):
            try:
                owner = self.locate_record(record_type, record_id)
            except StoryStateError:
                continue
            if owner == self.project_id:
                out.append((record_type, record_id))
        return out

    def locate_record(self, record_type: str, record_id: str) -> str | None:
        """这条记录住在哪个项目里？只回项目 id，不回内容。

        为的是把"跨项目"与"根本不存在"分清楚：两者的处置不同（前者是边界违规要明说，
        后者是引用悬空），含糊成一句"找不到"会让适配层没法判断该报错还是该跳过。
        """
        clean_type = str(record_type or "").strip().lower()
        table = SCOPE_RECORD_TYPES.get(clean_type)
        if table is None:
            raise StoryStateError(
                f"unsupported record type: {record_type} "
                f"(expected one of {', '.join(sorted(SCOPE_RECORD_TYPES))})"
            )
        clean_id = self._required_text(record_id, "record_id")
        with self._connect() as connection:
            row = connection.execute(
                f"SELECT project_id FROM {table} WHERE id = ?",  # noqa: S608 - 表名来自白名单
                (clean_id,),
            ).fetchone()
        return str(row["project_id"]) if row is not None else None

    def list_diagnostics(self) -> list[dict[str, Any]]:
        """Run cheap deterministic checks without invoking a model or provider."""
        diagnostics: list[dict[str, Any]] = []
        relationships = self.list_relationships()
        seen_symmetric: set[tuple[str, str, str]] = set()
        for relationship in relationships:
            relation_type = relationship["relation_type"]
            specification = RELATION_TYPES.get(relation_type)
            if specification is None:
                diagnostics.append({"code": "unregistered_relation_type", "severity": "error", "relationship_id": relationship["id"]})
                continue
            if relationship["direction"] != specification["direction"]:
                diagnostics.append({"code": "invalid_relation_direction", "severity": "error", "relationship_id": relationship["id"]})
            try:
                if relationship["valid_from"] and relationship["valid_to"]:
                    if datetime.fromisoformat(relationship["valid_from"]) > datetime.fromisoformat(relationship["valid_to"]):
                        diagnostics.append({"code": "invalid_time_range", "severity": "error", "relationship_id": relationship["id"]})
            except ValueError:
                diagnostics.append({"code": "invalid_time_range", "severity": "error", "relationship_id": relationship["id"]})
            if not relationship["evidence"]:
                diagnostics.append({
                    "code": "insufficient_evidence",
                    "severity": "info",
                    "message": "Relationship has no source evidence yet.",
                    "relationship_id": relationship["id"],
                })
            if specification["direction"] == "symmetric":
                pair = (relation_type, relationship["source_entity_id"], relationship["target_entity_id"])
                reverse = (relation_type, relationship["target_entity_id"], relationship["source_entity_id"])
                if reverse in seen_symmetric:
                    diagnostics.append({
                        "code": "duplicate_symmetric_relationship",
                        "severity": "warning",
                        "relationship_id": relationship["id"],
                    })
                seen_symmetric.add(pair)
        return diagnostics

    def create_proposal(
        self,
        *,
        kind: str,
        payload: Mapping[str, Any],
        source_revision: str | None = None,
        before: Mapping[str, Any] | None = None,
        after: Mapping[str, Any] | None = None,
        affected: Mapping[str, Any] | None = None,
        conflicts: Iterable[Mapping[str, Any]] | None = None,
        risks: Iterable[Mapping[str, Any]] | None = None,
        source_fingerprint: str = "",
        idempotency_key: str = "",
        commit_message: str = "",
        actor: str = "author",
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        kind = self._required_text(kind, "kind")
        source_revision = self._required_text(source_revision, "source_revision")
        proposal_id = self._new_id("proposal")
        payload_hash = hashlib.sha256(
            json.dumps(dict(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        idempotency_key = str(idempotency_key or "").strip()
        now = _now()
        with self._connect() as connection:
            if idempotency_key:
                previous = connection.execute(
                    "SELECT * FROM proposals WHERE project_id = ? AND idempotency_key = ?",
                    (self.project_id, idempotency_key),
                ).fetchone()
                if previous is not None:
                    if str(previous["payload_hash"] or "") != payload_hash:
                        raise StoryStateError("proposal idempotency conflict")
                    return self._proposal(previous)
            connection.execute(
                """
                INSERT INTO proposals
                (id, project_id, kind, payload_json, status, source_revision,
                 payload_hash, before_json, after_json, affected_json, conflicts_json,
                 risks_json, source_fingerprint, idempotency_key, commit_message,
                 actor, operation_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    proposal_id,
                    self.project_id,
                    kind,
                    json.dumps(dict(payload), ensure_ascii=False),
                    source_revision,
                    payload_hash,
                    json.dumps(dict(before or {}), ensure_ascii=False),
                    json.dumps(dict(after or {}), ensure_ascii=False),
                    json.dumps(dict(affected or {}), ensure_ascii=False),
                    json.dumps(list(conflicts or []), ensure_ascii=False),
                    json.dumps(list(risks or []), ensure_ascii=False),
                    str(source_fingerprint or ""),
                    idempotency_key,
                    str(commit_message or "").strip(),
                    str(actor or "author").strip() or "author",
                    operation_id,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
        return self._proposal(row)

    def list_proposals(self, *, status: str | None = None) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if status:
            if status not in PROPOSAL_STATUSES:
                raise StoryStateError(f"unsupported proposal status: {status}")
            clauses.append("status = ?")
            params.append(status)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM proposals WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC, id DESC",
                params,
            ).fetchall()
        return [self._proposal(row) for row in rows]

    def get_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM proposals WHERE id = ? AND project_id = ?",
                (str(proposal_id), self.project_id),
            ).fetchone()
        return self._proposal(row) if row else None

    def set_proposal_status(self, proposal_id: str, status: str) -> dict[str, Any]:
        if status not in PROPOSAL_STATUSES:
            raise StoryStateError(f"unsupported proposal status: {status}")
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE proposals SET status = ?, updated_at = ?
                WHERE id = ? AND project_id = ?
                """,
                (status, _now(), proposal_id, self.project_id),
            )
            row = connection.execute(
                "SELECT * FROM proposals WHERE id = ? AND project_id = ?",
                (proposal_id, self.project_id),
            ).fetchone()
        if row is None:
            raise StoryStateError("proposal not found")
        return self._proposal(row)

    @staticmethod
    def _commit(row: sqlite3.Row, *, include_snapshot: bool = False) -> dict[str, Any]:
        item = dict(row)
        snapshot_json = item.pop("snapshot_json", None)
        if include_snapshot and snapshot_json is not None:
            try:
                snapshot = json.loads(snapshot_json)
            except (json.JSONDecodeError, TypeError, RecursionError) as exc:
                raise StoryStateError("commit snapshot is corrupt") from exc
            if not isinstance(snapshot, dict):
                raise StoryStateError("commit snapshot is corrupt")
            item["snapshot"] = snapshot
        return item

    @staticmethod
    def _table_exists(connection: sqlite3.Connection, table: str) -> bool:
        return connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone() is not None

    def _workflow_snapshot_rows(self, table: str) -> list[dict[str, Any]]:
        """Read optional review/job tables without making them core schema."""
        json_fields = {
            "story_audits": ("report_json", "report"),
            "story_findings": ("source_json", "source"),
            "story_jobs": ("input_json", "input", "result_json", "result", "error_json", "error"),
            "story_job_events": ("payload_json", "payload"),
        }
        with self._connect() as connection:
            if not self._table_exists(connection, table):
                return []
            if table == "story_job_events":
                rows = connection.execute(
                    "SELECT * FROM story_job_events WHERE project_id = ? ORDER BY job_id, seq",
                    (self.project_id,),
                ).fetchall()
            else:
                rows = connection.execute(
                    f"SELECT * FROM {table} WHERE project_id = ? ORDER BY rowid",
                    (self.project_id,),
                ).fetchall()
        result: list[dict[str, Any]] = []
        fields = json_fields.get(table, ())
        for row in rows:
            item = dict(row)
            for index in range(0, len(fields), 2):
                raw_field, public_field = fields[index], fields[index + 1]
                raw_value = item.pop(raw_field, None)
                item[public_field] = _json_value(raw_value, None)
            if table == "story_proposal_meta":
                item["id"] = item.get("proposal_id")
            elif table == "story_job_events":
                item["id"] = f"{item.get('job_id')}:{item.get('seq')}"
            result.append(item)
        return result

    def _restore_workflow_rows(
        self,
        connection: sqlite3.Connection,
        snapshot: Mapping[str, Any],
        *,
        entity_ids: set[str],
        chapter_ids: set[str],
        revision_ids: set[str],
        proposal_ids: set[str],
    ) -> None:
        """Restore optional review/job state inside the caller's transaction."""
        tables = (
            "story_waivers",
            "story_findings",
            "story_audits",
            "story_proposal_meta",
            "story_job_events",
            "story_jobs",
            "story_review_idempotency",
            "story_job_idempotency",
        )
        for table in tables:
            if self._table_exists(connection, table):
                connection.execute(f"DELETE FROM {table} WHERE project_id = ?", (self.project_id,))

        audits = snapshot.get("audits", []) or []
        audit_ids: set[str] = set()
        if self._table_exists(connection, "story_audits"):
            for audit in audits:
                if audit.get("project_id") != self.project_id:
                    raise StoryStateError("commit contains a cross-project audit")
                audit_id = self._required_text(audit.get("id"), "audit.id")
                if audit.get("chapter_id") not in chapter_ids or audit.get("chapter_revision_id") not in revision_ids:
                    raise StoryStateError("commit contains a dangling audit reference")
                audit_ids.add(audit_id)
                connection.execute(
                    """
                    INSERT INTO story_audits
                    (id, project_id, chapter_id, chapter_revision_id, input_fingerprint,
                     rule_version, status, report_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        audit_id,
                        self.project_id,
                        audit["chapter_id"],
                        audit["chapter_revision_id"],
                        str(audit.get("input_fingerprint") or ""),
                        str(audit.get("rule_version") or "deterministic-v1"),
                        str(audit.get("status") or "unverified"),
                        json.dumps(audit.get("report") or {}, ensure_ascii=False),
                        audit.get("created_at", _now()),
                        audit.get("updated_at", _now()),
                    ),
                )

        finding_ids: set[str] = set()
        findings = snapshot.get("findings", []) or []
        if self._table_exists(connection, "story_findings"):
            for finding in findings:
                if finding.get("project_id") != self.project_id or finding.get("audit_id") not in audit_ids:
                    raise StoryStateError("commit contains a dangling finding reference")
                finding_id = self._required_text(finding.get("id"), "finding.id")
                finding_ids.add(finding_id)
                connection.execute(
                    """
                    INSERT INTO story_findings
                    (id, project_id, audit_id, rule_id, rule_version, severity,
                     message, source_json, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        finding_id,
                        self.project_id,
                        finding["audit_id"],
                        self._required_text(finding.get("rule_id"), "finding.rule_id"),
                        str(finding.get("rule_version") or "deterministic-v1"),
                        str(finding.get("severity") or "info"),
                        self._required_text(finding.get("message"), "finding.message"),
                        json.dumps(finding.get("source") or {}, ensure_ascii=False),
                        str(finding.get("status") or "active"),
                        finding.get("created_at", _now()),
                        finding.get("updated_at", _now()),
                    ),
                )

        waivers = snapshot.get("waivers", []) or []
        if self._table_exists(connection, "story_waivers"):
            for waiver in waivers:
                if (
                    waiver.get("project_id") != self.project_id
                    or waiver.get("audit_id") not in audit_ids
                    or waiver.get("finding_id") not in finding_ids
                ):
                    raise StoryStateError("commit contains a dangling waiver reference")
                connection.execute(
                    """
                    INSERT INTO story_waivers
                    (id, project_id, finding_id, audit_id, input_fingerprint,
                     scope, reason, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        self._required_text(waiver.get("id"), "waiver.id"),
                        self.project_id,
                        waiver["finding_id"],
                        waiver["audit_id"],
                        str(waiver.get("input_fingerprint") or ""),
                        str(waiver.get("scope") or "chapter"),
                        self._required_text(waiver.get("reason"), "waiver.reason"),
                        waiver.get("created_at", _now()),
                    ),
                )

        proposal_meta = snapshot.get("proposal_meta", []) or []
        if self._table_exists(connection, "story_proposal_meta"):
            for meta in proposal_meta:
                if meta.get("project_id") != self.project_id or meta.get("proposal_id") not in proposal_ids:
                    raise StoryStateError("commit contains a dangling proposal metadata reference")
                connection.execute(
                    """
                    INSERT INTO story_proposal_meta
                    (proposal_id, project_id, task, input_fingerprint,
                     chapter_revision_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        meta["proposal_id"],
                        self.project_id,
                        str(meta.get("task") or "canon-proposal"),
                        str(meta.get("input_fingerprint") or ""),
                        meta.get("chapter_revision_id"),
                        meta.get("created_at", _now()),
                    ),
                )

        jobs = snapshot.get("jobs", []) or []
        job_ids: set[str] = set()
        if self._table_exists(connection, "story_jobs"):
            for job in jobs:
                if job.get("project_id") != self.project_id:
                    raise StoryStateError("commit contains a cross-project job")
                if job.get("chapter_id") and job.get("chapter_id") not in chapter_ids:
                    raise StoryStateError("commit contains a dangling job chapter")
                if job.get("chapter_revision_id") and job.get("chapter_revision_id") not in revision_ids:
                    raise StoryStateError("commit contains a dangling job revision")
                job_id = self._required_text(job.get("id"), "job.id")
                job_ids.add(job_id)
                status = str(job.get("status") or "queued")
                error = job.get("error")
                if status in {"queued", "running"}:
                    status = "outcome_unknown"
                    error = {"code": "recovery_required", "reason": "commit_restore"}
                connection.execute(
                    """
                    INSERT INTO story_jobs
                    (id, project_id, task, status, input_json, input_fingerprint,
                     chapter_id, chapter_revision_id, story_commit_id, attempt,
                     worker_id, lease_token, lease_expires_at, result_json, error_json,
                     created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        self.project_id,
                        self._required_text(job.get("task"), "job.task"),
                        status,
                        json.dumps(job.get("input") or {}, ensure_ascii=False),
                        str(job.get("input_fingerprint") or ""),
                        job.get("chapter_id"),
                        job.get("chapter_revision_id"),
                        job.get("story_commit_id"),
                        int(job.get("attempt", 1)),
                        json.dumps(job.get("result"), ensure_ascii=False) if job.get("result") is not None else None,
                        json.dumps(error, ensure_ascii=False) if error is not None else None,
                        job.get("created_at", _now()),
                        job.get("updated_at", _now()),
                    ),
                )

        events = snapshot.get("job_events", []) or []
        if self._table_exists(connection, "story_job_events"):
            for event in events:
                if event.get("project_id") != self.project_id or event.get("job_id") not in job_ids:
                    raise StoryStateError("commit contains a dangling job event")
                connection.execute(
                    """
                    INSERT INTO story_job_events
                    (job_id, seq, project_id, event_type, payload_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event["job_id"],
                        int(event.get("seq", 0)),
                        self.project_id,
                        self._required_text(event.get("event_type"), "job_event.event_type"),
                        json.dumps(event.get("payload") or {}, ensure_ascii=False),
                        event.get("created_at", _now()),
                    ),
                )

    def _story_snapshot(self) -> dict[str, Any]:
        chapters = self.list_chapters()
        # Narrative tables are additive and initialized lazily so existing
        # vaults remain readable.  Once present, they are part of every Story
        # Commit just like chapters, jobs, and review findings.
        from .story_narrative import NarrativeStore

        narrative = NarrativeStore(self).snapshot()
        return {
            "project": self.get_project(),
            "entities": self.list_entities(status=None),
            "relationships": self.list_relationships(),
            "proposals": self.list_proposals(),
            "chapters": chapters,
            "chapter_revisions": [
                revision
                for chapter in chapters
                for revision in self.list_chapter_revisions(chapter["id"])
            ],
            "facts": self.list_facts(),
            "threads": self.list_threads(),
            "audits": self._workflow_snapshot_rows("story_audits"),
            "findings": self._workflow_snapshot_rows("story_findings"),
            "waivers": self._workflow_snapshot_rows("story_waivers"),
            "proposal_meta": self._workflow_snapshot_rows("story_proposal_meta"),
            "jobs": self._workflow_snapshot_rows("story_jobs"),
            "job_events": self._workflow_snapshot_rows("story_job_events"),
            # K02 的导航投影也进提交历史：目录与引用被改动 must 在作者的历史视图里看得见，
            # 也要能随一次恢复一起回来 —— 否则恢复正典会把目录拖回一个不存在的形状。
            "catalogs": self.list_catalogs(),
            "catalog_members": self._all_catalog_members(),
            # K03 §4.2：故事位置与关系阶段同样进提交历史 —— 恢复不能把多阶段压回一条当前值。
            "positions": self.list_positions(),
            "position_edges": self._all_position_edges(),
            "relationship_episodes": self._all_relationship_episodes(),
            "events": self._all_events(),
            "thread_nodes": self._all_thread_nodes(),
            # K04 §4.3：认知与披露也是正典的一部分，恢复时不能把人物的信念抹成"没人知道"。
            "cognitions": self._all_cognitions(),
            "disclosures": self._all_disclosures(),
            # DEC-007：作者点过的 POV 名单也是正典的一部分 —— 恢复把许可抹掉，等于在作者
            # 没动手的情况下把某个人物从"能看这批材料的人"里拿出去。
            "visibility_grants": self._all_visibility_grants(),
            # V08：形象图的挂靠同样是正典（谁挂着哪张图），恢复不能把它抹成空槽。
            "assets": self._all_assets(),
            "narrative": narrative,
        }

    def create_commit(self, *, message: str, author: str = "author") -> dict[str, Any]:
        message = self._required_text(message, "message")
        author = self._required_text(author, "author")
        snapshot = self._story_snapshot()
        now = _now()
        with self._connect() as connection:
            parent = connection.execute(
                """
                SELECT id FROM story_commits
                WHERE project_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT 1
                """,
                (self.project_id,),
            ).fetchone()
            commit_id = self._new_id("commit")
            connection.execute(
                """
                INSERT INTO story_commits
                (id, project_id, message, author, parent_id, snapshot_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    commit_id,
                    self.project_id,
                    message,
                    author,
                    parent["id"] if parent else None,
                    json.dumps(snapshot, ensure_ascii=False),
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM story_commits WHERE id = ? AND project_id = ?",
                (commit_id, self.project_id),
            ).fetchone()
        return self._commit(row)  # type: ignore[arg-type]

    def get_commit(self, commit_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_commits WHERE id = ? AND project_id = ?",
                (commit_id, self.project_id),
            ).fetchone()
        return self._commit(row, include_snapshot=True) if row else None

    @staticmethod
    def _diff_collection(
        before: Iterable[Mapping[str, Any]],
        after: Iterable[Mapping[str, Any]],
    ) -> dict[str, list[dict[str, Any]]]:
        before_by_id = {item.get("id"): dict(item) for item in before if item.get("id")}
        after_by_id = {item.get("id"): dict(item) for item in after if item.get("id")}
        added = [after_by_id[item_id] for item_id in sorted(set(after_by_id) - set(before_by_id))]
        removed = [before_by_id[item_id] for item_id in sorted(set(before_by_id) - set(after_by_id))]
        changed = [
            {"id": item_id, "before": before_by_id[item_id], "after": after_by_id[item_id]}
            for item_id in sorted(set(before_by_id) & set(after_by_id))
            if before_by_id[item_id] != after_by_id[item_id]
        ]
        return {"added": added, "removed": removed, "changed": changed}

    def diff_commit(
        self,
        base_commit_id: str,
        *,
        target_commit_id: str | None = None,
    ) -> dict[str, Any]:
        """Return a read-only Story Control diff against a checkpoint or current state."""
        base = self.get_commit(base_commit_id)
        if base is None:
            raise StoryStateError("base commit not found")
        base_snapshot = base.get("snapshot") or {}
        if (base_snapshot.get("project") or {}).get("id") != self.project_id:
            raise StoryStateError("commit belongs to another project")

        if target_commit_id is None:
            target_snapshot = self._story_snapshot()
        else:
            target = self.get_commit(target_commit_id)
            if target is None:
                raise StoryStateError("target commit not found")
            target_snapshot = target.get("snapshot") or {}
            if (target_snapshot.get("project") or {}).get("id") != self.project_id:
                raise StoryStateError("commit belongs to another project")

        before_project = base_snapshot.get("project") or {}
        after_project = target_snapshot.get("project") or {}
        return {
            "project_id": self.project_id,
            "base_commit_id": base_commit_id,
            "target_commit_id": target_commit_id,
            "project_changed": before_project != after_project,
            "entities": self._diff_collection(
                base_snapshot.get("entities", []), target_snapshot.get("entities", [])
            ),
            "relationships": self._diff_collection(
                base_snapshot.get("relationships", []), target_snapshot.get("relationships", [])
            ),
            "proposals": self._diff_collection(
                base_snapshot.get("proposals", []), target_snapshot.get("proposals", [])
            ),
            "chapters": self._diff_collection(
                base_snapshot.get("chapters", []), target_snapshot.get("chapters", [])
            ),
            "chapter_revisions": self._diff_collection(
                base_snapshot.get("chapter_revisions", []),
                target_snapshot.get("chapter_revisions", []),
            ),
            "facts": self._diff_collection(
                base_snapshot.get("facts", []), target_snapshot.get("facts", [])
            ),
            "threads": self._diff_collection(
                base_snapshot.get("threads", []), target_snapshot.get("threads", [])
            ),
            "audits": self._diff_collection(
                base_snapshot.get("audits", []), target_snapshot.get("audits", [])
            ),
            "findings": self._diff_collection(
                base_snapshot.get("findings", []), target_snapshot.get("findings", [])
            ),
            "waivers": self._diff_collection(
                base_snapshot.get("waivers", []), target_snapshot.get("waivers", [])
            ),
            "proposal_meta": self._diff_collection(
                base_snapshot.get("proposal_meta", []), target_snapshot.get("proposal_meta", [])
            ),
            "jobs": self._diff_collection(
                base_snapshot.get("jobs", []), target_snapshot.get("jobs", [])
            ),
            "job_events": self._diff_collection(
                base_snapshot.get("job_events", []), target_snapshot.get("job_events", [])
            ),
            "catalogs": self._diff_collection(
                base_snapshot.get("catalogs", []), target_snapshot.get("catalogs", [])
            ),
            "catalog_members": self._diff_collection(
                base_snapshot.get("catalog_members", []), target_snapshot.get("catalog_members", [])
            ),
            "positions": self._diff_collection(
                base_snapshot.get("positions", []), target_snapshot.get("positions", [])
            ),
            "position_edges": self._diff_collection(
                base_snapshot.get("position_edges", []), target_snapshot.get("position_edges", [])
            ),
            "relationship_episodes": self._diff_collection(
                base_snapshot.get("relationship_episodes", []),
                target_snapshot.get("relationship_episodes", []),
            ),
            "events": self._diff_collection(
                base_snapshot.get("events", []), target_snapshot.get("events", [])
            ),
            "thread_nodes": self._diff_collection(
                base_snapshot.get("thread_nodes", []), target_snapshot.get("thread_nodes", [])
            ),
            "cognitions": self._diff_collection(
                base_snapshot.get("cognitions", []), target_snapshot.get("cognitions", [])
            ),
            "disclosures": self._diff_collection(
                base_snapshot.get("disclosures", []), target_snapshot.get("disclosures", [])
            ),
            # 许可的增减是作者动过手的那一格：历史视图看不见就等于漏了一整类变更
            "visibility_grants": self._diff_collection(
                base_snapshot.get("visibility_grants", []),
                target_snapshot.get("visibility_grants", []),
            ),
            "assets": self._diff_collection(
                base_snapshot.get("assets", []), target_snapshot.get("assets", [])
            ),            "card_sets": self._diff_collection(
                (base_snapshot.get("narrative") or {}).get("card_sets", []),
                (target_snapshot.get("narrative") or {}).get("card_sets", []),
            ),
            "story_cards": self._diff_collection(
                (base_snapshot.get("narrative") or {}).get("story_cards", []),
                (target_snapshot.get("narrative") or {}).get("story_cards", []),
            ),
            "narrative_runs": self._diff_collection(
                (base_snapshot.get("narrative") or {}).get("narrative_runs", []),
                (target_snapshot.get("narrative") or {}).get("narrative_runs", []),
            ),
            "draft_candidates": self._diff_collection(
                (base_snapshot.get("narrative") or {}).get("draft_candidates", []),
                (target_snapshot.get("narrative") or {}).get("draft_candidates", []),
            ),
            "setting_candidates": self._diff_collection(
                (base_snapshot.get("narrative") or {}).get("setting_candidates", []),
                (target_snapshot.get("narrative") or {}).get("setting_candidates", []),
            ),
            "delivery_artifacts": self._diff_collection(
                (base_snapshot.get("narrative") or {}).get("delivery_artifacts", []),
                (target_snapshot.get("narrative") or {}).get("delivery_artifacts", []),
            ),
        }

    def list_commits(self, *, limit: int = 50) -> list[dict[str, Any]]:
        if not isinstance(limit, int) or not 1 <= limit <= 200:
            raise StoryStateError("limit must be between 1 and 200")
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, project_id, message, author, parent_id, created_at
                FROM story_commits
                WHERE project_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (self.project_id, limit),
            ).fetchall()
        return [self._commit(row) for row in rows]

    def restore_commit(self, commit_id: str, *, message: str | None = None) -> dict[str, Any]:
        target = self.get_commit(commit_id)
        if target is None:
            raise StoryStateError("commit not found")
        snapshot = target.get("snapshot") or {}
        project = snapshot.get("project") or {}
        if project.get("id") != self.project_id:
            raise StoryStateError("commit belongs to another project")

        from .story_narrative import NarrativeStore

        narrative = NarrativeStore(self)
        checkpoint = self.create_commit(message=f"Checkpoint before restoring {commit_id}")
        try:
            with self._connect() as connection:
                connection.execute(
                    "UPDATE projects SET name = ?, description = ?, updated_at = ? WHERE id = ?",
                    (
                        self._required_text(project.get("name"), "project.name"),
                        str(project.get("description") or ""),
                        _now(),
                        self.project_id,
                    ),
                )
                # Remove dependent state before entities.  The explicit order
                # keeps restores valid even when foreign-key enforcement is
                # enabled on a database created by a later schema version.
                # K03：阶段先于关系、边先于位置 —— 关系一删，挂在它身上的阶段就没有归属了。
                connection.execute("DELETE FROM story_cognitions WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM story_disclosures WHERE project_id = ?", (self.project_id,))
                # V08：挂靠没有指向实体的外键（record_type/record_id 是间接引用），不显式清就会留下来
                # 指向一次恢复后已不存在的记录。
                connection.execute("DELETE FROM story_assets WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM story_thread_nodes WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM story_events WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM relationship_episodes WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM story_position_edges WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM story_positions WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM facts WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM relationships WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM threads WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM chapter_revisions WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM chapters WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM entities WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM proposals WHERE project_id = ?", (self.project_id,))
                # 导航投影先清后建：引用先于目录（目录有自引用外键，父在子之前回来）。
                connection.execute("DELETE FROM story_catalog_members WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM story_catalogs WHERE project_id = ?", (self.project_id,))

                entity_ids: set[str] = set()
                for entity in snapshot.get("entities", []):
                    if entity.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project entity")
                    entity_ids.add(self._required_text(entity.get("id"), "entity.id"))
                    connection.execute(
                        """
                        INSERT INTO entities
                        (id, project_id, kind, name, summary, aliases_json, status,
                         metadata_json, revision_id, source_stamp, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            entity["id"], self.project_id, entity["kind"], entity["name"],
                            entity.get("summary", ""), json.dumps(entity.get("aliases", []), ensure_ascii=False),
                            entity.get("status", "active"), json.dumps(entity.get("metadata", {}), ensure_ascii=False),
                            self._new_id("rev"), entity.get("source_stamp"),
                            entity.get("created_at", _now()), entity.get("updated_at", _now()),
                        ),
                    )

                chapter_ids: set[str] = set()
                for chapter in snapshot.get("chapters", []):
                    if chapter.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project chapter")
                    chapter_id = self._required_text(chapter.get("id"), "chapter.id")
                    chapter_ids.add(chapter_id)
                    pov_entity_id = chapter.get("pov_entity_id")
                    if pov_entity_id is not None and pov_entity_id not in entity_ids:
                        raise StoryStateError("commit contains a dangling chapter POV endpoint")
                    participants = self._normalize_entity_ids(
                        chapter.get("participant_entity_ids", []), "participant_entity_id"
                    )
                    if not set(participants).issubset(entity_ids):
                        raise StoryStateError("commit contains a dangling chapter participant endpoint")
                    connection.execute(
                        """
                        INSERT INTO chapters
                        (id, project_id, note_path, title, status, pov_entity_id,
                         participant_entity_ids_json, contract_json, current_revision_id,
                         content_hash, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            chapter_id,
                            self.project_id,
                            self._required_text(chapter.get("note_path"), "chapter.note_path"),
                            self._required_text(chapter.get("title"), "chapter.title"),
                            chapter.get("status", "planned"),
                            pov_entity_id,
                            json.dumps(participants, ensure_ascii=False),
                            json.dumps(chapter.get("contract", {}), ensure_ascii=False),
                            self._required_text(
                                chapter.get("current_revision_id"),
                                "chapter.current_revision_id",
                            ),
                            str(chapter.get("content_hash") or ""),
                            chapter.get("created_at", _now()),
                            chapter.get("updated_at", _now()),
                        ),
                    )

                revision_ids: set[str] = set()
                for revision in snapshot.get("chapter_revisions", []):
                    if revision.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project chapter revision")
                    if revision.get("chapter_id") not in chapter_ids:
                        raise StoryStateError("commit contains a dangling chapter revision")
                    revision_ids.add(self._required_text(revision.get("id"), "chapter_revision.id"))
                    connection.execute(
                        """
                        INSERT INTO chapter_revisions
                        (id, chapter_id, project_id, base_revision_id, content_hash,
                         content_length, author, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            self._required_text(revision.get("id"), "chapter_revision.id"),
                            revision["chapter_id"],
                            self.project_id,
                            revision.get("base_revision_id"),
                            str(revision.get("content_hash") or ""),
                            int(revision.get("content_length", 0)),
                            self._required_text(revision.get("author", "author"), "chapter_revision.author"),
                            revision.get("created_at", _now()),
                        ),
                    )

                for fact in snapshot.get("facts", []):
                    if fact.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project fact")
                    if fact.get("subject_entity_id") not in entity_ids:
                        raise StoryStateError("commit contains a dangling fact subject")
                    object_entity_id = fact.get("object_entity_id")
                    if object_entity_id is not None and object_entity_id not in entity_ids:
                        raise StoryStateError("commit contains a dangling fact object")
                    if object_entity_id is None and not str(fact.get("object_value") or "").strip():
                        raise StoryStateError("commit contains a fact without an object")
                    connection.execute(
                        """
                        INSERT INTO facts
                        (id, project_id, subject_entity_id, predicate, object_entity_id,
                         object_value, status, evidence_json, valid_from, valid_to, source,
                         confidence, revision_id, source_stamp, notes, metadata_json, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            self._required_text(fact.get("id"), "fact.id"),
                            self.project_id,
                            fact["subject_entity_id"],
                            self._required_text(fact.get("predicate"), "fact.predicate"),
                            object_entity_id,
                            str(fact.get("object_value") or "").strip() or None,
                            fact.get("status", "active"),
                            json.dumps(fact.get("evidence", []), ensure_ascii=False),
                            fact.get("valid_from"),
                            fact.get("valid_to"),
                            fact.get("source", "author"),
                            fact.get("confidence", "confirmed"),
                            self._new_id("rev"),
                            fact.get("source_stamp", fact.get("revision_id", "initial")),
                            str(fact.get("notes") or ""),
                            json.dumps(fact.get("metadata", {}), ensure_ascii=False),
                            fact.get("created_at", _now()),
                            fact.get("updated_at", _now()),
                        ),
                    )

                for relationship in snapshot.get("relationships", []):
                    if relationship.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project relationship")
                    if relationship.get("source_entity_id") not in entity_ids or relationship.get("target_entity_id") not in entity_ids:
                        raise StoryStateError("commit contains a dangling relationship endpoint")
                    connection.execute(
                        """
                        INSERT INTO relationships
                        (id, project_id, source_entity_id, target_entity_id, relation_type,
                         direction, status, evidence_json, valid_from, valid_to, visibility,
                         source, confidence, revision_id, source_stamp, notes, metadata_json, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            relationship["id"], self.project_id, relationship["source_entity_id"],
                            relationship["target_entity_id"], relationship["relation_type"],
                            relationship.get("direction", "directed"), relationship.get("status", "active"),
                            json.dumps(relationship.get("evidence", []), ensure_ascii=False),
                            relationship.get("valid_from"), relationship.get("valid_to"),
                            relationship.get("visibility", "public"), relationship.get("source", "author"),
                            relationship.get("confidence", "confirmed"), self._new_id("rev"),
                            relationship.get("source_stamp", relationship.get("revision_id", "initial")),
                            relationship.get("notes", ""),
                            json.dumps(relationship.get("metadata", {}), ensure_ascii=False),
                            relationship.get("created_at", _now()),
                            relationship.get("updated_at", _now()),
                        ),
                    )

                for thread in snapshot.get("threads", []):
                    if thread.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project thread")
                    thread_entity_ids = self._normalize_entity_ids(
                        thread.get("entity_ids", []), "entity_id"
                    )
                    thread_chapter_ids = self._normalize_entity_ids(
                        thread.get("chapter_ids", []), "chapter_id"
                    )
                    if not set(thread_entity_ids).issubset(entity_ids):
                        raise StoryStateError("commit contains a dangling thread entity")
                    if not set(thread_chapter_ids).issubset(chapter_ids):
                        raise StoryStateError("commit contains a dangling thread chapter")
                    connection.execute(
                        """
                        INSERT INTO threads
                        (id, project_id, title, summary, status, entity_ids_json,
                         chapter_ids_json, revision_id, source_stamp, metadata_json, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            self._required_text(thread.get("id"), "thread.id"),
                            self.project_id,
                            self._required_text(thread.get("title"), "thread.title"),
                            str(thread.get("summary") or ""),
                            thread.get("status", "open"),
                            json.dumps(thread_entity_ids, ensure_ascii=False),
                            json.dumps(thread_chapter_ids, ensure_ascii=False),
                            self._new_id("rev"),
                            thread.get("source_stamp", thread.get("revision_id", "initial")),
                            json.dumps(thread.get("metadata", {}), ensure_ascii=False),
                            thread.get("created_at", _now()),
                            thread.get("updated_at", _now()),
                        ),
                    )

                proposal_ids: set[str] = set()
                for proposal in snapshot.get("proposals", []):
                    if proposal.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project proposal")
                    proposal_ids.add(self._required_text(proposal.get("id"), "proposal.id"))
                    connection.execute(
                        """
                        INSERT INTO proposals
                        (id, project_id, kind, payload_json, status, source_revision,
                         payload_hash, before_json, after_json, affected_json, conflicts_json,
                         risks_json, source_fingerprint, idempotency_key, commit_message,
                         actor, operation_id, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            proposal["id"], self.project_id, proposal["kind"],
                            json.dumps(proposal.get("payload", {}), ensure_ascii=False),
                            proposal.get("status", "pending"), proposal.get("source_revision"),
                            proposal.get("payload_hash", ""),
                            json.dumps(proposal.get("before", {}), ensure_ascii=False),
                            json.dumps(proposal.get("after", {}), ensure_ascii=False),
                            json.dumps(proposal.get("affected", {}), ensure_ascii=False),
                            json.dumps(proposal.get("conflicts", []), ensure_ascii=False),
                            json.dumps(proposal.get("risks", []), ensure_ascii=False),
                            proposal.get("source_fingerprint", ""),
                            proposal.get("idempotency_key", ""),
                            proposal.get("commit_message", ""),
                            proposal.get("actor", "author"),
                            proposal.get("operation_id"),
                            proposal.get("created_at", _now()), proposal.get("updated_at", _now()),
                        ),
                    )

                self._restore_workflow_rows(
                    connection,
                    snapshot,
                    entity_ids=entity_ids,
                    chapter_ids=chapter_ids,
                    revision_ids=revision_ids,
                    proposal_ids=proposal_ids,
                )
                narrative.restore_snapshot(connection, snapshot.get("narrative"))
                self._restore_catalog_rows(connection, snapshot)
                self._restore_story_phase_rows(connection, snapshot)
                self._restore_cognition_rows(connection, snapshot)
                self._restore_visibility_grant_rows(connection, snapshot)
                self._restore_asset_rows(connection, snapshot)
        except (KeyError, sqlite3.IntegrityError) as exc:
            raise StoryStateError("commit restore failed; current state was not published") from exc

        restored_commit = self.create_commit(message=message or f"Restore {commit_id}")
        return {
            "restored_from": commit_id,
            "checkpoint": checkpoint,
            "commit": restored_commit,
        }
