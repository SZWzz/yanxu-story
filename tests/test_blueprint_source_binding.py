"""按采用蓝图起草：只用采用版本，工作副本与被替换的旧版本都不进 prompt（B10）。"""

from __future__ import annotations

import json

import pytest

from backend.story_narrative import NarrativeStore
from backend.story_state import StoryStateStore
from backend.story_workflow_sources import (
    WorkflowSourceStale,
    assert_workflow_source_current,
    freeze_workflow_source,
)

CHAPTER_CONTENT = {"kind": "chapter", "title": "第一章", "goals": [{"id": "goal-1", "text": "采用的目标"}]}
WORKING_COPY_TEXT = "尚未采用的工作副本内容"


def _env(tmp_path, project_id: str = "alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id.title())
    (tmp_path / "章节").mkdir(exist_ok=True)
    (tmp_path / "章节" / "1.md").write_text("章节正文。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    store.update_chapter(chapter["id"], content_hash="h_body_1", content_length=6)
    return store, store.get_chapter(chapter["id"])


def _adopt(store, chapter_id: str, *, goals_text: str = "采用的目标", notes: str = "") -> dict:
    service = store.blueprint_service()
    scope_key = f"chapter:{chapter_id}"
    current = service.current(scope_key)
    saved = service.save_draft(
        scope_key=scope_key,
        content={**CHAPTER_CONTENT, "author_notes": notes, "goals": [{"id": "goal-1", "text": goals_text}]},
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id=f"op_save_{goals_text}",
    )
    service.adopt(
        draft_id=saved["draft_id"],
        expected_draft_revision=1,
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id=f"op_adopt_{goals_text}",
    )
    return service.current(scope_key)


def _ref(chapter: dict, current: dict) -> dict:
    return {
        "kind": "blueprint_draft",
        "chapter_id": chapter["id"],
        "blueprint_revision_id": current["adopted_revision_id"],
        "blueprint_hash": current["content_hash"],
        "base_revision_id": chapter["current_revision_id"],
        "book_revision_id": current["target_ref"]["book_revision_id"],
        "book_hash": current["target_ref"]["book_hash"],
    }


def _prompt(store, run: dict) -> dict:
    with store._connect() as connection:
        row = connection.execute(
            "SELECT input_json FROM story_jobs WHERE id = ? AND project_id = ?",
            (run["job_id"], store.project_id),
        ).fetchone()
    return json.loads(json.loads(row["input_json"])["prompt"])


def test_only_the_adopted_version_reaches_the_prompt(tmp_path):
    store, chapter = _env(tmp_path)
    adopted = _adopt(store, chapter["id"])
    # 一份没有被采用的工作副本，带着只应存在作者本地的文字。
    store.blueprint_service().save_draft(
        scope_key=f"chapter:{chapter['id']}",
        content={**CHAPTER_CONTENT, "author_notes": WORKING_COPY_TEXT},
        base_content_hash=adopted["content_hash"],
        base_adopted_revision_id=adopted["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_working_copy",
    )

    snapshot = freeze_workflow_source(store, tmp_path, _ref(chapter, adopted))
    run = NarrativeStore(store).create_run(chapter_id=chapter["id"], kind="draft", workflow_source=snapshot)

    prompt = _prompt(store, run)
    payload = json.dumps(prompt, ensure_ascii=False)
    assert prompt["workflow_source"]["hash"] == adopted["content_hash"]
    assert prompt["workflow_source"]["plan_layers"]["chapter_adopted_blueprint"]["goals"] == [
        {"id": "goal-1", "text": "采用的目标"}
    ]
    assert WORKING_COPY_TEXT not in payload


def test_a_superseded_blueprint_version_cannot_be_used_as_a_live_source(tmp_path):
    store, chapter = _env(tmp_path)
    first = _adopt(store, chapter["id"], goals_text="第一版目标")
    snapshot = freeze_workflow_source(store, tmp_path, _ref(chapter, first))
    assert_workflow_source_current(store, tmp_path, snapshot)

    # 作者采用了第二版：旧的冻结来源必须失效，而不是接着用「上一次采用的」。
    second = _adopt(store, chapter["id"], goals_text="第二版目标")
    assert second["adopted_revision_id"] != first["adopted_revision_id"]
    with pytest.raises(WorkflowSourceStale):
        assert_workflow_source_current(store, tmp_path, snapshot)

    # 旧版本本身仍然可读（历史不会被改写），只是不能再当当前来源。
    assert store.blueprint_service().revision(first["adopted_revision_id"])["content"]["goals"] == [
        {"id": "goal-1", "text": "第一版目标"}
    ]


def test_a_working_copy_without_an_adopted_id_is_refused_as_a_source(tmp_path):
    store, chapter = _env(tmp_path)
    adopted = _adopt(store, chapter["id"])
    working = store.blueprint_service().save_draft(
        scope_key=f"chapter:{chapter['id']}",
        content={**CHAPTER_CONTENT, "author_notes": WORKING_COPY_TEXT},
        base_content_hash=adopted["content_hash"],
        base_adopted_revision_id=adopted["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_working_copy_2",
    )

    with pytest.raises(WorkflowSourceStale):
        freeze_workflow_source(store, tmp_path, {
            "kind": "blueprint_draft",
            "chapter_id": chapter["id"],
            "blueprint_revision_id": working["draft_id"],
            "blueprint_hash": working["content_hash"],
            "base_revision_id": chapter["current_revision_id"],
            "book_revision_id": None,
            "book_hash": None,
        })
