from __future__ import annotations

import asyncio
import importlib.metadata


def test_pydantic_ai_runtime_dependency_is_pinned() -> None:
    assert importlib.metadata.version("pydantic-ai-slim") == "2.43.0"


def test_function_model_streams_a_tool_call_and_final_result() -> None:
    from pydantic_ai import Agent
    from pydantic_ai.models.function import DeltaToolCall, FunctionModel
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart

    calls: list[str] = []

    async def stream_function(messages, _info):
        if any(isinstance(part, ToolReturnPart) for message in messages for part in message.parts):
            yield "context loaded"
        else:
            yield {
                0: DeltaToolCall(
                    name="read_context",
                    json_args='{"topic":"story"}',
                    tool_call_id="read-context",
                )
            }

    agent = Agent(FunctionModel(stream_function=stream_function), output_type=str)

    @agent.tool_plain
    def read_context(topic: str) -> str:
        calls.append(topic)
        return "灯塔规则"

    events = []
    async def exercise() -> None:
        async with agent.run_stream_events(
            "读取故事上下文",
            conversation_id="conversation-phase-0",
            run_id="attempt-phase-0",
        ) as stream:
            async for event in stream:
                events.append(event)

    asyncio.run(exercise())

    assert calls == ["story"]
    assert events[-1].event_kind == "agent_run_result"
    assert events[-1].result.output == "context loaded"


def test_deferred_resume_uses_a_new_run_id_and_same_conversation() -> None:
    from pydantic_ai import Agent
    from pydantic_ai.models.function import FunctionModel
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
    from pydantic_ai.tools import DeferredToolRequests

    executions: list[str] = []

    def model_function(messages, _info):
        if any(isinstance(part, ToolReturnPart) for message in messages for part in message.parts):
            return ModelResponse(parts=[TextPart("approved result")])
        return ModelResponse(
            parts=[ToolCallPart("write_story", {"title": "灯塔"}, tool_call_id="write-story")]
        )

    agent = Agent(FunctionModel(model_function), output_type=[str, DeferredToolRequests])

    @agent.tool_plain(requires_approval=True)
    def write_story(title: str) -> str:
        executions.append(title)
        return "saved"

    async def exercise():
        first = await agent.run(
            "请写入故事",
            conversation_id="conversation-approval",
            run_id="attempt-1",
        )
        assert isinstance(first.output, DeferredToolRequests)
        assert first.run_id == "attempt-1"
        assert first.conversation_id == "conversation-approval"
        assert executions == []

        second = await agent.run(
            None,
            message_history=first.all_messages(),
            deferred_tool_results=first.output.build_results(approve_all=True),
            conversation_id="conversation-approval",
            run_id="attempt-2",
        )
        return first, second

    first, second = asyncio.run(exercise())

    assert second.output == "approved result"
    assert second.run_id == "attempt-2"
    assert second.conversation_id == "conversation-approval"
    assert first.run_id != second.run_id
    assert executions == ["灯塔"]


def test_model_message_history_round_trips_without_losing_tool_protocol() -> None:
    from pydantic_ai import Agent
    from pydantic_ai.models.function import FunctionModel
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart, ModelMessagesTypeAdapter

    def model_function(messages, _info):
        if any(isinstance(part, ToolReturnPart) for message in messages for part in message.parts):
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(parts=[ToolCallPart("read", {}, tool_call_id="read-1")])

    agent = Agent(FunctionModel(model_function), output_type=str)

    @agent.tool_plain
    def read() -> str:
        return "value"

    result = __import__("asyncio").run(agent.run("go", run_id="history-attempt"))
    encoded = ModelMessagesTypeAdapter.dump_json(result.all_messages())
    restored = ModelMessagesTypeAdapter.validate_json(encoded)

    assert len(restored) == len(result.all_messages())
    assert any(
        isinstance(part, ToolCallPart)
        for message in restored
        for part in message.parts
    )
    assert any(
        isinstance(part, ToolReturnPart)
        for message in restored
        for part in message.parts
    )
