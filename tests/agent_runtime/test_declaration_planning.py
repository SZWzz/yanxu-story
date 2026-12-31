"""Regression coverage for model-visible tools, policy and request budgeting."""
from dataclasses import replace

import pytest

from backend.agent_core.messages import get_current_tools
from backend.agent_core.types import Model, StopReason, ToolResultMessage
from backend.agent_environment import AGENT_TEMPLATES, filter_visible_tools_for_agent
from backend.agent_runtime.compact_tools import project_tools
from backend.agent_runtime.runner import CoreHarness
from backend.agent_runtime.tool_exposure import _canonical, declaration_budget_tokens
from backend.agent_runtime.tool_semantic_router import SemanticRouteOutcome
from backend.agent_tools import build_story_tool_registry
from tests.agent_runtime.test_core_runner import _Sink, _call, _said, _setup, _text, run, stepping


def _run(tmp_path, prompt, *calls, window=128_000, template=None, hidden=(), **kwargs):
    registry = build_story_tool_registry()
    context = replace(_setup(tmp_path)[-1], authorization_mode="auto")
    visible = frozenset(d.name for d in registry.visible_definitions(context)) - set(hidden)
    if template:
        tokens = next(row["allowed_tools"] for row in AGENT_TEMPLATES if row["id"] == template)
        visible = filter_visible_tools_for_agent(visible, tokens)
    if hidden or template:
        context = replace(context, allowed_tool_names=visible, available_tool_names=visible)
    stream = stepping(*(_said(call, stop=StopReason.TOOL_USE) for call in calls), _said(_text("结束")))
    harness = CoreHarness(registry, stream_fn=stream, routing_mode="routed",
                          model=Model(id="fixture", context_window=window), **kwargs)
    result = run(harness.run(prompt=prompt, context=context, on_event=_Sink()))
    assert result.status == "completed", result.detail
    batches = [get_current_tools(item[1].messages) for item in stream.calls]
    names = [{d.name for d in tools} for tools in batches]
    assert all(batch <= visible for batch in names)
    results = {m.tool_call_id: m for m in stream.calls[-1][1].messages if isinstance(m, ToolResultMessage)}
    return result.exposure_manifest, batches, names, results


@pytest.mark.parametrize("template,prompt,tool", [
    ("pacing_editor", "读取第三章", "read_chapter"),
    ("blind_reader_reviewer", "请对第三章做盲读审稿", "run_blind_reader_review"),
    ("continuity_auditor", "进行章界接缝检查", "run_chapter_seam_review"),
])
def test_restricted_template_can_use_its_grant_without_sibling_tools(tmp_path, template, prompt, tool):
    _, _, batches, _ = _run(tmp_path, prompt, template=template)
    assert tool in batches[0]
    assert not {"delegate_readonly_analysis", "delegate_staged_task"} & batches[0]


def test_a_single_read_grant_is_reachable_without_discovery_or_a_matching_profile(tmp_path):
    registry = build_story_tool_registry()
    allowed = frozenset({"read_chapter"})
    context = replace(_setup(tmp_path)[-1], allowed_tool_names=allowed, available_tool_names=allowed)
    harness = CoreHarness(registry, stream_fn=None, routing_mode="routed")
    _, tools, _ = run(harness._prepare_exposure(context, "帮我看看"))
    assert [tool.name for tool in tools] == ["read_chapter"]


def test_wrong_semantic_recommendation_cannot_block_a_conversation(tmp_path):
    class Recommendation:
        async def route(self, *args, **kwargs):
            return SemanticRouteOutcome("ready", ("workspace_command",))

    _, _, batches, _ = _run(tmp_path, "你好", semantic_router=Recommendation(), routing_strategy="hybrid")
    assert "run_bash" not in batches[0] and "request_tool_capabilities" in batches[0]


@pytest.mark.parametrize("window,prompt,tool", [
    (8192, "读取第三章", "read_chapter"),
    (16384, "补充人物设定", "write_entity_change"),
])
def test_initial_budget_counts_the_actual_projected_declarations(tmp_path, window, prompt, tool):
    manifest, batches, names, _ = _run(tmp_path, prompt, window=window)
    assert tool in names[0]
    projected = project_tools(batches[0]).declarations
    records = [dict(name=t.name, description=t.description, parameters=t.parameters) for t in projected]
    cost = (len(_canonical(records)) + 3) // 4
    assert manifest["schema_estimated_tokens"] == cost <= declaration_budget_tokens(window)


def test_search_is_read_only_and_only_lists_deployable_tools(tmp_path):
    import json

    _, _, batches, results = _run(
        tmp_path, "你好",
        _call("search", "tool_search", {"query": "帮我查一下章节蓝图"}),
        _call("exact", "tool_search", {"query": "read_blueprint"}),
        _call("hidden", "tool_search", {"query": "run_blind_reader_review"}),
        _call("load", "request_tool_capabilities", {"groups": ["story.blueprint"]}),
        hidden={"run_blind_reader_review"},
    )
    assert "tool_search" in batches[0]
    assert batches[0] == batches[1] == batches[2] == batches[3]
    for call in ("search", "exact"):
        hits = json.loads(results[call].content[0].text)["matches"]
        assert any(hit["tool"] == "read_blueprint" and hit["group"] == "story.blueprint" for hit in hits)
    assert "run_blind_reader_review" not in results["hidden"].content[0].text
    assert "read_blueprint" in batches[4]


def test_explicit_discovery_can_correct_a_missed_preview_intent(tmp_path):
    _, _, batches, _ = _run(
        tmp_path, "请预览林默视角的上下文",
        _call("preview", "request_tool_capabilities", {"groups": ["story.context.preview"]}),
    )
    assert "preview_story_context" in batches[1]


def test_capacity_applies_to_the_entire_dependency_set_before_and_after_queueing(tmp_path, monkeypatch):
    from backend.agent_runtime import tool_exposure_controller as controller

    h = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    ctx = _setup(tmp_path)[-1]
    exposed, _, manifest = run(h._prepare_exposure(ctx, "你好"))
    _, _, full, _, _ = h._expand_exposure(exposed, manifest, ["materials.read"])
    limit = full.schema_estimated_tokens - 1
    monkeypatch.setattr(controller, "declaration_budget_tokens", lambda _: limit)
    exposed, _, manifest = run(h._prepare_exposure(ctx, "你好"))
    response = run(h.registry.invoke_tool_neutral(
        "request_tool_capabilities", exposed, "small", {"groups": ["materials.read"]},
    ))
    assert response["groups"][0]["reason_code"] == "capacity_limit"
    _, _, after, added, outcomes = h._expand_exposure(exposed, manifest, ["materials.read"])
    assert not added and not outcomes["materials.read"]
    assert after.schema_estimated_tokens <= limit


def test_search_does_not_offer_a_tool_with_an_undeployable_dependency(tmp_path):
    _, _, _, results = _run(
        tmp_path, "你好", _call("search", "tool_search", {"query": "read_blueprint"}),
        hidden={"search_story_context"},
    )
    assert "read_blueprint" not in results["search"].content[0].text


def test_all_requested_groups_share_one_exact_union_at_the_capacity_boundary(tmp_path):
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    context, _, manifest = run(harness._prepare_exposure(_setup(tmp_path)[-1], "你好"))
    groups = ["story.blueprint", "story.context"]
    members = context.context_snapshot["_tool_routing_capability_tools"]
    names = set(manifest.selected_tool_names).union(*(members[g] for g in groups))
    limit = context.declaration_plan.tokens(names)
    context.context_snapshot["_tool_routing_capacity"]["max_schema_estimated_tokens"] = limit
    for index, group in enumerate([*groups, "story.history"]):
        result = run(harness.registry.invoke_tool_neutral(
            "request_tool_capabilities", context, f"call-{index}", {"groups": [group]},
        ))
        assert result["groups"][0]["reason_code"] == (
            "awaiting_batch_boundary" if group in groups else "capacity_limit"
        )
    _, _, after, _, outcomes = harness._expand_exposure(context, manifest, groups)
    assert all(outcomes.values()) and set(after.selected_tool_names) == names
    assert after.schema_estimated_tokens == limit


def test_resuming_v1_keeps_the_original_unprojected_cost_and_catalog(tmp_path):
    registry = build_story_tool_registry()
    context = _setup(tmp_path)[-1]
    harness = CoreHarness(registry, stream_fn=None, routing_mode="routed")
    old_names = frozenset(d.name for d in registry.visible_definitions(context) if d.name != "tool_search")
    old = replace(context, allowed_tool_names=old_names, available_tool_names=old_names)
    _, initial, manifest = run(harness._prepare_exposure(old, "读取第三章"))
    records = [dict(name=t.name, description=t.description, parameters=t.parameters)
               for t in sorted(initial, key=lambda tool: tool.name)]
    size = len(_canonical(records))
    assert size > manifest.schema_bytes
    persisted = dict(manifest.to_record(), discovery_policy_version="deployment-policy-v1",
                     schema_bytes=size, schema_estimated_tokens=(size + 3) // 4)
    retry = replace(context, context_snapshot={"_agent_tool_exposure_manifest": persisted})
    resumed, tools, saved = run(harness._prepare_exposure(retry, "重新尝试"))
    assert {t.name for t in tools} == set(manifest.selected_tool_names)
    assert saved.schema_bytes == size
    assert saved.execution_contract_fingerprint == manifest.execution_contract_fingerprint
    assert "story.context.preview" not in resumed.context_snapshot["_tool_routing_eligible_groups"]
    assert resumed.context_snapshot["_tool_routing_capability_tools"]["routing.discovery"] == [
        "request_tool_capabilities"
    ]
