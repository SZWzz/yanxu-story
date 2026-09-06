"""Slice 4 测试: 连续性审查。"""
import pytest

from storyos_legacy import project_store as ps
from storyos_legacy import story_index as si
from storyos_legacy import auditor


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.delenv("STORYOS_API_KEY", raising=False)
    root = tmp_path / "my-novel"
    ps.create_project(root)
    ps.create_chapter(root, title="雨夜来客", pov="林昭")
    ps.save_chapter(root, "ch-001", title="雨夜来客", pov="林昭", status="draft",
                    body="顾宁的右臂缠着绷带。他听说她是皇族, 不动声色。")
    si.add_entity(root, name="林昭", type="character")
    si.add_entity(root, name="顾宁", type="character")
    return root


def test_fact_conflict_detected(project):
    """事实冲突可以被发现: 顾宁左臂 vs 右臂同时有效。"""
    si.add_fact(project, subject="顾宁", predicate="受伤部位", object="左臂",
                valid_from=1, source_ref="ch-001#p4", status="canon")
    si.add_fact(project, subject="顾宁", predicate="受伤部位", object="右臂",
                valid_from=1, source_ref="ch-001#p9", status="canon")
    report = auditor.audit(project, chapter_id="ch-001", use_llm=False)
    conflicts = [f for f in report["findings"] if f["finding_type"] == "fact_conflict"]
    assert len(conflicts) == 1
    assert conflicts[0]["severity"] == "error"
    assert len(conflicts[0]["canon_refs"]) == 2


def test_knowledge_violation_detected(project):
    """未知角色秘密泄露可以被发现: 林昭第 24 章才知道顾宁是皇族。"""
    si.add_fact(project, subject="顾宁", predicate="真实身份", object="皇族",
                valid_from=1, source_ref="setup", status="canon",
                known_by=["顾宁"], learned_at=24)
    report = auditor.audit(project, chapter_id="ch-001", use_llm=False)
    leaks = [f for f in report["findings"] if f["finding_type"] == "knowledge_violation"]
    assert len(leaks) == 1
    assert "皇族" in leaks[0]["message"]
    assert leaks[0]["source_span"]  # 含正文证据片段


def test_dismiss_intent_suppresses_repeat(project):
    """作者标记「有意」后, 同一问题不再重复报警。"""
    si.add_fact(project, subject="顾宁", predicate="真实身份", object="皇族",
                valid_from=1, status="canon", known_by=["顾宁"], learned_at=24)
    r1 = auditor.audit(project, chapter_id="ch-001", use_llm=False)
    leak = next(f for f in r1["findings"] if f["finding_type"] == "knowledge_violation")

    auditor.dismiss(project, rule_key=leak["rule_key"], scope="intent")

    r2 = auditor.audit(project, chapter_id="ch-001", use_llm=False)
    assert not [f for f in r2["findings"] if f["finding_type"] == "knowledge_violation"]
    assert r2["suppressed"] >= 1


def test_dead_character_and_pov(project):
    si.add_fact(project, subject="沈铎", predicate="状态", object="死亡",
                valid_from=2, status="canon")
    ps.create_chapter(project, title="旧友", pov="无名氏")
    ps.save_chapter(project, "ch-002", title="旧友", pov="无名氏", status="draft",
                    body="沈铎推门而入。")
    report = auditor.audit(project, chapter_id="ch-002", use_llm=False)
    types = {f["finding_type"] for f in report["findings"]}
    assert "dead_character" in types
    assert "pov_missing" in types
    # 每条 finding 都带章节归属所需字段
    for f in report["findings"]:
        assert f["rule_key"] and f["suggestion"]
    assert report["chapter_id"] == "ch-002"
