"""Verify the same saved invitation governs the initial roster and later opt-in check."""
from types import SimpleNamespace

import pytest

from backend import agent_creative_team as team

AUTO = {"mode": "auto"}
WINTER = {"name": "晚风", "agent_id": "winter", "specialties": ["人物"]}
ROLES = [{"name": "plot", "description": "悬疑"}]
CTX = SimpleNamespace(turn_id="t", session_id="s")


def _store(prompt, pref=AUTO, refs=()):
    turn = {"session_id": "s", "prompt": prompt, "context": {"creative_team": pref, "mentioned_references": refs}}
    return SimpleNamespace(
        get_turn=lambda _: turn,
        list_session_subagent_definitions=lambda _: ROLES,
        story_store=SimpleNamespace(get_chapter=lambda key: {"title": key}),
    )


@pytest.mark.parametrize("prompt", [
    "请@去AI味专家和@文风一致性检查专家分别看本章。",
    "@去 AI 味专家和文风一致性检查专家一起看看。",
    "请去AI味专家和文风一致性检查专家各看一处。",
    "请去 ai 味专家、＠文风一致性检查专家先核对原文。",
])
def test_chained_prose_invites_preserve_order_and_one_slot_each(prompt):
    result = team.choose_team(AUTO, prompt, [], [], "")
    assert [row["subagent_type"] for row in result] == ["expert_deai", "expert_style_consistency"]


@pytest.mark.parametrize("prompt", ["不要请@晚风 看人物。", "请不要让晚风看看。", "别叫晚风来分析。", "不要 @晚风"])
def test_negative_invitation_cannot_be_manual_opt_in(prompt):
    manual = [{**WINTER, "auto_participate": False}]
    assert team.explicit_agent_ids(_store(prompt), CTX, manual) == set()
    assert not team.choose_team(AUTO, prompt, manual, [], "")


def test_declining_one_reviewer_keeps_another_explicit_invitation():
    rows = team.choose_team(AUTO, "别邀请去 AI 味专家，请文风一致性检查专家看看。", [], [], "")
    assert [row["subagent_type"] for row in rows] == ["expert_style_consistency"]


def test_automatic_fill_avoids_declined_custom_session_and_prose_invitees():
    text = "不要请@晚风、plot和去 AI 味专家，请三位专家看看AI味、人物和悬疑。"
    rows = team.choose_team(AUTO, text, [WINTER], ROLES, "")
    assert len(rows) == 3
    assert all(not row["custom_agent_id"] and not row["subagent_type"] for row in rows)


def test_repeated_selection_of_negated_member_fails_closed():
    with pytest.raises(ValueError, match="排除"):
        team.choose_team({"mode": "selected", "subagent_types": ["expert_deai"]},
                         "别请去AI味专家。", [], [], "")


@pytest.mark.parametrize("prompt", ["不用请两位专家，我只想讨论。", "不必分别推演。", "这次不要多位助手。"])
def test_declining_a_group_does_not_itself_request_one(prompt):
    assert not team.choose_team(AUTO, prompt, [], [], "")


def test_prose_role_does_not_spend_two_focus_slots_or_hide_other_requested_topics():
    rows = team.choose_team(AUTO, "请两位专家看文风一致性和人物动机。", [WINTER], [], "")
    assert rows[0]["subagent_type"] == "expert_style_consistency"
    assert rows[1]["custom_agent_id"] == "winter" and "人物" in rows[1]["focus"]
    rows = team.choose_team(AUTO, "请@晚风 和 @去 AI 味专家 看看人物与套话。", [WINTER], [], "")
    assert "人物" in rows[0]["focus"] and "套话" in rows[1]["focus"]
    rows = team.choose_team(AUTO, "请两位专家看时间线和文风一致性。", [], [], "")
    assert [row["role"] for row in rows] == ["文风一致性检查专家", "衔接顾问"]


def test_specific_references_remove_material_not_invitation_or_opt_out():
    refs = [{"kind": "chapter", "source_id": "chapter:第二章 夜航记", "label": "第二章 夜航记"}]
    turn = _store("以@第二章 夜航记作为样章，请@晚风 和@去AI味专家 一起看。", refs=refs)
    route = team.collaboration_prompt(turn.story_store, turn.get_turn("t"))
    assert [row["role"] for row in team.choose_team(AUTO, route, [WINTER], [], "")] == ["晚风", "去 AI 味专家"]
    refs = [{"kind": "chapter", "source_id": "chapter:晚风", "label": "晚风"}]
    turn = _store("别请@晚风 和@去AI味专家 一起看。", refs=refs)
    assert ("agent", "winter") not in team.declined_invitees(turn, CTX, [WINTER])


def test_declines_are_conservative_on_ambiguity_and_do_not_consume_quoted_material():
    agents = [WINTER, {**WINTER, "agent_id": "other"}]
    prefs = {"mode": "auto", "exclude_agent_ids": ["optout"]}
    prompt = "别请@晚风、plot和去 aI 味专家，@未知 另说。原文「不要请文风一致性检查专家」。"
    assert team.declined_invitees(_store(prompt, prefs), CTX, agents) == {
        ("agent", "winter"), ("agent", "other"), ("agent", "optout"),
        ("session", "plot"), ("session", "expert_deai"),
    }


def test_execution_veto_loads_project_agents_only_for_potential_declines(monkeypatch):
    from backend import agent_simulations

    calls = []
    monkeypatch.setattr(agent_simulations, "list_story_custom_agents", lambda story: calls.append(story) or [WINTER])
    assert team.declined_invitees(_store("请晚风看看。"), CTX) == set() and not calls
    turn = _store("不要请晚风，请另外的人。")
    assert team.declined_invitees(turn, CTX) == {("agent", "winter")}
    assert calls == [turn.story_store]


def test_negative_invitation_to_one_does_not_cancel_another_manual_invitation():
    prompt = "别邀请去AI味专家，请@晚风 看人物。"
    manual = [{**WINTER, "auto_participate": False}]
    assert team.explicit_agent_ids(_store(prompt), CTX, manual) == {"winter"}
    assert team.choose_team(AUTO, "特别邀请去AI味专家来检查。", [], [], "")[0]["subagent_type"] == "expert_deai"


def test_named_character_expert_leaves_requested_style_slot_available():
    prompt = "请两位专家，@晚风 看人物，另一位看文风一致性。"
    rows = team.choose_team(AUTO, prompt, [WINTER], [], "")
    assert rows[0]["custom_agent_id"] == "winter" and "人物" in rows[0]["focus"]
    assert rows[1]["subagent_type"] == "expert_style_consistency"


def test_unknown_at_token_cannot_authorize_an_opted_out_agent_with_shorter_name():
    manual = [{**WINTER, "auto_participate": False}]
    for prompt in ("@晚风看海 是上一章。", "@晚风和旧渡口 是标题。"):
        assert not team.explicit_agent_ids(_store(prompt), CTX, manual)
        with pytest.raises(ValueError, match="找不到点名"):
            team.choose_team(AUTO, prompt, manual, [], "")


def test_filling_an_unspecified_slot_does_not_repeat_the_named_experts_specialty():
    rows = team.choose_team(AUTO, "请两位专家看人物，其中@晚风 参与。", [WINTER], [], "")
    assert len({row["focus"] for row in rows}) == 2


def test_all_builtin_declines_are_actionable_without_adding_new_direct_invite_roles():
    prompt = "不要邀请@人物心理专家、读者体验专家参加，请去AI味专家来检查。"
    assert team.declined_invitees(_store(prompt), CTX, []) == {
        ("session", "expert_character"), ("session", "expert_reader"),
    }
    assert [r["subagent_type"] for r in team.choose_team(AUTO, prompt, [], [], "")] == ["expert_deai"]
    assert not team.choose_team(AUTO, "请人物心理专家看一看。", [], [], "")
