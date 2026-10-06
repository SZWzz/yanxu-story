"""DDL for author-material preferences (AM04).

StoryStateStore is the single initialization owner: services never create tables.
The three tables carry the author's *view* state (highlights, tags, which fields
the list shows) — never canon, and never a second copy of a relationship.
"""

from __future__ import annotations

MATERIAL_PREFERENCES_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_material_preferences (
    project_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    highlight_order INTEGER,
    display_fields_json TEXT NOT NULL DEFAULT '[]',
    revision_id TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, entity_id),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_story_material_preferences_project
    ON story_material_preferences(project_id, highlight_order);

CREATE TABLE IF NOT EXISTS story_material_preference_order (
    project_id TEXT PRIMARY KEY,
    revision_id TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS story_material_tags (
    project_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    normalized_label TEXT NOT NULL,
    label TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, entity_id, normalized_label),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_story_material_tags_project_entity
    ON story_material_tags(project_id, entity_id);
"""
