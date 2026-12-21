"""报告驱动新修稿候选：底稿是被审的那份候选，原候选与报告逐字不动（B12）。"""

from __future__ import annotations

import json

import pytest

from backend.story_documents import content_fingerprint
from backend.story_narrative import NarrativeStore, _review_report_fingerprint
from backend.story_job_worker import StoryJobWorker
from backend.story_review import ReviewService
from backend.story_state import StoryStateStore

CANDIDATE_TEXT = "候选里的那句话。灯塔还没出现。"
SAVED_BODY = "已保存章体：开场。\n"


def _env(tmp_path, project_id: str = "alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id.title())
    (tmp_path / "章节").mkdir(exist_ok=True)
    (tmp_path / "章节" / "1.md").write_text(SAVED_BODY, encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    store.update_chapter(
        chapter["id"],
        content_hash=content_fingerprint(SAVED_BODY),
        content_length=len(SAVED_BODY),
        contract={"goals": [{"id": "goal-1", "text": "灯塔必须出现"}]},
    )
    return store, store.get_chapter(chapter["id"]), tmp_path / "章节" / "1.md"


def _run_row(store, chapter_id: str, run_id: str, *, kind: str = "outline") -> None:
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO narrative_runs
            (id, project_id, chapter_id, kind, idempotency_key, input_json, result_json, error_json,
             input_fingerprint, context_fingerprint, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, '{}', '{}', NULL, 'fp', 'ctx', 'succeeded', ?, ?)
            """,
            (run_id, store.project_id, chapter_id, kind, f"key-{run_id}",
             "2026-10-04T00:00:01Z", "2026-10-04T00:00:01Z"),
        )


def _candidate(store, chapter_id: str, candidate_id: str, content: str) -> None:
    _run_row(store, chapter_id, f"run-{candidate_id}")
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


def _candidate_ref(chapter: dict, candidate_id: str) -> dict:
    return {
        "kind": "candidate_review",
        "chapter_id": chapter["id"],
        "candidate_id": candidate_id,
        "candidate_hash": content_fingerprint(CANDIDATE_TEXT),
        "base_revision_id": chapter["current_revision_id"],
    }


def _review_run_with_candidate_source(store, chapter, tmp_path) -> tuple[str, dict]:
    """造一条**真实的**、以候选为送审来源的成功审稿报告。"""

    service = ReviewService(store, notes_root=tmp_path)
    goal_snapshot = service.freeze_chapter_goal_snapshot(chapter["id"])
    frozen = service.freeze_review_source(_candidate_ref(chapter, "cand_1"))
    verification = {
        **goal_snapshot,
        "body_hash": frozen["source_hash"],
        "source_kind": frozen["source_kind"],
        "source_id": frozen["source_id"],
        "source_hash": frozen["source_hash"],
        "base_body_hash": frozen["base_body_hash"],
    }
    start = frozen["source_body"].index("那句话")
    report = service.validate_chapter_goal_results(
        verification,
        [{
            "goal_id": "goal-1", "status": "unmet", "reason": "候选里没有写到灯塔。",
            "evidence": [{
                "quote": "那句话", "start": start, "end": start + 3,
                "revision_id": chapter["current_revision_id"],
            }],
        }],
        body=frozen["source_body"],
    )
    review_run_id = "run_review_candidate"
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO narrative_runs
            (id, project_id, chapter_id, kind, idempotency_key, input_json, result_json, error_json,
             input_fingerprint, context_fingerprint, status, created_at, updated_at)
            VALUES (?, ?, ?, 'review', ?, ?, ?, NULL, 'fp', 'ctx', 'succeeded', ?, ?)
            """,
            (
                review_run_id, store.project_id, chapter["id"], f"key-{review_run_id}",
                json.dumps({
                    "chapter_goal_snapshot": goal_snapshot,
                    "review_source": frozen,
                    "chapter_title": chapter["title"],
                    "chapter_contract": chapter.get("contract") or {},
                }),
                json.dumps({"output": {"goal_report": report, "findings": []}}),
                "2026-10-04T00:00:03Z", "2026-10-04T00:00:03Z",
            ),
        )
    return review_run_id, report


def _confirm(store, review_run_id: str, report: dict, *, selections=None, key: str = "k1"):
    run = NarrativeStore(store).get_run(review_run_id, sync_job=False)
    output = (run.get("result") or {}).get("output") or {}
    return NarrativeStore(store).confirm_chapter_review_revision(
        review_run_id,
        report_fingerprint=_review_report_fingerprint(run, output),
        selections=selections or [{"key": "goal:goal-1", "note": "补上迟疑的原因"}],
        author_instruction="",
        idempotency_key=key,
    )


def test_the_revision_uses_the_reviewed_candidate_as_its_source(tmp_path):
    store, chapter, _file = _env(tmp_path)
    _candidate(store, chapter["id"], "cand_1", CANDIDATE_TEXT)
    review_run_id, report = _review_run_with_candidate_source(store, chapter, tmp_path)
    before_candidate = NarrativeStore(store).get_candidate("cand_1")

    run = _confirm(store, review_run_id, report)
    # 确认返回的是面向接口的投影；冻结快照在**私有** run 输入里（方案要求正文不进汇总 DTO）。
    stored = NarrativeStore(store).get_run(run["id"], sync_job=False)
    snapshot = stored["input"]["chapter_review_snapshot"]
    # 底稿是被审的那份候选，而不是碰巧同名的已保存章体。
    assert snapshot["source_body"] == CANDIDATE_TEXT
    assert snapshot["source_kind"] == "candidate_review"
    assert snapshot["source_id"] == "cand_1"
    assert snapshot["source_hash"] == content_fingerprint(CANDIDATE_TEXT)
    assert snapshot["base_body_hash"] == chapter["content_hash"]

    # 旧候选逐字不动。
    assert NarrativeStore(store).get_candidate("cand_1")["content"] == before_candidate["content"]

    # 真进 worker 输入：prompt 里是候选正文与作者选的那一项。
    with store._connect() as connection:
        row = connection.execute(
            "SELECT input_json FROM story_jobs WHERE id = ? AND project_id = ?",
            (stored["job_id"], store.project_id),
        ).fetchone()
    prompt = json.loads(json.loads(row["input_json"])["prompt"])
    assert CANDIDATE_TEXT in json.dumps(prompt, ensure_ascii=False)
    assert SAVED_BODY not in json.dumps(prompt, ensure_ascii=False)
    assert [item["key"] for item in prompt["chapter_review_revision"]["selected_items"]] == ["goal:goal-1"]
    # 这条改稿同样不是 Agent 对话，模型拿不到 Agent Skill；改稿提示自己带上。
    assert prompt["prose_guidance"]["skill"]["name"] == "humanized-chinese-prose"
    assert "references/anti-ai-patterns-zh.md" in {
        item["path"] for item in prompt["prose_guidance"]["references"]
    }
    assert "信息按清单匀速发放" in prompt["prose_guidance"]["references"][0]["content"]

    with store._connect() as connection:
        job_row = connection.execute(
            "SELECT input_json FROM story_jobs WHERE id = ? AND project_id = ?",
            (stored["job_id"], store.project_id),
        ).fetchone()
    NarrativeStore(store, notes_root=tmp_path).assert_chapter_review_revision_current(snapshot)
    job = {"id": stored["job_id"], "input": json.loads(job_row["input_json"])}
    worker = StoryJobWorker(store, notes_root=tmp_path)
    assert worker._narrative_review_revision_error(job) is None

    with store._connect() as connection:
        connection.execute(
            "UPDATE draft_candidates SET content = ? WHERE project_id = ? AND id = ?",
            ("确认后被改写的候选。", store.project_id, "cand_1"),
        )
    stale = worker._narrative_review_revision_error(job)
    assert stale is not None and stale["code"] == "context_preview_stale"


def test_the_same_request_replays_one_revision_and_a_changed_choice_conflicts(tmp_path):
    store, chapter, _file = _env(tmp_path)
    _candidate(store, chapter["id"], "cand_1", CANDIDATE_TEXT)
    review_run_id, report = _review_run_with_candidate_source(store, chapter, tmp_path)

    first = _confirm(store, review_run_id, report)
    second = _confirm(store, review_run_id, report)

    assert second["id"] == first["id"]
    with store._connect() as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM narrative_runs WHERE project_id = ? AND idempotency_key = ?",
            (store.project_id, "chapter-review-revision:k1"),
        ).fetchone()[0]
    assert count == 1

    with pytest.raises(Exception) as conflict:
        _confirm(
            store, review_run_id, report,
            selections=[{"key": "goal:goal-1", "note": "完全不同的意见"}], key="k1",
        )
    assert getattr(conflict.value, "code", None) == "narrative_idempotency_conflict"


def test_a_candidate_changed_after_the_review_is_refused_at_confirmation(tmp_path):
    store, chapter, _file = _env(tmp_path)
    _candidate(store, chapter["id"], "cand_1", CANDIDATE_TEXT)
    review_run_id, report = _review_run_with_candidate_source(store, chapter, tmp_path)

    with store._connect() as connection:
        connection.execute(
            "UPDATE draft_candidates SET content = ? WHERE project_id = ? AND id = ?",
            ("被改写过的候选。", store.project_id, "cand_1"),
        )

    with pytest.raises(Exception) as refused:
        _confirm(store, review_run_id, report)
    assert getattr(refused.value, "code", None) == "context_preview_stale"


def test_a_legacy_review_without_a_source_keeps_using_the_saved_body(tmp_path):
    store, chapter, _file = _env(tmp_path)
    service = ReviewService(store, notes_root=tmp_path)
    goal_snapshot = service.freeze_chapter_goal_snapshot(chapter["id"])
    start = SAVED_BODY.index("开场")
    report = service.validate_chapter_goal_results(
        goal_snapshot,
        [{
            "goal_id": "goal-1", "status": "unmet", "reason": "正文里没有灯塔。",
            "evidence": [{
                "quote": "开场", "start": start, "end": start + 2,
                "revision_id": chapter["current_revision_id"],
            }],
        }],
        body=SAVED_BODY,
    )
    review_run_id = "run_review_legacy"
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO narrative_runs
            (id, project_id, chapter_id, kind, idempotency_key, input_json, result_json, error_json,
             input_fingerprint, context_fingerprint, status, created_at, updated_at)
            VALUES (?, ?, ?, 'review', ?, ?, ?, NULL, 'fp', 'ctx', 'succeeded', ?, ?)
            """,
            (
                review_run_id, store.project_id, chapter["id"], f"key-{review_run_id}",
                json.dumps({
                    "chapter_goal_snapshot": goal_snapshot,
                    "chapter_title": chapter["title"],
                    "chapter_contract": chapter.get("contract") or {},
                }),
                json.dumps({"output": {"goal_report": report, "findings": []}}),
                "2026-10-04T00:00:04Z", "2026-10-04T00:00:04Z",
            ),
        )

    run = _confirm(store, review_run_id, report)
    # 确认返回的是面向接口的投影；冻结快照在**私有** run 输入里（方案要求正文不进汇总 DTO）。
    stored = NarrativeStore(store).get_run(run["id"], sync_job=False)
    snapshot = stored["input"]["chapter_review_snapshot"]
    # 旧报告照常可用：没有来源元数据就归一到已保存章体。
    assert snapshot["source_kind"] == "chapter_body"
    assert snapshot["source_id"] is None
    assert snapshot["source_body"] == SAVED_BODY
