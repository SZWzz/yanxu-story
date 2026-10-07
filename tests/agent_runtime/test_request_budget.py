"""The host and wire adapter share one conservative final-payload estimator."""

from __future__ import annotations

import asyncio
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
    assert report["output_reserve"] == 358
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
    assert report["output_reserve"] == 512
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
