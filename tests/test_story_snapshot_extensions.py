from backend.story_documents import ChapterDocumentAdapter
from backend.story_jobs import DurableJobService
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
    assert snapshot["chapter_revisions"][0]["chapter_id"] == chapter["id"]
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
    job = DurableJobService(store).enqueue(
        task="story.review",
        input={"chapter_id": chapter["id"]},
        idempotency_key="review-workflow-1",
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
    )
    commit = review.commit(
        audit_id=audit["id"],
        message="包含工作流状态",
        idempotency_key="workflow-commit-1",
    )["commit"]
    snapshot = store.get_commit(commit["id"])["snapshot"]
    assert snapshot["audits"][0]["id"] == audit["id"]
    assert snapshot["findings"][0]["id"] == finding["id"]
    assert snapshot["jobs"][0]["id"] == job["id"]

    # Later workflow state must be removed by restoring the checkpoint, then
    # the checkpoint's auditable state must be present again.
    DurableJobService(store).cancel(job["id"])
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
    assert DurableJobService(store).get(job["id"])["status"] == "outcome_unknown"
