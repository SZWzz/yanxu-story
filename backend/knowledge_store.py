"""Project-scoped SQLite storage for rebuildable story knowledge indexes."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Iterator


class _ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> bool:
        try:
            if exc_type is None:
                self.commit()
            else:
                self.rollback()
        finally:
            self.close()
        return False


class _TransactionProxy:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)

    def __enter__(self) -> sqlite3.Connection:
        return self._connection

    def __exit__(self, _exc_type: Any, _exc_value: Any, _traceback: Any) -> bool:
        return False

    def close(self) -> None:
        return None


class KnowledgeStore:
    """Own a vault's derived knowledge database, filtered by project on every query."""

    def __init__(self, database: str | Path, project_id: str) -> None:
        self.db_path = Path(database).expanduser().resolve()
        self.project_id = str(project_id or "").strip()
        if not self.project_id:
            raise ValueError("project_id is required for a knowledge store")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._transaction_connection: ContextVar[sqlite3.Connection | None] = ContextVar(
            f"knowledge_transaction_{id(self)}", default=None
        )
        with self._open_connection() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS knowledge_store_migrations (
                    project_id TEXT NOT NULL,
                    migration_key TEXT NOT NULL,
                    completed_at TEXT NOT NULL,
                    PRIMARY KEY (project_id, migration_key)
                )"""
            )

    def _open_connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=10, factory=_ClosingConnection)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _connect(self) -> sqlite3.Connection | _TransactionProxy:
        active = self._transaction_connection.get()
        if active is not None:
            return _TransactionProxy(active)
        return self._open_connection()

    @contextmanager
    def transaction(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        active = self._transaction_connection.get()
        if active is not None:
            yield active
            return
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
            connection.close()

    def has_migration(self, migration_key: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM knowledge_store_migrations WHERE project_id = ? AND migration_key = ?",
                (self.project_id, str(migration_key)),
            ).fetchone()
        return row is not None

    def mark_migration(self, migration_key: str, completed_at: str) -> None:
        with self._connect() as connection:
            connection.execute(
                """INSERT OR IGNORE INTO knowledge_store_migrations
                   (project_id, migration_key, completed_at) VALUES (?, ?, ?)""",
                (self.project_id, str(migration_key), str(completed_at)),
            )


def delete_project_rows(database: str | Path, project_id: str) -> dict[str, int]:
    """Delete one project's derived knowledge rows and reclaim their file pages."""

    path = Path(database).expanduser().resolve()
    if not path.is_file():
        return {}
    connection = sqlite3.connect(path, timeout=30)
    deleted: dict[str, int] = {}
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN IMMEDIATE")
        tables = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        ]
        for table in tables:
            if table.startswith("sqlite_"):
                continue
            quoted = '"' + table.replace('"', '""') + '"'
            columns = {
                str(row[1]) for row in connection.execute(f"PRAGMA table_info({quoted})")
            }
            if "project_id" not in columns:
                continue
            cursor = connection.execute(
                f"DELETE FROM {quoted} WHERE project_id = ?", (str(project_id),)
            )
            deleted[table] = int(cursor.rowcount or 0)
        connection.commit()
        # The index can contain manuscript excerpts. Reclaim deleted pages so a
        # removed project's text is not still readable from the shared vault file.
        connection.execute("VACUUM")
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()
    return deleted
