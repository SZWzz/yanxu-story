from __future__ import annotations

import json
import hashlib
import asyncio
import pytest
from backend.agent_runtime.request_budget import assess_request_budget
from backend.agent_runtime.request_budget import RequestBudgetExceeded
from backend.agent_runtime.provider import OpenAICompatStreamFn
from backend.agent_core.types import AgentContext, Model, SystemMessage, ToolDeclaration, UserMessage
from backend.context_builder import estimate_context_tokens
from types import SimpleNamespace
from backend.agent_core.types import (
    AssistantMessage,
    Model,
    SystemMessage,
    TextContent,
    ToolCall,
    ToolDeclaration,
    ToolResultMessage,
    UserMessage,
)
from backend.agent_runtime.request_budget import inspect_request_budget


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


def test_responses_max_output_tokens_are_reserved_without_counting_as_input() -> None:
    payload = {
        "model": "fixture-model",
        "input": [{"role": "user", "content": [{"type": "input_text", "text": "你好"}]}],
        "max_output_tokens": 64,
    }
    input_payload = {key: value for key, value in payload.items() if key != "max_output_tokens"}

    report = inspect_request_budget(payload, context_window=4096)

    assert report["estimated_input_tokens"] == estimate_context_tokens(
        json.dumps(input_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    )
    assert report["output_reserve"] == 819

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
        description="长工具说明。" * 1_000,
        parameters={"type": "object", "properties": {"value": {"type": "string"}}},
    )
    context = AgentContext(
        messages=[SystemMessage(content="系统", tools_added=[tool]), UserMessage(content="列出章节。")],
        tools=[tool],
    )
    model = Model(id="tiny-window", context_window=1024, max_output_tokens=8)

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
    stream_fn = OpenAICompatStreamFn(base_url="https://example.test/v1", provider="command-code")
    tool = ToolDeclaration(
        name="large_catalog_entry",
        description="长工具说明。" * 300,
        parameters={"type": "object", "properties": {"value": {"type": "string"}}},
    )
    model = Model(id="bounded", context_window=2_048, max_output_tokens=1_000)
    transcript = [SystemMessage(content="系统", tools_added=[tool]), UserMessage(content="列出章节。")]

    with pytest.raises(RequestBudgetExceeded) as raised:
        stream_fn.build_payload(model, transcript, {})

    # The planned cap is bounded by the small model window (window // 4), and is
    # not reduced again just because this tool schema pushes the request over budget.
    assert raised.value.report["output_reserve"] == 512
    assert raised.value.report["safety_reserve"] == 512


def test_provider_final_gate_uses_the_same_exact_model_policy_override() -> None:
    options = {
        "global": {"reserve_tokens": 1024},
        "models": {"command-code/fixture-model": {"reserve_tokens": 3000}},
    }
    stream_fn = OpenAICompatStreamFn(
        base_url="https://example.test/v1",
        provider="command-code",
        context_policy_options=options,
    )
    tool = ToolDeclaration(
        name="large_catalog_entry",
        description="长工具说明。" * 1_000,
        parameters={"type": "object", "properties": {"value": {"type": "string"}}},
    )
    model = SimpleNamespace(
        id="fixture-model",
        provider="command-code",
        context_window=4096,
        max_output_tokens=None,
    )
    transcript = [SystemMessage(content="系统", tools_added=[tool]), UserMessage(content="列出章节。")]

    with pytest.raises(RequestBudgetExceeded) as raised:
        stream_fn.build_payload(model, transcript, {})

    assert raised.value.report["output_reserve"] == 3000
    assert raised.value.report["safety_reserve"] == 512

def test_large_chinese_request_and_full_tool_schema_exceed_small_window():
    payload = {
        "model": "small-local",
        "messages": [{"role": "user", "content": "海" * 6_000}],
        "tools": [{
            "type": "function",
            "function": {
                "name": "read_allowed_record",
                "description": "读取同项目授权资料。" * 500,
                "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
            },
        }],
        "max_tokens": 358,
    }

    report = inspect_request_budget(payload, context_window=4096)

    assert report["fit"] is False
    assert report["estimated_input_tokens"] > 4096
    assert report["output_reserve"] == 819
    assert report["safety_reserve"] == 512
    assert report["estimated_total"] > 4096
    assert report["estimated"] is True
    assert "海" not in str(report)
    assert "read_allowed_record" not in str(report)

def test_request_within_window_reports_wire_and_output_reserves():
    payload = {
        "model": "small-local",
        "messages": [{"role": "user", "content": "请讨论地点关系。"}],
        "tools": [],
        "max_tokens": 512,
    }

    report = inspect_request_budget(payload, context_window=4096)

    assert report["fit"] is True
    assert report["estimated_input_tokens"] > 0
    assert report["output_reserve"] == 819
    assert report["safety_reserve"] == 512
    assert report["estimated_total"] <= 4096

def test_host_dispatch_gate_also_blocks_a_deterministic_stream(tmp_path):
    """Injected deterministic model paths cannot bypass the host-side gate."""
    from backend.agent_runtime.runner import CoreHarness
    from backend.agent_tools import AgentToolContext, AgentToolRegistry
    from backend.story_state import StoryStateStore

    calls = []

    async def deterministic_stream(_model, _context, _options):
        calls.append("dispatched")
        raise AssertionError("an over-budget request reached the deterministic stream")

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session",
        turn_id="turn",
        run_id="run",
        attempt_id="attempt",
        store=story,
        notes_root=tmp_path,
    )
    harness = CoreHarness(
        AgentToolRegistry(),
        stream_fn=deterministic_stream,
        model=Model(id="small-local", context_window=4096, max_output_tokens=358),
        max_turns=2,
    )
    events = []

    async def collect(event):
        events.append(event)

    async def scenario():
        return await harness.run(
            prompt="请完整分析：" + "海" * 6_000,
            context=context,
            on_event=collect,
        )

    outcome = asyncio.run(scenario())

    assert calls == []
    assert outcome.status == "failed"
    assert outcome.detail["code"] == "request_budget_exceeded"
    assert "海" not in str(outcome.detail)
    reports = [event.payload for event in events if event.type == "request_budget"]
    assert len(reports) == 1
    assert reports[0]["fit"] is False
    assert "海" not in str(reports[0])

def test_host_gate_records_each_accepted_dispatch_with_its_own_fingerprint(tmp_path):
    from backend.agent_runtime.runner import CoreHarness
    from backend.agent_tools import AgentToolContext, AgentToolRegistry
    from backend.story_state import StoryStateStore

    calls = []
    events = []

    async def deterministic_stream(_model, context, _options):
        calls.append(tuple(context.messages))
        return object()

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session",
        turn_id="turn",
        run_id="run",
        attempt_id="attempt",
        store=story,
        notes_root=tmp_path,
    )
    harness = CoreHarness(
        AgentToolRegistry(),
        stream_fn=deterministic_stream,
        model=Model(id="small-local", context_window=4096, max_output_tokens=512),
    )

    async def collect(event):
        events.append(event)

    async def scenario():
        dispatch = harness._budgeted_stream_fn(collect)
        model = harness.model
        await dispatch(model, SimpleNamespace(messages=[UserMessage(content="第一轮")]), {})
        await dispatch(
            model,
            SimpleNamespace(messages=[
                UserMessage(content="第二轮"),
                AssistantMessage(
                    content=[ToolCall(id="call-1", name="read_record", arguments={"id": "x"})]
                ),
                ToolResultMessage(
                    tool_call_id="call-1",
                    tool_name="read_record",
                    content=[TextContent(text="读取完成")],
                ),
            ]),
            {},
        )

    asyncio.run(scenario())
    reports = [event for event in events if event.type == "request_budget"]

    assert len(calls) == 2
    assert [event.status for event in reports] == ["accepted", "accepted"]
    assert len({event.payload["payload_fingerprint"] for event in reports}) == 2
    assert all(event.payload["fit"] is True for event in reports)


def test_host_dispatch_links_provider_input_usage_to_its_request_id(tmp_path):
    from backend.agent_core.types import AssistantMessage, StopReason, Usage
    from backend.agent_runtime.runner import CoreHarness
    from backend.agent_tools import AgentToolContext, AgentToolRegistry
    from backend.story_state import StoryStateStore

    events = []

    class CompletedStream:
        async def __aiter__(self):
            yield {"type": "done"}

        async def result(self):
            return AssistantMessage(
                usage=Usage(input=1_234, output=987, total_tokens=2_221),
                stop_reason=StopReason.STOP,
            )

    async def deterministic_stream(_model, _context, _options):
        return CompletedStream()

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    tool_context = AgentToolContext(
        project_id="alpha",
        session_id="session",
        turn_id="turn",
        run_id="run",
        attempt_id="attempt",
        store=story,
        notes_root=tmp_path,
    )
    harness = CoreHarness(
        AgentToolRegistry(),
        stream_fn=deterministic_stream,
        model=Model(id="small-local", context_window=4096, max_output_tokens=512),
    )

    async def collect(event):
        events.append(event)

    async def scenario():
        dispatch = harness._budgeted_stream_fn(collect)
        response = await dispatch(
            harness.model,
            SimpleNamespace(messages=[UserMessage(content="一条请求")]),
            {},
        )
        _ = [frame async for frame in response]
        await response.result()

    asyncio.run(scenario())
    dispatched = next(event for event in events if event.type == "request_budget")
    usage = next(event for event in events if event.type == "context_usage")

    assert usage.status == "corrected"
    assert usage.payload["model_request_id"] == dispatched.payload["model_request_id"]
    assert usage.payload["input_tokens"] == 1_234
    assert "output_tokens" not in usage.payload

def test_model_messages_are_counted_as_complete_serialized_payload():
    from backend.agent_runtime.provider import build_wire_payload

    model = Model(id="small-local", context_window=4096, max_output_tokens=512)
    messages = [
        SystemMessage(
            content="调用必要工具。",
            tools_added=[ToolDeclaration(
                name="read_allowed_record",
                description="读取资料。",
                parameters={"type": "object", "properties": {}},
            )],
        ),
        UserMessage(content="讨论地点。"),
    ]

    payload = build_wire_payload(model, messages, {})
    report = inspect_request_budget(payload, context_window=4096)

    assert payload["messages"][0]["content"] == "调用必要工具。"
    assert len(payload["tools"]) == 1
    assert report["estimated_input_tokens"] > 0


def test_request_budget_reuses_immutable_message_revision_weights_without_changing_counts():
    from backend.agent_runtime import request_budget

    request_budget._clear_message_weight_cache()
    history = [
        {"role": "system", "content": "持续性故事指令。"},
        {"role": "user", "content": "海边的灯塔与👩🏽‍🚀。" * 40},
    ]

    def payload(messages):
        return {
            "model": "fixture",
            "messages": messages,
            "tools": [{"type": "function", "function": {"name": "read_chapter"}}],
            "max_tokens": 512,
        }

    first_payload = payload([*history, {"role": "assistant", "content": "第一轮回答。"}])
    first_serialized = json.dumps(
        {key: value for key, value in first_payload.items() if key != "max_tokens"},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    first_expected = estimate_context_tokens(first_serialized)
    first = inspect_request_budget(first_payload, context_window=10_000)
    first_cache = request_budget._message_weight_cache_info()

    second_payload = payload([*history, {"role": "assistant", "content": "第二轮回答。"}])
    second_serialized = json.dumps(
        {key: value for key, value in second_payload.items() if key != "max_tokens"},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    second_expected = estimate_context_tokens(second_serialized)
    second = inspect_request_budget(second_payload, context_window=10_000)
    second_cache = request_budget._message_weight_cache_info()

    assert first["estimated_input_tokens"] == first_expected
    assert second["estimated_input_tokens"] == second_expected
    assert first["payload_fingerprint"] == hashlib.sha256(first_serialized.encode("utf-8")).hexdigest()
    assert second["payload_fingerprint"] == hashlib.sha256(second_serialized.encode("utf-8")).hexdigest()
    assert first_cache["misses"] == 3
    assert second_cache["hits"] >= 2
    assert second_cache["misses"] == 4
