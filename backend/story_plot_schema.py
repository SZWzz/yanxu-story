"""Project-scoped chapter planning tables. Only the story initializer installs these."""

# Children first for project deletion and backup coverage.
PLOT_TABLES = (
    "story_plot_audits",
    "story_plot_batch_operations",
    "story_plot_batches",
    "story_plot_operations",
    "story_plot_confirmations",
    "story_plot_changes",
    "story_plot_revisions",
    "story_plot_workflows",
    "story_plot_graphs",
)

PLOT_SCHEMA = """
CREATE TABLE IF NOT EXISTS story_plot_graphs (
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    chapter_id TEXT NOT NULL,
    title TEXT NOT NULL,
    revision INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, id)
);
CREATE INDEX IF NOT EXISTS plot_by_chapter
    ON story_plot_graphs(project_id, chapter_id, updated_at DESC, id);
CREATE TABLE IF NOT EXISTS story_plot_revisions (
    project_id TEXT NOT NULL,
    graph_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    content_json TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    source_json TEXT NOT NULL,
    changes_json TEXT NOT NULL,
    modified_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(project_id, graph_id, revision),
    FOREIGN KEY(project_id, graph_id) REFERENCES story_plot_graphs(project_id, id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS story_plot_workflows (
    project_id TEXT NOT NULL,
    graph_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    origin_turn_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    confirmation_id TEXT,
    turn_id TEXT NOT NULL DEFAULT '',
    artifact_id TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(project_id, graph_id),
    FOREIGN KEY(project_id, graph_id) REFERENCES story_plot_graphs(project_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS plot_by_session
    ON story_plot_workflows(project_id, session_id, status);
CREATE INDEX IF NOT EXISTS plot_pending
    ON story_plot_workflows(project_id, status, graph_id);
CREATE TABLE IF NOT EXISTS story_plot_audits (
    project_id TEXT NOT NULL,
    graph_id TEXT NOT NULL,
    id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    parent_turn_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    trigger TEXT NOT NULL,
    mode TEXT NOT NULL,
    round INTEGER NOT NULL,
    scope_json TEXT NOT NULL,
    roles_json TEXT NOT NULL,
    status TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0,
    issues_json TEXT NOT NULL DEFAULT '[]',
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id,id),
    UNIQUE (project_id,operation_id),
    FOREIGN KEY (project_id,graph_id) REFERENCES story_plot_graphs(project_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS plot_audit_revision ON story_plot_audits(project_id,graph_id,revision);
CREATE UNIQUE INDEX IF NOT EXISTS plot_audit_active ON story_plot_audits(project_id,graph_id)
    WHERE status IN ('queued','running');
CREATE TABLE IF NOT EXISTS story_plot_changes (
    project_id TEXT NOT NULL,
    graph_id TEXT NOT NULL,
    id TEXT NOT NULL,
    base_revision INTEGER NOT NULL,
    scope_json TEXT NOT NULL DEFAULT '[]',
    content_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(project_id, graph_id, id),
    FOREIGN KEY(project_id, graph_id) REFERENCES story_plot_graphs(project_id, id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX IF NOT EXISTS plot_open_proposal
    ON story_plot_changes(project_id, graph_id) WHERE status='pending';
CREATE TABLE IF NOT EXISTS story_plot_confirmations (
    project_id TEXT NOT NULL,
    graph_id TEXT NOT NULL,
    id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    route_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    binding_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(project_id, id),
    FOREIGN KEY(project_id, graph_id) REFERENCES story_plot_graphs(project_id, id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS story_plot_operations (
    project_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    graph_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    args_hash TEXT NOT NULL,
    revision INTEGER NOT NULL,
    confirmation_id TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY(project_id, operation_id),
    FOREIGN KEY(project_id, graph_id) REFERENCES story_plot_graphs(project_id, id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS story_plot_batches (
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    revision INTEGER NOT NULL,
    chapters_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id,id)
);
CREATE UNIQUE INDEX IF NOT EXISTS plot_session_queue
    ON story_plot_batches(project_id,session_id) WHERE status IN ('active','paused');
CREATE TABLE IF NOT EXISTS story_plot_batch_operations (
    project_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    args_hash TEXT NOT NULL,
    PRIMARY KEY(project_id, operation_id),
    FOREIGN KEY(project_id,batch_id) REFERENCES story_plot_batches(project_id,id) ON DELETE CASCADE
);
"""
