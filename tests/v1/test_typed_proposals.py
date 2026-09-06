"""L02 RED tests for typed, author-reviewed canonical proposals."""

from pathlib import Path

from storyos.api.http import api_request
from storyos.storage.db import open_project


def _chapter(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "提案", "body": "正文"}).json["chapter"]
    return session, chapter


def _commit(session, chapter, audit_id, selected, key):
    project = api_request(session, "GET", "/api/v1/project").json
    return api_request(
        session,
        "POST",
        "/api/v1/commits",
        {
            "chapter_id": chapter["id"],
            "chapter_revision_id": chapter["current_revision_id"],
            "audit_id": audit_id,
            "selected_proposal_ids": list(selected),
            "expected_workspace_revision": project["workspace_revision"],
            "idempotency_key": key,
        },
    )


def test_unsupported_proposal_type_is_explicitly_rejected(tmp_path: Path):
    session, chapter = _chapter(tmp_path)

    response = api_request(
        session,
        "POST",
        "/api/v1/proposals",
        {"proposal_type": "thread", "payload": {"title": "未实现"}, "input_revision": chapter["current_revision_id"]},
    )

    assert response.status == 422
    assert response.json["error"]["code"] == "unsupported_proposal_type"


def test_relation_proposal_is_applied_atomically_and_marked_accepted(tmp_path: Path):
    session, chapter = _chapter(tmp_path)
    first = api_request(session, "POST", "/api/v1/entities", {"name": "林", "type": "character"}).json["entity"]
    second = api_request(session, "POST", "/api/v1/entities", {"name": "周", "type": "character"}).json["entity"]
    proposal = api_request(
        session,
        "POST",
        "/api/v1/proposals",
        {
            "proposal_type": "relation",
            "payload": {"from": "林", "to": "周", "type": "怀疑"},
            "input_revision": chapter["current_revision_id"],
            "source": {"chapter_revision_id": chapter["current_revision_id"]},
        },
    ).json["proposal"]
    audit = api_request(
        session,
        "POST",
        "/api/v1/audits",
        {"chapter_revision_id": chapter["current_revision_id"], "selected_proposal_ids": [proposal["id"]], "run_rules": True},
    ).json["audit"]

    committed = _commit(session, chapter, audit["id"], [proposal["id"]], "relation-commit")

    assert committed.status == 201
    with session.connect() as connection:
        relation = connection.execute(
            "SELECT from_entity_id, to_entity_id, relation_type, status, source_json FROM relations WHERE project_id = ?",
            (session.project_id,),
        ).fetchone()
        proposal_status = connection.execute("SELECT status FROM proposals WHERE id = ?", (proposal["id"],)).fetchone()[0]
    assert tuple(relation[:4]) == (first["id"], second["id"], "怀疑", "canon")
    assert proposal_status == "accepted"
    assert proposal["id"] in relation[4]


def test_duplicate_selection_and_cross_project_proposal_are_rejected(tmp_path: Path):
    session, chapter = _chapter(tmp_path / "one")
    other, other_chapter = _chapter(tmp_path / "two")
    proposal = api_request(
        session,
        "POST",
        "/api/v1/proposals",
        {"proposal_type": "fact", "payload": {"subject": "林", "predicate": "知道", "object": "门"}, "input_revision": chapter["current_revision_id"]},
    ).json["proposal"]
    cross_project_review = api_request(
        other,
        "POST",
        "/api/v1/audits",
        {"chapter_revision_id": other_chapter["current_revision_id"], "selected_proposal_ids": [proposal["id"]], "run_rules": True},
    )
    assert cross_project_review.status == 409
    assert cross_project_review.json["error"]["code"] == "proposal_stale"

    audit = api_request(
        session,
        "POST",
        "/api/v1/audits",
        {"chapter_revision_id": chapter["current_revision_id"], "selected_proposal_ids": [proposal["id"]], "run_rules": True},
    ).json["audit"]
    duplicate = _commit(session, chapter, audit["id"], [proposal["id"], proposal["id"]], "duplicate-selection")
    assert duplicate.status == 422
    assert duplicate.json["error"]["code"] == "duplicate_proposal"


def test_relation_apply_failure_rolls_back_commit_and_keeps_proposal_pending(tmp_path: Path):
    session, chapter = _chapter(tmp_path)
    proposal = api_request(
        session,
        "POST",
        "/api/v1/proposals",
        {"proposal_type": "relation", "payload": {"from": "不存在甲", "to": "不存在乙", "type": "相关"}, "input_revision": chapter["current_revision_id"]},
    ).json["proposal"]
    audit = api_request(
        session,
        "POST",
        "/api/v1/audits",
        {"chapter_revision_id": chapter["current_revision_id"], "selected_proposal_ids": [proposal["id"]], "run_rules": True},
    ).json["audit"]

    response = _commit(session, chapter, audit["id"], [proposal["id"]], "relation-missing-entities")

    assert response.status == 409
    assert response.json["error"]["code"] == "relation_entity_not_found"
    with session.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM canon_commits WHERE project_id = ?", (session.project_id,)).fetchone()[0] == 0
        assert connection.execute("SELECT status FROM proposals WHERE id = ?", (proposal["id"],)).fetchone()[0] == "pending"
