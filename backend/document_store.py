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
from typing import Any, Mapping

from backend.story_state import StoryStateError, StoryStateStore


STORY_ENGINE_BATCH_KIND = "story_engine_document_batch"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def trashed_document_paths(story_store: StoryStateStore) -> set[str]:
    """Read the project trash without initializing or migrating a document registry.

    A restored/recreated live document wins over an older trash entry for its path.
    Blueprint reads also work in vaults that have never opened the document workspace.
    """
    with story_store._connect() as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(documents)")}
        if "trashed_at" not in columns:
            return set()
        rows = connection.execute(
            "SELECT DISTINCT trashed.path FROM documents AS trashed "
            "WHERE trashed.project_id = ? AND trashed.trashed_at IS NOT NULL "
            "AND trashed.kind != 'folder' AND NOT EXISTS ("
            "SELECT 1 FROM documents AS live WHERE live.project_id = trashed.project_id "
            "AND live.path = trashed.path AND live.trashed_at IS NULL)",
            (story_store.project_id,),
        ).fetchall()
    return {str(row[0]) for row in rows}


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
            from .project_onboarding import install_usage_trigger

            install_usage_trigger(connection, "documents")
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

    def search_documents(self, query: str, *, limit: int) -> list[dict[str, Any]]:
        """Search a bounded page of live documents by their project-relative path."""
        if not isinstance(query, str) or len(query) > 120:
            raise StoryStateError("document search query must be at most 120 characters")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 201:
            raise StoryStateError("document search limit must be between 1 and 201")
        connection = self._connect()
        try:
            if query:
                escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                rows = connection.execute(
                    "SELECT * FROM documents WHERE project_id = ? AND trashed_at IS NULL "
                    "AND lower(path) LIKE lower(?) ESCAPE '\\' ORDER BY path LIMIT ?",
                    (self.store.project_id, f"%{escaped}%", limit),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM documents WHERE project_id = ? AND trashed_at IS NULL "
                    "ORDER BY path LIMIT ?",
                    (self.store.project_id, limit),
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

    def begin_story_engine_batch(
        self,
        operation_id: str,
        *,
        args_hash: str,
        manifest: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Persist one aggregate document intent in the existing operation journal.

        A running row proves only that the intent was recorded. The aggregate DB
        commit and the transition to ``db_committed`` share one SQLite transaction;
        file writes are forbidden until that transition is durable.
        """

        payload = json.dumps(
            dict(manifest), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        clean_id = str(operation_id or "").strip()
        clean_hash = str(args_hash or "").strip()
        if not clean_id or not clean_hash:
            raise StoryStateError("story engine batch operation id and args hash are required")
        with self.store.transaction(immediate=True) as connection:
            existing = connection.execute(
                "SELECT * FROM document_operations WHERE project_id = ? AND operation_id = ?",
                (self.store.project_id, clean_id),
            ).fetchone()
            timestamp = _now()
            if existing is not None:
                if (
                    existing["kind"] != STORY_ENGINE_BATCH_KIND
                    or existing["args_hash"] != clean_hash
                ):
                    raise StoryStateError("operation_id_conflict: story engine batch arguments changed")
                if existing["status"] == "failed":
                    # ``failed`` is written only when the database callback rolled
                    # back. No file write can precede db_committed, so this exact
                    # operation is safe to claim again after revalidation.
                    connection.execute(
                        "UPDATE document_operations SET status = 'running', result_json = ?, "
                        "error_code = '', updated_at = ? WHERE project_id = ? AND operation_id = ? "
                        "AND kind = ? AND status = 'failed' AND args_hash = ?",
                        (
                            payload,
                            timestamp,
                            self.store.project_id,
                            clean_id,
                            STORY_ENGINE_BATCH_KIND,
                            clean_hash,
                        ),
                    )
                    existing = connection.execute(
                        "SELECT * FROM document_operations WHERE project_id = ? AND operation_id = ?",
                        (self.store.project_id, clean_id),
                    ).fetchone()
                return self._story_engine_batch_public(existing)
            connection.execute(
                "INSERT INTO document_operations "
                "(operation_id, project_id, document_id, path, kind, status, args_hash, result_json, "
                "error_code, created_at, updated_at) VALUES (?, ?, NULL, ?, ?, 'running', ?, ?, '', ?, ?)",
                (
                    clean_id,
                    self.store.project_id,
                    "__story_engine_document_batch__",
                    STORY_ENGINE_BATCH_KIND,
                    clean_hash,
                    payload,
                    timestamp,
                    timestamp,
                ),
            )
            row = connection.execute(
                "SELECT * FROM document_operations WHERE project_id = ? AND operation_id = ?",
                (self.store.project_id, clean_id),
            ).fetchone()
        return self._story_engine_batch_public(row)

    def get_story_engine_batch(self, operation_id: str) -> dict[str, Any] | None:
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT * FROM document_operations WHERE project_id = ? AND operation_id = ? "
                "AND kind = ?",
                (self.store.project_id, str(operation_id), STORY_ENGINE_BATCH_KIND),
            ).fetchone()
        finally:
            connection.close()
        return self._story_engine_batch_public(row) if row else None

    def list_story_engine_batches(self, *, active_only: bool = False) -> list[dict[str, Any]]:
        statuses = ("running", "db_committed", "outcome_unknown") if active_only else None
        clause = " AND status IN (?, ?, ?)" if statuses else ""
        parameters: tuple[Any, ...] = (self.store.project_id, STORY_ENGINE_BATCH_KIND)
        if statuses:
            parameters += statuses
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT * FROM document_operations WHERE project_id = ? AND kind = ?"
                + clause
                + " ORDER BY created_at, operation_id",
                parameters,
            ).fetchall()
        finally:
            connection.close()
        return [self._story_engine_batch_public(row) for row in rows]

    def update_story_engine_batch(
        self,
        operation_id: str,
        *,
        args_hash: str,
        expected_statuses: tuple[str, ...],
        status: str,
        manifest: Mapping[str, Any],
        error_code: str = "",
        connection: Any | None = None,
    ) -> dict[str, Any] | None:
        """CAS an aggregate journal transition, optionally in its DB commit txn."""

        if not expected_statuses:
            raise StoryStateError("story engine batch expected statuses are required")
        payload = json.dumps(
            dict(manifest), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        placeholders = ", ".join("?" for _ in expected_statuses)
        values = (
            status,
            payload,
            error_code,
            _now(),
            self.store.project_id,
            str(operation_id),
            STORY_ENGINE_BATCH_KIND,
            str(args_hash),
            *expected_statuses,
        )

        def update(target: Any) -> dict[str, Any] | None:
            cursor = target.execute(
                "UPDATE document_operations SET status = ?, result_json = ?, error_code = ?, "
                "updated_at = ? WHERE project_id = ? AND operation_id = ? AND kind = ? "
                f"AND args_hash = ? AND status IN ({placeholders})",
                values,
            )
            if cursor.rowcount == 0:
                return None
            row = target.execute(
                "SELECT * FROM document_operations WHERE project_id = ? AND operation_id = ? "
                "AND kind = ?",
                (self.store.project_id, str(operation_id), STORY_ENGINE_BATCH_KIND),
            ).fetchone()
            return self._story_engine_batch_public(row) if row else None

        if connection is not None:
            return update(connection)
        with self.store.transaction(immediate=True) as transaction:
            return update(transaction)

    def has_pending_story_engine_batch(
        self, *, path: str | None = None, record_key: str | None = None
    ) -> bool:
        """Fail closed when a read overlaps a durable, unfinished document batch."""

        for batch in self.list_story_engine_batches(active_only=True):
            manifest = batch.get("manifest")
            if not isinstance(manifest, Mapping):
                return True
            files = manifest.get("files")
            files = files if isinstance(files, list) else []
            if path is not None:
                if any(str(item.get("path") or "") == path for item in files if isinstance(item, Mapping)):
                    return True
                continue
            if record_key is not None:
                affected = manifest.get("affected_records")
                if not isinstance(affected, list) or not affected:
                    return True
                if record_key in {str(item) for item in affected}:
                    return True
                continue
            return True
        return False

    @staticmethod
    def _story_engine_batch_public(row: sqlite3.Row) -> dict[str, Any]:
        public = DocumentStore._public_operation(row)
        try:
            manifest = json.loads(row["result_json"] or "{}")
        except (TypeError, ValueError) as exc:
            raise StoryStateError("outcome_unknown: story engine document journal is unreadable") from exc
        if not isinstance(manifest, Mapping):
            raise StoryStateError("outcome_unknown: story engine document journal is malformed")
        return {**public, "manifest": dict(manifest)}

    # ── receipt journal: conditional terminal states (Plan B §1.3 rule 7) ───
    # `finish_operation` above is unconditional on purpose: it is how a *known*
    # outcome is written down once. That is exactly why the story-rule receipt
    # cannot use it — a receipt that was left `outcome_unknown` by a crash must
    # never be overwritten into `applied` by a routine completion, and two
    # callers racing for the same parent operation must not both finalise.
    # The two methods below are the *only* conditional entry points, and they
    # refuse any journal kind that is not the dedicated receipt kind, so every
    # other kind's behaviour is byte-for-byte what it was.
    def begin_rule_receipt(
        self,
        receipt_id: str,
        *,
        document_id: str | None,
        path: str,
        parent_operation_id: str,
        intent: Mapping[str, Any] | None = None,
        kind: str = "story_rule_sync_receipt",
    ) -> dict[str, Any]:
        """Serialized claim of one parent save's receipt (one winner per id).

        Returns `owner: True` only for the caller that inserted the row (or that
        found its own *unfinished* intent, which is the same attempt continuing).
        A row already in a terminal state is reported as a replay, never re-claimed.
        """

        payload = json.dumps(dict(intent or {}), ensure_ascii=False) if intent is not None else ""
        with self.store.transaction(immediate=True) as connection:
            existing = connection.execute(
                "SELECT * FROM document_operations WHERE project_id = ? AND operation_id = ?",
                (self.store.project_id, receipt_id),
            ).fetchone()
            timestamp = _now()
            if existing is not None:
                if existing["kind"] != kind:
                    return {
                        "owner": False,
                        "replayed": False,
                        "in_doubt": True,
                        "operation": self._public_operation(existing),
                    }
                if existing["status"] == "running" and intent is not None:
                    # The same attempt re-claiming its own unfinished intent: keep the
                    # intent that is already on disk rather than letting a later caller
                    # replace the plan the first attempt may still be executing.
                    connection.execute(
                        "UPDATE document_operations SET updated_at = ? "
                        "WHERE project_id = ? AND operation_id = ?",
                        (timestamp, self.store.project_id, receipt_id),
                    )
                    return {
                        "owner": True,
                        "replayed": False,
                        "in_doubt": False,
                        "operation": self._public_operation(existing),
                    }
                return {
                    "owner": False,
                    "replayed": existing["status"] == "applied",
                    "in_doubt": existing["status"] in {"running", "outcome_unknown"},
                    "operation": self._public_operation(existing),
                }
            connection.execute(
                """
                INSERT INTO document_operations (
                    operation_id, project_id, document_id, path, kind, status,
                    args_hash, result_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'running', ?, ?, ?, ?)
                """,
                (
                    receipt_id,
                    self.store.project_id,
                    document_id,
                    path,
                    kind,
                    parent_operation_id,
                    payload,
                    timestamp,
                    timestamp,
                ),
            )
        return {"owner": True, "replayed": False, "in_doubt": False, "operation": None}

    def update_operation_state(
        self,
        operation_id: str,
        status: str,
        *,
        from_status: str = "running",
        result_json: str = "",
        error_code: str = "",
        expected_kind: str | None = None,
        expected_args_hash: str | None = None,
        allow_unknown: bool = False,
    ) -> dict[str, Any] | None:
        """CAS one journal row terminal. Returns `None` when the CAS did not match.

        Only a row that is *still* in `from_status` may move, so a crash that left
        `outcome_unknown` cannot be finalised by an ordinary completion. Recovery
        from `outcome_unknown` is a different decision and needs `allow_unknown`.
        An `expected_args_hash` pins the row to the arguments the caller planned
        with, so a row overwritten by a different attempt is not finalised either.
        """

        allowed = {from_status}
        if allow_unknown:
            allowed.add("outcome_unknown")
        placeholders = ", ".join("?" for _ in allowed)
        kind_clause = ""
        parameters: list[Any] = [status, result_json, error_code, _now()]
        parameters.extend([self.store.project_id, operation_id])
        parameters.extend(sorted(allowed))
        if expected_kind is not None:
            kind_clause = " AND kind = ?"
            parameters.append(expected_kind)
        args_clause = ""
        if expected_args_hash is not None:
            args_clause = " AND args_hash = ?"
            parameters.append(expected_args_hash)
        with self.store.transaction(immediate=True) as connection:
            cursor = connection.execute(
                f"UPDATE document_operations SET status = ?, result_json = ?, error_code = ?, "
                f"updated_at = ? WHERE project_id = ? AND operation_id = ? "
                f"AND status IN ({placeholders}){kind_clause}{args_clause}",
                tuple(parameters),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute(
                "SELECT * FROM document_operations WHERE project_id = ? AND operation_id = ?",
                (self.store.project_id, operation_id),
            ).fetchone()
        return self._public_operation(row) if row else None

    def recover_operation_state(
        self,
        operation_id: str,
        status: str,
        *,
        result_json: str = "",
        error_code: str = "",
        expected_kind: str | None = None,
        expected_args_hash: str | None = None,
    ) -> dict[str, Any] | None:
        """The **independent** recovery entry point for an `outcome_unknown` row.

        §1.3 rule 5/7: recovery is not a retry. The caller has already verified, in
        the same transaction that reads them, that the child operation is applied,
        that the parent binding matches and that the recorded result is complete;
        this method only performs the conditional state change.
        """

        return self.update_operation_state(
            operation_id,
            status,
            from_status="running",
            result_json=result_json,
            error_code=error_code,
            expected_kind=expected_kind,
            expected_args_hash=expected_args_hash,
            allow_unknown=True,
        )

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
