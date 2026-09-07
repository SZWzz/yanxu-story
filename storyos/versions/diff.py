"""Bounded, read-only version diffs for the restore preview."""

from __future__ import annotations

import difflib
import json

from ..storage.db import ProjectSession


def _body(connection, revision_id: str | None) -> str:
    if not revision_id:
        return ""
    row = connection.execute("SELECT body FROM chapter_revisions WHERE id = ?", (revision_id,)).fetchone()
    return str(row[0]) if row else ""


def diff_version(session: ProjectSession, version_id: str, *, max_chars: int = 100_000) -> dict:
    """Compare a commit/checkpoint's chapter pointers with the current head."""

    max_chars = max(1_000, min(int(max_chars), 500_000))
    connection = session.connect()
    try:
        commit = connection.execute("SELECT commit_json FROM canon_commits WHERE id = ? AND project_id = ?", (version_id, session.project_id)).fetchone()
        checkpoint = connection.execute("SELECT state_json FROM checkpoints WHERE id = ? AND project_id = ?", (version_id, session.project_id)).fetchone()
        if commit is None and checkpoint is None:
            raise ValueError("version_not_found")
        target_map: dict[str, str] = {}
        if commit:
            payload = json.loads(commit[0]); snapshot = payload.get("state_snapshot")
            if isinstance(snapshot, dict):
                target_map = {str(item["id"]): str(item.get("current_revision_id") or "") for item in (snapshot.get("tables", {}).get("chapters") or [])}
            else:
                chapter_id = payload.get("chapter_id"); revision_id = payload.get("chapter_revision_id")
                if chapter_id and revision_id:
                    target_map[str(chapter_id)] = str(revision_id)
        else:
            state = json.loads(checkpoint[0]); snapshot = state.get("state")
            if isinstance(snapshot, dict):
                target_map = {str(item["id"]): str(item.get("current_revision_id") or "") for item in (snapshot.get("tables", {}).get("chapters") or [])}
            else:
                target_map = {str(key): str(value) for key, value in (state.get("chapters") or {}).items()}
        rows = connection.execute("""SELECT c.id, c.title, c.current_revision_id, r.body
          FROM chapters c JOIN chapter_revisions r ON r.id = c.current_revision_id
          WHERE c.project_id = ? ORDER BY c.display_order""", (session.project_id,)).fetchall()
        chapters: list[dict] = []
        for row in rows:
            current_revision = str(row[2]); target_revision = target_map.get(str(row[0]), current_revision)
            current_body = str(row[3]); target_body = _body(connection, target_revision)
            if current_revision == target_revision and current_body == target_body:
                continue
            diff = "\n".join(difflib.unified_diff(target_body.splitlines(), current_body.splitlines(), fromfile=f"{row[0]}@{target_revision}", tofile=f"{row[0]}@{current_revision}", lineterm=""))
            chapters.append({"chapter_id": row[0], "title": row[1], "target_revision_id": target_revision, "current_revision_id": current_revision, "changed": True, "unified_diff": diff[:max_chars]})
        state_changes: list[dict] = []
        if commit:
            target_snapshot = json.loads(commit[0]).get("state_snapshot")
        else:
            target_snapshot = json.loads(checkpoint[0]).get("state")
        if isinstance(target_snapshot, dict):
            table_names = ("chapters", "chapter_participants", "entities", "contract_revisions", "facts", "relations", "story_analysis_runs", "story_analysis_findings", "knowledge_assertions", "plot_threads", "proposals")
            for table in table_names:
                target_count = len(target_snapshot.get("tables", {}).get(table) or [])
                if table == "story_analysis_findings":
                    current_count = int(connection.execute("SELECT COUNT(*) FROM story_analysis_findings f JOIN story_analysis_runs a ON a.id = f.analysis_id WHERE a.project_id = ?", (session.project_id,)).fetchone()[0])
                else:
                    current_count = int(connection.execute(f"SELECT COUNT(*) FROM {table} WHERE project_id = ?", (session.project_id,)).fetchone()[0])
                if target_count != current_count:
                    state_changes.append({"kind": table, "current_count": current_count, "target_count": target_count})
        return {"version_id": version_id, "restore_scope": "full" if isinstance(target_snapshot, dict) else "chapter_only_legacy", "chapters": chapters, "state_changes": state_changes, "truncated": any(len(item["unified_diff"]) >= max_chars for item in chapters)}
    finally:
        connection.close()
