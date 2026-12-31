"""Workflow hints, author limits and optional semantic routing share one decision."""

import asyncio

import pytest

from backend.agent_runtime import tool_exposure_controller as controller
from backend.agent_runtime.tool_semantic_router import SemanticCalibration, SemanticRouteOutcome, ToolSemanticRouter
from backend.agent_tool_routing import analyze_agent_tool_routing, route_agent_tools
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.story_state import StoryStateStore


@pytest.mark.parametrize(("workflow", "profile"), [
    ("continue_chapter", "chapter_generate"),
    ("rewrite_selection", "chapter_generate"),
    ("continuity_check", "review"),
    ("canon_completion", "materials_propose"),
])
def test_workflow_supplies_explicit_intent_even_without_a_language_match(workflow, profile):
    analysis = analyze_agent_tool_routing("Weiter", workflow_hint=workflow)
    assert profile in analysis.profile_ids
    assert any(row.evidence_level == "explicit" and row.profile_id == profile for row in analysis.rule_match_evidence)
    assert not set(analysis.profile_ids).intersection({"materials_apply", "chapter_apply", "materials_write"})
    if workflow == "canon_completion":
        assert "candidate_only" in analysis.author_constraints


def test_workflow_preserves_a_separate_read_and_never_grants_write_authority():
    decision = route_agent_tools("读第三章，补充人物关系。", (), workflow_hint="canon_completion")
    assert {"chapter_read", "materials_propose"} <= set(decision.profile_ids)
    assert "materials_write" not in decision.profile_ids
    assert not analyze_agent_tool_routing("ok", workflow_hint="workspace_command").profile_ids


def test_author_limits_only_tighten_and_block_semantic_and_confirmation_reintroduction():
    decision = route_agent_tools(
        "先读第三章，只给候选。", (), author_constraints=("no_write", "no_write", "full"),
        workflow_hint="canon_completion", confirmed_profile_ids=("materials_apply",),
        semantic_profile_ids=("chapter_apply", "materials_write", "materials_propose"),
        semantic_status="ready", semantic_priority="decision_first",
    )
    assert decision.author_constraints == ("candidate_only", "no_write")
    assert set(decision.profile_ids) == {"chapter_read", "materials_read"}
    assert decision.semantic_profile_ids == ()


def test_bare_confirmation_cannot_expand_author_constraints():
    decision = route_agent_tools(
        "采纳这份提案，只给候选。", (), confirmed_profile_ids=("materials_apply",),
        semantic_profile_ids=("materials_apply",), semantic_status="ready", semantic_priority="decision_first",
    )
    assert "materials_apply" not in decision.profile_ids


@pytest.mark.parametrize("target", ["workspace_command", "materials_reject", "skill_maintenance", "goal_control"])
def test_candidate_only_excludes_destructive_or_direct_writes_from_semantic_prefetch(target):
    decision = route_agent_tools(
        "Go", (), author_constraints=("candidate_only",),
        semantic_profile_ids=(target,), semantic_status="ready", semantic_priority="decision_first",
    )
    assert target not in decision.profile_ids
    assert (target, "author_constraint") in decision.semantic_rejections


@pytest.mark.parametrize("extra", [{"workflow_hint": "canon_completion"}, {"author_constraints": ("no_write",)}])
def test_reused_analysis_cannot_silently_ignore_new_workflow_or_restrictions(extra):
    prompt = "完善人物设定"
    existing = analyze_agent_tool_routing(prompt)
    with pytest.raises(ValueError, match="routing rule analysis"):
        route_agent_tools(prompt, (), rule_analysis=existing, **extra)


def test_structured_workflow_skips_default_classification_but_respects_decision_first():
    analysis = analyze_agent_tool_routing("整理一下", workflow_hint="canon_completion")
    assert analysis.semantic_dispatch_reason("rules_first") == "rules_covered"
    assert analysis.semantic_dispatch_reason("decision_first") == "decision_first"


def test_semantic_backends_share_the_same_bounded_query():
    from backend.agent_runtime.decision_model_router import _bound_author_text
    from backend.agent_tool_routing import MAX_ROUTING_TEXT_CHARS

    queries = []

    class Retriever:
        revision = "bounded"

        async def encode(self, text, **kwargs):
            queries.append(text)
            return (1.0,)

    text = "甲" * 6000 + "乙" * 6000
    router = ToolSemanticRouter(
        retriever=Retriever(),
        profile_vectors={"chapter_read": ((1.0,),)},
        calibration=SemanticCalibration(revision="bounded", thresholds={"chapter_read": 0.5}),
    )
    asyncio.run(router.route(text, author_phase="read"))
    assert len(queries[0]) <= MAX_ROUTING_TEXT_CHARS
    assert queries[0] == _bound_author_text(text)[0]


@pytest.mark.parametrize(("message", "limit"), [
    ("Read only. Do not write anything.", "no_write"),
    ("Please don't edit any files.", "no_write"),
    ("Read-only: inspect the chapter", "no_write"),
    ("Don't write anything, don't change the text.", "no_write"),
    ("Only create a proposal. Do not write to canon.", "candidate_only"),
    ("Check the timeline, proposal only.", "candidate_only"),
    ("Don't stage any changes.", "no_candidate"),
    ("No proposals.", "no_candidate"),
    ("Nur lesen.", "no_write"),
    ("Solo lectura.", "no_write"),
    ("Lecture seule.", "no_write"),
    ("読み取り専用。", "no_write"),
])
def test_explicit_limits_are_language_independent_of_the_selected_workflow(message, limit):
    assert analyze_agent_tool_routing(message).author_constraints == (limit,)


@pytest.mark.parametrize("message", [
    'Explain the phrase "Read only. Do not write anything."',
    "Is this file read-only?",
    "Read only chapter three, then continue chapter four.",
    "Yesterday I said proposal only.",
    "If I say read only, what would happen?",
])
def test_english_quotations_conditions_and_targets_are_not_global_limits(message):
    assert analyze_agent_tool_routing(message).author_constraints == ()


@pytest.mark.parametrize(("prompt", "profile"), [
    ("Read chapter three.", "chapter_read"),
    ("Please summarize the current chapter.", "chapter_read"),
    ("Continue the next chapter.", "chapter_generate"),
    ("Rewrite this passage.", "chapter_generate"),
    ("Check the timeline.", "materials_read_timeline"),
    ("List character relationships.", "materials_read_relationships"),
    ("List the characters.", "materials_read"),
    ("Review chapter 2 for continuity.", "review"),
])
def test_english_commands_prefetch_only_the_requested_read_or_candidate(prompt, profile):
    decision = route_agent_tools(prompt, ())
    assert profile in decision.profile_ids
    assert decision.phase != "apply"


@pytest.mark.parametrize("prompt", [
    "Don't read chapter three.", "How can I continue the chapter?", "If I read chapter 3, what changes?",
    'Translate "Read chapter 3."', "Yesterday I asked you to read chapter 3.",
])
def test_english_prefetch_does_not_treat_non_commands_as_instructions(prompt):
    assert not analyze_agent_tool_routing(prompt).profile_ids


@pytest.mark.parametrize(("prompt", "snapshot", "expected_calls"), [
    ("读第三章", {}, []),
    ("帮我处理一下", {}, ["semantic"]),
    ("整理一下", {"workflow": "canon_completion", "write_policy": "no_write"}, []),
])
def test_hybrid_requests_assemble_the_tool_closure_only_once(tmp_path, monkeypatch, prompt, snapshot, expected_calls):
    calls = []
    original = controller.route_agent_tools

    def counted(*args, **kwargs):
        calls.append("rule")
        return original(*args, **kwargs)

    class Router:
        async def route(self, *args, **kwargs):
            calls.append("semantic")
            return SemanticRouteOutcome("none")

    monkeypatch.setattr(controller, "route_agent_tools", counted)
    context = AgentToolContext(
        project_id="test", session_id="s", turn_id="t", run_id="r", attempt_id="a",
        store=StoryStateStore(tmp_path, "test"), notes_root=tmp_path, context_snapshot=snapshot,
    )
    host = controller.ToolExposureController(
        registry=build_story_tool_registry(), routing_mode="routed", routing_strategy="hybrid",
        semantic_router=Router(),
    )
    _, _, manifest = asyncio.run(host.prepare_exposure(context, prompt))
    assert manifest.semantic_status == ("none" if expected_calls else "skipped")
    if snapshot:
        assert manifest.author_constraints == ("candidate_only", "no_write")
        assert "materials_read" in manifest.profile_ids
        assert "materials_propose" not in manifest.profile_ids
    assert calls == [*expected_calls, "rule"]
