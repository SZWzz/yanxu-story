"""Tests for Phase 2 convergence into blueprint beats and prose-writing prompt."""

from __future__ import annotations

from backend.story_simulation_convergence import (
    build_convergence_draft,
    build_prose_writing_prompt,
)


def test_build_convergence_draft_distills_turns_into_reviewable_beats() -> None:
    binding = {
        "project_id": "proj-1",
        "group_id": "sim_abc",
        "title": "茶楼摊牌",
        "chapter_id": "ch-3",
        "scene_goal": "逼问密信去向",
        "cast": [
            {"actor_id": "director", "role_kind": "director", "name": "导演"},
            {"actor_id": "lin", "role_kind": "character", "name": "林渊", "entity_id": "ent_lin"},
            {"actor_id": "zhou", "role_kind": "character", "name": "周沉", "entity_id": "ent_zhou"},
        ],
    }
    stage_entries = [
        {"actor_id": "lin", "role_kind": "character", "round_index": 0, "public_text": "茶已凉了，密信在哪？", "private_monologue": "他在看门外。"},
        {"actor_id": "zhou", "role_kind": "character", "round_index": 1, "public_text": "我不知道你在说什么。", "resource_warnings": ["灵力受限"]},
        {"actor_id": "director", "role_kind": "director", "round_index": 2, "public_text": "门外传来脚步声。"},
    ]
    draft = build_convergence_draft(binding=binding, stage_entries=stage_entries)
    assert draft["group_id"] == "sim_abc"
    assert draft["chapter_id"] == "ch-3"
    assert len(draft["scene_beats"]) == 3
    assert draft["scene_beats"][0]["beat_kind"] == "opening"
    assert draft["scene_beats"][0]["active_entity_id"] == "ent_lin"
    assert draft["scene_beats"][-1]["beat_kind"] == "hook"
    assert any("灵力受限" in w for w in draft["resource_warnings"])
    assert draft["status"] == "staged_draft"


def test_build_prose_writing_prompt_includes_beats_and_style_rules() -> None:
    draft = {
        "title": "茶楼摊牌",
        "scene_goal": "逼问密信去向",
        "summary": "两人在茶楼暗中试探，门外脚步声打破僵局。",
        "scene_beats": [
            {"beat_id": "b1", "beat_kind": "opening", "title": "试探", "active_entity_id": "ent_lin", "subtext": "林渊暗藏杀机"},
            {"beat_id": "b2", "beat_kind": "hook", "title": "脚步声", "active_entity_id": "", "subtext": "伏兵接近"},
        ],
        "resource_warnings": [],
    }
    prompt = build_prose_writing_prompt(
        draft,
        book_blueprint={"style_profile": {"pov_distance": "close_third", "sentence_rhythm": "action_short"}},
        viewer_name="林渊",
    )
    assert "文学化重构" in prompt
    assert "不要逐句照抄" in prompt
    assert "茶楼摊牌" in prompt
    assert "试探" in prompt
    assert "伏兵接近" in prompt


def test_build_convergence_draft_avoids_crude_28_char_cut() -> None:
    binding = {
        "project_id": "proj-1",
        "group_id": "sim_len",
        "title": "长廊对质",
        "chapter_id": "ch-5",
        "cast": [
            {"actor_id": "lin", "role_kind": "character", "name": "林渊", "entity_id": "ent_lin"},
        ],
    }
    sentence = "他按住腰间青铜短刃压低声音说昨晚北门守卫连续换了三次暗哨。后面的细节不再展开。"
    draft = build_convergence_draft(
        binding=binding,
        stage_entries=[{"actor_id": "lin", "role_kind": "character", "public_text": sentence}],
    )
    beat_title = draft["scene_beats"][0]["title"]
    assert "连续换了三次暗哨。" in beat_title
