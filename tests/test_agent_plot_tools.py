"""Agent-facing contract for chapter planning, review and selected-route drafting."""

import asyncio
from dataclasses import replace

import pytest

from backend.agent_harness import instructions_for
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolArgsInvalid, ToolRejected
from backend.agent_tool_routing import analyze_agent_tool_routing, route_agent_tools
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore

READ = {"read_plot_graph", "read_plot_node", "get_plot_changes", "validate_plot_graph"}
STAGE = {"stage_plot_graph", "propose_plot_patch", "request_plot_confirmation"}


def context(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="甲")
    (tmp_path / "chapter.md").write_text("灯塔已熄。", encoding="utf-8")
    chapter = store.create_chapter(note_path="chapter.md", title="第一章")
    return AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={
            "chapter_id": chapter["id"],
            "workflow": "continue_chapter",
            "_plot_phase": "plan",
            "_plot_mode": "continue",
        },
    )


def invoke(name, ctx, args, call_id="c1"):
    return asyncio.run(build_story_tool_registry().invoke_tool_neutral(name, ctx, call_id, args))


def test_only_staged_plot_tools_and_routing():
    for phrase in ("故事走向", "查看剧情图"):
        assert "story.plot" in dict(analyze_agent_tool_routing(phrase).object_domains)
    registry = build_story_tool_registry()
    definitions = registry.visible_definitions()
    assert {d.name for d in definitions if "plot" in d.name} == READ | STAGE
    assert all(registry.get(name).access == "read" for name in READ)
    assert all(registry.get(name).access == "propose" for name in STAGE)
    assert registry.get("propose_plot_patch").requires_approval
    assert registry.get("request_plot_confirmation").preview is not None
    assert not registry.get("stage_plot_graph").requires_approval
    read = set(route_agent_tools("查看剧情图", definitions, mode="routed").tool_names)
    assert READ <= read and not read & STAGE
    stage = set(route_agent_tools("重推局部剧情", definitions, mode="routed").tool_names)
    assert STAGE | READ <= stage
    plan = set(route_agent_tools("续写本章", definitions, mode="routed", workflow_hint="plot_plan").tool_names)
    assert STAGE | {"stage_blueprint_proposal", "read_blueprint"} <= plan


def test_host_plot_phase_changes_guidance_without_reusing_prose_instructions(tmp_path):
    ctx = context(tmp_path)
    plan = instructions_for(ctx, None)
    assert all(s in plan for s in ("story-plan", "story-plot", "stage_plot_graph", "request_plot_confirmation"))
    assert "or any staging tool" not in plan
    assert "write only a continuation" not in plan
    for phase, marker in (("edit", "propose_plot_patch"), ("rewrite", "完整替换"), ("draft", "仅续写")):
        args = {**ctx.context_snapshot, "_plot_phase": phase, "_plot_instruction": "灯塔内的密约"}
        rendered = instructions_for(replace(ctx, context_snapshot=args), None)
        assert marker in rendered
        assert "灯塔内的密约" in rendered
        assert "write only a continuation" not in rendered
        if phase in ("draft", "rewrite"):
            assert "read_chapter({})" in rendered
            assert "章节标题" in rendered and "chapter_id" in rendered


@pytest.mark.parametrize("phase", ["draft", "rewrite"])
@pytest.mark.parametrize("mode", ["routed", "shadow", "off"])
def test_confirmed_plot_prose_only_declares_and_discovers_usable_readers(tmp_path, phase, mode):
    from backend.agent_runtime.tool_exposure_controller import ToolExposureController

    ctx = context(tmp_path)
    ctx = replace(ctx, context_snapshot={**ctx.context_snapshot, "_plot_phase": phase, "scope": "author"})
    controller = ToolExposureController(registry=build_story_tool_registry(), routing_mode=mode)
    exposed, tools, manifest = asyncio.run(controller.prepare_exposure(ctx, "作者已确认第 2 版剧情，续写本章。"))
    readers = {
        "list_skills", "view_skill", "tool_search", "request_tool_capabilities",
        "read_chapter", "get_story_rules", "get_story_entity", "get_material_detail",
        "get_material_state_at_position", "get_story_time_model",
    }
    names = {tool.name for tool in tools}
    assert {"view_skill", "read_chapter", "tool_search", "request_tool_capabilities"} <= names <= readers
    assert names == set(manifest.selected_tool_names)
    assert set(exposed.context_snapshot["_tool_routing_candidate_names"]) <= readers
    # Chinese prose guidance has deployment prerequisites independent of this phase.
    assert {"get_current_context", "read_chapter"} <= exposed.deployable_tool_names
    assert invoke("read_chapter", exposed, {})["content"] == "灯塔已熄。"

    for blocked in ("get_current_context", "list_story_chapters"):
        matches = invoke("tool_search", exposed, {"query": blocked})["matches"]
        assert all(hit["tool"] in readers for hit in matches)
        with pytest.raises(ToolRejected):
            invoke(blocked, exposed, {})
    groups = ["chapter.read", "story.context", "materials.read"]
    requested = invoke("request_tool_capabilities", exposed, {"groups": groups})
    assert requested["groups"][1]["status"] == "unavailable"
    _, expanded, _, added, outcomes = controller.expand_exposure(exposed, manifest, groups)
    assert outcomes == {"chapter.read": True, "story.context": False, "materials.read": True}
    assert {"get_story_rules", "get_material_detail"} <= {tool.name for tool in expanded} <= readers
    assert added <= readers


@pytest.mark.parametrize("mode", ["routed", "shadow", "off"])
def test_plot_edit_exposes_only_tools_the_host_can_execute(tmp_path, mode):
    from backend.agent_runtime.tool_exposure_controller import ToolExposureController

    ctx = context(tmp_path)
    ctx = replace(ctx, context_snapshot={**ctx.context_snapshot, "_plot_phase": "edit", "scope": "author"})
    registry = build_story_tool_registry()
    controller = ToolExposureController(registry=registry, routing_mode=mode)
    exposed, tools, manifest = asyncio.run(controller.prepare_exposure(ctx, "重推局部剧情，确认后写入正文"))
    candidates = set(exposed.context_snapshot["_tool_routing_candidate_names"])
    blocked = {
        "write_chapter", "request_plot_confirmation", "stage_plot_graph", "stage_chapter_draft_segment",
        "delegate_readonly_analysis", "run_bash", "write_file",
    }
    assert not candidates & blocked
    names = {tool.name for tool in tools}
    assert READ | {"propose_plot_patch", "view_skill", "ask_user_question"} <= names
    assert names == set(manifest.selected_tool_names) <= candidates
    assert not {hit["tool"] for hit in invoke("tool_search", exposed, {"query": "write_chapter"})["matches"]} & blocked
    _, expanded, _, added, _ = controller.expand_exposure(exposed, manifest, ["story.plot.propose", "chapter.edit"])
    assert {tool.name for tool in expanded} | added <= candidates


def test_confirmed_plot_readers_respect_custom_agent_limits_and_leave_planning_intact(tmp_path):
    from backend.agent_runtime.tool_exposure_controller import ToolExposureController

    controller = ToolExposureController(registry=build_story_tool_registry(), routing_mode="routed")
    ctx = context(tmp_path)
    allowed = frozenset({"list_story_chapters", "get_current_context", "view_skill", "tool_search"})
    ctx = replace(ctx, allowed_tool_names=allowed)
    _, tools, _ = asyncio.run(controller.prepare_exposure(ctx, "续写本章"))
    assert {"list_story_chapters", "get_current_context"} <= {tool.name for tool in tools}
    draft = replace(ctx, context_snapshot={**ctx.context_snapshot, "_plot_phase": "draft"})
    exposed, tools, _ = asyncio.run(controller.prepare_exposure(draft, "续写本章"))
    assert {tool.name for tool in tools} == {"view_skill", "tool_search"}
    assert "read_chapter" not in exposed.context_snapshot["_tool_routing_candidate_names"]


@pytest.mark.parametrize("phase", ["plan", "edit"])
def test_plot_guidance_requests_author_readable_scenes_in_both_phases(tmp_path, phase):
    ctx = context(tmp_path)
    snapshot = {**ctx.context_snapshot, "_plot_phase": phase, "_plot_instruction": "渡口"}
    prompt = instructions_for(replace(ctx, context_snapshot=snapshot), None)
    assert all(cue in prompt for cue in ("顺读", "全章", "关系图", "action", "outcome", "reason", "短句"))
    assert "单独读懂" in prompt and "字段名" in prompt
    if phase == "plan":
        assert "全章第一场" in prompt and "前一批" in prompt


def content(extra=False):
    first = {"id": "one", "title": "熄灯", "action": "按住开关", "outcome": "光线消失"}
    second = {"id": "two", "title": "误航", "action": "船长调头", "outcome": "驶入暗礁"}
    nodes = [first, second] if extra else [first]
    return {
        "nodes": nodes,
        "edges": [
            {
                "id": "link",
                "from": "one",
                "to": "two",
                "kind": "cause",
                "reason": "灯光消失，船长认错航道",
                "route_id": "main",
            }
        ]
        if extra
        else [],
        "routes": [{"id": "main", "title": "航道", "node_ids": [n["id"] for n in nodes]}],
        "selected_route_id": "main",
    }


def start(ctx):
    scope = f"chapter:{ctx.context_snapshot['chapter_id']}"
    bp = ctx.store.blueprint_service()
    draft = bp.stage_proposal(
        target_snapshot=bp.current(scope)["target_ref"],
        content={"kind": "chapter", "title": "第一章", "purpose": "熄灭灯塔"},
        source={"kind": "agent_tool_call", "id": "b1", "hash": "h", "session_id": "s1"},
        operation_id="bp-tool",
    )
    return {"content": content(), "blueprint_draft_id": draft["proposal"]["id"]}


def test_batches_review_patch_and_author_revision(tmp_path):
    ctx = context(tmp_path)
    initial = start(ctx)
    first = invoke("stage_plot_graph", ctx, initial)
    assert first["plot_event"] == "plot_build_started"
    assert first == invoke("stage_plot_graph", ctx, initial)
    identity = {"graph_id": first["graph_id"]}
    batch = {**identity, "expected_revision": first["revision"], "content": content(True)}
    step = invoke("stage_plot_graph", ctx, batch, "c2")
    assert step["plot_event"] == "plot_batch_saved"
    assert step["revision"] > first["revision"]
    assert invoke("read_plot_node", ctx, {**identity, "node_id": "two"}, "c3")["node"]["title"] == "误航"
    done = invoke("request_plot_confirmation", ctx, {**identity, "expected_revision": step["revision"]}, "c4")
    assert done["plot_event"] == "plot_review_required" and done["status"] == "review"
    assert done["chapter_id"] == ctx.context_snapshot["chapter_id"]
    edit = replace(
        ctx,
        turn_id="t2",
        context_snapshot={
            **ctx.context_snapshot,
            "_plot_phase": "edit",
            "_plot_node_ids": ["two"],
            "_plot_graph_id": first["graph_id"],
            "_plot_revision": done["revision"],
        },
    )
    changes = invoke("get_plot_changes", edit, {**identity, "since": first["revision"]})
    assert "two" in changes["items"][0]["changed_node_ids"]
    proposed = content(True)
    proposed["nodes"][1]["title"] = "触礁"
    patch = {**identity, "expected_revision": done["revision"], "reason": "突出后果", "content": proposed}
    staged = invoke("propose_plot_patch", edit, patch, "c5")
    assert staged["plot_event"] == "plot_patch_ready"
    read = invoke("read_plot_graph", edit, identity)
    assert read["nodes"][1]["title"] == "误航"
    assert (tmp_path / "chapter.md").read_text(encoding="utf-8") == "灯塔已熄。"


def test_plot_phase_target_and_authority_are_server_owned(tmp_path):
    ctx = context(tmp_path)
    initial = start(ctx)
    for field in ("confirmed", "session_id", "operation_id", "approval_mode", "mode", "origin_turn_id"):
        with pytest.raises(ToolArgsInvalid):
            invoke("stage_plot_graph", ctx, {**initial, field: "x"})
    for phase in ("", "edit", "draft"):
        other = replace(ctx, context_snapshot={**ctx.context_snapshot, "_plot_phase": phase})
        with pytest.raises(ToolRejected):
            invoke("stage_plot_graph", other, initial)
    unbound = {**ctx.context_snapshot, "chapter_id": "", "_plot_query": "帮我续写第二章"}
    explicit = {**initial, "chapter_id": ctx.context_snapshot["chapter_id"]}
    with pytest.raises(ToolRejected):
        invoke("stage_plot_graph", replace(ctx, context_snapshot=unbound), explicit)
    unbound["_plot_query"] = "帮我续写第一章"
    created = invoke("stage_plot_graph", replace(ctx, context_snapshot=unbound), explicit)
    for other in (replace(ctx, turn_id="other-turn"), replace(ctx, session_id="other-session")):
        with pytest.raises(ToolRejected):
            invoke("read_plot_graph", other, {"graph_id": created["graph_id"]})


@pytest.mark.parametrize("constraint", ["no_candidate", "no_write"])
def test_author_boundaries_cover_progress_even_under_full_mode(tmp_path, constraint):
    from backend.story_plot import PlotService

    ctx = context(tmp_path)
    initial = start(ctx)
    ctx = replace(
        ctx,
        authorization_mode="full",
        context_snapshot={
            **ctx.context_snapshot,
            "tool_exposure_manifest": {"author_constraints": [constraint]},
        },
    )
    with pytest.raises(ToolRejected, match=f"author_constraint_{constraint}"):
        invoke("stage_plot_graph", ctx, initial)
    assert not PlotService(ctx.store).list_graphs(ctx.context_snapshot["chapter_id"])


def test_existing_proposals_need_an_explicit_choice_before_plotting(tmp_path):
    ctx = context(tmp_path)
    initial = start(ctx)
    scope = f"chapter:{ctx.context_snapshot['chapter_id']}"
    bp = ctx.store.blueprint_service()
    alternative = bp.stage_proposal(
        target_snapshot=bp.current(scope)["target_ref"],
        content={"kind": "chapter", "title": "雾中渡口", "purpose": "遇到接头人"},
        source={"kind": "agent_tool_call", "id": "b2", "hash": "h2", "session_id": "s1"},
        operation_id="bp-second",
    )
    choices = invoke("read_blueprint", ctx, {})["plot_blueprints"]
    assert choices["selection_required"]
    assert {initial["blueprint_draft_id"], alternative["proposal"]["id"]} == {row["id"] for row in choices["choices"]}
    assert "selected_content" not in choices
    with pytest.raises(ToolRejected, match="plot_blueprint_choice"):
        invoke("stage_plot_graph", ctx, initial)
    selected = replace(ctx, context_snapshot={**ctx.context_snapshot, "_plot_query": "采用《雾中渡口》提案来续写"})
    with pytest.raises(ToolRejected, match="plot_blueprint_choice"):
        invoke("stage_plot_graph", selected, initial)
    fresh = invoke("read_blueprint", selected, {})["plot_blueprints"]
    assert fresh["selected_content"]["purpose"] == "遇到接头人"
    assert fresh["selected_id"] == alternative["proposal"]["id"]
    done = invoke("stage_plot_graph", selected, {**initial, "blueprint_draft_id": fresh["selected_id"]})
    assert done["status"] == "building"
    assert bp.current(scope)["adopted_revision_id"] is None


def test_planning_uses_the_same_explicit_target_for_the_blueprint(tmp_path):
    ctx = context(tmp_path)
    scope_key = f"chapter:{ctx.context_snapshot['chapter_id']}"
    bp = ctx.store.blueprint_service()
    args = {
        "scope_key": scope_key,
        "content": {"kind": "chapter", "title": "第一章", "purpose": "开场"},
        "expected_current_hash": bp.current(scope_key)["content_hash"],
    }
    ctx = replace(ctx, context_snapshot={**ctx.context_snapshot, "chapter_id": "", "_plot_query": "续写第2章"})
    with pytest.raises(ToolRejected, match="plot_target_required"):
        invoke("stage_blueprint_proposal", ctx, args)
    assert not bp.drafts(scope_key)["items"]


def test_review_and_patch_previews_bind_the_exact_version_and_source(tmp_path):
    ctx = context(tmp_path)
    result = invoke("stage_plot_graph", ctx, start(ctx))
    args = {"graph_id": result["graph_id"], "expected_revision": result["revision"]}
    registry = build_story_tool_registry()
    preview = registry.preview_call("request_plot_confirmation", ctx, args, operation_id="inspect")
    assert preview["after"]["nodes"][0]["title"] == "熄灯"
    assert preview["approval_baseline"]["target_id"] == result["graph_id"]
    assert preview["approval_baseline"]["revision"] == result["revision"]
    assert preview["approval_baseline"]["source_hash"]
    assert preview["approval_baseline"]["preview_hash"]
    with pytest.raises(ToolRejected):
        invoke("request_plot_confirmation", replace(ctx, authorization_mode="ask"), args, "c2")
    assert invoke("read_plot_graph", ctx, {"graph_id": result["graph_id"]})["status"] == "building"
    done = invoke("request_plot_confirmation", ctx, args, "c3")
    edit = replace(
        ctx,
        turn_id="t2",
        context_snapshot={
            **ctx.context_snapshot,
            "_plot_phase": "edit",
            "_plot_graph_id": done["graph_id"],
            "_plot_revision": done["revision"],
            "_plot_node_ids": ["one"],
        },
    )
    proposed = content()
    proposed["nodes"][0]["title"] = "熄灭灯光"
    patch = {**args, "expected_revision": done["revision"], "content": proposed, "reason": "补动作"}
    preview = registry.preview_call("propose_plot_patch", edit, patch, operation_id="inspect2")
    assert preview["before"]["nodes"][0]["title"] == "熄灯"
    assert preview["after"]["nodes"][0]["title"] == "熄灭灯光"


def test_agent_can_discover_both_plot_groups_even_in_a_narrow_batch():
    from backend.agent_tool_schemas import RequestToolCapabilitiesArgs

    groups = ["story.plot", "story.plot.propose"]
    assert RequestToolCapabilitiesArgs(groups=groups).groups == groups


def test_a_fresh_adopted_blueprint_wins_over_an_older_unselected_alternative(tmp_path):
    from test_story_plot import blueprint

    ctx = context(tmp_path)
    chapter_id = ctx.context_snapshot["chapter_id"]
    blueprint(ctx.store, chapter_id)
    alternative = start(ctx)
    with pytest.raises(ToolRejected, match="plot_blueprint_choice"):
        invoke("stage_plot_graph", ctx, alternative)
    selected = replace(
        ctx,
        context_snapshot={
            **ctx.context_snapshot,
            "_plot_query": f"选用提案 {alternative['blueprint_draft_id']}",
        },
    )
    with pytest.raises(ToolRejected, match="plot_blueprint_choice"):
        invoke("stage_plot_graph", selected, {"content": content()})
    assert invoke("stage_plot_graph", selected, alternative)["status"] == "building"
