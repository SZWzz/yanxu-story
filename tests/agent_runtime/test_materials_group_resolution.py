"""A direct request for materials.read has a wider scope than its use as a dependency."""
import json

import pytest

from backend.agent_core.messages import get_current_tools
from backend.agent_core.types import StopReason, SystemMessage
from backend.agent_runtime.runner import CoreHarness
from backend.agent_tool_routing import ROUTING_CAPABILITIES
from backend.agent_tools import build_story_tool_registry
from tests.agent_runtime.test_core_runner import _Sink, _call, _said, _setup, _text, run, stepping
from tests.agent_runtime.test_declaration_planning import _run


_RELATIONS = "帮我查下第三章人物关系"
_READERS = {
    tool for group in ROUTING_CAPABILITIES
    if group.id == "materials.read" or group.id.startswith("materials.read.")
    for tool in group.tool_names
}


def _request(call_id, group="materials.read"):
    return _call(call_id, "request_tool_capabilities", {"groups": [group]})


@pytest.mark.parametrize("hidden", [(), ("get_entity_resources",)], ids=["all", "no-resources"])
def test_explicit_materials_request_completes_a_partial_batch_once(tmp_path, hidden):
    # Recheck both groups together so the second call is not an identical loop.
    repeat = _call("repeat", "request_tool_capabilities", {"groups": ["materials.read", "chapter.read"]})
    manifest, _, batches, results = _run(
        tmp_path, _RELATIONS, _request("complete"), repeat, hidden=hidden,
    )
    initial, expanded, repeated = batches
    assert {"read_chapter", "get_material_detail", "list_story_relationships"} <= initial
    assert {"query_story_state", "get_story_thread"}.isdisjoint(initial)
    assert json.loads(results["complete"].content[0].text)["groups"][0]["status"] == "requested"
    assert expanded == initial | (_READERS - set(hidden))
    assert json.loads(results["repeat"].content[0].text)["groups"][0]["status"] == "already_available"
    assert repeated == expanded
    assert manifest["expansion_count"] == 1


def test_indirect_materials_dependency_only_loads_the_requested_branch(tmp_path):
    _, _, (initial, expanded), _ = _run(tmp_path, "你好", _request("timeline", "materials.read.timeline"))
    required = {
        tool for group in ROUTING_CAPABILITIES if group.id in {"materials.read", "materials.read.timeline"}
        for tool in group.tool_names
    }
    assert "get_material_detail" not in initial
    assert expanded == initial | required


def test_live_policy_removing_one_reader_cannot_confirm_the_whole_aggregate(tmp_path):
    def restrict(batch):
        return set(batch["declared_tool_names"]) - {"get_story_thread"}

    stream = stepping(_said(_request("load"), stop=StopReason.TOOL_USE), _said(_text("完成")))
    harness = CoreHarness(build_story_tool_registry(), stream_fn=stream, routing_mode="routed", tool_policy=restrict)
    result = run(harness.run(prompt="你好", context=_setup(tmp_path)[-1], on_event=_Sink()))
    assert result.status == "completed", result.detail
    messages = stream.calls[-1][1].messages
    expanded = {tool.name for tool in get_current_tools(messages)}
    assert "get_material_detail" in expanded and "get_story_thread" not in expanded
    assert any(isinstance(msg, SystemMessage) and "materials.read：未开放" in msg.content for msg in messages)


def test_partial_materials_batch_cannot_report_success_when_the_rest_exceeds_capacity(tmp_path):
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    context, _, manifest = run(harness._prepare_exposure(_setup(tmp_path)[-1], _RELATIONS))
    initial = set(manifest.selected_tool_names)
    assert "get_material_detail" in initial and "get_story_thread" not in initial
    capacity = context.context_snapshot["_tool_routing_capacity"]
    capacity["max_schema_estimated_tokens"] = context.declaration_plan.tokens(initial | _READERS) - 1
    result = run(harness.registry.invoke_tool_neutral(
        "request_tool_capabilities", context, "over", {"groups": ["materials.read"]},
    ))
    assert result["groups"][0]["reason_code"] == "capacity_limit"
    assert not context.context_snapshot["_tool_routing_runtime_state"]["pending_capability_requests"]
    _, _, after, added, outcomes = harness._expand_exposure(context, manifest, ["materials.read"])
    assert not added and not outcomes["materials.read"]
    assert set(after.selected_tool_names) == initial
