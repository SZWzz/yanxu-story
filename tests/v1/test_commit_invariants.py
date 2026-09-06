"""V1 commit invariants: a report and its selected proposals are version-bound."""

from pathlib import Path

import pytest

from storyos.canon.commit_service import (
    AuditStaleError,
    CommitRequest,
    commit_chapter,
)
from storyos.diagnostics.service import run_chapter_review
from storyos.manuscript.service import create_chapter, save_chapter
from storyos.storage.db import open_project


def _project(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = create_chapter(session, title="雨夜", pov="林昭")
    return session.refresh(), chapter


def test_old_audit_cannot_commit_new_revision(tmp_path: Path):
    session, chapter = _project(tmp_path)
    audit = run_chapter_review(session, chapter_revision_id=chapter["current_revision_id"], selected_proposal_ids=[])
    changed = save_chapter(session, chapter["id"], chapter["current_revision_id"], "新稿")

    request = CommitRequest(
        chapter_id=chapter["id"],
        chapter_revision_id=changed["id"],
        audit_id=audit["id"],
        selected_proposal_ids=(),
        expected_workspace_revision=changed["workspace_revision"],
        idempotency_key="commit-old-audit",
    )
    with pytest.raises(AuditStaleError):
        commit_chapter(session, request)


def test_only_selected_proposal_becomes_canon(tmp_path: Path):
    session, chapter = _project(tmp_path)
    with session.transaction() as connection:
        connection.execute(
            "INSERT INTO proposals (id, project_id, proposal_type, payload_json) VALUES (?, ?, ?, ?)",
            ("proposal-1", session.project_id, "fact", '{"subject":"顾宁","predicate":"伤势","object":"左臂"}'),
        )
        connection.execute(
            "INSERT INTO proposals (id, project_id, proposal_type, payload_json) VALUES (?, ?, ?, ?)",
            ("proposal-2", session.project_id, "fact", '{"subject":"顾宁","predicate":"身份","object":"皇族"}'),
        )
    audit = run_chapter_review(session, chapter_revision_id=chapter["current_revision_id"], selected_proposal_ids=["proposal-1"])
    request = CommitRequest(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        audit_id=audit["id"],
        selected_proposal_ids=("proposal-1",),
        expected_workspace_revision=session.refresh().workspace_revision,
        idempotency_key="commit-selected-only",
    )

    result = commit_chapter(session, request)

    assert result["id"]
    connection = session.connect()
    try:
        assert connection.execute("SELECT status FROM proposals WHERE id = 'proposal-1'").fetchone()[0] == "accepted"
        assert connection.execute("SELECT status FROM proposals WHERE id = 'proposal-2'").fetchone()[0] == "pending"
        assert connection.execute("SELECT COUNT(*) FROM facts WHERE object = '左臂'").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM facts WHERE object = '皇族'").fetchone()[0] == 0
    finally:
        connection.close()


def test_same_idempotency_key_returns_same_commit(tmp_path: Path):
    session, chapter = _project(tmp_path)
    audit = run_chapter_review(session, chapter_revision_id=chapter["current_revision_id"], selected_proposal_ids=[])
    request = CommitRequest(chapter["id"], chapter["current_revision_id"], audit["id"], (), session.workspace_revision, "same-key")

    first = commit_chapter(session, request)
    second = commit_chapter(session, request)

    assert first["id"] == second["id"]


def test_transaction_failure_does_not_leave_partial_commit(tmp_path: Path):
    session, chapter = _project(tmp_path)
    audit = run_chapter_review(session, chapter_revision_id=chapter["current_revision_id"], selected_proposal_ids=[])
    request = CommitRequest(chapter["id"], chapter["current_revision_id"], audit["id"], (), session.refresh().workspace_revision, "rollback-key")

    with pytest.raises(RuntimeError):
        commit_chapter(session, request, fail_after_commit_insert=True)

    connection = session.connect()
    try:
        assert connection.execute("SELECT COUNT(*) FROM canon_commits").fetchone()[0] == 0
        assert connection.execute("SELECT workspace_revision FROM project_meta").fetchone()[0] == 1
    finally:
        connection.close()
