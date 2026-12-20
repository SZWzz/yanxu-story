"""角色出场统计（2026-11-24 创作者缺失功能 5）。

审计发现：`entities` 表**无 chapter 列**。角色出场只能经三条来源推断：
`relationship_episodes` → `story_positions.chapter_id`、`story_cognitions`、
`story_threads.chapter_ids`。

判据钉的是**证据强度**：不能把「关系存在」当成「确定出场」——
一条关系可能只在设定里存在，正文没写。所以每条出场必须带 `via` 标注来源。
"""

from __future__ import annotations

from backend.story_appearances import entity_appearances
from backend.story_state import StoryStateStore


def make_store(tmp_path):
    return StoryStateStore(tmp_path, project_id="alpha")


def make_chapter(store, title="第一章"):
    return store.create_chapter(note_path=f"{title}.md", title=title, status="completed")


def test_an_entity_with_no_evidence_has_no_appearances(tmp_path):
    store = make_store(tmp_path)
    entity = store.create_entity(kind="character", name="林九")
    result = entity_appearances(store, entity["id"])
    assert result["chapters"] == []
    assert result["total"] == 0


def test_a_relationship_episode_places_the_entity_in_a_chapter(tmp_path):
    store = make_store(tmp_path)
    chapter = make_chapter(store)
    position = store.create_position(label="第一幕", ordinal=10, chapter_id=chapter["id"])
    first = store.create_entity(kind="character", name="林九")
    second = store.create_entity(kind="character", name="示例人物二")
    relationship = store.create_relationship(
        source_entity_id=first["id"], target_entity_id=second["id"], relation_type="friend",
    )
    store.add_relationship_episode(
        relationship["id"], status="active", start_position_id=position["id"], occurrence="occurred",
    )

    result = entity_appearances(store, first["id"])
    assert result["total"] == 1
    assert result["chapters"][0]["chapter_id"] == chapter["id"]
    assert result["chapters"][0]["via"] == ["relationship"]


def test_a_cognition_row_places_the_entity_in_a_chapter(tmp_path):
    store = make_store(tmp_path)
    chapter = make_chapter(store)
    entity = store.create_entity(kind="character", name="林九")
    store.record_cognition(
        knower_entity_id=entity["id"], record_type="chapter", record_id=chapter["id"],
        stance="knows", content="知道这一章的事",
    )

    result = entity_appearances(store, entity["id"])
    assert result["total"] == 1
    assert result["chapters"][0]["via"] == ["cognition"]


def test_a_thread_places_the_entity_in_its_chapters(tmp_path):
    store = make_store(tmp_path)
    chapter = make_chapter(store)
    entity = store.create_entity(kind="character", name="林九")
    store.create_thread(title="那封信", entity_ids=[entity["id"]], chapter_ids=[chapter["id"]])

    result = entity_appearances(store, entity["id"])
    assert result["total"] == 1
    assert result["chapters"][0]["via"] == ["thread"]


def test_the_same_chapter_from_two_sources_is_merged_with_both_vias(tmp_path):
    """同一章经两条来源命中时合并成一行，`via` 记全部来源 —— 不重复计数。"""
    store = make_store(tmp_path)
    chapter = make_chapter(store)
    entity = store.create_entity(kind="character", name="林九")
    store.record_cognition(
        knower_entity_id=entity["id"], record_type="chapter", record_id=chapter["id"],
        stance="knows", content="知道",
    )
    store.create_thread(title="那封信", entity_ids=[entity["id"]], chapter_ids=[chapter["id"]])

    result = entity_appearances(store, entity["id"])
    assert result["total"] == 1, "同一章不该算两次"
    assert set(result["chapters"][0]["via"]) == {"cognition", "thread"}


def test_chapters_are_ordered_by_their_position_ordinal(tmp_path):
    store = make_store(tmp_path)
    first_chapter = make_chapter(store, "第一章")
    second_chapter = make_chapter(store, "第二章")
    entity = store.create_entity(kind="character", name="林九")
    # 故意先登记第二章
    store.record_cognition(
        knower_entity_id=entity["id"], record_type="chapter", record_id=second_chapter["id"],
        stance="knows", content="",
    )
    store.record_cognition(
        knower_entity_id=entity["id"], record_type="chapter", record_id=first_chapter["id"],
        stance="knows", content="",
    )

    result = entity_appearances(store, entity["id"])
    assert [row["chapter_id"] for row in result["chapters"]] == [first_chapter["id"], second_chapter["id"]]


def test_an_unknown_entity_is_refused(tmp_path):
    store = make_store(tmp_path)
    result = entity_appearances(store, "ent_missing")
    assert result["chapters"] == []
    assert result["total"] == 0
