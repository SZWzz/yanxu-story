"""图谱搜索只认节点标题：别名与简介里的词搜不到。

真实 vault 里 47 份资料共 6KB 摘要、别名全为空 —— 但作者给人物起过别名、
简介里写过"灯座夹层"这类关键物件，搜不到就等于图上没有。
"""

from __future__ import annotations

from backend.story_state import StoryStateStore


def _store(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    shen = store.create_entity(
        kind="character",
        name="示例人物",
        summary="守灯人，右手有旧伤。",
        aliases=["示例人物", "示例别名"],
    )
    chapter = store.create_chapter(note_path="chapters/one.md", title="第一章", status="drafting")
    return store, {"shen": shen["id"], "chapter": chapter["id"]}


def test_an_entity_node_carries_aliases_and_summary(tmp_path):
    store, ids = _store(tmp_path)

    node = next(item for item in store.story_graph()["nodes"] if item["id"] == ids["shen"])

    assert node["aliases"] == ["示例人物", "示例别名"]
    assert node["summary"] == "守灯人，右手有旧伤。"


def test_a_chapter_node_does_not_pretend_to_have_aliases(tmp_path):
    store, ids = _store(tmp_path)

    node = next(item for item in store.story_graph()["nodes"] if item["id"] == ids["chapter"])

    assert "aliases" not in node
    assert "summary" not in node
