"""All SQL for the rebuildable RAG index: staging, publication, cleanup, query.

Responsibilities are deliberately narrow.  This module owns the derived-table
SQL, the file CAS on a document, atomic generation publication and the
project-scoped cleanup; it never reads the vault, never calls a provider and
never decides which sources may be indexed.  Those belong to the refresh
service and the existing context owners.

Transaction discipline: every write goes through ``StoryStateStore.transaction``,
which is re-entrant, so a repository call joins an outer transaction instead of
opening a second connection or committing it halfway.
"""

from __future__ import annotations

import datetime
import math
import sqlite3
import uuid
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from .story_canonical import canonical_hash
from .story_rag_index_contracts import DenseHit, SourceStamp, decode_vector
from .story_rag_index_schema import (
    INDEX_TABLES,
    LEGACY_TABLE,
    PHASES,
    SCHEMA_VERSION,
    ensure_legacy_rag_table,
    ensure_index_schema,
    index_schema_present,
    legacy_table_present,
)
from .story_rag_native import BACKEND_NATIVE, backend_policy, prepare_native
from .story_state import StoryStateStore
from .knowledge_store import KnowledgeStore

# Candidate SQL for the dense arm.  It reads only the columns the scoring loop
# needs — never the whole row, never the stored ``text`` of every chunk.
DENSE_CANDIDATE_SQL = """
SELECT v.path, v.chunk_index, v.chunk_start, v.content_hash, v.embedding_blob
FROM story_rag_index_vectors v
JOIN story_rag_index_documents d
  ON d.project_id = v.project_id AND d.generation_id = v.generation_id AND d.path = v.path
JOIN temp.rag_query_paths p
  ON p.query_token = :query_token AND p.project_id = v.project_id AND p.path = v.path
WHERE v.project_id = :project_id
  AND v.generation_id = :generation_id
  AND v.space_id = :space_id
  AND d.state = 'ready'
  AND d.content_hash = v.content_hash
  AND (
    :use_token_guard = 0
    OR EXISTS (
      SELECT 1 FROM story_rag_index_tokens t
      JOIN temp.rag_query_tokens q ON q.token = t.token
      WHERE q.query_token = :query_token AND q.project_id = v.project_id
        AND t.project_id = v.project_id AND t.generation_id = v.generation_id
        AND t.path = v.path AND t.chunk_index = v.chunk_index
    )
  )
"""

DENSE_CANDIDATE_NATIVE_SQL = """
WITH eligible AS (
  SELECT v.path, v.chunk_index, v.chunk_start, v.content_hash, v.embedding_blob
  FROM story_rag_index_vectors v
  JOIN story_rag_index_documents d
    ON d.project_id = v.project_id AND d.generation_id = v.generation_id AND d.path = v.path
  JOIN temp.rag_query_paths p
    ON p.query_token = :query_token AND p.project_id = v.project_id AND p.path = v.path
  WHERE v.project_id = :project_id
    AND v.generation_id = :generation_id
    AND v.space_id = :space_id
    AND d.state = 'ready'
    AND d.content_hash = v.content_hash
    AND (
      :use_token_guard = 0
      OR EXISTS (
        SELECT 1 FROM story_rag_index_tokens t
        JOIN temp.rag_query_tokens q ON q.token = t.token
        WHERE q.query_token = :query_token AND q.project_id = v.project_id
          AND t.project_id = v.project_id AND t.generation_id = v.generation_id
          AND t.path = v.path AND t.chunk_index = v.chunk_index
      )
    )
), scored AS (
  SELECT path, chunk_index, chunk_start, content_hash,
         1.0 - vec_distance_cosine(embedding_blob, :query_blob) AS similarity
  FROM eligible
  -- Keep every candidate, but fence flattening so the window reuses each score.
  -- OFFSET works on SQLite versions predating AS MATERIALIZED (3.35).
  LIMIT -1 OFFSET 0
), best AS (
  SELECT path, chunk_index, chunk_start, content_hash, similarity,
         row_number() OVER (PARTITION BY path ORDER BY similarity DESC, chunk_index ASC) AS ordinal
  FROM scored
)
SELECT path, chunk_index, chunk_start, content_hash, similarity
FROM best
WHERE ordinal = 1
ORDER BY similarity DESC, path ASC
LIMIT :limit
"""

_TEMP_PATHS_DDL = """
CREATE TEMP TABLE IF NOT EXISTS rag_query_paths (
    query_token TEXT NOT NULL,
    project_id TEXT NOT NULL,
    path TEXT NOT NULL,
    PRIMARY KEY (query_token, project_id, path)
)
"""

_TEMP_TOKENS_DDL = """
CREATE TEMP TABLE IF NOT EXISTS rag_query_tokens (
    query_token TEXT NOT NULL,
    project_id TEXT NOT NULL,
    token TEXT NOT NULL,
    PRIMARY KEY (query_token, project_id, token)
)
"""

_MANIFEST_KIND = "rag-index-manifest"


class RagIndexConflict(RuntimeError):
    """A staging or publication step no longer matches the project index head."""


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")


def _positive_int(value: Any, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _non_negative_int(value: Any, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _generation_id(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError("generation_id must not be empty")
    return text


def _validated_blob(blob: Any, dimensions: int) -> tuple[float, ...]:
    """Decode and validate a stored float32 vector; refuse bad dimensions or a zero vector."""

    if not isinstance(blob, (bytes, bytearray, memoryview)):
        raise ValueError("embedding_blob must be bytes")
    values = decode_vector(bytes(blob), dimensions)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("embedding_blob contains a non-finite value")
    if not any(value != 0.0 for value in values):
        raise ValueError("embedding_blob must not be all zeros")
    return values


def _cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if len(left) != len(right):
        raise ValueError("dimension mismatch")
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (left_norm * right_norm)))


def _manifest_hash(documents: Mapping[str, str]) -> str:
    """Canonical fingerprint of a ``{path: content_hash}`` source manifest."""

    return canonical_hash({
        "kind": _MANIFEST_KIND,
        "documents": {str(path): str(value) for path, value in sorted(documents.items())},
    })


class RagIndexRepository:
    """Project-scoped SQL over the derived index tables."""

    def __init__(self, store: StoryStateStore) -> None:
        self.story_store = store
        self.project_id = store.project_id
        self.store = KnowledgeStore(store.knowledge_db_path, store.project_id)

    # ------------------------------------------------------------------ schema
    def ensure_schema(self) -> None:
        with self.store.transaction(immediate=True) as connection:
            ensure_index_schema(connection)
            ensure_legacy_rag_table(connection)
        self._migrate_legacy_story_rows()

    def _migrate_legacy_story_rows(self) -> None:
        """Move this project's old derived rows, then clear their legacy copies.

        The copy and completion marker share one Knowledge transaction. Clearing
        the Story copy happens afterward and is safe to repeat after a crash.
        """

        table_names = (*INDEX_TABLES, LEGACY_TABLE)
        source_rows: dict[str, list[dict[str, Any]]] = {}
        with self.story_store._connect() as source:
            existing = {
                str(row[0])
                for row in source.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            for table in table_names:
                if table not in existing:
                    continue
                source_columns = [
                    str(row[1]) for row in source.execute(f'PRAGMA table_info("{table}")')
                ]
                if "project_id" not in source_columns:
                    continue
                projection = ", ".join(f'"{column}"' for column in source_columns)
                rows = source.execute(
                    f'SELECT {projection} FROM "{table}" WHERE project_id = ?',
                    (self.project_id,),
                ).fetchall()
                source_rows[table] = [dict(row) for row in rows]

        migration_key = "story-rag-index-to-knowledge-v1"
        if not self.store.has_migration(migration_key):
            with self.store.transaction(immediate=True) as destination:
                ensure_index_schema(destination)
                ensure_legacy_rag_table(destination)
                for table, rows in source_rows.items():
                    if not rows:
                        continue
                    destination_columns = {
                        str(row[1])
                        for row in destination.execute(f'PRAGMA table_info("{table}")')
                    }
                    columns = [key for key in rows[0] if key in destination_columns]
                    if "project_id" not in columns:
                        raise RagIndexConflict(f"legacy {table} rows have no project identity")
                    column_sql = ", ".join(f'"{column}"' for column in columns)
                    placeholders = ", ".join("?" for _ in columns)
                    destination.executemany(
                        f'INSERT OR REPLACE INTO "{table}" ({column_sql}) VALUES ({placeholders})',
                        [tuple(row.get(column) for column in columns) for row in rows],
                    )
                    migrated_count = int(
                        destination.execute(
                            f'SELECT COUNT(*) FROM "{table}" WHERE project_id = ?',
                            (self.project_id,),
                        ).fetchone()[0]
                    )
                    if migrated_count != len(rows):
                        raise RagIndexConflict(f"legacy {table} migration count mismatch")
                destination.execute(
                    """INSERT OR IGNORE INTO knowledge_store_migrations
                       (project_id, migration_key, completed_at) VALUES (?, ?, ?)""",
                    (
                        self.project_id,
                        migration_key,
                        datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds"),
                    ),
                )

        if source_rows:
            with self.story_store.transaction(immediate=True) as source:
                for table in source_rows:
                    source.execute(
                        f'DELETE FROM "{table}" WHERE project_id = ?', (self.project_id,)
                    )

    def _head(self, connection: Any) -> dict[str, Any] | None:
        row = connection.execute(
            "SELECT project_id, schema_version, root_key, config_id, space_id, dimensions, "
            "active_generation, building_generation, revision, phase, build_job_id "
            "FROM story_rag_index_heads WHERE project_id = ?",
            (self.project_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def _require_head(self, connection: Any) -> dict[str, Any]:
        head = self._head(connection)
        if head is None:
            raise RagIndexConflict("the project index head is missing")
        return head

    def read_status(self, root_key: str, expected_config_id: str) -> dict[str, Any]:
        """Read-only status; never creates a table, never calls a provider."""

        with self.store._connect() as connection:
            present = index_schema_present(connection)
            head = self._head(connection) if present else None

        status: dict[str, Any] = {
            "project_id": self.project_id,
            "tables_present": present,
            "schema_version": SCHEMA_VERSION if present else None,
            "expected_config_id": str(expected_config_id),
            "root_key": str(root_key),
            "config_id": None,
            "space_id": None,
            "dimensions": None,
            "active_generation": None,
            "building_generation": None,
            "revision": 0,
            "build_job_id": None,
            "stored_phase": None,
            "root_matches": False,
            "config_matches": False,
            "phase": "missing",
        }
        if head is None:
            return status

        root_matches = head["root_key"] == str(root_key)
        config_matches = head["config_id"] == str(expected_config_id)
        stored_phase = str(head["phase"])
        if stored_phase == "unavailable":
            phase = "unavailable"
        elif head["building_generation"]:
            phase = "refreshing"
        elif not root_matches or not config_matches:
            phase = "dirty"
        elif head["active_generation"] is None:
            phase = "missing"
        else:
            phase = "ready"
        status.update({
            "schema_version": int(head["schema_version"]),
            "config_id": head["config_id"],
            "space_id": head["space_id"],
            "dimensions": head["dimensions"],
            "active_generation": head["active_generation"],
            "building_generation": head["building_generation"],
            "revision": int(head["revision"]),
            "build_job_id": head["build_job_id"],
            "stored_phase": stored_phase,
            "root_matches": root_matches,
            "config_matches": config_matches,
            "phase": phase,
        })
        return status

    # --------------------------------------------------------------- staging
    def begin_generation(
        self, *, generation_id: str, root_key: str, config_id: str, space_id: str,
        dimensions: int, expected_revision: int, phase: str = "refreshing",
        build_job_id: str | None = None,
    ) -> dict[str, Any]:
        """Start (or resume) staging into a new generation without publishing it."""

        generation = _generation_id(generation_id)
        if phase not in PHASES:
            raise ValueError(f"unsupported phase: {phase!r}")
        if not str(root_key or "").strip() or not str(config_id or "").strip() or not str(space_id or "").strip():
            raise ValueError("root_key, config_id and space_id must not be empty")
        expected = _non_negative_int(expected_revision, name="expected_revision")
        size = _positive_int(dimensions, name="dimensions")
        now = _now()
        with self.store.transaction(immediate=True) as connection:
            head = self._head(connection)
            if head is None:
                if expected != 0:
                    raise RagIndexConflict("revision")
                connection.execute(
                    "INSERT INTO story_rag_index_heads (project_id, schema_version, root_key, config_id, "
                    "space_id, dimensions, active_generation, building_generation, revision, phase, "
                    "build_job_id, updated_at) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, 0, ?, ?, ?)",
                    (self.project_id, SCHEMA_VERSION, str(root_key), str(config_id), str(space_id),
                     size, generation, phase, build_job_id, now),
                )
            else:
                if int(head["revision"]) != expected:
                    raise RagIndexConflict("revision")
                building = head["building_generation"]
                if building is not None and str(building) != generation:
                    raise RagIndexConflict("a generation is already building for this project")
                connection.execute(
                    "UPDATE story_rag_index_heads SET schema_version = ?, root_key = ?, config_id = ?, "
                    "space_id = ?, dimensions = ?, building_generation = ?, phase = ?, build_job_id = ?, "
                    "updated_at = ? WHERE project_id = ?",
                    (SCHEMA_VERSION, str(root_key), str(config_id), str(space_id), size, generation,
                     phase, build_job_id, now, self.project_id),
                )
        return self.read_status(root_key, config_id)

    def _require_staging(
        self, connection: Any, head: dict[str, Any] | None, generation_id: str, expected_revision: int
    ) -> dict[str, Any]:
        if head is None:
            raise RagIndexConflict("the project index head is missing")
        if int(head["revision"]) != expected_revision:
            raise RagIndexConflict("revision")
        allowed = {head["active_generation"], head["building_generation"]} - {None}
        if generation_id not in allowed:
            raise RagIndexConflict("generation is not staged for this project")
        return head

    def _prepare_chunks(
        self, chunks: Sequence[Mapping[str, Any]], dimensions: int
    ) -> list[tuple[int, int, str, bytes, list[str]]]:
        prepared: list[tuple[int, int, str, bytes, list[str]]] = []
        seen: set[int] = set()
        for chunk in chunks:
            if not isinstance(chunk, Mapping):
                raise ValueError("a chunk must be a mapping")
            index = _non_negative_int(chunk.get("chunk_index"), name="chunk_index")
            if index in seen:
                raise ValueError("chunk_index must be unique within a document")
            seen.add(index)
            start = _non_negative_int(chunk.get("chunk_start"), name="chunk_start")
            text = chunk.get("text")
            if not isinstance(text, str):
                raise ValueError("chunk text must be a string")
            blob = chunk.get("embedding_blob")
            _validated_blob(blob, dimensions)
            tokens = chunk.get("tokens") or ()
            if isinstance(tokens, (str, bytes)) or not isinstance(tokens, Iterable):
                raise ValueError("chunk tokens must be an iterable of strings")
            token_list = sorted({str(token) for token in tokens if str(token)})
            prepared.append((index, start, text, bytes(blob), token_list))
        return prepared

    def _delete_document_rows(self, connection: Any, generation_id: str, path: str) -> None:
        for table in ("story_rag_index_tokens", "story_rag_index_vectors", "story_rag_index_documents"):
            connection.execute(
                f"DELETE FROM {table} WHERE project_id = ? AND generation_id = ? AND path = ?",
                (self.project_id, generation_id, path),
            )

    def replace_document(
        self, *, generation_id: str, expected_revision: int, source: SourceStamp,
        chunks: Sequence[Mapping[str, Any]],
    ) -> None:
        """Stage one file version: document row plus vectors and tokens in one write."""

        generation = _generation_id(generation_id)
        expected = _non_negative_int(expected_revision, name="expected_revision")
        if not isinstance(source, SourceStamp):
            raise ValueError("source must be a SourceStamp")
        with self.store.transaction(immediate=True) as connection:
            head = self._require_staging(connection, self._head(connection), generation, expected)
            dimensions = head["dimensions"]
            if dimensions is None:
                raise RagIndexConflict("the generation has no vector dimensions")
            prepared = self._prepare_chunks(chunks, int(dimensions))
            self._delete_document_rows(connection, generation, source.path)
            now = _now()
            connection.execute(
                "INSERT INTO story_rag_index_documents (project_id, generation_id, path, content_hash, "
                "size, mtime_ns, ctime_ns, state, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'ready', ?)",
                (self.project_id, generation, source.path, source.content_hash, source.size,
                 source.mtime_ns, source.ctime_ns, now),
            )
            if prepared:
                connection.executemany(
                    "INSERT INTO story_rag_index_vectors (project_id, generation_id, path, chunk_index, "
                    "space_id, content_hash, chunk_start, text, embedding_blob) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(self.project_id, generation, source.path, index, head["space_id"],
                      source.content_hash, start, text, blob)
                     for index, start, text, blob, _tokens in prepared],
                )
                connection.executemany(
                    "INSERT INTO story_rag_index_tokens (project_id, generation_id, path, chunk_index, token) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [(self.project_id, generation, source.path, index, token)
                     for index, _start, _text, _blob, tokens in prepared for token in tokens],
                )

    def remove_document(self, *, generation_id: str, expected_revision: int, path: str) -> None:
        """Stage the disappearance of a file (document, vectors and tokens)."""

        generation = _generation_id(generation_id)
        expected = _non_negative_int(expected_revision, name="expected_revision")
        relative = str(path or "").strip()
        if not relative:
            raise ValueError("path must not be empty")
        with self.store.transaction(immediate=True) as connection:
            self._require_staging(connection, self._head(connection), generation, expected)
            self._delete_document_rows(connection, generation, relative)

    # ------------------------------------------------------------- publication
    def _generation_ids(self, connection: Any) -> set[str]:
        found: set[str] = set()
        for table in ("story_rag_index_documents", "story_rag_index_vectors", "story_rag_index_tokens"):
            found.update(
                str(row[0])
                for row in connection.execute(
                    f"SELECT DISTINCT generation_id FROM {table} WHERE project_id = ?", (self.project_id,)
                )
            )
        return found

    def _delete_generation(self, connection: Any, generation_id: str) -> int:
        removed = 0
        for table in ("story_rag_index_tokens", "story_rag_index_vectors", "story_rag_index_documents"):
            cursor = connection.execute(
                f"DELETE FROM {table} WHERE project_id = ? AND generation_id = ?",
                (self.project_id, generation_id),
            )
            removed += int(cursor.rowcount or 0)
        return removed

    def cleanup_legacy(self) -> int:
        """Delete only this project's historical rows; never drops the legacy table."""

        with self.store.transaction(immediate=True) as connection:
            return self._cleanup_legacy(connection)

    def _cleanup_legacy(self, connection: Any) -> int:
        if not legacy_table_present(connection):
            return 0
        cursor = connection.execute(
            "DELETE FROM story_rag_chunks WHERE project_id = ?", (self.project_id,)
        )
        return int(cursor.rowcount or 0)

    def staged_manifest_hash(self, generation_id: str) -> str:
        generation = _generation_id(generation_id)
        with self.store._connect() as connection:
            if not index_schema_present(connection):
                raise RagIndexConflict("the derived index schema is missing")
            documents = {
                str(row["path"]): str(row["content_hash"])
                for row in connection.execute(
                    "SELECT path, content_hash FROM story_rag_index_documents "
                    "WHERE project_id = ? AND generation_id = ? AND state = 'ready'",
                    (self.project_id, generation),
                )
            }
        return _manifest_hash(documents)

    def publish_generation(
        self, *, generation_id: str, expected_revision: int, expected_config_id: str,
        manifest_hash: str, cleanup_superseded: bool = True,
    ) -> dict[str, Any]:
        """Verify the staged generation and switch the active pointer atomically."""

        generation = _generation_id(generation_id)
        expected = _non_negative_int(expected_revision, name="expected_revision")
        expected_config = str(expected_config_id or "").strip()
        if not expected_config:
            raise ValueError("expected_config_id must not be empty")
        if not isinstance(manifest_hash, str) or not manifest_hash:
            raise ValueError("manifest_hash must not be empty")

        with self.store.transaction(immediate=True) as connection:
            head = self._require_head(connection)
            if int(head["revision"]) != expected:
                raise RagIndexConflict("revision")
            if head["building_generation"] != generation:
                raise RagIndexConflict("generation is not the one being built")
            if str(head["config_id"]) != expected_config:
                raise RagIndexConflict("config")
            documents = [
                dict(row)
                for row in connection.execute(
                    "SELECT path, content_hash, state FROM story_rag_index_documents "
                    "WHERE project_id = ? AND generation_id = ?",
                    (self.project_id, generation),
                )
            ]
            for document in documents:
                if document["state"] not in {"ready", "deleted"}:
                    raise RagIndexConflict(f"document state {document['state']!r} cannot be published")
            staged_manifest = {
                str(document["path"]): str(document["content_hash"])
                for document in documents if document["state"] == "ready"
            }
            if _manifest_hash(staged_manifest) != manifest_hash:
                raise RagIndexConflict("manifest does not match the staged generation")
            inconsistent = connection.execute(
                "SELECT count(*) FROM story_rag_index_vectors v "
                "JOIN story_rag_index_documents d ON d.project_id = v.project_id "
                "AND d.generation_id = v.generation_id AND d.path = v.path "
                "WHERE v.project_id = ? AND v.generation_id = ? "
                "AND (d.state != 'ready' OR d.content_hash != v.content_hash)",
                (self.project_id, generation),
            ).fetchone()[0]
            if inconsistent:
                raise RagIndexConflict("staged vectors do not match their documents")

            legacy_removed = self._cleanup_legacy(connection) if cleanup_superseded else 0
            generations_removed = 0
            if cleanup_superseded:
                for other in sorted(self._generation_ids(connection)):
                    if other == generation:
                        continue
                    self._delete_generation(connection, other)
                    generations_removed += 1
            connection.execute(
                "UPDATE story_rag_index_heads SET active_generation = ?, building_generation = NULL, "
                "phase = 'ready', revision = ?, updated_at = ? WHERE project_id = ?",
                (generation, expected + 1, _now(), self.project_id),
            )
        return {
            "project_id": self.project_id,
            "generation_id": generation,
            "active_generation": generation,
            "revision": expected + 1,
            "manifest_hash": manifest_hash,
            "legacy_rows_removed": legacy_removed,
            "generations_removed": generations_removed,
        }

    def cleanup_superseded_generations(self, *, active_generation: str) -> dict[str, int]:
        """Remove old derived rows only after the caller has durably settled its job."""

        active = _generation_id(active_generation)
        with self.store.transaction(immediate=True) as connection:
            head = self._require_head(connection)
            if str(head["active_generation"] or "") != active:
                raise RagIndexConflict("generation is no longer the active index")
            generations_removed = 0
            for other in sorted(self._generation_ids(connection)):
                if other == active or other == head["building_generation"]:
                    continue
                self._delete_generation(connection, other)
                generations_removed += 1
            legacy_removed = self._cleanup_legacy(connection)
        return {"generations_removed": generations_removed, "legacy_rows_removed": legacy_removed}

    def rollback_published_generation(
        self,
        *,
        generation_id: str,
        expected_published_revision: int,
        previous_head: Mapping[str, Any],
    ) -> bool:
        """Compensate a published generation if its separate durable job did not settle.

        Knowledge and story jobs live in separate SQLite files. This compare-and-swap
        restores the prior pointer only while the failed worker still owns the head;
        a newer publication is never overwritten. Revisions stay monotonic across the
        publish/compensate pair so a preview cannot reuse an observed intermediate head.
        """

        generation = _generation_id(generation_id)
        published_revision = _non_negative_int(
            expected_published_revision, name="expected_published_revision"
        )
        with self.store.transaction(immediate=True) as connection:
            head = self._require_head(connection)
            if (
                int(head["revision"]) != published_revision
                or str(head["active_generation"] or "") != generation
            ):
                return False
            if int(previous_head.get("revision") or 0) != published_revision - 1:
                return False

            previous_active = previous_head.get("active_generation")
            previous_building = previous_head.get("building_generation")
            root_key = str(previous_head.get("root_key") or head["root_key"])
            config_id = str(previous_head.get("config_id") or head["config_id"])
            space_id = str(previous_head.get("space_id") or head["space_id"])
            dimensions = int(previous_head.get("dimensions") or head["dimensions"])
            schema_version = int(previous_head.get("schema_version") or head["schema_version"])
            phase = str(
                previous_head.get("stored_phase")
                or ("ready" if previous_active else "missing")
            )
            build_job_id = previous_head.get("build_job_id")
            connection.execute(
                "UPDATE story_rag_index_heads SET schema_version = ?, root_key = ?, config_id = ?, "
                "space_id = ?, dimensions = ?, active_generation = ?, building_generation = ?, "
                "revision = ?, phase = ?, build_job_id = ?, updated_at = ? WHERE project_id = ?",
                (
                    schema_version,
                    root_key,
                    config_id,
                    space_id,
                    dimensions,
                    previous_active,
                    previous_building,
                    published_revision + 1,
                    phase,
                    build_job_id,
                    _now(),
                    self.project_id,
                ),
            )
            if generation not in {previous_active, previous_building}:
                self._delete_generation(connection, generation)
        return True

    # ----------------------------------------------------------------- query
    def _require_active_generation(self, connection: Any, generation_id: str) -> dict[str, Any]:
        if not index_schema_present(connection):
            raise RagIndexConflict("the derived index schema is missing")
        head = self._head(connection)
        if head is None or head["active_generation"] != generation_id:
            raise RagIndexConflict("generation is not the active index")
        return head

    def document_hashes(self, generation_id: str) -> dict[str, str]:
        """Ready document versions of one generation, for change detection."""

        generation = _generation_id(generation_id)
        with self.store._connect() as connection:
            if not index_schema_present(connection):
                return {}
            return {
                str(row["path"]): str(row["content_hash"])
                for row in connection.execute(
                    "SELECT path, content_hash FROM story_rag_index_documents "
                    "WHERE project_id = ? AND generation_id = ? AND state = 'ready' ORDER BY path",
                    (self.project_id, generation),
                )
            }

    def active_generation_id(self) -> str:
        """当前生效的索引代；没有就返回空串。"""

        with self.store._connect() as connection:
            if not index_schema_present(connection):
                return ""
            head = self._head(connection)
            return str(head["active_generation"] or "") if head else ""

    def token_document_frequency(self, generation_id: str) -> tuple[dict[str, int], int]:
        """每个 token 出现在多少个 chunk 里，以及这一代的 chunk 总数。

        本地哈希向量要用它算 IDF：没有 IDF 时"的""一"这类高频 bigram 主导方向，
        任意两段的余弦都被抬到 0.5 上下（实测中位 0.548），稠密通道就失去了区分力。
        """

        generation = _generation_id(generation_id)
        with self.store._connect() as connection:
            if not index_schema_present(connection):
                return {}, 0
            rows = connection.execute(
                "SELECT token, COUNT(*) AS n FROM story_rag_index_tokens "
                "WHERE project_id = ? AND generation_id = ? GROUP BY token",
                (self.project_id, generation),
            ).fetchall()
            total = connection.execute(
                "SELECT COUNT(*) FROM story_rag_index_vectors "
                "WHERE project_id = ? AND generation_id = ?",
                (self.project_id, generation),
            ).fetchone()[0]
        return {str(row["token"]): int(row["n"]) for row in rows}, int(total)

    def document_paths(self, generation_id: str) -> list[str]:
        """Ready document paths of one generation, in stable order."""

        generation = _generation_id(generation_id)
        with self.store._connect() as connection:
            if not index_schema_present(connection):
                return []
            return [
                str(row["path"])
                for row in connection.execute(
                    "SELECT path FROM story_rag_index_documents "
                    "WHERE project_id = ? AND generation_id = ? AND state = 'ready' ORDER BY path",
                    (self.project_id, generation),
                )
            ]

    def document_stamps(self, generation_id: str) -> dict[str, tuple[SourceStamp, str]]:
        """Stored file stamps and state per path, for a metadata-only reconcile."""

        generation = _generation_id(generation_id)
        with self.store._connect() as connection:
            if not index_schema_present(connection):
                return {}
            rows = connection.execute(
                "SELECT path, content_hash, size, mtime_ns, ctime_ns, state FROM story_rag_index_documents "
                "WHERE project_id = ? AND generation_id = ?",
                (self.project_id, generation),
            ).fetchall()
        return {
            str(row["path"]): (
                SourceStamp(
                    path=str(row["path"]), content_hash=str(row["content_hash"]),
                    size=int(row["size"]), mtime_ns=int(row["mtime_ns"]), ctime_ns=int(row["ctime_ns"]),
                ),
                str(row["state"]),
            )
            for row in rows
        }

    def vector_count(self, generation_id: str) -> int:
        """Chunk count without fetching a single BLOB."""

        generation = _generation_id(generation_id)
        with self.store._connect() as connection:
            if not index_schema_present(connection):
                return 0
            return int(connection.execute(
                "SELECT count(*) FROM story_rag_index_vectors WHERE project_id = ? AND generation_id = ?",
                (self.project_id, generation),
            ).fetchone()[0])

    def ready_document_count(self, generation_id: str) -> int:
        generation = _generation_id(generation_id)
        with self.store._connect() as connection:
            if not index_schema_present(connection):
                return 0
            return int(connection.execute(
                "SELECT count(*) FROM story_rag_index_documents "
                "WHERE project_id = ? AND generation_id = ? AND state = 'ready'",
                (self.project_id, generation),
            ).fetchone()[0])

    def document_state_counts(self, generation_id: str) -> dict[str, int]:
        """Per-state document counts for the public status shape (no content read)."""

        generation = _generation_id(generation_id)
        counts = {"ready": 0, "dirty": 0, "deleted": 0, "error": 0}
        with self.store._connect() as connection:
            if not index_schema_present(connection):
                return counts
            for row in connection.execute(
                "SELECT state, count(*) AS n FROM story_rag_index_documents "
                "WHERE project_id = ? AND generation_id = ? GROUP BY state",
                (self.project_id, generation),
            ):
                counts[str(row["state"])] = int(row["n"])
        return counts

    def mark_dirty(self, paths: Sequence[str], *, generation_id: str | None = None) -> int:
        """Mark stored documents dirty after a successful author write.

        Only the active generation is marked: a generation being built holds staged
        work that must not be thrown away by a later save.
        """

        wanted = [str(path) for path in paths if str(path)]
        if not wanted:
            return 0
        with self.store.transaction(immediate=True) as connection:
            head = self._head(connection)
            if head is None:
                return 0
            generation = generation_id or head["active_generation"]
            if not generation:
                return 0
            updated = 0
            for path in wanted:
                cursor = connection.execute(
                    "UPDATE story_rag_index_documents SET state = 'dirty', updated_at = ? "
                    "WHERE project_id = ? AND generation_id = ? AND path = ? AND state = 'ready'",
                    (_now(), self.project_id, generation, path),
                )
                updated += int(cursor.rowcount or 0)
            return updated

    def mark_dirty_prefix(self, prefix: str, *, generation_id: str | None = None) -> int:
        """Mark a whole subtree dirty (a trashed folder is a delete for every note under it)."""

        text = str(prefix or "").strip("/")
        if not text:
            return 0
        escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        with self.store.transaction(immediate=True) as connection:
            head = self._head(connection)
            if head is None:
                return 0
            generation = generation_id or head["active_generation"]
            if not generation:
                return 0
            cursor = connection.execute(
                "UPDATE story_rag_index_documents SET state = 'dirty', updated_at = ? "
                "WHERE project_id = ? AND generation_id = ? AND state = 'ready' AND path LIKE ? ESCAPE '\\'",
                (_now(), self.project_id, generation, f"{escaped}/%"),
            )
            return int(cursor.rowcount or 0)

    @staticmethod
    def _policy_for(backend: str) -> str:
        if backend == "python":
            return "python"
        if backend in {"auto", "sqlite-vec"}:
            return backend_policy()
        raise ValueError(f"unsupported backend: {backend!r}")

    def dense_backend(self, backend: str = "auto") -> dict[str, Any]:
        """Which scorer this connection would use; never guessed from the install."""

        policy = self._policy_for(backend)
        with self.store._connect() as connection:
            return prepare_native(connection, policy=policy)

    def query_dense(
        self, *, generation_id: str, space_id: str, query_blob: bytes,
        allowed_paths: Sequence[str], query_tokens: Sequence[str] | None,
        limit: int, backend: str,
    ) -> list[DenseHit]:
        """Bounded candidate scan over one active generation; scoring stays explicit."""

        generation = _generation_id(generation_id)
        policy = self._policy_for(backend)
        top = _positive_int(limit, name="limit")
        paths = [str(path) for path in allowed_paths]
        tokens = None if query_tokens is None else [str(token) for token in query_tokens]

        with self.store._connect() as connection:
            head = self._require_active_generation(connection, generation)
            dimensions = head["dimensions"]
            if dimensions is None:
                raise RagIndexConflict("the active generation has no vector dimensions")
            query_values = _validated_blob(query_blob, int(dimensions))
            resolution = prepare_native(connection, policy=policy)
            if resolution["backend"] != BACKEND_NATIVE and backend == "sqlite-vec":
                raise RagIndexConflict(
                    f"native backend requested but unavailable: {resolution['reason']}"
                )

            query_token = uuid.uuid4().hex
            connection.execute(_TEMP_PATHS_DDL)
            connection.execute(_TEMP_TOKENS_DDL)
            try:
                if paths:
                    connection.executemany(
                        "INSERT OR IGNORE INTO temp.rag_query_paths (query_token, project_id, path) "
                        "VALUES (?, ?, ?)",
                        [(query_token, self.project_id, path) for path in paths],
                    )
                if tokens is not None and tokens:
                    connection.executemany(
                        "INSERT OR IGNORE INTO temp.rag_query_tokens (query_token, project_id, token) "
                        "VALUES (?, ?, ?)",
                        [(query_token, self.project_id, token) for token in tokens],
                    )
                params = {
                    "query_token": query_token,
                    "project_id": self.project_id,
                    "generation_id": generation,
                    "space_id": str(space_id),
                    "use_token_guard": 0 if tokens is None else 1,
                }
                if resolution["backend"] == BACKEND_NATIVE:
                    try:
                        rows = connection.execute(
                            DENSE_CANDIDATE_NATIVE_SQL,
                            {**params, "query_blob": bytes(query_blob), "limit": top},
                        ).fetchall()
                    except sqlite3.Error as exc:
                        # 原生函数碰到存坏的 BLOB 会直接报 SQLite 错误：这是"这份数据不可核实"，
                        # 不能以裸异常穿出去，也不能静默地拉黑整张表。
                        raise RagIndexConflict(
                            f"the native scorer rejected a stored vector: {type(exc).__name__}"
                        ) from exc
                    return [
                        DenseHit(
                            path=str(row["path"]),
                            chunk_index=int(row["chunk_index"]),
                            chunk_start=int(row["chunk_start"]),
                            content_hash=str(row["content_hash"]),
                            generation_id=generation,
                            similarity=max(-1.0, min(1.0, float(row["similarity"]))),
                        )
                        for row in rows
                    ]

                best: dict[str, tuple[float, int, int, str]] = {}
                for row in connection.execute(DENSE_CANDIDATE_SQL, params):
                    similarity = _cosine(query_values, decode_vector(row["embedding_blob"], int(dimensions)))
                    index = int(row["chunk_index"])
                    current = best.get(str(row["path"]))
                    if current is None or similarity > current[0] or (
                        similarity == current[0] and index < current[1]
                    ):
                        best[str(row["path"])] = (
                            similarity, index, int(row["chunk_start"]), str(row["content_hash"])
                        )
            finally:
                connection.execute(
                    "DELETE FROM temp.rag_query_paths WHERE query_token = ?", (query_token,)
                )
                connection.execute(
                    "DELETE FROM temp.rag_query_tokens WHERE query_token = ?", (query_token,)
                )

        ordered = sorted(best.items(), key=lambda item: (-item[1][0], item[0]))[:top]
        return [
            DenseHit(
                path=path,
                chunk_index=values[1],
                chunk_start=values[2],
                content_hash=values[3],
                generation_id=generation,
                similarity=values[0],
            )
            for path, values in ordered
        ]

    # ---------------------------------------------------------------- legacy
    def legacy_chunks(self) -> list[dict[str, Any]]:
        """Read the legacy rows *without* their provider-only vectors.

        The stored ``embedding_json`` belongs to no declared vector space, so the
        migration must re-embed ``text`` through the model callback instead of
        promoting those bytes into a generation.
        """

        with self.store._connect() as connection:
            if not legacy_table_present(connection):
                return []
            rows = connection.execute(
                "SELECT path, chunk_index, content_hash, text FROM story_rag_chunks "
                "WHERE project_id = ? ORDER BY path, chunk_index",
                (self.project_id,),
            ).fetchall()
        return [dict(row) for row in rows]
