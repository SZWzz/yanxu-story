"""Blueprint persistence schema — four tables and their indexes, idempotent DDL.

Ownership and shape decisions (target contract §1.2):

* ``story_blueprint_heads`` holds the **book** current pointer and the chapter
  adoption linkage. A chapter's *current* planning is still read from the live
  chapter row (`contract.goals` / `contract.blueprint`); the head only says which
  immutable revision was adopted, so there is exactly one owner of "what the
  chapter blueprint currently is".
* ``story_blueprint_revisions`` is append-only. Restoring an old version creates a
  new row — the history is evidence, so nothing here is ever updated in place.
* ``story_blueprint_drafts`` holds the author's working copy and any number of AI
  proposals. Save ≠ adopt: a row here can be perfectly valid and still never have
  been adopted.
* ``story_blueprint_operations`` makes save/reject/adopt/restore replayable: the
  stable operation id plus the input fingerprint is what turns a repeated request
  into the original receipt instead of a second write.

This module only declares DDL. Reads/writes live in
``story_blueprint_repository``; the DDL is executed from ``story_schema`` so a
store still initializes its whole schema in one place. Initialization never
creates an empty adopted revision and never sends a model request.
"""

from __future__ import annotations

from typing import Any

BLUEPRINT_TABLES = (
    "story_blueprint_heads",
    "story_blueprint_revisions",
    "story_blueprint_drafts",
    "story_blueprint_operations",
)

BLUEPRINT_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_blueprint_heads (
    project_id TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    chapter_id TEXT,
    current_revision_id TEXT,
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (project_id, scope_key)
);

CREATE TABLE IF NOT EXISTS story_blueprint_revisions (
    id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    content_json TEXT NOT NULL DEFAULT '{}',
    content_hash TEXT NOT NULL DEFAULT '',
    parent_revision_id TEXT,
    draft_id TEXT,
    source_json TEXT NOT NULL DEFAULT '{}',
    adopted_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    UNIQUE (project_id, id)
);

CREATE TABLE IF NOT EXISTS story_blueprint_drafts (
    id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0,
    origin TEXT NOT NULL DEFAULT 'manual',
    status TEXT NOT NULL DEFAULT 'editing',
    content_json TEXT NOT NULL DEFAULT '{}',
    content_hash TEXT NOT NULL DEFAULT '',
    base_content_hash TEXT NOT NULL DEFAULT '',
    base_adopted_revision_id TEXT,
    base_book_revision_id TEXT,
    source_json TEXT NOT NULL DEFAULT '{}',
    dependency_json TEXT NOT NULL DEFAULT '{}',
    freshness_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    UNIQUE (project_id, id)
);

CREATE TABLE IF NOT EXISTS story_blueprint_operations (
    project_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'applied',
    receipt_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (project_id, operation_id)
);

CREATE INDEX IF NOT EXISTS idx_blueprint_heads_scope
    ON story_blueprint_heads (project_id, scope_key, updated_at);

CREATE INDEX IF NOT EXISTS idx_blueprint_revisions_scope
    ON story_blueprint_revisions (project_id, scope_key, created_at, id);

CREATE INDEX IF NOT EXISTS idx_blueprint_drafts_scope
    ON story_blueprint_drafts (project_id, scope_key, updated_at, id);

CREATE INDEX IF NOT EXISTS idx_blueprint_operations_kind
    ON story_blueprint_operations (project_id, kind, updated_at);
"""


def initialize_blueprint_schema(connection: Any) -> None:
    """Create the four tables/indexes if they are not there yet. Never migrates data."""

    connection.executescript(BLUEPRINT_SCHEMA)
