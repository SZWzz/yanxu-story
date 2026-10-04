"""送审指定候选：正文保持原样，送审正文取候选（B11）。"""

from __future__ import annotations

import json

import pytest

from backend.story_documents import content_fingerprint
from backend.story_review import ReviewError, ReviewService
from backend.story_state import StoryStateStore
from backend.story_workflow_sources import WorkflowSourceStale, WorkflowSourceUnavailable
from backend.story_narrative import NarrativeStore
from backend.story_job_worker import StoryJobWorker

CANDIDATE_TEXT = "候选里的那句话。"
OTHER_TEXT = "后来被改过的候选。"


def _env(tmp_path, project_id: str = "alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id.title())
    (tmp_path / "章节").mkdir(exist_ok=True)
    chapter_file = tmp_path / "章节" / "1.md"
    chapter_file.write_text("已保存章体：开场。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    store.update_chapter(
        chapter["id"],
        content_hash=content_fingerprint("已保存章体：开场。\n"),
        content_length=len("已保存章体：开场。\n"),
        contract={"goals": [{"id": "goal-1", "text": "灯塔必须出现"}]},
    )
    chapter = store.get_chapter(chapter["id"])
    return store, chapter, chapter_file


def _run(store, chapter_id: str, run_id: str) -> None:
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO narrative_runs
            (id, project_id, chapter_id, kind, idempotency_key, input_json, result_json, error_json,
             input_fingerprint, context_fingerprint, status, created_at, updated_at)
            VALUES (?, ?, ?, 'outline', ?, '{}', '{}', NULL, 'fp', 'ctx', 'succeeded', ?, ?)
            """,
            (run_id, store.project_id, chapter_id, f"key-{run_id}",
             "2026-10-04T00:00:01Z", "2026-10-04T00:00:01Z"),
        )


def _candidate(store, chapter_id: str, candidate_id: str, content: str) -> None:
    _run(store, chapter_id, f"run-{candidate_id}")
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO draft_candidates
            (id, project_id, chapter_id, narrative_run_id, base_revision_id, title, content,
             risks_json, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, '候选', ?, '[]', 'staged', ?, ?)
            """,
            (candidate_id, store.project_id, chapter_id, f"run-{candidate_id}",
             store.get_chapter(chapter_id)["current_revision_id"], content,
             "2026-10-04T00:00:02Z", "2026-10-04T00:00:02Z"),
        )


def _ref(chapter: dict, candidate_id: str) -> dict:
    return {
        "kind": "candidate_review",
        "chapter_id": chapter["id"],
        "candidate_id": candidate_id,
        "candidate_hash": content_fingerprint(CANDIDATE_TEXT),
        "base_revision_id": chapter["current_revision_id"],
    }


def test_reviewing_a_candidate_uses_the_candidate_body_and_leaves_the_chapter_alone(tmp_path):
    store, chapter, chapter_file = _env(tmp_path)
    _candidate(store, chapter["id"], "cand_1", CANDIDATE_TEXT)
    service = ReviewService(store, notes_root=tmp_path)
    before = {
        "bytes": chapter_file.read_bytes(),
        "chapter": store.get_chapter(chapter["id"]),
    }

    snapshot = service.freeze_review_source(_ref(chapter, "cand_1"))
    body = service.review_source_body(snapshot)

    assert body == CANDIDATE_TEXT
    assert snapshot["base_body_hash"] == chapter["content_hash"]
    assert snapshot["base_revision_id"] == chapter["current_revision_id"]
    # 审候选不改章体：文件字节、revision 都没动。
    assert chapter_file.read_bytes() == before["bytes"]
    assert store.get_chapter(chapter["id"]) == before["chapter"]


def test_agent_workflow_source_is_the_review_workers_candidate_snapshot(tmp_path):
    store, chapter, _file = _env(tmp_path)
    _candidate(store, chapter["id"], "cand_1", CANDIDATE_TEXT)
    source = ReviewService(store, notes_root=tmp_path).freeze_review_source(_ref(chapter, "cand_1"))

    run = NarrativeStore(store, notes_root=tmp_path).create_run(
        chapter_id=chapter["id"],
        kind="review",
        workflow_source=source,
    )
    worker = StoryJobWorker(store, worker_id="w-workflow-source", notes_root=tmp_path)
    _service, verification, body = worker._narrative_review_source(_job_for(store, run))

    assert run["input"]["review_source"] == source
    assert body == CANDIDATE_TEXT
    assert verification["source_kind"] == "candidate_review"
    assert verification["source_id"] == "cand_1"
    assert verification["source_hash"] == content_fingerprint(CANDIDATE_TEXT)


def test_a_candidate_that_changed_after_freezing_is_stale(tmp_path):
    store, chapter, _file = _env(tmp_path)
    _candidate(store, chapter["id"], "cand_1", CANDIDATE_TEXT)
    service = ReviewService(store, notes_root=tmp_path)
    snapshot = service.freeze_review_source(_ref(chapter, "cand_1"))
    service.current_review_source(snapshot)

    # 候选在送审前被改写：来源不成立，不能拿新内容顶替。
    with store._connect() as connection:
        connection.execute(
            "UPDATE draft_candidates SET content = ? WHERE project_id = ? AND id = ?",
            (OTHER_TEXT, store.project_id, "cand_1"),
        )

    with pytest.raises(WorkflowSourceStale):
        service.current_review_source(snapshot)
    with pytest.raises(WorkflowSourceStale):
        service.review_source_body(snapshot)


def test_a_candidate_from_another_chapter_is_unavailable(tmp_path):
    store, chapter, _file = _env(tmp_path)
    other = store.create_chapter(note_path="章节/2.md", title="第二章")
    _candidate(store, other["id"], "cand_other", CANDIDATE_TEXT)
    service = ReviewService(store, notes_root=tmp_path)

    ref = {
        "kind": "candidate_review",
        "chapter_id": chapter["id"],
        "candidate_id": "cand_other",
        "candidate_hash": content_fingerprint(CANDIDATE_TEXT),
        "base_revision_id": chapter["current_revision_id"],
    }

    with pytest.raises(WorkflowSourceUnavailable):
        service.freeze_review_source(ref)


def test_the_saved_body_path_is_unchanged_for_legacy_reviews(tmp_path):
    store, chapter, _file = _env(tmp_path)
    service = ReviewService(store, notes_root=tmp_path)
    legacy_snapshot = service.freeze_chapter_goal_snapshot(chapter["id"])

    # 没有 source_kind 的快照仍走「已保存章体」那条路。
    assert service.review_source_body(legacy_snapshot) == "已保存章体：开场。\n"


def _job_for(store, run: dict) -> dict:
    with store._connect() as connection:
        row = connection.execute(
            "SELECT input_json FROM story_jobs WHERE id = ? AND project_id = ?",
            (run["job_id"], store.project_id),
        ).fetchone()
    return {"id": run["job_id"], "input": json.loads(row["input_json"])}


def test_a_review_run_for_a_candidate_carries_the_candidate_body(tmp_path):
    store, chapter, chapter_file = _env(tmp_path)
    _candidate(store, chapter["id"], "cand_1", CANDIDATE_TEXT)
    before = {
        "bytes": chapter_file.read_bytes(),
        "chapter": store.get_chapter(chapter["id"]),
    }
    with store._connect() as connection:
        commits_before = connection.execute(
            "SELECT COUNT(*) FROM story_commits WHERE project_id = ?", (store.project_id,)
        ).fetchone()[0]

    run = NarrativeStore(store).create_run(
        chapter_id=chapter["id"], kind="review", review_source_ref=_ref(chapter, "cand_1"),
    )

    assert run["input"]["review_source"]["source_body"] == CANDIDATE_TEXT
    # 章体基准没变：送审候选不改正文，也不改它基于的那个版本。
    assert run["input"]["review_source"]["base_body_hash"] == chapter["content_hash"]
    assert run["input"]["chapter_goal_snapshot"]["body_hash"] == chapter["content_hash"]
    assert chapter_file.read_bytes() == before["bytes"]
    assert store.get_chapter(chapter["id"]) == before["chapter"]

    prompt = json.loads(_job_for(store, run)["input"]["prompt"])
    assert prompt["review_source"]["body"] == CANDIDATE_TEXT
    assert prompt["review_source"]["hash"] == content_fingerprint(CANDIDATE_TEXT)
    # 送审候选不产生任何 Story Commit（正典没有因此改变）。
    with store._connect() as connection:
        commits_after = connection.execute(
            "SELECT COUNT(*) FROM story_commits WHERE project_id = ?", (store.project_id,)
        ).fetchone()[0]
    assert commits_after == commits_before


def test_non_bmp_evidence_offsets_follow_the_existing_character_semantics(tmp_path):
    """候选里的非 BMP 字符也按字符计 offset，而不是按 UTF-8 字节。"""

    store, chapter, _file = _env(tmp_path)
    body = "开场𝔘中间。"
    _candidate(store, chapter["id"], "cand_bmp", body)
    run = NarrativeStore(store).create_run(
        chapter_id=chapter["id"], kind="review", review_source_ref={
            "kind": "candidate_review", "chapter_id": chapter["id"], "candidate_id": "cand_bmp",
            "candidate_hash": content_fingerprint(body),
            "base_revision_id": chapter["current_revision_id"],
        },
    )
    service, verification, review_body = StoryJobWorker(
        store, worker_id="w1", notes_root=tmp_path
    )._narrative_review_source(_job_for(store, run))

    quote = "中间"
    start = review_body.index(quote)
    assert start == 3  # 字符位置：开场(0,1) + 𝔘(2) ⇒ 中间从 3 开始
    report = service.validate_chapter_goal_results(
        verification,
        [{
            "goal_id": "goal-1", "status": "completed", "reason": "候选里写到了中间。",
            "evidence": [{"quote": quote, "start": start, "end": start + len(quote),
                          "revision_id": chapter["current_revision_id"]}],
        }],
        body=review_body,
    )
    assert report["results"][0]["evidence"][0]["quote"] == quote


def test_the_worker_reviews_the_candidate_body_and_reports_the_candidate_hash(tmp_path):
    store, chapter, _file = _env(tmp_path)
    _candidate(store, chapter["id"], "cand_1", CANDIDATE_TEXT)
    run = NarrativeStore(store).create_run(
        chapter_id=chapter["id"], kind="review", review_source_ref=_ref(chapter, "cand_1"),
    )

    worker = StoryJobWorker(store, worker_id="w1", notes_root=tmp_path)
    service, verification, body = worker._narrative_review_source(_job_for(store, run))

    assert body == CANDIDATE_TEXT
    assert verification["body_hash"] == content_fingerprint(CANDIDATE_TEXT)
    # 报告仍指向它基于的已保存版本，同时带上独立来源描述。
    assert verification["chapter_revision_id"] == chapter["current_revision_id"]
    assert verification["base_body_hash"] == chapter["content_hash"]
    assert verification["source_kind"] == "candidate_review"
    assert verification["source_id"] == "cand_1"

    start = CANDIDATE_TEXT.index("那句话")
    report = service.validate_chapter_goal_results(
        verification,
        [{
            "goal_id": "goal-1", "status": "unmet", "reason": "候选里没有写到灯塔。",
            "evidence": [{
                "quote": "那句话", "start": start, "end": start + 3,
                "revision_id": chapter["current_revision_id"],
            }],
        }],
        body=body,
    )
    assert report["body_hash"] == content_fingerprint(CANDIDATE_TEXT)
    assert report["chapter_revision_id"] == chapter["current_revision_id"]


def test_a_candidate_that_changed_after_queueing_blocks_the_worker(tmp_path):
    store, chapter, _file = _env(tmp_path)
    _candidate(store, chapter["id"], "cand_1", CANDIDATE_TEXT)
    run = NarrativeStore(store).create_run(
        chapter_id=chapter["id"], kind="review", review_source_ref=_ref(chapter, "cand_1"),
    )
    worker = StoryJobWorker(store, worker_id="w1", notes_root=tmp_path)
    worker._narrative_review_source(_job_for(store, run))

    with store._connect() as connection:
        connection.execute(
            "UPDATE draft_candidates SET content = ? WHERE project_id = ? AND id = ?",
            (OTHER_TEXT, store.project_id, "cand_1"),
        )

    with pytest.raises(WorkflowSourceStale):
        worker._narrative_review_source(_job_for(store, run))


def test_the_report_projection_names_the_reviewed_source(tmp_path):
    store, chapter, _file = _env(tmp_path)
    _candidate(store, chapter["id"], "cand_1", CANDIDATE_TEXT)
    NarrativeStore(store).create_run(
        chapter_id=chapter["id"], kind="review", review_source_ref=_ref(chapter, "cand_1"),
    )

    projection = NarrativeStore(store).latest_review_report(chapter["id"])

    assert projection["source_kind"] == "candidate_review"
    assert projection["source_id"] == "cand_1"
    assert projection["source_hash"] == content_fingerprint(CANDIDATE_TEXT)
    assert projection["base_revision_id"] == chapter["current_revision_id"]


def test_a_legacy_review_without_source_metadata_is_normalised_to_chapter_body(tmp_path):
    store, chapter, _file = _env(tmp_path)
    NarrativeStore(store).create_run(chapter_id=chapter["id"], kind="review")

    projection = NarrativeStore(store).latest_review_report(chapter["id"])

    # 旧报告照常可用：没有来源元数据就说「已保存章体」，而不是空缺或整体过期。
    assert projection["source_kind"] == "chapter_body"
    assert projection["source_id"] is None
    assert projection["source_hash"] is None
    assert projection["base_revision_id"] == chapter["current_revision_id"]


def test_a_missing_source_snapshot_is_an_error_not_an_empty_body(tmp_path):
    store, _chapter, _file = _env(tmp_path)
    service = ReviewService(store, notes_root=tmp_path)

    with pytest.raises(ReviewError):
        service.review_source_body({})
    with pytest.raises(ReviewError):
        service.review_source_body(None)  # type: ignore[arg-type]
