"""章节在图上是孤岛：它的视角人物与出场人物从来没有变成边。

真实 vault 上 10 章全部有 `pov_entity_id`、3 章有出场人物（合计 9 个引用），
而 `build_story_graph` 只画关系、事实和故事线 —— 于是 6 章在画布上没有一根线，
点开显示「关联总数 0」。这一组判据把"章节也是正典里的连接"钉住。
"""

from __future__ import annotations

from backend.story_state import StoryStateStore


def _store(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    shen = store.create_entity(kind="character", name="示例人物")
    lin = store.create_entity(kind="character", name="甲示例")
    chapter = store.create_chapter(
        note_path="chapters/one.md",
        title="第一章",
        status="drafting",
        pov_entity_id=shen["id"],
        participant_entity_ids=[lin["id"]],
    )
    return store, {"shen": shen["id"], "lin": lin["id"], "chapter": chapter["id"]}


def _edges(store, chapter_id: str):
    graph = store.story_graph()
    return [edge for edge in graph["edges"] if edge["source"] == chapter_id or edge["target"] == chapter_id]


def test_a_chapter_is_linked_to_its_pov_entity(tmp_path):
    store, ids = _store(tmp_path)

    edges = _edges(store, ids["chapter"])

    pov = [edge for edge in edges if edge["target"] == ids["shen"]]
    assert len(pov) == 1
    assert pov[0]["source"] == ids["chapter"]
    assert pov[0]["label"] == "视角人物"
    assert pov[0]["family"] == "chapter"


def test_a_chapter_is_linked_to_its_participants(tmp_path):
    store, ids = _store(tmp_path)

    edges = _edges(store, ids["chapter"])

    got = [edge for edge in edges if edge["target"] == ids["lin"]]
    assert len(got) == 1
    assert got[0]["label"] == "出场"


def test_the_pov_entity_is_not_drawn_twice(tmp_path):
    """视角人物同时在出场名单里时，只画一条边。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    shen = store.create_entity(kind="character", name="示例人物")
    chapter = store.create_chapter(
        note_path="chapters/one.md",
        title="第一章",
        status="drafting",
        pov_entity_id=shen["id"],
        participant_entity_ids=[shen["id"]],
    )

    edges = [edge for edge in _edges(store, chapter["id"]) if edge["target"] == shen["id"]]

    assert len(edges) == 1


def test_a_chapter_without_pov_or_participants_adds_no_edge(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = store.create_chapter(note_path="chapters/one.md", title="第一章", status="planned")

    assert _edges(store, chapter["id"]) == []
