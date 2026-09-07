"""Serializable project-state snapshots used by formal commits and restore."""

from __future__ import annotations

from typing import Any

from ..storage.db import ProjectSession


STATE_SCHEMA = "story-state-v1"

# Author-visible/rebuildable state. Jobs, model calls, artifacts, idempotency
# records, history, and derived embedding rows deliberately stay outside a
# story snapshot.
STATE_TABLES = (
    "project_meta", "chapters", "chapter_participants", "chapter_revisions", "contract_revisions",
    "entities", "facts", "relations", "story_analysis_runs", "story_analysis_findings", "knowledge_assertions", "plot_threads",
    "proposals", "candidate_batches", "candidates", "card_sets", "story_cards",
    "story_memories", "generation_sessions", "direction_options",
    "direction_decisions", "draft_runs", "audit_reports", "findings", "waivers",
)
DERIVED_TABLES = ("memory_chunks", "embedding_indexes")


def capture_state(connection, session: ProjectSession) -> dict[str, Any]:
    tables: dict[str, list[dict[str, Any]]] = {}
    for table in STATE_TABLES:
        if table == "project_meta":
            rows = connection.execute("SELECT * FROM project_meta").fetchall()
        elif table == "findings":
            rows = connection.execute(
                "SELECT f.* FROM findings f JOIN audit_reports a ON a.id = f.audit_id WHERE a.project_id = ? ORDER BY f.rowid",
                (session.project_id,),
            ).fetchall()
        elif table == "candidates":
            rows = connection.execute(
                "SELECT c.* FROM candidates c JOIN candidate_batches b ON b.id = c.batch_id WHERE b.project_id = ? ORDER BY c.rowid",
                (session.project_id,),
            ).fetchall()
        elif table == "story_analysis_findings":
            rows = connection.execute(
                "SELECT f.* FROM story_analysis_findings f JOIN story_analysis_runs a ON a.id = f.analysis_id WHERE a.project_id = ? ORDER BY f.rowid",
                (session.project_id,),
            ).fetchall()
        else:
            rows = connection.execute(f"SELECT * FROM {table} WHERE project_id = ? ORDER BY rowid", (session.project_id,)).fetchall()
        tables[table] = [dict(row) for row in rows]
    return {
        "schema": STATE_SCHEMA,
        "project_id": session.project_id,
        "tables": tables,
        "derived": {table: "reset_on_restore" for table in DERIVED_TABLES},
    }


def _delete_current_state(connection, session: ProjectSession) -> None:
    for table in (
        "findings", "story_analysis_findings", "story_analysis_runs", "direction_decisions", "direction_options", "draft_runs",
        "audit_reports", "waivers", "story_cards", "card_sets", "candidates",
        "candidate_batches", "generation_sessions", "memory_chunks",
        "embedding_indexes", "proposals", "knowledge_assertions", "relations",
        "facts", "chapter_participants", "plot_threads", "story_memories", "contract_revisions",
        "chapter_revisions", "chapters", "entities",
    ):
        if table == "findings":
            connection.execute("DELETE FROM findings WHERE audit_id IN (SELECT id FROM audit_reports WHERE project_id = ?)", (session.project_id,))
        elif table == "story_analysis_findings":
            connection.execute("DELETE FROM story_analysis_findings WHERE analysis_id IN (SELECT id FROM story_analysis_runs WHERE project_id = ?)", (session.project_id,))
        elif table == "story_analysis_runs":
            connection.execute("DELETE FROM story_analysis_runs WHERE project_id = ?", (session.project_id,))
        elif table == "candidates":
            connection.execute("DELETE FROM candidates WHERE batch_id IN (SELECT id FROM candidate_batches WHERE project_id = ?)", (session.project_id,))
        else:
            connection.execute(f"DELETE FROM {table} WHERE project_id = ?", (session.project_id,))


def restore_state(connection, session: ProjectSession, snapshot: dict[str, Any]) -> None:
    if snapshot.get("schema") != STATE_SCHEMA or snapshot.get("project_id") != session.project_id:
        raise ValueError("state_snapshot_incompatible")
    tables = snapshot.get("tables")
    if not isinstance(tables, dict):
        raise ValueError("state_snapshot_malformed")
    _delete_current_state(connection, session)
    project_rows = tables.get("project_meta") or []
    if len(project_rows) != 1:
        raise ValueError("state_snapshot_malformed")
    project = project_rows[0]
    connection.execute(
        "UPDATE project_meta SET title = ?, setup_json = ?, rag_settings_json = ?, head_commit_id = ? WHERE project_id = ?",
        (project.get("title", ""), project.get("setup_json", "{}"), project.get("rag_settings_json", "{}"), project.get("head_commit_id"), session.project_id),
    )
    insert_order = (
        "chapters", "chapter_participants", "chapter_revisions", "contract_revisions", "entities", "facts",
        "relations", "story_analysis_runs", "story_analysis_findings", "knowledge_assertions", "plot_threads", "proposals",
        "candidate_batches", "candidates", "card_sets", "story_cards", "story_memories",
        "generation_sessions", "direction_options", "direction_decisions", "draft_runs",
        "audit_reports", "findings", "waivers",
    )
    for table in insert_order:
        rows = tables.get(table) or []
        if not rows:
            continue
        columns = [row[1] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()]
        placeholders = ", ".join("?" for _ in columns)
        for item in rows:
            if table not in {"findings", "candidates", "story_analysis_findings"} and item.get("project_id") != session.project_id:
                raise ValueError("state_snapshot_project_mismatch")
            connection.execute(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
                tuple(item.get(column) for column in columns),
            )
