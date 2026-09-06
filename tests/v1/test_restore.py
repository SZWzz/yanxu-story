"""V1 restore keeps the old history and creates a new restore commit."""

from pathlib import Path

from storyos.canon.commit_service import CommitRequest, commit_chapter
from storyos.diagnostics.service import run_chapter_review
from storyos.manuscript.service import create_chapter, save_chapter
from storyos.storage.db import open_project
from storyos.versions.service import restore_checkpoint


def test_restore_creates_new_head_and_preserves_target_history(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = create_chapter(session, title="第一章", pov="林昭")
    audit = run_chapter_review(session, chapter_revision_id=chapter["current_revision_id"], selected_proposal_ids=[])
    first = commit_chapter(session, CommitRequest(chapter["id"], chapter["current_revision_id"], audit["id"], (), session.refresh().workspace_revision, "first"))
    changed = save_chapter(session, chapter["id"], chapter["current_revision_id"], "草稿修改")

    restored = restore_checkpoint(session, first["id"], expected_workspace_revision=changed["workspace_revision"], idempotency_key="restore-1")

    assert restored["restored_from"] == first["id"]
    assert restored["id"] != first["id"]
    current = session.refresh()
    connection = current.connect()
    try:
        assert connection.execute("SELECT COUNT(*) FROM canon_commits").fetchone()[0] == 2
        assert connection.execute("SELECT head_commit_id FROM project_meta").fetchone()[0] == restored["id"]
        assert connection.execute("SELECT current_revision_id FROM chapters WHERE id = ?", (chapter["id"],)).fetchone()[0] == chapter["current_revision_id"]
        assert connection.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0] == 1
    finally:
        connection.close()
