"""Relationship maintenance can add a missing project type under the session grant."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace

import pytest

from backend.agent_authorization import decide_tool_authorization
from backend.agent_harness import ExecutionPlan, instructions_for
from backend.agent_runtime.runner import CoreHarness
from backend.agent_store import AgentStore
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolDeferred, ToolRejected
from backend.agent_tools import ToolLoopGuard, build_story_tool_registry
from backend.story_state import StoryStateStore


def run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def world(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    people = [store.create_entity(kind="character", name=name) for name in ("林默", "顾遥")]
    journal = AgentStore(store)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="relationship-maintenance", prompt="整理并补全人物关系")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="relation-test")
    context = AgentToolContext(
        project_id="alpha", session_id=session["id"], turn_id=turn["id"],
        run_id=attempt["run_id"], attempt_id=attempt["id"], store=store,
        notes_root=tmp_path, workspace_root=tmp_path, authorization_mode="auto",
        operation_journal=journal, defer_unapproved=True, context_snapshot={"scope": "author"},
    )
    return store, journal, people, context


TYPE_ARGS = {"label": "同门守望", "direction": "symmetric", "source_kinds": ["character"], "target_kinds": ["character"]}


def test_missing_type_uses_routine_authorization_and_accurate_guidance():
    registry = build_story_tool_registry()
    definition = registry.get("create_story_relation_type")
    assert decide_tool_authorization(definition, "auto").reason == "author_project_grant"
    assert decide_tool_authorization(definition, "ask").requires_user_approval
    assert decide_tool_authorization(definition, "full").allowed
    assert "after the author explicitly asks for a new type" not in definition.description
    assert "relationship maintenance" in definition.description
    # This permission change must not relax unrelated schema or external writes.
    assert decide_tool_authorization(registry.get("create_material_extension_field"), "auto").requires_user_approval


def test_maintenance_creates_type_then_relationship_without_separate_review(world, tmp_path):
    store, journal, people, context = world
    registry = build_story_tool_registry()
    harness = CoreHarness(registry, stream_fn=None, routing_mode="routed", routing_strategy="rules")
    exposed, _tools, manifest = run(harness._prepare_exposure(context, "整理并补全人物关系"))
    assert "create_story_relation_type" in manifest.selected_tool_names
    assert "list_story_relation_types" in manifest.selected_tool_names
    catalog = run(registry.invoke_tool_neutral("list_story_relation_types", exposed, "read-types", {}))
    assert not any(row["label"] == TYPE_ARGS["label"] for row in catalog["relation_types"])
    result = run(registry.invoke_tool_neutral("create_story_relation_type", exposed, "new-type", TYPE_ARGS))
    type_id = result["relation_type"]["id"]
    changed = run(registry.invoke_tool_neutral("write_relationship_change", exposed, "new-relation", {
        "action": "create", "source_entity_id": people[0]["id"], "target_entity_id": people[1]["id"],
        "relation_type": type_id, "direction": "symmetric", "notes": "作者要求整理的人物关系",
    }))
    assert changed["status"] == "committed"
    assert store.list_relationships()[0]["relation_type"] == type_id
    assert all(row["status"] == "applied" for row in journal.list_operations(context.turn_id))
    assert len(journal.list_operations(context.turn_id)) == 2
    assert StoryStateStore(tmp_path, project_id="beta").list_custom_relation_types() == []


@pytest.mark.parametrize("constraint", ["candidate_only", "no_write"])
@pytest.mark.parametrize("mode", ["auto", "full"])
def test_author_no_write_boundaries_also_block_type_definitions(world, constraint, mode):
    store, journal, _people, context = world
    context = replace(context, authorization_mode=mode, context_snapshot={
        "tool_exposure_manifest": {"selected_tool_names": ["create_story_relation_type"], "author_constraints": [constraint]},
    })
    with pytest.raises(ToolRejected, match=f"author_constraint_{constraint}"):
        run(build_story_tool_registry().invoke_tool_neutral("create_story_relation_type", context, "blocked-type", TYPE_ARGS))
    assert store.list_custom_relation_types() == []
    assert journal.list_operations(context.turn_id) == []


def test_ask_mode_still_previews_and_defers_type_creation(world):
    store, journal, _people, context = world
    registry = build_story_tool_registry()
    context = replace(context, authorization_mode="ask")
    preview = registry.preview_call("create_story_relation_type", context, TYPE_ARGS, operation_id="ask-type")
    assert preview["after"]["label"] == TYPE_ARGS["label"]
    with pytest.raises(ToolDeferred):
        run(registry.invoke_tool_neutral("create_story_relation_type", context, "ask-type", TYPE_ARGS))
    assert store.list_custom_relation_types() == []
    assert journal.list_operations(context.turn_id) == []


def test_relationship_instructions_cover_missing_types_and_result_reporting(world):
    _store, _journal, _people, context = world
    context = replace(context, available_tool_names=frozenset({"write_relationship_change", "create_story_relation_type"}))
    guidance = instructions_for(context, ExecutionPlan("direct"))
    assert "create_story_relation_type" in guidance
    assert "author's relationship maintenance request" in guidance
    assert "Report newly created types" in guidance


def test_replaying_created_type_returns_original_receipt(world):
    store, journal, _people, context = world
    registry = build_story_tool_registry()
    first = run(registry.invoke_tool_neutral("create_story_relation_type", context, "new-type", TYPE_ARGS))
    replayed = run(registry.invoke_tool_neutral("create_story_relation_type", context, "transport-retry", TYPE_ARGS))
    assert replayed == first
    assert len(store.list_custom_relation_types()) == 1
    assert len(journal.list_operations(context.turn_id)) == 1


def test_retry_plan_can_read_the_receipt_after_creation_changed_preconditions(world):
    store, journal, _people, context = world
    registry = build_story_tool_registry()
    first = run(registry.invoke_tool_neutral("create_story_relation_type", context, "new-type", TYPE_ARGS))
    retry = replace(context, loop_guard=ToolLoopGuard(require_inspection=True))
    assert run(registry.invoke_tool_neutral("create_story_relation_type", retry, "retry-type", TYPE_ARGS)) == first
    assert retry.loop_guard.verification_complete
    assert len(store.list_custom_relation_types()) == len(journal.list_operations(context.turn_id)) == 1


@pytest.mark.parametrize("tool_name", ["stage_relationship_change", "write_relationship_change"])
@pytest.mark.parametrize("use_alias", [False, True])
def test_existing_custom_type_is_reused_in_candidates_and_direct_writes(world, tool_name, use_alias):
    store, _journal, people, context = world
    definition = store.create_relation_type(**TYPE_ARGS, aliases=["守望同门"])
    result = run(build_story_tool_registry().invoke_tool_neutral(tool_name, context, "reuse-type", {
        "action": "create", "source_entity_id": people[0]["id"], "target_entity_id": people[1]["id"],
        "relation_type": "守望同门" if use_alias else definition["id"],
    }))
    if tool_name.startswith("stage_"):
        assert store.get_proposal(result["proposal_id"])["after"]["relation_type"] == definition["id"]
        assert store.list_relationships() == []
    else:
        assert result["status"] == "committed"
        assert store.list_relationships()[0]["relation_type"] == definition["id"]
    assert len(store.list_custom_relation_types()) == 1


def test_new_types_remain_subject_to_duplicate_and_domain_validation(world):
    store, _journal, people, context = world
    registry = build_story_tool_registry()
    definition = store.create_relation_type(**TYPE_ARGS)
    with pytest.raises(ToolRejected, match="already exists"):
        run(registry.invoke_tool_neutral("create_story_relation_type", context, "duplicate", TYPE_ARGS))
    args = {
        "action": "create", "source_entity_id": people[0]["id"], "target_entity_id": people[1]["id"],
        "relation_type": definition["id"], "direction": "directed",
    }
    with pytest.raises(ToolRejected, match="requires symmetric direction"):
        run(registry.invoke_tool_neutral("write_relationship_change", context, "wrong-direction", args))
    assert store.list_relationships() == []


def test_real_model_loop_can_create_and_use_a_missing_type(world):
    from backend.agent_core.messages import get_current_tools
    from backend.agent_core.types import AssistantMessage, StopReason, TextContent, ToolCall, ToolResultMessage
    from core_script import CoreScript

    store, journal, people, context = world

    class RelationScript(CoreScript):
        def _next_message(self, model_context):
            results = [message for message in model_context.messages if isinstance(message, ToolResultMessage)]
            declared = {tool.name for tool in get_current_tools(model_context.messages)}
            if not results:
                name, args = "list_story_relation_types", {}
            elif len(results) == 1:
                name, args = "create_story_relation_type", TYPE_ARGS
            elif len(results) == 2:
                receipt = json.loads("".join(block.text for block in results[-1].content if isinstance(block, TextContent)))
                name, args = "write_relationship_change", {
                    "action": "create", "source_entity_id": people[0]["id"], "target_entity_id": people[1]["id"],
                    "relation_type": receipt["relation_type"]["id"],
                }
            else:
                assert not any(message.is_error for message in results)
                return AssistantMessage(content=[TextContent(text="已新增同门守望类型，并保存人物关系。")], stop_reason=StopReason.STOP)
            assert name in declared
            return AssistantMessage(content=[ToolCall(id=f"relation-{len(results)}", name=name, arguments=args)], stop_reason=StopReason.TOOL_USE)

    events = []

    async def collect(event):
        events.append(event)

    harness = CoreHarness(build_story_tool_registry(), stream_fn=RelationScript(), routing_mode="routed", routing_strategy="rules")
    outcome = run(harness.run(prompt="整理并补全人物关系", context=context, on_event=collect))
    assert outcome.pending is None
    assert "已新增" in outcome.output
    assert not any(event.type == "approval_required" for event in events)
    assert len(store.list_relationships()) == 1
    assert len(journal.list_operations(context.turn_id)) == 2
