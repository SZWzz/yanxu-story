"""Scope adjudication has one implementation owner with compatibility exports."""

from backend import agent_service, agent_tool_scope, agent_tools


def test_history_scope_owner_is_shared_by_service_and_compatibility_facade():
    owner = agent_tool_scope.scope_history_for_turn

    assert agent_tools.scope_history_for_turn is owner
    assert agent_service.scope_history_for_turn is owner


def test_scope_window_owner_is_shared_with_the_compatibility_facade():
    assert agent_tool_scope._scope_window is agent_tools._scope_window
    assert agent_tool_scope._unique_withheld is agent_tools._unique_withheld


def test_memory_read_handlers_have_one_adapter_owner():
    from backend import agent_tool_memory

    assert agent_tools._memory_gate is agent_tool_memory._memory_gate
    assert agent_tools._search_agent_memory is agent_tool_memory._search_agent_memory
    assert agent_tools._get_agent_memory is agent_tool_memory._get_agent_memory


def test_memory_write_handlers_have_one_adapter_owner():
    from backend import agent_tool_memory
    from backend import agent_tool_contracts

    for name in (
        "_preview_propose_agent_memory",
        "_propose_agent_memory",
        "_preview_forget_agent_memory",
        "_forget_agent_memory",
    ):
        assert getattr(agent_tools, name) is getattr(agent_tool_memory, name)
    assert agent_tools._agent_idempotency_key is agent_tool_contracts._agent_idempotency_key


def test_direct_story_reads_share_scope_helpers_and_have_one_handler_owner():
    from backend import agent_tool_story_reads

    for name in ("_get_story_entity", "_get_story_relationship", "_get_story_fact", "_get_story_thread"):
        assert getattr(agent_tools, name) is getattr(agent_tool_story_reads, name)
    for name in ("_record_verdict", "_record_scope_details", "_project_direct_cognitive_record", "_scrub", "_withheld_record"):
        assert getattr(agent_tools, name) is getattr(agent_tool_scope, name)


def test_shared_scope_filter_policy_has_one_adapter_owner():
    from backend import agent_tool_scope_filters

    for name in (
        "_scope_partition",
        "scope_lookup_unavailable_for_model",
        "withheld_for_model",
        "_scope_filter_list",
        "_filter_note_path_list",
        "_filter_record_id_refs",
        "_scope_filter_tree",
        "_filter_embedded_json",
        "_scope_filter_diff",
    ):
        assert getattr(agent_tools, name) is getattr(agent_tool_scope_filters, name)


def test_story_context_bundle_and_queries_have_one_adapter_owner():
    from backend import agent_tool_context

    for name in (
        "_arg_or_turn",
        "_arg_list_or_turn",
        "_context_bundle",
        "_preview_story_context",
        "_search_story",
        "_search_story_context",
    ):
        assert getattr(agent_tools, name) is getattr(agent_tool_context, name)


def test_story_list_and_report_read_handlers_have_one_adapter_owner():
    from backend import agent_tool_story_reads

    for name in (
        "_get_story_project",
        "_analyze_chapter_semantics",
        "_find_story_semantic_references",
        "_list_story_audits",
        "_list_story_commits",
        "_diff_story_commit",
        "_get_story_card_set",
        "_get_story_narrative_run",
        "_list_story_setting_candidates",
        "_get_story_delivery",
        "_preview_story_delivery",
        "_list_story_chapters",
        "_list_story_entities",
        "_list_story_relationships",
        "_list_story_relation_types",
        "_list_story_facts",
        "_list_story_threads",
        "_get_story_graph",
        "_list_story_diagnostics",
        "_list_pending_proposals",
        "_narrative_store",
        "_list_story_card_sets",
        "_list_story_narrative_runs",
        "_list_story_draft_candidates",
        "_list_story_deliveries",
        "_read_chapter",
    ):
        assert getattr(agent_tools, name) is getattr(agent_tool_story_reads, name)
    assert agent_tools._get_story_rules_impl is agent_tool_story_reads._get_story_rules
    assert agent_tools._list_story_findings_impl is agent_tool_story_reads._list_story_findings


def test_story_read_pagination_helpers_have_scope_owner():
    assert agent_tools._sliced is agent_tool_scope._sliced
    assert agent_tools._chapter_verdict is agent_tool_scope._chapter_verdict


def test_command_and_git_adapters_have_one_owner():
    from backend import agent_tool_commands

    for name in (
        "WAIT_TIMEOUT_ERRORS",
        "_GIT_DIFF_HEADER",
        "_SAFE_COMMAND_OPTIONS",
        "_SAFE_COMMANDS",
        "_SAFE_GIT_SUBCOMMANDS",
        "_SAFE_GIT_GLOBAL_OPTIONS",
        "_SAFE_GIT_SUBCOMMAND_OPTIONS",
        "_decode_process_output",
        "_safe_process_environment",
        "_validate_workspace_argument",
        "_validate_git_argv",
        "_reject_high_risk_command",
        "_resolve_safe_executable",
        "_read_limited_output",
        "_execute_process",
        "_git_unavailable",
        "_run_bash",
        "_preview_run_bash",
        "_get_agent_runtime",
        "_git_header_paths",
        "_chapter_id_for_git_path",
        "_git_status_paths",
        "_filter_git_diff_by_scope",
        "_filter_git_status_by_scope",
        "_git_status",
        "_git_diff",
    ):
        assert getattr(agent_tools, name) is getattr(agent_tool_commands, name)


def test_narrative_workflow_handlers_have_one_adapter_owner():
    from backend import agent_tool_narrative_workflows

    for name in (
        "_narrative_draft_text",
        "_create_story_card_set",
        "_update_story_card",
        "_replace_story_card",
        "_select_story_card",
        "_discard_story_card_set",
        "_create_story_narrative_run",
        "_preview_run_story_narrative",
        "_create_story_setting_run",
        "_stage_story_draft_candidate",
        "_stage_story_setting_candidates",
        "_create_story_audit",
        "_create_story_delivery",
        "_ask_story_direction",
        "_draw_cards",
        "SCOPE_AUDIT_KEY",
    ):
        assert getattr(agent_tools, name) is getattr(agent_tool_narrative_workflows, name)
    # Preserve the facade's worker-injection seam while keeping the implementation single-owned.
    assert agent_tools._run_story_narrative_impl is agent_tool_narrative_workflows._run_story_narrative
