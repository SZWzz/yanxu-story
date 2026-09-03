"""Slice 2 测试: 正典实体、关系与图谱 (测试优先)。"""
import pytest

from storyos import project_store as ps
from storyos import story_index as si


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "my-novel"
    ps.create_project(root, title="测试小说")
    return root


def test_entities_and_relations_appear_in_graph(project):
    """新增人物和关系后, 图谱应返回节点和边。"""
    si.add_entity(project, name="林昭", type="character", definition="主角")
    si.add_entity(project, name="顾宁", type="character", definition="雨夜来客")
    si.add_relation(project, from_name="林昭", to_name="顾宁", type="怀疑",
                    valid_from=1, source_ref="ch-001#p2")

    g = si.graph(project, chapter_no=1)
    names = {n["name"] for n in g["nodes"]}
    assert {"林昭", "顾宁"} <= names
    assert any(e["from"] == "林昭" and e["to"] == "顾宁" and e["type"] == "怀疑"
               for e in g["edges"])


def test_expired_relations_filtered_by_chapter(project):
    """按章节过滤关系时, 未生效/已失效关系不应出现。"""
    si.add_entity(project, name="林昭", type="character")
    si.add_entity(project, name="顾宁", type="character")
    si.add_entity(project, name="沈铎", type="character")
    # 第 12 章才生效
    si.add_relation(project, from_name="林昭", to_name="顾宁", type="怀疑",
                    valid_from=12, source_ref="ch-012#p8")
    # 第 2 章生效, 第 5 章失效
    si.add_relation(project, from_name="林昭", to_name="沈铎", type="同盟",
                    valid_from=2, valid_to=5, source_ref="ch-002#p1")

    g3 = si.graph(project, chapter_no=3)
    assert [(e["from"], e["to"], e["type"]) for e in g3["edges"]] == [("林昭", "沈铎", "同盟")]

    g1 = si.graph(project, chapter_no=1)
    assert g1["edges"] == []

    g12 = si.graph(project, chapter_no=12)
    types = {(e["from"], e["to"], e["type"]) for e in g12["edges"]}
    assert ("林昭", "顾宁", "怀疑") in types
    assert ("林昭", "沈铎", "同盟") not in types


def test_focus_two_hops_and_source_ref(project):
    """focus 图谱默认展开 2 跳; 节点可返回 source_ref。"""
    for name in ("林昭", "顾宁", "沈铎", "路人甲"):
        si.add_entity(project, name=name, type="character")
    si.add_relation(project, from_name="林昭", to_name="顾宁", type="怀疑",
                    valid_from=1, source_ref="ch-001#p2")
    si.add_relation(project, from_name="顾宁", to_name="沈铎", type="效忠",
                    valid_from=1, source_ref="ch-004#p3")
    si.add_relation(project, from_name="沈铎", to_name="路人甲", type="指使",
                    valid_from=1, source_ref="ch-006#p1")

    g = si.graph(project, chapter_no=1, focus="林昭", hops=2)
    names = {n["name"] for n in g["nodes"]}
    assert "林昭" in names and "顾宁" in names and "沈铎" in names
    assert "路人甲" not in names  # 3 跳之外

    node = next(n for n in g["nodes"] if n["name"] == "顾宁")
    refs = {e["source_ref"] for e in g["edges"]
            if node["name"] in (e["from"], e["to"])}
    assert "ch-001#p2" in refs


def test_bigram_search_finds_chapter_content(project):
    """按字 bigram 倒排: 中文正文与正典定义可检索 (增强点 1)。"""
    ps.create_chapter(project, title="雨夜来客", pov="林昭")
    ps.save_chapter(project, "ch-001", title="雨夜来客", pov="林昭",
                    status="draft", body="桌上放着一张旧照片, 边角已经烧焦。")
    si.add_entity(project, name="旧照片", type="item", definition="顾宁留下的旧照片")

    hits = si.search(project, "旧照片")
    sources = {h["source"] for h in hits}
    assert any("ch-001" in s for s in sources)
    assert any("entity" in s for s in sources)

    assert si.search(project, "不存在的词xy") == []


def test_duplicate_entity_rejected(project):
    si.add_entity(project, name="林昭", type="character")
    with pytest.raises(si.CanonError):
        si.add_entity(project, name="林昭", type="character")
