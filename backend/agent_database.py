"""Vault-scoped Agent database creation and legacy table migration."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import threading
from pathlib import Path
from typing import Any

from .story_state_base import StoryStateError


_MIGRATION_KEY = "legacy-agent-tables-v1"
_AGENT_TABLE_PREFIXES = ("agent_", "agent_v2_")
_LOCKS: dict[Path, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()

_AGENT_PROFILES_DDL = """CREATE TABLE agent_profiles (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL DEFAULT 'StoryIDE Agent',
    memory_revision INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)"""


def _quoted(value: str) -> str:
    return '"' + str(value).replace('"', '""') + '"'


def _lock_for(path: Path) -> threading.RLock:
    normalized = path.resolve()
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(normalized, threading.RLock())


def _completed(path: Path) -> bool:
    if not path.is_file():
        return False
    connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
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
            connection = sqlite3.connect(target.as_uri() + "?mode=ro", uri=True, timeout=5)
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
                reader = sqlite3.connect(story_store.db_path.as_uri() + "?mode=ro", uri=True, timeout=30)
                snapshot_connection = sqlite3.connect(snapshot, timeout=30)
                try:
                    reader.backup(snapshot_connection, pages=128, sleep=0.01)
                    snapshot_connection.commit()
                finally:
                    snapshot_connection.close()
                    reader.close()
                source_digest = _file_digest(snapshot)
                _copy_agent_tables(snapshot, staged, source_digest)
                with staged.open("rb") as handle:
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
