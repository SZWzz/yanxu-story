"""L03 RED tests for complete, atomic story-state checkpoints."""

from pathlib import Path

import pytest

from storyos.api.http import api_request
from storyos.manuscript.service import create_chapter, save_chapter, save_contract
from storyos.storage.db import open_project
from storyos.versions.service import restore_checkpoint


def _commit_proposals(session, chapter, proposals, key):
    ids = []
    for proposal_type, payload in proposals:
        ids.append(
            api_request(
                session,
                "POST",
                "/api/v1/proposals",
                {"proposal_type": proposal_type, "payload": payload, "input_revision": chapter["current_revision_id"]},
            ).json["proposal"]["id"]
        )
    audit = api_request(
        session,
        "POST",
        "/api/v1/audits",
        {"chapter_revision_id": chapter["current_revision_id"], "selected_proposal_ids": ids, "run_rules": True},
    ).json["audit"]
    project = api_request(session, "GET", "/api/v1/project").json
    response = api_request(
        session,
        "POST",
        "/api/v1/commits",
        {
            "chapter_id": chapter["id"],
            "chapter_revision_id": chapter["current_revision_id"],
            "audit_id": audit["id"],
            "selected_proposal_ids": ids,
            "expected_workspace_revision": project["workspace_revision"],
            "idempotency_key": key,
        },
    )
    assert response.status == 201, response.json
    return response.json["commit"]


def test_restore_rebuilds_body_contract_canon_knowledge_and_threads(tmp_path: Path):
    session = open_project(tmp_path / "book")
    first_chapter = create_chapter(session, title="第一章", pov="林昭", body="第一版", contract={"objective": "找门", "forbidden": "投降"})
    second_chapter = create_chapter(session, title="第二章", pov="林昭", body="第二章", contract={"objective": "追踪", "forbidden": "停下"})
    create_chapter(session, title="第三章", pov="周", body="第三章")
    first_entity = api_request(session, "POST", "/api/v1/entities", {"name": "林", "type": "character"}).json["entity"]
    second_entity = api_request(session, "POST", "/api/v1/entities", {"name": "周", "type": "character"}).json["entity"]
    first = _commit_proposals(
        session,
        first_chapter,
        [
            ("fact", {"subject": "林", "predicate": "持有", "object": "钥匙"}),
            ("relation", {"from": "林", "to": "周", "type": "怀疑"}),
        ],
        "state-first",
    )

    changed_first = save_chapter(session, first_chapter["id"], first_chapter["current_revision_id"], "后来的正文")
    first_chapter["current_revision_id"] = changed_first["id"]
    save_contract(session, first_chapter["id"], first_chapter["current_contract_revision_id"], {"objective": "找出口", "forbidden": "投降"})
    second = _commit_proposals(
        session,
        second_chapter,
        [("fact", {"subject": "周", "predicate": "知道", "object": "真相"})],
        "state-second",
    )
    later_fact_id = None
    with session.transaction() as connection:
        later_fact_id = connection.execute(
            "SELECT id FROM facts WHERE object = '真相' AND project_id = ?",
            (session.project_id,),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO knowledge_assertions (id, project_id, character_id, fact_id, state, source_json) VALUES (?, ?, ?, ?, 'known', ?)",
            ("knowledge-later", session.project_id, second_entity["id"], later_fact_id, '{"chapter_id":"%s"}' % second_chapter["id"]),
        )
        connection.execute(
            "INSERT INTO plot_threads (id, project_id, payload_json, status) VALUES (?, ?, ?, 'open')",
            ("thread-later", session.project_id, '{"title":"后续伏笔"}'),
        )

    # The second commit is deliberately after the additional domain rows; a
    # subsequent formal commit will capture them for the restore regression.
    third = _commit_proposals(session, second_chapter, [], "state-third")
    assert third["id"] != second["id"]
    before_restore = session.refresh().workspace_revision
    restored = restore_checkpoint(session, first["id"], expected_workspace_revision=before_restore, idempotency_key="restore-full")

    with session.connect() as connection:
        chapter_row = connection.execute("SELECT current_revision_id, current_contract_revision_id FROM chapters WHERE id = ?", (first_chapter["id"],)).fetchone()
        body = connection.execute("SELECT body FROM chapter_revisions WHERE id = ?", (chapter_row[0],)).fetchone()[0]
        contract = connection.execute("SELECT contract_json FROM contract_revisions WHERE id = ?", (chapter_row[1],)).fetchone()[0]
        facts = connection.execute("SELECT subject, object FROM facts WHERE project_id = ? ORDER BY object", (session.project_id,)).fetchall()
        relations = connection.execute("SELECT relation_type FROM relations WHERE project_id = ?", (session.project_id,)).fetchall()
        knowledge = connection.execute("SELECT COUNT(*) FROM knowledge_assertions WHERE project_id = ?", (session.project_id,)).fetchone()[0]
        threads = connection.execute("SELECT COUNT(*) FROM plot_threads WHERE project_id = ?", (session.project_id,)).fetchone()[0]
        checkpoint = connection.execute("SELECT state_json FROM checkpoints WHERE project_id = ? ORDER BY rowid DESC LIMIT 1", (session.project_id,)).fetchone()[0]
        restore_payload = connection.execute("SELECT commit_json FROM canon_commits WHERE id = ?", (restored["id"],)).fetchone()[0]
    assert body == "第一版"
    assert '"objective":"找门"' in contract
    assert [(row[0], row[1]) for row in facts] == [("林", "钥匙")]
    assert [row[0] for row in relations] == ["怀疑"]
    assert knowledge == 0 and threads == 0
    assert '"schema":"story-state-v1"' in checkpoint
    assert '"state_snapshot"' in restore_payload

    replay = restore_checkpoint(session, first["id"], expected_workspace_revision=session.refresh().workspace_revision, idempotency_key="restore-full")
    assert replay["id"] == restored["id"]


def test_restore_exception_rolls_back_without_mixed_state(tmp_path: Path):
    session = open_project(tmp_path / "failure")
    chapter = create_chapter(session, title="原稿", body="稳定版本")
    first = _commit_proposals(session, chapter, [], "failure-first")
    changed = save_chapter(session, chapter["id"], chapter["current_revision_id"], "当前版本")

    with pytest.raises(RuntimeError, match="injected restore failure"):
        restore_checkpoint(
            session,
            first["id"],
            expected_workspace_revision=changed["workspace_revision"],
            idempotency_key="failure-restore",
            fail_after_state_restore=True,
        )

    with session.connect() as connection:
        current_revision = connection.execute("SELECT current_revision_id FROM chapters WHERE id = ?", (chapter["id"],)).fetchone()[0]
        current_body = connection.execute("SELECT body FROM chapter_revisions WHERE id = ?", (current_revision,)).fetchone()[0]
        assert connection.execute("SELECT COUNT(*) FROM checkpoints WHERE project_id = ?", (session.project_id,)).fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM canon_commits WHERE project_id = ?", (session.project_id,)).fetchone()[0] == 1
    assert current_body == "当前版本"
