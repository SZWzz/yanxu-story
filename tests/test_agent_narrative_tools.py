"""Focused tests verifying Agent tools can stage and configure the 6 narrative features."""

from __future__ import annotations

import asyncio

from backend.agent_tools import (
    AgentToolContext,
    build_story_tool_registry,
)
from backend.story_review import ReviewService
from backend.story_state import StoryStateStore


def _make_context(tmp_path, tool_call_id: str = "tc_1"):
    notes = tmp_path / "vault"
    notes.mkdir()
    store = StoryStateStore(notes, project_id="alpha")
    entity = store.create_entity(kind="character", name="沈清")
    chapter = store.create_chapter(
        note_path="chapters/ch1.md",
        title="第一章",
        content="雨夜茶棚。",
        status="drafting",
        participant_entity_ids=[entity["id"]],
    )
    registry = build_story_tool_registry()
    context = AgentToolContext(
        project_id="alpha",
        session_id="sess_narrative",
        turn_id="turn_narrative",
        run_id="run_narrative",
        attempt_id="att_narrative",
        notes_root=notes,
        store=store,
        context_snapshot={"scope": "author"},
        tool_call_id=tool_call_id,
        authorization_mode="ask",
    )
    return store, notes, entity, chapter, registry, context


def _invoke(registry, name: str, context: AgentToolContext, raw_args: dict, tool_call_id: str | None = None):
    if tool_call_id is not None:
        context = AgentToolContext(
            project_id=context.project_id,
            session_id=context.session_id,
            turn_id=context.turn_id,
            run_id=context.run_id,
            attempt_id=context.attempt_id,
            notes_root=context.notes_root,
            store=context.store,
            context_snapshot=context.context_snapshot,
            tool_call_id=tool_call_id,
            authorization_mode=context.authorization_mode,
        )
    tool = registry.get(name)
    assert tool is not None, f"missing tool {name}"
    parsed = tool.args_model(**raw_args)
    result = tool.handler(context, parsed)
    if asyncio.iscoroutine(result):
        return asyncio.run(result)
    return result


def test_agent_can_stage_book_style_isolation_and_chapter_scene_beats(tmp_path):
    store, _notes, entity, chapter, registry, context = _make_context(tmp_path)

    book = _invoke(registry, "read_blueprint", context, {"scope_key": "book"})
    target = book["target"]
    book_content = dict(book["content"])
    book_content["style_profile"] = {
        "pov_distance": "close_third",
        "sentence_rhythm": "action_short",
        "default_scene_type": "action",
        "anti_ai_strictness": "strict",
        "dialogue_ratio_hint": "35%",
        "custom_banned_phrases": ["空气瞬间凝固", "瞳孔骤缩"],
    }
    book_content["reference_isolation"] = {
        "template_name": "武侠拆书模板",
        "forbidden_proper_nouns": ["顾长安", "天机阁"],
    }

    staged_book = _invoke(
        registry,
        "stage_blueprint_proposal",
        context,
        {
            "scope_key": "book",
            "content": book_content,
            "expected_current_hash": target["current_content_hash"],
            "expected_adopted_revision_id": target["adopted_revision_id"],
            "expected_book_revision_id": target["book_revision_id"],
        },
    )
    assert staged_book["proposal"]["status"] == "proposed"
    # Current adopted book blueprint remains untouched until explicit author adoption.
    assert store.blueprint_service().current("book").get("content", {}).get("style_profile") is None

    ch = _invoke(registry, "read_blueprint", context, {"scope_key": f"chapter:{chapter['id']}"})
    ch_target = ch["target"]
    ch_content = dict(ch["content"])
    ch_content["scene_beats"] = [
        {
            "id": "sb_1",
            "title": "茶棚暗流",
            "beat_kind": "opening",
            "active_entity_id": entity["id"],
            "subtext": "借茶盏掩饰指节发抖",
            "hook_label": "门外响起马蹄声",
        }
    ]
    staged_ch = _invoke(
        registry,
        "stage_blueprint_proposal",
        context,
        {
            "scope_key": f"chapter:{chapter['id']}",
            "content": ch_content,
            "expected_current_hash": ch_target["current_content_hash"],
            "expected_adopted_revision_id": ch_target["adopted_revision_id"],
            "expected_book_revision_id": ch_target["book_revision_id"],
        },
        tool_call_id="tc_2",
    )
    assert staged_ch["proposal"]["status"] == "proposed"
    draft_detail = store.blueprint_service().draft(staged_ch["proposal"]["id"])
    assert draft_detail["content"]["scene_beats"][0]["title"] == "茶棚暗流"


def test_agent_can_stage_and_commit_thread_payoff_windows_and_resource_deltas(tmp_path):
    store, notes, entity, chapter, registry, context = _make_context(tmp_path)

    staged_thread = _invoke(
        registry,
        "stage_thread_change",
        context,
        {
            "action": "create",
            "title": "半枚青铜印信",
            "summary": "暗线伏笔",
            "payoff_min_chapter": 5,
            "payoff_max_chapter": 8,
            "payoff_priority": "high",
            "thread_kind": "foreshadowing",
            "commit_message": "Agent 建议记录伏笔回收窗口",
        },
    )
    assert staged_thread["proposal_id"]
    # Canon remains clean until author commit.
    assert store.list_threads() == []

    committed = ReviewService(store, notes_root=notes).commit_agent_proposal(
        proposal_id=staged_thread["proposal_id"],
        message="作者确认新增伏笔回收窗口",
    )
    thread = committed["applied"]["thread"]
    assert thread["payoff_min_chapter"] == 5
    assert thread["payoff_max_chapter"] == 8
    assert thread["payoff_priority"] == "high"
    assert thread["thread_kind"] == "foreshadowing"

    # Stage dynamic resource delta through stage_story_changeset
    staged_res = _invoke(
        registry,
        "stage_story_changeset",
        context,
        {
            "actions": [
                {
                    "action_id": "act_res_1",
                    "type": "record_resource_delta",
                    "entity_id": entity["id"],
                    "chapter_id": chapter["id"],
                    "name": "通行火漆令",
                    "category": "consumable",
                    "value_after": "剩余 0 枚",
                    "status_badge": "depleted",
                    "note": "茶棚交予接应人",
                }
            ]
        },
        tool_call_id="tc_3",
    )
    assert staged_res["proposal_id"]
    ledger_before = store.project_entity_resources(entity_id=entity["id"])
    assert ledger_before["items"] == []
    assert len(ledger_before["pending_proposals"]) == 1

    ReviewService(store, notes_root=notes).commit_agent_proposal(
        proposal_id=staged_res["proposal_id"],
        message="作者确认记录资源消耗",
    )
    ledger_after = store.project_entity_resources(entity_id=entity["id"])
    assert len(ledger_after["items"]) == 1
    assert ledger_after["items"][0]["status_badge"] == "depleted"


def test_agent_can_read_entity_resources_with_chapter_cutoff_and_scope_isolation(tmp_path):
    from backend.agent_tool_routing import _CAPABILITY_BY_ID, route_agent_tools
    from backend.agent_tool_scope_filters import scope_lookup_unavailable_for_model

    store, notes, entity, chapter, registry, context = _make_context(tmp_path)
    hidden_entity = store.create_entity(kind="character", name="顾隐")
    later = store.create_chapter(
        note_path="chapters/ch2.md",
        title="第二章 密库",
        content="密库里的秘密。",
        status="drafting",
        participant_entity_ids=[entity["id"], hidden_entity["id"]],
    )
    early_pos = store.create_position(label="第1幕", ordinal=10)
    late_pos = store.create_position(label="第2幕", ordinal=20)
    store.record_disclosure(record_type="chapter", record_id=chapter["id"], position_id=early_pos["id"])
    store.record_disclosure(record_type="chapter", record_id=later["id"], position_id=late_pos["id"])
    store.record_disclosure(record_type="entity", record_id=entity["id"], position_id=early_pos["id"])
    store.record_disclosure(record_type="entity", record_id=hidden_entity["id"], position_id=late_pos["id"])

    assert "get_entity_resources" in _CAPABILITY_BY_ID["materials.read.resources"].tool_names
    decision = route_agent_tools("查看沈清当前的道具与资源账本", registry.visible_definitions(), mode="routed")
    assert "materials.read.resources" in decision.capability_ids
    assert "get_entity_resources" in decision.tool_names

    tool = registry.get("get_entity_resources")
    assert tool is not None

    store.record_resource_delta(
        entity_id=entity["id"],
        chapter_id=chapter["id"],
        name="青锋剑",
        category="weapon",
        value_after="完好 1 柄",
        status_badge="holding",
        note="第一章佩剑",
    )
    store.record_resource_delta(
        entity_id=entity["id"],
        chapter_id=later["id"],
        name="青锋剑",
        category="weapon",
        value_after="断刃",
        status_badge="depleted",
        note="第二章密库折断",
    )
    store.record_resource_delta(
        entity_id=hidden_entity["id"],
        chapter_id=later["id"],
        name="密库金令",
        category="item",
        value_after="持有 1 枚",
        status_badge="holding",
        note="隐藏角色密库物件",
    )
    _invoke(
        registry,
        "stage_story_changeset",
        context,
        {
            "actions": [
                {
                    "action_id": "act_res_pending",
                    "type": "record_resource_delta",
                    "entity_id": entity["id"],
                    "chapter_id": later["id"],
                    "name": "玄铁甲",
                    "category": "item",
                    "value_after": "持有 1 件",
                    "status_badge": "holding",
                    "note": "第二章密库待审拾取",
                }
            ]
        },
        tool_call_id="tc_res_pending",
    )

    author_full = _invoke(registry, "get_entity_resources", context, {"entity_id": entity["id"]})
    assert author_full["items"][0]["value_after"] == "断刃"
    assert len(author_full["items"][0]["history"]) == 2
    assert len(author_full["pending_proposals"]) == 1

    author_cutoff = _invoke(
        registry,
        "get_entity_resources",
        context,
        {"entity_id": entity["id"], "up_to_chapter_id": chapter["id"]},
    )
    assert author_cutoff["items"][0]["value_after"] == "完好 1 柄"
    assert len(author_cutoff["items"][0]["history"]) == 1

    pov_context = AgentToolContext(
        project_id=context.project_id,
        session_id=context.session_id,
        turn_id=context.turn_id,
        run_id=context.run_id,
        attempt_id=context.attempt_id,
        notes_root=context.notes_root,
        store=context.store,
        context_snapshot={
            "scope": "pov",
            "viewer_entity_id": entity["id"],
            "story_position_id": early_pos["id"],
            "reader_position_id": early_pos["id"],
        },
        tool_call_id="tc_res_pov",
        authorization_mode="ask",
    )
    pov_visible = _invoke(registry, "get_entity_resources", pov_context, {"entity_id": entity["id"]})
    assert pov_visible["items"][0]["value_after"] == "完好 1 柄"
    assert len(pov_visible["items"][0]["history"]) == 1
    assert pov_visible["pending_proposals"] == []
    assert "第二章密库折断" not in str(pov_visible)

    pov_hidden = _invoke(registry, "get_entity_resources", pov_context, {"entity_id": hidden_entity["id"]})
    assert "密库金令" not in str(pov_hidden)
    assert scope_lookup_unavailable_for_model(
        pov_context, "get_entity_resources", result=pov_hidden
    ) == {"available": False, "message": "requested material unavailable"}


def test_standalone_style_tools_compile_check_analyze_stage_and_enforce_pov_scope(tmp_path):
    from backend.agent_tool_routing import _CAPABILITY_BY_ID, route_agent_tools
    from backend.agent_tool_scope_filters import scope_lookup_unavailable_for_model

    store, notes, entity, chapter, registry, context = _make_context(tmp_path)
    later = store.create_chapter(
        note_path="chapters/ch2.md",
        title="第二章 密谈",
        content="空气仿佛凝固了，值得注意的是，值得注意的是，他似乎仿佛隐隐微微轻轻不禁叹了口气。",
        status="drafting",
        participant_entity_ids=[entity["id"]],
    )
    early_pos = store.create_position(label="第1幕", ordinal=10)
    late_pos = store.create_position(label="第2幕", ordinal=20)
    store.record_disclosure(record_type="chapter", record_id=chapter["id"], position_id=early_pos["id"])
    store.record_disclosure(record_type="chapter", record_id=later["id"], position_id=late_pos["id"])
    store.record_disclosure(record_type="entity", record_id=entity["id"], position_id=early_pos["id"])

    assert {"compile_scene_style", "check_prose_style", "analyze_style_sample"} <= set(
        _CAPABILITY_BY_ID["story.style"].tool_names
    )
    assert "stage_style_profile" in _CAPABILITY_BY_ID["story.style.propose"].tool_names

    route_check = route_agent_tools("请检查第1章正文的 AI 腔与文风节奏", registry.visible_definitions(), mode="routed")
    assert "story.style" in route_check.capability_ids
    assert "check_prose_style" in route_check.tool_names

    route_stage = route_agent_tools("把禁用词空气凝固和短句节奏暂存到文风配置", registry.visible_definitions(), mode="routed")
    assert "story.style.propose" in route_stage.capability_ids
    assert "stage_style_profile" in route_stage.tool_names

    # Stage partial style config cleanly without manually copying the entire book blueprint.
    staged = _invoke(
        registry,
        "stage_style_profile",
        context,
        {
            "style_profile": {
                "pov_distance": "close_third",
                "sentence_rhythm": "action_short",
                "anti_ai_strictness": "strict",
                "dialogue_ratio_hint": "30~50%",
                "custom_banned_phrases": ["令人震惊的是"],
            },
            "reference_isolation": {
                "forbidden_proper_nouns": ["顾长安"],
                "local_replacement_hints": {"顾长安": "沈清"},
            },
        },
        tool_call_id="tc_style_stage",
    )
    assert staged["proposal"]["status"] == "proposed"
    assert staged["link"] == (
        f"yanxu://version/proposals?proposal={staged['proposal']['id']}"
    )
    # Book canon remains untouched until explicit author adopt.
    assert store.blueprint_service().current("book").get("content", {}).get("style_profile") is None

    # Adopt via author service, then verify compile_scene_style, check_prose_style, analyze_style_sample.
    book_cur = store.blueprint_service().current("book")
    store.blueprint_service().adopt(
        draft_id=staged["proposal"]["id"],
        expected_draft_revision=staged["proposal"]["revision"],
        expected_current_hash=book_cur["content_hash"],
        expected_adopted_revision_id=book_cur["adopted_revision_id"],
        operation_id="op_adopt_style_tools",
    )

    compiled = _invoke(
        registry,
        "compile_scene_style",
        context,
        {"chapter_id": chapter["id"], "scene_type": "action", "temporary_override": "收紧收尾"},
        tool_call_id="tc_style_compile",
    )
    assert compiled["scene_type"] == "action"
    assert "令人震惊的是" in compiled["active_banned_phrases"]
    assert "顾长安" in compiled["forbidden_proper_nouns"]

    checked = _invoke(
        registry,
        "check_prose_style",
        context,
        {"content": "空气仿佛凝固，顾长安不禁看向窗外。", "scene_type": "action"},
        tool_call_id="tc_style_check",
    )
    assert checked["anti_ai_hits"]
    assert checked["reference_noun_leaks"][0]["noun"] == "顾长安"

    sampled = _invoke(
        registry,
        "analyze_style_sample",
        context,
        {"sample_text": "「走不走？」沈清问。\n他提剑出门。风很冷。"},
        tool_call_id="tc_style_sample",
    )
    assert sampled["metrics"]["sentence_count"] >= 3
    assert sampled["suggested_style_profile"]["sentence_rhythm"]

    # POV scope isolation: undisclosed chapter prose/style check must be withheld.
    pov_context = AgentToolContext(
        project_id=context.project_id,
        session_id=context.session_id,
        turn_id=context.turn_id,
        run_id=context.run_id,
        attempt_id=context.attempt_id,
        notes_root=context.notes_root,
        store=context.store,
        context_snapshot={
            "scope": "pov",
            "viewer_entity_id": entity["id"],
            "story_position_id": early_pos["id"],
            "reader_position_id": early_pos["id"],
        },
        tool_call_id="tc_style_pov",
        authorization_mode="ask",
    )
    pov_hidden_check = _invoke(registry, "check_prose_style", pov_context, {"chapter_id": later["id"]})
    assert "空气仿佛凝固" not in str(pov_hidden_check)
    assert scope_lookup_unavailable_for_model(
        pov_context, "check_prose_style", result=pov_hidden_check
    ) == {"available": False, "message": "requested material unavailable"}

    pov_hidden_sample = _invoke(registry, "analyze_style_sample", pov_context, {"chapter_id": later["id"]})
    assert "空气仿佛凝固" not in str(pov_hidden_sample)
    assert scope_lookup_unavailable_for_model(
        pov_context, "analyze_style_sample", result=pov_hidden_sample
    ) == {"available": False, "message": "requested material unavailable"}
