"""Project-scoped SQLite storage with explicit transactions.

The V1 database is the only writable source of truth.  Markdown/JSON imports
and exports are adapters around this storage layer.  A ProjectSession carries
its project identity explicitly so two projects cannot accidentally share a
mutable global root.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
import shutil
from typing import Iterator
import uuid


SCHEMA_VERSION = 4


class StorageError(RuntimeError):
    """Raised when a project cannot be opened or its schema is invalid."""


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS project_meta (
    project_id TEXT PRIMARY KEY,
    schema_version INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    setup_json TEXT NOT NULL DEFAULT '{}',
    rag_settings_json TEXT NOT NULL DEFAULT '{}',
    model_settings_json TEXT NOT NULL DEFAULT '{}',
    head_commit_id TEXT,
    workspace_revision INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS chapters (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    legacy_id TEXT,
    volume_id TEXT,
    display_order INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    pov TEXT NOT NULL DEFAULT '',
    pov_entity_id TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    current_revision_id TEXT,
    current_contract_revision_id TEXT,
    UNIQUE(project_id, display_order)
);

CREATE TABLE IF NOT EXISTS chapter_participants (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    entity_id TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'participant',
    status TEXT NOT NULL DEFAULT 'active',
    source_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(project_id, chapter_id, entity_id, role)
);

CREATE TABLE IF NOT EXISTS chapter_revisions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    body TEXT NOT NULL,
    body_sha256 TEXT NOT NULL,
    source_sha256 TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS contract_revisions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    contract_json TEXT NOT NULL,
    contract_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS entities (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    legacy_id TEXT,
    entity_type TEXT NOT NULL,
    name TEXT NOT NULL,
    definition TEXT NOT NULL DEFAULT '',
    aliases_json TEXT NOT NULL DEFAULT '[]',
    profile_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'active',
    visibility TEXT NOT NULL DEFAULT 'public',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(project_id, name, entity_type)
);

CREATE TABLE IF NOT EXISTS facts (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    subject_entity_id TEXT,
    subject TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_entity_id TEXT,
    object TEXT NOT NULL,
    valid_from TEXT,
    valid_to TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    source_json TEXT NOT NULL DEFAULT '{}',
    direction TEXT NOT NULL DEFAULT 'directed',
    visibility TEXT NOT NULL DEFAULT 'public',
    source_type TEXT NOT NULL DEFAULT 'author',
    confidence TEXT NOT NULL DEFAULT 'confirmed',
    revision_id TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS relations (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    from_entity_id TEXT,
    to_entity_id TEXT,
    relation_type TEXT NOT NULL,
    valid_from TEXT,
    valid_to TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    source_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS knowledge_assertions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    character_id TEXT NOT NULL,
    fact_id TEXT NOT NULL,
    state TEXT NOT NULL,
    learned_at TEXT,
    source_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS plot_threads (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
);

CREATE TABLE IF NOT EXISTS proposals (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    proposal_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    base_commit_id TEXT,
    input_revision TEXT,
    source_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending'
);

CREATE TABLE IF NOT EXISTS candidate_batches (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    chapter_id TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL,
    input_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ready'
);

CREATE TABLE IF NOT EXISTS candidates (
    id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES candidate_batches(id) ON DELETE CASCADE,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'candidate'
);

CREATE TABLE IF NOT EXISTS card_sets (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    input_fingerprint TEXT NOT NULL,
    input_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ready',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS story_cards (
    id TEXT PRIMARY KEY,
    card_set_id TEXT NOT NULL REFERENCES card_sets(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    instruction TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 1.0,
    position INTEGER NOT NULL,
    locked INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ready'
);

CREATE TABLE IF NOT EXISTS story_memories (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    level TEXT NOT NULL,
    source_revision_id TEXT,
    payload_json TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ready',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS memory_chunks (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    memory_id TEXT REFERENCES story_memories(id) ON DELETE CASCADE,
    source_ref_json TEXT NOT NULL DEFAULT '{}',
    normalized_text TEXT NOT NULL,
    lexical_terms TEXT NOT NULL DEFAULT '',
    embedding_json TEXT,
    embedding_provider TEXT,
    embedding_model TEXT,
    embedding_dimensions INTEGER,
    index_generation TEXT,
    content_sha256 TEXT,
    chunker_version TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS embedding_indexes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    index_generation TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    normalization TEXT NOT NULL DEFAULT 'none',
    content_sha256 TEXT NOT NULL DEFAULT '',
    model_revision TEXT NOT NULL DEFAULT '',
    chunker_version TEXT NOT NULL DEFAULT 'v1',
    status TEXT NOT NULL DEFAULT 'ready',
    activated INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(project_id, index_generation)
);

CREATE TABLE IF NOT EXISTS generation_sessions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    card_set_id TEXT NOT NULL REFERENCES card_sets(id) ON DELETE CASCADE,
    mode TEXT NOT NULL DEFAULT 'direction',
    status TEXT NOT NULL DEFAULT 'ready',
    chapter_revision_id TEXT NOT NULL,
    contract_revision_id TEXT,
    head_commit_id TEXT,
    workspace_revision INTEGER NOT NULL,
    card_set_fingerprint TEXT NOT NULL,
    context_json TEXT NOT NULL,
    context_fingerprint TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL,
    stale_reason TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS direction_options (
    id TEXT PRIMARY KEY,
    generation_id TEXT NOT NULL REFERENCES generation_sessions(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    model_call_id TEXT,
    status TEXT NOT NULL DEFAULT 'available',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(generation_id, position)
);

CREATE TABLE IF NOT EXISTS direction_decisions (
    id TEXT PRIMARY KEY,
    generation_id TEXT NOT NULL REFERENCES generation_sessions(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    selected_ids_json TEXT NOT NULL,
    locked_beats_json TEXT NOT NULL,
    merged_payload_json TEXT,
    decision_fingerprint TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(generation_id, decision_fingerprint)
);

CREATE TABLE IF NOT EXISTS draft_runs (
    id TEXT PRIMARY KEY,
    generation_id TEXT NOT NULL REFERENCES generation_sessions(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL,
    result_json TEXT,
    model_call_id TEXT,
    status TEXT NOT NULL DEFAULT 'queued',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS audit_reports (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    input_fingerprint TEXT NOT NULL,
    report_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'complete'
);

CREATE TABLE IF NOT EXISTS story_analysis_runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    workspace_revision INTEGER NOT NULL,
    input_fingerprint TEXT NOT NULL,
    scope_json TEXT NOT NULL DEFAULT '{}',
    error_json TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS story_analysis_findings (
    id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL REFERENCES story_analysis_runs(id) ON DELETE CASCADE,
    code TEXT NOT NULL,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    source_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS findings (
    id TEXT PRIMARY KEY,
    audit_id TEXT NOT NULL REFERENCES audit_reports(id) ON DELETE CASCADE,
    rule_id TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    source_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'active'
);

CREATE TABLE IF NOT EXISTS waivers (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    finding_fingerprint TEXT NOT NULL,
    scope TEXT NOT NULL,
    reason TEXT NOT NULL,
    input_revision TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS canon_commits (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    parent_commit_id TEXT,
    commit_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS checkpoints (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    restored_from TEXT,
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    task TEXT NOT NULL,
    status TEXT NOT NULL,
    input_json TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 0,
    lease_token TEXT,
    lease_expires_at TEXT,
    worker_id TEXT,
    result_json TEXT,
    error_json TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS job_events (
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(job_id, seq)
);

CREATE TABLE IF NOT EXISTS model_calls (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    job_id TEXT,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL,
    usage_json TEXT NOT NULL DEFAULT '{}',
    duration_ms INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS legacy_imports (
    import_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    source_sha256 TEXT NOT NULL,
    report_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(project_id, source_sha256)
);

CREATE TABLE IF NOT EXISTS idempotency_records (
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    idempotency_key TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    result_id TEXT NOT NULL,
    PRIMARY KEY(project_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_meta(project_id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4()}"


@dataclass(frozen=True)
class ProjectSession:
    """An explicit handle for one project database."""

    root: Path
    database_path: Path
    project_id: str
    workspace_revision: int

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.database_path,
            timeout=10,
            isolation_level=None,
            check_same_thread=False,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        connection.execute("PRAGMA synchronous = FULL")
        return connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    def refresh(self) -> "ProjectSession":
        connection = self.connect()
        try:
            row = connection.execute(
                "SELECT workspace_revision FROM project_meta WHERE project_id = ?",
                (self.project_id,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            raise StorageError(f"project metadata missing: {self.project_id}")
        return ProjectSession(self.root, self.database_path, self.project_id, int(row[0]))

    def bump_revision(self, connection: sqlite3.Connection) -> int:
        connection.execute(
            "UPDATE project_meta SET workspace_revision = workspace_revision + 1, updated_at = CURRENT_TIMESTAMP WHERE project_id = ?",
            (self.project_id,),
        )
        return int(
            connection.execute(
                "SELECT workspace_revision FROM project_meta WHERE project_id = ?",
                (self.project_id,),
            ).fetchone()[0]
        )


def _configure_database(connection: sqlite3.Connection) -> None:
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    connection.execute("PRAGMA synchronous = FULL")


def _ensure_compatible_columns(connection: sqlite3.Connection) -> None:
    """Apply additive migrations needed by early T00 databases."""

    columns = {row[1] for row in connection.execute("PRAGMA table_info(project_meta)")}
    if "title" not in columns:
        connection.execute("ALTER TABLE project_meta ADD COLUMN title TEXT NOT NULL DEFAULT ''")
    if "workspace_revision" not in columns:
        connection.execute("ALTER TABLE project_meta ADD COLUMN workspace_revision INTEGER NOT NULL DEFAULT 0")
    if "created_at" not in columns:
        connection.execute("ALTER TABLE project_meta ADD COLUMN created_at TEXT")
    if "updated_at" not in columns:
        connection.execute("ALTER TABLE project_meta ADD COLUMN updated_at TEXT")
    if "setup_json" not in columns:
        connection.execute("ALTER TABLE project_meta ADD COLUMN setup_json TEXT NOT NULL DEFAULT '{}'")
    if "rag_settings_json" not in columns:
        connection.execute("ALTER TABLE project_meta ADD COLUMN rag_settings_json TEXT NOT NULL DEFAULT '{}'")
    if "model_settings_json" not in columns:
        connection.execute("ALTER TABLE project_meta ADD COLUMN model_settings_json TEXT NOT NULL DEFAULT '{}'")
    if "head_commit_id" not in columns:
        connection.execute("ALTER TABLE project_meta ADD COLUMN head_commit_id TEXT")
    chapter_columns = {row[1] for row in connection.execute("PRAGMA table_info(chapters)")}
    if "pov_entity_id" not in chapter_columns:
        connection.execute("ALTER TABLE chapters ADD COLUMN pov_entity_id TEXT")
    if "current_contract_revision_id" not in chapter_columns:
        connection.execute("ALTER TABLE chapters ADD COLUMN current_contract_revision_id TEXT")
    job_columns = {row[1] for row in connection.execute("PRAGMA table_info(jobs)")}
    if "lease_expires_at" not in job_columns:
        connection.execute("ALTER TABLE jobs ADD COLUMN lease_expires_at TEXT")
    if "worker_id" not in job_columns:
        connection.execute("ALTER TABLE jobs ADD COLUMN worker_id TEXT")
    draft_columns = {row[1] for row in connection.execute("PRAGMA table_info(draft_runs)")}
    if "model_call_id" not in draft_columns:
        connection.execute("ALTER TABLE draft_runs ADD COLUMN model_call_id TEXT")
    chunk_columns = {row[1] for row in connection.execute("PRAGMA table_info(memory_chunks)")}
    if "content_sha256" not in chunk_columns:
        connection.execute("ALTER TABLE memory_chunks ADD COLUMN content_sha256 TEXT")
    if "chunker_version" not in chunk_columns:
        connection.execute("ALTER TABLE memory_chunks ADD COLUMN chunker_version TEXT")
    index_columns = {row[1] for row in connection.execute("PRAGMA table_info(embedding_indexes)")}
    if "content_sha256" not in index_columns:
        connection.execute("ALTER TABLE embedding_indexes ADD COLUMN content_sha256 TEXT NOT NULL DEFAULT ''")
    if "model_revision" not in index_columns:
        connection.execute("ALTER TABLE embedding_indexes ADD COLUMN model_revision TEXT NOT NULL DEFAULT ''")
    if "chunker_version" not in index_columns:
        connection.execute("ALTER TABLE embedding_indexes ADD COLUMN chunker_version TEXT NOT NULL DEFAULT 'v1'")
    if "status" not in index_columns:
        connection.execute("ALTER TABLE embedding_indexes ADD COLUMN status TEXT NOT NULL DEFAULT 'ready'")
    if "activated" not in index_columns:
        connection.execute("ALTER TABLE embedding_indexes ADD COLUMN activated INTEGER NOT NULL DEFAULT 0")
    fact_columns = {row[1] for row in connection.execute("PRAGMA table_info(facts)")}
    if "subject_entity_id" not in fact_columns:
        connection.execute("ALTER TABLE facts ADD COLUMN subject_entity_id TEXT")
    if "object_entity_id" not in fact_columns:
        connection.execute("ALTER TABLE facts ADD COLUMN object_entity_id TEXT")
    entity_columns = {row[1] for row in connection.execute("PRAGMA table_info(entities)")}
    if "status" not in entity_columns:
        connection.execute("ALTER TABLE entities ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")
    if "visibility" not in entity_columns:
        connection.execute("ALTER TABLE entities ADD COLUMN visibility TEXT NOT NULL DEFAULT 'public'")
    if "created_at" not in entity_columns:
        connection.execute("ALTER TABLE entities ADD COLUMN created_at TEXT")
    if "updated_at" not in entity_columns:
        connection.execute("ALTER TABLE entities ADD COLUMN updated_at TEXT")
    if "profile_json" not in entity_columns:
        connection.execute("ALTER TABLE entities ADD COLUMN profile_json TEXT NOT NULL DEFAULT '{}'")
    analysis_columns = {row[1] for row in connection.execute("PRAGMA table_info(story_analysis_runs)")}
    if "error_json" not in analysis_columns:
        connection.execute("ALTER TABLE story_analysis_runs ADD COLUMN error_json TEXT")
    relation_columns = {row[1] for row in connection.execute("PRAGMA table_info(relations)")}
    if "direction" not in relation_columns:
        connection.execute("ALTER TABLE relations ADD COLUMN direction TEXT NOT NULL DEFAULT 'directed'")
    if "visibility" not in relation_columns:
        connection.execute("ALTER TABLE relations ADD COLUMN visibility TEXT NOT NULL DEFAULT 'public'")
    if "source_type" not in relation_columns:
        connection.execute("ALTER TABLE relations ADD COLUMN source_type TEXT NOT NULL DEFAULT 'author'")
    if "confidence" not in relation_columns:
        connection.execute("ALTER TABLE relations ADD COLUMN confidence TEXT NOT NULL DEFAULT 'confirmed'")
    if "revision_id" not in relation_columns:
        connection.execute("ALTER TABLE relations ADD COLUMN revision_id TEXT")
    if "created_at" not in relation_columns:
        connection.execute("ALTER TABLE relations ADD COLUMN created_at TEXT")
    if "updated_at" not in relation_columns:
        connection.execute("ALTER TABLE relations ADD COLUMN updated_at TEXT")
    connection.execute("UPDATE project_meta SET created_at = COALESCE(created_at, CURRENT_TIMESTAMP), updated_at = COALESCE(updated_at, CURRENT_TIMESTAMP)")
    connection.execute("UPDATE entities SET created_at = COALESCE(created_at, CURRENT_TIMESTAMP), updated_at = COALESCE(updated_at, CURRENT_TIMESTAMP)")
    connection.execute("UPDATE relations SET created_at = COALESCE(created_at, CURRENT_TIMESTAMP), updated_at = COALESCE(updated_at, CURRENT_TIMESTAMP)")


def open_project(path: str | Path, *, title: str = "未命名小说") -> ProjectSession:
    """Create or open a project and verify its schema."""

    root = Path(path).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    database_path = root / "storyos.db"
    if database_path.exists():
        legacy_connection = sqlite3.connect(database_path, timeout=10)
        try:
            legacy_row = legacy_connection.execute("SELECT schema_version FROM project_meta LIMIT 1").fetchone()
        except sqlite3.DatabaseError:
            legacy_row = None
        finally:
            legacy_connection.close()
        if legacy_row is not None and int(legacy_row[0]) < SCHEMA_VERSION:
            backup_dir = root / "migration-backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            backup_path = backup_dir / f"storyos-schema-{int(legacy_row[0])}-to-{SCHEMA_VERSION}-{uuid.uuid4().hex[:10]}.db"
            shutil.copy2(database_path, backup_path)
    connection = sqlite3.connect(database_path, timeout=10)
    try:
        _configure_database(connection)
        connection.executescript(SCHEMA_SQL)
        _ensure_compatible_columns(connection)
        row = connection.execute(
            "SELECT project_id, schema_version, workspace_revision FROM project_meta LIMIT 1"
        ).fetchone()
        if row is None:
            project_id = _new_id("project")
            connection.execute(
                "INSERT INTO project_meta (project_id, schema_version, title) VALUES (?, ?, ?)",
                (project_id, SCHEMA_VERSION, title),
            )
            revision = 0
        else:
            project_id, schema_version, revision = row
            if int(schema_version) > SCHEMA_VERSION:
                raise StorageError(
                    f"unsupported project schema {schema_version}; expected {SCHEMA_VERSION}"
                )
            if int(schema_version) < SCHEMA_VERSION:
                connection.execute(
                    "UPDATE project_meta SET schema_version = ?, updated_at = CURRENT_TIMESTAMP WHERE project_id = ?",
                    (SCHEMA_VERSION, project_id),
                )
                schema_version = SCHEMA_VERSION
        connection.commit()
    finally:
        connection.close()
    return ProjectSession(root, database_path, str(project_id), int(revision))


def json_dumps(value: object) -> str:
    """Stable JSON encoding used for persisted domain payloads."""

    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
