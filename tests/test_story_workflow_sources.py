"""作者选定来源：形状校验、按 owner 冻结、当前性核对与「不回退到最新」（B10）。"""

from __future__ import annotations

import json

import pytest

from backend.story_documents import content_fingerprint
from backend.story_state import StoryStateStore
from backend.story_workflow_sources import (
    WorkflowSourceError,
    WorkflowSourceStale,
    WorkflowSourceUnavailable,
    assert_workflow_source_current,
    freeze_workflow_source,
    validate_author_workflow_source,
    workflow_result_hash,
)

CHAPTER_CONTENT = {"kind": "chapter", "title": "第一章", "goals": [{"id": "goal-1", "text": "灯塔必须出现"}]}


def _env(tmp_path, project_id: str = "alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id.title())
    (tmp_path / "章节").mkdir(exist_ok=True)
    chapter_file = tmp_path / "章节" / "1.md"
    chapter_file.write_text("章节正文。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    # 正文版本与内容 hash：来源引用里的 base_revision_id 就是它。
    store.update_chapter(chapter["id"], content_hash="h_body_1", content_length=6)
    chapter = store.get_chapter(chapter["id"])
    return store, chapter, chapter_file


def _run(store, chapter_id: str, run_id: str, *, outline: str = "第一版提纲", status: str = "succeeded") -> str:
    result = {"outline": outline}
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO narrative_runs
            (id, project_id, chapter_id, kind, idempotency_key, input_json, result_json, error_json,
             input_fingerprint, context_fingerprint, status, created_at, updated_at)
            VALUES (?, ?, ?, 'outline', ?, '{}', ?, NULL, 'fp', 'ctx', ?, ?, ?)
            """,
            (run_id, store.project_id, chapter_id, f"key-{run_id}", json.dumps(result), status,
             "2026-10-04T00:00:01Z", "2026-10-04T00:00:02Z"),
        )
    return workflow_result_hash(result)


def _candidate(store, chapter_id: str, candidate_id: str, content: str, *, run_id: str = "run_1") -> str:
    # 候选属于一次运行：候选 owner 读候选时会去读那条 run，所以夹具要先把它建出来。
    with store._connect() as connection:
        exists = connection.execute(
            "SELECT 1 FROM narrative_runs WHERE project_id = ? AND id = ?", (store.project_id, run_id)
        ).fetchone()
    if exists is None:
        _run(store, chapter_id, run_id)
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO draft_candidates
            (id, project_id, chapter_id, narrative_run_id, base_revision_id, title, content,
             risks_json, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, '候选', ?, '[]', 'staged', ?, ?)
            """,
            (candidate_id, store.project_id, chapter_id, run_id,
             store.get_chapter(chapter_id)["current_revision_id"], content,
             "2026-10-04T00:00:03Z", "2026-10-04T00:00:03Z"),
        )
    return content_fingerprint(content)


def _adopt_chapter_blueprint(store, chapter_id: str, *, goals_text: str = "采用的目标") -> dict:
    service = store.blueprint_service()
    scope_key = f"chapter:{chapter_id}"
    current = service.current(scope_key)
    saved = service.save_draft(
        scope_key=scope_key,
        content={**CHAPTER_CONTENT, "goals": [{"id": "goal-1", "text": goals_text}]},
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_bp_save",
    )
    service.adopt(
        draft_id=saved["draft_id"],
        expected_draft_revision=1,
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id="op_bp_adopt",
    )
    return service.current(scope_key)


# --- 形状校验 ------------------------------------------------------------------------


def test_validation_accepts_the_three_kinds_and_rejects_extra_fields():
    base = validate_author_workflow_source({
        "kind": "outline_draft", "chapter_id": "ch_1", "run_id": "run_1",
        "result_hash": "a" * 64, "base_revision_id": "rev_1",
    })
    assert base["kind"] == "outline_draft"

    candidate = validate_author_workflow_source({
        "kind": "candidate_review", "chapter_id": "ch_1", "candidate_id": "cand_1",
        "candidate_hash": "b" * 64, "base_revision_id": "rev_1",
    })
    assert candidate["candidate_id"] == "cand_1"

    blueprint = validate_author_workflow_source({
        "kind": "blueprint_draft", "chapter_id": "ch_1", "blueprint_revision_id": "rev_bp",
        "blueprint_hash": "c" * 64, "base_revision_id": "rev_1",
        "book_revision_id": None, "book_hash": None,
    })
    assert blueprint["book_revision_id"] is None

    for bad in (
        {"kind": "nonsense", "chapter_id": "ch_1", "base_revision_id": "rev"},
        {"kind": "outline_draft", "chapter_id": "ch_1", "run_id": "run_1", "result_hash": "not-hex", "base_revision_id": "rev"},
        {"kind": "outline_draft", "chapter_id": "ch_1", "run_id": "run_1", "result_hash": "a" * 64, "base_revision_id": "rev", "provider": "openai"},
        {"kind": "outline_draft", "chapter_id": "ch_1", "run_id": "run_1", "result_hash": "a" * 64, "base_revision_id": "rev", "authorization_mode": "full"},
        {"kind": "outline_draft", "chapter_id": "ch_1", "run_id": "x" * 300, "result_hash": "a" * 64, "base_revision_id": "rev"},
    ):
        with pytest.raises(WorkflowSourceError):
            validate_author_workflow_source(bad)

    with pytest.raises(WorkflowSourceError):
        validate_author_workflow_source({"kind": "outline_draft", "chapter_id": "ch_1", "run_id": "run_1", "result_hash": "a" * 64, "base_revision_id": "r" * 3000})


def test_result_hash_is_canonical():
    assert workflow_result_hash({"outline": "甲", "extra": 1}) == workflow_result_hash({"extra": 1, "outline": "甲"})
    assert workflow_result_hash({"outline": "甲"}) != workflow_result_hash({"outline": "乙"})


# --- 冻结 ----------------------------------------------------------------------------


def test_freezing_a_candidate_reads_the_server_body_not_client_text(tmp_path):
    store, chapter, _file = _env(tmp_path)
    candidate_hash = _candidate(store, chapter["id"], "cand_1", "候选正文里的那句话。")

    snapshot = freeze_workflow_source(store, tmp_path, {
        "kind": "candidate_review", "chapter_id": chapter["id"], "candidate_id": "cand_1",
        "candidate_hash": candidate_hash, "base_revision_id": chapter["current_revision_id"],
    })

    assert snapshot["source_body"] == "候选正文里的那句话。"
    assert snapshot["source_hash"] == candidate_hash
    assert snapshot["base_body_hash"] == chapter["content_hash"]
    assert snapshot["goals_fingerprint"]
    assert snapshot["schema_version"] == 1

    with pytest.raises(WorkflowSourceStale):
        freeze_workflow_source(store, tmp_path, {
            "kind": "candidate_review", "chapter_id": chapter["id"], "candidate_id": "cand_1",
            "candidate_hash": "f" * 64, "base_revision_id": chapter["current_revision_id"],
        })


def test_freezing_an_outline_requires_success_and_matching_hash(tmp_path):
    store, chapter, _file = _env(tmp_path)
    result_hash = _run(store, chapter["id"], "run_1", outline="选中的那一版提纲")

    snapshot = freeze_workflow_source(store, tmp_path, {
        "kind": "outline_draft", "chapter_id": chapter["id"], "run_id": "run_1",
        "result_hash": result_hash, "base_revision_id": chapter["current_revision_id"],
    })
    assert snapshot["source_outline"] == "选中的那一版提纲"

    _run(store, chapter["id"], "run_failed", outline="失败的提纲", status="failed")
    with pytest.raises(WorkflowSourceUnavailable):
        freeze_workflow_source(store, tmp_path, {
            "kind": "outline_draft", "chapter_id": chapter["id"], "run_id": "run_failed",
            "result_hash": workflow_result_hash({"outline": "失败的提纲"}),
            "base_revision_id": chapter["current_revision_id"],
        })

    with pytest.raises(WorkflowSourceStale):
        freeze_workflow_source(store, tmp_path, {
            "kind": "outline_draft", "chapter_id": chapter["id"], "run_id": "run_1",
            "result_hash": "0" * 64, "base_revision_id": chapter["current_revision_id"],
        })


def test_freezing_a_blueprint_uses_the_adopted_version_only(tmp_path):
    store, chapter, _file = _env(tmp_path)
    current = _adopt_chapter_blueprint(store, chapter["id"])

    snapshot = freeze_workflow_source(store, tmp_path, {
        "kind": "blueprint_draft", "chapter_id": chapter["id"],
        "blueprint_revision_id": current["adopted_revision_id"],
        "blueprint_hash": current["content_hash"],
        "base_revision_id": chapter["current_revision_id"],
        "book_revision_id": current["target_ref"]["book_revision_id"],
        "book_hash": current["target_ref"]["book_hash"],
    })

    assert snapshot["source_blueprint"]["goals"] == [{"id": "goal-1", "text": "采用的目标"}]
    assert snapshot["source_hash"] == current["content_hash"]

    # 工作副本（还没有采用 ID）不能当「按采用蓝图起草」的来源。
    service = store.blueprint_service()
    scope_key = f"chapter:{chapter['id']}"
    working = service.save_draft(
        scope_key=scope_key,
        content={**CHAPTER_CONTENT, "goals": [{"id": "goal-9", "text": "工作副本的目标"}]},
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_working",
    )
    with pytest.raises(WorkflowSourceStale):
        freeze_workflow_source(store, tmp_path, {
            "kind": "blueprint_draft", "chapter_id": chapter["id"],
            "blueprint_revision_id": working["draft_id"],
            "blueprint_hash": working["content_hash"],
            "base_revision_id": chapter["current_revision_id"],
            "book_revision_id": None, "book_hash": None,
        })


# --- 当前性核对 ----------------------------------------------------------------------


def test_assert_current_passes_right_after_freezing_and_fails_after_a_body_change(tmp_path):
    store, chapter, _file = _env(tmp_path)
    result_hash = _run(store, chapter["id"], "run_1")
    snapshot = freeze_workflow_source(store, tmp_path, {
        "kind": "outline_draft", "chapter_id": chapter["id"], "run_id": "run_1",
        "result_hash": result_hash, "base_revision_id": chapter["current_revision_id"],
    })

    assert_workflow_source_current(store, tmp_path, snapshot)

    # 正文前进了一版：来源还在，但它已经不再基于当前正史。
    store.update_chapter(chapter["id"], content_hash="h_body_2", content_length=6)
    with pytest.raises(WorkflowSourceStale):
        assert_workflow_source_current(store, tmp_path, snapshot)


def test_assert_current_never_falls_back_to_a_newer_success(tmp_path):
    store, chapter, _file = _env(tmp_path)
    chosen_hash = _run(store, chapter["id"], "run_o1", outline="O1 提纲")
    snapshot = freeze_workflow_source(store, tmp_path, {
        "kind": "outline_draft", "chapter_id": chapter["id"], "run_id": "run_o1",
        "result_hash": chosen_hash, "base_revision_id": chapter["current_revision_id"],
    })

    # 后来又有一次成功的提纲：作者的来源必须还是 O1。
    _run(store, chapter["id"], "run_o2", outline="O2 提纲")
    assert_workflow_source_current(store, tmp_path, snapshot)
    assert snapshot["source_outline"] == "O1 提纲"
    assert snapshot["source_id"] == "run_o1"


def test_assert_current_fails_when_a_new_blueprint_version_is_adopted(tmp_path):
    store, chapter, _file = _env(tmp_path)
    current = _adopt_chapter_blueprint(store, chapter["id"])
    snapshot = freeze_workflow_source(store, tmp_path, {
        "kind": "blueprint_draft", "chapter_id": chapter["id"],
        "blueprint_revision_id": current["adopted_revision_id"],
        "blueprint_hash": current["content_hash"],
        "base_revision_id": chapter["current_revision_id"],
        "book_revision_id": None, "book_hash": None,
    })
    assert_workflow_source_current(store, tmp_path, snapshot)

    # 作者采用了新的章蓝图版本。
    service = store.blueprint_service()
    scope_key = f"chapter:{chapter['id']}"
    saved = service.save_draft(
        scope_key=scope_key,
        content={**CHAPTER_CONTENT, "goals": [{"id": "goal-2", "text": "新采用的目标"}]},
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_bp_save_2",
    )
    service.adopt(
        draft_id=saved["draft_id"],
        expected_draft_revision=1,
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id="op_bp_adopt_2",
    )

    with pytest.raises(WorkflowSourceStale):
        assert_workflow_source_current(store, tmp_path, snapshot)


def test_a_source_from_another_chapter_or_project_is_unavailable(tmp_path):
    store, chapter, _file = _env(tmp_path)
    other = store.create_chapter(note_path="章节/2.md", title="第二章")
    hash_value = _run(store, chapter["id"], "run_1")

    with pytest.raises(WorkflowSourceUnavailable):
        freeze_workflow_source(store, tmp_path, {
            "kind": "outline_draft", "chapter_id": other["id"], "run_id": "run_1",
            "result_hash": hash_value, "base_revision_id": store.get_chapter(other["id"])["current_revision_id"],
        })

    beta = StoryStateStore(tmp_path, project_id="beta")
    with pytest.raises(WorkflowSourceUnavailable):
        freeze_workflow_source(beta, tmp_path, {
            "kind": "outline_draft", "chapter_id": chapter["id"], "run_id": "run_1",
            "result_hash": hash_value, "base_revision_id": chapter["current_revision_id"],
        })
