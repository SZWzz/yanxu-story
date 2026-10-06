"""DDL for author material types and bindings (AM10).

StoryStateStore is the single initialization owner.  `story_material_types` carries the
author's own type catalog; `story_material_bindings` says which entry belongs to which
type (and, for now always, that it is author-only for the model).
"""

from __future__ import annotations

MATERIAL_TYPE_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_material_types (
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    normalized_label TEXT NOT NULL,
    label TEXT NOT NULL,
    base_kind TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    revision_id TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    icon TEXT,
    color_token TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, id),
    UNIQUE (project_id, normalized_label)
);
CREATE INDEX IF NOT EXISTS idx_story_material_types_project_order
    ON story_material_types(project_id, sort_order, id);

CREATE TABLE IF NOT EXISTS story_material_bindings (
    project_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    type_id TEXT NOT NULL,
    model_policy TEXT NOT NULL DEFAULT 'author_only',
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, entity_id),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_story_material_bindings_type
    ON story_material_bindings(project_id, type_id);
"""


MATERIAL_FIELD_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_material_fields (
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    type_key TEXT NOT NULL,
    owner_entity_id TEXT,
    label TEXT NOT NULL,
    value_type TEXT NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    active INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    revision_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, id),
    FOREIGN KEY(owner_entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_story_material_fields_type
    ON story_material_fields(project_id, type_key, sort_order, id);
CREATE INDEX IF NOT EXISTS idx_story_material_fields_owner
    ON story_material_fields(project_id, owner_entity_id);

CREATE TABLE IF NOT EXISTS story_material_options (
    project_id TEXT NOT NULL,
    field_id TEXT NOT NULL,
    id TEXT NOT NULL,
    label TEXT NOT NULL,
    normalized_label TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, field_id, id),
    -- 复合外键指向父表的 **主键**：SQLite 要求被引用列是唯一键，单列 field_id 不是。
    FOREIGN KEY(project_id, field_id) REFERENCES story_material_fields(project_id, id)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS story_material_field_bindings (
    project_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    field_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, entity_id, field_id),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE,
    FOREIGN KEY(project_id, field_id) REFERENCES story_material_fields(project_id, id)
        ON DELETE CASCADE
);

-- 值通过**复合外键**指向绑定：没有绑定就没有值，值也不会在绑定被移除后变成悬空行。
CREATE TABLE IF NOT EXISTS story_material_values (
    project_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    field_id TEXT NOT NULL,
    value_json TEXT NOT NULL,
    target_entity_id TEXT,
    reference_status TEXT NOT NULL DEFAULT 'active',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, entity_id, field_id),
    FOREIGN KEY(project_id, entity_id, field_id)
        REFERENCES story_material_field_bindings(project_id, entity_id, field_id) ON DELETE CASCADE
);
"""


MATERIAL_TEMPLATE_SCHEMA = """CREATE TABLE IF NOT EXISTS story_material_templates (
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    label TEXT NOT NULL,
    type_key TEXT NOT NULL,
    field_ids_json TEXT NOT NULL DEFAULT '[]',
    active INTEGER NOT NULL DEFAULT 1,
    revision_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, id)
);
CREATE INDEX IF NOT EXISTS idx_story_material_templates_type
    ON story_material_templates(project_id, type_key, id);
"""


MATERIAL_OPERATION_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_material_operations (
    project_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    result_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, operation_id)
);
CREATE INDEX IF NOT EXISTS idx_story_material_operations_kind
    ON story_material_operations(project_id, kind, created_at);
"""
