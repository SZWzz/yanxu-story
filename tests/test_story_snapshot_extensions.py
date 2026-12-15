import pytest

from backend.story_documents import ChapterDocumentAdapter
from backend.story_jobs import DurableJobService, JobError
from backend.story_review import ReviewService
from backend.story_state import StoryStateStore


def test_story_checkpoints_include_chapter_canon_and_revision_state(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    hero = store.create_entity(kind="character", name="顾宁")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    chapter = adapter.create(
        note_path="chapters/opening.md",
        title="第一章",
        content="顾宁走进灯塔。",
        status="drafting",
    )
    fact = store.create_fact(
        subject_entity_id=hero["id"],
        predicate="居住于",
        object_value="海边",
        evidence=[{"source": chapter["note_path"], "locator": "paragraph:1"}],
    )
    thread = store.create_thread(
        title="灯塔的来历",
        summary="需要在第二章揭示。",
        entity_ids=[hero["id"]],
        chapter_ids=[chapter["id"]],
    )

    base = store.create_commit(message="第一章正典基线")
    snapshot = store.get_commit(base["id"])["snapshot"]

    assert snapshot["chapters"][0]["id"] == chapter["id"]
    # 2026-12-11：提交是正典检查点，正文修订链与章节的正文指针都不进快照。
    assert "chapter_revisions" not in snapshot
    assert "current_revision_id" not in snapshot["chapters"][0]
    assert "content_hash" not in snapshot["chapters"][0]
    assert snapshot["facts"][0]["id"] == fact["id"]
    assert snapshot["threads"][0]["id"] == thread["id"]


def test_story_diff_and_restore_cover_extended_canon_collections(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    hero = store.create_entity(kind="character", name="顾宁")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    chapter = adapter.create(
        note_path="chapters/opening.md",
        title="第一章",
        content="初稿",
        status="drafting",
    )
    store.create_fact(
        subject_entity_id=hero["id"],
        predicate="拥有",
        object_value="旧地图",
    )
    base = store.create_commit(message="基线")

    adapter.update(
        chapter["id"],
        content="修订稿",
        content_supplied=True,
        expected_revision_id=chapter["current_revision_id"],
        status="review",
    )
    store.create_fact(
        subject_entity_id=hero["id"],
        predicate="听见",
        object_value="海风",
    )
    store.create_thread(title="待回收的线索", chapter_ids=[chapter["id"]])

    diff = store.diff_commit(base["id"])
    assert diff["chapters"]["changed"]
    assert diff["facts"]["added"]
    assert diff["threads"]["added"]

    restored = store.restore_commit(base["id"])
    assert restored["commit"]["id"]
    assert store.get_chapter(chapter["id"])["status"] == "drafting"
    assert len(store.list_facts()) == 1
    assert store.list_threads() == []


def test_story_checkpoints_capture_review_and_job_workflow_state(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    chapter = adapter.create(
        note_path="chapters/opening.md",
        title="第一章",
        content="正文",
    )
    review = ReviewService(store, notes_root=tmp_path)
    audit = review.create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
    )
    finding = review.add_finding(
        audit_id=audit["id"],
        rule_id="author.note",
        severity="info",
        message="保留伏笔",
    )
    jobs = DurableJobService(store)
    job = jobs.enqueue(
        task="story.review",
        input={"chapter_id": chapter["id"]},
        idempotency_key="review-workflow-1",
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
    )
    retry_root = jobs.enqueue(task="story.audit", input={"chapter_id": chapter["id"]}, idempotency_key="retry-root")
    _, retry_root_lease = jobs.claim(worker_id="snapshot-test", job_id=retry_root["id"])
    jobs.finish(retry_root["id"], retry_root_lease, error={"code": "provider_unavailable"})
    retry = jobs.retry(retry_root["id"], idempotency_key="retry-child")
    commit = review.commit(
        audit_id=audit["id"],
        message="包含工作流状态",
        idempotency_key="workflow-commit-1",
    )["commit"]
    snapshot = store.get_commit(commit["id"])["snapshot"]
    assert snapshot["audits"][0]["id"] == audit["id"]
    assert snapshot["findings"][0]["id"] == finding["id"]
    assert {item["id"] for item in snapshot["jobs"]} >= {job["id"], retry_root["id"], retry["id"]}
    assert any(
        event["job_id"] == retry_root["id"]
        and event["event_type"] == "retry_created"
        and event["payload"]["retry_job_id"] == retry["id"]
        for event in snapshot["job_events"]
    ), snapshot["job_events"]

    # Later workflow state must be removed by restoring the checkpoint, then
    # the checkpoint's auditable state must be present again.
    jobs.cancel(job["id"])
    review.add_finding(
        audit_id=audit["id"],
        rule_id="later.note",
        severity="warning",
        message="后续发现",
    )
    diff = store.diff_commit(commit["id"])
    assert diff["findings"]["added"]
    restored = store.restore_commit(commit["id"])
    assert restored["commit"]["id"]
    assert len(review.list_findings(audit_id=audit["id"])) == 1
    assert jobs.get(job["id"])["status"] == "outcome_unknown"
    assert jobs.get(retry["id"])["status"] == "outcome_unknown"
    restored_links = [event for event in jobs.events(retry_root["id"]) if event["event_type"] == "retry_created"]
    assert len(restored_links) == 1, restored_links
    assert restored_links[0]["payload"]["retry_job_id"] == retry["id"], restored_links
    with pytest.raises(JobError, match="outcome_unknown_requires_manual_review"):
        jobs.retry(retry_root["id"], idempotency_key="retry-after-restore")
