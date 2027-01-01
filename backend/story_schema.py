"""SQLite schema for story workflow extension tables.

StoryStateStore is the single initialization owner. Domain services consume
these tables but never create or migrate them during construction or reads.
"""

from __future__ import annotations

from typing import Any

from .story_blueprint_schema import initialize_blueprint_schema
from .story_character_profile_migration import upgrade_character_voice_fields
from .story_continuity_schema import initialize_continuity_schema
from .story_creation_guidance import initialize_creation_guide_schema
from .story_material_preferences_schema import MATERIAL_PREFERENCES_SCHEMA
from .story_plot_schema import PLOT_SCHEMA
from .story_material_schema import (
    MATERIAL_FIELD_SCHEMA,
    MATERIAL_OPERATION_SCHEMA,
    MATERIAL_TEMPLATE_SCHEMA,
    MATERIAL_TYPE_SCHEMA,
)


NARRATIVE_SCHEMA = """\
CREATE TABLE IF NOT EXISTS card_sets (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    chapter_id TEXT NOT NULL,
    chapter_revision_id TEXT NOT NULL,
    contract_revision_id TEXT NOT NULL,
    story_commit_id TEXT,
    context_fingerprint TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL,
    idempotency_key TEXT,
    context_manifest_json TEXT NOT NULL DEFAULT '{}',
    seed INTEGER NOT NULL,
    count INTEGER NOT NULL,
    status TEXT NOT NULL,
    selected_card_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS story_cards (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    card_set_id TEXT NOT NULL,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    premise TEXT NOT NULL,
    instruction TEXT NOT NULL,
    beats_json TEXT NOT NULL DEFAULT '[]',
    entity_impacts_json TEXT NOT NULL DEFAULT '[]',
    thread_impacts_json TEXT NOT NULL DEFAULT '[]',
    continuity_risks_json TEXT NOT NULL DEFAULT '[]',
    position INTEGER NOT NULL,
    locked INTEGER NOT NULL DEFAULT 0,
    author_notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS narrative_runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    chapter_id TEXT NOT NULL,
    card_set_id TEXT,
    selected_card_id TEXT,
    kind TEXT NOT NULL,
    job_id TEXT,
    idempotency_key TEXT NOT NULL,
    input_json TEXT NOT NULL,
    context_manifest_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT,
    error_json TEXT,
    input_fingerprint TEXT NOT NULL,
    context_fingerprint TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS draft_candidates (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    chapter_id TEXT NOT NULL,
    narrative_run_id TEXT NOT NULL,
    base_revision_id TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    risks_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL,
    applied_revision_id TEXT,
    author_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS delivery_artifacts (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    source_story_commit_id TEXT,
    chapter_order_json TEXT NOT NULL,
    included_chapter_ids_json TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    format TEXT NOT NULL,
    preflight_json TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    status TEXT NOT NULL,
    artifact_path TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS setting_candidates (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    narrative_run_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    risks_json TEXT NOT NULL DEFAULT '[]',
    context_fingerprint TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL,
    status TEXT NOT NULL,
    applied_entity_id TEXT,
    applied_relationship_id TEXT,
    applied_fact_id TEXT,
    applied_thread_id TEXT,
    author_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_card_sets_project_chapter
    ON card_sets(project_id, chapter_id, created_at);
CREATE INDEX IF NOT EXISTS idx_story_cards_project_set_position
    ON story_cards(project_id, card_set_id, position, created_at);
CREATE INDEX IF NOT EXISTS idx_narrative_runs_project_chapter
    ON narrative_runs(project_id, chapter_id, created_at);
CREATE INDEX IF NOT EXISTS idx_draft_candidates_project_chapter
    ON draft_candidates(project_id, chapter_id, status, created_at);
CREATE INDEX IF NOT EXISTS idx_delivery_artifacts_project_created
    ON delivery_artifacts(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_setting_candidates_project_run
    ON setting_candidates(project_id, narrative_run_id, created_at);
"""


REVIEW_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_audits (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    chapter_id TEXT NOT NULL,
    chapter_revision_id TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    status TEXT NOT NULL,
    report_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS story_findings (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    audit_id TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    source_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS story_waivers (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    finding_id TEXT NOT NULL,
    audit_id TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'chapter',
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS story_proposal_meta (
    proposal_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    task TEXT NOT NULL DEFAULT 'canon-proposal',
    input_fingerprint TEXT NOT NULL DEFAULT '',
    chapter_revision_id TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS story_review_idempotency (
    project_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    commit_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(project_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_story_findings_audit_status
    ON story_findings(project_id, audit_id, status, severity);
CREATE INDEX IF NOT EXISTS idx_story_waivers_finding
    ON story_waivers(project_id, finding_id, input_fingerprint);
"""


JOBS_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_jobs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    task TEXT NOT NULL,
    status TEXT NOT NULL,
    input_json TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL DEFAULT '',
    chapter_id TEXT,
    chapter_revision_id TEXT,
    story_commit_id TEXT,
    attempt INTEGER NOT NULL DEFAULT 1,
    worker_id TEXT,
    lease_token TEXT,
    lease_expires_at TEXT,
    result_json TEXT,
    error_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS story_job_events (
    job_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    project_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    PRIMARY KEY(job_id, seq)
);
CREATE TABLE IF NOT EXISTS story_job_idempotency (
    project_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    job_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(project_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_story_jobs_project_status
    ON story_jobs(project_id, status, created_at, id);
CREATE INDEX IF NOT EXISTS idx_story_job_events_project_job
    ON story_job_events(project_id, job_id, seq);
"""


RELATION_TYPE_SCHEMA = """\
CREATE TABLE IF NOT EXISTS project_relation_types (
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    label TEXT NOT NULL,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    direction TEXT NOT NULL CHECK(direction IN ('directed', 'symmetric')),
    source_kinds_json TEXT NOT NULL DEFAULT '[]',
    target_kinds_json TEXT NOT NULL DEFAULT '[]',
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1)),
    revision_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, id),
    UNIQUE(project_id, label)
);
CREATE INDEX IF NOT EXISTS idx_project_relation_types_project_label
    ON project_relation_types(project_id, label COLLATE NOCASE, id);
"""


WORLD_RULE_OWNER_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_world_rule_owners (
    project_id TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    owner_world_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, rule_id)
);
CREATE INDEX IF NOT EXISTS idx_story_world_rule_owners_project_world
    ON story_world_rule_owners(project_id, owner_world_id, rule_id);
"""


CHARACTER_PROFILE_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_entity_profiles (
    project_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    gender TEXT,
    appearance TEXT,
    personality TEXT,
    preferences TEXT,
    goals TEXT,
    background TEXT,
    speech_traits TEXT,
    catchphrases TEXT,
    taboo_phrases TEXT,
    dialogue_example TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, entity_id),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_story_entity_profiles_project_entity
    ON story_entity_profiles(project_id, entity_id);
"""


WORLD_RULE_PROFILE_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_world_rule_profiles (
    project_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    scope TEXT,
    conditions TEXT,
    effect TEXT,
    limits_exceptions TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, entity_id),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_story_world_rule_profiles_project_entity
    ON story_world_rule_profiles(project_id, entity_id);
"""


WORLD_PROFILE_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_world_profiles (
    project_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    era_context TEXT,
    geography TEXT,
    society TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, entity_id),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_story_world_profiles_project_entity
    ON story_world_profiles(project_id, entity_id);
"""


ORGANIZATION_PROFILE_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_organization_profiles (
    project_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    purpose TEXT,
    structure TEXT,
    operations TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, entity_id),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_story_organization_profiles_project_entity
    ON story_organization_profiles(project_id, entity_id);
"""


FACTION_PROFILE_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_faction_profiles (
    project_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    stance TEXT,
    goals TEXT,
    influence TEXT,
    methods TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, entity_id),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_story_faction_profiles_project_entity
    ON story_faction_profiles(project_id, entity_id);
"""


PLACE_PROFILE_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_place_profiles (
    project_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    place_type TEXT,
    environment TEXT,
    notable_features TEXT,
    access_limits TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, entity_id),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_story_place_profiles_project_entity
    ON story_place_profiles(project_id, entity_id);
"""


TERM_PROFILE_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_term_profiles (
    project_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    domain TEXT,
    usage_note TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, entity_id),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_story_term_profiles_project_entity
    ON story_term_profiles(project_id, entity_id);
"""


OBJECT_PROFILE_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_object_profiles (
    project_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    category TEXT,
    appearance_material TEXT,
    function TEXT,
    limits_cost TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, entity_id),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_story_object_profiles_project_entity
    ON story_object_profiles(project_id, entity_id);
"""


# 规则条目的**可恢复删除**（tombstone）：反向同步清场先把记录与它会消失的关联行整行快照到这里，
# 再移走活表里的行；粘回时按原 ID 写回。设计见
# `docs/superpowers/specs/2026-10-03-recoverable-entry-deletion-design.md`。
# 注意：本表**没有**指向 entities 等表的外键 —— 它要活到那些行已经不在之后。
ENTRY_TOMBSTONE_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_entry_tombstones (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    record_type TEXT NOT NULL,
    module TEXT NOT NULL,
    record_id TEXT NOT NULL,
    marker_key TEXT NOT NULL DEFAULT '',
    source_key TEXT NOT NULL DEFAULT '',
    natural_key TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL,
    operation_id TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT 'rule-document-removal',
    tombstoned_at TEXT NOT NULL,
    UNIQUE (project_id, record_type, record_id)
);
CREATE INDEX IF NOT EXISTS idx_story_entry_tombstones_project_type
    ON story_entry_tombstones(project_id, record_type);
CREATE INDEX IF NOT EXISTS idx_story_entry_tombstones_natural
    ON story_entry_tombstones(project_id, module, natural_key);
"""

BRANCH_SANDBOX_SCHEMA = """\
CREATE TABLE IF NOT EXISTS story_branch_sandboxes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    chapter_id TEXT NOT NULL,
    read_only INTEGER NOT NULL DEFAULT 1,
    prompt_hint TEXT NOT NULL DEFAULT '',
    context_manifest_json TEXT NOT NULL,
    branches_json TEXT NOT NULL,
    adopted_branch_id TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_story_branch_sandboxes_project_chapter
    ON story_branch_sandboxes(project_id, chapter_id, created_at DESC);
"""

NOTIFICATION_SCHEMA = """\
CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    tone TEXT NOT NULL DEFAULT 'info',
    target_json TEXT NOT NULL DEFAULT '{}',
    dedupe_key TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    read_at TEXT,
    dismissed_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_notifications_project_dedupe
    ON notifications(project_id, dedupe_key) WHERE dedupe_key <> '';
CREATE INDEX IF NOT EXISTS idx_notifications_project_created
    ON notifications(project_id, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_project_unread
    ON notifications(project_id, read_at, dismissed_at);
"""


def _add_column_if_missing(connection: Any, table: str, column: str, definition: str) -> None:
    columns = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')}
    if column not in columns:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def initialize_extension_schema(connection: Any) -> dict[str, int]:
    """Create and upgrade all review, job, narrative, and story catalog tables idempotently."""
    connection.executescript(REVIEW_SCHEMA)
    connection.executescript(JOBS_SCHEMA)
    connection.executescript(NARRATIVE_SCHEMA)
    connection.executescript(RELATION_TYPE_SCHEMA)
    connection.executescript(WORLD_RULE_OWNER_SCHEMA)
    connection.executescript(CHARACTER_PROFILE_SCHEMA)
    connection.executescript(WORLD_RULE_PROFILE_SCHEMA)
    connection.executescript(WORLD_PROFILE_SCHEMA)
    connection.executescript(ORGANIZATION_PROFILE_SCHEMA)
    connection.executescript(FACTION_PROFILE_SCHEMA)
    connection.executescript(PLACE_PROFILE_SCHEMA)
    connection.executescript(TERM_PROFILE_SCHEMA)
    connection.executescript(OBJECT_PROFILE_SCHEMA)
    connection.executescript(ENTRY_TOMBSTONE_SCHEMA)
    connection.executescript(BRANCH_SANDBOX_SCHEMA)
    connection.executescript(PLOT_SCHEMA)
    connection.executescript(NOTIFICATION_SCHEMA)
    # AM04：重点/标签/列表字段偏好。三张表都由本初始 owner 建立，服务构造与读取都不建表。
    connection.executescript(MATERIAL_PREFERENCES_SCHEMA)
    # AM10：作者类型目录与条目绑定。
    connection.executescript(MATERIAL_TYPE_SCHEMA)
    # AM11：扩展字段定义、选项、条目绑定与值。
    connection.executescript(MATERIAL_FIELD_SCHEMA)
    # AM18：作者模板（只引用字段定义，不复制值）。
    connection.executescript(MATERIAL_TEMPLATE_SCHEMA)
    # AM20：有副作用的资料操作回执（持久幂等账本）。
    connection.executescript(MATERIAL_OPERATION_SCHEMA)
    # 蓝图四表与本文件其余 DDL 同属一个初始化 owner：服务构造与读取都不建表。
    initialize_blueprint_schema(connection)
    profiles_added = upgrade_character_voice_fields(connection)
    initialize_continuity_schema(connection)
    initialize_creation_guide_schema(connection)
    _add_column_if_missing(
        connection, "project_relation_types", "active", "INTEGER NOT NULL DEFAULT 1"
    )

    # HA05 第 3 层：长任务的业务游标（job.attempt + 状态）要与「哪一跑要求做的」对上。
    # 这两列只记出处，不参与 job 的 payload 指纹 —— 同一件工作从两个回合请求仍然是同一个 job
    # （幂等键管这件事），出处记第一次的那一跑。
    _add_column_if_missing(
        connection, "story_jobs", "agent_turn_id", "TEXT NOT NULL DEFAULT ''"
    )
    _add_column_if_missing(
        connection, "story_jobs", "agent_attempt_id", "TEXT NOT NULL DEFAULT ''"
    )

    _add_column_if_missing(
        connection, "draft_candidates", "author_message", "TEXT NOT NULL DEFAULT ''"
    )
    _add_column_if_missing(connection, "setting_candidates", "applied_thread_id", "TEXT")
    _add_column_if_missing(connection, "card_sets", "idempotency_key", "TEXT")
    _add_column_if_missing(
        connection,
        "card_sets",
        "context_manifest_json",
        "TEXT NOT NULL DEFAULT '{}'",
    )
    connection.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_card_sets_project_idempotency
        ON card_sets(project_id, idempotency_key)
        WHERE idempotency_key IS NOT NULL AND idempotency_key <> ''
        """
    )
    return profiles_added
