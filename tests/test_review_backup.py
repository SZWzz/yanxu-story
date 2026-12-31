import json
import zipfile

import pytest

from backend.story_backup import BackupError, create_story_backup, restore_story_backup
from backend.story_documents import ChapterDocumentAdapter
from backend.story_narrative import NarrativeStore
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


def test_list_audits_offset_continues_where_limit_stopped(tmp_path):
    """审计清单接"先判范围再截断"时要能往下走：视角档里被挡的那几次不占名额。"""
    store, _adapter, chapter = _review_project(tmp_path)
    review = ReviewService(store, notes_root=tmp_path)
    made = [
        review.create_audit(
            chapter_id=chapter["id"],
            chapter_revision_id=chapter["current_revision_id"],
            run_rules=False,
        )["id"]
        for _ in range(3)
    ]

    every = [row["id"] for row in review.list_audits(limit=200)]
    assert every == list(reversed(made)), "审计按创建时间倒排"
    assert [row["id"] for row in review.list_audits(limit=1, offset=0)] == every[:1]
    assert [row["id"] for row in review.list_audits(limit=2, offset=1)] == every[1:3]
    assert review.list_audits(limit=1, offset=len(every)) == []

    with pytest.raises(ReviewError, match="offset"):
        review.list_audits(offset=-1)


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


def test_review_waivers_are_scoped_to_project_and_audit_and_newest_first(tmp_path):
    from backend import story_blind_reader, story_seam_review

    store = StoryStateStore(tmp_path, project_id="alpha")
    with store._connect() as connection:
        connection.executemany(
            """
            INSERT INTO story_waivers (id, project_id, audit_id, finding_id, reason, created_at, input_fingerprint)
            VALUES (?, ?, ?, 'finding', ?, ?, 'snapshot')
            """,
            [
                ("old", "alpha", "audit", "旧说明", "2026-12-20"),
                ("b", "alpha", "audit", "最新说明", "2026-12-21"),
                ("a", "alpha", "audit", "补充", "2026-12-21"),
                ("other", "alpha", "other-audit", "另一次审阅", "2026-12-22"),
                ("foreign", "beta", "audit", "其他项目", "2026-12-23"),
            ],
        )
    for module in (story_blind_reader, story_seam_review):
        waivers = module._waivers_by_finding_id(store, audit_id="audit")
        assert [row["id"] for row in waivers["finding"]] == ["b", "a", "old"]
        assert waivers["finding"][0] == {
            "id": "b", "reason": "最新说明", "scope": "chapter", "created_at": "2026-12-21",
        }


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


def test_audit_freshness_tracks_only_its_project_inputs(tmp_path):
    store, _adapter, chapter = _review_project(tmp_path)
    review = ReviewService(store, notes_root=tmp_path)
    audit = review.create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        run_rules=True,
    )

    other_project = StoryStateStore(tmp_path, project_id="beta")
    other_project.create_entity(kind="character", name="隔壁项目的人物")
    assert review.get_audit(audit["id"])["freshness"]["state"] == "fresh"

    entity = store.create_entity(kind="character", name="顾宁")
    updated = store.update_entity(
        entity["id"],
        summary="刚补充的设定",
        expected_revision_id=entity["revision_id"],
        expected_updated_at=entity["updated_at"],
    )
    assert updated["summary"] == "刚补充的设定"
    current = review.get_audit(audit["id"])
    assert current["freshness"]["state"] == "stale"
    assert review.list_audits(chapter_id=chapter["id"])[0]["freshness"]["state"] == "stale"


def test_stale_audit_findings_no_longer_block_delivery(tmp_path):
    store, adapter, chapter = _review_project(tmp_path)
    review = ReviewService(store, notes_root=tmp_path)
    audit = review.create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        run_rules=True,
    )
    review.add_finding(
        audit_id=audit["id"],
        rule_id="contract.required",
        severity="error",
        message="旧版本里需要补充的证据",
    )
    narrative = NarrativeStore(store, notes_root=tmp_path)
    before = narrative.preview_delivery()
    assert any(issue["code"] == "blocking_finding" for issue in before["issues"])

    adapter.update(
        chapter["id"],
        content="作者已经修订了这一章。",
        content_supplied=True,
        expected_revision_id=chapter["current_revision_id"],
    )
    after = narrative.preview_delivery()
    assert not any(issue["code"] == "blocking_finding" for issue in after["issues"])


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


def test_reviewed_agent_entity_proposals_stay_staged_until_canon_commit(tmp_path):
    store, _adapter, chapter = _review_project(tmp_path)
    primary = store.create_entity(kind="world", name="示例世界")
    duplicate = store.create_entity(kind="world", name="玄黄界")
    redundant_rule = store.create_entity(kind="world_rule", name="世界", summary="玄黄界")
    review = ReviewService(store, notes_root=tmp_path)

    update = store.create_proposal(
        kind="entity_update",
        payload={
            "action": "update",
            "entity_id": primary["id"],
            "changes": {"summary": "本作主要世界", "aliases": ["玄黄界"]},
            "expected_updated_at": primary["updated_at"],
        },
        before=primary,
        after={"summary": "本作主要世界", "aliases": ["玄黄界"]},
        source_revision="agent-context",
        actor="agent",
    )
    delete_duplicate = store.create_proposal(
        kind="entity_delete",
        payload={
            "action": "delete",
            "entity_id": duplicate["id"],
            "expected_updated_at": duplicate["updated_at"],
        },
        before=duplicate,
        source_revision="agent-context",
        actor="agent",
    )
    delete_rule = store.create_proposal(
        kind="entity_delete",
        payload={
            "action": "delete",
            "entity_id": redundant_rule["id"],
            "expected_updated_at": redundant_rule["updated_at"],
        },
        before=redundant_rule,
        source_revision="agent-context",
        actor="agent",
    )

    reviewed = store.set_proposal_status(update["id"], "accepted")
    assert reviewed["status"] == "accepted"
    assert store.get_entity(primary["id"])["aliases"] == []
    assert {item["id"] for item in store.list_proposals(status="accepted")} == {update["id"]}

    audit = review.create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        run_rules=True,
    )
    committed = review.commit(
        audit_id=audit["id"],
        message="合并世界设定提案",
        idempotency_key="entity-proposals-1",
        selected_proposal_ids=[update["id"], delete_duplicate["id"], delete_rule["id"]],
    )

    assert committed["commit"]["id"]
    assert store.get_entity(primary["id"])["aliases"] == ["玄黄界"]
    assert store.get_entity(primary["id"])["summary"] == "本作主要世界"
    assert store.get_entity(duplicate["id"]) is None
    assert store.get_entity(redundant_rule["id"]) is None
    assert {item["status"] for item in store.list_proposals()} == {"committed"}


def test_author_approved_agent_entity_change_commits_without_second_review(tmp_path):
    store, _adapter, _chapter = _review_project(tmp_path)
    entity = store.create_entity(kind="character", name="顾宁")
    review = ReviewService(store, notes_root=tmp_path)
    proposal = store.create_proposal(
        kind="entity_update",
        payload={
            "action": "update",
            "entity_id": entity["id"],
            "changes": {"summary": "灯塔守望者"},
            "expected_updated_at": entity["updated_at"],
        },
        before=entity,
        source_revision="agent-context",
        actor="agent",
    )

    result = review.commit_agent_proposal(
        proposal_id=proposal["id"],
        message="补充顾宁人物摘要",
    )

    assert result["proposal"]["status"] == "committed"
    assert result["commit"]["author"] == "agent-authorized"
    assert store.get_entity(entity["id"])["summary"] == "灯塔守望者"
