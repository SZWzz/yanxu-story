"""Chapter continuity settlement schema — append-only observation table, idempotent DDL.

Settlements are system observations (or author corrections to those observations)
derived from written chapter prose. They never mutate canon entities, facts,
threads, chapter prose, or adopted blueprints.
"""

from __future__ import annotations

from typing import Any

CONTINUITY_TABLES = ("story_chapter_settlements",)

CONTINUITY_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_chapter_settlements (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    chapter_id TEXT NOT NULL,
    chapter_revision_id TEXT NOT NULL DEFAULT '',
    based_on_content_hash TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT 'auto',
    status TEXT NOT NULL DEFAULT 'pending',
    payload_json TEXT NOT NULL DEFAULT '{}',
    error_code TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chapter_settlements_project_chapter
    ON story_chapter_settlements (project_id, chapter_id, created_at DESC, id DESC);
"""


def initialize_continuity_schema(connection: Any) -> None:
    """Create chapter settlement table and index if absent. Never migrates canon data."""

    connection.executescript(CONTINUITY_SCHEMA)
