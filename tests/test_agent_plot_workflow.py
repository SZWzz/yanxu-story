"""A formal workflow read must never become a second plot or prose authority."""
from __future__ import annotations

import asyncio
from dataclasses import replace
import json

import pytest

from backend.agent_core.messages import get_current_tools
from backend.agent_harness import instructions_for
from backend.agent_plot_flow import bind_handoff, bind_plot_request, dispatch_plot, prepare_plot
from backend.agent_runtime.tool_exposure_controller import ToolExposureController
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tools import build_story_tool_registry
from backend.story_creation_guidance import bind_creation_intent
from test_agent_plot_tools import invoke
from test_plot_dispatch import approve, task as task, wait_terminal


def _formal(task, phase):
    host, plots, graph, _, path = task
    sid, cid = graph["session_id"], graph["chapter_id"]
    snapshot = {"chapter_id": cid, "scope": "author"}
    prompt, internal = "请编排本章剧情图，交我审阅。", None
    if phase == "edit":
        snapshot["plot_ref"] = {"graph_id": graph["id"], "revision": graph["revision"], "node_ids": ["n1"]}
        prompt = "重推这段剧情"
    elif phase in ("draft", "rewrite"):
        approved = approve(plots, graph, mode="rewrite" if phase == "rewrite" else "continue")
        snapshot["workflow"] = "continue_chapter"
        internal = graph["id"], approved["confirmation_id"]
    bind_plot_request(host, "alpha", sid, cid, prompt, snapshot, internal)
    assert snapshot["_plot_phase"] == phase
    bind_creation_intent(plots.store, sid, prompt, snapshot, internal=bool(internal))
    prepare_plot(host, "alpha", sid, snapshot)
    return bind_handoff(AgentToolContext(
        project_id="alpha", session_id=sid, turn_id="plot-turn", run_id="r", attempt_id="a",
        store=plots.store, notes_root=path.parent, agent_store=host._store("alpha"), context_snapshot=snapshot,
    ))


def _read(ctx, workflow="chapter_drafting", action="prepare"):
    return invoke("creative_workflow", ctx, {"workflow": workflow, "action": action})


def test_formal_plan_batches_current_reads_and_loads_planning_skill_only_for_missing_blueprint(task):
    ctx = _formal(task, "plan")
    ctx = replace(ctx, context_snapshot={**ctx.context_snapshot, "_workflow_context_version": 1})
    controller = ToolExposureController(registry=build_story_tool_registry(), routing_mode="routed")
    exposed, _, _ = asyncio.run(controller.prepare_exposure(ctx, "请编排本章剧情图"))
    prompt = instructions_for(exposed)
    assert "must load before substantive work): story-plot." in prompt
    assert "缺少可用蓝图时才读 story-plan" in prompt
    assert "同批" in prompt and "read_chapter" in prompt and "read_blueprint" in prompt
    assert all(cue in prompt for cue in (
        "selection_required", "selected_id", "ask_user_question", "validate_plot_graph", "request_plot_confirmation",
        "确认走向并起草", "不代为采用",
    ))
    legacy = dict(exposed.context_snapshot)
    del legacy["_workflow_context_version"]
    assert "must load before substantive work): story-plan, story-plot" in instructions_for(
        replace(exposed, context_snapshot=legacy)
    )


def test_plan_checkpoint_reuses_bound_chapter_and_saved_batch_receipts(task):
    ctx = _formal(task, "plan")
    ctx = replace(ctx, context_snapshot={**ctx.context_snapshot, "_workflow_context_version": 1})
    result = _read(ctx, "plot_orchestration")
    advice = result["instruction"]
    assert "read_chapter({})" in advice
    # Both a bare chapter_id and an unprefixed scope_key failed in the
    # live plot turn. Provide one copyable, validated call for either binding.
    cid = result["evidence"]["chapter_id"]
    wire = json.dumps({"scope_key": f"chapter:{cid}"}, separators=(",", ":"))
    assert f"read_blueprint({wire})" in advice
    assert "失败" in advice
    assert "一批" in advice and "scene_count" in advice and "版本" in advice
    assert "selected_id" in advice
    assert invoke("read_chapter", ctx, {})["chapter"]["id"] == result["evidence"]["chapter_id"]
    assert invoke("read_blueprint", ctx, json.loads(wire))["scope_key"] == f"chapter:{cid}"
    # A chapter identified in the author's query may have a handoff but no
    # default scope. Empty arguments would read the book or no body at all.
    unbound = replace(ctx, context_snapshot={**ctx.context_snapshot, "chapter_id": None})
    advice = _read(unbound, "plot_orchestration")["instruction"]
    assert "read_chapter({})" not in advice and "read_blueprint({})" not in advice
    assert "chapter_id" in advice and f"read_blueprint({wire})" in advice
    assert invoke("read_blueprint", unbound, json.loads(wire))["scope_key"] == f"chapter:{cid}"


@pytest.mark.parametrize("phase", ["plan", "edit", "draft", "rewrite"])
def test_only_new_formal_turns_add_one_native_reader_and_keep_existing_plot_contract(task, phase):
    ctx = _formal(task, phase)
    snapshot = ctx.context_snapshot
    assert snapshot.get("_creative_workflow_version") == 1 and "_creation_request" not in snapshot
    old = replace(ctx, context_snapshot={k: v for k, v in snapshot.items()
                                         if k not in {"_creative_workflow_version", "_workflow_context_version"}})
    controller = ToolExposureController(registry=build_story_tool_registry(), routing_mode="routed")
    exposed, tools, manifest = asyncio.run(controller.prepare_exposure(ctx, "续写本章"))
    legacy, prior, _ = asyncio.run(controller.prepare_exposure(old, "续写本章"))
    v1 = replace(ctx, context_snapshot={k: v for k, v in snapshot.items() if k != "_workflow_context_version"})
    _, prior_workflow, _ = asyncio.run(controller.prepare_exposure(v1, "续写本章"))
    assert {t.name for t in prior_workflow} == {t.name for t in prior} | {"creative_workflow"}
    assert {t.name for t in tools} <= {t.name for t in prior_workflow}
    assert "creative_workflow" in manifest.initial_tool_names
    assert set(exposed.context_snapshot["_tool_routing_candidate_names"]) == (
        set(legacy.context_snapshot["_tool_routing_candidate_names"]) | {"creative_workflow"}
    )
    workflow = "plot_orchestration" if phase in ("plan", "edit") else "chapter_drafting"
    reader, = [t for t in tools if t.name == "creative_workflow"]
    assert set(reader.parameters["required"]) == {"action", "workflow"}
    assert reader.parameters["properties"]["action"]["const"] == "prepare"
    assert reader.parameters["properties"]["workflow"]["const"] == workflow
    call = f"creative_workflow(action='prepare', workflow='{workflow}')"
    assert call in instructions_for(exposed)
    assert call not in instructions_for(legacy)
    limited = replace(ctx, allowed_tool_names=frozenset({"read_chapter", "request_tool_capabilities"}))
    custom, _, custom_manifest = asyncio.run(controller.prepare_exposure(limited, "续写本章"))
    assert "creative_workflow" not in custom_manifest.selected_tool_names
    assert call not in instructions_for(custom)
    restored = replace(ctx, context_snapshot={**snapshot, "_agent_tool_exposure_manifest": manifest.to_record()})
    replay, _, resumed = asyncio.run(controller.prepare_exposure(restored, "续写本章"))
    assert resumed == manifest and instructions_for(replay) == instructions_for(exposed)
    before = task[1].get(task[2]["id"])
    result = _read(exposed, workflow)
    assert result["phase"] == phase and result["workflow"] == workflow
    if phase == "plan":
        assert result["step"] == "plan_plot"
        assert "已采用版不传 blueprint_draft_id" in result["instruction"]
        assert "未建档" in result["instruction"] and "actors" in result["instruction"]
    assert result["checkpoint"]["writes"] == 0
    assert result["evidence"]["chapter_id"] == task[2]["chapter_id"]
    if phase in ("draft", "rewrite"):
        assert result["evidence"]["route_node_count"] == 3
        assert snapshot["_plot_confirmation_id"] not in json.dumps(result)
    assert not any(key in str(result) for key in ("确认令牌", "confirmation_id", "渡船靠岸", "弃用路线暗号青玉盒"))
    assert task[1].get(task[2]["id"]) == before
    with pytest.raises(ToolRejected):
        _read(old, workflow)


def test_plot_reader_refuses_unbound_authority_and_other_workflow_actions(task):
    ctx = _formal(task, "draft")
    for override in (
        {"scope": "reader"}, {"child_run_id": "child"}, {"excluded_source_ids": ["hidden"]},
        {"_intent_source": "author"}, {"_plot_confirmation_id": "expired"}, {"_plot_revision": -1},
        {"_plot_route_id": "r2"}, {"_creative_workflow_version": True}, {"chapter_id": "other"},
        {"_plot_handoff_hash": "changed"}, {"_plot_handoff_hash": None}, {"_plot_instruction": "{}"},
    ):
        with pytest.raises(ToolRejected):
            _read(replace(ctx, context_snapshot={**ctx.context_snapshot, **override}))
    for attr in ("allowed_tool_names", "available_tool_names", "deployable_tool_names"):
        with pytest.raises(ToolRejected):
            _read(replace(ctx, **{attr: frozenset({"read_chapter"})}))
    for changed in (replace(ctx, project_id="other"), replace(ctx, session_id="other")):
        with pytest.raises(ToolRejected):
            _read(changed)
    for workflow, action in (("plot_orchestration", "prepare"), ("book_creation", "prepare"),
                             ("chapter_drafting", "propose"), ("chapter_drafting", "inspect")):
        with pytest.raises(ToolRejected):
            _read(ctx, workflow, action)


def test_plot_reader_rejects_an_edit_outside_the_selected_route(task):
    ctx = _formal(task, "edit")
    changed = replace(ctx, context_snapshot={**ctx.context_snapshot, "_plot_node_ids": ["other"]})
    with pytest.raises(ToolRejected):
        _read(changed, "plot_orchestration")


def test_internal_dispatch_reads_confirmed_step_then_returns_a_reviewable_draft(task):
    host, plots, graph, script, path = task
    script.call_tools = ["creative_workflow"]
    script.args_for = {"creative_workflow": {"workflow": "chapter_drafting", "action": "prepare"}}

    async def run():
        await dispatch_plot(host, "alpha", approve(plots, graph))
        return await wait_terminal(host, graph)

    turn = asyncio.run(run())
    assert "creative_workflow" in {t.name for t in get_current_tools(script.calls[0].messages)}
    events = host._store("alpha").list_events(graph["session_id"])
    finished, = [e["payload"] for e in events if e["type"] == "tool_finished"]
    assert finished["tool_name"] == "creative_workflow" and finished["outcome"] == "success"
    assert turn["assistant_text"] == script.output_text
    assert plots.get(graph["id"])["status"] == "draft_ready"
    assert path.read_text(encoding="utf-8") == "渡船靠岸。"
