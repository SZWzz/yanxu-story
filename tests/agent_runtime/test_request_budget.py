from __future__ import annotations

import json
import asyncio

from backend.agent_runtime.request_budget import assess_request_budget
from backend.agent_runtime.provider import OpenAICompatStreamFn
from backend.agent_core.types import AgentContext, Model, SystemMessage, ToolDeclaration, UserMessage
from backend.context_builder import estimate_context_tokens


def test_request_budget_counts_tool_schemas_and_output_reserve() -> None:
    messages = [{"role": "user", "content": "把这段扩写成完整章节。"}]
    tools = [
        {
            "type": "function",
            "function": {
                "name": "write_chapter",
                "description": "Write a reviewable chapter candidate to the current project.",
                "parameters": {
                    "type": "object",
                    "properties": {"chapter_id": {"type": "string"}, "content": {"type": "string"}},
                    "required": ["chapter_id", "content"],
                },
            },
        }
    ]
    payload = {"messages": messages, "tools": tools}

    report = assess_request_budget(
        payload,
        context_window=100,
        output_reserve_tokens=32,
        safety_margin_tokens=8,
    )

    serialized_request = json.dumps(
        {"messages": messages, "tools": tools},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    assert report.request_tokens == estimate_context_tokens(serialized_request)
    assert report.total_tokens == report.request_tokens + 32 + 8
    assert report.within_budget is (report.total_tokens <= 100)


def test_large_tool_catalog_can_overflow_when_messages_alone_fit() -> None:
    payload = {
        "messages": [{"role": "user", "content": "列出章节。"}],
        "tools": [
            {"type": "function", "function": {"name": f"tool_{index}", "description": "工具说明" * 40,
                "parameters": {"type": "object", "properties": {f"field_{index}": {"type": "string"}}}}}
            for index in range(20)
        ],
    }

    report = assess_request_budget(
        payload,
        context_window=256,
        output_reserve_tokens=32,
        safety_margin_tokens=8,
    )

    messages_only = estimate_context_tokens(json.dumps(payload["messages"], ensure_ascii=False))
    assert messages_only + 32 + 8 < 256
    assert report.within_budget is False
    assert report.tool_tokens > 0
    assert report.overflow_tokens == report.total_tokens - 256


def test_request_budget_counts_other_wire_fields_but_not_output_cap() -> None:
    payload = {
        "model": "fixture-model",
        "stream": True,
        "messages": [{"role": "user", "content": "你好"}],
        "tools": [],
        "max_tokens": 64,
        "reasoning_effort": "high",
    }
    input_payload = {key: value for key, value in payload.items() if key != "max_tokens"}

    report = assess_request_budget(
        payload,
        context_window=256,
        output_reserve_tokens=64,
        safety_margin_tokens=8,
    )

    assert report.request_tokens == estimate_context_tokens(
        json.dumps(input_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    )


def test_unknown_context_window_is_reported_as_unknown_not_as_a_pass() -> None:
    report = assess_request_budget(
        {"messages": [{"role": "user", "content": "你好"}], "tools": []},
        context_window=None,
        output_reserve_tokens=64,
    )

    assert report.within_budget is None
    assert report.remaining_tokens is None


def test_openai_compat_adapter_refuses_over_budget_payload_before_dispatch() -> None:
    stream_fn = OpenAICompatStreamFn(
        base_url="http://127.0.0.1:1",
        model_name="fixture-model",
        timeout_seconds=1,
    )
    tool = ToolDeclaration(
        name="large_catalog_entry",
        description="长工具说明。" * 100,
        parameters={"type": "object", "properties": {"value": {"type": "string"}}},
    )
    context = AgentContext(
        messages=[SystemMessage(content="系统"), UserMessage(content="列出章节。")],
        tools=[tool],
    )
    model = Model(id="tiny-window", context_window=64, max_output_tokens=8)

    async def scenario():
        stream = await stream_fn(model, context, {})
        events = [event async for event in stream]
        final = await stream.result()
        return stream, events, final

    stream, events, final = asyncio.run(scenario())

    assert stream._thread is None, "超预算的完整 payload 不得创建 provider 读取线程"
    assert [event["type"] for event in events] == ["error"]
    assert final.stop_reason.value == "error"
    assert (final.error_message or "").startswith("request_budget_exceeded:")


def test_output_cap_accounts_for_tool_schemas_before_final_budget_gate() -> None:
    stream_fn = OpenAICompatStreamFn(base_url="https://example.test/v1")
    tool = ToolDeclaration(
        name="large_catalog_entry",
        description="长工具说明。" * 100,
        parameters={"type": "object", "properties": {"value": {"type": "string"}}},
    )
    model = Model(id="bounded", context_window=1_200, max_output_tokens=1_000)
    transcript = [SystemMessage(content="系统", tools_added=[tool]), UserMessage(content="列出章节。")]

    payload = stream_fn.build_payload(model, transcript, {})

    assert 0 < payload["max_tokens"] < 1_000
