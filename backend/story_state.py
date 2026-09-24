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
import sqlite3
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping


PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
ENTITY_KINDS = {
    "world",
    "character",
    "organization",
    "faction",
    "place",
    "location",
    "term",
    "world_rule",
    "object",
    "item",
    "event",
    "thread",
    "fact",
}
ENTITY_STATUSES = {"active", "archived", "stale"}
# ``accepted`` means the author reviewed the proposal and staged it for the
# explicit Story Control commit. ``committed`` is the terminal state after the
# canonical mutation has actually been applied. Keeping those states separate
# prevents a review click from looking like a canon write.
PROPOSAL_STATUSES = {"pending", "accepted", "committed", "rejected", "stale"}
RELATION_STATUSES = {"active", "ended", "rumored", "secret", "disputed", "unknown"}
RELATION_VISIBILITIES = {"public", "private", "pov-limited"}
RELATION_SOURCES = {"author", "text-explicit", "text-inferred", "ai-proposal"}
RELATION_CONFIDENCES = {"confirmed", "probable", "uncertain"}
CHAPTER_STATUSES = {"planned", "drafting", "review", "completed", "archived"}
FACT_STATUSES = {"active", "superseded", "disputed", "archived"}
THREAD_STATUSES = {"open", "resolved", "dormant", "archived"}
SCHEMA_NAME = "storyide-story-state"
SCHEMA_VERSION = 1
RELATION_TYPES = {
    "romantic": {"label": "Romantic", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "spouse": {"label": "Spouse", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "engaged": {"label": "Engaged", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "ex_spouse": {"label": "Ex-spouse", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "parent_child": {"label": "Parent / child", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("character",)},
    "siblings": {"label": "Siblings", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "friend": {"label": "Friend", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "rival": {"label": "Rival", "direction": "directed"},
    "mentor": {"label": "Mentor", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("character",)},
    "member_of": {"label": "Member of", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("organization", "faction")},
    "leader_of": {"label": "Leader of", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("organization", "faction")},
    "allied_with": {"label": "Allied with", "direction": "symmetric", "source_kinds": ("character", "organization", "faction"), "target_kinds": ("character", "organization", "faction")},
    "hostile_to": {"label": "Hostile to", "direction": "directed"},
    "informant_of": {"label": "Informant of", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("character", "organization", "faction")},
    "former_member_of": {"label": "Former member of", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("organization", "faction")},
}

# The structured graph stores stable English IDs, while the author-facing
# documents and model responses are commonly written in Chinese. Keep the
# translation at the state boundary so the API, Agent tools, and Markdown
# synchronizer cannot drift into separate relation vocabularies.
RELATION_TYPE_ALIASES_BY_ID = {
    "romantic": ("恋爱", "恋爱关系", "恋人", "情侣"),
    "spouse": ("夫妻", "配偶", "夫妻关系", "夫妇"),
    "engaged": ("订婚", "订婚关系", "未婚夫妻"),
    "ex_spouse": ("前任", "前配偶", "前夫妻"),
    "parent_child": ("亲子", "亲子关系", "父子", "父女", "母子", "母女", "家长与子女"),
    "siblings": ("兄弟姐妹", "兄妹", "姐弟", "姐妹", "兄弟"),
    "friend": ("朋友", "好友", "友人"),
    "rival": ("对手", "竞争", "竞争对手"),
    "mentor": ("导师", "师徒", "师生"),
    "member_of": ("成员", "属于", "隶属", "成员属于"),
    "leader_of": ("领导", "领导者属于", "负责"),
    "allied_with": ("盟友", "同盟", "盟友关系"),
    "hostile_to": ("敌对", "敌人", "敌对关系"),
    "informant_of": ("线人", "线人关系", "情报提供者"),
    "former_member_of": ("曾属于", "前成员", "曾是成员"),
}


def _normalized_relation_key(value: Any) -> str:
    return re.sub(r"[\s_\-/]+", "", str(value or "").strip().casefold())


RELATION_TYPE_ALIASES = {
    _normalized_relation_key(alias): relation_id
    for relation_id, aliases in RELATION_TYPE_ALIASES_BY_ID.items()
    for alias in aliases
}


def canonical_relation_type(value: Any) -> str:
    """Return the stored relation ID for an ID, label, or author-facing alias."""

    raw = str(value or "").strip()
    normalized = _normalized_relation_key(raw)
    for relation_id, definition in RELATION_TYPES.items():
        if normalized in {
            _normalized_relation_key(relation_id),
            _normalized_relation_key(definition.get("label")),
        }:
            return relation_id
    mapped = RELATION_TYPE_ALIASES.get(normalized)
    if mapped in RELATION_TYPES:
        return mapped
    raise StoryStateError(f"unregistered relation type: {raw}")


class StoryStateError(ValueError):
    """Raised when a StoryIDE state operation violates a domain boundary."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json_value(value: Any, default: Any) -> Any:
    if value is None:
        return default
    return json.loads(value)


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
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.state_dir / "story.sqlite3"
        self.project_id = self._validate_project_id(project_id)
        self.default_project_id = self._validate_project_id(default_project_id)
        self._transaction_connection: ContextVar[sqlite3.Connection | None] = ContextVar(
            f"storyide_transaction_{id(self)}", default=None
        )
        self._initialize()

    def _connect(self) -> sqlite3.Connection | _TransactionConnectionProxy:
        active = self._transaction_connection.get()
        if active is not None:
            return _TransactionConnectionProxy(active)
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Run multiple store operations as one SQLite transaction.

        Nested callers reuse the same transaction.  This is intentionally a
        small storage primitive so canonical mutation, proposal status, and
        the Story Commit snapshot either all persist or all roll back.
        """

        active = self._transaction_connection.get()
        if active is not None:
            yield active
            return

        connection = self._connect()
        if not isinstance(connection, sqlite3.Connection):
            raise StoryStateError("invalid transaction connection")
        token = self._transaction_connection.set(connection)
        try:
            connection.execute("BEGIN")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            self._transaction_connection.reset(token)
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
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_profiles (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL DEFAULT 'StoryIDE Agent',
                    memory_revision INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_agent_profiles_project
                    ON agent_profiles(project_id, id);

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
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(project_id, kind, name)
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
                    revision_id TEXT NOT NULL DEFAULT 'initial',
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
                    created_at TEXT NOT NULL
                );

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
                CREATE INDEX IF NOT EXISTS idx_proposals_project_status
                    ON proposals(project_id, status, updated_at);
                CREATE INDEX IF NOT EXISTS idx_story_commits_project_created
                    ON story_commits(project_id, created_at, id);
                """
            )
            connection.execute(
                """
                INSERT INTO schema_meta (key, value)
                VALUES ('schema_name', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (SCHEMA_NAME,),
            )
            # Rich proposal metadata is additive so existing story databases
            # keep their old proposals while the review pipeline can record the
            # before/after, affected resources and idempotency facts required
            # by an apply Saga.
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
            connection.execute(
                """
                INSERT INTO schema_meta (key, value)
                VALUES ('schema_version', ?)
                ON CONFLICT(key) DO NOTHING
                """,
                (str(SCHEMA_VERSION),),
            )
            schema_version = int(
                connection.execute(
                    "SELECT value FROM schema_meta WHERE key = 'schema_version'"
                ).fetchone()[0]
            )
            if schema_version > SCHEMA_VERSION:
                raise StoryStateError(
                    f"unsupported story state schema version: {schema_version}"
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
            relationship_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(relationships)")
            }
            if "metadata_json" not in relationship_columns:
                connection.execute(
                    "ALTER TABLE relationships ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'"
                )

            # Every project owns exactly one Agent identity.  This is an
            # additive migration for existing vaults; the profile is not a
            # session and remains stable when the author starts a new chat.
            for project in connection.execute("SELECT id FROM projects").fetchall():
                self._ensure_agent_profile(connection, str(project[0]))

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

    def dry_run_migration(self) -> dict[str, Any]:
        """Describe the pending schema work without changing the database."""
        info = self.schema_info()
        current_version = info["schema_version"]
        if current_version > SCHEMA_VERSION:
            raise StoryStateError(
                f"unsupported story state schema version: {current_version}"
            )
        return {
            "status": "up_to_date" if current_version == SCHEMA_VERSION else "upgrade_required",
            "schema_name": info["schema_name"],
            "current_version": current_version,
            "target_version": SCHEMA_VERSION,
            "project_id": self.project_id,
            "path": str(self.db_path),
        }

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

    def get_project(self, *, create_if_missing: bool = True) -> dict[str, Any]:
        now = _now()
        with self._connect() as connection:
            if create_if_missing:
                connection.execute(
                    """
                    INSERT INTO projects (id, name, is_implicit, created_at, updated_at)
                    VALUES (?, ?, 1, ?, ?)
                    ON CONFLICT(id) DO NOTHING
                    """,
                    (self.project_id, "Untitled Story", now, now),
                )
            row = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (self.project_id,)
            ).fetchone()
            if row is None:
                raise StoryStateError(f"project not found: {self.project_id}")
            # Only provision the child Agent after the owning project exists.
            # This keeps reads after project deletion a stable domain error
            # instead of an SQLite foreign-key exception.
            self._ensure_agent_profile(connection, self.project_id)
        return dict(row)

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
                VALUES (?, ?, 'StoryIDE Agent', 0, ?, ?)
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

    def get_agent_profile(self, project_id: str | None = None) -> dict[str, Any]:
        """Return the stable Agent identity for one known project."""

        target = self._validate_project_id(project_id or self.project_id)
        with self._connect() as connection:
            project = connection.execute(
                "SELECT 1 FROM projects WHERE id = ?",
                (target,),
            ).fetchone()
            if project is None:
                raise StoryStateError(f"project not found: {target}")
            return self._ensure_agent_profile(connection, target)

    def bump_agent_memory_revision(
        self,
        *,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Advance the Agent memory CAS revision after a successful mutation."""

        now = _now()
        with self._connect() as connection:
            profile = self._ensure_agent_profile(connection, self.project_id)
            current = int(profile.get("memory_revision") or 0)
            if expected_revision is not None and current != int(expected_revision):
                raise StoryStateError(
                    f"agent memory revision conflict: expected {expected_revision}, current {current}"
                )
            cursor = connection.execute(
                """
                UPDATE agent_profiles
                SET memory_revision = ?, updated_at = ?
                WHERE id = ? AND project_id = ? AND memory_revision = ?
                """,
                (current + 1, now, profile["id"], self.project_id, current),
            )
            if cursor.rowcount != 1:
                raise StoryStateError("agent memory revision changed before it was saved")
            updated = connection.execute(
                "SELECT * FROM agent_profiles WHERE id = ? AND project_id = ?",
                (profile["id"], self.project_id),
            ).fetchone()
        if updated is None:
            raise StoryStateError("agent profile disappeared during memory update")
        return dict(updated)

    @staticmethod
    def _validate_project_id(project_id: Any) -> str:
        if not isinstance(project_id, str) or not PROJECT_ID_RE.fullmatch(project_id):
            raise StoryStateError(
                "project_id must start with a letter or number and contain only "
                "letters, numbers, '.', '_' or '-'."
            )
        return project_id

    def list_projects(self, *, ensure_default: bool = True) -> list[dict[str, Any]]:
        """List the project catalog without exposing another project's state.

        Direct callers keep the legacy ``ensure_default`` behavior by default.
        HTTP discovery and startup recovery pass ``False`` so a read-only
        first run does not manufacture ``default / Untitled Story``.
        """
        if ensure_default:
            self.get_project()
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM projects ORDER BY lower(name), id"
            ).fetchall()
        return [dict(row) for row in rows]

    def project_has_story_data(self, project_id: str | None = None) -> bool:
        """Return whether a project contains intentional Story state.

        This lets the HTTP catalog offer recovery for an implicit legacy row
        without exposing its story content as an author-created project.
        """
        target = self._validate_project_id(project_id or self.project_id)
        tables = (
            "chapters",
            "entities",
            "facts",
            "threads",
            "relationships",
            "proposals",
            "story_commits",
        )
        with self._connect() as connection:
            return any(
                connection.execute(
                    f"SELECT 1 FROM {table} WHERE project_id = ? LIMIT 1",
                    (target,),
                ).fetchone()
                is not None
                for table in tables
            )

    def create_project(
        self,
        *,
        project_id: str,
        name: str,
        description: str = "",
    ) -> dict[str, Any]:
        project_id = self._validate_project_id(project_id)
        name = self._required_text(name, "name")
        now = _now()
        try:
            with self._connect() as connection:
                try:
                    connection.execute(
                        """
                        INSERT INTO projects (id, name, description, is_implicit, created_at, updated_at)
                        VALUES (?, ?, ?, 0, ?, ?)
                        """,
                        (project_id, name, str(description or "").strip(), now, now),
                    )
                except sqlite3.IntegrityError:
                    legacy = connection.execute(
                        "SELECT * FROM projects WHERE id = ?", (project_id,)
                    ).fetchone()
                    if legacy is None or not bool(legacy["is_implicit"]):
                        raise
                    connection.execute(
                        """
                        UPDATE projects
                        SET name = ?, description = ?, is_implicit = 0, updated_at = ?
                        WHERE id = ?
                        """,
                        (name, str(description or "").strip(), now, project_id),
                    )
                self._ensure_agent_profile(connection, project_id)
                row = connection.execute(
                    "SELECT * FROM projects WHERE id = ?", (project_id,)
                ).fetchone()
        except sqlite3.IntegrityError as exc:
            raise StoryStateError(f"project already exists: {project_id}") from exc
        return dict(row)

    def claim_project(self, *, name: str, description: str = "") -> dict[str, Any]:
        """Turn a legacy implicit project into an explicitly named project."""
        name = self._required_text(name, "name")
        now = _now()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (self.project_id,)
            ).fetchone()
            if row is None:
                raise StoryStateError(f"project not found: {self.project_id}")
            if not bool(row["is_implicit"]):
                return dict(row)
            connection.execute(
                """
                UPDATE projects
                SET name = ?, description = ?, is_implicit = 0, updated_at = ?
                WHERE id = ?
                """,
                (name, str(description or "").strip(), now, self.project_id),
            )
            self._ensure_agent_profile(connection, self.project_id)
            claimed = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (self.project_id,)
            ).fetchone()
        return dict(claimed)

    def update_project(self, *, name: str | None = None, description: str | None = None) -> dict[str, Any]:
        self.get_project(create_if_missing=False)
        values: dict[str, Any] = {}
        if name is not None:
            values["name"] = self._required_text(name, "name")
        if description is not None:
            values["description"] = str(description).strip()
        if values:
            values["updated_at"] = _now()
            assignments = ", ".join(f"{key} = ?" for key in values)
            with self._connect() as connection:
                connection.execute(
                    f"UPDATE projects SET {assignments} WHERE id = ?",
                    (*values.values(), self.project_id),
                )
        return self.get_project()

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

    def delete_project(self, project_id: str | None = None) -> dict[str, Any]:
        """Delete one explicit project and all of its project-scoped state.

        The default document workspace is deliberately protected. The caller
        that owns the filesystem root removes the matching project directory
        after this database transaction succeeds.
        """
        target = self._validate_project_id(project_id or self.project_id)
        if target == self.default_project_id:
            raise StoryStateError("default project cannot be deleted")

        deletion_priority = (
            # Agent v2 rows are durable runtime state, but remain project
            # scoped.  Delete children before turns/sessions when foreign-key
            # enforcement is enabled on an existing database.
            "agent_v2_events",
            "agent_v2_interactions",
            "agent_v2_operations",
            "agent_v2_checkpoints",
            "agent_v2_attempts",
            "agent_v2_turns",
            "agent_v2_sessions",
            "story_job_events",
            "story_findings",
            "story_waivers",
            "story_proposal_meta",
            "story_review_idempotency",
            "story_job_idempotency",
            "story_audits",
            "story_jobs",
            "narrative_runs",
            "draft_candidates",
            "setting_candidates",
            "story_cards",
            "card_sets",
            "delivery_artifacts",
            "facts",
            "relationships",
            "threads",
            "chapter_revisions",
            "chapters",
            "proposals",
            "story_commits",
            "entities",
            "story_rag_settings",
            "agent_memory_events",
            "agent_memory_chunks",
            "agent_memory_items",
            "agent_profiles",
        )

        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (target,)
            ).fetchone()
            if row is None:
                raise StoryStateError(f"project not found: {target}")
            if bool(row["is_implicit"]):
                raise StoryStateError("implicit project cannot be deleted")

            tables = self._project_scoped_tables(connection)
            ordered_tables = [
                table for table in deletion_priority if table in tables
            ]
            ordered_tables.extend(
                table for table in tables if table not in ordered_tables
            )
            deleted_rows: dict[str, int] = {}
            for table in ordered_tables:
                quoted_table = '"' + table.replace('"', '""') + '"'
                cursor = connection.execute(
                    f"DELETE FROM {quoted_table} WHERE project_id = ?",
                    (target,),
                )
                deleted_rows[table] = max(0, int(cursor.rowcount))
            connection.execute("DELETE FROM projects WHERE id = ?", (target,))

        return {
            "deleted": True,
            "id": target,
            "name": row["name"],
            "description": row["description"],
            "deleted_rows": deleted_rows,
        }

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

    def create_chapter(
        self,
        *,
        note_path: str,
        title: str,
        content_hash: str = "",
        content_length: int = 0,
        status: str = "planned",
        pov_entity_id: str | None = None,
        participant_entity_ids: Iterable[str] | None = None,
        contract: Mapping[str, Any] | None = None,
        author: str = "author",
    ) -> dict[str, Any]:
        note_path = self._required_text(note_path, "note_path").replace("\\", "/")
        title = self._required_text(title, "title")
        if status not in CHAPTER_STATUSES:
            raise StoryStateError(f"unsupported chapter status: {status}")
        if not isinstance(content_length, int) or content_length < 0:
            raise StoryStateError("content_length must be a non-negative integer")
        participant_ids = self._validate_chapter_entity_ids(
            pov_entity_id=pov_entity_id,
            participant_entity_ids=participant_entity_ids,
        )
        normalized_pov = (
            self._required_text(pov_entity_id, "pov_entity_id")
            if pov_entity_id is not None
            else None
        )
        normalized_contract = dict(contract or {})
        normalized_author = self._required_text(author, "author")
        chapter_id = self._new_id("chapter")
        revision_id = self._new_id("chapter_rev")
        now = _now()
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO chapters
                    (id, project_id, note_path, title, status, pov_entity_id,
                     participant_entity_ids_json, contract_json, current_revision_id,
                     content_hash, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chapter_id,
                        self.project_id,
                        note_path,
                        title,
                        status,
                        normalized_pov,
                        json.dumps(participant_ids, ensure_ascii=False),
                        json.dumps(normalized_contract, ensure_ascii=False),
                        revision_id,
                        str(content_hash or ""),
                        now,
                        now,
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO chapter_revisions
                    (id, chapter_id, project_id, base_revision_id, content_hash,
                     content_length, author, created_at)
                    VALUES (?, ?, ?, NULL, ?, ?, ?, ?)
                    """,
                    (
                        revision_id,
                        chapter_id,
                        self.project_id,
                        str(content_hash or ""),
                        content_length,
                        normalized_author,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise StoryStateError("chapter already exists for this note path") from exc
        return self.get_chapter(chapter_id)  # type: ignore[return-value]

    def get_chapter(self, chapter_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM chapters WHERE id = ? AND project_id = ?",
                (chapter_id, self.project_id),
            ).fetchone()
        return self._chapter(row) if row else None

    def find_chapter_by_note_path(self, note_path: str) -> dict[str, Any] | None:
        """The chapter whose body lives at this path, if any owns it.

        `UNIQUE(project_id, note_path)` makes this an indexed point lookup, which is
        what lets the write layer ask "am I about to edit a chapter?" on every save.
        """
        normalized = str(note_path or "").strip().replace("\\", "/")
        if not normalized:
            return None
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM chapters WHERE project_id = ? AND note_path = ?",
                (self.project_id, normalized),
            ).fetchone()
        return self._chapter(row) if row else None

    def list_chapters(self, *, status: str | None = None) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if status:
            if status not in CHAPTER_STATUSES:
                raise StoryStateError(f"unsupported chapter status: {status}")
            clauses.append("status = ?")
            params.append(status)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM chapters WHERE {' AND '.join(clauses)} "
                "ORDER BY updated_at, id",
                params,
            ).fetchall()
        return [self._chapter(row) for row in rows]

    def list_chapter_revisions(self, chapter_id: str) -> list[dict[str, Any]]:
        if self.get_chapter(chapter_id) is None:
            raise StoryStateError("chapter not found")
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, chapter_id, project_id, base_revision_id, content_hash,
                       content_length, author, created_at
                FROM chapter_revisions
                WHERE chapter_id = ? AND project_id = ?
                ORDER BY created_at, id
                """,
                (chapter_id, self.project_id),
            ).fetchall()
        return [self._chapter_revision(row) for row in rows]

    def update_chapter_note_path(self, chapter_id: str, new_note_path: str) -> dict[str, Any] | None:
        """Re-point a chapter at its file after an application-initiated move/rename.

        `chapters.note_path` is what the chapter adapter opens, and the table has
        `UNIQUE(project_id, note_path)`. Nothing used to update it, so moving a
        chapter file left the chapter reading a path that no longer existed
        (audit F04: `content_available` flipped to false). This changes only the
        location; the chapter id, its revisions and its content hash are untouched.
        """
        normalized = str(new_note_path or "").strip().replace("\\", "/")
        if not normalized:
            raise StoryStateError("note_path is required")
        with self.transaction() as connection:
            existing = connection.execute(
                "SELECT id FROM chapters WHERE project_id = ? AND note_path = ?",
                (self.project_id, normalized),
            ).fetchone()
            if existing is not None and existing["id"] != chapter_id:
                raise StoryStateError(f"chapter already owns note_path: {normalized}")
            cursor = connection.execute(
                "UPDATE chapters SET note_path = ?, updated_at = ? "
                "WHERE project_id = ? AND id = ?",
                (normalized, _now(), self.project_id, chapter_id),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute(
                "SELECT * FROM chapters WHERE project_id = ? AND id = ?",
                (self.project_id, chapter_id),
            ).fetchone()
        return dict(row) if row else None

    def update_chapter(
        self,
        chapter_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
        content_hash: str | None = None,
        content_length: int | None = None,
        author: str = "author",
        **changes: Any,
    ) -> dict[str, Any]:
        allowed = {
            "title",
            "status",
            "pov_entity_id",
            "participant_entity_ids",
            "contract",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported chapter fields: {', '.join(sorted(unknown))}")
        current = self.get_chapter(chapter_id)
        if current is None:
            raise StoryStateError("chapter not found")
        if expected_revision_id is not None and expected_revision_id != current["current_revision_id"]:
            raise StoryStateError(
                f"revision conflict: expected {expected_revision_id}, current {current['current_revision_id']}"
            )
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryStateError(
                f"revision conflict: expected {expected_updated_at}, current {current['updated_at']}"
            )

        merged = {
            "title": current["title"],
            "status": current["status"],
            "pov_entity_id": current["pov_entity_id"],
            "participant_entity_ids": current["participant_entity_ids"],
            "contract": current["contract"],
        }
        merged.update(changes)
        merged["title"] = self._required_text(merged["title"], "title")
        if merged["status"] not in CHAPTER_STATUSES:
            raise StoryStateError(f"unsupported chapter status: {merged['status']}")
        participants = self._validate_chapter_entity_ids(
            pov_entity_id=merged["pov_entity_id"],
            participant_entity_ids=merged["participant_entity_ids"],
        )
        normalized_pov = (
            self._required_text(merged["pov_entity_id"], "pov_entity_id")
            if merged["pov_entity_id"] is not None
            else None
        )
        normalized_contract = dict(merged["contract"] or {})
        updated_at = _now()
        assignments = [
            "title = ?",
            "status = ?",
            "pov_entity_id = ?",
            "participant_entity_ids_json = ?",
            "contract_json = ?",
            "updated_at = ?",
        ]
        values: list[Any] = [
            merged["title"],
            merged["status"],
            normalized_pov,
            json.dumps(participants, ensure_ascii=False),
            json.dumps(normalized_contract, ensure_ascii=False),
            updated_at,
        ]
        new_revision_id: str | None = None
        if content_hash is not None:
            if content_length is None:
                raise StoryStateError("content_length is required with content_hash")
            if not isinstance(content_length, int) or content_length < 0:
                raise StoryStateError("content_length must be a non-negative integer")
            normalized_author = self._required_text(author, "author")
            new_revision_id = self._new_id("chapter_rev")
            assignments[0:0] = [
                "current_revision_id = ?",
                "content_hash = ?",
            ]
            values[0:0] = [new_revision_id, str(content_hash)]

        where = "id = ? AND project_id = ?"
        where_values: list[Any] = [chapter_id, self.project_id]
        if expected_revision_id is not None:
            where += " AND current_revision_id = ?"
            where_values.append(expected_revision_id)
        if expected_updated_at is not None:
            where += " AND updated_at = ?"
            where_values.append(expected_updated_at)

        with self._connect() as connection:
            if new_revision_id is not None:
                connection.execute(
                    """
                    INSERT INTO chapter_revisions
                    (id, chapter_id, project_id, base_revision_id, content_hash,
                     content_length, author, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_revision_id,
                        chapter_id,
                        self.project_id,
                        current["current_revision_id"],
                        str(content_hash),
                        content_length,
                        normalized_author,
                        updated_at,
                    ),
                )
            cursor = connection.execute(
                f"UPDATE chapters SET {', '.join(assignments)} WHERE {where}",
                (*values, *where_values),
            )
            if cursor.rowcount != 1:
                raise StoryStateError("revision conflict: chapter changed before it was saved")
        return self.get_chapter(chapter_id)  # type: ignore[return-value]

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
        revision_id: str,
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
        revision_id = self._required_text(revision_id, "revision_id")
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
        """Validate a fact payload without opening a write transaction."""
        self._validate_fact_values(**values)

    def create_fact(
        self,
        *,
        subject_entity_id: str,
        predicate: str,
        object_entity_id: str | None = None,
        object_value: str | None = None,
        status: str = "active",
        evidence: Iterable[Mapping[str, Any]] | None = None,
        valid_from: str | None = None,
        valid_to: str | None = None,
        source: str = "author",
        confidence: str = "confirmed",
        revision_id: str = "initial",
        notes: str = "",
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        (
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
            notes,
        ) = self._validate_fact_values(
            subject_entity_id=subject_entity_id,
            predicate=predicate,
            object_entity_id=object_entity_id,
            object_value=object_value,
            status=status,
            evidence=evidence,
            valid_from=valid_from,
            valid_to=valid_to,
            source=source,
            confidence=confidence,
            revision_id=revision_id,
            notes=notes,
        )
        fact_id = self._new_id("fact")
        now = _now()
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO facts
                    (id, project_id, subject_entity_id, predicate, object_entity_id,
                     object_value, status, evidence_json, valid_from, valid_to,
                     source, confidence, revision_id, notes, metadata_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fact_id,
                        self.project_id,
                        subject_entity_id,
                        predicate,
                        object_entity_id,
                        object_value,
                        status,
                        json.dumps(evidence_list, ensure_ascii=False),
                        valid_from,
                        valid_to,
                        source,
                        confidence,
                        revision_id,
                        notes,
                        json.dumps(dict(metadata or {}), ensure_ascii=False),
                        now,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise StoryStateError("fact could not be stored") from exc
        return self.get_fact(fact_id)  # type: ignore[return-value]

    def get_fact(self, fact_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM facts WHERE id = ? AND project_id = ?",
                (fact_id, self.project_id),
            ).fetchone()
        return self._fact(row) if row else None

    def list_facts(
        self,
        *,
        entity_id: str | None = None,
        predicate: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if entity_id:
            clauses.append("(subject_entity_id = ? OR object_entity_id = ?)")
            params.extend([entity_id, entity_id])
        if predicate:
            clauses.append("predicate = ?")
            params.append(predicate.lower())
        if status:
            if status not in FACT_STATUSES:
                raise StoryStateError(f"unsupported fact status: {status}")
            clauses.append("status = ?")
            params.append(status)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM facts WHERE {' AND '.join(clauses)} ORDER BY created_at, id",
                params,
            ).fetchall()
        return [self._fact(row) for row in rows]

    def update_fact(
        self,
        fact_id: str,
        *,
        expected_revision_id: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        allowed = {
            "subject_entity_id",
            "predicate",
            "object_entity_id",
            "object_value",
            "status",
            "evidence",
            "valid_from",
            "valid_to",
            "source",
            "confidence",
            "revision_id",
            "notes",
            "metadata",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported fact fields: {', '.join(sorted(unknown))}")
        current = self.get_fact(fact_id)
        if current is None:
            raise StoryStateError("fact not found")
        if expected_revision_id is not None and expected_revision_id != current["revision_id"]:
            raise StoryStateError(
                f"revision conflict: expected {expected_revision_id}, current {current['revision_id']}"
            )
        merged = {
            "subject_entity_id": current["subject_entity_id"],
            "predicate": current["predicate"],
            "object_entity_id": current["object_entity_id"],
            "object_value": current["object_value"],
            "status": current["status"],
            "evidence": current["evidence"],
            "valid_from": current["valid_from"],
            "valid_to": current["valid_to"],
            "source": current["source"],
            "confidence": current["confidence"],
            "revision_id": current["revision_id"],
            "notes": current["notes"],
            "metadata": current["metadata"],
        }
        merged.update(changes)
        return self._replace_fact(fact_id, current, merged, expected_revision_id)

    def _replace_fact(
        self,
        fact_id: str,
        current: Mapping[str, Any],
        merged: Mapping[str, Any],
        expected_revision_id: str | None,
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
        revision_id = self._required_text(merged["revision_id"], "revision_id")
        metadata = dict(merged.get("metadata") or {})
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE facts SET subject_entity_id = ?, predicate = ?, object_entity_id = ?,
                    object_value = ?, status = ?, evidence_json = ?, valid_from = ?,
                    valid_to = ?, source = ?, confidence = ?, revision_id = ?, notes = ?,
                    metadata_json = ?,
                    updated_at = ?
                WHERE id = ? AND project_id = ?
                  AND (? IS NULL OR revision_id = ?)
                """,
                (
                    subject, predicate, object_entity, object_value, merged["status"],
                    json.dumps(evidence, ensure_ascii=False), merged["valid_from"],
                    merged["valid_to"], merged["source"], merged["confidence"],
                    revision_id, str(merged["notes"] or "").strip(),
                    json.dumps(metadata, ensure_ascii=False), _now(), fact_id,
                    self.project_id, expected_revision_id, expected_revision_id,
                ),
            )
            if cursor.rowcount != 1:
                raise StoryStateError("revision conflict: fact changed before it was saved")
        return self.get_fact(fact_id)  # type: ignore[return-value]

    def delete_fact(
        self,
        fact_id: str,
        *,
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        """Delete one project-scoped fact after an optional revision check."""
        current = self.get_fact(fact_id)
        if current is None:
            raise StoryStateError("fact not found")
        with self._connect() as connection:
            cursor = connection.execute(
                """
                DELETE FROM facts
                WHERE id = ? AND project_id = ?
                  AND (? IS NULL OR revision_id = ?)
                """,
                (fact_id, self.project_id, expected_revision_id, expected_revision_id),
            )
        if cursor.rowcount != 1:
            raise StoryStateError("revision conflict: fact changed before it was deleted")
        return current

    def create_thread(
        self,
        *,
        title: str,
        summary: str = "",
        status: str = "open",
        entity_ids: Iterable[str] | None = None,
        chapter_ids: Iterable[str] | None = None,
        revision_id: str = "initial",
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        title = self._required_text(title, "title")
        if status not in THREAD_STATUSES:
            raise StoryStateError(f"unsupported thread status: {status}")
        entity_ids = self._normalize_entity_ids(entity_ids, "entity_id")
        chapter_ids = self._normalize_entity_ids(chapter_ids, "chapter_id")
        self._validate_chapter_ids(chapter_ids)
        for entity_id in entity_ids:
            self._validate_entity_reference(entity_id, "entity_id")
        revision_id = self._required_text(revision_id, "revision_id")
        thread_id = self._new_id("thread")
        now = _now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO threads
                (id, project_id, title, summary, status, entity_ids_json,
                 chapter_ids_json, revision_id, metadata_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    thread_id, self.project_id, title, str(summary or "").strip(), status,
                    json.dumps(entity_ids, ensure_ascii=False),
                    json.dumps(chapter_ids, ensure_ascii=False), revision_id,
                    json.dumps(dict(metadata or {}), ensure_ascii=False), now, now,
                ),
            )
        return self.get_thread(thread_id)  # type: ignore[return-value]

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
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM threads WHERE id = ? AND project_id = ?",
                (thread_id, self.project_id),
            ).fetchone()
        return self._thread(row) if row else None

    def list_threads(self, *, status: str | None = None) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if status:
            if status not in THREAD_STATUSES:
                raise StoryStateError(f"unsupported thread status: {status}")
            clauses.append("status = ?")
            params.append(status)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM threads WHERE {' AND '.join(clauses)} ORDER BY updated_at, id",
                params,
            ).fetchall()
        return [self._thread(row) for row in rows]

    def update_thread(
        self,
        thread_id: str,
        *,
        expected_revision_id: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        """Update a story line while preserving its project boundary."""

        allowed = {
            "title",
            "summary",
            "status",
            "entity_ids",
            "chapter_ids",
            "revision_id",
            "metadata",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported thread fields: {', '.join(sorted(unknown))}")
        current = self.get_thread(thread_id)
        if current is None:
            raise StoryStateError("thread not found")
        if expected_revision_id is not None and expected_revision_id != current["revision_id"]:
            raise StoryStateError(
                f"revision conflict: expected {expected_revision_id}, current {current['revision_id']}"
            )

        merged = {
            "title": current["title"],
            "summary": current["summary"],
            "status": current["status"],
            "entity_ids": current["entity_ids"],
            "chapter_ids": current["chapter_ids"],
            "revision_id": current["revision_id"],
            "metadata": current["metadata"],
        }
        merged.update(changes)
        title = self._required_text(merged["title"], "title")
        summary = str(merged["summary"] or "").strip()
        status = merged["status"]
        if status not in THREAD_STATUSES:
            raise StoryStateError(f"unsupported thread status: {status}")
        entity_ids = self._normalize_entity_ids(merged["entity_ids"], "entity_id")
        chapter_ids = self._normalize_entity_ids(merged["chapter_ids"], "chapter_id")
        self._validate_chapter_ids(chapter_ids)
        for entity_id in entity_ids:
            self._validate_entity_reference(entity_id, "entity_id")
        revision_id = self._required_text(merged["revision_id"], "revision_id")

        with self._connect() as connection:
            connection.execute(
                """
                UPDATE threads SET title = ?, summary = ?, status = ?,
                    entity_ids_json = ?, chapter_ids_json = ?, revision_id = ?,
                    metadata_json = ?,
                    updated_at = ?
                WHERE id = ? AND project_id = ?
                """,
                (
                    title,
                    summary,
                    status,
                    json.dumps(entity_ids, ensure_ascii=False),
                    json.dumps(chapter_ids, ensure_ascii=False),
                    revision_id,
                    json.dumps(dict(merged.get("metadata") or {}), ensure_ascii=False),
                    _now(),
                    thread_id,
                    self.project_id,
                ),
            )
        return self.get_thread(thread_id)  # type: ignore[return-value]

    def delete_thread(
        self,
        thread_id: str,
        *,
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        """Delete one project-scoped story line after an optional revision check."""
        current = self.get_thread(thread_id)
        if current is None:
            raise StoryStateError("thread not found")
        with self._connect() as connection:
            cursor = connection.execute(
                """
                DELETE FROM threads
                WHERE id = ? AND project_id = ?
                  AND (? IS NULL OR revision_id = ?)
                """,
                (thread_id, self.project_id, expected_revision_id, expected_revision_id),
            )
        if cursor.rowcount != 1:
            raise StoryStateError("revision conflict: story line changed before it was deleted")
        return current

    def story_graph(self) -> dict[str, list[dict[str, Any]]]:
        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []
        entities = self.list_entities(status=None)
        for entity in entities:
            nodes.append({
                "id": entity["id"],
                "type": "entity",
                "kind": entity["kind"],
                "label": entity["name"],
                "status": entity["status"],
            })
        for chapter in self.list_chapters():
            nodes.append({
                "id": chapter["id"],
                "type": "chapter",
                "label": chapter["title"],
                "status": chapter["status"],
            })
        for thread in self.list_threads():
            nodes.append({
                "id": thread["id"],
                "type": "thread",
                "label": thread["title"],
                "status": thread["status"],
            })
        for relationship in self.list_relationships():
            edges.append({
                "id": relationship["id"],
                "source": relationship["source_entity_id"],
                "target": relationship["target_entity_id"],
                "type": relationship["relation_type"],
                "status": relationship["status"],
            })
        for fact in self.list_facts():
            if fact["object_entity_id"]:
                edges.append({
                    "id": fact["id"],
                    "source": fact["subject_entity_id"],
                    "target": fact["object_entity_id"],
                    "type": "fact",
                    "label": fact["predicate"],
                    "status": fact["status"],
                })
        for thread in self.list_threads():
            for entity_id in thread["entity_ids"]:
                edges.append({
                    "id": f"{thread['id']}:{entity_id}",
                    "source": thread["id"],
                    "target": entity_id,
                    "type": "thread",
                    "status": thread["status"],
                })
            for chapter_id in thread["chapter_ids"]:
                edges.append({
                    "id": f"{thread['id']}:{chapter_id}",
                    "source": thread["id"],
                    "target": chapter_id,
                    "type": "thread",
                    "status": thread["status"],
                })
        return {"nodes": nodes, "edges": edges}

    def search_story(self, query: str, *, limit: int = 50) -> list[dict[str, Any]]:
        needle = str(query or "").strip().casefold()
        if not needle:
            return []
        if not isinstance(limit, int) or not 1 <= limit <= 200:
            raise StoryStateError("limit must be between 1 and 200")
        results: list[dict[str, Any]] = []
        for entity in self.list_entities(status=None):
            haystack = " ".join([entity["name"], entity["summary"], *entity["aliases"]]).casefold()
            if needle in haystack:
                results.append({
                    "id": entity["id"], "type": "entity", "kind": entity["kind"],
                    "label": entity["name"], "summary": entity["summary"],
                })
        for chapter in self.list_chapters():
            if needle in " ".join([chapter["title"], chapter["note_path"]]).casefold():
                results.append({
                    "id": chapter["id"], "type": "chapter", "label": chapter["title"],
                    "note_path": chapter["note_path"],
                })
        for fact in self.list_facts():
            haystack = " ".join([fact["predicate"], fact["object_value"] or "", fact["notes"]]).casefold()
            if needle in haystack:
                results.append({
                    "id": fact["id"], "type": "fact", "label": fact["predicate"],
                    "subject_entity_id": fact["subject_entity_id"],
                    "object_entity_id": fact["object_entity_id"],
                })
        for thread in self.list_threads():
            if needle in " ".join([thread["title"], thread["summary"]]).casefold():
                results.append({
                    "id": thread["id"], "type": "thread", "label": thread["title"],
                    "summary": thread["summary"],
                })
        return results[:limit]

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

    def create_entity(
        self,
        *,
        kind: str,
        name: str,
        summary: str = "",
        aliases: Iterable[str] | None = None,
        status: str = "active",
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        kind = self._required_text(kind, "kind").lower()
        if kind not in ENTITY_KINDS:
            raise StoryStateError(f"unsupported entity kind: {kind}")
        name = self._required_text(name, "name")
        if status not in ENTITY_STATUSES:
            raise StoryStateError(f"unsupported entity status: {status}")
        normalized_aliases = [str(alias).strip() for alias in (aliases or []) if str(alias).strip()]
        entity_id = self._new_id("ent")
        now = _now()
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO entities
                    (id, project_id, kind, name, summary, aliases_json, status,
                     metadata_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entity_id,
                        self.project_id,
                        kind,
                        name,
                        str(summary).strip(),
                        json.dumps(normalized_aliases, ensure_ascii=False),
                        status,
                        json.dumps(dict(metadata or {}), ensure_ascii=False),
                        now,
                        now,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM entities WHERE id = ?", (entity_id,)
                ).fetchone()
        except sqlite3.IntegrityError as exc:
            raise StoryStateError(f"entity already exists: {kind}/{name}") from exc
        return self._entity(row)

    def get_entity(self, entity_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM entities WHERE id = ? AND project_id = ?",
                (entity_id, self.project_id),
            ).fetchone()
        return self._entity(row) if row else None

    def list_entities(
        self,
        *,
        kind: str | None = None,
        query: str | None = None,
        status: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if kind:
            clauses.append("kind = ?")
            params.append(kind.lower())
        if status:
            if status not in ENTITY_STATUSES:
                raise StoryStateError(f"unsupported entity status: {status}")
            clauses.append("status = ?")
            params.append(status)
        if query and query.strip():
            clauses.append("(name LIKE ? OR summary LIKE ? OR aliases_json LIKE ?)")
            pattern = f"%{query.strip()}%"
            params.extend([pattern, pattern, pattern])
        if limit is not None and (not isinstance(limit, int) or not 1 <= limit <= 200):
            raise StoryStateError("limit must be between 1 and 200")
        limit_clause = f" LIMIT {limit}" if limit is not None else ""
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM entities WHERE {' AND '.join(clauses)} ORDER BY lower(name), id{limit_clause}",
                params,
            ).fetchall()
        return [self._entity(row) for row in rows]

    def list_entity_options(
        self,
        *,
        query: str | None = None,
        kind: str | None = None,
        status: str | None = "active",
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Return the stable-ID option shape shared by all association fields."""
        entities = self.list_entities(kind=kind, query=query, status=status, limit=limit)
        needle = (query or "").strip().lower()
        options = []
        for entity in entities:
            if needle and needle in entity["name"].lower():
                matched_by = "label"
            elif needle and any(needle in alias.lower() for alias in entity["aliases"]):
                matched_by = "alias"
            else:
                matched_by = "definition"
            options.append(
                {
                    "id": entity["id"],
                    "project_id": entity["project_id"],
                    "kind": entity["kind"],
                    "label": entity["name"],
                    "aliases": entity["aliases"],
                    "definition": entity["summary"],
                    "status": entity["status"],
                    "matched_by": matched_by,
                }
            )
        return options

    def update_entity(
        self,
        entity_id: str,
        *,
        expected_updated_at: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        allowed = {"kind", "name", "summary", "aliases", "status", "metadata"}
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported entity fields: {', '.join(sorted(unknown))}")
        current = self.get_entity(entity_id)
        if current is None:
            raise StoryStateError("entity not found")
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryStateError(
                f"revision conflict: expected {expected_updated_at}, current {current['updated_at']}"
            )
        values: dict[str, Any] = {}
        for field, value in changes.items():
            if field == "kind":
                value = self._required_text(value, field).lower()
                if value not in ENTITY_KINDS:
                    raise StoryStateError(f"unsupported entity kind: {value}")
                values[field] = value
            elif field == "name":
                values[field] = self._required_text(value, field)
            elif field in {"summary", "status"}:
                if field == "status" and value not in ENTITY_STATUSES:
                    raise StoryStateError(f"unsupported entity status: {value}")
                values[field] = str(value or "").strip()
            elif field == "aliases":
                values["aliases_json"] = json.dumps(
                    [str(alias).strip() for alias in (value or []) if str(alias).strip()],
                    ensure_ascii=False,
                )
            elif field == "metadata":
                values["metadata_json"] = json.dumps(dict(value or {}), ensure_ascii=False)
        if not values:
            return current
        values["updated_at"] = _now()
        assignments = ", ".join(f"{key} = ?" for key in values)
        try:
            with self._connect() as connection:
                connection.execute(
                    f"UPDATE entities SET {assignments} WHERE id = ? AND project_id = ?",
                    (*values.values(), entity_id, self.project_id),
                )
        except sqlite3.IntegrityError as exc:
            raise StoryStateError("entity update would create a duplicate") from exc
        return self.get_entity(entity_id)  # type: ignore[return-value]

    def delete_entity(
        self,
        entity_id: str,
        *,
        expected_updated_at: str | None = None,
    ) -> dict[str, Any]:
        """Delete one entity and let SQLite remove its dependent facts/relations."""
        current = self.get_entity(entity_id)
        if current is None:
            raise StoryStateError("entity not found")
        with self._connect() as connection:
            cursor = connection.execute(
                """
                DELETE FROM entities
                WHERE id = ? AND project_id = ?
                  AND (? IS NULL OR updated_at = ?)
                """,
                (entity_id, self.project_id, expected_updated_at, expected_updated_at),
            )
        if cursor.rowcount != 1:
            raise StoryStateError("revision conflict: entity changed before it was deleted")
        return current

    def get_relationship(self, relationship_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM relationships WHERE id = ? AND project_id = ?",
                (relationship_id, self.project_id),
            ).fetchone()
        return self._relationship(row) if row else None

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
        revision_id: str,
        notes: str,
        metadata: Mapping[str, Any] | None = None,
    ) -> tuple[str, str, list[dict[str, Any]], str, str | None, str | None, str, str, str, str, str]:
        source_entity_id = self._validate_entity_reference(
            self._required_text(source_entity_id, "source_entity_id"),
            "source_entity_id",
        )
        target_entity_id = self._validate_entity_reference(
            self._required_text(target_entity_id, "target_entity_id"),
            "target_entity_id",
        )
        relation_type = canonical_relation_type(relation_type)
        relation_spec = RELATION_TYPES[relation_type]
        direction = direction or relation_spec["direction"]
        if direction not in {"directed", "symmetric"}:
            raise StoryStateError(f"unsupported relationship direction: {direction}")
        if direction != relation_spec["direction"]:
            raise StoryStateError(
                f"relation type {relation_type} requires {relation_spec['direction']} direction"
            )
        if status not in RELATION_STATUSES:
            raise StoryStateError(f"unsupported relationship status: {status}")
        if visibility not in RELATION_VISIBILITIES:
            raise StoryStateError(f"unsupported relationship visibility: {visibility}")
        if source not in RELATION_SOURCES:
            raise StoryStateError(f"unsupported relationship source: {source}")
        if confidence not in RELATION_CONFIDENCES:
            raise StoryStateError(f"unsupported relationship confidence: {confidence}")
        for field, value in (("valid_from", valid_from), ("valid_to", valid_to)):
            if value is not None:
                try:
                    datetime.fromisoformat(value)
                except (TypeError, ValueError) as exc:
                    raise StoryStateError(f"{field} must be an ISO date/time") from exc
        if valid_from and valid_to and datetime.fromisoformat(valid_from) > datetime.fromisoformat(valid_to):
            raise StoryStateError("valid_from cannot be after valid_to")
        if source_entity_id == target_entity_id:
            raise StoryStateError("relationship endpoints must be different")
        evidence_list = self._normalize_evidence(evidence)
        revision_id = self._required_text(revision_id, "revision_id")
        notes = str(notes).strip()
        with self._connect() as connection:
            endpoint_rows = connection.execute(
                """
                SELECT id, kind FROM entities
                WHERE project_id = ? AND id IN (?, ?)
                """,
                (self.project_id, source_entity_id, target_entity_id),
            ).fetchall()
        if len(endpoint_rows) != 2:
            raise StoryStateError("relationship endpoints must belong to this project")
        endpoint_kinds = {row["id"]: row["kind"] for row in endpoint_rows}
        source_kinds = relation_spec.get("source_kinds")
        target_kinds = relation_spec.get("target_kinds")
        if source_kinds and (
            endpoint_kinds[source_entity_id] not in source_kinds
            or endpoint_kinds[target_entity_id] not in target_kinds
        ):
            raise StoryStateError(
                f"relationship {relation_type} has incompatible endpoint kinds: "
                f"{endpoint_kinds[source_entity_id]} -> {endpoint_kinds[target_entity_id]}"
            )
        return (
            relation_type,
            direction,
            evidence_list,
            status,
            valid_from,
            valid_to,
            visibility,
            source,
            confidence,
            revision_id,
            notes,
        )

    def validate_relationship_input(self, **values: Any) -> None:
        """Validate a relationship payload without opening a write transaction."""
        self._validate_relationship_values(**values)

    def create_relationship(
        self,
        *,
        source_entity_id: str,
        target_entity_id: str,
        relation_type: str,
        direction: str | None = None,
        evidence: Iterable[Mapping[str, Any]] | None = None,
        status: str = "active",
        valid_from: str | None = None,
        valid_to: str | None = None,
        visibility: str = "public",
        source: str = "author",
        confidence: str = "confirmed",
        revision_id: str = "initial",
        notes: str = "",
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        (
            relation_type,
            direction,
            evidence_list,
            status,
            valid_from,
            valid_to,
            visibility,
            source,
            confidence,
            revision_id,
            notes,
        ) = self._validate_relationship_values(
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
        )
        with self._connect() as connection:
            relationship_id = self._new_id("rel")
            now = _now()
            try:
                connection.execute(
                    """
                    INSERT INTO relationships
                    (id, project_id, source_entity_id, target_entity_id, relation_type,
                     direction, status, evidence_json, valid_from, valid_to, visibility,
                     source, confidence, revision_id, notes, metadata_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        relationship_id,
                        self.project_id,
                        source_entity_id,
                        target_entity_id,
                        relation_type,
                        direction,
                        status,
                        json.dumps(evidence_list, ensure_ascii=False),
                        valid_from,
                        valid_to,
                        visibility,
                        source,
                        confidence,
                        self._required_text(revision_id, "revision_id"),
                        str(notes).strip(),
                        json.dumps(dict(metadata or {}), ensure_ascii=False),
                        now,
                        now,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM relationships WHERE id = ?", (relationship_id,)
                ).fetchone()
            except sqlite3.IntegrityError as exc:
                raise StoryStateError("relationship already exists") from exc
        return self._relationship(row)

    def update_relationship(
        self,
        relationship_id: str,
        *,
        expected_revision_id: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        allowed = {
            "source_entity_id",
            "target_entity_id",
            "relation_type",
            "direction",
            "evidence",
            "status",
            "valid_from",
            "valid_to",
            "visibility",
            "source",
            "confidence",
            "revision_id",
            "notes",
            "metadata",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported relationship fields: {', '.join(sorted(unknown))}")
        current = self.get_relationship(relationship_id)
        if current is None:
            raise StoryStateError("relationship not found")
        if expected_revision_id is not None and expected_revision_id != current["revision_id"]:
            raise StoryStateError(
                f"revision conflict: expected {expected_revision_id}, current {current['revision_id']}"
            )
        merged = {
            "source_entity_id": current["source_entity_id"],
            "target_entity_id": current["target_entity_id"],
            "relation_type": current["relation_type"],
            "direction": current["direction"],
            "evidence": current["evidence"],
            "status": current["status"],
            "valid_from": current["valid_from"],
            "valid_to": current["valid_to"],
            "visibility": current["visibility"],
            "source": current["source"],
            "confidence": current["confidence"],
            "revision_id": current["revision_id"],
            "notes": current["notes"],
            "metadata": current["metadata"],
        }
        merged.update(changes)
        (
            relation_type,
            direction,
            evidence_list,
            status,
            valid_from,
            valid_to,
            visibility,
            source,
            confidence,
            revision_id,
            notes,
        ) = self._validate_relationship_values(**merged)
        with self._connect() as connection:
            try:
                connection.execute(
                    """
                    UPDATE relationships SET
                        source_entity_id = ?, target_entity_id = ?, relation_type = ?,
                        direction = ?, status = ?, evidence_json = ?, valid_from = ?,
                        valid_to = ?, visibility = ?, source = ?, confidence = ?,
                        revision_id = ?, notes = ?, metadata_json = ?, updated_at = ?
                    WHERE id = ? AND project_id = ?
                    """,
                    (
                        merged["source_entity_id"],
                        merged["target_entity_id"],
                        relation_type,
                        direction,
                        status,
                        json.dumps(evidence_list, ensure_ascii=False),
                        valid_from,
                        valid_to,
                        visibility,
                        source,
                        confidence,
                        revision_id,
                        notes,
                        json.dumps(dict(merged.get("metadata") or {}), ensure_ascii=False),
                        _now(),
                        relationship_id,
                        self.project_id,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise StoryStateError("relationship update would create a duplicate") from exc
        return self.get_relationship(relationship_id)  # type: ignore[return-value]

    def delete_relationship(
        self,
        relationship_id: str,
        *,
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        """Delete one project-scoped relationship after an optional revision check."""
        current = self.get_relationship(relationship_id)
        if current is None:
            raise StoryStateError("relationship not found")
        with self._connect() as connection:
            cursor = connection.execute(
                """
                DELETE FROM relationships
                WHERE id = ? AND project_id = ?
                  AND (? IS NULL OR revision_id = ?)
                """,
                (relationship_id, self.project_id, expected_revision_id, expected_revision_id),
            )
        if cursor.rowcount != 1:
            raise StoryStateError("revision conflict: relationship changed before it was deleted")
        return current

    def list_relationships(
        self,
        *,
        entity_id: str | None = None,
        source_entity_id: str | None = None,
        target_entity_id: str | None = None,
        relation_type: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if entity_id:
            clauses.append("(source_entity_id = ? OR target_entity_id = ?)")
            params.extend([entity_id, entity_id])
        if source_entity_id:
            clauses.append("source_entity_id = ?")
            params.append(source_entity_id)
        if target_entity_id:
            clauses.append("target_entity_id = ?")
            params.append(target_entity_id)
        if relation_type:
            clauses.append("relation_type = ?")
            params.append(canonical_relation_type(relation_type))
        if status:
            if status not in RELATION_STATUSES:
                raise StoryStateError(f"unsupported relationship status: {status}")
            clauses.append("status = ?")
            params.append(status)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM relationships WHERE {' AND '.join(clauses)} ORDER BY created_at, id",
                params,
            ).fetchall()
        return [self._relationship(row) for row in rows]

    def list_diagnostics(self) -> list[dict[str, Any]]:
        """Run cheap deterministic checks without invoking a model or provider."""
        diagnostics: list[dict[str, Any]] = []
        relationships = self.list_relationships()
        seen_symmetric: set[tuple[str, str, str]] = set()
        for relationship in relationships:
            relation_type = relationship["relation_type"]
            specification = RELATION_TYPES.get(relation_type)
            if specification is None:
                diagnostics.append({"code": "unregistered_relation_type", "severity": "error", "relationship_id": relationship["id"]})
                continue
            if relationship["direction"] != specification["direction"]:
                diagnostics.append({"code": "invalid_relation_direction", "severity": "error", "relationship_id": relationship["id"]})
            try:
                if relationship["valid_from"] and relationship["valid_to"]:
                    if datetime.fromisoformat(relationship["valid_from"]) > datetime.fromisoformat(relationship["valid_to"]):
                        diagnostics.append({"code": "invalid_time_range", "severity": "error", "relationship_id": relationship["id"]})
            except ValueError:
                diagnostics.append({"code": "invalid_time_range", "severity": "error", "relationship_id": relationship["id"]})
            if not relationship["evidence"]:
                diagnostics.append({
                    "code": "insufficient_evidence",
                    "severity": "info",
                    "message": "Relationship has no source evidence yet.",
                    "relationship_id": relationship["id"],
                })
            if specification["direction"] == "symmetric":
                pair = (relation_type, relationship["source_entity_id"], relationship["target_entity_id"])
                reverse = (relation_type, relationship["target_entity_id"], relationship["source_entity_id"])
                if reverse in seen_symmetric:
                    diagnostics.append({
                        "code": "duplicate_symmetric_relationship",
                        "severity": "warning",
                        "relationship_id": relationship["id"],
                    })
                seen_symmetric.add(pair)
        return diagnostics

    def create_proposal(
        self,
        *,
        kind: str,
        payload: Mapping[str, Any],
        source_revision: str | None = None,
        before: Mapping[str, Any] | None = None,
        after: Mapping[str, Any] | None = None,
        affected: Mapping[str, Any] | None = None,
        conflicts: Iterable[Mapping[str, Any]] | None = None,
        risks: Iterable[Mapping[str, Any]] | None = None,
        source_fingerprint: str = "",
        idempotency_key: str = "",
        commit_message: str = "",
        actor: str = "author",
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        kind = self._required_text(kind, "kind")
        source_revision = self._required_text(source_revision, "source_revision")
        proposal_id = self._new_id("proposal")
        payload_hash = hashlib.sha256(
            json.dumps(dict(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        idempotency_key = str(idempotency_key or "").strip()
        now = _now()
        with self._connect() as connection:
            if idempotency_key:
                previous = connection.execute(
                    "SELECT * FROM proposals WHERE project_id = ? AND idempotency_key = ?",
                    (self.project_id, idempotency_key),
                ).fetchone()
                if previous is not None:
                    if str(previous["payload_hash"] or "") != payload_hash:
                        raise StoryStateError("proposal idempotency conflict")
                    return self._proposal(previous)
            connection.execute(
                """
                INSERT INTO proposals
                (id, project_id, kind, payload_json, status, source_revision,
                 payload_hash, before_json, after_json, affected_json, conflicts_json,
                 risks_json, source_fingerprint, idempotency_key, commit_message,
                 actor, operation_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    proposal_id,
                    self.project_id,
                    kind,
                    json.dumps(dict(payload), ensure_ascii=False),
                    source_revision,
                    payload_hash,
                    json.dumps(dict(before or {}), ensure_ascii=False),
                    json.dumps(dict(after or {}), ensure_ascii=False),
                    json.dumps(dict(affected or {}), ensure_ascii=False),
                    json.dumps(list(conflicts or []), ensure_ascii=False),
                    json.dumps(list(risks or []), ensure_ascii=False),
                    str(source_fingerprint or ""),
                    idempotency_key,
                    str(commit_message or "").strip(),
                    str(actor or "author").strip() or "author",
                    operation_id,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
        return self._proposal(row)

    def list_proposals(self, *, status: str | None = None) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.project_id]
        if status:
            if status not in PROPOSAL_STATUSES:
                raise StoryStateError(f"unsupported proposal status: {status}")
            clauses.append("status = ?")
            params.append(status)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM proposals WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC, id DESC",
                params,
            ).fetchall()
        return [self._proposal(row) for row in rows]

    def get_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM proposals WHERE id = ? AND project_id = ?",
                (str(proposal_id), self.project_id),
            ).fetchone()
        return self._proposal(row) if row else None

    def set_proposal_status(self, proposal_id: str, status: str) -> dict[str, Any]:
        if status not in PROPOSAL_STATUSES:
            raise StoryStateError(f"unsupported proposal status: {status}")
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE proposals SET status = ?, updated_at = ?
                WHERE id = ? AND project_id = ?
                """,
                (status, _now(), proposal_id, self.project_id),
            )
            row = connection.execute(
                "SELECT * FROM proposals WHERE id = ? AND project_id = ?",
                (proposal_id, self.project_id),
            ).fetchone()
        if row is None:
            raise StoryStateError("proposal not found")
        return self._proposal(row)

    @staticmethod
    def _commit(row: sqlite3.Row, *, include_snapshot: bool = False) -> dict[str, Any]:
        item = dict(row)
        snapshot_json = item.pop("snapshot_json", None)
        if include_snapshot and snapshot_json is not None:
            item["snapshot"] = json.loads(snapshot_json)
        return item

    @staticmethod
    def _table_exists(connection: sqlite3.Connection, table: str) -> bool:
        return connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone() is not None

    def _workflow_snapshot_rows(self, table: str) -> list[dict[str, Any]]:
        """Read optional review/job tables without making them core schema."""
        json_fields = {
            "story_audits": ("report_json", "report"),
            "story_findings": ("source_json", "source"),
            "story_jobs": ("input_json", "input", "result_json", "result", "error_json", "error"),
            "story_job_events": ("payload_json", "payload"),
        }
        with self._connect() as connection:
            if not self._table_exists(connection, table):
                return []
            if table == "story_job_events":
                rows = connection.execute(
                    "SELECT * FROM story_job_events WHERE project_id = ? ORDER BY job_id, seq",
                    (self.project_id,),
                ).fetchall()
            else:
                rows = connection.execute(
                    f"SELECT * FROM {table} WHERE project_id = ? ORDER BY rowid",
                    (self.project_id,),
                ).fetchall()
        result: list[dict[str, Any]] = []
        fields = json_fields.get(table, ())
        for row in rows:
            item = dict(row)
            for index in range(0, len(fields), 2):
                raw_field, public_field = fields[index], fields[index + 1]
                raw_value = item.pop(raw_field, None)
                item[public_field] = _json_value(raw_value, None)
            if table == "story_proposal_meta":
                item["id"] = item.get("proposal_id")
            elif table == "story_job_events":
                item["id"] = f"{item.get('job_id')}:{item.get('seq')}"
            result.append(item)
        return result

    def _restore_workflow_rows(
        self,
        connection: sqlite3.Connection,
        snapshot: Mapping[str, Any],
        *,
        entity_ids: set[str],
        chapter_ids: set[str],
        revision_ids: set[str],
        proposal_ids: set[str],
    ) -> None:
        """Restore optional review/job state inside the caller's transaction."""
        tables = (
            "story_waivers",
            "story_findings",
            "story_audits",
            "story_proposal_meta",
            "story_job_events",
            "story_jobs",
            "story_review_idempotency",
            "story_job_idempotency",
        )
        for table in tables:
            if self._table_exists(connection, table):
                connection.execute(f"DELETE FROM {table} WHERE project_id = ?", (self.project_id,))

        audits = snapshot.get("audits", []) or []
        audit_ids: set[str] = set()
        if self._table_exists(connection, "story_audits"):
            for audit in audits:
                if audit.get("project_id") != self.project_id:
                    raise StoryStateError("commit contains a cross-project audit")
                audit_id = self._required_text(audit.get("id"), "audit.id")
                if audit.get("chapter_id") not in chapter_ids or audit.get("chapter_revision_id") not in revision_ids:
                    raise StoryStateError("commit contains a dangling audit reference")
                audit_ids.add(audit_id)
                connection.execute(
                    """
                    INSERT INTO story_audits
                    (id, project_id, chapter_id, chapter_revision_id, input_fingerprint,
                     rule_version, status, report_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        audit_id,
                        self.project_id,
                        audit["chapter_id"],
                        audit["chapter_revision_id"],
                        str(audit.get("input_fingerprint") or ""),
                        str(audit.get("rule_version") or "deterministic-v1"),
                        str(audit.get("status") or "unverified"),
                        json.dumps(audit.get("report") or {}, ensure_ascii=False),
                        audit.get("created_at", _now()),
                        audit.get("updated_at", _now()),
                    ),
                )

        finding_ids: set[str] = set()
        findings = snapshot.get("findings", []) or []
        if self._table_exists(connection, "story_findings"):
            for finding in findings:
                if finding.get("project_id") != self.project_id or finding.get("audit_id") not in audit_ids:
                    raise StoryStateError("commit contains a dangling finding reference")
                finding_id = self._required_text(finding.get("id"), "finding.id")
                finding_ids.add(finding_id)
                connection.execute(
                    """
                    INSERT INTO story_findings
                    (id, project_id, audit_id, rule_id, rule_version, severity,
                     message, source_json, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        finding_id,
                        self.project_id,
                        finding["audit_id"],
                        self._required_text(finding.get("rule_id"), "finding.rule_id"),
                        str(finding.get("rule_version") or "deterministic-v1"),
                        str(finding.get("severity") or "info"),
                        self._required_text(finding.get("message"), "finding.message"),
                        json.dumps(finding.get("source") or {}, ensure_ascii=False),
                        str(finding.get("status") or "active"),
                        finding.get("created_at", _now()),
                        finding.get("updated_at", _now()),
                    ),
                )

        waivers = snapshot.get("waivers", []) or []
        if self._table_exists(connection, "story_waivers"):
            for waiver in waivers:
                if (
                    waiver.get("project_id") != self.project_id
                    or waiver.get("audit_id") not in audit_ids
                    or waiver.get("finding_id") not in finding_ids
                ):
                    raise StoryStateError("commit contains a dangling waiver reference")
                connection.execute(
                    """
                    INSERT INTO story_waivers
                    (id, project_id, finding_id, audit_id, input_fingerprint,
                     scope, reason, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        self._required_text(waiver.get("id"), "waiver.id"),
                        self.project_id,
                        waiver["finding_id"],
                        waiver["audit_id"],
                        str(waiver.get("input_fingerprint") or ""),
                        str(waiver.get("scope") or "chapter"),
                        self._required_text(waiver.get("reason"), "waiver.reason"),
                        waiver.get("created_at", _now()),
                    ),
                )

        proposal_meta = snapshot.get("proposal_meta", []) or []
        if self._table_exists(connection, "story_proposal_meta"):
            for meta in proposal_meta:
                if meta.get("project_id") != self.project_id or meta.get("proposal_id") not in proposal_ids:
                    raise StoryStateError("commit contains a dangling proposal metadata reference")
                connection.execute(
                    """
                    INSERT INTO story_proposal_meta
                    (proposal_id, project_id, task, input_fingerprint,
                     chapter_revision_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        meta["proposal_id"],
                        self.project_id,
                        str(meta.get("task") or "canon-proposal"),
                        str(meta.get("input_fingerprint") or ""),
                        meta.get("chapter_revision_id"),
                        meta.get("created_at", _now()),
                    ),
                )

        jobs = snapshot.get("jobs", []) or []
        job_ids: set[str] = set()
        if self._table_exists(connection, "story_jobs"):
            for job in jobs:
                if job.get("project_id") != self.project_id:
                    raise StoryStateError("commit contains a cross-project job")
                if job.get("chapter_id") and job.get("chapter_id") not in chapter_ids:
                    raise StoryStateError("commit contains a dangling job chapter")
                if job.get("chapter_revision_id") and job.get("chapter_revision_id") not in revision_ids:
                    raise StoryStateError("commit contains a dangling job revision")
                job_id = self._required_text(job.get("id"), "job.id")
                job_ids.add(job_id)
                status = str(job.get("status") or "queued")
                error = job.get("error")
                if status in {"queued", "running"}:
                    status = "outcome_unknown"
                    error = {"code": "recovery_required", "reason": "commit_restore"}
                connection.execute(
                    """
                    INSERT INTO story_jobs
                    (id, project_id, task, status, input_json, input_fingerprint,
                     chapter_id, chapter_revision_id, story_commit_id, attempt,
                     worker_id, lease_token, lease_expires_at, result_json, error_json,
                     created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        self.project_id,
                        self._required_text(job.get("task"), "job.task"),
                        status,
                        json.dumps(job.get("input") or {}, ensure_ascii=False),
                        str(job.get("input_fingerprint") or ""),
                        job.get("chapter_id"),
                        job.get("chapter_revision_id"),
                        job.get("story_commit_id"),
                        int(job.get("attempt", 1)),
                        json.dumps(job.get("result"), ensure_ascii=False) if job.get("result") is not None else None,
                        json.dumps(error, ensure_ascii=False) if error is not None else None,
                        job.get("created_at", _now()),
                        job.get("updated_at", _now()),
                    ),
                )

        events = snapshot.get("job_events", []) or []
        if self._table_exists(connection, "story_job_events"):
            for event in events:
                if event.get("project_id") != self.project_id or event.get("job_id") not in job_ids:
                    raise StoryStateError("commit contains a dangling job event")
                connection.execute(
                    """
                    INSERT INTO story_job_events
                    (job_id, seq, project_id, event_type, payload_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event["job_id"],
                        int(event.get("seq", 0)),
                        self.project_id,
                        self._required_text(event.get("event_type"), "job_event.event_type"),
                        json.dumps(event.get("payload") or {}, ensure_ascii=False),
                        event.get("created_at", _now()),
                    ),
                )

    def _story_snapshot(self) -> dict[str, Any]:
        chapters = self.list_chapters()
        # Narrative tables are additive and initialized lazily so existing
        # vaults remain readable.  Once present, they are part of every Story
        # Commit just like chapters, jobs, and review findings.
        from .story_narrative import NarrativeStore

        narrative = NarrativeStore(self).snapshot()
        return {
            "project": self.get_project(),
            "entities": self.list_entities(status=None),
            "relationships": self.list_relationships(),
            "proposals": self.list_proposals(),
            "chapters": chapters,
            "chapter_revisions": [
                revision
                for chapter in chapters
                for revision in self.list_chapter_revisions(chapter["id"])
            ],
            "facts": self.list_facts(),
            "threads": self.list_threads(),
            "audits": self._workflow_snapshot_rows("story_audits"),
            "findings": self._workflow_snapshot_rows("story_findings"),
            "waivers": self._workflow_snapshot_rows("story_waivers"),
            "proposal_meta": self._workflow_snapshot_rows("story_proposal_meta"),
            "jobs": self._workflow_snapshot_rows("story_jobs"),
            "job_events": self._workflow_snapshot_rows("story_job_events"),
            "narrative": narrative,
        }

    def create_commit(self, *, message: str, author: str = "author") -> dict[str, Any]:
        message = self._required_text(message, "message")
        author = self._required_text(author, "author")
        snapshot = self._story_snapshot()
        now = _now()
        with self._connect() as connection:
            parent = connection.execute(
                """
                SELECT id FROM story_commits
                WHERE project_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT 1
                """,
                (self.project_id,),
            ).fetchone()
            commit_id = self._new_id("commit")
            connection.execute(
                """
                INSERT INTO story_commits
                (id, project_id, message, author, parent_id, snapshot_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    commit_id,
                    self.project_id,
                    message,
                    author,
                    parent["id"] if parent else None,
                    json.dumps(snapshot, ensure_ascii=False),
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM story_commits WHERE id = ? AND project_id = ?",
                (commit_id, self.project_id),
            ).fetchone()
        return self._commit(row)  # type: ignore[arg-type]

    def get_commit(self, commit_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_commits WHERE id = ? AND project_id = ?",
                (commit_id, self.project_id),
            ).fetchone()
        return self._commit(row, include_snapshot=True) if row else None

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

    def diff_commit(
        self,
        base_commit_id: str,
        *,
        target_commit_id: str | None = None,
    ) -> dict[str, Any]:
        """Return a read-only Story Control diff against a checkpoint or current state."""
        base = self.get_commit(base_commit_id)
        if base is None:
            raise StoryStateError("base commit not found")
        base_snapshot = base.get("snapshot") or {}
        if (base_snapshot.get("project") or {}).get("id") != self.project_id:
            raise StoryStateError("commit belongs to another project")

        if target_commit_id is None:
            target_snapshot = self._story_snapshot()
        else:
            target = self.get_commit(target_commit_id)
            if target is None:
                raise StoryStateError("target commit not found")
            target_snapshot = target.get("snapshot") or {}
            if (target_snapshot.get("project") or {}).get("id") != self.project_id:
                raise StoryStateError("commit belongs to another project")

        before_project = base_snapshot.get("project") or {}
        after_project = target_snapshot.get("project") or {}
        return {
            "project_id": self.project_id,
            "base_commit_id": base_commit_id,
            "target_commit_id": target_commit_id,
            "project_changed": before_project != after_project,
            "entities": self._diff_collection(
                base_snapshot.get("entities", []), target_snapshot.get("entities", [])
            ),
            "relationships": self._diff_collection(
                base_snapshot.get("relationships", []), target_snapshot.get("relationships", [])
            ),
            "proposals": self._diff_collection(
                base_snapshot.get("proposals", []), target_snapshot.get("proposals", [])
            ),
            "chapters": self._diff_collection(
                base_snapshot.get("chapters", []), target_snapshot.get("chapters", [])
            ),
            "chapter_revisions": self._diff_collection(
                base_snapshot.get("chapter_revisions", []),
                target_snapshot.get("chapter_revisions", []),
            ),
            "facts": self._diff_collection(
                base_snapshot.get("facts", []), target_snapshot.get("facts", [])
            ),
            "threads": self._diff_collection(
                base_snapshot.get("threads", []), target_snapshot.get("threads", [])
            ),
            "audits": self._diff_collection(
                base_snapshot.get("audits", []), target_snapshot.get("audits", [])
            ),
            "findings": self._diff_collection(
                base_snapshot.get("findings", []), target_snapshot.get("findings", [])
            ),
            "waivers": self._diff_collection(
                base_snapshot.get("waivers", []), target_snapshot.get("waivers", [])
            ),
            "proposal_meta": self._diff_collection(
                base_snapshot.get("proposal_meta", []), target_snapshot.get("proposal_meta", [])
            ),
            "jobs": self._diff_collection(
                base_snapshot.get("jobs", []), target_snapshot.get("jobs", [])
            ),
            "job_events": self._diff_collection(
                base_snapshot.get("job_events", []), target_snapshot.get("job_events", [])
            ),
            "card_sets": self._diff_collection(
                (base_snapshot.get("narrative") or {}).get("card_sets", []),
                (target_snapshot.get("narrative") or {}).get("card_sets", []),
            ),
            "story_cards": self._diff_collection(
                (base_snapshot.get("narrative") or {}).get("story_cards", []),
                (target_snapshot.get("narrative") or {}).get("story_cards", []),
            ),
            "narrative_runs": self._diff_collection(
                (base_snapshot.get("narrative") or {}).get("narrative_runs", []),
                (target_snapshot.get("narrative") or {}).get("narrative_runs", []),
            ),
            "draft_candidates": self._diff_collection(
                (base_snapshot.get("narrative") or {}).get("draft_candidates", []),
                (target_snapshot.get("narrative") or {}).get("draft_candidates", []),
            ),
            "setting_candidates": self._diff_collection(
                (base_snapshot.get("narrative") or {}).get("setting_candidates", []),
                (target_snapshot.get("narrative") or {}).get("setting_candidates", []),
            ),
            "delivery_artifacts": self._diff_collection(
                (base_snapshot.get("narrative") or {}).get("delivery_artifacts", []),
                (target_snapshot.get("narrative") or {}).get("delivery_artifacts", []),
            ),
        }

    def list_commits(self, *, limit: int = 50) -> list[dict[str, Any]]:
        if not isinstance(limit, int) or not 1 <= limit <= 200:
            raise StoryStateError("limit must be between 1 and 200")
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, project_id, message, author, parent_id, created_at
                FROM story_commits
                WHERE project_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (self.project_id, limit),
            ).fetchall()
        return [self._commit(row) for row in rows]

    def restore_commit(self, commit_id: str, *, message: str | None = None) -> dict[str, Any]:
        target = self.get_commit(commit_id)
        if target is None:
            raise StoryStateError("commit not found")
        snapshot = target.get("snapshot") or {}
        project = snapshot.get("project") or {}
        if project.get("id") != self.project_id:
            raise StoryStateError("commit belongs to another project")

        from .story_narrative import NarrativeStore

        narrative = NarrativeStore(self)
        checkpoint = self.create_commit(message=f"Checkpoint before restoring {commit_id}")
        try:
            with self._connect() as connection:
                connection.execute(
                    "UPDATE projects SET name = ?, description = ?, updated_at = ? WHERE id = ?",
                    (
                        self._required_text(project.get("name"), "project.name"),
                        str(project.get("description") or ""),
                        _now(),
                        self.project_id,
                    ),
                )
                # Remove dependent state before entities.  The explicit order
                # keeps restores valid even when foreign-key enforcement is
                # enabled on a database created by a later schema version.
                connection.execute("DELETE FROM facts WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM relationships WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM threads WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM chapter_revisions WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM chapters WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM entities WHERE project_id = ?", (self.project_id,))
                connection.execute("DELETE FROM proposals WHERE project_id = ?", (self.project_id,))

                entity_ids: set[str] = set()
                for entity in snapshot.get("entities", []):
                    if entity.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project entity")
                    entity_ids.add(self._required_text(entity.get("id"), "entity.id"))
                    connection.execute(
                        """
                        INSERT INTO entities
                        (id, project_id, kind, name, summary, aliases_json, status,
                         metadata_json, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            entity["id"], self.project_id, entity["kind"], entity["name"],
                            entity.get("summary", ""), json.dumps(entity.get("aliases", []), ensure_ascii=False),
                            entity.get("status", "active"), json.dumps(entity.get("metadata", {}), ensure_ascii=False),
                            entity.get("created_at", _now()), entity.get("updated_at", _now()),
                        ),
                    )

                chapter_ids: set[str] = set()
                for chapter in snapshot.get("chapters", []):
                    if chapter.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project chapter")
                    chapter_id = self._required_text(chapter.get("id"), "chapter.id")
                    chapter_ids.add(chapter_id)
                    pov_entity_id = chapter.get("pov_entity_id")
                    if pov_entity_id is not None and pov_entity_id not in entity_ids:
                        raise StoryStateError("commit contains a dangling chapter POV endpoint")
                    participants = self._normalize_entity_ids(
                        chapter.get("participant_entity_ids", []), "participant_entity_id"
                    )
                    if not set(participants).issubset(entity_ids):
                        raise StoryStateError("commit contains a dangling chapter participant endpoint")
                    connection.execute(
                        """
                        INSERT INTO chapters
                        (id, project_id, note_path, title, status, pov_entity_id,
                         participant_entity_ids_json, contract_json, current_revision_id,
                         content_hash, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            chapter_id,
                            self.project_id,
                            self._required_text(chapter.get("note_path"), "chapter.note_path"),
                            self._required_text(chapter.get("title"), "chapter.title"),
                            chapter.get("status", "planned"),
                            pov_entity_id,
                            json.dumps(participants, ensure_ascii=False),
                            json.dumps(chapter.get("contract", {}), ensure_ascii=False),
                            self._required_text(
                                chapter.get("current_revision_id"),
                                "chapter.current_revision_id",
                            ),
                            str(chapter.get("content_hash") or ""),
                            chapter.get("created_at", _now()),
                            chapter.get("updated_at", _now()),
                        ),
                    )

                revision_ids: set[str] = set()
                for revision in snapshot.get("chapter_revisions", []):
                    if revision.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project chapter revision")
                    if revision.get("chapter_id") not in chapter_ids:
                        raise StoryStateError("commit contains a dangling chapter revision")
                    revision_ids.add(self._required_text(revision.get("id"), "chapter_revision.id"))
                    connection.execute(
                        """
                        INSERT INTO chapter_revisions
                        (id, chapter_id, project_id, base_revision_id, content_hash,
                         content_length, author, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            self._required_text(revision.get("id"), "chapter_revision.id"),
                            revision["chapter_id"],
                            self.project_id,
                            revision.get("base_revision_id"),
                            str(revision.get("content_hash") or ""),
                            int(revision.get("content_length", 0)),
                            self._required_text(revision.get("author", "author"), "chapter_revision.author"),
                            revision.get("created_at", _now()),
                        ),
                    )

                for fact in snapshot.get("facts", []):
                    if fact.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project fact")
                    if fact.get("subject_entity_id") not in entity_ids:
                        raise StoryStateError("commit contains a dangling fact subject")
                    object_entity_id = fact.get("object_entity_id")
                    if object_entity_id is not None and object_entity_id not in entity_ids:
                        raise StoryStateError("commit contains a dangling fact object")
                    if object_entity_id is None and not str(fact.get("object_value") or "").strip():
                        raise StoryStateError("commit contains a fact without an object")
                    connection.execute(
                        """
                        INSERT INTO facts
                        (id, project_id, subject_entity_id, predicate, object_entity_id,
                         object_value, status, evidence_json, valid_from, valid_to, source,
                         confidence, revision_id, notes, metadata_json, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            self._required_text(fact.get("id"), "fact.id"),
                            self.project_id,
                            fact["subject_entity_id"],
                            self._required_text(fact.get("predicate"), "fact.predicate"),
                            object_entity_id,
                            str(fact.get("object_value") or "").strip() or None,
                            fact.get("status", "active"),
                            json.dumps(fact.get("evidence", []), ensure_ascii=False),
                            fact.get("valid_from"),
                            fact.get("valid_to"),
                            fact.get("source", "author"),
                            fact.get("confidence", "confirmed"),
                            self._required_text(fact.get("revision_id", "initial"), "fact.revision_id"),
                            str(fact.get("notes") or ""),
                            json.dumps(fact.get("metadata", {}), ensure_ascii=False),
                            fact.get("created_at", _now()),
                            fact.get("updated_at", _now()),
                        ),
                    )

                for relationship in snapshot.get("relationships", []):
                    if relationship.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project relationship")
                    if relationship.get("source_entity_id") not in entity_ids or relationship.get("target_entity_id") not in entity_ids:
                        raise StoryStateError("commit contains a dangling relationship endpoint")
                    connection.execute(
                        """
                        INSERT INTO relationships
                        (id, project_id, source_entity_id, target_entity_id, relation_type,
                         direction, status, evidence_json, valid_from, valid_to, visibility,
                         source, confidence, revision_id, notes, metadata_json, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            relationship["id"], self.project_id, relationship["source_entity_id"],
                            relationship["target_entity_id"], relationship["relation_type"],
                            relationship.get("direction", "directed"), relationship.get("status", "active"),
                            json.dumps(relationship.get("evidence", []), ensure_ascii=False),
                            relationship.get("valid_from"), relationship.get("valid_to"),
                            relationship.get("visibility", "public"), relationship.get("source", "author"),
                            relationship.get("confidence", "confirmed"), relationship.get("revision_id", "initial"),
                            relationship.get("notes", ""),
                            json.dumps(relationship.get("metadata", {}), ensure_ascii=False),
                            relationship.get("created_at", _now()),
                            relationship.get("updated_at", _now()),
                        ),
                    )

                for thread in snapshot.get("threads", []):
                    if thread.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project thread")
                    thread_entity_ids = self._normalize_entity_ids(
                        thread.get("entity_ids", []), "entity_id"
                    )
                    thread_chapter_ids = self._normalize_entity_ids(
                        thread.get("chapter_ids", []), "chapter_id"
                    )
                    if not set(thread_entity_ids).issubset(entity_ids):
                        raise StoryStateError("commit contains a dangling thread entity")
                    if not set(thread_chapter_ids).issubset(chapter_ids):
                        raise StoryStateError("commit contains a dangling thread chapter")
                    connection.execute(
                        """
                        INSERT INTO threads
                        (id, project_id, title, summary, status, entity_ids_json,
                         chapter_ids_json, revision_id, metadata_json, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            self._required_text(thread.get("id"), "thread.id"),
                            self.project_id,
                            self._required_text(thread.get("title"), "thread.title"),
                            str(thread.get("summary") or ""),
                            thread.get("status", "open"),
                            json.dumps(thread_entity_ids, ensure_ascii=False),
                            json.dumps(thread_chapter_ids, ensure_ascii=False),
                            self._required_text(thread.get("revision_id", "initial"), "thread.revision_id"),
                            json.dumps(thread.get("metadata", {}), ensure_ascii=False),
                            thread.get("created_at", _now()),
                            thread.get("updated_at", _now()),
                        ),
                    )

                proposal_ids: set[str] = set()
                for proposal in snapshot.get("proposals", []):
                    if proposal.get("project_id") != self.project_id:
                        raise StoryStateError("commit contains a cross-project proposal")
                    proposal_ids.add(self._required_text(proposal.get("id"), "proposal.id"))
                    connection.execute(
                        """
                        INSERT INTO proposals
                        (id, project_id, kind, payload_json, status, source_revision,
                         payload_hash, before_json, after_json, affected_json, conflicts_json,
                         risks_json, source_fingerprint, idempotency_key, commit_message,
                         actor, operation_id, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            proposal["id"], self.project_id, proposal["kind"],
                            json.dumps(proposal.get("payload", {}), ensure_ascii=False),
                            proposal.get("status", "pending"), proposal.get("source_revision"),
                            proposal.get("payload_hash", ""),
                            json.dumps(proposal.get("before", {}), ensure_ascii=False),
                            json.dumps(proposal.get("after", {}), ensure_ascii=False),
                            json.dumps(proposal.get("affected", {}), ensure_ascii=False),
                            json.dumps(proposal.get("conflicts", []), ensure_ascii=False),
                            json.dumps(proposal.get("risks", []), ensure_ascii=False),
                            proposal.get("source_fingerprint", ""),
                            proposal.get("idempotency_key", ""),
                            proposal.get("commit_message", ""),
                            proposal.get("actor", "author"),
                            proposal.get("operation_id"),
                            proposal.get("created_at", _now()), proposal.get("updated_at", _now()),
                        ),
                    )

                self._restore_workflow_rows(
                    connection,
                    snapshot,
                    entity_ids=entity_ids,
                    chapter_ids=chapter_ids,
                    revision_ids=revision_ids,
                    proposal_ids=proposal_ids,
                )
                narrative.restore_snapshot(connection, snapshot.get("narrative"))
        except (KeyError, sqlite3.IntegrityError) as exc:
            raise StoryStateError("commit restore failed; current state was not published") from exc

        restored_commit = self.create_commit(message=message or f"Restore {commit_id}")
        return {
            "restored_from": commit_id,
            "checkpoint": checkpoint,
            "commit": restored_commit,
        }
