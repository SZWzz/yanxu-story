"""Direct grants, advertised groups and actual declarations must agree."""
import json
from dataclasses import replace

import pytest

from backend.agent_core.messages import get_current_tools
from backend.agent_core.types import StopReason, ToolResultMessage
from backend.agent_environment import AGENT_TEMPLATES, filter_visible_tools_for_agent
from backend.agent_harness import instruction_capability_catalog
from backend.agent_runtime.runner import CoreHarness
from backend.agent_tools import build_story_tool_registry
from tests.agent_runtime.test_core_runner import _Sink, _call, _said, _setup, _text, run, stepping


def _restricted(tmp_path, *names):
    allowed = frozenset({"tool_search", "request_tool_capabilities", *names})
    return replace(_setup(tmp_path)[-1], allowed_tool_names=allowed, available_tool_names=allowed)


@pytest.mark.parametrize("prompt,initial", [("读取第三章", True), ("你好", False)])
def test_partial_read_grant_is_searchable_and_can_only_load_the_granted_reader(tmp_path, prompt, initial):
    context = _restricted(tmp_path, "read_chapter")
    stream = stepping(
        _said(_call("lookup", "tool_search", {"query": "read_chapter"}), stop=StopReason.TOOL_USE),
        _said(_call("load", "request_tool_capabilities", {"groups": ["chapter.read"]}), stop=StopReason.TOOL_USE),
        _said(_text("完成")),
    )
    harness = CoreHarness(build_story_tool_registry(), stream_fn=stream, routing_mode="routed")
    result = run(harness.run(prompt=prompt, context=context, on_event=_Sink()))
    assert result.status == "completed", result.detail
    batches = [{tool.name for tool in get_current_tools(t.messages)} for _, t, *_ in stream.calls]
    assert ("read_chapter" in batches[0]) is initial
    assert batches[1] == batches[0]
    assert all(names <= context.allowed_tool_names for names in batches)
    results = {m.tool_call_id: json.loads(m.content[0].text) for m in stream.calls[-1][1].messages
               if isinstance(m, ToolResultMessage)}
    assert results["lookup"]["matches"] == [
        {"tool": "read_chapter", "group": "chapter.read", "declared": initial}
    ]
    row = results["load"]["groups"][0]
    assert row["status"] == ("already_available" if initial else "requested")
    assert batches[-1] == context.allowed_tool_names
    assert result.exposure_manifest["expansion_count"] == (0 if initial else 1)


def test_catalog_uses_granted_members_for_read_and_full_expansion_for_aggregate(tmp_path):
    h = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    ctx = _restricted(tmp_path, "read_chapter")
    for prompt, state in [("你好", "available"), ("读取第三章", "declared")]:
        exposed, _, _ = run(h._prepare_exposure(ctx, prompt))
        assert f"chapter.read [read, {state}]" in instruction_capability_catalog(exposed)
    base = replace(ctx, allowed_tool_names=None, available_tool_names=None)
    exposed, _, _ = run(h._prepare_exposure(base, "帮我查下第三章人物关系"))
    assert "materials.read [read, available]" in instruction_capability_catalog(exposed)


def test_partial_read_cannot_satisfy_another_groups_required_dependency(tmp_path):
    h = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    context = _restricted(tmp_path, "get_current_context", "read_blueprint", "read_chapter_settlement")
    exposed, _, manifest = run(h._prepare_exposure(context, "你好"))
    answer = run(h.registry.invoke_tool_neutral(
        "request_tool_capabilities", exposed, "mixed", {"groups": ["story.context", "story.blueprint"]},
    ))
    assert [r["reason_code"] for r in answer["groups"]] == ["awaiting_batch_boundary", "dependency_unavailable"]
    _, _, _, added, outcomes = h._expand_exposure(exposed, manifest, ["story.context", "story.blueprint"])
    assert outcomes == {"story.context": True, "story.blueprint": False}
    assert added == {"get_current_context"}


def test_partial_write_grant_cannot_open_an_entire_group(tmp_path):
    h = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    context = _restricted(tmp_path, "write_entity_change")
    exposed, _, manifest = run(h._prepare_exposure(context, "你好"))
    answer = run(h.registry.invoke_tool_neutral(
        "request_tool_capabilities", exposed, "write", {"groups": ["materials.write"]},
    ))
    assert answer["groups"][0]["reason_code"] == "not_exposed_by_configuration"
    assert "materials.write" not in instruction_capability_catalog(exposed)
    _, _, _, added, outcomes = h._expand_exposure(exposed, manifest, ["materials.write"])
    assert not added and not outcomes["materials.write"]


def test_v2_resume_preserves_the_previous_catalog_and_projected_cost(tmp_path):
    h = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    context = _restricted(tmp_path, "read_chapter")
    _, _, manifest = run(h._prepare_exposure(context, "读取第三章"))
    old = dict(manifest.to_record(), discovery_policy_version="deployment-policy-v2")
    retry = replace(context, context_snapshot={"_agent_tool_exposure_manifest": old})
    resumed, _, saved = run(h._prepare_exposure(retry, "继续"))
    assert "chapter.read" not in instruction_capability_catalog(resumed)
    assert saved.schema_bytes == manifest.schema_bytes
    assert saved.discovery_policy_version == "deployment-policy-v2"


@pytest.mark.parametrize("strategy", ["rules", "hybrid"])
def test_no_profile_or_decision_model_can_still_discover_and_read_a_chapter(tmp_path, strategy):
    _, _, chapter, context = _setup(tmp_path)
    calls = [
        _call("find", "tool_search", {"query": "读取章节"}),
        _call("load", "request_tool_capabilities", {"groups": ["chapter.read"]}),
        _call("read", "read_chapter", {"chapter_id": chapter["id"]}),
    ]
    stream = stepping(*(_said(c, stop=StopReason.TOOL_USE) for c in calls), _said(_text("完成")))
    harness = CoreHarness(build_story_tool_registry(), stream_fn=stream, routing_mode="routed",
                          routing_strategy=strategy, semantic_router=None)
    result = run(harness.run(prompt="帮我看看", context=context, on_event=_Sink()))
    assert result.status == "completed", result.detail
    assert result.exposure_manifest["profile_ids"] == []
    assert result.exposure_manifest["semantic_status"] == "not_configured"
    assert result.exposure_manifest["expansion_count"] == 1
    first = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert {"tool_search", "request_tool_capabilities", "ask_user_question"} <= first
    assert "read_chapter" not in first
    results = {m.tool_call_id: m for m in stream.calls[-1][1].messages if isinstance(m, ToolResultMessage)}
    assert "chapter.read" in results["find"].content[0].text
    assert not results["read"].is_error
    assert "林默" in results["read"].content[0].text


@pytest.mark.parametrize("template", ["pacing_editor", "chapter_planner"])
def test_template_without_discovery_keeps_permitted_readers_when_no_profile_matches(tmp_path, template):
    registry = build_story_tool_registry()
    context = _setup(tmp_path)[-1]
    tokens = next(row["allowed_tools"] for row in AGENT_TEMPLATES if row["id"] == template)
    visible = frozenset(d.name for d in registry.visible_definitions(context))
    allowed = filter_visible_tools_for_agent(visible, tokens)
    context = replace(context, allowed_tool_names=allowed, available_tool_names=allowed)
    harness = CoreHarness(registry, stream_fn=None, routing_mode="routed",
                          routing_strategy="hybrid", semantic_router=None)
    exposed, tools, manifest = run(harness._prepare_exposure(context, "帮我看看"))
    assert not manifest.profile_ids
    names = {t.name for t in tools}
    assert {"read_chapter", "ask_user_question"} <= names <= allowed
    assert all(registry.get(name).access == "read" for name in names)
    assert not names.intersection({"tool_search", "request_tool_capabilities", "delegate_readonly_analysis"})
    assert "request_tool_capabilities" not in instruction_capability_catalog(exposed)
