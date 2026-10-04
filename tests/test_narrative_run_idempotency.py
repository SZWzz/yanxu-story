"""同一 request 的 replay，与「同一把 key 换内容」的拒绝（B10）。

`create_run` 的 `idempotency_key` 不是「找到旧行就返回」：先按**原始 request 指纹** replay，
这样源/章节后来变了也不会拿变化后的来源另造一个 run；同一把 key 换参数必须明确 409。
"""

from __future__ import annotations

import pytest

from backend.story_narrative import NarrativeError, NarrativeStore
from backend.story_state import StoryStateStore
from backend.story_workflow_sources import freeze_workflow_source


def _env(tmp_path, project_id: str = "alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id.title())
    (tmp_path / "章节").mkdir(exist_ok=True)
    (tmp_path / "章节" / "1.md").write_text("章节正文。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    store.update_chapter(chapter["id"], content_hash="h_body_1", content_length=6)
    return store, store.get_chapter(chapter["id"])


def _adopt(store, chapter_id: str, goals_text: str, suffix: str) -> dict:
    service = store.blueprint_service()
    scope_key = f"chapter:{chapter_id}"
    current = service.current(scope_key)
    saved = service.save_draft(
        scope_key=scope_key,
        content={
            "kind": "chapter",
            "title": "第一章",
            "goals": [{"id": "goal-1", "text": goals_text}],
        },
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id=f"op_save_{suffix}",
    )
    service.adopt(
        draft_id=saved["draft_id"],
        expected_draft_revision=saved["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id=f"op_adopt_{suffix}",
    )
    return service.current(scope_key)


def _source_snapshot(store, chapter: dict, adopted: dict, tmp_path):
    return freeze_workflow_source(
        store,
        tmp_path,
        {
            "kind": "blueprint_draft",
            "chapter_id": chapter["id"],
            "blueprint_revision_id": adopted["adopted_revision_id"],
            "blueprint_hash": adopted["content_hash"],
            "base_revision_id": chapter["current_revision_id"],
            "book_revision_id": adopted["target_ref"]["book_revision_id"],
            "book_hash": adopted["target_ref"]["book_hash"],
        },
    )


def _run_count(store, chapter_id: str, kind: str) -> int:
    with store._connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS n FROM narrative_runs WHERE project_id = ? AND chapter_id = ? AND kind = ?",
            (store.project_id, chapter_id, kind),
        ).fetchone()
    return int(row["n"])


def test_the_same_request_replays_the_original_run_even_after_its_source_moved(tmp_path):
    store, chapter = _env(tmp_path)
    adopted = _adopt(store, chapter["id"], "第一版目标", "1")
    snapshot = _source_snapshot(store, chapter, adopted, tmp_path)
    narrative = NarrativeStore(store)
    args = {
        "chapter_id": chapter["id"],
        "kind": "draft",
        "author_instruction": "照这一版写",
        "workflow_source": snapshot,
        "idempotency_key": "tool-call-1",
    }
    first = narrative.create_run(**args)

    # 作者随后采用了另一版：冻结的那份来源此刻已经是「过期来源」。
    _adopt(store, chapter["id"], "第二版目标", "2")

    second = narrative.create_run(**args)

    # replay 的是**原始指纹**，不是拿变化后的来源再造一个 run。
    assert second["id"] == first["id"]
    assert _run_count(store, chapter["id"], "draft") == 1


def test_the_same_key_with_different_choices_is_refused(tmp_path):
    store, chapter = _env(tmp_path)
    narrative = NarrativeStore(store)
    narrative.create_run(chapter_id=chapter["id"], kind="draft", idempotency_key="tool-call-2")

    with pytest.raises(NarrativeError) as caught:
        narrative.create_run(
            chapter_id=chapter["id"],
            kind="draft",
            idempotency_key="tool-call-2",
            author_instruction="换一句要求",
        )

    assert getattr(caught.value, "code", None) == "narrative_idempotency_conflict"
    assert _run_count(store, chapter["id"], "draft") == 1


def test_a_request_without_a_key_still_makes_a_new_run_when_the_source_moved(tmp_path):
    store, chapter = _env(tmp_path)
    narrative = NarrativeStore(store)
    first = narrative.create_run(chapter_id=chapter["id"], kind="draft")
    store.update_chapter(chapter["id"], content_hash="h_body_3", content_length=6)

    second = narrative.create_run(chapter_id=chapter["id"], kind="draft")

    assert second["id"] != first["id"]
    assert _run_count(store, chapter["id"], "draft") == 2
