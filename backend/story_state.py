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
import zlib
import tempfile
import threading
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from .agent_database import TimedConnection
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
from . import story_commit_protocol
from . import story_blueprint_service
from . import story_entities_repository
from . import story_catalog_repository
from . import story_fact_repository
from . import story_event_repository
from . import story_chapter_repository
from . import story_thread_repository
from . import story_relationship_repository
from . import story_relationship_validation
from . import story_relation_type_repository
from . import story_relation_type_rules
from . import story_world_rule_ownership
from . import story_entity_profile_repository
from . import story_world_rule_profile_repository
from . import story_world_profile_repository
from . import story_organization_profile_repository
from . import story_faction_profile_repository
from . import story_place_profile_repository
from . import story_term_profile_repository
from . import story_object_profile_repository
from . import story_position_repository
from . import story_time_repository
from . import story_thread_node_repository
from . import story_cognition_repository
from . import story_scope_repository
from . import story_asset_repository
from . import story_project_repository
from . import story_commit_repository
from . import story_visibility_repository
from . import story_diagnostics_repository
from . import story_agent_memory_repository
from . import story_search_repository
from .story_state_base import (
    PROJECT_ID_RE,
    ENTITY_KINDS,
    ENTITY_STATUSES,
    STORY_ENTITY_NAME_MAX_CHARS,
    STORY_ENTITY_SUMMARY_MAX_CHARS,
    STORY_QUERY_MAX_CHARS,
    PROPOSAL_STATUSES,
    RELATION_STATUSES,
    RELATION_VISIBILITIES,
    RELATION_SOURCES,
    RELATION_CONFIDENCES,
    COGNITION_STANCES,
    COGNITION_STANCE_ALIASES,
    COGNITION_STANCE_EPISTEMICS,
    SCOPE_RECORD_TYPES,
    COGNITION_BEARING_RECORD_TYPES,
    VISIBILITY_CARRIER_TABLES,
    CHAPTER_STATUSES,
    FACT_STATUSES,
    THREAD_STATUSES,
    SCHEMA_NAME,
    SCHEMA_VERSION,
    RELATION_TYPES,
    RELATION_TYPE_ALIASES_BY_ID,
    _normalized_relation_key,
    RELATION_TYPE_ALIASES,
    canonical_relation_type,
    StoryStateError,
    StoryRevisionError,
    _now,
    _json_value,
    _pagination_window,
)
from .story_graph_projection import (
    build_neighborhood_response,
    build_scoped_graph_response,
    graph_scope_judgeables,
    neighborhood_adjacency_query,
)
from .schema_versions import AGENT_SCHEMA_VERSION, STORY_SCHEMA_VERSION
from .sqlite_support import open_readonly


# ``accepted`` means the author reviewed the proposal and staged it for the
# explicit Story Control commit. ``committed`` is the terminal state after the
# canonical mutation has actually been applied. Keeping those states separate
# prevents a review click from looking like a canon write.
# The compatibility facade re-exports timeline enums and delegates pure rule
# decisions to `story_timeline_rules`; persistence stays in this module.
# K04 §4.2：谁知道 / 相信 / 误解 / 怀疑，以及作者**显式写过**"他还不知道"。
# `unaware` 与"没有认知行"必须分开：后者是覆盖不足，前者是作者裁定过的事实，两者都不能当"已知"。
# 信念读法到"这一条材料此刻是什么性质"的映射（写给范围判定用）。
# 有类型的 record_ref 能指向哪些权威记录（K04 的认知与披露用这一张表）。
# §4.3 的原话是「**断言**认知与披露」：能被判"他不知道"的只有一条条断言。
# `entity` 与 `chapter` 是"故事讲谁、讲在哪"的载体 —— 给它们套认知轴等于要求作者为每个名词
# 各写一条"某人知道自己存在"。K06 把视角过滤翻到现役链上时实测到的形状就是：
# POV 生成包里连"本章视角人物自己的卡片"和"正在写的这一章"都被挡下，包被掏空。
# 载体仍然受披露轴与证据新鲜度约束，只是不参加"谁知道什么"这一判。
# `visibility` 这一列今天只长在 `relationships` 上（全库唯一的持久化可见性列，实测）。
# 判定与名单都按 (record_type, record_id) 走 ⇒ 别的记录类型以后要带可见性，扩这一处就够了，
# 不在判定里再抄一遍表名。

# The structured graph stores stable English IDs, while the author-facing
# documents and model responses are commonly written in Chinese. Keep the
# translation at the state boundary so the API, Agent tools, and Markdown
# synchronizer cannot drift into separate relation vocabularies.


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
        self.agent_db_path = self.state_dir / "agent.sqlite3"
        self.knowledge_db_path = self.state_dir / "knowledge.sqlite3"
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
        self._agent_store_lock = threading.RLock()
        self._agent_store_instance = None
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

                # Once split, validate the authoritative Agent file before any
                # Story DDL. Before split, validate the legacy Agent tables in
                # this file so the one-time copy never follows an unsupported
                # schema. Retained legacy tables are not revalidated afterward.
                agent_database = database.parent / "agent.sqlite3"
                if agent_database.is_file():
                    from .agent_store import AgentStore

                    agent_connection = open_readonly(agent_database, timeout=5)
                    try:
                        agent_tables = {
                            str(row[0])
                            for row in agent_connection.execute(
                                "SELECT name FROM sqlite_master WHERE type = 'table'"
                            ).fetchall()
                        }
                        if "agent_v2_schema_meta" in agent_tables:
                            columns = {
                                str(row[1])
                                for row in agent_connection.execute(
                                    'PRAGMA table_info("agent_v2_schema_meta")'
                                )
                            }
                            if not {"id", "schema_version"}.issubset(columns):
                                raise StoryStateError(
                                    "Agent schema metadata is invalid; refusing to modify this database"
                                )
                            row = agent_connection.execute(
                                "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
                            ).fetchone()
                            if row is None:
                                raise StoryStateError(
                                    "Agent schema metadata is incomplete; refusing to modify this database"
                                )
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
                        AgentStore._preflight_task_schema(agent_connection)
                    finally:
                        agent_connection.close()
                else:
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
                    from .agent_store import AgentStore

                    AgentStore._preflight_task_schema(connection)
            finally:
                connection.close()
        except StoryStateError:
            raise
        except sqlite3.DatabaseError as exc:
            raise StoryStateError(f"database schema preflight failed: {exc}") from exc

    def _open_connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, factory=_ClosingConnection, timeout=30.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def get_word_count_target(self) -> dict[str, int | None] | None:
        """全书字数目标（2026-11-24 创作者缺失功能 2）。"""
        from .word_count import get_word_count_target

        return get_word_count_target(self)

    def get_chapter_word_target(self, chapter_id: str) -> dict[str, int | None] | None:
        from .word_count import get_chapter_word_target

        return get_chapter_word_target(self, chapter_id)

    def set_chapter_word_target(self, chapter_id: str, *, words: int | None) -> dict[str, int | None] | None:
        from .word_count import set_chapter_word_target

        return set_chapter_word_target(self, chapter_id, words=words)

    def set_word_count_target(self, *, words: int | None, characters: int | None) -> None:
        """设/清全书字数目标。两个都传 `None` 就是清空。"""
        from .word_count import set_word_count_target

        set_word_count_target(self, words=words, characters=characters)

    def _open_agent_connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.agent_db_path, factory=_ClosingConnection, timeout=30.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA foreign_keys = ON")
        # 慢查询日志（2026-11-23 后端审计 P2-2）：`agent_v2_events` 98,590 行、
        # `agent.sqlite3` 392MB，此前没有任何 SQL 耗时埋点。包一层只观察，不改写结果。
        return TimedConnection(connection)

    def _remember_agent_store(self, store: Any) -> None:
        with self._agent_store_lock:
            if self._agent_store_instance is None:
                self._agent_store_instance = store

    def _agent_connect(self) -> sqlite3.Connection:
        with self._agent_store_lock:
            if self._agent_store_instance is None:
                from .agent_store import AgentStore

                self._agent_store_instance = AgentStore(self)
            store = self._agent_store_instance
        return store._connect()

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
                    publication_json TEXT NOT NULL DEFAULT '{}',
                    drafting_cadence_mode TEXT NOT NULL DEFAULT 'single_polish',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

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
                    -- 2026-11-28 审计事故：以前只存 hash，正文只在磁盘 —— 一次误写就永久丢失。
                    -- 现在每次修订都存下当时的正文，「历史版本」才真的能回去。
                    content TEXT NOT NULL DEFAULT '',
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
                    payoff_min_chapter INTEGER,
                    payoff_max_chapter INTEGER,
                    payoff_priority TEXT NOT NULL DEFAULT 'normal',
                    thread_kind TEXT NOT NULL DEFAULT 'plot',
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
                    snapshot_encoding TEXT NOT NULL DEFAULT 'json',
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

                /* 项目级虚构时间约定。位置标签仍由作者自由表达；这里声明历法、纪元和单位，
                   不把标签解析成可比较的故事顺序。 */
                CREATE TABLE IF NOT EXISTS story_time_settings (
                    project_id TEXT PRIMARY KEY,
                    calendar_name TEXT NOT NULL DEFAULT '',
                    era_name TEXT NOT NULL DEFAULT '',
                    smallest_unit TEXT NOT NULL DEFAULT '',
                    conventions_json TEXT NOT NULL DEFAULT '{}',
                    revision_id TEXT NOT NULL DEFAULT '1',
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                /* 资料维护工作流是可恢复的操作账本，不属于故事正典或 Story Commit。
                   manifest 保存启动时冻结的检查批次，revision 用于多窗口 CAS 更新。 */
                CREATE TABLE IF NOT EXISTS story_material_workflow_runs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK (kind IN ('full_audit', 'chapter_sync')),
                    status TEXT NOT NULL DEFAULT 'active',
                    title TEXT NOT NULL,
                    scope_json TEXT NOT NULL DEFAULT '{}',
                    manifest_json TEXT NOT NULL DEFAULT '[]',
                    revision INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_story_material_workflows_project_updated
                    ON story_material_workflow_runs(project_id, updated_at DESC, id);

                /* 对人物/设定字段的故事内状态变化单独留账；旧资料没有时点时不伪造历史。 */
                CREATE TABLE IF NOT EXISTS story_state_changes (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    field_kind TEXT NOT NULL CHECK (field_kind IN ('core', 'profile', 'extension')),
                    field_id TEXT NOT NULL,
                    effective_position_id TEXT NOT NULL,
                    before_json TEXT NOT NULL,
                    after_json TEXT NOT NULL,
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    source TEXT NOT NULL DEFAULT 'author',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
                    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE,
                    FOREIGN KEY(effective_position_id) REFERENCES story_positions(id) ON DELETE CASCADE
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

                CREATE TABLE IF NOT EXISTS story_entity_resources (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'item',
                    unit TEXT NOT NULL DEFAULT '',
                    initial_value TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(project_id, entity_id, name),
                    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS story_resource_deltas (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    chapter_id TEXT,
                    position_id TEXT,
                    delta_type TEXT NOT NULL DEFAULT 'set',
                    value_after TEXT NOT NULL DEFAULT '',
                    quantity_after INTEGER,
                    status_badge TEXT NOT NULL DEFAULT 'holding',
                    evidence_paragraph INTEGER,
                    note TEXT NOT NULL DEFAULT '',
                    commit_id TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(resource_id) REFERENCES story_entity_resources(id) ON DELETE CASCADE,
                    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_story_resource_deltas_entity
                    ON story_resource_deltas(project_id, entity_id, resource_id, created_at);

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

                /* 2026-12-11：提交不可变，标记只是指向它。项目内名字唯一。 */
                CREATE TABLE IF NOT EXISTS story_commit_tags (
                    project_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    commit_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (project_id, name)
                );

                CREATE INDEX IF NOT EXISTS idx_story_commit_tags_commit
                    ON story_commit_tags(project_id, commit_id);
                CREATE INDEX IF NOT EXISTS idx_story_catalogs_project_parent
                    ON story_catalogs(project_id, parent_id, position, id);
                CREATE INDEX IF NOT EXISTS idx_story_catalog_members_project_catalog
                    ON story_catalog_members(project_id, catalog_id, position, id);
                CREATE INDEX IF NOT EXISTS idx_story_positions_project_ordinal
                    ON story_positions(project_id, ordinal, id);
                CREATE INDEX IF NOT EXISTS idx_story_state_changes_project_entity_field
                    ON story_state_changes(project_id, entity_id, field_kind, field_id, effective_position_id, created_at);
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
            # 2026-12-11：记忆表搬到 agent.sqlite3 之后，story.sqlite3 里还留着旧的三张表。
            # 没有代码读它们；留着只会让"记忆到底在哪"变成要查两次的问题。
            for stale_table in (
                "agent_memory_items",
                "agent_memory_chunks",
                "agent_memory_events",
            ):
                if connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                    (stale_table,),
                ).fetchone():
                    connection.execute(f"DROP TABLE IF EXISTS {stale_table}")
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
            commit_columns = {row[1] for row in connection.execute("PRAGMA table_info(story_commits)")}
            if "snapshot_encoding" not in commit_columns:
                connection.execute(
                    "ALTER TABLE story_commits ADD COLUMN snapshot_encoding TEXT NOT NULL DEFAULT 'json'"
                )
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
            if "publication_json" not in project_columns:
                connection.execute(
                    "ALTER TABLE projects ADD COLUMN publication_json TEXT NOT NULL DEFAULT '{}'"
                )
            if "drafting_cadence_mode" not in project_columns:
                connection.execute(
                    "ALTER TABLE projects ADD COLUMN drafting_cadence_mode TEXT NOT NULL DEFAULT 'single_polish'"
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
            thread_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(threads)")
            }
            for column, definition in {
                "payoff_min_chapter": "INTEGER",
                "payoff_max_chapter": "INTEGER",
                "payoff_priority": "TEXT NOT NULL DEFAULT 'normal'",
                "thread_kind": "TEXT NOT NULL DEFAULT 'plot'",
            }.items():
                if column not in thread_columns:
                    connection.execute(f"ALTER TABLE threads ADD COLUMN {column} {definition}")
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
                SELECT r.id, r.project_id, r.status FROM relationships r
                WHERE NOT EXISTS (
                    SELECT 1 FROM relationship_episodes e WHERE e.relationship_id = r.id
                )
                """
            ).fetchall()
            for row in unphased:
                self._insert_legacy_relationship_episode(
                    connection,
                    str(row[0]),
                    str(row[2] or "active"),
                    project_id=str(row[1]),
                )

            self.migrated_voice_profile_count = initialize_extension_schema(connection).get(self.project_id, 0)
            from .project_onboarding import initialize_onboarding

            initialize_onboarding(connection)
            # P0-2：交付产物的路径以前存的是绝对路径，vault 一搬家就指向不存在的地方。
            # 放在 `initialize_extension_schema` 之后 —— `delivery_artifacts` 由它建。
            self._migrate_delivery_paths(connection)
            # 2026-11-28：`chapter_revisions` 加 `content` 列。老库没有这一列，
            # 补上之后历史修订的正文是空的（当时没存），但**新修订会存**。
            self._migrate_chapter_revision_content(connection)
            connection.execute(
                """
                INSERT INTO schema_meta (key, value)
                VALUES ('schema_version', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (str(SCHEMA_VERSION),),
            )

    def _migrate_chapter_revision_content(self, connection: sqlite3.Connection) -> None:
        """给 `chapter_revisions` 补 `content` 列（2026-11-28）。

        老库的修订只有 hash，正文当时没存 —— 补列之后那些行是空串，
        但**新修订会存**。不假装能补回历史正文：那需要 Agent 恰好读过它。
        """

        columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(chapter_revisions)")
        }
        if "content" in columns:
            return
        connection.execute(
            "ALTER TABLE chapter_revisions ADD COLUMN content TEXT NOT NULL DEFAULT ''"
        )

    def _migrate_delivery_paths(self, connection: sqlite3.Connection) -> None:
        """Rewrite legacy absolute delivery paths to vault-relative ones (P0-2).

        ``delivery_artifacts.artifact_path`` used to hold the absolute path of the
        machine that created it. A vault that moved (a new directory, an upgrade copy,
        a restore elsewhere) then pointed at a file that no longer exists there while
        the bytes sat in the new ``.storyide/deliveries/<project>/`` — download 400,
        backup refused, upgraded copy reading the source vault.

        Only rows whose file can actually be found under *this* vault's delivery root
        are rewritten; a row whose file is genuinely gone keeps its old value, because
        inventing a location is worse than reporting one as missing. The marker makes
        this run once per database.
        """

        from .delivery_paths import relative_delivery_path, resolve_delivery_path

        if not self._table_exists(connection, "delivery_artifacts"):
            return
        marker = "delivery_paths_relative"
        if connection.execute("SELECT 1 FROM schema_meta WHERE key = ?", (marker,)).fetchone() is not None:
            return
        rows = connection.execute(
            "SELECT id, project_id, artifact_path FROM delivery_artifacts"
        ).fetchall()
        for artifact_id, row_project_id, stored in rows:
            pid = str(row_project_id or "")
            if not pid:
                continue
            resolved = resolve_delivery_path(self.vault_root, pid, stored)
            if resolved is None:
                continue
            relative = relative_delivery_path(pid, resolved.name)
            if str(stored or "") == relative:
                continue
            connection.execute(
                "UPDATE delivery_artifacts SET artifact_path = ? WHERE id = ? AND project_id = ?",
                (relative, artifact_id, pid),
            )
        connection.execute(
            "INSERT INTO schema_meta (key, value) VALUES (?, '1') ON CONFLICT(key) DO NOTHING", (marker,)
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

    def get_project(self, *, create_if_missing: bool=True) -> dict[str, Any]:
        return story_project_repository.get_project(self, create_if_missing=create_if_missing)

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
                VALUES (?, ?, 'Yanxu Story Agent', 0, ?, ?)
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

    def get_agent_profile(self, project_id: str | None=None) -> dict[str, Any]:
        return story_agent_memory_repository.get_agent_profile(self, project_id=project_id)

    def bump_agent_memory_revision(self, *, expected_revision: int | None=None) -> dict[str, Any]:
        return story_agent_memory_repository.bump_agent_memory_revision(self, expected_revision=expected_revision)

    @staticmethod
    def _validate_project_id(project_id: Any) -> str:
        if not isinstance(project_id, str) or not PROJECT_ID_RE.fullmatch(project_id):
            raise StoryStateError(
                "project_id must start with a letter or number and contain only "
                "letters, numbers, '.', '_' or '-'."
            )
        return project_id

    def list_projects(self, *, ensure_default: bool=True) -> list[dict[str, Any]]:
        return story_project_repository.list_projects(self, ensure_default=ensure_default)

    def project_has_story_data(self, project_id: str | None=None) -> bool:
        return story_project_repository.project_has_story_data(self, project_id=project_id)

    def create_project(self, *, project_id: str, name: str, description: str='') -> dict[str, Any]:
        return story_project_repository.create_project(self, project_id=project_id, name=name, description=description)

    def claim_project(self, *, name: str, description: str='') -> dict[str, Any]:
        return story_project_repository.claim_project(self, name=name, description=description)

    def update_project(
        self,
        *,
        name: str | None=None,
        description: str | None=None,
        publication: Mapping[str, Any] | None=None,
        drafting_cadence_mode: str | None=None,
    ) -> dict[str, Any]:
        return story_project_repository.update_project(
            self,
            name=name,
            description=description,
            publication=publication,
            drafting_cadence_mode=drafting_cadence_mode,
        )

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

    def delete_project(self, project_id: str | None=None) -> dict[str, Any]:
        return story_project_repository.delete_project(self, project_id=project_id)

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

    def create_chapter(self, *, note_path: str, title: str, content_hash: str='', content_length: int=0, content: str='', status: str='planned', pov_entity_id: str | None=None, participant_entity_ids: Iterable[str] | None=None, contract: Mapping[str, Any] | None=None, author: str='author') -> dict[str, Any]:
        return story_chapter_repository.create_chapter(self, note_path=note_path, title=title, content_hash=content_hash, content_length=content_length, content=content, status=status, pov_entity_id=pov_entity_id, participant_entity_ids=participant_entity_ids, contract=contract, author=author)

    def get_chapter(self, chapter_id: str) -> dict[str, Any] | None:
        return story_chapter_repository.get_chapter(self, chapter_id=chapter_id)

    def find_chapter_by_note_path(self, note_path: str) -> dict[str, Any] | None:
        return story_chapter_repository.find_chapter_by_note_path(self, note_path=note_path)

    def list_chapters(self, *, status: str | None=None) -> list[dict[str, Any]]:
        return story_chapter_repository.list_chapters(self, status=status)

    @staticmethod
    def _note_path_key(value: str) -> list[Any]:
        # 路径里的数字段按数值比：`0010` 要排在 `0002` 之后，字符串序会把它排到前面。
        # 中文章号也归成数字；文稿树、前文上下文和交付应沿同一章序。
        def chapter_number(match: re.Match[str]) -> str:
            prefix, raw, suffix = match.groups()
            digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
                      "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
            if not any(unit in raw for unit in "十百千万"):
                return prefix + "第" + "".join(str(digits[char]) for char in raw) + suffix
            total = section = digit = 0
            for char in raw:
                if char in digits:
                    digit = digits[char]
                elif char == "万":
                    total += (section + digit) * 10_000
                    section = digit = 0
                else:
                    section += (digit or 1) * {"十": 10, "百": 100, "千": 1000}[char]
                    digit = 0
            return f"{prefix}第{total + section + digit}{suffix}"

        value = re.sub(r"(^|/)第([零〇一二两三四五六七八九十百千万]+)([章回节卷])", chapter_number, value)
        return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", value)]

    def chapter_sequence(self, *, status: str | None=None) -> list[dict[str, Any]]:
        return story_chapter_repository.chapter_sequence(self, status=status)

    def blueprint_service(self) -> story_blueprint_service.BlueprintService:
        """Facade only: the blueprint product service owns its own reads/writes."""

        return story_blueprint_service.for_store(self)

    def chapter_id_by_note_path(self) -> dict[str, str]:
        return story_chapter_repository.chapter_id_by_note_path(self)

    def list_chapter_revisions(self, chapter_id: str) -> list[dict[str, Any]]:
        return story_chapter_repository.list_chapter_revisions(self, chapter_id=chapter_id)

    def get_chapter_revision(self, chapter_id: str, revision_id: str) -> dict[str, Any]:
        return story_chapter_repository.get_chapter_revision(
            self, chapter_id=chapter_id, revision_id=revision_id
        )

    def chapter_activity(
        self,
        *,
        days: int = 371,
        timezone_offset_minutes: int = 0,
    ) -> dict[str, Any]:
        return story_chapter_repository.chapter_activity(
            self,
            days=days,
            timezone_offset_minutes=timezone_offset_minutes,
        )

    def update_chapter_note_path(self, chapter_id: str, new_note_path: str) -> dict[str, Any] | None:
        return story_chapter_repository.update_chapter_note_path(self, chapter_id=chapter_id, new_note_path=new_note_path)

    def update_chapter(self, chapter_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, content_hash: str | None=None, content_length: int | None=None, author: str='author', **changes: Any) -> dict[str, Any]:
        return story_chapter_repository.update_chapter(self, chapter_id=chapter_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at, content_hash=content_hash, content_length=content_length, author=author, **changes)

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
        item.setdefault("payoff_min_chapter", None)
        item.setdefault("payoff_max_chapter", None)
        item["payoff_priority"] = str(item.get("payoff_priority") or "normal")
        item["thread_kind"] = str(item.get("thread_kind") or "plot")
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
        return story_fact_repository.validate_fact_input(self, **values)

    def create_fact(self, *, subject_entity_id: str, predicate: str, object_entity_id: str | None=None, object_value: str | None=None, status: str='active', evidence: Iterable[Mapping[str, Any]] | None=None, valid_from: str | None=None, valid_to: str | None=None, source: str='author', confidence: str='confirmed', revision_id: str | None=None, source_stamp: str | None=None, notes: str='', metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        return story_fact_repository.create_fact(self, subject_entity_id=subject_entity_id, predicate=predicate, object_entity_id=object_entity_id, object_value=object_value, status=status, evidence=evidence, valid_from=valid_from, valid_to=valid_to, source=source, confidence=confidence, revision_id=revision_id, source_stamp=source_stamp, notes=notes, metadata=metadata)

    def get_fact(self, fact_id: str) -> dict[str, Any] | None:
        return story_fact_repository.get_fact(self, fact_id=fact_id)

    def list_facts(self, *, entity_id: str | None=None, predicate: str | None=None, status: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_fact_repository.list_facts(self, entity_id=entity_id, predicate=predicate, status=status, limit=limit, offset=offset)

    def update_fact(self, fact_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        return story_fact_repository.update_fact(self, fact_id=fact_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at, **changes)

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

    def delete_fact(self, fact_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None) -> dict[str, Any]:
        return story_fact_repository.delete_fact(self, fact_id=fact_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at)

    def create_thread(self, *, title: str, summary: str='', status: str='open', entity_ids: Iterable[str] | None=None, chapter_ids: Iterable[str] | None=None, payoff_min_chapter: int | None=None, payoff_max_chapter: int | None=None, payoff_priority: str='normal', thread_kind: str='plot', revision_id: str | None=None, source_stamp: str | None=None, metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        return story_thread_repository.create_thread(self, title=title, summary=summary, status=status, entity_ids=entity_ids, chapter_ids=chapter_ids, payoff_min_chapter=payoff_min_chapter, payoff_max_chapter=payoff_max_chapter, payoff_priority=payoff_priority, thread_kind=thread_kind, revision_id=revision_id, source_stamp=source_stamp, metadata=metadata)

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
        return story_thread_repository.get_thread(self, thread_id=thread_id)

    def list_threads(self, *, status: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_thread_repository.list_threads(self, status=status, limit=limit, offset=offset)

    def record_resource_delta(self, **kwargs: Any) -> dict[str, Any]:
        from . import story_resource_repository

        return story_resource_repository.record_resource_delta(self, **kwargs)

    def project_entity_resources(self, *, entity_id: str, up_to_chapter_id: str | None = None) -> dict[str, Any]:
        from . import story_resource_repository

        return story_resource_repository.project_entity_resources(
            self, entity_id=entity_id, up_to_chapter_id=up_to_chapter_id
        )

    def evaluate_thread_payoff_windows(self, *, chapter_id: str | None=None, current_chapter_order: int | None=None) -> dict[str, Any]:
        return story_thread_repository.evaluate_thread_payoff_windows(self, chapter_id=chapter_id, current_chapter_order=current_chapter_order)

    def update_thread(self, thread_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        return story_thread_repository.update_thread(self, thread_id=thread_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at, **changes)

    def delete_thread(self, thread_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None) -> dict[str, Any]:
        return story_thread_repository.delete_thread(self, thread_id=thread_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at)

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

    def create_catalog(self, *, name: str, parent_id: str | None=None, position: int | None=None, metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        return story_catalog_repository.create_catalog(self, name=name, parent_id=parent_id, position=position, metadata=metadata)

    def get_catalog(self, catalog_id: str) -> dict[str, Any] | None:
        return story_catalog_repository.get_catalog(self, catalog_id=catalog_id)

    def list_catalogs(self, *, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_catalog_repository.list_catalogs(self, limit=limit, offset=offset)

    def move_catalog(self, catalog_id: str, *, parent_id: str | None, position: int | None=None, expected_revision_id: str | None=None) -> dict[str, Any]:
        return story_catalog_repository.move_catalog(self, catalog_id=catalog_id, parent_id=parent_id, position=position, expected_revision_id=expected_revision_id)

    def delete_catalog(self, catalog_id: str, *, expected_revision_id: str | None=None) -> dict[str, Any]:
        return story_catalog_repository.delete_catalog(self, catalog_id=catalog_id, expected_revision_id=expected_revision_id)

    def add_catalog_member(self, catalog_id: str, *, record_type: str, record_id: str, position: int | None=None) -> dict[str, Any]:
        return story_catalog_repository.add_catalog_member(self, catalog_id=catalog_id, record_type=record_type, record_id=record_id, position=position)

    def list_catalog_members(self, catalog_id: str, *, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_catalog_repository.list_catalog_members(self, catalog_id=catalog_id, limit=limit, offset=offset)

    def _all_catalog_members(self) -> list[dict[str, Any]]:
        """整份投影的行，供 Story 提交快照用（作者改动要能在历史里看见并随恢复回来）。"""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_catalog_members WHERE project_id = ? ORDER BY catalog_id, position, id",
                (self.project_id,),
            ).fetchall()
        return [self._member_row(row) for row in rows]

    def move_catalog_member(self, member_id: str, *, target_catalog_id: str, position: int | None=None) -> dict[str, Any]:
        return story_catalog_repository.move_catalog_member(self, member_id=member_id, target_catalog_id=target_catalog_id, position=position)

    def remove_catalog_member(self, member_id: str) -> dict[str, Any]:
        return story_catalog_repository.remove_catalog_member(self, member_id=member_id)

    def _restore_catalog_rows(self, connection: sqlite3.Connection, snapshot: Mapping[str, Any]) -> None:
        return story_commit_protocol.restore_catalog_rows(self, connection=connection, snapshot=snapshot)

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
        is clipped, and withheld identities are never copied into the public projection. The
        pure shaping lives in ``backend.story_graph_projection`` (step 6a).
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
            self.resolve_relation_type(relationship_type)[0]
            if str(relationship_type or "").strip()
            else None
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

            sql, params = neighborhood_adjacency_query(
                kind=kind,
                project_id=self.project_id,
                ident=ident,
                relationship_type=clean_relationship_type,
                limit=limit,
            )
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

        return build_neighborhood_response(
            project_id=self.project_id,
            focus_type=clean_type,
            focus_id=clean_id,
            depth=depth,
            node_limit=node_limit,
            edge_limit=edge_limit,
            viewer_entity_id=clean_viewer,
            at_position_id=clean_at,
            reader_position_id=clean_reader,
            nodes_by_key=nodes_by_key,
            candidates=candidates,
            scope_by_record=scope_by_record,
            excluded_records=excluded_records,
            scan_truncated=scan_truncated,
        )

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
        The pure shaping lives in ``backend.story_graph_projection`` (step 6a).
        """
        graph = self.story_graph()
        nodes = graph["nodes"]
        edges = graph["edges"]
        judgeable, edge_types, structural = graph_scope_judgeables(nodes, edges)
        judged = self.filter_records_for_scope(
            judgeable,
            viewer_entity_id=viewer_entity_id,
            at_position_id=at_position_id,
            reader_position_id=reader_position_id,
        )
        return build_scoped_graph_response(
            project_id=self.project_id,
            nodes=nodes,
            edges=edges,
            edge_types=edge_types,
            structural=structural,
            judged=judged,
            viewer_entity_id=viewer_entity_id,
            at_position_id=at_position_id,
            reader_position_id=reader_position_id,
            node_limit=node_limit,
            edge_limit=edge_limit,
        )

    def search_story(self, query: str, *, limit: int=50, offset: int=0) -> list[dict[str, Any]]:
        return story_search_repository.search_story(self, query=query, limit=limit, offset=offset)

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

    def create_entity(self, *, kind: str, name: str, summary: str='', aliases: Iterable[str] | None=None, status: str='active', metadata: Mapping[str, Any] | None=None, source_stamp: str | None=None) -> dict[str, Any]:
        return story_entities_repository.create_entity(self, kind=kind, name=name, summary=summary, aliases=aliases, status=status, metadata=metadata, source_stamp=source_stamp)

    def get_entity(self, entity_id: str) -> dict[str, Any] | None:
        return story_entities_repository.get_entity(self, entity_id=entity_id)

    def list_entities(self, *, kind: str | None=None, query: str | None=None, status: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_entities_repository.list_entities(self, kind=kind, query=query, status=status, limit=limit, offset=offset)

    def list_entity_options(self, *, query: str | None=None, kind: str | None=None, status: str | None='active', limit: int=50, offset: int=0) -> list[dict[str, Any]]:
        return story_entities_repository.list_entity_options(self, query=query, kind=kind, status=status, limit=limit, offset=offset)

    def update_entity(self, entity_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        return story_entities_repository.update_entity(self, entity_id=entity_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at, **changes)

    def delete_entity(self, entity_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None) -> dict[str, Any]:
        return story_entities_repository.delete_entity(self, entity_id=entity_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at)

    def assert_entity_delete_allowed(self, entity_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None) -> dict[str, Any]:
        return story_entities_repository.assert_entity_delete_allowed(self, entity_id=entity_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at)

    def get_world_rule_owner(self, rule_id: str) -> dict[str, Any]:
        return story_world_rule_ownership.get_world_rule_owner(self, rule_id)

    def list_world_rules_for_world(
        self,
        world_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        return story_world_rule_ownership.list_world_rules_for_world(
            self, world_id, limit=limit, offset=offset
        )

    def get_character_profile(self, entity_id: str) -> dict[str, Any]:
        return story_entity_profile_repository.get_character_profile(self, entity_id)

    def update_character_profile(
        self,
        entity_id: str,
        profile: Mapping[str, Any],
        *,
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        return story_entity_profile_repository.update_character_profile(
            self,
            entity_id,
            profile,
            expected_revision_id=expected_revision_id,
        )

    def get_world_rule_profile(self, entity_id: str) -> dict[str, Any]:
        return story_world_rule_profile_repository.get_world_rule_profile(self, entity_id)

    def update_world_rule_profile(
        self,
        entity_id: str,
        profile: Mapping[str, Any],
        *,
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        return story_world_rule_profile_repository.update_world_rule_profile(
            self,
            entity_id,
            profile,
            expected_revision_id=expected_revision_id,
        )

    def get_world_profile(self, entity_id: str) -> dict[str, Any]:
        return story_world_profile_repository.get_world_profile(self, entity_id)

    def update_world_profile(
        self,
        entity_id: str,
        profile: Mapping[str, Any],
        *,
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        return story_world_profile_repository.update_world_profile(
            self,
            entity_id,
            profile,
            expected_revision_id=expected_revision_id,
        )

    def get_organization_profile(self, entity_id: str) -> dict[str, Any]:
        return story_organization_profile_repository.get_organization_profile(self, entity_id)

    def update_organization_profile(
        self,
        entity_id: str,
        profile: Mapping[str, Any],
        *,
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        return story_organization_profile_repository.update_organization_profile(
            self,
            entity_id,
            profile,
            expected_revision_id=expected_revision_id,
        )

    def get_faction_profile(self, entity_id: str) -> dict[str, Any]:
        return story_faction_profile_repository.get_faction_profile(self, entity_id)

    def update_faction_profile(
        self,
        entity_id: str,
        profile: Mapping[str, Any],
        *,
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        return story_faction_profile_repository.update_faction_profile(
            self, entity_id, profile, expected_revision_id=expected_revision_id
        )

    def get_place_profile(self, entity_id: str) -> dict[str, Any]:
        return story_place_profile_repository.get_place_profile(self, entity_id)

    def update_place_profile(
        self,
        entity_id: str,
        profile: Mapping[str, Any],
        *,
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        return story_place_profile_repository.update_place_profile(
            self, entity_id, profile, expected_revision_id=expected_revision_id
        )

    def get_term_profile(self, entity_id: str) -> dict[str, Any]:
        return story_term_profile_repository.get_term_profile(self, entity_id)

    def update_term_profile(
        self,
        entity_id: str,
        profile: Mapping[str, Any],
        *,
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        return story_term_profile_repository.update_term_profile(
            self, entity_id, profile, expected_revision_id=expected_revision_id
        )

    def get_object_profile(self, entity_id: str) -> dict[str, Any]:
        return story_object_profile_repository.get_object_profile(self, entity_id)

    def update_object_profile(
        self,
        entity_id: str,
        profile: Mapping[str, Any],
        *,
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        return story_object_profile_repository.update_object_profile(
            self, entity_id, profile, expected_revision_id=expected_revision_id
        )

    def set_world_rule_owner(
        self,
        rule_id: str,
        owner_world_id: str | None,
        *,
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        return story_world_rule_ownership.set_world_rule_owner(
            self,
            rule_id,
            owner_world_id,
            expected_revision_id=expected_revision_id,
        )

    def list_custom_relation_types(self) -> list[dict[str, Any]]:
        return story_relation_type_repository.list_custom_relation_types(self)

    def list_relation_types(self) -> list[dict[str, Any]]:
        return story_relation_type_rules.public_relation_types(self.list_custom_relation_types())

    def resolve_relation_type(self, value: Any) -> tuple[str, dict[str, Any]]:
        return story_relation_type_rules.resolve_relation_type(
            value, self.list_custom_relation_types()
        )

    def create_relation_type(
        self,
        *,
        label: str,
        aliases: Iterable[Any] | None = None,
        direction: str,
        source_kinds: Iterable[Any] | None = None,
        target_kinds: Iterable[Any] | None = None,
    ) -> dict[str, Any]:
        return story_relation_type_repository.create_custom_relation_type(
            self,
            label=label,
            aliases=aliases,
            direction=direction,
            source_kinds=source_kinds,
            target_kinds=target_kinds,
        )

    def update_relation_type(
        self,
        relation_type_id: str,
        *,
        expected_revision_id: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        return story_relation_type_repository.update_custom_relation_type(
            self,
            relation_type_id,
            expected_revision_id=expected_revision_id,
            **changes,
        )

    def delete_relation_type(
        self,
        relation_type_id: str,
        *,
        expected_revision_id: str | None = None,
    ) -> None:
        return story_relation_type_repository.delete_custom_relation_type(
            self,
            relation_type_id,
            expected_revision_id=expected_revision_id,
        )

    def get_relationship(self, relationship_id: str) -> dict[str, Any] | None:
        return story_relationship_repository.get_relationship(self, relationship_id=relationship_id)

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
        allow_inactive_relation_type: bool = False,
    ) -> tuple[str, str, list[dict[str, Any]], str, str | None, str | None, str, str, str, str, str]:
        return story_relationship_validation.validate_relationship_values(
            self,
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
            source_stamp=source_stamp,
            metadata=metadata,
            allow_inactive_relation_type=allow_inactive_relation_type,
        )

    def validate_relationship_input(self, **values: Any) -> None:
        return story_relationship_repository.validate_relationship_input(self, **values)

    def create_relationship(self, *, source_entity_id: str, target_entity_id: str, relation_type: str, direction: str | None=None, evidence: Iterable[Mapping[str, Any]] | None=None, status: str='active', valid_from: str | None=None, valid_to: str | None=None, visibility: str='public', source: str='author', confidence: str='confirmed', revision_id: str | None=None, source_stamp: str | None=None, notes: str='', metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        return story_relationship_repository.create_relationship(self, source_entity_id=source_entity_id, target_entity_id=target_entity_id, relation_type=relation_type, direction=direction, evidence=evidence, status=status, valid_from=valid_from, valid_to=valid_to, visibility=visibility, source=source, confidence=confidence, revision_id=revision_id, source_stamp=source_stamp, notes=notes, metadata=metadata)

    def update_relationship(self, relationship_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        return story_relationship_repository.update_relationship(self, relationship_id=relationship_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at, **changes)

    def delete_relationship(self, relationship_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None) -> dict[str, Any]:
        return story_relationship_repository.delete_relationship(self, relationship_id=relationship_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at)

    def list_relationships(self, *, entity_id: str | None=None, source_entity_id: str | None=None, target_entity_id: str | None=None, relation_type: str | None=None, status: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_relationship_repository.list_relationships(self, entity_id=entity_id, source_entity_id=source_entity_id, target_entity_id=target_entity_id, relation_type=relation_type, status=status, limit=limit, offset=offset)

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
        self,
        connection: sqlite3.Connection,
        relationship_id: str,
        status: str,
        *,
        project_id: str | None = None,
    ) -> None:
        """一条关系至少有一段"无时点"的基线阶段。

        `origin='legacy'` 记的是"这条关系还没被分成若干故事阶段"，不是作者写的阶段；
        两端留 NULL —— 旧数据里那串 `valid_from` 是历史遗留值，不映射成故事位置。
        """
        now = _now()
        target_project_id = self.project_id if project_id is None else project_id
        connection.execute(
            """
            INSERT INTO relationship_episodes (
                id, project_id, relationship_id, start_position_id, end_position_id,
                status, occurrence, origin, overlap_accepted, notes, evidence_json,
                metadata_json, revision_id, created_at, updated_at
            ) VALUES (?, ?, ?, NULL, NULL, ?, 'occurred', 'legacy', 0, '', '[]', '{}', '1', ?, ?)
            """,
            (self._new_id("ep"), target_project_id, relationship_id, status, now, now),
        )

    def create_position(self, *, label: str, chapter_id: str | None=None, ordinal: float | None=None, calendar_label: str='', metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        return story_position_repository.create_position(self, label=label, chapter_id=chapter_id, ordinal=ordinal, calendar_label=calendar_label, metadata=metadata)

    def get_position(self, position_id: str) -> dict[str, Any] | None:
        return story_position_repository.get_position(self, position_id=position_id)

    def update_position(
        self,
        position_id: str,
        *,
        label: str | None = None,
        chapter_id: Any = ...,
        ordinal: Any = ...,
        calendar_label: str | None = None,
    ) -> dict[str, Any]:
        return story_position_repository.update_position(
            self,
            position_id=position_id,
            label=label,
            chapter_id=chapter_id,
            ordinal=ordinal,
            calendar_label=calendar_label,
        )

    def list_positions(self, *, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_position_repository.list_positions(self, limit=limit, offset=offset)

    def get_story_time_model(self) -> dict[str, Any]:
        return story_time_repository.get_time_model(self)

    def get_story_time_settings(self) -> dict[str, Any]:
        return story_time_repository.get_time_settings(self)

    def update_story_time_model(
        self, *, calendar_name: str = "", era_name: str = "", smallest_unit: str = "",
        conventions: Mapping[str, Any] | None = None, expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        return story_time_repository.write_time_model(
            self, calendar_name=calendar_name, era_name=era_name, smallest_unit=smallest_unit,
            conventions=conventions, expected_revision_id=expected_revision_id,
        )

    def record_story_state_changes(
        self, *, entity_id: str, effective_position_id: str,
        changes: list[Mapping[str, Any]], source: str = "author",
    ) -> list[dict[str, Any]]:
        return story_time_repository.record_state_changes(
            self, entity_id=entity_id, effective_position_id=effective_position_id,
            changes=changes, source=source,
        )

    def list_story_state_changes(self, entity_id: str | None = None) -> list[dict[str, Any]]:
        return story_time_repository.list_state_changes(self, entity_id)

    def story_state_at_position(self, entity_id: str, position_id: str) -> dict[str, Any]:
        return story_time_repository.state_at_position(self, entity_id, position_id)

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

    def add_position_precedence(self, *, before_position_id: str, after_position_id: str, note: str='') -> dict[str, Any]:
        return story_position_repository.add_position_precedence(self, before_position_id=before_position_id, after_position_id=after_position_id, note=note)

    def add_position_cause(self, *, source_position_id: str, target_position_id: str, note: str='') -> dict[str, Any]:
        return story_position_repository.add_position_cause(self, source_position_id=source_position_id, target_position_id=target_position_id, note=note)

    def position_order(self, position_id: str) -> dict[str, Any]:
        return story_position_repository.position_order(self, position_id=position_id)

    def add_relationship_episode(self, relationship_id: str, *, status: str, start_position_id: str | None=None, end_position_id: str | None=None, occurrence: str='occurred', notes: str='', evidence: Iterable[Mapping[str, Any]] | None=None, metadata: Mapping[str, Any] | None=None, allow_overlap: bool=False) -> dict[str, Any]:
        return story_relationship_repository.add_relationship_episode(self, relationship_id=relationship_id, status=status, start_position_id=start_position_id, end_position_id=end_position_id, occurrence=occurrence, notes=notes, evidence=evidence, metadata=metadata, allow_overlap=allow_overlap)

    def get_relationship_episode(self, episode_id: str) -> dict[str, Any] | None:
        return story_relationship_repository.get_relationship_episode(self, episode_id=episode_id)

    def list_relationship_episodes(self, relationship_id: str, *, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_relationship_repository.list_relationship_episodes(self, relationship_id=relationship_id, limit=limit, offset=offset)

    def remove_relationship_episode(self, episode_id: str) -> dict[str, Any]:
        return story_relationship_repository.remove_relationship_episode(self, episode_id=episode_id)

    def relationship_episode_at(self, relationship_id: str, *, at_position_id: str, only_occurred: bool=False) -> dict[str, Any]:
        return story_relationship_repository.relationship_episode_at(self, relationship_id=relationship_id, at_position_id=at_position_id, only_occurred=only_occurred)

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

    def _restore_story_phase_rows(self, connection: sqlite3.Connection, snapshot: Mapping[str, Any]) -> None:
        return story_commit_protocol.restore_story_phase_rows(self, connection=connection, snapshot=snapshot)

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

    def create_event(self, *, title: str, summary: str='', position_id: str | None=None, occurrence: str='occurred', evidence: Iterable[Mapping[str, Any]] | None=None, metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        return story_event_repository.create_event(self, title=title, summary=summary, position_id=position_id, occurrence=occurrence, evidence=evidence, metadata=metadata)

    def update_event(self, event_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        return story_event_repository.update_event(self, event_id=event_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at, **changes)

    def delete_event(self, event_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None) -> dict[str, Any]:
        return story_event_repository.delete_event(self, event_id=event_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at)

    def get_event(self, event_id: str) -> dict[str, Any] | None:
        return story_event_repository.get_event(self, event_id=event_id)

    def list_events(self, *, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_event_repository.list_events(self, limit=limit, offset=offset)

    def _resolve_thread_node_stage(self, value: Any) -> str:
        try:
            return resolve_thread_node_stage(value)
        except StoryTimelineRuleError as exc:
            raise StoryStateError(str(exc)) from exc

    def add_thread_node(self, thread_id: str, *, stage: str, event_id: str | None=None, position_id: str | None=None, occurrence: str | None=None, note: str='', evidence: Iterable[Mapping[str, Any]] | None=None, metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        return story_thread_node_repository.add_thread_node(self, thread_id=thread_id, stage=stage, event_id=event_id, position_id=position_id, occurrence=occurrence, note=note, evidence=evidence, metadata=metadata)

    def get_thread_node(self, node_id: str) -> dict[str, Any] | None:
        return story_thread_node_repository.get_thread_node(self, node_id=node_id)

    def list_thread_nodes(self, thread_id: str, *, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_thread_node_repository.list_thread_nodes(self, thread_id=thread_id, limit=limit, offset=offset)

    def update_thread_node(self, node_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        return story_thread_node_repository.update_thread_node(self, node_id=node_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at, **changes)

    def remove_thread_node(self, node_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None) -> dict[str, Any]:
        return story_thread_node_repository.remove_thread_node(self, node_id=node_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at)

    def thread_roadmap(self, thread_id: str) -> dict[str, Any]:
        return story_thread_node_repository.thread_roadmap(self, thread_id=thread_id)

    def thread_progress_at(self, thread_id: str, *, at_position_id: str, only_occurred: bool=False) -> dict[str, Any]:
        return story_thread_node_repository.thread_progress_at(self, thread_id=thread_id, at_position_id=at_position_id, only_occurred=only_occurred)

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

    def record_cognition(self, knower_entity_id: str, *, record_type: str, record_id: str, stance: str, content: str='', from_position_id: str | None=None, until_position_id: str | None=None, evidence: Iterable[Mapping[str, Any]] | None=None, metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        return story_cognition_repository.record_cognition(self, knower_entity_id=knower_entity_id, record_type=record_type, record_id=record_id, stance=stance, content=content, from_position_id=from_position_id, until_position_id=until_position_id, evidence=evidence, metadata=metadata)

    def get_cognition(self, cognition_id: str) -> dict[str, Any] | None:
        return story_cognition_repository.get_cognition(self, cognition_id=cognition_id)

    def list_cognitions(self, *, knower_entity_id: str | None=None, record_type: str | None=None, record_id: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_cognition_repository.list_cognitions(self, knower_entity_id=knower_entity_id, record_type=record_type, record_id=record_id, limit=limit, offset=offset)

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
        return story_cognition_repository.remove_cognition(self, cognition_id=cognition_id)

    def update_cognition(self, cognition_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        return story_cognition_repository.update_cognition(self, cognition_id=cognition_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at, **changes)

    def record_disclosure(self, *, record_type: str, record_id: str, audience: str='reader', position_id: str | None=None, evidence: Iterable[Mapping[str, Any]] | None=None, metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        return story_cognition_repository.record_disclosure(self, record_type=record_type, record_id=record_id, audience=audience, position_id=position_id, evidence=evidence, metadata=metadata)

    def get_disclosure(self, disclosure_id: str) -> dict[str, Any] | None:
        return story_cognition_repository.get_disclosure(self, disclosure_id=disclosure_id)

    def list_disclosures(self, *, record_type: str | None=None, record_id: str | None=None, audience: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_cognition_repository.list_disclosures(self, record_type=record_type, record_id=record_id, audience=audience, limit=limit, offset=offset)

    def remove_disclosure(self, disclosure_id: str) -> dict[str, Any]:
        return story_cognition_repository.remove_disclosure(self, disclosure_id=disclosure_id)

    def update_disclosure(self, disclosure_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        return story_cognition_repository.update_disclosure(self, disclosure_id=disclosure_id, expected_revision_id=expected_revision_id, expected_updated_at=expected_updated_at, **changes)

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

    def record_type_of(self, record_id: str) -> str | None:
        """这个 id 在本项目里属于哪一类记录（读不到/跨项目都回 `None`）。"""

        return story_scope_repository.record_type_of(self, record_id=record_id)

    def record_scope(self, *, record_type: str, record_id: str, viewer_entity_id: str | None=None, at_position_id: str | None=None, reader_position_id: str | None=None) -> dict[str, Any]:
        return story_scope_repository.record_scope(self, record_type=record_type, record_id=record_id, viewer_entity_id=viewer_entity_id, at_position_id=at_position_id, reader_position_id=reader_position_id)

    def filter_records_for_scope(self, records: Iterable[tuple[str, str]], *, viewer_entity_id: str | None=None, at_position_id: str | None=None, reader_position_id: str | None=None) -> dict[str, Any]:
        return story_scope_repository.filter_records_for_scope(self, records=records, viewer_entity_id=viewer_entity_id, at_position_id=at_position_id, reader_position_id=reader_position_id)

    def add_visibility_grant(self, *, record_type: str, record_id: str, entity_id: str) -> dict[str, Any]:
        return story_visibility_repository.add_visibility_grant(self, record_type=record_type, record_id=record_id, entity_id=entity_id)

    def list_visibility_grants(self, *, record_type: str | None=None, record_id: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_visibility_repository.list_visibility_grants(self, record_type=record_type, record_id=record_id, limit=limit, offset=offset)

    def remove_visibility_grant(self, grant_id: str) -> dict[str, Any] | None:
        return story_visibility_repository.remove_visibility_grant(self, grant_id=grant_id)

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

    def add_asset(self, *, record_type: str, record_id: str, role: str, media_path: str, label: str='') -> dict[str, Any]:
        return story_asset_repository.add_asset(self, record_type=record_type, record_id=record_id, role=role, media_path=media_path, label=label)

    def list_assets(self, *, record_type: str | None=None, record_id: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        return story_asset_repository.list_assets(self, record_type=record_type, record_id=record_id, limit=limit, offset=offset)

    def remove_asset(self, asset_id: str) -> dict[str, Any] | None:
        return story_asset_repository.remove_asset(self, asset_id=asset_id)

    def asset_count(self, *, record_type: str, record_id: str) -> int:
        return story_asset_repository.asset_count(self, record_type=record_type, record_id=record_id)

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

    def _restore_visibility_grant_rows(self, connection: sqlite3.Connection, snapshot: Mapping[str, Any]) -> None:
        return story_commit_protocol.restore_visibility_grant_rows(self, connection=connection, snapshot=snapshot)

    def _restore_asset_rows(self, connection: sqlite3.Connection, snapshot: Mapping[str, Any]) -> None:
        return story_commit_protocol.restore_asset_rows(self, connection=connection, snapshot=snapshot)

    def _restore_cognition_rows(self, connection: sqlite3.Connection, snapshot: Mapping[str, Any]) -> None:
        return story_commit_protocol.restore_cognition_rows(self, connection=connection, snapshot=snapshot)

    def record_types_for_ids(self, record_ids: list[str]) -> dict[str, str]:
        return story_diagnostics_repository.record_types_for_ids(self, record_ids=record_ids)

    def judgeable_records(self, records: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
        return story_diagnostics_repository.judgeable_records(self, records=records)

    def locate_record(self, record_type: str, record_id: str) -> str | None:
        return story_diagnostics_repository.locate_record(self, record_type=record_type, record_id=record_id)

    def list_diagnostics(self, *, notes_root: str | Path | None = None) -> list[dict[str, Any]]:
        return story_diagnostics_repository.list_diagnostics(self, notes_root=notes_root)

    def create_proposal(self, *, kind: str, payload: Mapping[str, Any], source_revision: str | None=None, before: Mapping[str, Any] | None=None, after: Mapping[str, Any] | None=None, affected: Mapping[str, Any] | None=None, conflicts: Iterable[Mapping[str, Any]] | None=None, risks: Iterable[Mapping[str, Any]] | None=None, source_fingerprint: str='', idempotency_key: str='', commit_message: str='', actor: str='author', operation_id: str | None=None) -> dict[str, Any]:
        return story_commit_repository.create_proposal(self, kind=kind, payload=payload, source_revision=source_revision, before=before, after=after, affected=affected, conflicts=conflicts, risks=risks, source_fingerprint=source_fingerprint, idempotency_key=idempotency_key, commit_message=commit_message, actor=actor, operation_id=operation_id)

    def list_proposals(
        self,
        *,
        status: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        return story_commit_repository.list_proposals(
            self, status=status, limit=limit, offset=offset
        )

    def get_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        return story_commit_repository.get_proposal(self, proposal_id=proposal_id)

    def set_proposal_status(
        self,
        proposal_id: str,
        status: str,
        *,
        expected_status: str | None = None,
        expected_payload_hash: str | None = None,
    ) -> dict[str, Any]:
        return story_commit_repository.set_proposal_status(
            self,
            proposal_id=proposal_id,
            status=status,
            expected_status=expected_status,
            expected_payload_hash=expected_payload_hash,
        )

    @staticmethod
    def _commit(row: sqlite3.Row, *, include_snapshot: bool = False) -> dict[str, Any]:
        item = dict(row)
        snapshot_json = item.pop("snapshot_json", None)
        encoding = str(item.pop("snapshot_encoding", "json") or "json")
        if include_snapshot and snapshot_json is not None:
            if encoding == "zlib+delta+json":
                raise StoryStateError("delta commit snapshot requires chain resolution via get_commit")
            raw: Any = snapshot_json
            if encoding == "zlib+json":
                try:
                    raw = zlib.decompress(
                        raw if isinstance(raw, (bytes, bytearray)) else str(raw).encode("utf-8")
                    )
                except (zlib.error, TypeError) as exc:
                    raise StoryStateError("commit snapshot is corrupt") from exc
            try:
                snapshot = json.loads(raw)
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
        return story_commit_protocol.workflow_snapshot_rows(self, table=table)

    def _restore_workflow_rows(self, connection: sqlite3.Connection, snapshot: Mapping[str, Any], *, entity_ids: set[str], chapter_ids: set[str], revision_ids: set[str], proposal_ids: set[str]) -> None:
        return story_commit_protocol.restore_workflow_rows(self, connection=connection, snapshot=snapshot, entity_ids=entity_ids, chapter_ids=chapter_ids, revision_ids=revision_ids, proposal_ids=proposal_ids)

    def _story_snapshot(self) -> dict[str, Any]:
        chapters = self.list_chapters()
        # Narrative tables are additive and initialized lazily so existing
        # vaults remain readable.  Once present, they are part of every Story
        # Commit just like chapters, jobs, and review findings.
        from .story_narrative import NarrativeStore

        narrative = NarrativeStore(self).snapshot()
        # 2026-12-11：提交是**正典检查点**，不是全文快照。
        # - `proposals` 是审阅队列，有自己的生命周期，不是正典；
        # - `chapter_revisions` 是正文的修订链，属于正文，不属于正典；
        # - 章节只存元数据：`current_revision_id` / `content_hash` 是正文的指针，
        #   存进快照就会在恢复时与盘上的文件脱节。
        snapshot = {
            "project": self.get_project(),
            "entities": self.list_entities(status=None),
            "relationships": self.list_relationships(),
            "chapters": [
                {
                    key: value
                    for key, value in chapter.items()
                    if key not in {"current_revision_id", "content_hash"}
                }
                for chapter in chapters
            ],
            "facts": self.list_facts(),
            "threads": self.list_threads(),
        }
        # K02/K03/K04/DEC-007/V08 的每一域快照由提交协议里的领域提供。注册表顺序就是
        # 原字典键序（workflow → catalog → story_phase → cognition → visibility → asset），
        # 所以快照 JSON 的键序与搬移前一致。
        for domain in story_commit_protocol.SNAPSHOT_DOMAINS:
            snapshot.update(domain.snapshot(self))
        snapshot["narrative"] = narrative
        return snapshot

    def create_commit(self, *, message: str, author: str='author') -> dict[str, Any]:
        return story_commit_repository.create_commit(self, message=message, author=author)

    def get_commit(self, commit_id: str) -> dict[str, Any] | None:
        return story_commit_repository.get_commit(self, commit_id=commit_id)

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

    def diff_commit(self, base_commit_id: str, *, target_commit_id: str | None=None) -> dict[str, Any]:
        return story_commit_repository.diff_commit(self, base_commit_id=base_commit_id, target_commit_id=target_commit_id)

    def list_commits(self, *, limit: int=50) -> list[dict[str, Any]]:
        return story_commit_repository.list_commits(self, limit=limit)

    def list_commits_page(self, *, limit: int=50, cursor: str | None=None) -> dict[str, Any]:
        return story_commit_repository.list_commits_page(self, limit=limit, cursor=cursor)

    def create_commit_tag(self, commit_id: str, *, name: str, expected_commit_id: str | None=None) -> dict[str, Any]:
        return story_commit_repository.create_commit_tag(self, commit_id=commit_id, name=name, expected_commit_id=expected_commit_id)

    def delete_commit_tag(self, name: str, *, expected_commit_id: str | None=None) -> dict[str, Any]:
        return story_commit_repository.delete_commit_tag(self, name=name, expected_commit_id=expected_commit_id)

    def list_commit_tags(self) -> list[dict[str, Any]]:
        return story_commit_repository.list_commit_tags(self)

    def restore_commit(self, commit_id: str, *, message: str | None=None) -> dict[str, Any]:
        return story_commit_repository.restore_commit(self, commit_id=commit_id, message=message)
