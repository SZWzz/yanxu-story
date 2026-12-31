"""Compact provider declarations must round trip to canonical host operations."""
from __future__ import annotations

import json

import pytest

from backend.agent_core.types import AssistantMessage, Model, StopReason, SystemMessage, ToolCall, ToolDeclaration
from backend.agent_runtime.history import core_history_json, core_history_objects
from backend.agent_runtime.provider import OpenAICompatStreamFn, build_wire_payload
from backend.agent_runtime.tools import tool_args_schema
from backend.agent_tools import _story_tool_handlers, build_story_tool_catalog

PROTOCOLS = ("openai-chat-completions", "openai-responses", "anthropic-messages")


def declarations():
    return [
        ToolDeclaration(t.name, t.description, tool_args_schema(t))
        for t in build_story_tool_catalog(_story_tool_handlers()) if t.model_visible or t.name == "run_bash"
    ]


def wire(payload):
    return {row.get("function", row)["name"]: row.get("function", row) for row in payload["tools"]}


def payload_for(protocol, messages):
    adapter = OpenAICompatStreamFn(base_url="http://127.0.0.1:1", endpoint_kind=protocol)
    return adapter.build_payload(Model(id="fixture-model"), messages, {})


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_catalog_is_compact_but_every_operation_is_reachable_only_once(protocol):
    original = declarations()
    messages = [SystemMessage(content="test", tools_added=original)]
    payload = payload_for(protocol, messages)
    groups = wire(payload)
    assert len(groups) == len(payload["tools"]) <= 35
    seen = []
    for name, group in groups.items():
        schema = group.get("parameters", group.get("input_schema"))
        if name.startswith("yx_"):
            assert schema["additionalProperties"] is False
            assert "op" in schema["required"]
            ops = schema["properties"]["op"]["enum"]
            seen.extend(ops)
        else:
            seen.append(name)
    assert sorted(seen) == sorted(t.name for t in original)
    assert "request_tool_capabilities" in groups
    assert "run_bash" in groups
    assert "write_entity_change" not in groups["yx_materials_stage"].get("description", "")
    if protocol == PROTOCOLS[0]:
        assert payload == build_wire_payload(Model(id="fixture-model"), messages, {})
    if protocol == PROTOCOLS[1]:
        assert groups["yx_materials_stage"]["strict"] is False


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_compact_history_round_trips_without_rewriting_the_authors_ledger(protocol):
    args = {"action": "create", "name": "墨", "kind": "character"}
    messages = [
        SystemMessage(content="test", tools_added=declarations()),
        AssistantMessage(content=[ToolCall(id="op-1", name="stage_entity_change", arguments=args)],
                         stop_reason=StopReason.TOOL_USE),
    ]
    saved = core_history_json(messages)
    payload = payload_for(protocol, messages)
    if protocol == PROTOCOLS[0]:
        call = payload["messages"][-1]["tool_calls"][0]["function"]
    elif protocol == PROTOCOLS[1]:
        call = payload["input"][-1]
    else:
        call = payload["messages"][-1]["content"][0]
    assert call["name"] == "yx_materials_stage"
    assert (call.get("input") or json.loads(call["arguments"])) == {"op": "stage_entity_change", **args}
    assert core_history_json(messages) == saved
    assert payload_for(protocol, core_history_objects(saved)) == payload


def test_compact_contract_is_limited_to_the_current_declarations():
    from backend.agent_runtime.compact_tools import project_tools

    selected = {"request_tool_capabilities", "stage_entity_change", "stage_fact_change"}
    view = project_tools([t for t in declarations() if t.name in selected])
    stage = next(t for t in view.declarations if t.name == "yx_materials_stage")
    assert stage.parameters["required"] == ["op", "action"]
    assert view.decode("yx_materials_stage", {"op": "stage_fact_change", "action": "create"}) == (
        "stage_fact_change", {"action": "create"}
    )
    for op in ("write_entity_change", "stage_material_change", "run_bash", None, ["stage_entity_change"]):
        with pytest.raises(ValueError, match="operation"):
            view.decode("yx_materials_stage", {"op": op})
    assert view.decode("request_tool_capabilities", {"groups": []}) == ("request_tool_capabilities", {"groups": []})


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_material_writes_require_the_selected_operations_own_fields(protocol):
    from jsonschema import Draft202012Validator

    original = declarations()
    catalog = wire(payload_for(protocol, [SystemMessage(content="test", tools_added=original)]))
    group = catalog["yx_materials_write"]
    schema = group.get("parameters", group.get("input_schema"))
    validator = Draft202012Validator(schema)
    for tool in original:
        if tool.name not in schema["properties"]["op"]["enum"]:
            continue
        required = tool.parameters["required"]
        errors = list(validator.iter_errors({"op": tool.name}))
        assert errors, (tool.name, required)
    assert validator.is_valid({"op": "write_entity_change", "action": "create"})
    assert not validator.is_valid({"op": "write_entity_change", "label": "关系"})
    assert validator.is_valid({"op": "create_story_position", "label": "第一章"})
    assert not validator.is_valid({"op": "create_story_relation_type", "label": "师徒"})


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_plot_batches_keep_scene_and_snapshot_constraints_in_mixed_tools(protocol):
    from jsonschema import Draft202012Validator

    group = wire(payload_for(protocol, [SystemMessage(content="test", tools_added=declarations())]))["yx_chapter_stage"]
    for key in ("action", "outcome", "reason", "短句"):
        assert key in group["description"]
    schema = group.get("parameters", group.get("input_schema"))
    Draft202012Validator.check_schema(schema)
    valid = Draft202012Validator(schema).is_valid
    op = {"op": "stage_plot_graph"}
    scene = {"title": "退票", "actors": ["秦川"], "action": "当众退票", "outcome": "留下签名"}
    snapshot = {"nodes": [{"id": "a", "title": "退票"}], "edges": [],
                "routes": [{"id": "main", "title": "离城", "node_ids": ["a"]}], "selected_route_id": "main"}
    assert valid({**op, "scenes": [scene]})
    assert valid({**op, "content": snapshot})
    assert not valid(op)
    assert not valid({**op, "scenes": [scene], "content": snapshot})
    for scenes in ([], [scene] * 5, [{}], [{"id": "a", **scene}], [{**scene, "actors": "秦川"}],
                   [{"title": ""}], [{**scene, "link": "cause"}], [{**scene, "from_scene": 1}]):
        assert not valid({**op, "scenes": scenes})
    patch = {"op": "propose_plot_patch", "reason": "收束", "graph_id": "g", "expected_revision": 1}
    assert valid({**patch, "content": snapshot})
    assert not valid({**patch, "content": snapshot, "scenes": [scene]})
    assert not valid({"op": "request_plot_confirmation", "graph_id": "g", "expected_revision": 1,
                      "scenes": [scene]})
    for args in (op, patch):
        for content in (json.dumps(snapshot), {"nodes": []}, {**snapshot, "schema_version": 1},
                        {**snapshot, "routes": [{**snapshot["routes"][0], "notes": "附注"}]}):
            assert not valid({**args, "content": content})
    assert valid({"op": "stage_blueprint_proposal", "scope_key": "chapter:c", "content": {"title": "离城"},
                  "expected_current_hash": "h"})
    assert valid({"op": "stage_chapter_draft_segment", "draft_id": "segment1", "chapter_id": "c",
                  "segment_index": 1, "content": "潮水涨起来了。"})


def test_compact_field_deduplication_preserves_each_shared_union():
    from jsonschema import Draft202012Validator

    from backend.agent_runtime.compact_tools import project_tools

    original = {tool.name: tool for tool in declarations()}
    projected = project_tools(list(original.values()))
    samples = [
        None, True, False, -1, 0, 1, 2, 20, 200, 999, "", "甲", "界" * 200, "长" * 5001,
        "character", "directed", "high", [], ["甲"], ["乙"] * 22, [1], {}, {"title": "海上"},
    ]
    for family in projected.declarations:
        members = projected.members.get(family.name, ())
        for field, schema in family.parameters.get("properties", {}).items():
            variants = [original[op].parameters["properties"][field] for op in members
                        if field in original[op].parameters["properties"]]
            if len(variants) < 2:
                continue
            previous = Draft202012Validator({"anyOf": variants})
            compact = Draft202012Validator(schema)
            for sample in samples:
                assert compact.is_valid(sample) == previous.is_valid(sample), (family.name, field, sample)


def test_compact_schema_budget_preserves_limits_and_external_metadata():
    from backend.agent_runtime.compact_tools import project_tools
    from backend.agent_runtime.tool_exposure import _canonical

    external = ToolDeclaration("mcp_demo", "external description", {
        "type": "object", "properties": {"title": {"type": "string", "description": "vendor-specific"}},
    })
    original = declarations()
    before = _canonical([d.parameters for d in original])
    batch = project_tools([*original, external]).declarations
    assert batch[-1] is external
    assert _canonical([d.parameters for d in original]) == before
    fields = {t.name: t.parameters["properties"] for t in batch}
    assert fields["delegate_readonly_analysis"]["budget"]["maximum"] == 64
    assert fields["yx_materials_stage"]["action"]["enum"] == ["create", "update", "delete"]
    assert fields["yx_materials_stage"]["name"]["maxLength"] == 300
    assert "title" not in fields["delegate_staged_task"]["instruction"]
    cost = sum((len(_canonical(dict(name=t.name, description=t.description, parameters=t.parameters))) + 3) // 4
               for t in batch[:-1])
    assert cost <= 11_500


def test_history_replay_is_stable_even_when_an_operation_leaves_the_current_batch():
    from backend.agent_runtime.compact_tools import project_tools

    original = declarations()
    view = project_tools(original)
    reduced = project_tools([t for t in original if t.name != "stage_entity_change"])
    previous_call = AssistantMessage(
        content=[ToolCall(id="c1", name="stage_entity_change", arguments={"name": "月"})],
        stop_reason=StopReason.TOOL_USE,
    )
    assert reduced.history([previous_call]) == view.history([previous_call])
    with pytest.raises(ValueError, match="operation"):
        reduced.decode("yx_materials_stage", {"op": "stage_entity_change"})


def test_partial_family_call_at_output_limit_does_not_become_an_operation_or_protocol_error():
    from test_provider_openai_compat import WireFixture, call_stream, delta, done_frame, fn_for, stream_plan

    function = {"name": "yx_materials_stage", "arguments": '{"op":"stage_ent'}
    frames = [delta(content="已检查"),
              delta(tool_calls=[{"index": 0, "id": "c1", "function": function}]),
              delta(finish_reason="length"), done_frame()]
    with WireFixture([stream_plan(*frames)]) as fixture:
        _, final = call_stream(fn_for(fixture), [SystemMessage(content="test", tools_added=declarations())])
    assert final.stop_reason is StopReason.LENGTH
    assert final.content[0].text == "已检查"
    # Preserve the call id so the harness can issue a truncated-batch error
    # result without executing any part of the model's batch.
    assert final.content[1].id == "c1" and final.content[1].name == "yx_materials_stage"


def test_compact_read_reaches_the_chapter_handler_and_returns_as_a_paired_tool_result(tmp_path):
    from backend.agent_runtime.runner import CoreHarness
    from backend.agent_tools import build_story_tool_registry
    from test_provider_openai_compat import WireFixture, delta, done_frame, fn_for, requests_of, stream_plan
    from tests.agent_runtime.test_core_runner import _Sink, _setup, run

    _, _, chapter, context = _setup(tmp_path)
    args = {"op": "read_chapter", "chapter_id": chapter["id"]}
    function = {"name": "yx_chapter_read", "arguments": json.dumps(args)}
    call = {"index": 0, "id": "read-1", "type": "function", "function": function}
    with WireFixture([
        stream_plan(delta(tool_calls=[call]), delta(finish_reason="tool_calls"), done_frame()),
        stream_plan(delta(content="已阅读。"), delta(finish_reason="stop"), done_frame()),
    ]) as fixture:
        harness = CoreHarness(build_story_tool_registry(), stream_fn=fn_for(fixture), routing_mode="routed")
        outcome = run(harness.run(prompt="读取第一章", context=context, on_event=_Sink()))
        first, second = [request["body"] for request in requests_of("chat/completions")]

    assert outcome.status == "completed"
    assert first["tools"] == second["tools"]
    assert "yx_chapter_read" in wire(first) and "read_chapter" not in wire(first)
    assistant, result = second["messages"][-2:]
    emitted = assistant["tool_calls"][0]
    assert emitted["function"]["name"] == "yx_chapter_read"
    assert json.loads(emitted["function"]["arguments"]) == args
    assert result["tool_call_id"] == emitted["id"] == "read-1"
    assert "林默" in result["content"] and "顾遥" in result["content"]


def test_compact_catalog_keeps_all_ids_and_reports_any_tail_omissions():
    from backend.agent_tool_routing import ROUTING_CAPABILITIES, capability_catalog_text

    ids = [c.id for c in ROUTING_CAPABILITIES]
    description = capability_catalog_text(discoverable_ids=ids, declared_tool_names=[])
    assert len(description) < 2700
    assert all(f"- {name} [" in description for name in ids)
    externals = capability_catalog_text(discoverable_ids=[*ids, "external.find"], declared_tool_names=[])
    assert "external.find" in externals and "query" in externals


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("op", ["stage_entity_change", "write_entity_change"])
def test_wire_response_is_translated_before_core_execution(protocol, op):
    from test_provider_openai_compat import WireFixture, call_stream, delta, done_frame, fn_for, stream_plan

    def event(data):
        return "data: " + json.dumps(data) + "\n\n"

    name = "yx_materials_stage"
    args = {"op": op, "action": "create", "name": "墨"}
    function = {"name": name, "arguments": json.dumps(args)}
    if protocol == PROTOCOLS[1]:
        item = {"type": "function_call", "id": "fc1", "call_id": "c1", **function}
        frames = [event({"type": "response.output_item.added", "output_index": 0, "item": {**item,"arguments":""}}),
                  event({"type": "response.completed", "response": {"output": [item]}})]
    elif protocol == PROTOCOLS[2]:
        frames = [event({"type": "message_start", "message": {}}),
                  event({"type": "content_block_start", "index": 0, "content_block": {
                      "type": "tool_use", "id": "c1", "name": name, "input": {},
                  }}),
                  event({"type": "content_block_delta", "index": 0,
                         "delta": {"type": "input_json_delta", "partial_json": json.dumps(args)}}),
                  event({"type": "message_delta", "delta": {"stop_reason": "tool_use"}}),
                  event({"type": "message_stop"})]
    else:
        frames = [delta(tool_calls=[{"index": 0, "id": "c1", "function": function}]),
                  delta(finish_reason="tool_calls"), done_frame()]
    with WireFixture([stream_plan(*frames)]) as fixture:
        events, final = call_stream(fn_for(fixture, endpoint_kind=protocol),
                                    [SystemMessage(content="test", tools_added=declarations())])
    if op.startswith("write_"):
        assert events[-1] == "error" and final.stop_reason is StopReason.ERROR
    else:
        assert final.stop_reason is StopReason.TOOL_USE, final.error_message
        assert final.content[0].name == op
        assert final.content[0].arguments == {"action": "create", "name": "墨"}
