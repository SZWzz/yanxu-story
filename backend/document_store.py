"""Storage for stable document identity.

A `document_id` is the record the author's workspace refers to; the path is only
where that document happens to live today. This module deliberately owns just the
`documents` table and follows the `AgentStore` precedent of creating its own DDL
against the shared vault connection, instead of widening the story-state
initializer.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from backend.story_state import StoryStateError, StoryStateStore


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DocumentStore:
    """Project-scoped registry mapping a stable id to a current path."""

    def __init__(self, story_store: StoryStateStore) -> None:
        self.store = story_store
        self._initialize()

    # ── schema ─────────────────────────────────────────────────────────────
    def _initialize(self) -> None:
        with self.store.transaction() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    document_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    path TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'note',
                    needs_reassociation INTEGER NOT NULL DEFAULT 0,
                    trashed_at TEXT,
                    trash_id TEXT,
                    trash_path TEXT,
                    registered_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            # A vault that was opened before T09 has the table but not the columns.
            for column, declaration in (
                ("trashed_at", "TEXT"),
                ("trash_id", "TEXT"),
                ("trash_path", "TEXT"),
            ):
                present = {
                    row[1]
                    for row in connection.execute("PRAGMA table_info(documents)").fetchall()
                }
                if column not in present:
                    connection.execute(
                        f"ALTER TABLE documents ADD COLUMN {column} {declaration}"
                    )
            # One *live* identity per project-relative path. Enforced here rather
            # than in application code so two concurrent registrations cannot both
            # win. It is partial because trashing a file has to free its path for a
            # new document while the trashed row keeps the path it should restore to.
            wants_partial = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = 'idx_documents_project_path'"
            ).fetchone()
            if wants_partial is None or "WHERE" not in (wants_partial[0] or ""):
                connection.execute("DROP INDEX IF EXISTS idx_documents_project_path")
                connection.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_project_path "
                    "ON documents(project_id, path) WHERE trashed_at IS NULL"
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_documents_project_id "
                "ON documents(project_id, document_id)"
            )
            # Durable operation journal. The filesystem and SQLite do not share one
            # atomic commit, so a write that dies between the atomic rename and the
            # journal update has to remain *queryable* as an unknown outcome rather
            # than being guessed at or silently replayed.
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS document_operations (
                    operation_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    document_id TEXT,
                    path TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    args_hash TEXT NOT NULL,
                    result_json TEXT NOT NULL DEFAULT '',
                    error_code TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (project_id, operation_id)
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        return self.store._connect()

    # ── reads ──────────────────────────────────────────────────────────────
    def list_documents(self) -> list[dict[str, Any]]:
        """Live documents only. Trashed rows are reached through `list_trash`."""
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT * FROM documents WHERE project_id = ? AND trashed_at IS NULL "
                "ORDER BY path",
                (self.store.project_id,),
            ).fetchall()
        finally:
            connection.close()
        return [self._public(row) for row in rows]

    def get(self, document_id: str) -> dict[str, Any] | None:
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT * FROM documents WHERE project_id = ? AND document_id = ?",
                (self.store.project_id, document_id),
            ).fetchone()
        finally:
            connection.close()
        return self._public(row) if row else None

    def find_by_path(self, path: str) -> dict[str, Any] | None:
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT * FROM documents WHERE project_id = ? AND path = ? "
                "AND trashed_at IS NULL",
                (self.store.project_id, path),
            ).fetchone()
        finally:
            connection.close()
        return self._public(row) if row else None

    # ── writes ─────────────────────────────────────────────────────────────
    def register(self, path: str, *, kind: str = "note") -> dict[str, Any]:
        document_id = f"doc_{uuid.uuid4().hex[:20]}"
        timestamp = _now()
        # This is a read-then-write transaction. Acquire SQLite's writer slot
        # before the path lookup so concurrent registrations serialize instead
        # of racing to upgrade the same deferred read snapshot.
        with self.store.transaction(immediate=True) as connection:
            existing = connection.execute(
                "SELECT document_id FROM documents "
                "WHERE project_id = ? AND path = ? AND trashed_at IS NULL",
                (self.store.project_id, path),
            ).fetchone()
            if existing is not None:
                raise StoryStateError(f"document already registered for path: {path}")
            connection.execute(
                """
                INSERT INTO documents (
                    document_id, project_id, path, kind,
                    needs_reassociation, registered_at, updated_at
                ) VALUES (?, ?, ?, ?, 0, ?, ?)
                """,
                (document_id, self.store.project_id, path, kind, timestamp, timestamp),
            )
        created = self.get(document_id)
        if created is None:  # pragma: no cover - defensive
            raise StoryStateError("document registration did not persist")
        return created

    def set_needs_reassociation(self, document_id: str, value: bool) -> dict[str, Any] | None:
        with self.store.transaction() as connection:
            cursor = connection.execute(
                "UPDATE documents SET needs_reassociation = ?, updated_at = ? "
                "WHERE project_id = ? AND document_id = ?",
                (1 if value else 0, _now(), self.store.project_id, document_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get(document_id)

    # ── relocation ────────────────────────────────────────────────────────
    def relocate(self, document_id: str, new_path: str) -> dict[str, Any] | None:
        """Point an existing identity at a new path. The id itself never changes."""
        with self.store.transaction() as connection:
            clash = connection.execute(
                "SELECT document_id FROM documents "
                "WHERE project_id = ? AND path = ? AND trashed_at IS NULL",
                (self.store.project_id, new_path),
            ).fetchone()
            if clash is not None and clash["document_id"] != document_id:
                raise StoryStateError(f"document already registered for path: {new_path}")
            cursor = connection.execute(
                "UPDATE documents SET path = ?, needs_reassociation = 0, updated_at = ? "
                "WHERE project_id = ? AND document_id = ?",
                (new_path, _now(), self.store.project_id, document_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get(document_id)

    def paths_under(self, prefix: str) -> list[dict[str, Any]]:
        """Every live registered document whose path starts with this directory prefix."""
        normalized = prefix.rstrip("/") + "/"
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT * FROM documents WHERE project_id = ? AND trashed_at IS NULL ORDER BY path",
                (self.store.project_id,),
            ).fetchall()
        finally:
            connection.close()
        # Filtered here rather than with LIKE: `_` and `%` are LIKE wildcards, and
        # a folder named `my_notes` must not sweep up `myXnotes/计划.md` into a move
        # that never touched it.
        return [self._public(row) for row in rows if row["path"].startswith(normalized)]

    # ── trash (T09) ────────────────────────────────────────────────────────
    # The trash lives inside `documents` rather than in a side table on purpose: a
    # trashed row keeps its own `document_id` and its original `path`, so restoring
    # is the same relocation the chapter mapping already understands, and there is
    # no second copy of "where was this file" for the two to disagree about.
    def mark_trashed(
        self,
        document_id: str,
        *,
        trash_id: str,
        trash_path: str,
    ) -> dict[str, Any] | None:
        with self.store.transaction() as connection:
            cursor = connection.execute(
                "UPDATE documents SET trashed_at = ?, trash_id = ?, trash_path = ?, updated_at = ? "
                "WHERE project_id = ? AND document_id = ? AND trashed_at IS NULL",
                (_now(), trash_id, trash_path, _now(), self.store.project_id, document_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get(document_id)

    def record_trashed_folder(self, path: str, *, trash_id: str, trash_path: str) -> dict[str, Any]:
        """A folder is not a document, but the trash has to remember it was one.

        Without this row a restored folder would come back as loose files and the
        next `register` at that path could not tell it had been there before.
        """
        document_id = f"trash_{uuid.uuid4().hex[:20]}"
        timestamp = _now()
        with self.store.transaction() as connection:
            connection.execute(
                """
                INSERT INTO documents (
                    document_id, project_id, path, kind, needs_reassociation,
                    trashed_at, trash_id, trash_path, registered_at, updated_at
                ) VALUES (?, ?, ?, 'folder', 0, ?, ?, ?, ?, ?)
                """,
                (document_id, self.store.project_id, path, timestamp, trash_id,
                 trash_path, timestamp, timestamp),
            )
        row = self.get(document_id)
        if row is None:  # pragma: no cover - defensive
            raise StoryStateError("trash entry did not persist")
        return row

    def trash_entries(self) -> list[dict[str, Any]]:
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT * FROM documents WHERE project_id = ? AND trashed_at IS NOT NULL "
                "ORDER BY trashed_at, path",
                (self.store.project_id,),
            ).fetchall()
        finally:
            connection.close()
        return [self._public(row) for row in rows]

    def trash_batch(self, trash_id: str) -> list[dict[str, Any]]:
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT * FROM documents WHERE project_id = ? AND trash_id = ? ORDER BY path",
                (self.store.project_id, trash_id),
            ).fetchall()
        finally:
            connection.close()
        return [self._public(row) for row in rows]

    def clear_trash_batch(self, trash_id: str) -> list[dict[str, Any]]:
        """Bring every row in a trash batch back to live and drop the folder stub."""
        with self.store.transaction() as connection:
            rows = connection.execute(
                "SELECT * FROM documents WHERE project_id = ? AND trash_id = ?",
                (self.store.project_id, trash_id),
            ).fetchall()
            connection.execute(
                "DELETE FROM documents "
                "WHERE project_id = ? AND trash_id = ? AND kind = 'folder'",
                (self.store.project_id, trash_id),
            )
            connection.execute(
                "UPDATE documents SET trashed_at = NULL, trash_id = NULL, trash_path = NULL, "
                "updated_at = ? WHERE project_id = ? AND trash_id = ? AND kind != 'folder'",
                (_now(), self.store.project_id, trash_id),
            )
        return [self._public(row) for row in rows]

    # ── operation journal ──────────────────────────────────────────────────
    def begin_operation(
        self,
        operation_id: str,
        *,
        document_id: str | None,
        path: str,
        kind: str,
        args_hash: str,
    ) -> dict[str, Any]:
        """Record an attempt, or return the earlier attempt with the same id.

        A row marked `running` or `outcome_unknown` means a previous process died
        mid-write: the caller must not apply again, because it cannot know whether
        the bytes landed. That state is never retried blind.
        """
        # The lookup and journal insert must be one serialized decision under
        # concurrent independent document saves.
        with self.store.transaction(immediate=True) as connection:
            existing = connection.execute(
                "SELECT * FROM document_operations WHERE project_id = ? AND operation_id = ?",
                (self.store.project_id, operation_id),
            ).fetchone()
            timestamp = _now()
            if existing is not None:
                return {
                    "replayed": existing["status"] == "applied",
                    "in_doubt": existing["status"] in {"running", "outcome_unknown"},
                    "abandoned_failed": existing["status"] == "failed",
                    "operation": self._public_operation(existing),
                }
            connection.execute(
                """
                INSERT INTO document_operations (
                    operation_id, project_id, document_id, path, kind, status,
                    args_hash, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'running', ?, ?, ?)
                """,
                (operation_id, self.store.project_id, document_id, path, kind, args_hash,
                 timestamp, timestamp),
            )
        return {"replayed": False, "in_doubt": False, "abandoned_failed": False, "operation": None}

    def finish_operation(
        self,
        operation_id: str,
        status: str,
        *,
        result_json: str = "",
        error_code: str = "",
    ) -> dict[str, Any] | None:
        with self.store.transaction() as connection:
            connection.execute(
                "UPDATE document_operations SET status = ?, result_json = ?, error_code = ?, "
                "updated_at = ? WHERE project_id = ? AND operation_id = ?",
                (status, result_json, error_code, _now(), self.store.project_id, operation_id),
            )
            row = connection.execute(
                "SELECT * FROM document_operations WHERE project_id = ? AND operation_id = ?",
                (self.store.project_id, operation_id),
            ).fetchone()
        return self._public_operation(row) if row else None

    def get_operation(self, operation_id: str) -> dict[str, Any] | None:
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT * FROM document_operations WHERE project_id = ? AND operation_id = ?",
                (self.store.project_id, operation_id),
            ).fetchone()
        finally:
            connection.close()
        return self._public_operation(row) if row else None

    def operation_result(self, operation_id: str) -> dict[str, Any] | None:
        """The payload an applied operation recorded, for answering a replay.

        Returns None rather than raising when the row predates JSON payloads: the
        journal status is the authoritative part, this only fills in the counters.
        """
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT result_json FROM document_operations WHERE project_id = ? AND operation_id = ?",
                (self.store.project_id, operation_id),
            ).fetchone()
        finally:
            connection.close()
        if row is None or not row["result_json"]:
            return None
        try:
            return json.loads(row["result_json"])
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _public_operation(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "operation_id": row["operation_id"],
            "project_id": row["project_id"],
            "document_id": row["document_id"],
            "path": row["path"],
            "kind": row["kind"],
            "status": row["status"],
            "args_hash": row["args_hash"],
            "error_code": row["error_code"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _public(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "document_id": row["document_id"],
            "project_id": row["project_id"],
            "path": row["path"],
            "kind": row["kind"],
            "needs_reassociation": bool(row["needs_reassociation"]),
            "trashed_at": row["trashed_at"],
            "trash_id": row["trash_id"],
            "trash_path": row["trash_path"],
            "registered_at": row["registered_at"],
            "updated_at": row["updated_at"],
        }
