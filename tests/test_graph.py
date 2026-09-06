"""Slice 2 测试: 正典实体、关系与图谱 (测试优先)。"""
import json
import threading
import urllib.request

import pytest
from http.server import ThreadingHTTPServer

from server import make_handler
from storyos_legacy import graph_assistant
from storyos_legacy import project_store as ps
from storyos_legacy import story_index as si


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


def test_smart_graph_reports_mentions_and_last_seen(project):
    ps.create_chapter(project, title="初遇", pov="林昭")
    ps.save_chapter(project, "ch-001", title="初遇", pov="林昭",
                    status="done", body="林昭在旧宅遇见阿宁。")
    ps.create_chapter(project, title="回声", pov="林昭")
    ps.save_chapter(project, "ch-002", title="回声", pov="林昭",
                    status="draft", body="阿宁没有回答林昭。顾宁望向窗外。")
    si.add_entity(project, name="林昭", type="character")
    si.add_entity(project, name="顾宁", type="character", aliases=["阿宁"])

    graph = si.graph(project, chapter_no=2)
    lin = next(node for node in graph["nodes"] if node["name"] == "林昭")
    gu = next(node for node in graph["nodes"] if node["name"] == "顾宁")
    assert lin["mention_count"] == 2
    assert gu["mention_count"] == 2
    assert gu["is_mentioned"] is True
    assert gu["last_seen"] == 2


def test_smart_graph_reports_changes_and_insights(project):
    ps.create_chapter(project, title="第一章", pov="林昭")
    ps.save_chapter(project, "ch-001", title="第一章", pov="林昭",
                    status="done", body="林昭来到旧宅，看到红线。")
    ps.create_chapter(project, title="第二章", pov="林昭")
    ps.save_chapter(project, "ch-002", title="第二章", pov="林昭",
                    status="draft", body="林昭与顾宁在旧宅争执，红线仍在。")
    for name, type_ in (("林昭", "character"), ("顾宁", "character"),
                        ("旧宅", "location"), ("红线", "thread")):
        si.add_entity(project, name=name, type=type_)
    si.add_relation(project, from_name="林昭", to_name="顾宁", type="收留",
                    valid_from=1, valid_to=1, source_ref="ch-001#p1")
    si.add_relation(project, from_name="林昭", to_name="顾宁", type="怀疑",
                    valid_from=2, source_ref="ch-002#p1")
    si.add_relation(project, from_name="林昭", to_name="旧宅", type="相关",
                    valid_from=1)

    graph = si.graph(project, chapter_no=2,
                     types={"character", "location", "thread"})
    assert {node["type"] for node in graph["nodes"]} <= {
        "character", "location", "thread"
    }
    assert any(edge["type"] == "怀疑" for edge in graph["edges"])
    assert any(edge["type"] == "收留" for edge in graph["changes"]["ended"])
    assert any(item["from"] == "林昭" and item["to"] == "顾宁"
               for item in graph["changes"]["changed"])
    kinds = {item["kind"] for item in graph["insights"]}
    assert "unreferenced_relation" in kinds
    assert "stalled_thread" in kinds


def test_graph_endpoint_forwards_hops_and_types(project):
    si.add_entity(project, name="林昭", type="character")
    si.add_entity(project, name="顾宁", type="character")
    si.add_entity(project, name="旧宅", type="location")
    si.add_relation(project, from_name="林昭", to_name="顾宁", type="怀疑",
                    valid_from=1, source_ref="ch-001#p1")
    si.add_relation(project, from_name="顾宁", to_name="旧宅", type="藏身",
                    valid_from=1, source_ref="ch-001#p2")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(project, True))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        url = (f"http://127.0.0.1:{httpd.server_port}/api/graph?"
               "chapter=1&focus=%E6%9E%97%E6%98%AD&hops=0&types=character")
        with urllib.request.urlopen(url) as response:
            payload = json.loads(response.read().decode("utf-8"))
        assert {node["name"] for node in payload["nodes"]} == {"林昭"}
        assert payload["edges"] == []
    finally:
        httpd.shutdown()
        thread.join(timeout=2)


def test_smart_graph_exposes_evidence_levels_and_alias_only_touchpoints(project):
    ps.create_chapter(project, title="别名与证据", pov="林昭")
    ps.save_chapter(project, "ch-001", title="别名与证据", pov="林昭",
                    status="draft", body="阿宁看着林昭，没有说话。")
    si.add_entity(project, name="林昭", type="character")
    si.add_entity(project, name="顾宁", type="character", aliases=["阿宁"])
    si.add_relation(project, from_name="林昭", to_name="顾宁", type="怀疑",
                    valid_from=1, source_ref="ch-001#p1")
    si.add_relation(project, from_name="林昭", to_name="顾宁", type="怀疑",
                    valid_from=1, source_ref="ch-001#p3")
    si.add_relation(project, from_name="顾宁", to_name="林昭", type="相关",
                    valid_from=1)

    graph = si.graph(project, chapter_no=1)
    supported = next(edge for edge in graph["edges"] if edge["type"] == "怀疑")
    unreferenced = next(edge for edge in graph["edges"] if edge["type"] == "相关")
    ning = next(node for node in graph["nodes"] if node["name"] == "顾宁")

    assert supported["evidence_count"] == 2
    assert supported["source_count"] == 2
    assert supported["source_refs"] == ["ch-001#p1", "ch-001#p3"]
    assert supported["evidence_status"] == "strong"
    assert unreferenced["source_count"] == 0
    assert unreferenced["evidence_status"] == "unreferenced"
    assert ning["alias_mentions"] == ["阿宁"]
    assert any(item["kind"] == "alias_only_touchpoint" for item in graph["insights"])


def test_graph_question_answers_current_relationships_with_evidence(project):
    si.add_entity(project, name="林昭", type="character")
    si.add_entity(project, name="顾宁", type="character", aliases=["阿宁"])
    si.add_relation(project, from_name="林昭", to_name="顾宁", type="怀疑",
                    valid_from=1, source_ref="ch-001#p2")

    result = graph_assistant.answer_question(
        project, chapter_no=1, question="林昭和阿宁是什么关系？")

    assert result["ok"] is True
    assert "怀疑" in result["answer"]
    assert "ch-001#p2" in result["answer"]
    assert result["entities"] == ["林昭", "顾宁"]


def test_graph_question_explains_missing_entities(project):
    result = graph_assistant.answer_question(
        project, chapter_no=1, question="这两个人什么时候见面？")

    assert result["ok"] is False
    assert "正典实体" in result["answer"]


def test_thread_tracker_keeps_historical_threads_visible(project):
    ps.create_chapter(project, title="第一章", pov="林昭")
    ps.save_chapter(project, "ch-001", title="第一章", pov="林昭",
                    status="done", body="林昭发现红线。")
    ps.create_chapter(project, title="第二章", pov="林昭")
    ps.save_chapter(project, "ch-002", title="第二章", pov="林昭",
                    status="draft", body="林昭走进旧宅。")
    si.add_entity(project, name="红线", type="thread")
    si.add_entity(project, name="旧信", type="thread")

    tracker = si.thread_tracker(project, chapter_no=2)

    red = next(item for item in tracker if item["name"] == "红线")
    letter = next(item for item in tracker if item["name"] == "旧信")
    assert red["last_seen"] == 1
    assert red["is_mentioned"] is False
    assert letter["last_seen"] is None
