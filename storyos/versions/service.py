"""Non-destructive checkpoint restore for V1."""

from __future__ import annotations

import hashlib
import json
import uuid

from ..storage.db import ProjectSession, json_dumps
from .state import capture_state, restore_state


def restore_checkpoint(
    session: ProjectSession,
    checkpoint_id: str,
    *,
    expected_workspace_revision: int,
    idempotency_key: str,
    fail_after_state_restore: bool = False,
) -> dict:
    """Create a new restore commit while retaining the target commit.

    Formal commits carry a complete story-state snapshot. Older body-only
    commits continue to use the legacy chapter-pointer behavior and are marked
    as such rather than pretending to support a full rollback.
    """

    # The optimistic workspace revision guards the first execution but is not
    # part of the logical restore request. A replay after the restore has
    # advanced the workspace must still return the same commit.
    payload_hash = hashlib.sha256(json_dumps({"checkpoint_id": checkpoint_id}).encode()).hexdigest()
    with session.transaction() as connection:
        old = connection.execute(
            "SELECT commit_json FROM canon_commits WHERE id = ? AND project_id = ?",
            (checkpoint_id, session.project_id),
        ).fetchone()
        if old is None:
            raise ValueError(f"checkpoint not found: {checkpoint_id}")
        meta = connection.execute("SELECT workspace_revision, head_commit_id FROM project_meta WHERE project_id = ?", (session.project_id,)).fetchone()
        if int(meta[0]) != expected_workspace_revision:
            raise ValueError("revision_conflict: workspace changed")
        existing = connection.execute("SELECT result_id, payload_sha256 FROM idempotency_records WHERE project_id = ? AND idempotency_key = ?", (session.project_id, idempotency_key)).fetchone()
        if existing:
            if existing[1] != payload_hash:
                raise ValueError("revision_conflict: idempotency key reused")
            restored = connection.execute("SELECT commit_json FROM canon_commits WHERE id = ?", (existing[0],)).fetchone()
            return json.loads(restored[0])
        target_payload = json.loads(old[0])
        current_snapshot = capture_state(connection, session)
        checkpoint_id = f"checkpoint-{uuid.uuid4()}"
        connection.execute(
            "INSERT INTO checkpoints (id, project_id, restored_from, state_json) VALUES (?, ?, ?, ?)",
            (checkpoint_id, session.project_id, target_payload.get("id"), json_dumps({"schema": "story-state-v1", "kind": "pre_restore", "workspace_revision": meta[0], "state": current_snapshot})),
        )
        new_id = f"commit-{uuid.uuid4()}"
        target_snapshot = target_payload.get("state_snapshot")
        if target_snapshot is not None:
            target_snapshot = json.loads(json_dumps(target_snapshot))
            target_snapshot["tables"]["project_meta"][0]["head_commit_id"] = new_id
            restore_state(connection, session, target_snapshot)
            scope = "full"
        else:
            target_chapter_id = target_payload.get("chapter_id")
            target_revision_id = target_payload.get("chapter_revision_id")
            if target_chapter_id and target_revision_id:
                connection.execute(
                    "UPDATE chapters SET current_revision_id = ? WHERE id = ? AND project_id = ?",
                    (target_revision_id, target_chapter_id, session.project_id),
                )
            scope = "chapter_only_legacy"
        if fail_after_state_restore:
            raise RuntimeError("injected restore failure")
        restored_snapshot = capture_state(connection, session)
        restored_snapshot["tables"]["project_meta"][0]["head_commit_id"] = new_id
        payload = {"id": new_id, "restored_from": target_payload.get("id"), "draft_checkpoint_id": checkpoint_id, "target_commit_id": target_payload.get("id"), "parent_commit_id": meta[1], "restore_scope": scope, "state_snapshot": restored_snapshot}
        connection.execute("INSERT INTO canon_commits (id, project_id, parent_commit_id, commit_json) VALUES (?, ?, ?, ?)", (new_id, session.project_id, meta[1], json_dumps(payload)))
        connection.execute("UPDATE project_meta SET head_commit_id = ? WHERE project_id = ?", (new_id, session.project_id))
        session.bump_revision(connection)
        connection.execute("INSERT INTO idempotency_records (project_id, idempotency_key, payload_sha256, result_id) VALUES (?, ?, ?, ?)", (session.project_id, idempotency_key, payload_hash, new_id))
        return payload
