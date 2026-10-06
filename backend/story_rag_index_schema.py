"""Plain-table DDL for the rebuildable RAG index.

The four ``story_rag_index_*`` tables are ordinary tables: no ``vec0`` virtual
table, no UDF-based CHECK, no trigger or view that needs a native function.  The
optional native extension only accelerates scoring, so a plain connection
without it must still be able to ``PRAGMA table_info``, ``SELECT`` and
``backup`` every one of them.  The derived schema version lives on
``story_rag_index_heads.schema_version``; the database-level ``user_version``
and the authoritative story ``SCHEMA_VERSION`` are deliberately untouched.

The legacy ``story_rag_chunks`` table keeps its historical shape here too, so
``story_rag._ensure_rag_index_table`` is a one-line delegation instead of a
second copy of the same SQL.
"""

from __future__ import annotations

import sqlite3

SCHEMA_VERSION = 1
LEGACY_TABLE = "story_rag_chunks"
INDEX_TABLES = (
    "story_rag_index_heads",
    "story_rag_index_documents",
    "story_rag_index_vectors",
    "story_rag_index_tokens",
)
PHASES = ("missing", "ready", "dirty", "refreshing", "unavailable")
DOCUMENT_STATES = ("ready", "dirty", "deleted", "error")

_LEGACY_DDL = """
CREATE TABLE IF NOT EXISTS story_rag_chunks (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    path TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    text TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    embedding_provider TEXT NOT NULL DEFAULT 'builtin-local',
    updated_at TEXT NOT NULL,
    UNIQUE(project_id, path, chunk_index)
)
"""

_INDEX_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS story_rag_index_heads (
        project_id TEXT PRIMARY KEY,
        schema_version INTEGER NOT NULL,
        root_key TEXT NOT NULL,
        config_id TEXT NOT NULL,
        space_id TEXT NOT NULL,
        dimensions INTEGER,
        active_generation TEXT,
        building_generation TEXT,
        revision INTEGER NOT NULL DEFAULT 0,
        phase TEXT NOT NULL DEFAULT 'missing',
        build_job_id TEXT,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS story_rag_index_documents (
        project_id TEXT NOT NULL,
        generation_id TEXT NOT NULL,
        path TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        size INTEGER NOT NULL,
        mtime_ns INTEGER NOT NULL,
        ctime_ns INTEGER NOT NULL,
        state TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (project_id, generation_id, path)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_story_rag_index_documents_state"
    " ON story_rag_index_documents(project_id, generation_id, state)",
    """
    CREATE TABLE IF NOT EXISTS story_rag_index_vectors (
        project_id TEXT NOT NULL,
        generation_id TEXT NOT NULL,
        path TEXT NOT NULL,
        chunk_index INTEGER NOT NULL,
        space_id TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        chunk_start INTEGER NOT NULL,
        text TEXT NOT NULL,
        embedding_blob BLOB NOT NULL CHECK(typeof(embedding_blob) = 'blob'),
        PRIMARY KEY (project_id, generation_id, path, chunk_index)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_story_rag_index_vectors_space"
    " ON story_rag_index_vectors(project_id, generation_id, space_id, path)",
    """
    CREATE TABLE IF NOT EXISTS story_rag_index_tokens (
        project_id TEXT NOT NULL,
        generation_id TEXT NOT NULL,
        path TEXT NOT NULL,
        chunk_index INTEGER NOT NULL,
        token TEXT NOT NULL,
        PRIMARY KEY (project_id, generation_id, path, chunk_index, token)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_story_rag_index_tokens_token"
    " ON story_rag_index_tokens(project_id, generation_id, token, path, chunk_index)",
)


def ensure_legacy_rag_table(connection: sqlite3.Connection) -> None:
    """Create/upgrade the historical ``story_rag_chunks`` table (unchanged shape)."""

    connection.execute(_LEGACY_DDL)
    columns = {row[1] for row in connection.execute(f"PRAGMA table_info({LEGACY_TABLE})")}
    if "embedding_provider" not in columns:
        connection.execute(
            f"ALTER TABLE {LEGACY_TABLE} ADD COLUMN embedding_provider TEXT NOT NULL DEFAULT 'builtin-local'"
        )
    connection.execute(
        f"CREATE INDEX IF NOT EXISTS idx_story_rag_chunks_project_path ON {LEGACY_TABLE}(project_id, path)"
    )


def ensure_index_schema(connection: sqlite3.Connection) -> None:
    """Create the four derived tables and their conditional indexes."""

    for statement in _INDEX_DDL:
        connection.execute(statement)


def index_schema_present(connection: sqlite3.Connection) -> bool:
    names = {str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return set(INDEX_TABLES) <= names


def legacy_table_present(connection: sqlite3.Connection) -> bool:
    names = {str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return LEGACY_TABLE in names
