import json
import zipfile

import pytest

from backend.story_backup import BackupError, create_story_backup, restore_story_backup
from backend.story_documents import ChapterDocumentAdapter
from backend.story_review import ReviewError, ReviewService
from backend.story_state import StoryStateStore


def _review_project(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    chapter = adapter.create(
        note_path="chapters/opening.md",
        title="第一章",
        content="顾宁走进灯塔。",
        status="drafting",
        contract={"objective": "找到入口"},
    )
    return store, adapter, chapter


def test_review_commit_gate_requires_verified_current_audit_and_is_idempotent(tmp_path):
    store, _adapter, chapter = _review_project(tmp_path)
    review = ReviewService(store, notes_root=tmp_path)

    manual = review.create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        run_rules=False,
    )
    with pytest.raises(ReviewError, match="audit_unverified"):
        review.commit(
            audit_id=manual["id"],
            message="不应绕过审计",
            idempotency_key="manual-bypass",
        )

    verified = review.create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        run_rules=True,
    )
    committed = review.commit(
        audit_id=verified["id"],
        message="第一章审阅通过",
        idempotency_key="commit-1",
    )
    replay = review.commit(
        audit_id=verified["id"],
        message="第一章审阅通过",
        idempotency_key="commit-1",
    )
    assert committed["commit"]["id"] == replay["commit"]["id"]
    assert committed["commit"]["id"]


def test_unwaived_finding_blocks_until_author_waives_same_revision(tmp_path):
    store, _adapter, chapter = _review_project(tmp_path)
    review = ReviewService(store, notes_root=tmp_path)
    audit = review.create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        run_rules=True,
    )
    finding = review.add_finding(
        audit_id=audit["id"],
        rule_id="contract.required",
        severity="error",
        message="需要补充入口证据",
    )
    with pytest.raises(ReviewError, match="audit_blocked"):
        review.commit(audit_id=audit["id"], message="被阻断", idempotency_key="blocked")
    with pytest.raises(ReviewError, match="reason"):
        review.waive_finding(finding["id"], reason="")

    waiver = review.waive_finding(finding["id"], reason="作者确认这是有意留白")
    assert waiver["input_fingerprint"] == audit["input_fingerprint"]
    committed = review.commit(audit_id=audit["id"], message="带豁免提交", idempotency_key="waived")
    assert committed["commit"]["id"]


def test_stale_audit_and_corrupt_backup_never_publish_partial_state(tmp_path):
    store, adapter, chapter = _review_project(tmp_path)
    review = ReviewService(store, notes_root=tmp_path)
    audit = review.create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        run_rules=True,
    )
    adapter.update(
        chapter["id"],
        content="新的正文",
        content_supplied=True,
        expected_revision_id=chapter["current_revision_id"],
    )
    with pytest.raises(ReviewError, match="audit_stale"):
        review.commit(audit_id=audit["id"], message="过期", idempotency_key="stale")

    artifact = create_story_backup(store, tmp_path, tmp_path / "storyide.zip")
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(artifact, "r") as source, zipfile.ZipFile(bad, "w") as target:
        for item in source.infolist():
            target.writestr(item, source.read(item.filename))
        target.writestr("unexpected.txt", "不应被恢复")
    restore_target = tmp_path / "restored"
    with pytest.raises(BackupError):
        restore_story_backup(bad, restore_target, project_id="alpha")
    assert not restore_target.exists()

    report = restore_story_backup(artifact, restore_target, project_id="alpha")
    assert report["project_id"] == "alpha"
    assert (restore_target / ".storyide" / "story.sqlite3").exists()
    assert (restore_target / "chapters" / "opening.md").read_text(encoding="utf-8") == "新的正文"


def test_backup_counts_and_restore_recover_agent_runtime_leases(tmp_path):
    from backend.agent import AgentStore
    from backend.agent_runtime_store import AgentRuntimeStore

    source = tmp_path / "source"
    source.mkdir()
    store = StoryStateStore(source, project_id="alpha")
    session = AgentStore(store).create_session("alpha")
    runtime = AgentRuntimeStore(store)
    created = runtime.create_logical_run(
        project_id="alpha",
        session_id=session["id"],
        prompt="恢复前的运行",
        request_id="backup-agent-run-1",
    )

    artifact = create_story_backup(store, source, tmp_path / "agent-runtime.zip")
    report = restore_story_backup(artifact, tmp_path / "restored-agent", project_id="alpha")

    assert report["counts"]["agent_runs"] == 1
    restored_store = StoryStateStore(tmp_path / "restored-agent", project_id="alpha")
    restored = AgentRuntimeStore(restored_store).get_run(created["run"]["id"], project_id="alpha")
    assert restored is not None
    assert restored["status"] == "outcome_unknown"
    assert restored["attempts"][0]["status"] == "outcome_unknown"


def test_backup_counts_legacy_agent_event_sequence_schema_without_project_column(tmp_path):
    from backend.story_backup import create_story_backup

    store = StoryStateStore(tmp_path, project_id="alpha")
    with store._connect() as connection:
        connection.execute(
            "CREATE TABLE agent_event_sequences (run_id TEXT PRIMARY KEY, next_sequence INTEGER NOT NULL)"
        )

    artifact = create_story_backup(store, tmp_path, tmp_path / "legacy-sequence.zip")

    assert artifact.exists()


def test_review_commit_preflights_all_canon_proposals_before_mutating(tmp_path):
    store, _adapter, chapter = _review_project(tmp_path)
    subject = store.create_entity(kind="character", name="顾宁")
    target = store.create_entity(kind="place", name="灯塔")
    review = ReviewService(store, notes_root=tmp_path)
    audit = review.create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        run_rules=True,
    )
    valid = review.create_proposal(
        kind="fact",
        payload={
            "subject_entity_id": subject["id"],
            "predicate": "located_at",
            "object_entity_id": target["id"],
        },
        source_revision=chapter["current_revision_id"],
    )
    invalid = review.create_proposal(
        kind="relationship",
        payload={
            "source_entity_id": subject["id"],
            "target_entity_id": subject["id"],
            "relation_type": "friend",
        },
        source_revision=chapter["current_revision_id"],
    )

    with pytest.raises(ReviewError, match="proposal validation"):
        review.commit(
            audit_id=audit["id"],
            message="不应留下部分正典",
            idempotency_key="atomic-proposals-1",
            selected_proposal_ids=[valid["id"], invalid["id"]],
        )

    assert store.list_facts() == []
    assert store.list_relationships() == []
    assert {item["status"] for item in store.list_proposals()} == {"pending"}
