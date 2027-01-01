"""The primary author can invoke a bounded workflow before any discovery."""
from __future__ import annotations

from dataclasses import replace

import pytest
from pydantic import ValidationError

from backend.agent_core.messages import to_tool_declaration
from backend.agent_core.types import Model
from backend.agent_runtime.compact_tools import project_tools
from backend.agent_runtime.extensions import base_only
from backend.agent_runtime.runner import CoreHarness
from backend.agent_runtime.tool_exposure import ToolExposureManifest, declaration_budget_tokens
from backend.agent_tools import build_story_tool_registry
from tests.agent_runtime.test_first_batch_recommendation import workspace  # noqa: F401
from tests.test_agent_plot_workflow import _formal, task as task


def _check_checkpoint_scope(harness, ctx, exposed, manifest):
    # A checkpoint rebuild starts with all tools from the deployment.
    restored = harness._attach_routing_metadata(
        replace(ctx, available_tool_names=exposed.available_tool_names), manifest,
        candidate_names=set(exposed.deployable_tool_names), registry_definitions=harness.registry.definitions(),
        runtime_state={}, declaration_budget=declaration_budget_tokens(None), capacity_limited_groups=set(),
    )
    for key in ("_tool_routing_candidate_names", "_tool_routing_eligible_groups", "_tool_routing_capability_tools"):
        assert restored.context_snapshot[key] == exposed.context_snapshot[key], key


@pytest.fixture
def author(workspace):  # noqa: F811
    _, _, ctx = workspace
    return replace(ctx, context_snapshot={
        "scope": "author", "_intent_source": "author", "_intent_task": "chat",
        "_intent_policy_version": 1, "_creative_workflow_version": 1,
        "_creation_request": {"instance": "fixture", "action": "lookup", "version": 0},
        "write_policy": "no_write",
    })


def test_workflow_tool_only_accepts_read_requests():
    tool = build_story_tool_registry().get("creative_workflow")
    assert tool.access == "read" and not tool.requires_approval and not tool.side_effects
    assert tool.max_result_chars == 6_000
    for kind in ("inspect", "prepare", "propose"):
        assert tool.args_model.model_validate({"action": kind}).workflow == "book_creation"
    for name in ("book_creation", "book_blueprint", "material_building"):
        assert tool.args_model.model_validate({"action": "prepare", "workflow": name}).workflow == name
    for invalid in ({}, {"action": "start"}, {"action": "advance"}, {"action": "adopt"},
                    {"action": "prepare", "project_id": "other"}, {"action": "prepare", "step": "save"}):
        with pytest.raises(ValidationError):
            tool.args_model.model_validate(invalid)


def test_workflow_is_an_optional_context_operation_in_both_legacy_and_new_catalogs():
    from backend.agent_tool_routing import discoverable_capability_members

    readers = {"get_current_context", "search_story_context", "open_story_knowledge"}
    for optionals in (set(), {"suggest_creation_step"}, {"creative_workflow"},
                      {"creative_workflow", "suggest_creation_step"}):
        available = readers | optionals
        groups = discoverable_capability_members(
            registered_names=available, candidate_names=available, scoped_reads=False,
        )
        assert set(groups) == {"story.context"}
        assert set(groups["story.context"]) == available


def test_workflow_projection_keeps_legacy_goal_names_and_replays_the_current_read_only_family():
    from tests.agent_runtime.test_compact_tool_wire import declarations

    catalog = declarations()
    legacy = project_tools([tool for tool in catalog if tool.name != "creative_workflow"])
    current = project_tools(catalog)
    assert legacy.encode("get_goal", {}) == ("get_goal", {})
    assert current.encode("get_goal", {}) == ("yx_context", {"op": "get_goal"})
    assert current.decode("yx_context", {"op": "get_goal"}) == ("get_goal", {})
    assert not {"update_goal", "create_goal", "creative_workflow"}.intersection(current.members["yx_context"])
    reduced = project_tools([tool for tool in catalog if tool.name != "get_goal"])
    assert reduced.encode("get_goal", {}) == current.encode("get_goal", {})
    for projection in (legacy, reduced):
        with pytest.raises(ValueError):
            projection.decode("yx_context", {"op": "get_goal"})


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,authorization,window", [
    ("routed", "ask", 8192), ("routed", "auto", 65536),
    ("off", "full", 65536), ("shadow", "full", 65536),
])
async def test_native_workflow_available_before_and_after_discovery_and_resume(author, mode, authorization, window):
    model = Model(id="fixture", provider="openai", context_window=window, max_output_tokens=1024)
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode=mode, model=model)
    ctx = replace(author, authorization_mode=authorization)
    exposed, tools, manifest = await harness._prepare_exposure(ctx, "这个文风还可以")
    assert "creative_workflow" in manifest.initial_tool_names
    assert set(manifest.author_constraints) >= {"no_write"}
    assert ToolExposureManifest.from_record(manifest.to_record()) == manifest
    assert len(manifest.selected_tool_names) <= 128
    assert manifest.schema_estimated_tokens <= declaration_budget_tokens(window)
    projection = project_tools([to_tool_declaration(tool) for tool in tools])
    tool, = [t for t in projection.declarations if t.name == "creative_workflow"]
    assert set(tool.parameters["properties"]) == {"action", "workflow"}
    assert "prepare" in tool.description
    assert all(tool.name not in members for members in projection.members.values())
    if mode == "routed":
        _, _, expanded, _, outcomes = harness._expand_exposure(exposed, manifest, ["story.context"])
        assert outcomes["story.context"] and "creative_workflow" in expanded.selected_tool_names
    restored = replace(ctx, context_snapshot={**ctx.context_snapshot, "_agent_tool_exposure_manifest": manifest.to_record()})
    _, _, replay = await harness._prepare_exposure(restored, "继续")
    assert replay == manifest


@pytest.mark.asyncio
@pytest.mark.parametrize("restriction", [
    {"_creative_workflow_version": None}, {"_intent_source": "dispatch"}, {"scope": "pov"},
    {"work_scope": "selection"}, {"reader_position_id": "old"}, {"viewer_entity_id": "hero"},
    {"_plot_phase": "edit"}, {"child_run_id": "child"}, {"excluded_source_ids": ["hidden"]},
    {"_workflow_offer": "choose_plot"}, {"kind": "planstep"}, {"goal_id": "goal"},
    {"creative_team": {"independent_branches": True}}, {"_creative_workflow_version": True},
    {"_creation_request": None}, "no_novel", "limited",
])
async def test_workflow_unavailable_in_legacy_restricted_or_uninstalled_scopes(author, restriction):
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed",
                          enabled_extensions=base_only() if restriction == "no_novel" else None)
    turn = replace(author, context_snapshot={**author.context_snapshot,
                                             **(restriction if isinstance(restriction, dict) else {})},
                   allowed_tool_names=frozenset({"request_tool_capabilities"}) if restriction == "limited" else None)
    exposed, _, manifest = await harness._prepare_exposure(turn, "开书吧")
    assert "creative_workflow" not in manifest.selected_tool_names
    assert "creative_workflow" not in exposed.deployable_tool_names
    _, _, _, added, _ = harness._expand_exposure(exposed, manifest, ["story.context"])
    assert "creative_workflow" not in added


@pytest.mark.parametrize("phase,required,limit", [
    ("plan", {"ask_user_question", "read_chapter", "read_blueprint", "stage_blueprint_proposal",
              "search_story_context", "stage_plot_graph", "validate_plot_graph", "request_plot_confirmation"}, 8_400),
    ("edit", {"ask_user_question", "read_plot_graph", "read_plot_node", "get_plot_changes",
              "validate_plot_graph", "propose_plot_patch"}, 5_500),
    ("draft", {"read_chapter"}, 3_200),
    ("rewrite", {"read_chapter"}, 3_200),
])
def test_scoped_workflow_keeps_phase_tools_and_defers_unrelated_readers(task, phase, required, limit):
    import asyncio

    from backend.agent_core.types import UserMessage
    from backend.agent_harness import instruction_capability_catalog

    base = _formal(task, phase)
    prompt = "请编排本章剧情图，交我审阅。"
    ctx = replace(base, context_snapshot={**base.context_snapshot, "_workflow_context_version": 1})
    old = replace(base, context_snapshot={k: v for k, v in base.context_snapshot.items()
                                         if k != "_workflow_context_version"})
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    controller = harness._exposure_controller
    controller._session_tool_cache.remember(ctx, ("list_directory", "read_file", "read_document", "search_files"))
    exposed, tools, first = asyncio.run(controller.prepare_exposure(
        ctx, prompt, message_history=[UserMessage(content="之前的任务")],
    ))
    legacy, _, before = asyncio.run(controller.prepare_exposure(old, prompt))
    names = {tool.name for tool in tools}
    assert names == set(first.initial_tool_names) == set(first.routing_trace["final"]["tool_names"])
    assert required | {"creative_workflow", "tool_search", "request_tool_capabilities", "view_skill"} <= names
    assert not names.intersection({
        "run_chapter_settlement", "propose_canon_from_settlement", "delegate_readonly_analysis",
        "delegate_staged_task", "manage_subagents", "define_subagent", "list_skills",
        "read_file", "web_fetch", "calculate", "get_current_context",
    })
    assert ("propose_plot_patch" in names) == (phase == "edit")
    assert first.schema_bytes <= limit and first.schema_bytes < before.schema_bytes
    assert exposed.context_snapshot["_tool_routing_compact_catalog"]
    assert not legacy.context_snapshot["_tool_routing_compact_catalog"]
    assert len(instruction_capability_catalog(exposed)) < len(instruction_capability_catalog(legacy))
    assert (exposed.context_snapshot["_tool_routing_candidate_names"]
            == legacy.context_snapshot["_tool_routing_candidate_names"])
    _check_checkpoint_scope(harness, ctx, exposed, first)
    group = "workspace.read" if phase in {"plan", "edit"} else "materials.read"
    requested = "read_file" if group == "workspace.read" else "get_material_detail"
    after, _, expanded, added, outcomes = controller.expand_exposure(exposed, first, [group])
    assert outcomes[group] and requested in added
    assert not {"run_chapter_settlement", "propose_canon_from_settlement", "delegate_readonly_analysis"} & added
    assert instruction_capability_catalog(after) == instruction_capability_catalog(exposed)
    resume = replace(ctx, context_snapshot={**ctx.context_snapshot,
                                             "_agent_tool_exposure_manifest": expanded.to_record()})
    restored, _, replay = asyncio.run(controller.prepare_exposure(resume, "继续"))
    assert replay == expanded
    assert instruction_capability_catalog(restored) == instruction_capability_catalog(exposed)


@pytest.mark.asyncio
@pytest.mark.parametrize("step", ["plan_chapter", "review_consistency"])
async def test_chapter_discussion_defers_research_without_losing_discovery(author, step):
    snapshot = {
        **author.context_snapshot, "_workflow_context_version": 1, "chapter_id": "c",
        "_creation_request": {**author.context_snapshot["_creation_request"], "chapter_steps": 1,
                              "chapter_id": "c"},
        "_creation_guidance": {"phase": "chapter_planning", "chapter": {"progress": {"step": step}}},
    }
    prompt = "先看看这章怎么安排"
    if step == "review_consistency":
        snapshot.update(workflow="continuity_check", _intent_task="continuity_check", _intent_source="explicit")
        snapshot["_creation_request"].update(action="report", workflow="consistency_review")
        prompt = "检查这章与蓝图、剧情图是否一致，只读。"
    ctx = replace(author, context_snapshot=snapshot)
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    exposed, _, first = await harness._prepare_exposure(ctx, prompt)
    names = set(first.initial_tool_names)
    assert {"creative_workflow", "tool_search", "request_tool_capabilities", "view_skill"} <= names
    assert ("read_chapter" in names) == (step == "review_consistency")
    assert not names.intersection({"web_fetch", "calculate", "list_skills", "list_story_chapters", "get_current_context"})
    _check_checkpoint_scope(harness, ctx, exposed, first)
    _, _, _, added, outcomes = harness._expand_exposure(exposed, first, ["skills.read", "math.calculate"])
    assert all(outcomes.values()) and {"list_skills", "calculate"} <= added
    old = replace(ctx, context_snapshot={k: v for k, v in snapshot.items() if k != "_workflow_context_version"})
    _, _, prior = await harness._prepare_exposure(old, prompt)
    assert first.schema_bytes < prior.schema_bytes
    assert {"web_fetch", "calculate", "list_skills"} <= set(prior.selected_tool_names)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["ask", "auto", "full"])
async def test_bound_chapter_proposal_needs_no_discovery_or_related_writes(author, mode):
    from backend.agent_blueprint_intent import bind_blueprint_request

    prompt = "请暂存一份本章蓝图提案供我审阅。"
    snapshot = {
        **author.context_snapshot, "_workflow_context_version": 1, "chapter_id": "c",
        "write_policy": "candidate_only",
        "_creation_request": {"action": "read", "chapter_steps": 1, "chapter_id": "c"},
    }
    bind_blueprint_request(prompt, snapshot)
    ctx = replace(author, context_snapshot=snapshot, authorization_mode=mode)
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    exposed, _, first = await harness._prepare_exposure(ctx, prompt)
    names = set(first.initial_tool_names)
    assert {"read_blueprint", "stage_blueprint_proposal", "creative_workflow"} <= names
    assert "candidate_only" in first.author_constraints
    assert not names.intersection({"web_search", "get_current_context", "list_story_chapters", "suggest_creation_step"})
    requirements = first.routing_trace["authorization"]["requirements"]
    requirement, = [r for r in requirements if r["tool_name"] == "stage_blueprint_proposal"]
    if mode == "ask":
        assert requirement["decision"] == "approval_required"
    assert {"run_chapter_settlement", "propose_canon_from_settlement"}.isdisjoint(exposed.deployable_tool_names)
    for restricted in (
        replace(ctx, allowed_tool_names=frozenset(names - {"stage_blueprint_proposal"})),
        replace(ctx, context_snapshot={**snapshot, "write_policy": "no_write"}),
        replace(ctx, context_snapshot={**snapshot, "_blueprint_request": None}),
        replace(ctx, context_snapshot={**snapshot, "_workflow_context_version": None}),
    ):
        _, _, limited = await harness._prepare_exposure(restricted, prompt)
        assert "stage_blueprint_proposal" not in limited.initial_tool_names
