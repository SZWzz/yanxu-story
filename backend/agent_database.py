"""Vault-scoped Agent database creation and legacy table migration."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .sqlite_support import open_readonly
from .story_state_base import StoryStateError

# 同 `request_timing`：uvicorn 只给 `uvicorn.*` 配 handler，root 没有。
logger = logging.getLogger("uvicorn.error.slow_query")

#: 超过这个毫秒数就用 WARNING。本地 SQLite 读接口实测 3–35ms，写接口偶发 200ms+，
#: 所以 500ms 是「真的慢了」而不是「正常抖动」。
DEFAULT_SLOW_QUERY_MS = 500.0

#: 日志里 SQL 的最大长度。够看清是哪条语句，又不会把整段 DDL 刷进日志。
_SQL_LOG_LIMIT = 300


class TimedConnection:
    """只观察 `execute` 的耗时，不改写结果（2026-11-23 后端审计 P2-2）。

    **刻意不记参数值**：绑定参数可能含作者正文，日志不该成为第二个数据副本。
    """

    def __init__(self, connection: sqlite3.Connection, slow_ms: float = DEFAULT_SLOW_QUERY_MS) -> None:
        self._connection = connection
        self._slow_ms = float(slow_ms)

    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        started = time.perf_counter()
        try:
            return self._connection.execute(sql, parameters)
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            if elapsed_ms >= self._slow_ms:
                shape = " ".join(str(sql).split())[:_SQL_LOG_LIMIT]
                logger.warning("slow SQL %.1fms: %s", elapsed_ms, shape)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)

    # `_connect()` 的调用方普遍写成 `with self._connect() as connection:`，
    # 所以包装层必须转发上下文协议，否则整个存储层立刻炸。
    def __enter__(self) -> "TimedConnection":
        self._connection.__enter__()
        return self

    def __exit__(self, *exc_info: Any) -> Any:
        return self._connection.__exit__(*exc_info)


@contextmanager
def timed_connection(
    connection: sqlite3.Connection, *, slow_ms: float = DEFAULT_SLOW_QUERY_MS
) -> Iterator[TimedConnection]:
    """包一层慢查询日志。用法：`with timed_connection(conn) as c: c.execute(...)`。"""
    yield TimedConnection(connection, float(slow_ms))


_MIGRATION_KEY = "legacy-agent-tables-v1"
_AGENT_TABLE_PREFIXES = ("agent_", "agent_v2_")
_LOCKS: dict[Path, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()

_AGENT_PROFILES_DDL = """CREATE TABLE agent_profiles (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL DEFAULT 'Yanxu Story Agent',
    memory_revision INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)"""


def _quoted(value: str) -> str:
    return '"' + str(value).replace('"', '""') + '"'


def read_agent_session_identity(database: Path, project_id: str, session_id: str) -> dict[str, Any] | None:
    """Read only the session's project/target identity, without initializing a DB."""
    database = Path(database).resolve()
    if not database.is_file():
        return None
    connection = open_readonly(database, timeout=5)
    try:
        connection.row_factory = sqlite3.Row
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_v2_sessions'").fetchone():
            return None
        row = connection.execute(
            "SELECT id, project_id, chapter_id FROM agent_v2_sessions WHERE project_id=? AND id=?",
            (project_id, session_id),
        ).fetchone()
        return dict(row) if row else None
    finally:
        connection.close()


def _lock_for(path: Path) -> threading.RLock:
    normalized = path.resolve()
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(normalized, threading.RLock())


def _completed(path: Path) -> bool:
    if not path.is_file():
        return False
    connection = open_readonly(path, timeout=5)
    try:
        has_marker = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'agent_db_migrations'"
        ).fetchone()
        if has_marker is None:
            return False
        row = connection.execute(
            "SELECT status FROM agent_db_migrations WHERE migration_key = ?",
            (_MIGRATION_KEY,),
        ).fetchone()
        if row is None or str(row[0]) != "complete":
            return False
        integrity = connection.execute("PRAGMA quick_check").fetchone()
        return integrity is not None and str(integrity[0]).lower() == "ok"
    except sqlite3.DatabaseError:
        return False
    finally:
        connection.close()


def _json_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"bytes_sha256": hashlib.sha256(value).hexdigest(), "size": len(value)}
    return value


def _table_summary(connection: sqlite3.Connection, table: str) -> dict[str, Any]:
    quoted = _quoted(table)
    columns = connection.execute(f"PRAGMA table_info({quoted})").fetchall()
    primary_key = [str(row[1]) for row in sorted(columns, key=lambda row: int(row[5])) if int(row[5]) > 0]
    order = ", ".join(_quoted(name) for name in primary_key) if primary_key else "rowid"
    try:
        rows = connection.execute(f"SELECT * FROM {quoted} ORDER BY {order}")
    except sqlite3.OperationalError:
        # WITHOUT ROWID tables always have a declared primary key; this fallback
        # is for older custom tables without one.
        order = ", ".join(_quoted(str(row[1])) for row in columns)
        rows = connection.execute(f"SELECT * FROM {quoted} ORDER BY {order}")
    digest = hashlib.sha256()
    count = 0
    for row in rows:
        encoded = json.dumps(
            [_json_value(value) for value in row],
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
        count += 1
    return {"rows": count, "sha256": digest.hexdigest()}


def _legacy_agent_tables(connection: sqlite3.Connection) -> list[str]:
    return sorted(
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        )
        if str(row[0]).startswith(_AGENT_TABLE_PREFIXES)
        and str(row[0]) != "agent_db_migrations"
    )


def _validate_project_ownership(connection: sqlite3.Connection, tables: list[str]) -> None:
    source_tables = {
        str(row[0])
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    if "projects" not in source_tables:
        if tables:
            raise StoryStateError("legacy Agent rows exist without a Story project catalog")
        return
    project_ids = {str(row[0]) for row in connection.execute("SELECT id FROM projects")}
    table_set = set(tables)
    for table in tables:
        quoted = _quoted(table)
        columns = {str(row[1]) for row in connection.execute(f"PRAGMA table_info({quoted})")}
        if "project_id" in columns:
            found = {
                str(row[0])
                for row in connection.execute(
                    f"SELECT DISTINCT project_id FROM {quoted} WHERE project_id IS NOT NULL"
                )
            }
            unknown = found - project_ids
            if unknown:
                raise StoryStateError(
                    f"legacy Agent table {table} contains project ids absent from the Story catalog"
                )
        for fk in connection.execute(f"PRAGMA foreign_key_list({quoted})"):
            target = str(fk[2])
            if table == "agent_profiles" and target == "projects":
                continue
            if target not in table_set:
                raise StoryStateError(
                    f"legacy Agent table {table} has an unsupported cross-domain foreign key"
                )


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _copy_agent_tables(snapshot: Path, destination: Path, source_digest: str) -> None:
    source = sqlite3.connect(snapshot, timeout=30)
    source.row_factory = sqlite3.Row
    tables = _legacy_agent_tables(source)
    _validate_project_ownership(source, tables)
    before = {name: _table_summary(source, name) for name in tables}

    target = sqlite3.connect(destination, timeout=30)
    try:
        target.row_factory = sqlite3.Row
        target.execute("PRAGMA foreign_keys = OFF")
        target.execute("ATTACH DATABASE ? AS legacy", (str(snapshot),))
        target.execute("BEGIN IMMEDIATE")
        for table in tables:
            ddl = (
                _AGENT_PROFILES_DDL
                if table == "agent_profiles"
                else str(source.execute(
                    "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
                    (table,),
                ).fetchone()[0])
            )
            target.execute(ddl)
        for table in tables:
            target.execute(
                f"INSERT INTO main.{_quoted(table)} SELECT * FROM legacy.{_quoted(table)}"
            )

        # Preserve explicit indexes and triggers owned by migrated tables.
        for row in source.execute(
            "SELECT type, name, sql FROM sqlite_master "
            "WHERE type IN ('index', 'trigger') AND sql IS NOT NULL ORDER BY type, name"
        ):
            if str(row[1]).startswith("sqlite_autoindex_"):
                continue
            if str(row[0]) == "index":
                owner = source.execute(
                    "SELECT tbl_name FROM sqlite_master WHERE type = 'index' AND name = ?",
                    (str(row[1]),),
                ).fetchone()
            else:
                owner = source.execute(
                    "SELECT tbl_name FROM sqlite_master WHERE type = 'trigger' AND name = ?",
                    (str(row[1]),),
                ).fetchone()
            if owner is not None and str(owner[0]) in tables:
                target.execute(str(row[2]))

        # AUTOINCREMENT's high-water marks may exceed the greatest surviving id.
        if "sqlite_sequence" in {
            str(row[0]) for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")
        } and "sqlite_sequence" in {
            str(row[0]) for row in target.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }:
            placeholders = ",".join("?" for _ in tables)
            if tables:
                sequences = source.execute(
                    f"SELECT name, seq FROM sqlite_sequence WHERE name IN ({placeholders})",
                    tables,
                ).fetchall()
                for row in sequences:
                    target.execute("DELETE FROM sqlite_sequence WHERE name = ?", (str(row[0]),))
                    target.execute(
                        "INSERT INTO sqlite_sequence(name, seq) VALUES (?, ?)",
                        (str(row[0]), int(row[1])),
                    )

        target.execute(
            "CREATE TABLE agent_db_migrations ("
            "migration_key TEXT PRIMARY KEY, status TEXT NOT NULL, "
            "source_sha256 TEXT NOT NULL, row_summary_json TEXT NOT NULL, "
            "completed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        target.execute(
            "INSERT INTO agent_db_migrations "
            "(migration_key, status, source_sha256, row_summary_json) VALUES (?, 'complete', ?, ?)",
            (_MIGRATION_KEY, source_digest, json.dumps(before, sort_keys=True)),
        )

        violations = target.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise StoryStateError("legacy Agent migration failed its foreign-key check")
        integrity = target.execute("PRAGMA quick_check").fetchone()
        if integrity is None or str(integrity[0]).lower() != "ok":
            raise StoryStateError("legacy Agent migration failed its database integrity check")
        after = {name: _table_summary(target, name) for name in tables}
        if before != after:
            raise StoryStateError("legacy Agent migration changed one or more table summaries")
        target.commit()
    except Exception:
        target.rollback()
        raise
    finally:
        target.close()
        source.close()


def ensure_agent_database(story_store: Any) -> Path:
    """Atomically initialize the vault Agent DB or copy its legacy tables once.

    The original Story DB is held under a SQLite write reservation while a
    SQLite backup snapshot is taken. Its legacy Agent tables remain in place
    after cutover as a read-only recovery source.
    """

    target = Path(story_store.agent_db_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = _lock_for(target)
    with lock:
        if _completed(target):
            return target
        if target.exists():
            connection = open_readonly(target, timeout=5)
            try:
                names = {
                    str(row[0])
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
            finally:
                connection.close()
            if names:
                raise StoryStateError(
                    "Agent database exists without a completed migration marker; refusing to overwrite it"
                )

        with tempfile.TemporaryDirectory(prefix=".agent-migration-", dir=target.parent) as temporary:
            work = Path(temporary)
            snapshot = work / "story-snapshot.sqlite3"
            staged = work / "agent.sqlite3"
            # A write reservation makes the backup image consistent with any
            # legacy writer that was already in flight.
            gate = sqlite3.connect(story_store.db_path, timeout=30)
            try:
                gate.execute("BEGIN IMMEDIATE")
                if _completed(target):
                    gate.rollback()
                    return target
                # Use the connection-level backup API while holding the writer
                # reservation, then release the gate only after atomic publish.
                reader = open_readonly(story_store.db_path, timeout=30)
                snapshot_connection = sqlite3.connect(snapshot, timeout=30)
                try:
                    reader.backup(snapshot_connection, pages=128, sleep=0.01)
                    snapshot_connection.commit()
                finally:
                    snapshot_connection.close()
                    reader.close()
                source_digest = _file_digest(snapshot)
                _copy_agent_tables(snapshot, staged, source_digest)
                # Windows fsync uses CRT _commit, which rejects a read-only
                # descriptor. Keep the durability barrier before atomic publish.
                with staged.open("r+b") as handle:
                    os.fsync(handle.fileno())
                os.replace(staged, target)
                try:
                    directory_fd = os.open(target.parent, os.O_RDONLY)
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                except OSError:
                    # The atomic rename is the correctness boundary. Some
                    # platforms do not support fsync on directory handles.
                    pass
            except Exception:
                gate.rollback()
                raise
            else:
                gate.rollback()
            finally:
                gate.close()
        return target


def delete_agent_project_rows(database: Path, project_id: str) -> dict[str, int]:
    """Delete one project's Agent rows in one recoverable SQLite transaction."""

    target = Path(database).resolve()
    if not target.is_file():
        return {}
    connection = sqlite3.connect(target, timeout=30)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN IMMEDIATE")
        tables = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            ).fetchall()
            if str(row[0]).startswith(_AGENT_TABLE_PREFIXES)
        ]
        deleted: dict[str, int] = {}
        for table in tables:
            quoted = _quoted(table)
            columns = {
                str(row[1])
                for row in connection.execute(f"PRAGMA table_info({quoted})").fetchall()
            }
            if "project_id" not in columns:
                continue
            count = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM {quoted} WHERE project_id = ?",
                    (project_id,),
                ).fetchone()[0]
            )
            connection.execute(
                f"DELETE FROM {quoted} WHERE project_id = ?", (project_id,)
            )
            deleted[table] = count
        # Harness 控制面（plan/task/binding/outbox/manifest）用 `namespace` 而不是
        # `project_id`，上面的前缀循环永远碰不到它们；不补这一段，删项目后计划、验收与
        # manifest 都会留在库里（既是残留，也是跨项目隔离问题）。
        namespace_tables = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            ).fetchall()
            if not str(row[0]).startswith(_AGENT_TABLE_PREFIXES)
        ]
        # 先记下这个 namespace 的 task/run 身份：控制面里 `runs`/`events`/`task_claims`/
        # `claim_counters` 没有 namespace 列，只能事后按这些 id 清（否则删项目会留下孤儿行）。
        orphan_task_ids: set[str] = set()
        orphan_run_ids: set[str] = set()
        if "tasks" in {str(row[0]) for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()}:
            task_columns = {
                str(row[1])
                for row in connection.execute("PRAGMA table_info(tasks)").fetchall()
            }
            if "namespace" in task_columns:
                select = "SELECT task_id" + (", run_id" if "run_id" in task_columns else "") + " FROM tasks WHERE namespace = ?"
                for row in connection.execute(select, (project_id,)).fetchall():
                    orphan_task_ids.add(str(row[0]))
                    if len(row) > 1 and row[1]:
                        orphan_run_ids.add(str(row[1]))

        # Delete child table `typed_budget_coverage` before parent `typed_budget_dispatches`.
        for table, column, value in (
            ("typed_budget_coverage", "owner_namespace", project_id),
        ):
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if not exists:
                continue
            quoted = _quoted(table)
            columns = {
                str(row[1])
                for row in connection.execute(f"PRAGMA table_info({quoted})").fetchall()
            }
            if column in columns:
                cursor = connection.execute(
                    f"DELETE FROM {quoted} WHERE {_quoted(column)} = ?", (value,)
                )
                if cursor.rowcount:
                    deleted[f"{table}(orphan)"] = int(cursor.rowcount)

        for table in namespace_tables:
            quoted = _quoted(table)
            columns = {
                str(row[1])
                for row in connection.execute(f"PRAGMA table_info({quoted})").fetchall()
            }
            if "namespace" not in columns:
                continue
            count = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM {quoted} WHERE namespace = ?", (project_id,)
                ).fetchone()[0]
            )
            if count:
                connection.execute(f"DELETE FROM {quoted} WHERE namespace = ?", (project_id,))
                deleted[f"{table}(namespace)"] = count

        def _purge(table: str, column: str, values: set[str]) -> None:
            if not values:
                return
            quoted = _quoted(table)
            columns = {
                str(row[1])
                for row in connection.execute(f"PRAGMA table_info({quoted})").fetchall()
            }
            if column not in columns:
                return
            marks = ",".join("?" for _ in values)
            rows = tuple(sorted(values))
            cursor = connection.execute(
                f"DELETE FROM {quoted} WHERE {_quoted(column)} IN ({marks})", rows
            )
            if cursor.rowcount:
                deleted[f"{table}(orphan)"] = int(cursor.rowcount)

        # `budgets`/`inbox_counters` 按 task_id；`leases` 按 id 子串清。
        _purge("budgets", "task_id", orphan_task_ids)
        _purge("budgets", "root_task_id", orphan_task_ids)
        _purge("inbox_counters", "task_id", orphan_task_ids)
        for resource_id in tuple(sorted(orphan_run_ids | orphan_task_ids)):
            cursor = connection.execute(
                "DELETE FROM leases WHERE resource LIKE ?", (f"%{resource_id}%",)
            )
            if cursor.rowcount:
                deleted["leases(orphan)"] = deleted.get("leases(orphan)", 0) + int(cursor.rowcount)

        # 宿主阶段事实表没有 namespace 列，键是 reservation_id：孤儿判定同时检查 budgets 与 typed_budget_dispatches。
        all_tables = {
            str(row[0])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        reservation_sources: list[str] = []
        if "budgets" in all_tables:
            reservation_sources.append("SELECT reservation_id FROM budgets")
        if "typed_budget_dispatches" in all_tables:
            reservation_sources.append("SELECT reservation_id FROM typed_budget_dispatches")
        for table in ("dispatch_phase_facts", "step_context_manifests"):
            if table not in all_tables:
                continue
            quoted = _quoted(table)
            columns = {
                str(row[1])
                for row in connection.execute(f"PRAGMA table_info({quoted})").fetchall()
            }
            if "reservation_id" in columns:
                if reservation_sources:
                    subquery = " UNION ".join(reservation_sources)
                    cursor = connection.execute(
                        f"DELETE FROM {quoted} WHERE reservation_id NOT IN ({subquery})"
                    )
                else:
                    cursor = connection.execute(f"DELETE FROM {quoted}")
                if cursor.rowcount:
                    deleted[f"{table}(orphan)"] = int(cursor.rowcount)

        _purge("runs", "run_id", orphan_run_ids)
        _purge("events", "run_id", orphan_run_ids)
        _purge("task_claims", "task_id", orphan_task_ids)
        _purge("claim_counters", "task_id", orphan_task_ids)

        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise StoryStateError("Agent project deletion failed its foreign-key check")
        integrity = connection.execute("PRAGMA quick_check").fetchone()
        if integrity is None or str(integrity[0]).lower() != "ok":
            raise StoryStateError("Agent project deletion failed its database integrity check")
        connection.commit()
        return deleted
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

def read_control_schema(path: str | Path) -> dict[str, Any]:
    """只读报告 Harness 控制面 schema 是否已存在（不建库、不建表、不迁移）。

    `backend/agent_control_store.py` 需要这条事实来判断"能不能开启控制能力"，
    但数据库连接只允许出现在持久层（守卫 `test_only_the_persistence_layer_opens_a_database_connection`），
    所以探测本身留在这里，调用方只拿结果。
    """

    database = Path(path)
    if not database.is_file():
        return {"present": False, "tables": [], "control_schema_version": None}
    connection = open_readonly(database, timeout=5)
    try:
        tables = sorted(
            str(row[0])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        )
        version: int | None = None
        if "control_meta" in tables:
            row = connection.execute(
                "SELECT value FROM control_meta WHERE key = 'control_schema_version'"
            ).fetchone()
            if row is not None:
                try:
                    version = int(row[0])
                except (TypeError, ValueError):
                    version = None
        meta: dict[str, str] = {}
        if "control_meta" in tables:
            for key, value in connection.execute("SELECT key, value FROM control_meta").fetchall():
                meta[str(key)] = str(value)
        return {
            "present": True,
            "tables": tables,
            "control_schema_version": version,
            "meta": meta,
        }
    finally:
        connection.close()
