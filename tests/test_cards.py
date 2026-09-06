"""Slice 3 测试: 候选卡 (演示模式下运行, 不依赖真实模型)。"""
import pytest

from storyos_legacy import project_store as ps
from storyos_legacy import story_index as si
from storyos_legacy import cards


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.delenv("STORYOS_API_KEY", raising=False)  # 强制演示模式
    root = tmp_path / "my-novel"
    ps.create_project(root)
    ps.create_chapter(root, title="雨夜来客", pov="林昭")
    ps.create_chapter(root, title="试探", pov="林昭")
    return root


def _gen(project):
    return cards.generate_cards(
        project, chapter_id="ch-002", pov="林昭",
        objective="发现顾宁隐瞒身份", forbidden=["林昭不能知道顾宁是皇族"], count=3)


def test_cards_share_same_context(project):
    """同一 canon_snapshot 和 contract_hash 生成的 3 张卡必须绑定同一上下文。"""
    result = _gen(project)
    assert len(result["cards"]) == 3
    ctx = {(c["canon_snapshot"], c["contract_hash"]) for c in result["cards"]}
    assert len(ctx) == 1
    assert all(c["status"] == "candidate" for c in result["cards"])
    assert all(c["demo"] for c in result["cards"])  # 演示模式明确标记


def test_partial_apply_does_not_touch_canon(project):
    """选择「局部采用」不能自动改变正典。"""
    before_facts = si.list_facts(project)
    before_rels = si.list_relations(project)
    card = _gen(project)["cards"][0]

    cards.card_action(project, card_id=card["id"], action="partially_applied")

    assert si.list_facts(project) == before_facts
    assert si.list_relations(project) == before_rels
    assert cards.list_cards(project)[0]["status"] == "partially_applied"


def test_candidate_stays_candidate_until_action(project):
    """选择「提交」前候选仍处于 candidate。"""
    result = _gen(project)
    assert all(c["status"] == "candidate" for c in cards.list_cards(project))
    # 重复流转被拒绝
    cards.card_action(project, card_id=result["cards"][0]["id"], action="accepted")
    with pytest.raises(cards.CardError):
        cards.card_action(project, card_id=result["cards"][0]["id"], action="rejected")
    with pytest.raises(cards.CardError):
        cards.card_action(project, card_id=result["cards"][0]["id"], action="bogus")


def test_draft_scene_demo(project):
    card = _gen(project)["cards"][0]
    out = cards.draft_scene(project, card_id=card["id"])
    assert out["demo"] and "演示" in out["draft"]
