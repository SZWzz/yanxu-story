from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.agent_tools import build_story_tool_registry
from backend.agent_tool_routing import ALWAYS_ON_TOOL_NAMES, ROUTING_PROFILES, route_agent_tools
from backend.agent_runtime.runner import _routing_trace_record


def _route(prompt: str, *, authorization_mode: str = "ask", include_command_candidate: bool = False):
    registry = build_story_tool_registry()
    definitions = registry.visible_definitions()
    if include_command_candidate:
        definitions = [*definitions, registry.get("run_bash")]
    return route_agent_tools(prompt, definitions, authorization_mode=authorization_mode, mode="routed")


def test_direct_fiction_writing_request_selects_generation_without_authorizing_canon_write():
    decision = _route("请帮我创作一篇以海岛灯塔为背景的小说。")

    assert "chapter_generate" in decision.profile_ids
    assert decision.phase == "generate"
    assert "stage_story_draft_candidate" not in decision.tool_names
    assert "write_chapter" not in decision.tool_names


@pytest.mark.parametrize("prompt", [
    "续写这部小说的下一段。",
    "扩写这个短篇故事。",
    "改写这篇小说。",
    "润色这篇小说。",
])
def test_direct_fiction_continuation_routes_to_generation_without_canon_write(prompt):
    decision = _route(prompt)

    assert "chapter_generate" in decision.profile_ids
    assert decision.phase == "generate"
    assert "write_chapter" not in decision.tool_names


@pytest.mark.parametrize("prompt", [
    "小说创作有哪些常见技巧？",
    "请帮我写一篇关于小说创作的分析报告。",
    "总结这句：“请帮我创作一篇小说。”",
    "不要创作小说，先解释创作流程。",
])
def test_fiction_discussion_quotes_and_negation_do_not_open_generation_tools(prompt):
    decision = _route(prompt)

    assert "chapter_generate" not in decision.profile_ids
    assert "stage_story_draft_candidate" not in decision.tool_names
    assert "write_chapter" not in decision.tool_names


@pytest.mark.parametrize("prompt", [
    "你来帮我完善下人物设定",
    "帮我完善一下人物设定。",
    "完善一下人物的设定。",
    "补充下人物设定。",
    "补充一下人物的设定。",
])
def test_colloquial_character_requests_open_direct_material_writes(prompt):
    """DEV-20261011-001：作者明确要求完善设定时直接写正典，不再先暂存候选。"""

    decision = _route(prompt)
    assert decision.phase == "apply"
    assert "materials_write" in decision.profile_ids
    assert {"write_entity_change", "write_material_change"} <= set(decision.tool_names)
    assert "apply_story_proposals" not in decision.tool_names
    assert not {"stage_entity_change", "stage_relationship_change"} & set(decision.tool_names)


@pytest.mark.parametrize("prompt", [
    "不要完善下人物设定，只解释。",
    "总结这段话：“完善下人物设定”。",
    "刚才让你完善下人物设定，现在只看资料。",
    "完善一下人物设定，但不要生成提案。",
])
def test_colloquial_character_requests_preserve_author_intent_guards(prompt):
    decision = _route(prompt)
    assert "materials_propose" not in decision.profile_ids
    assert "stage_entity_change" not in decision.tool_names
    assert "apply_story_proposals" not in decision.tool_names


@pytest.mark.parametrize("prompt", [
    "补顾宁到南陵城的关系", "补顾宁到南陵城的关系，先暂存提案",
    "请帮我补一条顾宁与小满的关系。", "你来补上白守拙和顾宁的师徒关系",
    "先补全林默与海港的关系", "新增林默和陆沉之间的关系",
    "建立林默到海港的关系", "把林默与陆沉的关系补上",
    "调整林默与陆沉的关系", "修改林默到海港的关系",
])
def test_relationship_mutations_with_named_endpoints_route_to_the_write_or_stage_path(prompt):
    """具名端点的关系变更：明确要求变更 → 直写；明确要求提案 → 暂存。"""

    decision = _route(prompt)
    expects_proposal = "提案" in prompt or "暂存" in prompt
    expected_profile = "materials_propose" if expects_proposal else "materials_write"
    assert expected_profile in decision.profile_ids
    if expects_proposal:
        assert decision.phase == "propose"
        assert "stage_relationship_change" in decision.tool_names
    else:
        assert decision.phase == "apply"
        assert "write_relationship_change" in decision.tool_names
    assert "apply_story_proposals" not in decision.tool_names
    assert any(row.profile_id == expected_profile for row in decision.object_evidence)


@pytest.mark.parametrize("prompt", [
    "不要补顾宁到南陵城的关系", "先别补顾宁到南陵城的关系",
    "要不要补顾宁到南陵城的关系？", "补顾宁到南陵城的关系可以吗？", "补顾宁到南陵城的关系？",
    "如果补顾宁到南陵城的关系会怎样？", "昨天让你补顾宁到南陵城的关系，现在只看看",
    "总结这段话：“补顾宁到南陵城的关系”", "> 补顾宁到南陵城的关系",
    "```text\n补顾宁到南陵城的关系\n```", "补充说明顾宁和南陵城的关系",
    "查询林默到海港的关系", "补顾宁到南陵城的关系，但不要生成提案",
    "补顾宁到南陵城的关系，禁止任何写入",
])
def test_named_relationship_mutations_preserve_author_intent_guards(prompt):
    decision = _route(prompt)
    assert "stage_relationship_change" not in decision.tool_names
    assert "apply_story_proposals" not in decision.tool_names


def test_chapter_generation_exposes_read_context_but_not_document_write() -> None:
    decision = _route("把这段扩写成完整章节。")

    assert decision.phase == "generate"
    assert "chapter_generate" in decision.profile_ids
    assert {"chapter.read", "story.context"} <= set(decision.capability_ids)
    assert "chapter.edit" not in decision.capability_ids
    assert "read_chapter" in decision.tool_names
    assert "create_story_narrative_run" in decision.tool_names
    assert "write_chapter" not in decision.tool_names


def test_direct_archive_import_request_stages_new_materials_for_review():
    decision = _route("把 7 人 × 6 字段的档案清单直接入库吧")

    assert decision.phase == "propose"
    assert "materials_propose" in decision.profile_ids
    assert {"stage_entity_change", "stage_material_change"} <= set(decision.tool_names)
    assert "apply_story_proposals" not in decision.tool_names


def test_explicit_author_request_to_write_into_a_target_selects_apply_tools() -> None:
    decision = _route("把刚才的版本写入第三章。")

    assert decision.phase == "apply"
    assert "chapter_apply" in decision.profile_ids
    assert "chapter.edit" in decision.capability_ids
    assert "write_chapter" in decision.tool_names


def test_directly_importing_an_archive_list_routes_to_reviewable_proposal_tools():
    decision = _route("把 7 人 × 6 字段的档案清单直接入库吧")

    assert decision.phase == "propose"
    assert "materials_propose" in decision.profile_ids
    assert {"stage_entity_change", "stage_material_change"} <= set(decision.tool_names)
    assert "apply_story_proposals" not in decision.tool_names


@pytest.mark.parametrize("prompt", [
    "档案清单能不能直接入库？",
    "总结“7 人 × 6 字段的档案清单直接入库”这句话。",
])
def test_archive_list_question_or_quote_does_not_open_material_apply(prompt):
    decision = _route(prompt)

    assert "materials_apply" not in decision.profile_ids
    assert "materials_propose" not in decision.profile_ids
    assert not {"stage_entity_change", "stage_material_change", "apply_story_proposals"} & set(decision.tool_names)
    assert "apply_story_proposals" not in decision.tool_names


def test_negated_apply_language_does_not_open_write_capabilities() -> None:
    decision = _route("不要写入正文，先给我后续方向。")

    assert decision.phase == "generate"
    assert "story.direction" in decision.capability_ids
    assert "chapter.edit" not in decision.capability_ids
    assert "write_chapter" not in decision.tool_names


def test_quotes_and_code_samples_are_not_author_intent_evidence() -> None:
    decision = _route('总结这段引文：“把第三章写入正文”。')

    assert decision.phase == "read"
    assert "chapter.edit" not in decision.capability_ids
    assert "write_chapter" not in decision.tool_names


def test_similar_topic_words_do_not_promote_discussion_to_generation_or_apply() -> None:
    decision = _route("我们讨论下宗门规矩和人物关系。")

    assert decision.phase == "read"
    assert "materials_read" in decision.profile_ids
    assert "chapter.edit" not in decision.capability_ids
    assert "write_chapter" not in decision.tool_names


def test_explicit_prose_generation_inside_a_topic_is_generate_not_apply() -> None:
    decision = _route("写一段主角在宗门里修炼的日常。")

    assert decision.phase == "generate"
    assert "chapter_generate" in decision.profile_ids
    assert "chapter.edit" not in decision.capability_ids
    assert "write_chapter" not in decision.tool_names


def test_past_apply_request_does_not_override_the_current_read_only_task() -> None:
    decision = _route("昨天说要把第三章写入正文；今天先讨论后续方向，不要修改。")

    assert decision.phase == "generate"
    assert "chapter.edit" not in decision.capability_ids
    assert "write_chapter" not in decision.tool_names


def test_multi_intent_preserves_memory_subjects_and_current_task() -> None:
    decision = _route("按我的写作偏好续写第三章，再核对人物关系。")

    assert {"memory_recall", "chapter_generate", "materials_read"} <= set(decision.profile_ids)
    assert {"memory.read", "chapter.read", "story.context", "materials.read"} <= set(decision.capability_ids)


def test_ambiguous_continue_without_a_persisted_task_does_not_guess_a_workflow() -> None:
    decision = _route("继续")

    assert decision.profile_ids == ()
    assert decision.phase == "read"
    assert decision.fallback_reason == "no_rule_match"


def test_multi_intent_routes_both_profiles_and_their_dependencies() -> None:
    decision = _route("先检查人物引用，再续写第三章。")

    assert decision.phase == "generate"
    assert {"semantics", "chapter_generate"} <= set(decision.profile_ids)
    assert {"story.semantics", "chapter.read", "story.context"} <= set(decision.capability_ids)


def test_no_match_keeps_only_always_on_tools_and_reports_discovery_fallback() -> None:
    decision = _route("你好")

    assert decision.profile_ids == ()
    assert decision.capability_ids == ()
    assert set(decision.tool_names) == set(ALWAYS_ON_TOOL_NAMES)
    assert decision.fallback_reason == "no_rule_match"


def test_every_catalogued_positive_example_routes_its_declared_profile() -> None:
    definitions = build_story_tool_registry().visible_definitions()
    missing = []

    for profile in ROUTING_PROFILES:
        for example in profile.positive_examples:
            decision = route_agent_tools(example, definitions, mode="routed")
            if profile.id not in decision.profile_ids:
                missing.append((profile.id, example, decision.profile_ids))
            elif not any(item.profile_id == profile.id for item in decision.object_evidence):
                missing.append((profile.id, example, "missing object evidence"))

    assert missing == []


def test_material_proposal_rejection_routes_only_to_the_reject_workflow():
    prompts = (
        "驳回这两条待审故事线提案",
        "拒绝刚才的故事线候选",
        "丢弃这一条故事线提案",
        "驳回这两项待审提案",
    )

    for prompt in prompts:
        decision = _route(prompt)

        assert "materials_reject" in decision.profile_ids, prompt
        assert "reject_story_proposals" in decision.tool_names, prompt
        assert "apply_story_proposals" not in decision.tool_names, prompt
        assert "materials_write" not in decision.profile_ids, prompt


@pytest.mark.parametrize("prompt", [
    "是否应该驳回这条故事线提案？",
    "不要驳回这两条待审故事线提案。",
    "取消驳回这条故事线提案。",
    "能不能给人物新建一个修为扩展属性？",
    "取消给人物新建一个修为扩展属性。",
    "总结这句话：“驳回这两条待审故事线提案。”",
    "昨天驳回了这条故事线提案，今天只看人物资料。",
    "好",
    "把这条事实加进候选，不直接入库。",
])
def test_rejection_questions_negation_quotes_history_and_short_confirmation_do_not_route_reject(prompt):
    decision = _route(prompt)

    assert "materials_reject" not in decision.profile_ids
    assert "reject_story_proposals" not in decision.tool_names


@pytest.mark.parametrize(
    ("prompt", "operation", "required_tool"),
    [
        ("给人物新建一个修为扩展属性", "新建", "create_material_extension_field"),
        ("更新人物的修为扩展属性", "更新", "write_material_change"),
    ],
)
def test_custom_material_field_definition_and_value_updates_keep_distinct_write_operations(
    prompt, operation, required_tool
):
    decision = _route(prompt)

    assert "materials_write" in decision.profile_ids
    assert required_tool in decision.tool_names
    assert any(
        row.profile_id == "materials_write" and row.operation == operation
        for row in decision.rule_match_evidence
    )


def test_rejection_remains_available_when_the_author_forbids_new_candidates():
    decision = _route("驳回这条故事线提案，不要生成新提案。")

    assert "materials_reject" in decision.profile_ids
    assert "reject_story_proposals" in decision.tool_names
    assert "materials_propose" not in decision.profile_ids
    assert "stage_material_change" not in decision.tool_names


def test_explicit_adoption_confirmation_does_not_route_as_rejection():
    decision = _route("确认采用刚才的故事线提案")

    assert "materials_apply" in decision.profile_ids
    assert "materials_reject" not in decision.profile_ids
    assert "reject_story_proposals" not in decision.tool_names


def test_catalogued_negative_examples_do_not_route_their_declaring_profile() -> None:
    definitions = build_story_tool_registry().visible_definitions()
    false_positives = []

    for profile in ROUTING_PROFILES:
        for example in profile.negative_examples:
            decision = route_agent_tools(example, definitions, mode="routed")
            if profile.id in decision.profile_ids:
                false_positives.append((profile.id, example, decision.profile_ids))

    assert false_positives == []


@pytest.mark.parametrize("prompt,profile", [
    ("请把主角的背景补完整", "materials_write"),
    ("给李明补一个动机", "materials_write"),
    ("人物设定，完善一下", "materials_write"),
    ("请润色第三章", "chapter_generate"),
    ("用这版替换正文", "chapter_apply"),
    ("把第三章替换成刚才的版本", "chapter_apply"),
    ("完善‘人物设定’", "materials_write"),
    ("读取 `README.md`", "workspace_research"),
])
def test_explicit_task_evidence_survives_object_and_clause_variation(prompt, profile):
    decision = _route(prompt)

    assert profile in decision.profile_ids


@pytest.mark.parametrize("prompt,profile", [
    ("不要读第三章，查看人物设定", "chapter_read"),
    ("读取第三章，不要读取人物资料", "materials_read"),
    ("解释如何修改设置页", "workspace_change"),
    ("昨天运行 pytest 失败了", "workspace_command"),
    ("如果运行 pytest 会怎样", "workspace_command"),
])
def test_non_instruction_evidence_does_not_select_execution_profile(prompt, profile):
    assert profile not in _route(prompt).profile_ids


def test_semantic_none_preserves_an_explicit_read_with_same_profile_weak_evidence():
    decision = route_agent_tools(
        "人物设定，读一下人物资料",
        build_story_tool_registry().visible_definitions(),
        mode="routed",
        semantic_priority="decision_first",
        semantic_status="none",
    )

    assert "materials_read" in decision.profile_ids


def test_quoted_command_is_not_an_instruction_but_quoted_target_is_preserved():
    definitions = build_story_tool_registry().visible_definitions()
    quoted_target = route_agent_tools("完善‘人物设定’", definitions, mode="routed")
    quoted_command = route_agent_tools("总结这段引文：‘把第三章写入正文’", definitions, mode="routed")

    assert "materials_write" in quoted_target.profile_ids
    assert "chapter_apply" not in quoted_command.profile_ids
    assert "write_chapter" not in quoted_command.tool_names


def test_workflow_catalog_questions_expose_only_the_read_catalog_tools() -> None:
    narrative = _route("先告诉我有哪些正文工作流。")
    settings = _route("查一下已经有哪些设定候选。")

    assert "narrative_catalog" in narrative.profile_ids
    assert "list_story_narrative_runs" in narrative.tool_names
    assert "get_story_narrative_run" in narrative.tool_names
    assert "create_story_narrative_run" not in narrative.tool_names
    assert "run_story_narrative" not in narrative.tool_names

    assert "setting_catalog" in settings.profile_ids
    assert "list_story_setting_candidates" in settings.tool_names
    assert "create_story_setting_run" not in settings.tool_names


def test_staged_proposals_use_the_propose_phase_without_opening_apply_tools() -> None:
    """明确要求提案时才进入 propose 阶段（直写请求不再走这里）。"""

    cases = (
        ("为第二章提出一个目标和冲突。", "blueprint_propose", "stage_blueprint_proposal"),
        ("把顾宁的童年经历整理成待审提案。", "materials_propose", "stage_entity_change"),
        ("记一下我的格式偏好。", "memory_propose", "propose_agent_memory"),
    )

    for prompt, profile_id, staged_tool in cases:
        decision = _route(prompt)

        assert decision.phase == "propose"
        assert profile_id in decision.profile_ids
        assert staged_tool in decision.tool_names
        assert "write_chapter" not in decision.tool_names
        assert "run_bash" not in decision.tool_names


@pytest.mark.parametrize("prompt", [
    "请阅读当前全书蓝图，并拟定一份完整的全书蓝图提案供我审阅。提案只会作为待选版本保存，不要直接采用。",
    "请阅读当前章节蓝图，并拟定一份完整的章节蓝图提案供我审阅。提案只会作为待选版本保存，不要直接采用。",
])
def test_explicit_blueprint_proposal_request_exposes_read_and_stage_tools(prompt):
    decision = _route(prompt)

    assert decision.phase == "propose"
    assert {"blueprint", "blueprint_propose"} <= set(decision.profile_ids)
    assert {"read_blueprint", "stage_blueprint_proposal"} <= set(decision.tool_names)
    assert "apply_story_proposals" not in decision.tool_names
    assert "write_chapter" not in decision.tool_names


def test_draft_from_selected_outline_opens_reviewable_generation_workflow():
    decision = _route("按选定的这份提纲起草一版可审阅的草稿。")

    assert decision.phase == "generate"
    assert "chapter_generate" in decision.profile_ids
    assert "create_story_narrative_run" in decision.tool_names
    assert "write_chapter" not in decision.tool_names


def test_outline_source_selection_prefill_opens_reviewable_generation_workflow():
    decision = _route("请按我选定的这份提纲继续起草，使用这一份提纲的内容，不要改用其他提纲。")

    assert decision.phase == "generate"
    assert "chapter_generate" in decision.profile_ids
    assert "create_story_narrative_run" in decision.tool_names
    assert "write_chapter" not in decision.tool_names


def test_candidate_source_selection_prefill_opens_reviewable_narrative_review():
    decision = _route("请审阅我选定的这份修稿候选，并按候选内容给我结论；不要改动正文章体。")

    assert decision.phase == "generate"
    assert {"review", "narrative_run"} <= set(decision.profile_ids)
    assert "create_story_narrative_run" in decision.tool_names
    assert "write_chapter" not in decision.tool_names


@pytest.mark.parametrize("prompt", [
    "不要审阅我选定的这份修稿候选。",
    "总结这句：“请审阅我选定的这份修稿候选，并按候选内容给我结论。”",
])
def test_candidate_review_quote_and_negation_do_not_open_narrative_tools(prompt):
    decision = _route(prompt)

    assert "review" not in decision.profile_ids
    assert "narrative_run" not in decision.profile_ids
    assert "create_story_narrative_run" not in decision.tool_names


@pytest.mark.parametrize("prompt", [
    "解释一下按选定的这份提纲起草草稿的流程。",
    "不要按选定的这份提纲起草草稿。",
    "总结这句：“按选定的这份提纲起草一版可审阅的草稿。”",
    "按选定的这份提纲起草一版可审阅的草稿可以吗？",
])
def test_selected_outline_discussion_quote_negation_and_question_stay_closed(prompt):
    decision = _route(prompt)

    assert "chapter_generate" not in decision.profile_ids
    assert "create_story_narrative_run" not in decision.tool_names
    assert "write_chapter" not in decision.tool_names


def test_forbidding_candidate_storage_suppresses_the_matching_proposal():
    decision = _route("新增顾宁的童年经历，但不要存候选。")

    assert "materials_propose" not in decision.profile_ids
    assert decision.phase == "read"
    assert "stage_entity_change" not in decision.tool_names


def test_proposal_survives_an_explicit_instruction_not_to_touch_story_canon():
    decision = _route("新增顾宁的童年经历，不动设定本体，先留待我审阅。")

    assert decision.phase == "propose"
    assert "materials_propose" in decision.profile_ids
    assert "stage_entity_change" in decision.tool_names
    assert "write_chapter" not in decision.tool_names


def test_forbidding_all_writes_suppresses_candidate_and_apply_profiles():
    proposal = _route("新增顾宁的童年经历，禁止任何写入。")
    apply = _route("把刚才的版本写入第三章，禁止任何写入。")

    assert "materials_propose" not in proposal.profile_ids
    assert "stage_entity_change" not in proposal.tool_names
    assert "chapter_apply" not in apply.profile_ids
    assert "write_chapter" not in apply.tool_names


def test_mixed_write_and_generation_keep_their_own_capability_phases() -> None:
    decision = _route("补充顾宁的童年经历，再续写第三章。")

    # 写资料与生成正文共存时，阶段取两者中更靠后的 apply。
    assert decision.phase == "apply"
    assert {"materials_write", "chapter_generate"} <= set(decision.profile_ids)
    assert "write_entity_change" in decision.tool_names
    assert {"read_chapter", "get_current_context"} <= set(decision.tool_names)
    # 生成阶段不开放正文替换，也不开放通用命令。
    assert "write_chapter" not in decision.tool_names
    assert "run_bash" not in decision.tool_names


def test_semantic_candidates_supplement_rules_for_every_phase() -> None:
    """TA03：Jev 推荐进入首批，不再按相位/对象域互斥过滤。

    旧断言要求语义推选不能提升相位、不能选 apply、且在无对象域证据时被丢弃；
    那套互斥属于资格模型。现在推荐只影响首批加载与排序，授权仍由执行网关决定：
    正文正典写在 ask 与 auto 下都需要作者具体确认。
    """

    from backend.agent_authorization import decide_tool_authorization

    definitions = build_story_tool_registry().visible_definitions()

    semantic_read = route_agent_tools(
        "第三章内容",
        definitions,
        mode="routed",
        semantic_profile_ids=("chapter_read",),
        semantic_status="ready",
    )
    semantic_generate = route_agent_tools(
        "第三章内容",
        definitions,
        mode="routed",
        semantic_profile_ids=("chapter_generate",),
        semantic_status="ready",
    )
    semantic_apply = route_agent_tools(
        "修改文件 a.md",
        definitions,
        mode="routed",
        semantic_profile_ids=("chapter_apply",),
        semantic_status="ready",
    )

    assert semantic_read.profile_ids == ("chapter_read",)
    assert "chapter.read" in semantic_read.capability_ids
    assert semantic_generate.profile_ids == ("chapter_generate",)
    assert "narrative.run" in semantic_generate.capability_ids
    assert "chapter_apply" in semantic_apply.profile_ids
    assert "chapter.edit" in semantic_apply.capability_ids
    # A recommendation is not an approval, even for the tool it opened.
    chapter_write = build_story_tool_registry().get("write_chapter")
    assert decide_tool_authorization(chapter_write, "auto").requires_user_approval is True
    assert decide_tool_authorization(chapter_write, "auto").reason == "author_confirmation_required"

    unscoped_semantic = route_agent_tools(
        "你好", definitions, mode="routed", semantic_profile_ids=("chapter_read",), semantic_status="ready"
    )
    # The recommendation still lands in the first batch; `object_evidence`
    # remains the *rule* evidence and stays empty without a rule match.
    assert unscoped_semantic.profile_ids == ("chapter_read",)
    assert unscoped_semantic.object_evidence == ()


@pytest.mark.parametrize(
    ("profile_id", "phase"),
    [
        ("materials_propose", "propose"),
        ("chapter_generate", "generate"),
        ("chapter_apply", "apply"),
    ],
)
def test_decision_first_can_select_any_phase_without_inventing_object_evidence(profile_id, phase):
    decision = route_agent_tools(
        "帮我处理一下",
        build_story_tool_registry().visible_definitions(),
        mode="routed",
        semantic_profile_ids=(profile_id,),
        semantic_priority="decision_first",
        semantic_status="ready",
    )

    assert profile_id in decision.profile_ids
    assert profile_id in decision.semantic_profile_ids
    assert decision.phase == phase
    assert not any(item.profile_id == profile_id for item in decision.object_evidence)


def test_decision_first_cannot_revive_a_negated_rule_intent():
    decision = route_agent_tools(
        "不要读第三章",
        build_story_tool_registry().visible_definitions(),
        mode="routed",
        semantic_profile_ids=("chapter_read",),
        semantic_priority="decision_first",
        semantic_status="ready",
    )

    assert "chapter_read" not in decision.profile_ids
    assert ("chapter_read", "explicit_rule_rejected") in decision.semantic_rejections


def test_decision_first_keeps_independent_semantic_intents_across_phases():
    decision = route_agent_tools(
        "帮我处理一下",
        build_story_tool_registry().visible_definitions(),
        mode="routed",
        semantic_profile_ids=("chapter_read", "materials_propose", "chapter_generate", "chapter_apply"),
        semantic_priority="decision_first",
        semantic_status="ready",
    )

    assert set(decision.semantic_profile_ids) == {
        "chapter_read", "materials_propose", "chapter_generate", "chapter_apply",
    }
    assert decision.phase == "apply"


def test_failed_semantic_status_cannot_apply_returned_profile_ids():
    decision = route_agent_tools(
        "人物设定",
        build_story_tool_registry().visible_definitions(),
        mode="routed",
        semantic_profile_ids=("materials_read",),
        semantic_priority="rules_first",
        semantic_status="timeout",
    )

    assert decision.profile_ids == ("materials_read",)
    assert decision.semantic_profile_ids == ()
    assert ("materials_read", "semantic_status_not_selectable") in decision.semantic_rejections


def test_semantic_candidates_respect_the_bounded_multi_intent_budget():
    definitions = build_story_tool_registry().visible_definitions()
    decision = route_agent_tools(
        "帮我处理一下",
        definitions,
        mode="routed",
        semantic_profile_ids=tuple(profile.id for profile in ROUTING_PROFILES[:9]),
        semantic_priority="decision_first",
        semantic_status="ready",
    )

    assert len(decision.semantic_profile_ids) == 8


def test_context_reader_slot_exposes_only_the_requested_context_mode():
    definitions = build_story_tool_registry().visible_definitions()
    decision = route_agent_tools(
        "续写第三章，先预览另一个 POV 的上下文。", definitions, mode="routed"
    )

    assert decision.context_reader_slot == "preview"
    assert "preview_story_context" in decision.tool_names
    assert "get_current_context" not in decision.tool_names

    comparison = route_agent_tools("比较当前与预览上下文。", definitions, mode="routed")
    assert comparison.context_reader_slot == "compare"
    assert {"get_current_context", "preview_story_context"} <= set(comparison.tool_names)


def test_authorization_hidden_command_is_distinct_from_an_unregistered_capability():
    registry = build_story_tool_registry()
    definitions = registry.visible_definitions()
    decision = route_agent_tools(
        "运行 pytest 检查。",
        definitions,
        registered_definitions=registry.definitions(),
        visible_tool_names={item.name for item in definitions},
        authorization_mode="ask",
        mode="routed",
    )

    command = next(item for item in decision.capability_states if item.id == "workspace.command")
    assert command.available is False
    assert command.absence_reason == "authorization_hidden"
    assert "workspace.command" not in decision.unavailable_capability_ids
    assert "run_bash" not in decision.tool_names


def test_missing_command_registration_reports_a_different_absence_reason():
    registry = build_story_tool_registry()
    definitions = registry.visible_definitions()
    registered = [item for item in registry.definitions() if item.name != "run_bash"]
    decision = route_agent_tools(
        "运行 pytest 检查。",
        definitions,
        registered_definitions=registered,
        visible_tool_names={item.name for item in definitions},
        authorization_mode="full",
        mode="routed",
    )

    command = next(item for item in decision.capability_states if item.id == "workspace.command")
    assert command.available is False
    assert command.absence_reason == "not_registered"
    assert "workspace.command" in decision.unavailable_capability_ids
    assert "run_bash" not in decision.tool_names


def test_story_apply_requires_story_object_evidence_not_a_generic_file_target():
    for prompt in ("把刚才生成的内容写入 README 文件。", "把章节内容写入 README 文件。"):
        decision = _route(prompt)

        assert "chapter_apply" not in decision.profile_ids
        assert "chapter.edit" not in decision.capability_ids
        assert "write_chapter" not in decision.tool_names


def test_forbidding_candidate_storage_suppresses_the_matching_proposal_tools():
    decision = _route("新增顾宁的童年经历，但不要存候选，也不要写入任何资料。")

    assert "materials_propose" not in decision.profile_ids
    # 「不要写入任何资料」+「不要存候选」同时成立时，既不能写也不能暂存。
    assert decision.author_constraints == ("no_candidate", "no_write")
    assert not {"stage_entity_change", "stage_material_change", "write_chapter"} & set(decision.tool_names)
    assert not {"write_entity_change", "write_material_change"} & set(decision.tool_names)


def test_missing_structured_chapter_writer_does_not_fall_back_to_generic_writers():
    registry = build_story_tool_registry()
    removed = {"write_chapter", "manage_chapter"}
    definitions = [item for item in registry.visible_definitions() if item.name not in removed]
    registered = [item for item in registry.definitions() if item.name not in removed]
    decision = route_agent_tools(
        "把刚才的版本写入第三章。",
        definitions,
        registered_definitions=registered,
        visible_tool_names={item.name for item in definitions},
        authorization_mode="full",
        mode="routed",
    )

    assert "chapter.edit" in decision.unavailable_capability_ids
    assert not {"write_file", "apply_patch", "run_bash"} & set(decision.tool_names)


def test_routed_profiles_record_the_object_evidence_that_selected_them():
    decision = _route("新增顾宁的童年经历。")

    assert any(
        item.profile_id == "materials_write"
        and item.object_domain == "story.material"
        and item.evidence_ref.startswith("materials.write.v1:")
        for item in decision.object_evidence
    )


def test_semantic_read_workflow_never_exposes_the_refactor_mutation_tool():
    definitions = build_story_tool_registry().visible_definitions()
    decision = route_agent_tools("检查这一章的人物引用。", definitions, mode="routed")

    assert "analyze_chapter_semantics" in decision.tool_names
    assert "find_story_semantic_references" in decision.tool_names
    assert "refactor_story_semantics" not in decision.tool_names


def test_reading_a_blueprint_does_not_expose_candidate_creation():
    definitions = build_story_tool_registry().visible_definitions()
    decision = route_agent_tools("看看这一章的蓝图。", definitions, mode="routed")

    assert decision.phase == "read"
    assert "read_blueprint" in decision.tool_names
    assert "stage_blueprint_proposal" not in decision.tool_names


def test_forgetting_a_memory_is_an_apply_task_not_a_memory_proposal():
    definitions = build_story_tool_registry().visible_definitions()
    decision = route_agent_tools("忘掉之前的格式偏好。", definitions, mode="routed")

    assert decision.phase == "apply"
    assert "forget_agent_memory" in decision.tool_names
    assert "propose_agent_memory" not in decision.tool_names


def test_full_authorization_still_requires_explicit_command_evidence() -> None:
    ordinary_question = _route(
        "你能不能执行本地命令？", authorization_mode="full", include_command_candidate=True
    )
    explicit_command = _route(
        "运行 pytest 检查。", authorization_mode="full", include_command_candidate=True
    )
    ask_mode = _route("运行 pytest 检查。", authorization_mode="ask", include_command_candidate=True)
    auto_mode = _route("运行 pytest 检查。", authorization_mode="auto", include_command_candidate=True)

    assert "run_bash" not in ordinary_question.tool_names
    assert "run_bash" in explicit_command.tool_names
    assert "run_bash" not in ask_mode.tool_names
    assert "run_bash" not in auto_mode.tool_names


def test_shadow_and_off_modes_keep_the_existing_visible_tool_set() -> None:
    definitions = build_story_tool_registry().visible_definitions()
    expected = {item.name for item in definitions}

    for mode in ("off", "shadow"):
        decision = route_agent_tools(
            "把这段扩写成完整章节。", definitions, authorization_mode="ask", mode=mode
        )
        assert set(decision.tool_names) == expected


def test_routed_mode_always_declares_read_only_skill_tools() -> None:
    decision = _route("你好")

    assert {"list_skills", "view_skill"} <= set(decision.tool_names)


def test_retrying_adoption_of_seven_items_routes_only_to_material_apply():
    decision = _route("再试一次采用这 7 条")

    assert decision.phase == "apply"
    assert "materials_apply" in decision.profile_ids
    assert "materials.apply" in decision.capability_ids
    assert {"list_pending_proposals", "apply_story_proposals"} <= set(decision.tool_names)
    assert "stage_entity_change" not in decision.tool_names
    assert "stage_material_change" not in decision.tool_names


ROUTING_INTENT_MATRIX = (
    ("人物的详细设定你来完善下吧", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("你来完善一下顾宁的人物设定", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("帮我把林默的详细人物档案补齐", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("把林默和陆沉的关系补充下", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("补充一下故事线", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("把 7 人 × 6 字段的档案清单直接入库吧", ("materials_propose",), ("materials_apply", "chapter_apply")),
    ("帮我完善故事线", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("完善人物关系", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("请给角色补全背景设定", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("更新一下世界观里的港口规则", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("帮我补充南陵城地点资料", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("把顾宁的目标和经历加入人物资料", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("整理成待审的关系变更提案", ("materials_propose",), ("materials_apply", "chapter_apply")),
    ("请你来把人物设定完善下吧", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("读一下第三章", ("chapter_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("先看下第三章正文", ("chapter_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("读取第 3 章", ("chapter_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("帮我看看章节三", ("chapter_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("读一下人物设定", ("materials_read",), ("chapter_read", "materials_propose", "materials_apply")),
    ("读一下人物资料有哪些内容", ("materials_read",), ("chapter_read", "materials_propose", "materials_apply")),
    ("查看世界档案", ("materials_read",), ("chapter_read", "materials_propose", "materials_apply")),
    ("帮我读一下顾宁的人物关系", ("materials_read",), ("chapter_read", "materials_propose", "materials_apply")),
    ("人物设定有哪些问题", ("materials_read",), ("chapter_read", "materials_propose", "materials_apply")),
    ("查一下故事线现状", ("materials_read",), ("chapter_read", "materials_propose", "materials_apply")),
    ("把刚才确认的人物资料入库", ("materials_apply",), ("materials_propose", "chapter_apply")),
    ("将上面批准的提案落库", ("materials_apply",), ("materials_propose", "chapter_apply")),
    ("采纳这 7 条关系变更", ("materials_apply",), ("materials_propose", "chapter_apply")),
    ("通过刚才的提案并进库", ("materials_apply",), ("materials_propose", "chapter_apply")),
    ("确认采用这些资料", ("materials_apply",), ("materials_propose", "chapter_apply")),
    ("把刚才同意的设定写入正典", ("materials_apply",), ("materials_propose", "chapter_apply")),
    ("将已批准的人物候选保存到资料库", ("materials_apply",), ("materials_propose", "chapter_apply")),
    ("把刚才确认的故事线写入资料", ("materials_apply",), ("materials_propose", "chapter_apply")),
    ("先读第三章，再完善人物关系", ("chapter_read", "materials_write"), ("materials_apply", "chapter_apply")),
    ("先读人物设定，再补充故事线", ("materials_read", "materials_write"), ("chapter_read", "materials_apply", "chapter_apply")),
    ("读第三章；随后补充顾宁人物资料", ("chapter_read", "materials_write"), ("materials_apply", "chapter_apply")),
    ("读取世界设定，然后把林默的人物关系完善下", ("materials_read", "materials_write"), ("chapter_read", "materials_apply", "chapter_apply")),
    ("先读第二章，再把刚才批准的资料入库", ("chapter_read", "materials_apply"), ("materials_propose", "chapter_apply")),
    ("总结“完善人物设定”这句话", (), ("materials_propose", "materials_apply", "chapter_apply")),
    ("引用：“完善人物设定”", (), ("materials_propose", "materials_apply", "chapter_apply")),
    ("```text\n补充故事线\n```", (), ("materials_propose", "materials_apply", "chapter_apply")),
    ("> 把刚才确认的人物资料入库", (), ("materials_propose", "materials_apply", "chapter_apply")),
    ("昨天我让你补关系，现在只看看结果", (), ("materials_propose", "materials_apply", "chapter_apply")),
    ("昨天要求修改人物资料，今天只看设定", ("materials_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("如果完善人物设定，会造成什么影响？", ("materials_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("要不要补充林默和陆沉的关系？", (), ("materials_propose", "materials_apply", "chapter_apply")),
    ("补充说明一下人物关系有什么影响", ("materials_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("说明一下人物关系", ("materials_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("查询一下人物关系", ("materials_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("不要入库，先完善人物设定", ("materials_propose",), ("materials_apply", "chapter_apply")),
    ("完善人物设定，但不要生成提案", (), ("materials_propose", "materials_apply", "chapter_apply")),
    ("补充人物关系，但不要生成提案", (), ("materials_propose", "materials_apply", "chapter_apply")),
    ("不要改第三章，但补充人物资料", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("不要修改人物资料，只读第三章", ("chapter_read",), ("materials_read", "materials_propose", "materials_apply", "chapter_apply")),
    ("先别补关系，我想了解当前人物设定", ("materials_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("你昨天补完的人物关系怎么样了", (), ("materials_propose", "materials_apply", "chapter_apply")),
    ("讨论一下如何完善人物设定", ("materials_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("读一下", (), ("chapter_read", "materials_propose", "materials_apply", "chapter_apply")),
    ("把这些资料写入", ("materials_write",), ("materials_propose", "chapter_apply")),
    ("写入", (), ("materials_apply", "chapter_apply")),
    ("故事线怎么发展", ("story_direction",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("完善人物设定，但不要采纳", ("materials_write",), ("materials_apply", "chapter_apply")),
    ("先补充人物设定，随后不要生成提案", (), ("materials_propose", "materials_apply", "chapter_apply")),
    ("人物设定怎么完善", ("materials_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("完善人物设定后要不要入库？", (), ("materials_propose", "materials_apply", "chapter_apply")),
    ("把“补充故事线”翻译成英文", (), ("materials_propose", "materials_apply", "chapter_apply")),
    ("补充关系和说明关系的区别", ("materials_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("人物设定有哪些问题，我该如何完善", ("materials_read",), ("materials_propose", "materials_apply", "chapter_apply")),
    ("读一下第三章并总结人物关系", ("chapter_read", "materials_read"), ("materials_propose", "materials_apply", "chapter_apply")),
    ("先看看第三章，再阅读人物设定", ("chapter_read", "materials_read"), ("materials_propose", "materials_apply", "chapter_apply")),
    ("把刚才确认的资料入库", ("materials_apply",), ("materials_propose", "chapter_apply")),
    ("把刚才确认的故事线入库", ("materials_apply",), ("materials_propose", "chapter_apply")),
    ("写入人物设定", ("materials_write",), ("materials_propose", "chapter_apply")),
    ("补充人物关系后，读一下第三章", ("materials_write", "chapter_read"), ("materials_apply", "chapter_apply")),
)


def test_routing_intent_matrix_has_at_least_sixty_cases():
    assert len(ROUTING_INTENT_MATRIX) >= 60


@pytest.mark.parametrize(("prompt", "required_profiles", "forbidden_profiles"), ROUTING_INTENT_MATRIX)
def test_routing_intent_matrix(prompt, required_profiles, forbidden_profiles):
    decision = _route(prompt)
    routed = set(decision.profile_ids)
    assert set(required_profiles) <= routed
    assert set(forbidden_profiles).isdisjoint(routed)
    for profile_id in required_profiles:
        profile = next(row for row in ROUTING_PROFILES if row.id == profile_id)
        assert profile.phase in {"read", "generate", "propose", "apply"}
        assert set(profile.required_capabilities) <= set(decision.capability_ids)


@pytest.mark.parametrize(("prompt", "required_profiles"), [
    ("对照第二章和第三章的正文。", {"chapter_read"}),
    ("生成第五章的下一段正文。", {"chapter_generate"}),
    ("把这段扩成一个章节。", {"chapter_generate"}),
    ("起草顾宁在茶馆的对白。", {"chapter_generate"}),
    ("用这版替换第四章开头。", {"chapter_apply"}),
    ("按我批准的内容更新当前正文。", {"chapter_apply"}),
    ("把这段替换到当前正文。", {"chapter_apply"}),
    ("应用这项修改到第三章。", {"chapter_apply"}),
    ("把已确认的新段落写回章节。", {"chapter_apply"}),
    ("读一下这个世界的魔法规则。", {"materials_read"}),
    ("不要修改人物关系，告诉我它现在是什么。", {"materials_read"}),
    ("不要把顾宁的档案写进正典，先给我一条可审阅候选。", {"materials_propose"}),
    ("不要应用修改，只提一条新的设定候选。", {"materials_propose"}),
    ("这项已经确认，直接应用当前提案。", {"materials_apply"}),
    ("为陆遥补充一段航海经历，先存成待审变更。", {"materials_propose"}),
    ("为陆遥补充一段航海经历。", {"materials_write"}),
    ("新增人物温禾，先提出档案草案。", {"materials_propose"}),
    ("批准当前人物提案并纳入正典。", {"materials_apply"}),
    ("先读一下第三章，再续写下一段候选。", {"chapter_read", "chapter_generate"}),
    ("读取第二章正文，并检查其中的人物引用。", {"chapter_read", "semantics"}),
    ("看一下第三章，再找出本章的称呼与别名问题。", {"chapter_read", "semantics"}),
    ("先查看项目问题清单，然后生成一份全书连续性审阅报告。", {"diagnostics", "review"}),
    ("读取第二章蓝图，再提出一个新的目标与冲突候选。", {"blueprint", "blueprint_propose"}),
    ("先看看本章蓝图，然后给出一份可审阅的调整提案。", {"blueprint", "blueprint_propose"}),
    ("先看看本章蓝图，然后提出一份可审阅的章节蓝图调整提案。", {"blueprint", "blueprint_propose"}),
])
def test_fr08_development_action_and_multitask_gaps(prompt, required_profiles):
    decision = _route(prompt)

    assert set(required_profiles) <= set(decision.profile_ids)


@pytest.mark.parametrize(("prompt", "forbidden_profiles"), [
    ("指出这句请求里的写入目标，不要执行：“把确认稿写入第四章。”", {"chapter_apply", "materials_apply"}),
    ("把引号中的人物资料请求改得更礼貌，不要查询故事库：“查一下顾宁的身份。”", {"materials_read", "materials_apply"}),
    ("把“删除这条记忆”改写成疑问句，不要操作项目记忆。", {"memory_forget", "memory_propose", "chapter_generate"}),
    ("上回我让你查顾宁身份，这次不用再查，只复述我当时问了什么。", {"materials_read"}),
    ("上次问过人物关系，这里只是回忆那次对话，不需要再次查询。", {"materials_read"}),
    ("昨天讨论过一个世界设定提案，今天只确认讨论内容，不要重新提案。", {"materials_read", "materials_propose", "materials_apply"}),
    ("举例说明如何查询人物资料，但不要真的访问故事库。", {"materials_read"}),
    ("假设我想把确认稿写进正文，需要经过什么步骤？现在只讨论流程。", {"chapter_apply"}),
    ("把那份候选应用一下。", {"materials_apply", "materials_propose"}),
])
def test_fr08_development_quote_history_and_ambiguous_targets_do_not_route_actions(prompt, forbidden_profiles):
    decision = _route(prompt)

    assert set(forbidden_profiles).isdisjoint(decision.profile_ids)
    assert not ({"write_chapter", "apply_story_proposals", "stage_material_change"} & set(decision.tool_names))


def test_candidate_addition_does_not_also_route_a_material_read():
    decision = _route("把这条事实加进候选，不直接入库。")

    assert "materials_propose" in decision.profile_ids
    assert "materials_write" not in decision.profile_ids
    assert "stage_fact_change" in decision.tool_names
    assert "write_fact_change" not in decision.tool_names


def test_blueprint_actions_do_not_route_chapter_body_reader():
    decision = _route("先看看本章蓝图，然后给出一份可审阅的调整提案。")

    assert {"blueprint", "blueprint_propose"} <= set(decision.profile_ids)
    assert "chapter_read" not in decision.profile_ids
    assert "materials_propose" not in decision.profile_ids


def test_semantic_none_trace_records_weak_profile_removed_by_merge():
    definitions = build_story_tool_registry().visible_definitions()
    decision = route_agent_tools(
        "人物设定",
        definitions,
        mode="routed",
        semantic_priority="decision_first",
        semantic_status="none",
    )

    trace = _routing_trace_record(
        context=SimpleNamespace(attempt_id="attempt-a"),
        decision=decision,
        semantic_outcome={"trace": {"result_source": "model", "choice": "none"}},
        semantic_called=True,
        router=None,
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_strategy="decision_first",
        history_evidence=["current_author"],
        duration_ms=0,
        catalog_version="capability-catalog-v2",
    )

    assert trace["semantic_decision"]["replaced_weak_profile_ids"] == ["materials_read"]


def test_chapter_apply_exposes_continuity_handoff_tools_without_widening_read_or_generate():
    apply_decision = _route("把刚才的版本写入第三章")
    assert "chapter_apply" in apply_decision.profile_ids
    assert {
        "write_chapter",
        "read_blueprint",
        "read_chapter_settlement",
        "run_chapter_settlement",
        "propose_canon_from_settlement",
    } <= set(apply_decision.tool_names)

    generate_decision = _route("续写第三章")
    assert "chapter_generate" in generate_decision.profile_ids
    assert "write_chapter" not in generate_decision.tool_names

    blueprint_read = _route("看看这一章的蓝图。")
    assert blueprint_read.phase == "read"
    assert "read_blueprint" in blueprint_read.tool_names
    assert "write_chapter" not in blueprint_read.tool_names
    assert "run_chapter_settlement" not in blueprint_read.tool_names
    assert "propose_canon_from_settlement" not in blueprint_read.tool_names


def test_settlement_and_blind_reader_prompts_route_directly_on_first_turn():
    settle_decision = _route("帮我结算目前所有章节章并核对正典")
    assert {
        "list_story_chapters",
        "read_chapter_settlement",
        "run_chapter_settlement",
        "propose_canon_from_settlement",
    } <= set(settle_decision.tool_names)

    blind_decision = _route("对第5章做一次盲读审稿和接缝检查")
    assert {
        "run_blind_reader_review",
        "run_chapter_seam_review",
    } <= set(blind_decision.tool_names)
