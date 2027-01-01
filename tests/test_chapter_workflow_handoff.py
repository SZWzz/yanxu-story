"""A workflow may prepare the next step but cannot choose or adopt a chapter."""
from dataclasses import replace

import pytest
from pydantic import ValidationError

from backend.agent_tools import build_story_tool_registry
from backend.story_creation_guidance import (
    bind_creation_intent, creation_guide_action, creation_guidance_instructions,
    creative_workflow, read_creation_guide, settle_creation_request,
)
from backend.story_state_base import StoryStateError
from tests.test_agent_workflow_materials import _adopt, ctx  # noqa: F401
from tests.test_story_plot import blueprint, graph_content


FLOWS = ("chapter_planning", "plot_orchestration", "chapter_drafting", "consistency_review")


def _act(c, action, **extra):
    version = read_creation_guide(c.store, c.notes_root, c.session_id)["control"]["version"]
    return creation_guide_action(c.store, c.notes_root, {
        "session_id": c.session_id, "action": action, "expected_version": version,
        "operation_id": f"test-{action}-{version}", **extra,
    })


def _turn(c, chapter=None, prompt="咱们下一步做什么？"):
    s = {"scope": "author", "write_policy": "no_write", "chapter_id": chapter}
    bind_creation_intent(c.store, c.session_id, prompt, s)
    s["_creation_guidance"] = settle_creation_request(c.store, c.notes_root, c.session_id, "turn", s["_creation_request"])
    return replace(c, context_snapshot=s)


@pytest.fixture
def opened(ctx):  # noqa: F811
    rev = _adopt(ctx, "海边的小邮局")
    _act(ctx, "start")
    _act(ctx, "skip_materials", book_revision_id=rev)
    return ctx


def _chapter(c):
    (c.notes_root / "1.md").write_text("", encoding="utf-8")
    return c.store.create_chapter(title="第一章 回信", note_path="1.md")["id"]


@pytest.mark.parametrize("field, items", [
    ("goals", ["她看见回信"]),
    ("scene_beats", [{"id": "s1", "text": "她翻过信封", "note": "看见日期"}]),
])
def test_bad_chapter_cards_are_rejected_before_approval(field, items):
    from backend.agent_tool_contracts import validate_tool_arguments
    from backend.agent_tool_outcomes import ToolArgsInvalid

    tool = build_story_tool_registry().get("stage_blueprint_proposal")
    args = {"scope_key": "chapter:c", "expected_current_hash": "a" * 64,
            "content": {"kind": "chapter", field: items}}
    with pytest.raises(ToolArgsInvalid, match=field):
        validate_tool_arguments(tool, args)


def test_bound_chapter_prompt_prioritizes_this_step_and_explains_proposal_fields(opened):
    c = _turn(opened, _chapter(opened))
    prompt = creation_guidance_instructions(c.context_snapshot)
    assert "workflow='chapter_planning'" in prompt
    assert "workflow='book_creation'" not in prompt
    assert "历史调用" in prompt
    proposal = creation_guidance_instructions({**c.context_snapshot, "_blueprint_request": {
        "scope_key": "chapter:" + c.context_snapshot["chapter_id"], "outline_only": False,
    }})
    for key in ("goals", "scene_beats", "action", "outcome", "expected_book_revision_id"):
        assert key in proposal


@pytest.mark.asyncio
async def test_bound_planning_starts_with_workflow_and_keeps_deeper_reads_discoverable(opened):
    from backend.agent_runtime.runner import CoreHarness
    prompt = "我已经选好了第一章。想先看这章怎么安排，别急着动笔。"
    c = _turn(opened, _chapter(opened), prompt)
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    exposed, _, manifest = await harness._prepare_exposure(c, prompt)
    assert "creative_workflow" in manifest.initial_tool_names
    assert not {"get_current_context", "list_story_chapters"} & set(manifest.initial_tool_names)
    facts = creative_workflow(exposed, "prepare", "chapter_planning")["evidence"]
    assert facts["book"]["excerpt"]["premise"] == "海边的小邮局"
    _, _, expanded, _, outcomes = harness._expand_exposure(exposed, manifest, ["chapter.read"])
    assert outcomes["chapter.read"] and "read_chapter" in expanded.selected_tool_names


def test_new_turn_advertises_chapter_workflows_but_no_authority(opened):
    c = _turn(opened)
    registry = build_story_tool_registry()
    tool = next(t for t in registry.visible_definitions(c) if t.name == "creative_workflow")
    for name in FLOWS:
        args = {"workflow": name, "action": "prepare"}
        assert tool.args_model.model_validate(args).workflow == name
        for key in ("chapter_id", "confirmation_id", "graph_id", "apply"):
            with pytest.raises(ValidationError):
                tool.args_model.model_validate({**args, key: "from-model"})
    legacy = replace(c, context_snapshot={**c.context_snapshot, "_creation_request": {
        k: v for k, v in c.context_snapshot["_creation_request"].items() if k != "chapter_steps"
    }})
    old = next(t for t in registry.visible_definitions(legacy) if t.name == "creative_workflow")
    assert old.args_model.model_json_schema()["title"] == "CreativeWorkflowArgs"
    with pytest.raises(ValidationError):
        old.args_model.model_validate({"action": "prepare", "workflow": "chapter_drafting"})
    assert not any(t.access != "read" for t in registry.visible_definitions(c))


@pytest.mark.parametrize("phase, workflow", [
    ("plan", "plot_orchestration"), ("draft", "chapter_drafting"), ("report", "consistency_review"),
])
def test_bound_step_declaration_cannot_select_an_unrelated_workflow(phase, workflow):
    from backend.story_creation_guidance import workflow_definition

    snapshot = ({"_plot_phase": phase} if phase != "report" else
                {"_creation_request": {"action": "report", "chapter_steps": 1}})
    definition = workflow_definition(snapshot, build_story_tool_registry().get("creative_workflow"))
    assert definition.args_model.model_validate({"action": "prepare", "workflow": workflow})
    with pytest.raises(ValidationError):
        definition.args_model.model_validate({"action": "prepare", "workflow": "material_building"})
    with pytest.raises(ValidationError):
        definition.args_model.model_validate({"action": "propose", "workflow": workflow})


def test_opening_plan_stops_for_author_chapter_selection(opened):
    c = _turn(opened)
    for workflow in FLOWS:
        result = creative_workflow(c, "prepare", workflow)
        assert result["step"] == "plan_chapter"
        assert result["checkpoint"]["handoff"] == "author"
        assert result["checkpoint"]["reason"] == "select_chapter"
        assert result["checkpoint"]["writes"] == 0
    assert not opened.store.list_chapters()


def test_explicit_report_keeps_author_target_without_starting_or_committing(ctx):  # noqa: F811
    c = ctx
    cid = _chapter(c)
    (c.notes_root / "1.md").write_text("柜台上有封信。", encoding="utf-8")
    s = {"scope": "author", "chapter_id": cid, "workflow": "continuity_check"}
    bind_creation_intent(c.store, c.session_id, "检查这一章", s)
    assert s.get("_creative_workflow_version") == 1
    assert s["_intent_task"] == "continuity_check" and s["_intent_source"] == "explicit"
    s["_creation_guidance"] = settle_creation_request(c.store, c.notes_root, c.session_id, "audit", s["_creation_request"])
    report = replace(c, context_snapshot=s)
    tools = build_story_tool_registry().visible_definitions(report)
    assert "creative_workflow" in {t.name for t in tools} and all(t.access == "read" for t in tools)
    result = creative_workflow(report, "prepare", "consistency_review")
    assert result["step"] == "review_consistency"
    assert "version" not in result and result["control_version"] == 0
    assert "body.revision_id" in result["instruction"]
    assert "柜台上" in str(result["evidence"])
    assert read_creation_guide(c.store, c.notes_root, c.session_id)["control"]["version"] == 0
    for change in ({"viewer_entity_id": "v"}, {"scope": "reader"}, {"work_scope": "selection"},
                   {"chapter_id": None}, {"child_run_id": "child"}, {"workflow": "rewrite_selection"}):
        restricted = {"scope": "author", "chapter_id": cid, "workflow": "continuity_check", **change}
        bind_creation_intent(c.store, c.session_id, "检查这一章", restricted)
        assert "_creative_workflow_version" not in restricted


@pytest.mark.asyncio
async def test_report_keeps_bound_plot_evidence_without_offering_phase_only_reads(opened):
    from backend.agent_runtime.runner import CoreHarness
    from backend.story_plot import PlotService

    chapter = _chapter(opened)
    blueprint(opened.store, chapter)
    (opened.notes_root / "1.md").write_text("她查看了信封上的日期。", encoding="utf-8")
    plots = PlotService(opened.store, opened.notes_root)
    plots.create(chapter_id=chapter, session_id=opened.session_id, operation_id="draw", content=graph_content())
    prompt = "检查这章与蓝图、剧情图是否一致，只读。"
    s = {"scope": "author", "chapter_id": chapter, "workflow": "continuity_check", "write_policy": "no_write"}
    bind_creation_intent(opened.store, opened.session_id, prompt, s)
    s["_creation_guidance"] = settle_creation_request(
        opened.store, opened.notes_root, opened.session_id, "audit", s["_creation_request"])
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    exposed, _, _ = await harness._prepare_exposure(replace(opened, context_snapshot=s), prompt)
    evidence = creative_workflow(exposed, "prepare", "consistency_review")["evidence"]
    assert evidence["plot"]["route"]["nodes"] and evidence["body"]["state"] == "present"
    assert not {"read_plot_graph", "read_plot_node", "get_plot_changes", "validate_plot_graph"} & set(
        exposed.context_snapshot["_tool_routing_candidate_names"])


def test_workflow_cannot_jump_ahead_of_the_real_chapter_or_plot(opened):
    from backend.story_plot import PlotService

    chapter = _chapter(opened)
    c = _turn(opened, chapter)
    assert "chapter_planning" in creation_guidance_instructions(c.context_snapshot)
    result = creative_workflow(c, "prepare", "chapter_drafting")
    assert result["step"] == "plan_chapter"
    assert result["checkpoint"]["chapter_id"] == chapter
    assert result["checkpoint"]["writes"] == 0 and result["evidence"]
    blueprint(c.store, chapter)
    with pytest.raises(StoryStateError):
        creative_workflow(c, "prepare", "book_creation")
    c = _turn(opened, chapter)
    assert creative_workflow(c, "inspect", "book_creation")["step"] == "plan_plot"
    assert "plot_orchestration" in creation_guidance_instructions(c.context_snapshot)
    result = creative_workflow(c, "prepare", "plot_orchestration")
    assert result["step"] == "plan_plot" and result["evidence"]
    for direction in (creation_guidance_instructions(c.context_snapshot), result["instruction"]):
        assert "不能跳过剧情图" in direction and "确认走向" in direction
    p = PlotService(c.store, c.notes_root)
    g = p.create(chapter_id=chapter, session_id=c.session_id, operation_id="draw", content=graph_content())
    with pytest.raises(StoryStateError):
        creative_workflow(c, "prepare", "chapter_drafting")
    c = _turn(opened, chapter)
    for name in ("book_creation", "chapter_drafting", "consistency_review"):
        r = creative_workflow(c, "prepare", name)
        assert r["step"] == "review_plot" and r["checkpoint"]["handoff"] == "author"
        assert "confirmation_id" not in str(r)
    graph = p.confirm(g["id"], expected_revision=g["revision"], operation_id="confirm",
                      session_id=c.session_id, route_id=g["selected_route_id"], mode="new")
    with pytest.raises(StoryStateError):
        creative_workflow(c, "prepare", "chapter_drafting")
    r = creative_workflow(_turn(opened, chapter), "prepare", "chapter_drafting")
    assert r["step"] == "draft_chapter" and r["checkpoint"]["writes"] == 0
    assert graph["confirmation_id"] not in str(r)
    assert not (c.notes_root / "1.md").read_text(encoding="utf-8")


def test_existing_prose_routes_to_a_bounded_review_not_a_rewrite(opened):
    cid = _chapter(opened)
    blueprint(opened.store, cid)
    path = opened.notes_root / "1.md"
    path.write_text("潮来时，门铃响了。" * 600, encoding="utf-8")
    c = _turn(opened, cid)
    guide = read_creation_guide(c.store, c.notes_root, c.session_id)
    assert guide["chapter"]["progress"]["step"] == "review_consistency"
    assert "潮来时" not in str(guide)
    result = creative_workflow(c, "prepare", "consistency_review")
    assert result["step"] == "review_consistency" and result["checkpoint"]["writes"] == 0
    assert "consistency_review" in creation_guidance_instructions(c.context_snapshot)
    assert "潮来时" in str(result["evidence"]) and len(str(result)) < 6000
    path.write_text("新的版本", encoding="utf-8")
    with pytest.raises(StoryStateError):
        creative_workflow(c, "prepare", "consistency_review")
