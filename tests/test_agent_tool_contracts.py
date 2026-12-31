from dataclasses import fields


def test_agent_tool_contracts_are_shared_with_the_compatibility_facade():
    from backend import agent_tool_contracts, agent_tools

    assert agent_tools.AgentToolContext is agent_tool_contracts.AgentToolContext
    assert agent_tools.ToolDefinition is agent_tool_contracts.ToolDefinition
    assert agent_tools.ToolAccess is agent_tool_contracts.ToolAccess
    assert agent_tools.ToolHandler is agent_tool_contracts.ToolHandler
    assert agent_tools.ToolPreview is agent_tool_contracts.ToolPreview
    assert tuple(field.name for field in fields(agent_tools.AgentToolContext)) == (
        "project_id",
        "session_id",
        "turn_id",
        "run_id",
        "attempt_id",
        "store",
        "notes_root",
        "workspace_root",
        "context_snapshot",
        "tool_call_id",
        "is_cancelled",
        "worker_id",
        "lease_token",
        "lease_is_valid",
        "approved_interactions",
        "declined_interactions",
        "operation_journal",
        "deployable_tool_names",
        "allowed_tool_names",
        "available_tool_names",
        "authorization_mode",
        "authorization_mode_ceiling",
        "loop_guard",
        "operation_id",
        "dispatch_meter",
        "approval_baseline",
        "defer_unapproved",
        "model_provider",
        "model_id",
        "model_context_window",
        "agent_store",
        "child_delegator",
        "model_action_id",
        "declaration_plan",
    )
    plan = next(field for field in fields(agent_tools.AgentToolContext) if field.name == "declaration_plan")
    assert plan.default is None and not plan.repr and not plan.compare


def test_agent_argument_schemas_are_shared_with_the_compatibility_facade():
    from backend import agent_tool_schemas, agent_tools

    for name in (
        "StrictToolArgs",
        "ListDirectoryArgs",
        "ReadFileArgs",
        "WriteFileArgs",
        "StageEntityChangeArgs",
        "StageRelationshipChangeArgs",
        "StageMaterialChangeArgs",
        "CreateCardSetArgs",
        "CreateAuditArgs",
        "CreateDeliveryArgs",
    ):
        assert getattr(agent_tools, name) is getattr(agent_tool_schemas, name)


def test_workspace_path_policy_is_shared_with_the_compatibility_facade():
    from backend import agent_tool_workspace, agent_tools

    assert agent_tools._workspace_root is agent_tool_workspace.workspace_root
    assert agent_tools._workspace_path_text is agent_tool_workspace.workspace_path_text
    assert agent_tools._workspace_path is agent_tool_workspace.workspace_path


def test_turn_scope_policy_is_shared_with_the_compatibility_facade():
    from backend import agent_tool_scope, agent_tools

    assert agent_tools.resolve_turn_scope is agent_tool_scope.resolve_turn_scope
    assert agent_tools._tool_scope is agent_tool_scope.tool_scope


def test_current_context_handler_is_shared_with_the_compatibility_facade():
    from backend import agent_tool_context, agent_tools

    assert agent_tools._get_current_context_impl is agent_tool_context.get_current_context


def test_file_read_handlers_are_shared_with_the_compatibility_facade():
    from backend import agent_tool_files, agent_tools

    assert agent_tools._list_directory_impl is agent_tool_files.list_directory
    assert agent_tools._read_file_impl is agent_tool_files.read_file
    assert agent_tools._search_files_impl is agent_tool_files.search_files


def test_file_write_handlers_are_shared_with_the_compatibility_facade():
    from backend import agent_tool_files, agent_tools

    assert agent_tools._preview_write_file_impl is agent_tool_files.preview_write_file
    assert agent_tools._write_file_impl is agent_tool_files.write_file
    assert agent_tools._preview_apply_patch_impl is agent_tool_files.preview_apply_patch
    assert agent_tools._apply_patch_impl is agent_tool_files.apply_patch


def test_story_proposal_handlers_are_shared_with_the_compatibility_facade():
    from backend import agent_tool_proposals, agent_tools

    for name in (
        "_source_revision",
        "_stage_typed_proposal",
        "_stage_entity_change",
        "_stage_relationship_change",
        "_stage_fact_change",
        "_stage_material_change",
        "_stage_thread_change",
        "_stage_chapter_change",
        "_stage_semantic_refactor",
        "_stage_story_change",
    ):
        assert getattr(agent_tools, name) is getattr(agent_tool_proposals, name)
