from __future__ import annotations

from backend.agent_tools import build_story_tool_registry
from backend.agent_tool_routing import ROUTING_PROFILES, route_agent_tools


def _route(prompt: str, *, authorization_mode: str = "ask", include_command_candidate: bool = False):
    registry = build_story_tool_registry()
    definitions = registry.visible_definitions()
    if include_command_candidate:
        definitions = [*definitions, registry.get("run_bash")]
    return route_agent_tools(prompt, definitions, authorization_mode=authorization_mode, mode="routed")


def test_chapter_generation_exposes_read_context_but_not_document_write() -> None:
    decision = _route("把这段扩写成完整章节。")

    assert decision.phase == "generate"
    assert "chapter_generate" in decision.profile_ids
    assert {"chapter.read", "story.context"} <= set(decision.capability_ids)
    assert "chapter.edit" not in decision.capability_ids
    assert "read_chapter" in decision.tool_names
    assert "write_chapter" not in decision.tool_names


def test_explicit_author_request_to_write_into_a_target_selects_apply_tools() -> None:
    decision = _route("把刚才的版本写入第三章。")

    assert decision.phase == "apply"
    assert "chapter_apply" in decision.profile_ids
    assert "chapter.edit" in decision.capability_ids
    assert "write_chapter" in decision.tool_names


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


def test_no_match_stays_on_minimal_tools_and_reports_discovery_fallback() -> None:
    decision = _route("你好")

    assert decision.profile_ids == ()
    assert decision.capability_ids == ()
    assert set(decision.tool_names) == {"ask_user_question", "request_tool_capabilities"}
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


def test_catalogued_negative_examples_do_not_route_their_declaring_profile() -> None:
    definitions = build_story_tool_registry().visible_definitions()
    false_positives = []

    for profile in ROUTING_PROFILES:
        for example in profile.negative_examples:
            decision = route_agent_tools(example, definitions, mode="routed")
            if profile.id in decision.profile_ids:
                false_positives.append((profile.id, example, decision.profile_ids))

    assert false_positives == []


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
    cases = (
        ("为第二章提出一个目标和冲突。", "blueprint_propose", "stage_blueprint_proposal"),
        ("新增顾宁的童年经历。", "materials_propose", "stage_entity_change"),
        ("记一下我的格式偏好。", "memory_propose", "propose_agent_memory"),
    )

    for prompt, profile_id, staged_tool in cases:
        decision = _route(prompt)

        assert decision.phase == "propose"
        assert profile_id in decision.profile_ids
        assert staged_tool in decision.tool_names
        assert "write_chapter" not in decision.tool_names
        assert "run_bash" not in decision.tool_names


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


def test_mixed_proposal_and_generation_keep_their_own_capability_phases() -> None:
    decision = _route("新增顾宁的童年经历，再续写第三章。")

    assert decision.phase == "generate"
    assert {"materials_propose", "chapter_generate"} <= set(decision.profile_ids)
    assert "stage_entity_change" in decision.tool_names
    assert {"read_chapter", "get_current_context"} <= set(decision.tool_names)
    assert "write_chapter" not in decision.tool_names
    assert "run_bash" not in decision.tool_names


def test_semantic_candidates_supplement_rules_without_elevating_phase() -> None:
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
    assert semantic_generate.profile_ids == ()
    assert semantic_generate.capability_ids == ()
    assert semantic_apply.semantic_profile_ids == ()
    assert "chapter.edit" not in semantic_apply.capability_ids

    unscoped_semantic = route_agent_tools(
        "你好", definitions, mode="routed", semantic_profile_ids=("chapter_read",), semantic_status="ready"
    )
    assert unscoped_semantic.profile_ids == ()
    assert unscoped_semantic.object_evidence == ()


def test_semantic_candidates_are_capped_even_when_the_backend_returns_too_many():
    definitions = build_story_tool_registry().visible_definitions()
    decision = route_agent_tools(
        "第三章内容",
        definitions,
        mode="routed",
        semantic_profile_ids=("chapter_read", "project_orientation", "materials_read", "semantics"),
        semantic_status="ready",
    )

    assert len(decision.semantic_profile_ids) <= 3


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
    assert not {"stage_entity_change", "stage_material_change", "write_chapter"} & set(decision.tool_names)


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
        item.profile_id == "materials_propose"
        and item.object_domain == "story.material"
        and item.evidence_ref.startswith("materials.propose.v1:")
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
