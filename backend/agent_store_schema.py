"""Agent SQLite schema: DDL, indexes, and version gating.

`AgentStore` owns the connection, the lock and the write gate; this module owns
what gets created inside that connection. Moving the DDL out keeps the store from
being both the transaction owner and the schema textbook.

Split plan: docs/superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any, Mapping

from .agent_store_util import _attempt_usage_json, _json, _now
from .schema_versions import AGENT_SCHEMA_VERSION as CURRENT_AGENT_SCHEMA_VERSION
from .story_state import StoryStateError, StoryStateStore



AGENT_TASK_SUMMARY_SCHEMA_VERSION = 4


AGENT_TASK_BATCH_SCHEMA_VERSION = 5


AGENT_TASK_BATCH_CONTROL_SCHEMA_VERSION = 6


AGENT_ARTIFACT_LINEAGE_SCHEMA_VERSION = 7


AGENT_ATTEMPT_USAGE_SCHEMA_VERSION = 8


AGENT_EVENT_RECOVERY_SCHEMA_VERSION = 9


AGENT_CONTEXT_COMPRESSION_SCHEMA_VERSION = 10


AGENT_SESSION_KNOWLEDGE_SCHEMA_VERSION = 11


AGENT_CONTEXT_PREPARATION_SCHEMA_VERSION = 12


AGENT_SCHEMA_VERSION = CURRENT_AGENT_SCHEMA_VERSION


AGENT_EVENT_RECOVERY_PROTOCOL_VERSION = 1


AGENT_TASK_LINK_SCHEMA_VERSION = 3


def agent_task_tables(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }


def ensure_agent_identity_table(connection: sqlite3.Connection) -> None:
    """Create Agent identities without a cross-database Story foreign key."""

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_profiles (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL DEFAULT 'StoryIDE Agent',
            memory_revision INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_profiles_project "
        "ON agent_profiles(project_id, id)"
    )


def create_event_recovery_tables(connection: sqlite3.Connection) -> None:
    """Install project-scoped event watermarks and durable recovery projections."""

    connection.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_sessions_project_id "
        "ON agent_v2_sessions(project_id, id)"
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_event_state (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            epoch TEXT NOT NULL,
            last_sequence INTEGER NOT NULL CHECK(last_sequence >= 0),
            earliest_replayable_sequence INTEGER NOT NULL CHECK(earliest_replayable_sequence >= 1),
            snapshot_watermark INTEGER NOT NULL DEFAULT 0 CHECK(snapshot_watermark >= 0),
            protocol_version INTEGER NOT NULL,
            cleanup_enabled INTEGER NOT NULL DEFAULT 0 CHECK(cleanup_enabled IN (0, 1)),
            updated_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_event_snapshots (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            epoch TEXT NOT NULL,
            snapshot_schema_version INTEGER NOT NULL,
            watermark INTEGER NOT NULL CHECK(watermark >= 0),
            projection_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_event_snapshots_watermark "
        "ON agent_v2_event_snapshots(project_id, session_id, watermark)"
    )


def create_task_session_indexes(connection: sqlite3.Connection) -> None:
    """Enforce request and logical link uniqueness, including nullable item links."""

    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_task_sessions_request
        ON agent_v2_task_sessions(project_id, request_id)"""
    )
    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_task_sessions_task_scope
        ON agent_v2_task_sessions(project_id, task_id, session_id)
        WHERE item_id IS NULL"""
    )
    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_task_sessions_item_scope
        ON agent_v2_task_sessions(project_id, task_id, item_id, session_id)
        WHERE item_id IS NOT NULL"""
    )


def create_task_summary_indexes(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_task_summaries_request
        ON agent_v2_task_summaries(project_id, request_id)"""
    )


def create_task_decision_indexes(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_task_decisions_request
        ON agent_v2_task_decisions(project_id, request_id)"""
    )
    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_task_decisions_accept_request
        ON agent_v2_task_decisions(project_id, accept_request_id)
        WHERE accept_request_id IS NOT NULL"""
    )


def create_task_batch_tables(connection: sqlite3.Connection) -> None:
    """Install project-scoped batch/item bindings to existing Agent attempts."""

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_task_batches (
            batch_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            request_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'planned',
            control_version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, batch_id),
            UNIQUE(project_id, request_id),
            FOREIGN KEY(project_id, task_id)
                REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_task_batch_items (
            batch_item_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            batch_id TEXT NOT NULL,
            item_id TEXT NOT NULL,
            ordinal INTEGER NOT NULL,
            turn_id TEXT,
            attempt_id TEXT,
            run_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, batch_item_id),
            UNIQUE(project_id, batch_id, item_id),
            UNIQUE(project_id, batch_id, ordinal),
            UNIQUE(project_id, turn_id),
            UNIQUE(project_id, attempt_id),
            FOREIGN KEY(project_id, batch_id)
                REFERENCES agent_v2_task_batches(project_id, batch_id) ON DELETE CASCADE,
            FOREIGN KEY(project_id, task_id, item_id)
                REFERENCES agent_v2_task_items(project_id, task_id, item_id) ON DELETE CASCADE,
            FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE SET NULL,
            FOREIGN KEY(attempt_id) REFERENCES agent_v2_attempts(id) ON DELETE SET NULL
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_task_batches_task "
        "ON agent_v2_task_batches(project_id, task_id, created_at, batch_id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_task_batch_items_order "
        "ON agent_v2_task_batch_items(project_id, batch_id, ordinal, batch_item_id)"
    )


def create_task_batch_control_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_task_batch_controls (
            control_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            batch_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            request_hash TEXT NOT NULL,
            action TEXT NOT NULL CHECK(action IN ('pause', 'resume')),
            expected_control_version INTEGER NOT NULL,
            result_control_version INTEGER NOT NULL,
            result_status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(project_id, control_id),
            UNIQUE(project_id, batch_id, request_id),
            FOREIGN KEY(project_id, batch_id)
                REFERENCES agent_v2_task_batches(project_id, batch_id) ON DELETE CASCADE
        )"""
    )


def create_context_compression_tables(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_context_compressions (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            operation_id TEXT NOT NULL,
            request_hash TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN (
                'running', 'preview_ready', 'failed', 'canceled', 'outcome_unknown', 'confirmed'
            )),
            source_history_fingerprint TEXT NOT NULL,
            covered_history_fingerprint TEXT NOT NULL,
            scope_fingerprint TEXT NOT NULL,
            covered_message_count INTEGER NOT NULL CHECK(covered_message_count >= 0),
            expected_checkpoint_version INTEGER NOT NULL CHECK(expected_checkpoint_version >= 0),
            summary_text TEXT NOT NULL DEFAULT '',
            error_code TEXT NOT NULL DEFAULT '',
            error_message TEXT NOT NULL DEFAULT '',
            version INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(project_id, operation_id),
            UNIQUE(project_id, session_id, operation_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_task_batch_controls_batch "
        "ON agent_v2_task_batch_controls(project_id, batch_id, created_at, control_id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_context_compressions_session "
        "ON agent_v2_context_compressions(project_id, session_id, created_at, operation_id)"
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_context_checkpoints (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            version INTEGER NOT NULL CHECK(version >= 1),
            summary_text TEXT NOT NULL CHECK(length(summary_text) BETWEEN 1 AND 24000),
            source_history_fingerprint TEXT NOT NULL,
            covered_history_fingerprint TEXT NOT NULL,
            covered_message_count INTEGER NOT NULL CHECK(covered_message_count >= 0),
            scope_fingerprint TEXT NOT NULL,
            operation_id TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE,
            FOREIGN KEY(project_id, session_id, operation_id)
                REFERENCES agent_v2_context_compressions(project_id, session_id, operation_id)
                ON DELETE CASCADE
        )"""
    )


def create_session_knowledge_tables(connection: sqlite3.Connection) -> None:
    """Install per-session continuation summaries and rebuildable history search."""

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_session_summaries (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            source_turn_id TEXT NOT NULL,
            scope_fingerprint TEXT NOT NULL,
            summary_text TEXT NOT NULL CHECK(length(summary_text) BETWEEN 1 AND 8000),
            summary_sha256 TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1),
            updated_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE,
            FOREIGN KEY(source_turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_history_messages (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            speaker TEXT NOT NULL CHECK(speaker IN ('user', 'assistant')),
            content TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id, turn_id, speaker),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE,
            FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_history_messages_turn "
        "ON agent_v2_history_messages(project_id, session_id, turn_id, speaker)"
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_history_terms (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            speaker TEXT NOT NULL CHECK(speaker IN ('user', 'assistant')),
            term TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id, turn_id, speaker, term),
            FOREIGN KEY(project_id, session_id, turn_id, speaker)
                REFERENCES agent_v2_history_messages(project_id, session_id, turn_id, speaker)
                ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_history_terms_lookup "
        "ON agent_v2_history_terms(project_id, term, session_id, turn_id, speaker)"
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_history_index_state (
            project_id TEXT PRIMARY KEY,
            mode TEXT NOT NULL CHECK(mode IN ('fts5', 'sqlite_bigrams')),
            needs_rebuild INTEGER NOT NULL DEFAULT 1 CHECK(needs_rebuild IN (0, 1)),
            updated_at TEXT NOT NULL
        )"""
    )
    mode = "fts5"
    try:
        connection.execute(
            """CREATE VIRTUAL TABLE IF NOT EXISTS agent_v2_history_search_fts USING fts5(
                project_id UNINDEXED,
                session_id UNINDEXED,
                turn_id UNINDEXED,
                speaker UNINDEXED,
                terms,
                tokenize='unicode61 remove_diacritics 2'
            )"""
        )
        connection.execute("SELECT 1 FROM agent_v2_history_search_fts LIMIT 0")
    except sqlite3.OperationalError:
        mode = "sqlite_bigrams"
    now = _now()
    projects = connection.execute(
        "SELECT DISTINCT project_id FROM agent_v2_sessions ORDER BY project_id"
    ).fetchall()
    for row in projects:
        connection.execute(
            """INSERT INTO agent_v2_history_index_state(project_id, mode, needs_rebuild, updated_at)
            VALUES (?, ?, 1, ?) ON CONFLICT(project_id) DO NOTHING""",
            (str(row[0]), mode, now),
        )


def create_context_preparation_tables(connection: sqlite3.Connection) -> None:
    """Persist bounded author-reviewed context bundles until they are submitted."""

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_context_preparations (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            preparation_id TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            input_fingerprint TEXT NOT NULL,
            source_generation TEXT,
            memory_revision INTEGER NOT NULL,
            bundle_json TEXT NOT NULL,
            dependencies_json TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id, preparation_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_context_preparations_expiry "
        "ON agent_v2_context_preparations(project_id, session_id, expires_at, created_at)"
    )
def preflight_task_schema(connection: sqlite3.Connection) -> int:
    """Reject an unknown/partial task schema before Agent initialization writes."""

    tables = agent_task_tables(connection)
    task_tables = {
        "agent_v2_tasks",
        "agent_v2_task_items",
        "agent_v2_task_sessions",
        "agent_v2_task_summaries",
        "agent_v2_task_decisions",
    }
    batch_tables = {"agent_v2_task_batches", "agent_v2_task_batch_items"}
    batch_control_table = "agent_v2_task_batch_controls"
    event_recovery_tables = {"agent_v2_event_state", "agent_v2_event_snapshots"}
    compression_tables = {"agent_v2_context_compressions", "agent_v2_context_checkpoints"}
    session_knowledge_tables = {
        "agent_v2_session_summaries",
        "agent_v2_history_messages",
        "agent_v2_history_terms",
        "agent_v2_history_index_state",
    }
    context_preparation_tables = {"agent_v2_context_preparations"}
    if "agent_v2_schema_meta" not in tables:
        if (
            task_tables | event_recovery_tables | compression_tables
            | session_knowledge_tables | context_preparation_tables
        ) & tables:
            raise StoryStateError("Agent task schema marker is missing; refusing to modify this database")
        return 1  # The pre-N Agent v2 schema was unversioned and is treated as v1.

    columns = {
        str(row[1])
        for row in connection.execute('PRAGMA table_info("agent_v2_schema_meta")').fetchall()
    }
    if not {"id", "schema_version"}.issubset(columns):
        raise StoryStateError("Agent schema metadata is invalid")
    row = connection.execute(
        "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
    ).fetchone()
    if row is None:
        raise StoryStateError("Agent schema metadata is incomplete")
    try:
        version = int(row[0])
    except (TypeError, ValueError) as exc:
        raise StoryStateError("Agent schema metadata is invalid") from exc
    if version < 1 or version > AGENT_SCHEMA_VERSION:
        raise StoryStateError(
            f"unsupported Agent schema version: {version} (supported: {AGENT_SCHEMA_VERSION})"
        )
    if version < AGENT_EVENT_RECOVERY_SCHEMA_VERSION and event_recovery_tables & tables:
        raise StoryStateError("Agent event recovery schema is partially upgraded; refusing to modify this database")
    if version < AGENT_CONTEXT_COMPRESSION_SCHEMA_VERSION and compression_tables & tables:
        raise StoryStateError("Agent context compression schema is partially upgraded; refusing to modify this database")
    if version < AGENT_SESSION_KNOWLEDGE_SCHEMA_VERSION and session_knowledge_tables & tables:
        raise StoryStateError("Agent session knowledge schema is partially upgraded; refusing to modify this database")
    if version < AGENT_CONTEXT_PREPARATION_SCHEMA_VERSION and context_preparation_tables & tables:
        raise StoryStateError("Agent context preparation schema is partially upgraded; refusing to modify this database")
    if version == 1 and (task_tables | batch_tables | {batch_control_table}) & tables:
        raise StoryStateError("Agent task schema is partially upgraded; refusing to modify this database")
    if version >= 2:
        missing = task_tables - tables
        if missing:
            raise StoryStateError(
                "Agent task schema is incomplete: " + ", ".join(sorted(missing))
            )
        required_columns = {
            "agent_v2_tasks": {
                "task_id", "project_id", "request_id", "request_hash", "title",
                "status", "control_version", "created_at", "updated_at",
            },
            "agent_v2_task_items": {
                "item_id", "project_id", "task_id", "target_kind", "target_id",
                "base_version", "label", "ordinal", "status", "version",
                "created_at", "updated_at",
            },
            "agent_v2_task_sessions": {
                "link_id", "project_id", "task_id", "item_id", "session_id",
                "relation", "created_at",
            },
            "agent_v2_task_summaries": {
                "summary_id", "project_id", "task_id", "item_id", "revision",
                "status", "content_text", "source_turn_id", "source_artifact_id",
                "source_version", "version", "created_at", "updated_at",
            },
            "agent_v2_task_decisions": {
                "decision_id", "project_id", "task_id", "item_id", "revision",
                "status", "content_text", "source_turn_id", "source_artifact_id",
                "source_version", "accepted_at", "version", "created_at", "updated_at",
            },
        }
        if version >= 3:
            required_columns["agent_v2_task_sessions"].update({"request_id", "request_hash"})
        if version >= 4:
            required_columns["agent_v2_task_summaries"].update(
                {"request_id", "request_hash", "stale_reason"}
            )
            required_columns["agent_v2_task_decisions"].update(
                {
                    "request_id", "request_hash", "accept_request_id",
                    "accept_request_hash", "source_summary_id", "stale_reason",
                }
            )
        if version >= 5:
            missing_batches = batch_tables - tables
            if missing_batches:
                raise StoryStateError(
                    "Agent task batch schema is incomplete: "
                    + ", ".join(sorted(missing_batches))
                )
            required_columns["agent_v2_task_batches"] = {
                "batch_id", "project_id", "task_id", "request_id", "request_hash",
                "status", "control_version", "created_at", "updated_at",
            }
            required_columns["agent_v2_task_batch_items"] = {
                "batch_item_id", "project_id", "task_id", "batch_id", "item_id",
                "ordinal", "turn_id", "attempt_id", "run_id", "created_at", "updated_at",
            }
        if version >= 6:
            if batch_control_table not in tables:
                raise StoryStateError("Agent task batch control schema is incomplete")
            required_columns[batch_control_table] = {
                "control_id", "project_id", "task_id", "batch_id", "request_id",
                "request_hash", "action", "expected_control_version",
                "result_control_version", "result_status", "created_at",
            }
        if version >= AGENT_ARTIFACT_LINEAGE_SCHEMA_VERSION:
            required_columns.setdefault("agent_v2_artifacts", set()).add("parent_artifact_id")
        if version >= AGENT_ATTEMPT_USAGE_SCHEMA_VERSION:
            required_columns.setdefault("agent_v2_artifacts", set()).add("applied_result_json")
            required_columns.setdefault("agent_v2_attempts", set()).update(
                {"retry_of_attempt_id", "usage_json"}
            )
        if version >= AGENT_EVENT_RECOVERY_SCHEMA_VERSION:
            missing_event_tables = event_recovery_tables - tables
            if missing_event_tables:
                raise StoryStateError(
                    "Agent event recovery schema is incomplete: "
                    + ", ".join(sorted(missing_event_tables))
                )
            required_columns["agent_v2_event_state"] = {
                "project_id", "session_id", "epoch", "last_sequence",
                "earliest_replayable_sequence", "snapshot_watermark", "protocol_version",
                "cleanup_enabled", "updated_at",
            }
            required_columns["agent_v2_event_snapshots"] = {
                "project_id", "session_id", "epoch", "snapshot_schema_version",
                "watermark", "projection_json", "created_at",
            }
        if version >= AGENT_CONTEXT_COMPRESSION_SCHEMA_VERSION:
            missing_compression_tables = compression_tables - tables
            if missing_compression_tables:
                raise StoryStateError(
                    "Agent context compression schema is incomplete: "
                    + ", ".join(sorted(missing_compression_tables))
                )
            required_columns["agent_v2_context_compressions"] = {
                "project_id", "session_id", "operation_id", "request_hash", "status",
                "source_history_fingerprint", "scope_fingerprint", "covered_message_count",
                "covered_history_fingerprint",
                "expected_checkpoint_version", "summary_text", "error_code", "error_message",
                "version", "created_at", "updated_at",
            }
            required_columns["agent_v2_context_checkpoints"] = {
                "project_id", "session_id", "version", "summary_text",
                "source_history_fingerprint", "covered_message_count", "scope_fingerprint",
                "covered_history_fingerprint", "operation_id", "updated_at",
            }
        if version >= AGENT_SESSION_KNOWLEDGE_SCHEMA_VERSION:
            missing_session_knowledge = session_knowledge_tables - tables
            if missing_session_knowledge:
                raise StoryStateError(
                    "Agent session knowledge schema is incomplete: "
                    + ", ".join(sorted(missing_session_knowledge))
                )
            required_columns["agent_v2_session_summaries"] = {
                "project_id", "session_id", "source_turn_id", "scope_fingerprint",
                "summary_text", "summary_sha256", "version", "updated_at",
            }
            required_columns["agent_v2_history_messages"] = {
                "project_id", "session_id", "turn_id", "speaker", "content",
                "content_sha256", "created_at",
            }
            required_columns["agent_v2_history_terms"] = {
                "project_id", "session_id", "turn_id", "speaker", "term",
            }
            required_columns["agent_v2_history_index_state"] = {
                "project_id", "mode", "needs_rebuild", "updated_at",
            }
        if version >= AGENT_CONTEXT_PREPARATION_SCHEMA_VERSION:
            missing_context_preparations = context_preparation_tables - tables
            if missing_context_preparations:
                raise StoryStateError(
                    "Agent context preparation schema is incomplete: "
                    + ", ".join(sorted(missing_context_preparations))
                )
            required_columns["agent_v2_context_preparations"] = {
                "project_id", "session_id", "preparation_id", "fingerprint",
                "input_fingerprint", "source_generation", "memory_revision",
                "bundle_json", "dependencies_json", "expires_at", "created_at",
            }
        incomplete = []
        for table, required in required_columns.items():
            present = {
                str(column[1])
                for column in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
            }
            absent = required - present
            if absent:
                incomplete.append(f"{table} ({', '.join(sorted(absent))})")
        if incomplete:
            raise StoryStateError("Agent task schema is incomplete: " + "; ".join(incomplete))
    return version


def initialize_task_schema(connection: sqlite3.Connection) -> None:
    """Install the additive N02 schema and marker as one SQLite transaction."""

    version = preflight_task_schema(connection)
    if version == AGENT_SCHEMA_VERSION:
        return
    # The legacy Agent tables/columns above are idempotently prepared first.
    # Commit that compatibility step, then keep every N table and its version
    # marker atomic: a crash cannot leave unversioned task rows behind.
    connection.commit()
    connection.execute("BEGIN IMMEDIATE")
    try:
        current = connection.execute(
            "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
        ).fetchone() if "agent_v2_schema_meta" in agent_task_tables(connection) else None
        current_version = int(current[0]) if current is not None else 1
        if current_version > AGENT_SCHEMA_VERSION:
            raise StoryStateError(
                f"unsupported Agent schema version: {current_version} (supported: {AGENT_SCHEMA_VERSION})"
            )
        if current_version == AGENT_SCHEMA_VERSION:
            connection.commit()
            return
        if current_version == AGENT_TASK_BATCH_SCHEMA_VERSION:
            create_task_batch_control_table(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_TASK_BATCH_CONTROL_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_TASK_BATCH_CONTROL_SCHEMA_VERSION:
            artifact_columns = {
                str(row[1])
                for row in connection.execute('PRAGMA table_info("agent_v2_artifacts")').fetchall()
            }
            if "parent_artifact_id" not in artifact_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_artifacts ADD COLUMN parent_artifact_id TEXT"
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_v2_artifacts_parent "
                "ON agent_v2_artifacts(project_id, parent_artifact_id) "
                "WHERE parent_artifact_id IS NOT NULL"
            )
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_ARTIFACT_LINEAGE_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_ARTIFACT_LINEAGE_SCHEMA_VERSION:
            attempt_columns = {
                str(row[1])
                for row in connection.execute('PRAGMA table_info("agent_v2_attempts")').fetchall()
            }
            if "retry_of_attempt_id" not in attempt_columns:
                connection.execute("ALTER TABLE agent_v2_attempts ADD COLUMN retry_of_attempt_id TEXT")
            if "usage_json" not in attempt_columns:
                connection.execute("ALTER TABLE agent_v2_attempts ADD COLUMN usage_json TEXT")
            artifact_columns = {
                str(row[1])
                for row in connection.execute('PRAGMA table_info("agent_v2_artifacts")').fetchall()
            }
            if "applied_result_json" not in artifact_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_artifacts "
                    "ADD COLUMN applied_result_json TEXT NOT NULL DEFAULT '{}'"
                )
            # Before v8, only a successful turn retained usage. Associate that
            # snapshot with its successful current attempt; earlier failed runs
            # remain explicitly unknown because no durable evidence exists.
            rows = connection.execute(
                """SELECT attempt.id, turn.usage_json FROM agent_v2_attempts AS attempt
                JOIN agent_v2_turns AS turn ON turn.project_id = attempt.project_id
                  AND turn.id = attempt.turn_id AND turn.current_attempt_id = attempt.id
                WHERE attempt.status = 'succeeded' AND attempt.usage_json IS NULL
                  AND turn.usage_json IS NOT NULL AND turn.usage_json != '' AND turn.usage_json != '{}'"""
            ).fetchall()
            for row in rows:
                legacy_usage = _json(row["usage_json"], {})
                if isinstance(legacy_usage, Mapping):
                    normalized_usage = _attempt_usage_json(legacy_usage)
                    if normalized_usage is None:
                        continue
                    connection.execute(
                        "UPDATE agent_v2_attempts SET usage_json = ? WHERE id = ? AND usage_json IS NULL",
                        (normalized_usage, row["id"]),
                    )
            event_rows = connection.execute(
                """SELECT event.project_id, event.payload_json FROM agent_v2_events AS event
                WHERE event.type = 'artifact_applied'
                ORDER BY event.sequence""",
            ).fetchall()
            for event_row in event_rows:
                payload = _json(event_row["payload_json"], {})
                if not isinstance(payload, Mapping) or not payload.get("artifact_id"):
                    continue
                result = {
                    key: payload[key]
                    for key in ("operation_id", "document_id", "path", "content_sha256")
                    if key in payload
                }
                if result:
                    connection.execute(
                        "UPDATE agent_v2_artifacts SET applied_result_json = ? "
                        "WHERE project_id = ? AND artifact_id = ? AND status = 'applied' "
                        "AND applied_result_json = '{}'",
                        (
                            json.dumps(result, ensure_ascii=False, separators=(",", ":")),
                            event_row["project_id"],
                            payload["artifact_id"],
                        ),
                    )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_v2_attempts_retry_source "
                "ON agent_v2_attempts(project_id, retry_of_attempt_id) "
                "WHERE retry_of_attempt_id IS NOT NULL"
            )
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_ATTEMPT_USAGE_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_ATTEMPT_USAGE_SCHEMA_VERSION:
            create_event_recovery_tables(connection)
            now = _now()
            sessions = connection.execute(
                "SELECT id, project_id FROM agent_v2_sessions ORDER BY project_id, id"
            ).fetchall()
            for session in sessions:
                last_sequence = connection.execute(
                    "SELECT COALESCE(MAX(sequence), 0) FROM agent_v2_events "
                    "WHERE project_id = ? AND session_id = ?",
                    (session["project_id"], session["id"]),
                ).fetchone()[0]
                connection.execute(
                    """INSERT INTO agent_v2_event_state(
                        project_id, session_id, epoch, last_sequence,
                        earliest_replayable_sequence, snapshot_watermark,
                        protocol_version, cleanup_enabled, updated_at
                    ) VALUES (?, ?, ?, ?, 1, 0, ?, 0, ?)""",
                    (
                        session["project_id"], session["id"], uuid.uuid4().hex,
                        int(last_sequence), AGENT_EVENT_RECOVERY_PROTOCOL_VERSION, now,
                    ),
                )
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_EVENT_RECOVERY_SCHEMA_VERSION, now),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_EVENT_RECOVERY_SCHEMA_VERSION:
            create_context_compression_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CONTEXT_COMPRESSION_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CONTEXT_COMPRESSION_SCHEMA_VERSION:
            create_session_knowledge_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_SESSION_KNOWLEDGE_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == 4:
            create_task_batch_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_TASK_BATCH_SCHEMA_VERSION, _now()),
            )
            # Do not stamp a partial v5 shape as current (for example, if
            # an interrupted/manual migration left one table behind).
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_SESSION_KNOWLEDGE_SCHEMA_VERSION:
            create_context_preparation_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CONTEXT_PREPARATION_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return
        if current_version == 2:
            duplicate_unscoped = connection.execute(
                """SELECT 1 FROM agent_v2_task_sessions
                WHERE item_id IS NULL
                GROUP BY project_id, task_id, session_id
                HAVING COUNT(*) > 1 LIMIT 1"""
            ).fetchone()
            if duplicate_unscoped is not None:
                raise StoryStateError(
                    "Agent task session schema has duplicate task/session links; refusing to upgrade"
                )
            link_columns = {
                str(row[1])
                for row in connection.execute(
                    'PRAGMA table_info("agent_v2_task_sessions")'
                ).fetchall()
            }
            if "request_id" not in link_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_task_sessions "
                    "ADD COLUMN request_id TEXT NOT NULL DEFAULT ''"
                )
            if "request_hash" not in link_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_task_sessions "
                    "ADD COLUMN request_hash TEXT NOT NULL DEFAULT ''"
                )
            connection.execute(
                """UPDATE agent_v2_task_sessions
                SET request_id = 'legacy:' || link_id
                WHERE request_id IS NULL OR request_id = ''"""
            )
            connection.execute(
                """UPDATE agent_v2_task_sessions
                SET request_hash = 'legacy:' || link_id
                WHERE request_hash IS NULL OR request_hash = ''"""
            )
            create_task_session_indexes(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_TASK_LINK_SCHEMA_VERSION, _now()),
            )
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == 3:
            columns_by_table = {
                table: {
                    str(row[1])
                    for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
                }
                for table in ("agent_v2_task_summaries", "agent_v2_task_decisions")
            }
            additions = {
                "agent_v2_task_summaries": {
                    "request_id": "TEXT NOT NULL DEFAULT ''",
                    "request_hash": "TEXT NOT NULL DEFAULT ''",
                    "stale_reason": "TEXT NOT NULL DEFAULT ''",
                },
                "agent_v2_task_decisions": {
                    "request_id": "TEXT NOT NULL DEFAULT ''",
                    "request_hash": "TEXT NOT NULL DEFAULT ''",
                    "accept_request_id": "TEXT",
                    "accept_request_hash": "TEXT",
                    "source_summary_id": "TEXT",
                    "stale_reason": "TEXT NOT NULL DEFAULT ''",
                },
            }
            for table, fields in additions.items():
                for column, declaration in fields.items():
                    if column not in columns_by_table[table]:
                        connection.execute(
                            f'ALTER TABLE "{table}" ADD COLUMN "{column}" {declaration}'
                        )
            connection.execute(
                """UPDATE agent_v2_task_summaries
                SET request_id = 'legacy:summary:' || summary_id,
                    request_hash = 'legacy:summary:' || summary_id
                WHERE request_id IS NULL OR request_id = '' OR request_hash IS NULL OR request_hash = ''"""
            )
            connection.execute(
                """UPDATE agent_v2_task_decisions
                SET request_id = 'legacy:decision:' || decision_id,
                    request_hash = 'legacy:decision:' || decision_id
                WHERE request_id IS NULL OR request_id = '' OR request_hash IS NULL OR request_hash = ''"""
            )
            create_task_summary_indexes(connection)
            create_task_decision_indexes(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_TASK_SUMMARY_SCHEMA_VERSION, _now()),
            )
            connection.commit()
            return initialize_task_schema(connection)
        if current_version != 1:
            raise StoryStateError("Agent schema metadata is invalid")

        connection.execute(
            """CREATE TABLE IF NOT EXISTS agent_v2_tasks (
                task_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'planned',
                control_version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, task_id),
                UNIQUE(project_id, request_id)
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS agent_v2_task_items (
                item_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                target_kind TEXT NOT NULL CHECK(target_kind IN ('chapter', 'document')),
                target_id TEXT NOT NULL,
                base_version TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                ordinal INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, item_id),
                UNIQUE(project_id, task_id, item_id),
                UNIQUE(project_id, task_id, target_kind, target_id),
                UNIQUE(project_id, task_id, ordinal),
                FOREIGN KEY(project_id, task_id)
                    REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE
            )"""
        )
        connection.execute(
            """CREATE INDEX IF NOT EXISTS idx_agent_v2_task_items_order
                ON agent_v2_task_items(project_id, task_id, ordinal, item_id)"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS agent_v2_task_sessions (
                link_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                item_id TEXT,
                session_id TEXT NOT NULL,
                relation TEXT NOT NULL DEFAULT 'continuation',
                request_id TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(project_id, link_id),
                UNIQUE(project_id, task_id, item_id, session_id),
                FOREIGN KEY(project_id, task_id)
                    REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE,
                FOREIGN KEY(project_id, item_id)
                    REFERENCES agent_v2_task_items(project_id, item_id) ON DELETE CASCADE,
                FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_agent_v2_task_sessions_session "
            "ON agent_v2_task_sessions(project_id, session_id, task_id)"
        )
        create_task_session_indexes(connection)
        connection.execute(
            """CREATE TABLE IF NOT EXISTS agent_v2_task_summaries (
                summary_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                item_id TEXT,
                revision INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'pending_review',
                content_text TEXT NOT NULL,
                source_turn_id TEXT,
                source_artifact_id TEXT,
                source_version TEXT,
                request_id TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                stale_reason TEXT NOT NULL DEFAULT '',
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, summary_id),
                UNIQUE(project_id, task_id, revision),
                FOREIGN KEY(project_id, task_id)
                    REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE,
                FOREIGN KEY(project_id, item_id)
                    REFERENCES agent_v2_task_items(project_id, item_id) ON DELETE CASCADE,
                FOREIGN KEY(source_turn_id) REFERENCES agent_v2_turns(id),
                FOREIGN KEY(source_artifact_id) REFERENCES agent_v2_artifacts(artifact_id)
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_agent_v2_task_summaries_source "
            "ON agent_v2_task_summaries(project_id, task_id, status, revision)"
        )
        create_task_summary_indexes(connection)
        connection.execute(
            """CREATE TABLE IF NOT EXISTS agent_v2_task_decisions (
                decision_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                item_id TEXT,
                revision INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'proposed',
                content_text TEXT NOT NULL,
                source_turn_id TEXT,
                source_artifact_id TEXT,
                source_version TEXT,
                source_summary_id TEXT,
                accepted_at TEXT,
                request_id TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                accept_request_id TEXT,
                accept_request_hash TEXT,
                stale_reason TEXT NOT NULL DEFAULT '',
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, decision_id),
                UNIQUE(project_id, task_id, revision),
                FOREIGN KEY(project_id, task_id)
                    REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE,
                FOREIGN KEY(project_id, item_id)
                    REFERENCES agent_v2_task_items(project_id, item_id) ON DELETE CASCADE,
                FOREIGN KEY(source_turn_id) REFERENCES agent_v2_turns(id),
                FOREIGN KEY(source_artifact_id) REFERENCES agent_v2_artifacts(artifact_id)
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_agent_v2_task_decisions_source "
            "ON agent_v2_task_decisions(project_id, task_id, status, revision)"
        )
        create_task_decision_indexes(connection)
        connection.execute(
            """CREATE TABLE IF NOT EXISTS agent_v2_schema_meta (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                schema_version INTEGER NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            "INSERT INTO agent_v2_schema_meta(id, schema_version, updated_at) VALUES(1, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET schema_version = excluded.schema_version, "
            "updated_at = excluded.updated_at",
            (AGENT_TASK_SUMMARY_SCHEMA_VERSION, _now()),
        )
        connection.commit()
        return initialize_task_schema(connection)
    except Exception:
        connection.rollback()
        raise


def initialize_agent_schema(connection: sqlite3.Connection, project_id: str) -> None:
        # This read-only check must happen before CREATE/ALTER or project-row
        # backfills below. Older code must not mutate a database owned by a
        # newer Agent schema.
        preflight_task_schema(connection)
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS agent_v2_sessions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                agent_id TEXT NOT NULL DEFAULT '',
                chapter_id TEXT,
                context_json TEXT NOT NULL DEFAULT '{}',
                title TEXT NOT NULL DEFAULT '',
                authorization_mode TEXT NOT NULL DEFAULT 'ask',
                message_history_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS agent_v2_turns (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                prompt TEXT NOT NULL,
                chapter_id TEXT,
                context_json TEXT NOT NULL DEFAULT '{}',
                provider TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                reasoning_effort TEXT NOT NULL DEFAULT 'none',
                status TEXT NOT NULL DEFAULT 'queued',
                assistant_text TEXT NOT NULL DEFAULT '',
                message_history_json TEXT NOT NULL DEFAULT '[]',
                pending_json TEXT NOT NULL DEFAULT '',
                error_code TEXT,
                error_message TEXT,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                current_attempt_id TEXT,
                version INTEGER NOT NULL DEFAULT 1,
                usage_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(session_id, request_id),
                FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS agent_v2_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                type TEXT NOT NULL,
                status TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                UNIQUE(session_id, sequence),
                FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE,
                FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_agent_v2_turns_session
                ON agent_v2_turns(project_id, session_id, created_at, id);
            CREATE INDEX IF NOT EXISTS idx_agent_v2_events_session_sequence
                ON agent_v2_events(project_id, session_id, sequence);

            CREATE TABLE IF NOT EXISTS agent_v2_attempts (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                attempt_no INTEGER NOT NULL,
                trigger TEXT NOT NULL DEFAULT 'submit',
                retry_of_attempt_id TEXT,
                status TEXT NOT NULL DEFAULT 'queued',
                base_history_json TEXT NOT NULL DEFAULT '[]',
                result_history_json TEXT NOT NULL DEFAULT '[]',
                deferred_results_json TEXT NOT NULL DEFAULT '{}',
                config_json TEXT NOT NULL DEFAULT '{}',
                worker_id TEXT,
                lease_token TEXT,
                lease_expires_at TEXT,
                cancel_requested INTEGER NOT NULL DEFAULT 0,
                error_code TEXT,
                error_message TEXT,
                usage_json TEXT,
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT,
                UNIQUE(turn_id, attempt_no),
                FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_agent_v2_attempts_claim
                ON agent_v2_attempts(project_id, status, created_at, id);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_attempts_one_active
                ON agent_v2_attempts(turn_id)
                WHERE status IN ('queued', 'running', 'waiting_user');

            CREATE TABLE IF NOT EXISTS agent_v2_interactions (
                id TEXT PRIMARY KEY,
                batch_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL,
                tool_call_id TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                args_json TEXT NOT NULL DEFAULT '{}',
                args_hash TEXT NOT NULL,
                preview_json TEXT NOT NULL DEFAULT '{}',
                kind TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                version INTEGER NOT NULL DEFAULT 1,
                expires_at TEXT,
                decision_json TEXT,
                resume_attempt_id TEXT,
                created_at TEXT NOT NULL,
                resolved_at TEXT,
                UNIQUE(project_id, turn_id, tool_call_id),
                FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE,
                FOREIGN KEY(attempt_id) REFERENCES agent_v2_attempts(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_agent_v2_interactions_pending
                ON agent_v2_interactions(project_id, turn_id, status, expires_at);

            CREATE TABLE IF NOT EXISTS agent_v2_operations (
                operation_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL,
                tool_call_id TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                args_hash TEXT NOT NULL,
                preview_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'planned',
                result_json TEXT,
                error_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE,
                FOREIGN KEY(attempt_id) REFERENCES agent_v2_attempts(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_agent_v2_operations_turn
                ON agent_v2_operations(project_id, turn_id, created_at);

            CREATE TABLE IF NOT EXISTS agent_v2_checkpoints (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                schema_version INTEGER NOT NULL,
                engine_id TEXT NOT NULL,
                outcome_status TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(project_id, turn_id, run_id),
                FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE,
                FOREIGN KEY(attempt_id) REFERENCES agent_v2_attempts(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_agent_v2_checkpoints_turn
                ON agent_v2_checkpoints(project_id, turn_id, created_at, id);

            CREATE TABLE IF NOT EXISTS agent_v2_history_envelopes (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                schema_version INTEGER NOT NULL,
                source_engine TEXT NOT NULL,
                engine_id TEXT NOT NULL,
                status TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                fingerprint_json TEXT NOT NULL DEFAULT '{}',
                payload_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, session_id),
                FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_agent_v2_history_status
                ON agent_v2_history_envelopes(project_id, status, updated_at);

            CREATE TABLE IF NOT EXISTS agent_v2_artifacts (
                artifact_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                artifact_version INTEGER NOT NULL DEFAULT 1,
                target_document_id TEXT,
                target_chapter_id TEXT,
                base_fingerprint TEXT,
                content_text TEXT NOT NULL,
                content_sha256 TEXT NOT NULL,
                content_chars INTEGER NOT NULL,
                source_manifest_json TEXT NOT NULL DEFAULT '{}',
                applied_result_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'staged',
                incomplete INTEGER NOT NULL DEFAULT 0,
                applied_operation_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, artifact_id),
                FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_agent_v2_artifacts_session
                ON agent_v2_artifacts(project_id, session_id, created_at, artifact_id);
            CREATE INDEX IF NOT EXISTS idx_agent_v2_artifacts_target
                ON agent_v2_artifacts(project_id, session_id, kind, status);
            """
        )
        # The Agent v2 tables were introduced while the development
        # service was already running.  Keep upgrades idempotent so an
        # existing local project gains conversation history without a
        # destructive migration or a second database.
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(agent_v2_sessions)").fetchall()
        }
        for name, definition in (
            ("agent_id", "TEXT NOT NULL DEFAULT ''"),
            ("title", "TEXT NOT NULL DEFAULT ''"),
            ("authorization_mode", "TEXT NOT NULL DEFAULT 'ask'"),
            ("message_history_json", "TEXT NOT NULL DEFAULT '[]'"),
            # T13: a task stays a session, so archiving is one more column on
            # the same row rather than a second store or a status value that would
            # collide with the turn lifecycle.
            ("archived", "INTEGER NOT NULL DEFAULT 0"),
            # 迁移期一个会话只跟一个引擎。空串 = 旧库里没人写过它，读出来按 `pydantic-ai`
            # 推导（`session_engine`），但**不顺手写回** —— 推导不是事实来源。
            ("engine", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in columns:
                connection.execute(f"ALTER TABLE agent_v2_sessions ADD COLUMN {name} {definition}")
        agent_profile = connection.execute(
            "SELECT id FROM agent_profiles WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        if agent_profile is not None:
            connection.execute(
                """
                UPDATE agent_v2_sessions
                SET agent_id = ?
                WHERE project_id = ? AND (agent_id IS NULL OR agent_id = '')
                """,
                (str(agent_profile[0]), project_id),
            )
        turn_columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(agent_v2_turns)").fetchall()
        }
        for name, definition in (
            ("current_attempt_id", "TEXT"),
            ("version", "INTEGER NOT NULL DEFAULT 1"),
            ("usage_json", "TEXT NOT NULL DEFAULT '{}'"),
        ):
            if name not in turn_columns:
                connection.execute(f"ALTER TABLE agent_v2_turns ADD COLUMN {name} {definition}")
        attempt_columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(agent_v2_attempts)").fetchall()
        }
        if "config_json" not in attempt_columns:
            connection.execute(
                "ALTER TABLE agent_v2_attempts ADD COLUMN config_json TEXT NOT NULL DEFAULT '{}'"
            )
        if "cancel_requested" not in attempt_columns:
            connection.execute(
                "ALTER TABLE agent_v2_attempts ADD COLUMN cancel_requested INTEGER NOT NULL DEFAULT 0"
            )
        operation_columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(agent_v2_operations)").fetchall()
        }
        if "preview_json" not in operation_columns:
            connection.execute(
                "ALTER TABLE agent_v2_operations ADD COLUMN preview_json TEXT NOT NULL DEFAULT '{}'"
            )
        initialize_task_schema(connection)


def agent_schema_version(story_store: StoryStateStore) -> int:
    with story_store._agent_connect() as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'agent_v2_schema_meta'"
        ).fetchone()
        if exists is None:
            return 1
        row = connection.execute(
            "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
        ).fetchone()
        if row is None:
            raise StoryStateError("Agent schema metadata is incomplete")
        return int(row[0])
