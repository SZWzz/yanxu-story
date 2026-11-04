"""Tool declaration deltas are transcript state, not empty provider instructions."""
from __future__ import annotations

import json

import pytest

from test_provider_openai_compat import (
    AssistantMessage, Model, StopReason, SystemMessage, TextContent, ToolCall,
    ToolResultMessage, UserMessage, WireFixture, call_stream, delta, done_frame,
    fn_for, make_tool, ok_result, requests_of, stream_plan, to_tool_declaration,
)
from backend.agent_runtime.history import core_history_json, core_history_objects
from backend.agent_runtime.provider import OpenAICompatStreamFn, build_wire_payload


def _history(content):
    alpha, beta, gamma = [to_tool_declaration(make_tool(name, ok_result)) for name in ("alpha", "beta", "gamma")]
    return [
        SystemMessage(content="遵守作者约束。", tools_added=[alpha, beta]),
        UserMessage(content="只读检查。"),
        AssistantMessage(content=[ToolCall(id="read-1", name="alpha", arguments={})], stop_reason=StopReason.TOOL_USE),
        ToolResultMessage(tool_call_id="read-1", tool_name="alpha", content=[]),
        SystemMessage(content=content, tools_added=[gamma], tools_removed=[beta]),
        SystemMessage(content="  保留这条中途追加的真实约束。  "),
    ]


@pytest.mark.parametrize("protocol", ["openai-chat-completions", "openai-responses", "anthropic-messages"])
@pytest.mark.parametrize("content", ["", " \n ", [], [TextContent(text=""), TextContent(text="\n")]],
                         ids=["empty", "whitespace", "empty-blocks", "whitespace-blocks"])
def test_empty_system_control_entries_do_not_reach_the_wire_but_tool_deltas_do(protocol, content):
    history = _history(content)
    saved = core_history_json(history)
    fn = OpenAICompatStreamFn(base_url="http://127.0.0.1:1", endpoint_kind=protocol)
    model = Model(id="fixture-model")
    payload = fn.build_payload(model, history, {})
    names = [tool["function"]["name"] if protocol == "openai-chat-completions" else tool["name"] for tool in payload["tools"]]
    assert names == ["alpha", "gamma"]
    if protocol == "openai-chat-completions":
        assert [m["content"] for m in payload["messages"] if m["role"] == "system"] == ["遵守作者约束。", "  保留这条中途追加的真实约束。  "]
        assert payload["messages"][2]["tool_calls"][0]["id"] == "read-1"
        assert payload["messages"][2]["content"] == ""
        assert payload["messages"][3] == {"role": "tool", "tool_call_id": "read-1", "content": ""}
        assert build_wire_payload(model, history, {}) == payload, "The budget gate must see the same wire shape"
    elif protocol == "openai-responses":
        assert [m["content"][0]["text"] for m in payload["input"] if m.get("role") == "system"] == ["遵守作者约束。", "  保留这条中途追加的真实约束。  "]
        assert next(m for m in payload["input"] if m.get("type") == "function_call_output")["output"] == ""
    else:
        assert payload["system"] == "遵守作者约束。\n\n  保留这条中途追加的真实约束。  "
    assert core_history_json(history) == saved, "Do not erase control entries from durable history"
    restored = core_history_objects(json.loads(json.dumps(saved)))
    assert fn.build_payload(model, restored, {}) == payload


def test_tool_only_initial_system_still_declares_tools_without_an_empty_wire_message():
    declaration = to_tool_declaration(make_tool("alpha", ok_result))
    history = [SystemMessage(content="", tools_added=[declaration]), UserMessage(content="检查")]
    payload = build_wire_payload(Model(id="fixture-model"), history, {})
    assert payload["messages"] == [{"role": "user", "content": "检查"}]
    assert payload["tools"][0]["function"]["name"] == "alpha"


def test_real_http_adapter_sends_restored_discovery_history_without_empty_system_content():
    history = core_history_objects(core_history_json(_history("")))
    with WireFixture([stream_plan(delta(content="已检查。"), delta(finish_reason="stop"), done_frame())]) as fixture:
        _, final = call_stream(fn_for(fixture), history)
        sent = requests_of("chat/completions")[-1]["body"]
    assert not [m for m in sent["messages"] if m["role"] == "system" and not m["content"].strip()]
    assert [tool["function"]["name"] for tool in sent["tools"]] == ["alpha", "gamma"]
    assert final.stop_reason == StopReason.STOP
