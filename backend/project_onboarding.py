"""Project lifetime identity and conservative, read-only first-use facts."""

from __future__ import annotations

import uuid
from typing import Any

from .project_context import context_for_runtime, story_store_for_runtime
from .story_state_base import StoryStateError


def install_usage_trigger(connection: Any, table: str) -> None:
    # Only trusted schema owner names reach here. Content removal never reverses usage.
    connection.execute(
        f'CREATE TRIGGER IF NOT EXISTS onboarding_used_{table} AFTER INSERT ON "{table}" '
        'BEGIN UPDATE projects SET onboarding_fresh = 0 WHERE id = NEW.project_id; END'
    )


def initialize_onboarding(connection: Any) -> None:
    columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)")}
    for name, definition in (
        ("onboarding_instance", "TEXT NOT NULL DEFAULT ''"),
        ("onboarding_fresh", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if name not in columns:
            connection.execute(f"ALTER TABLE projects ADD COLUMN {name} {definition}")
    connection.execute(
        "UPDATE projects SET onboarding_instance = lower(hex(randomblob(16))) WHERE onboarding_instance = ''"
    )
    connection.execute(
        "INSERT INTO schema_meta (key, value) VALUES ('onboarding_workspace', ?) ON CONFLICT(key) DO NOTHING",
        (uuid.uuid4().hex,),
    )
    connection.execute(
        "INSERT INTO schema_meta (key, value) VALUES ('onboarding_initial_project', ?) ON CONFLICT(key) DO NOTHING",
        (uuid.uuid4().hex,),
    )
    for table in ("chapters", "entities", "facts", "threads", "relationships", "proposals", "story_commits"):
        install_usage_trigger(connection, table)


def mark_used(store: Any) -> None:
    with store._connect() as connection:
        connection.execute("UPDATE projects SET onboarding_fresh = 0 WHERE id = ?", (store.project_id,))


def new_project_instance(connection: Any, project_id: str, default_id: str) -> str:
    if project_id == default_id:
        return str(connection.execute("SELECT value FROM schema_meta WHERE key = 'onboarding_initial_project'").fetchone()[0])
    return uuid.uuid4().hex


def project_readiness(runtime: Any, project_id: str) -> dict[str, Any]:
    context = context_for_runtime(runtime, project_id)
    store = story_store_for_runtime(runtime)
    with store._connect() as connection:
        row = connection.execute("SELECT * FROM projects WHERE id = ?", (context.project_id,)).fetchone()
        workspace = connection.execute("SELECT value FROM schema_meta WHERE key = 'onboarding_workspace'").fetchone()[0]
        if row is None:
            if context.project_id != store.default_project_id:
                raise StoryStateError(f"project not found: {context.project_id}")
            # A fresh browser is not evidence of a fresh workspace. Be conservative
            # about unregistered files too, without walking the entire manuscript tree.
            known = connection.execute("SELECT 1 FROM projects LIMIT 1").fetchone() is not None
            root = context.vault_root
            external = any(not p.name.startswith(".") and (p.is_symlink() or p.is_file() or (p.is_dir() and p.name not in {"plugins", "static"} and any(p.iterdir()))) for p in root.iterdir())
            instance = new_project_instance(connection, context.project_id, store.default_project_id)
            return {"project_id": context.project_id, "scope": f"{workspace}:{instance}", "exists": False, "is_implicit": True, "name": "", "eligible": not known and not external, "saved_chapter_path": None}
        chapter = connection.execute(
            "SELECT c.note_path, c.id FROM chapters c JOIN chapter_revisions r ON r.id = c.current_revision_id "
            "AND r.project_id = c.project_id AND r.chapter_id = c.id WHERE c.project_id = ? AND c.status = 'completed' "
            "AND r.content_length > 0 ORDER BY c.updated_at DESC LIMIT 1", (context.project_id,),
        ).fetchone()
        return {"project_id": context.project_id, "scope": f"{workspace}:{row['onboarding_instance']}", "exists": True, "is_implicit": bool(row["is_implicit"]), "name": row["name"], "eligible": bool(row["onboarding_fresh"]), "saved_chapter_path": chapter[0] if chapter else None, "saved_chapter_id": chapter[1] if chapter else None}
