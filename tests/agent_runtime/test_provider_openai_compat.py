"""0.6.0 P06：OpenAI 形状 Provider Adapter（core 的 StreamFn 注入点）。

计划 §6 P06 那一行的验收：**HTTP fixture** 验证 SSE 拆包、交错 tool call、finish/usage、
错误/超时/取消、能力不足、秘密哨兵。全部走真 socket（`tests/agent_runtime/wire_fixture.py`
逐帧 write+flush，可注入故障），所以拆包边界是真实被测的东西，而不是一个假想问题。

两条不可让的契约：
* **StreamFn 不得抛错**（P01 契约范围：失败走终态 `stopReason`）。每个失败路径都断言
  返回的是终态消息，而不是异常 —— 抛出去会让宿主要区分「实现坏了」和「provider 坏了」。
* **一次调用只发一次模型请求**（计划 §80）。工具循环在 `agent_loop.py`，adapter 里再藏一个
  循环就会变成两个真相。

这里**不**证明真 Provider 可用（计划 §8 第 4 条要求独立报告，不用 fixture 顶替）。
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest
from child_process import run_python_child

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
# loop_helpers 是 tests/agent_core 的共享夹具；pytest 只把测试文件自己所在的目录放进 sys.path，
# 所以这里显式加上 —— 复制一份夹具会产生「两份差一点的相同夹具」那个老问题。
sys.path.insert(0, str(ROOT / "tests" / "agent_core"))

from backend.agent_core.agent_loop import AgentLoopConfig, run_agent_loop
from backend.agent_core.cancellation import CancellationToken
from backend.agent_core.messages import to_tool_declaration
from backend.agent_core.types import (
    AgentContext,
    AssistantMessage,
    Model,
    StopReason,
    SystemMessage,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)
from backend.agent_runtime.provider import (
    CAPABILITY_MATRIX,
    OpenAICompatStream,
    OpenAICompatStreamFn,
    capability_for,
)
from wire_fixture import (
    WireFixture,
    delta,
    done_frame,
    frame,
    requests_of,
    stream_plan,
)
from loop_helpers import RecordingSink, make_tool, ok_result, run, user

SENTINEL_KEY = "sk-SENTINEL-never-echo-me"


def fn_for(fixture, **kwargs):
    defaults = dict(
        base_url=fixture.base_url,
        api_key=SENTINEL_KEY,
        provider="openai",
        model_name="fixture-model",
        timeout_seconds=kwargs.pop("timeout_seconds", 5.0),
    )
    defaults.update(kwargs)
    return OpenAICompatStreamFn(**defaults)


def transcript(*messages):
    return AgentContext(messages=list(messages))


def call_stream(stream_fn, messages, *, model=None, options=None):
    """跑一次 adapter，返回 (帧类型序列, 终态消息)。"""

    async def scenario():
        stream = await stream_fn(model or Model(id="fixture-model"), AgentContext(messages=list(messages)), options or {})
        kinds = []
        async for event in stream:
            kinds.append(event.get("type"))
            if event.get("type") in ("done", "error"):
                break
        return kinds, await stream.result()

    return run(asyncio.wait_for(scenario(), timeout=20))


# --- 请求构造 -----------------------------------------------------------------


def test_payload_carries_the_transcript_in_wire_shape() -> None:
    """core 的 transcript → OpenAI messages：四种 role 各自有唯一的 wire 形状。"""
    plan = stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        tools = [make_tool("stage", ok_result)]
        context = AgentContext(
            messages=[
                SystemMessage(content="基线"),
                UserMessage(content="问"),
                AssistantMessage(content=[TextContent(text="答"), ToolCall(id="c1", name="stage", arguments={"p": 1})],
                                 stop_reason=StopReason.TOOL_USE),
                ToolResultMessage(tool_call_id="c1", tool_name="stage", content=[TextContent(text="ok")]),
            ],
            tools=tools,
        )
        call_stream(fn_for(fixture), context.messages)

    sent = requests_of("chat/completions")[-1]["body"]
    roles = [m["role"] for m in sent["messages"]]
    assert roles == ["system", "user", "assistant", "tool"]
    assert sent["messages"][1]["content"] == "问"
    assert sent["messages"][2]["tool_calls"][0]["id"] == "c1"
    assert json.loads(sent["messages"][2]["tool_calls"][0]["function"]["arguments"]) == {"p": 1}
    assert sent["messages"][3]["tool_call_id"] == "c1"
    assert sent["stream"] is True


def test_command_code_responses_route_builds_responses_api_payload_and_parses_text() -> None:
    frames = [
        frame('event: response.output_text.delta\ndata: {"type":"response.output_text.delta","delta":"完成"}\n\n'),
        frame(
            'event: response.completed\ndata: '
            '{"type":"response.completed","response":{"status":"completed",'
            '"output":[{"type":"message","content":[{"type":"output_text","text":"完成"}]}],'
            '"usage":{"input_tokens":4,"output_tokens":2}}}\n\n'
        ),
    ]
    with WireFixture([stream_plan(*frames)]) as fixture:
        fn = fn_for(fixture, provider="command-code", endpoint_kind="openai-responses", session_id="responses-conversation-1")
        kinds, final = call_stream(
            fn,
            [SystemMessage(content="系统约束"), UserMessage(content="写下一章")],
            model=Model(id="openai/gpt-5.5", context_window=100_000, max_output_tokens=8192),
            options={"reasoning": "high"},
        )

    sent = requests_of("/responses")[-1]
    assert sent["headers"]["commandcode-session-id"] == "responses-conversation-1"
    assert "x-opencode-session" not in sent["headers"]
    assert sent["body"]["input"] == [
        {"role": "system", "content": [{"type": "input_text", "text": "系统约束"}]},
        {"role": "user", "content": [{"type": "input_text", "text": "写下一章"}]},
    ]
    assert sent["body"]["max_output_tokens"] == 8192
    assert sent["body"]["reasoning"] == {"effort": "high"}
    assert "messages" not in sent["body"]
    assert "text_delta" in kinds
    assert final.stop_reason is StopReason.STOP
    assert [block.text for block in final.content if isinstance(block, TextContent)] == ["完成"]
    assert final.usage.input == 4
    assert final.usage.output == 2


def test_command_code_responses_route_preserves_function_tool_calls() -> None:
    tool = make_tool("stage", ok_result)
    declaration = to_tool_declaration(tool)
    frames = [
        frame(
            "event: response.output_item.added\ndata: "
            + json.dumps(
                {
                    "type": "response.output_item.added",
                    "output_index": 0,
                    "item": {
                        "type": "function_call",
                        "id": "fc-1",
                        "call_id": "call-1",
                        "name": "stage",
                        "arguments": "",
                    },
                }
            )
            + "\n\n"
        ),
        frame(
            "event: response.function_call_arguments.delta\ndata: "
            + json.dumps(
                {
                    "type": "response.function_call_arguments.delta",
                    "output_index": 0,
                    "call_id": "call-1",
                    "delta": '{"chapter":"next"}',
                }
            )
            + "\n\n"
        ),
        frame(
            "event: response.completed\ndata: "
            + json.dumps(
                {
                    "type": "response.completed",
                    "response": {
                        "status": "completed",
                        "output": [
                            {
                                "type": "function_call",
                                "id": "fc-1",
                                "call_id": "call-1",
                                "name": "stage",
                                "arguments": '{"chapter":"next"}',
                            }
                        ],
                        "usage": {"input_tokens": 9, "output_tokens": 3},
                    },
                }
            )
            + "\n\n"
        ),
    ]
    with WireFixture([stream_plan(*frames)]) as fixture:
        fn = fn_for(fixture, provider="command-code", endpoint_kind="openai-responses")
        kinds, final = call_stream(
            fn,
            [
                SystemMessage(content="请调用工具", tools_added=[declaration]),
                UserMessage(content="写下一章"),
            ],
            model=Model(id="openai/gpt-5.5", context_window=100_000, max_output_tokens=8192),
        )

    sent = requests_of("/responses")[-1]["body"]
    assert sent["tools"] == [{
        "type": "function",
        "name": "stage",
        "description": tool.description,
        "parameters": tool.parameters,
    }]
    assert "messages" not in sent
    assert "toolcall_delta" in kinds
    calls = [block for block in final.content if isinstance(block, ToolCall)]
    assert len(calls) == 1
    assert calls[0].id == "call-1"
    assert calls[0].name == "stage"
    assert calls[0].arguments == {"chapter": "next"}
    assert final.stop_reason is StopReason.TOOL_USE
    assert final.usage.input == 9
    assert final.usage.output == 3


def test_command_code_anthropic_route_builds_messages_payload_and_parses_tool_calls() -> None:
    tool = make_tool("stage", ok_result)
    declaration = to_tool_declaration(tool)
    frames = [
        frame(
            'event: message_start\ndata: '
            '{"type":"message_start","message":{"usage":{"input_tokens":7}}}\n\n'
        ),
        frame(
            'event: content_block_start\ndata: '
            '{"type":"content_block_start","index":0,"content_block":{"type":"tool_use",'
            '"id":"call-1","name":"stage","input":{}}}\n\n'
        ),
        frame(
            "event: content_block_delta\ndata: "
            + json.dumps(
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {
                        "type": "input_json_delta",
                        "partial_json": '{"chapter":"next"}',
                    },
                }
            )
            + "\n\n"
        ),
        frame('event: content_block_stop\ndata: {"type":"content_block_stop","index":0}\n\n'),
        frame(
            'event: message_delta\ndata: '
            '{"type":"message_delta","delta":{"stop_reason":"tool_use"},'
            '"usage":{"output_tokens":3}}\n\n'
        ),
        frame('event: message_stop\ndata: {"type":"message_stop"}\n\n'),
    ]
    with WireFixture([stream_plan(*frames)]) as fixture:
        fn = fn_for(fixture, provider="command-code", endpoint_kind="anthropic-messages", session_id="messages-conversation-1")
        kinds, final = call_stream(
            fn,
            [
                SystemMessage(content="请使用工具", tools_added=[declaration]),
                UserMessage(content="写下一章"),
            ],
            model=Model(id="claude-sonnet-5", context_window=200_000, max_output_tokens=64_000),
        )

    sent = requests_of("/messages")[-1]
    assert sent["headers"]["commandcode-session-id"] == "messages-conversation-1"
    assert "x-opencode-session" not in sent["headers"]
    assert sent["body"]["system"] == "请使用工具"
    assert sent["body"]["messages"] == [{"role": "user", "content": "写下一章"}]
    # Explicit max_output_tokens=64k is no longer clamped to the default 16k
    # reserve, only safety-clamped to window // 4 (50k for a 200k window).
    assert sent["body"]["max_tokens"] == 50_000
    assert sent["body"]["stream"] is True
    assert sent["body"]["tools"][0]["name"] == "stage"
    assert "toolcall_delta" in kinds
    assert final.stop_reason is StopReason.TOOL_USE
    calls = [block for block in final.content if isinstance(block, ToolCall)]
    assert len(calls) == 1
    assert calls[0].name == "stage"
    assert calls[0].arguments == {"chapter": "next"}
    assert final.usage.input == 7
    assert final.usage.output == 3


def test_tools_are_taken_from_the_transcript_not_from_a_second_source() -> None:
    """计划 §4.1：transcript 是 LLM 边界的唯一真相，工具集由 system 消息的声明推出来。

    adapter 若从别处（比如宿主工具表）取 tools，就会和 transcript 声明漂移 —— 那正是
    「模型看到的 ≠ 能执行的」那一类缺陷。
    """
    tools = [make_tool("alpha", ok_result), make_tool("beta", ok_result)]
    plan = stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        messages = [
            SystemMessage(content="基线", tools_added=[to_tool_declaration(t) for t in tools]),
            UserMessage(content="问"),
        ]
        call_stream(fn_for(fixture), messages)

    sent = requests_of("chat/completions")[-1]["body"]
    assert [t["function"]["name"] for t in sent["tools"]] == ["alpha", "beta"]


def test_removed_tool_declaration_keeps_the_wire_set_in_sync_with_the_transcript() -> None:
    """第二回合撤掉一个工具：请求里的工具集必须是「已生效集」，不是并集。"""
    tools = [make_tool("alpha", ok_result), make_tool("beta", ok_result)]
    added = [to_tool_declaration(t) for t in tools]
    plan = stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        messages = [
            SystemMessage(content="基线", tools_added=added),
            UserMessage(content="问"),
            AssistantMessage(content=[TextContent(text="第一段")], stop_reason=StopReason.STOP),
            SystemMessage(content="", tools_removed=[added[1]]),
        ]
        call_stream(fn_for(fixture), messages)

    sent = requests_of("chat/completions")[-1]["body"]
    assert [t["function"]["name"] for t in sent["tools"]] == ["alpha"]


def test_max_tokens_uses_model_limits_after_estimating_the_complete_payload() -> None:
    """The configured output reserve is clamped only after messages and tools are counted."""
    plan = stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        model = Model(id="fixture-model", max_output_tokens=512, context_window=4000)
        call_stream(fn_for(fixture), [UserMessage(content="问" * 100)], model=model)
        sent = requests_of("chat/completions")[-1]["body"]
        assert sent["max_tokens"] == 512

        plan2 = stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan2]) as fixture2:
        model = Model(id="fixture-model", context_window=4000)
        call_stream(fn_for(fixture2), [UserMessage(content="问" * 100)], model=model)
        clamped = requests_of("chat/completions")[-1]["body"]["max_tokens"]
        assert clamped < 4000 and clamped > 0, "被窗口预算夹过，但不是原值"


def test_adapter_final_gate_rejects_oversized_payload_before_http_dispatch() -> None:
    with WireFixture([]) as fixture:
        _kinds, final = call_stream(
            fn_for(fixture),
            [UserMessage(content="请完整分析：" + "海" * 6_000)],
            model=Model(id="small-local", context_window=4096, max_output_tokens=358),
        )

    assert final.stop_reason is StopReason.ERROR
    assert str(final.error_message).startswith("request_budget_exceeded:")
    assert requests_of("chat/completions") == []


def test_api_key_travels_only_as_a_header_and_never_in_payload_or_error_text() -> None:
    """秘密哨兵：凭据只能进 header，且失败信息里不得回显。"""
    plan = stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan, {"kind": "status", "code": 500, "body": {"error": {"message": "上游炸了"}}}]) as fixture:
        stream_fn = fn_for(fixture)
        call_stream(stream_fn, [UserMessage(content="问")])
        sent = requests_of("chat/completions")[-1]
        assert sent["headers"]["authorization"] == f"Bearer {SENTINEL_KEY}"
        assert SENTINEL_KEY not in sent["raw"].decode("utf-8")

        _kinds, final = call_stream(stream_fn, [UserMessage(content="问")])
        assert SENTINEL_KEY not in (final.error_message or ""), "错误文本会被宿主写进 timeline 给浏览器看"
        assert SENTINEL_KEY not in json.dumps(final.__dict__, default=str)
        # 第二道断言是 2026-09-24 补的：只盯「我们那张 key 没被回显」在有了脱敏之后**会变虚**
        # —— 凭据形状会被红掉，于是「把整个请求头字典抄进正文」这种写法也能通过。
        # 用一个非凭据的请求头值钉住真正的政策：**请求头不进正文**，不管它像不像秘密。
        message = final.error_message or ""
        for value in ("https://storyide.local", "Yanxu/0.6.0"):
            assert value not in message, f"请求头被抄进失败信息了：{message}"


def test_reasoning_from_options_maps_onto_the_provider_field() -> None:
    plan = stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        call_stream(fn_for(fixture), [UserMessage(content="问")], options={"reasoning": "high"})
        assert requests_of("chat/completions")[-1]["body"]["reasoning_effort"] == "high"

    plan2 = stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan2]) as fixture2:
        call_stream(fn_for(fixture2), [UserMessage(content="问")], options={"reasoning": None})
        assert "reasoning_effort" not in requests_of("chat/completions")[-1]["body"]


def test_glm_47_flash_maps_binary_thinking_mode_without_reasoning_effort() -> None:
    for selected, expected in (("none", "disabled"), ("enabled", "enabled")):
        plan = stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())
        with WireFixture([plan]) as fixture:
            fn = fn_for(fixture, provider="glm", model_name="glm-4.7-flash")
            call_stream(fn, [UserMessage(content="问")], options={"reasoning": selected})
            body = requests_of("chat/completions")[-1]["body"]

        assert body["thinking"] == {"type": expected}
        assert "reasoning_effort" not in body


def test_opencode_go_reasoning_fields_use_the_existing_mapping() -> None:
    """能力矩阵里唯一有非标准 reasoning 字段的品牌，必须复用 `ai.py` 的映射而不是新写一套。"""
    from backend.ai import _opencode_go_reasoning_fields

    model_name = "deepseek-v4-flash"
    expected_top, expected_extra = _opencode_go_reasoning_fields(model_name, "high")
    assert expected_top == {"reasoning_effort": "high"}, "先确认映射本身有内容，否则下面的断言是空的"
    plan = stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        stream_fn = fn_for(fixture, provider="opencode-go", model_name=model_name)
        call_stream(stream_fn, [UserMessage(content="问")], options={"reasoning": "high"})
        body = requests_of("chat/completions")[-1]["body"]
    for key, value in {**expected_top, **expected_extra}.items():
        assert body[key] == value


# --- SSE 拆包 -----------------------------------------------------------------


def test_first_frame_emits_a_start_before_any_text() -> None:
    """没有 start 就没有 partial，宿主的中途渲染会整个失效。"""
    plan = stream_plan(delta(content="第一段"), delta(content="第二段"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert kinds[0] == "start"
    assert kinds[1:3] == ["text_delta", "text_delta"]
    assert kinds[-1] == "done"
    assert "".join(b.text for b in final.content if isinstance(b, TextContent)) == "第一段第二段"


def test_opt_in_provider_batching_emits_product_sized_body_frames_without_losing_text() -> None:
    answer = "甲" * 3_120
    pieces = [answer[offset : offset + 24] for offset in range(0, len(answer), 24)]
    plan = stream_plan(*(delta(content=piece) for piece in pieces), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        stream_fn = fn_for(fixture, text_delta_batch_chars=1_024)

        async def collect():
            stream = await stream_fn(
                Model(id="fixture-model"),
                AgentContext(messages=[UserMessage(content="写一段")]),
                {},
            )
            events = [event async for event in stream]
            return events, await stream.result()

        events, final = run(collect())

    deltas = [event for event in events if event.get("type") == "text_delta"]
    text_from = lambda message: "".join(block.text for block in message.content if isinstance(block, TextContent))
    assert [len(event["text_delta"]) for event in deltas] == [24, 1_032, 1_032, 1_032]
    assert all(event.get("partial") is not None for event in deltas)
    assert text_from(deltas[-1]["partial"]) == answer
    assert "".join(event["text_delta"] for event in deltas) == answer
    assert text_from(final) == answer


def test_provider_batching_emits_first_text_and_flushes_small_slow_frames() -> None:
    """Size batching must have a time bound, including the first short body frame."""
    from backend.agent_runtime.provider import OpenAICompatStream, _Parser

    async def scenario():
        parser = _Parser(model_id="fixture", provider="openai")
        stream = OpenAICompatStream(
            parser,
            text_delta_batch_chars=1_024,
            text_delta_batch_max_wait_seconds=0.05,
        )
        stream.attach(asyncio.get_running_loop(), asyncio.Event())
        iterator = stream.__aiter__()

        parser.text.append("首个短片段")
        stream._push("delta", ("text_delta", "首个短片段"))  # noqa: SLF001
        start = await asyncio.wait_for(anext(iterator), timeout=0.2)
        first = await asyncio.wait_for(anext(iterator), timeout=0.2)

        parser.text.append("后续片段")
        stream._push("delta", ("text_delta", "后续片段"))  # noqa: SLF001
        second = await asyncio.wait_for(anext(iterator), timeout=0.2)
        stream._push("done", parser.snapshot(terminal=True))  # noqa: SLF001
        terminal = await asyncio.wait_for(anext(iterator), timeout=0.2)
        with pytest.raises(StopAsyncIteration):
            await anext(iterator)
        return start, first, second, terminal

    start, first, second, terminal = run(scenario())
    assert start["type"] == "start"
    assert first["type"] == second["type"] == "text_delta"
    assert first["text_delta"] == "首个短片段"
    assert second["text_delta"] == "后续片段"
    assert terminal["type"] == "done"


@pytest.mark.parametrize("terminal", ["done", "error", None])
def test_plot_reviewer_short_stream_checks_queue_after_reader_exit(terminal):
    """The last provider frame can arrive between observing Empty and checking is_alive."""
    from backend.agent_runtime.provider import _Parser

    stream = OpenAICompatStream(_Parser("stub", "test"))
    sent = object()

    class Reader:
        def is_alive(self):
            if terminal:
                stream._push(terminal, sent)
            return False

    async def scenario():
        stream.attach(asyncio.get_running_loop(), asyncio.Event())
        stream._thread = Reader()
        stream._finished = True
        return await stream._next_item()

    kind, received = asyncio.run(scenario())
    if terminal:
        assert (kind, received) == (terminal, sent)
    else:
        assert kind == "error" and "EOF" in received.error_message


def test_provider_stream_coalesces_pending_thread_wakeups_without_dropping_frames() -> None:
    class Loop:
        def __init__(self):
            self.callbacks = []

        def call_soon_threadsafe(self, callback):
            self.callbacks.append(callback)

    class Wake:
        def __init__(self):
            self.calls = 0

        def set(self):
            self.calls += 1

    loop = Loop()
    wake = Wake()
    stream = OpenAICompatStream(None)
    stream.attach(loop, wake)

    for index in range(128):
        stream._push("delta", index)  # noqa: SLF001 - exercise worker-to-loop notification batching

    assert len(loop.callbacks) == 1, "排队的多帧只需要一个待执行唤醒回调"
    assert [stream._items.get_nowait() for _ in range(128)] == [  # noqa: SLF001
        ("delta", index) for index in range(128)
    ]
    loop.callbacks[0]()
    assert wake.calls == 1


def test_adapter_frames_project_into_product_deltas_that_rebuild_the_answer() -> None:
    """接缝：adapter 真实帧 → `EventProjector` → 产品 delta。

    两侧各自的单测都盖不住这一格 —— 脚本流自己造 `text_delta` 文字键，投影器只认那个键，
    而 adapter 曾经只发 `{"type": "text_delta", "partial": ...}`。于是真 provider 路径上
    一条 delta 都落不到 SSE（作者只在整段答案出现时看到字），全量测试却仍然是绿的。
    第一个量到它的是 p06-perf 的 SSE 基线：24/24 回合 `deltas=0`。
    """
    from backend.agent_runtime.event_projection import EventProjector

    plan = stream_plan(delta(content="第一段"), delta(content="第二段"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        config = AgentLoopConfig(stream_fn=fn_for(fixture), model=Model(id="fixture-model"))
        sink = RecordingSink()
        run(run_agent_loop([UserMessage(content="收紧这一段")], AgentContext(messages=[]), config, None, sink))

    projector = EventProjector()
    projected = [event for core_event in sink.events for event in projector.project(core_event)]
    deltas = [str(e.payload.get("text_delta") or "") for e in projected if e.type == "assistant_message_delta"]
    assert deltas == ["第一段", "第二段"], (
        f"真 provider 帧没有把增量文字带到产品事件里：{deltas}；"
        f"帧类型={[getattr(e, 'type', '?') for e in sink.events]}"
    )
    assert "".join(deltas) == "第一段第二段"


def test_a_json_object_split_across_two_writes_is_reassembled() -> None:
    """真 socket 会在任意字节处切。按行缓冲 + 空行分隔才是对的。"""
    whole = delta(content="被切成两半")
    head, tail = whole[:23], whole[23:]
    plan = stream_plan(frame(head), frame(tail), frame("data: [DONE]\n\n"))
    with WireFixture([plan]) as fixture:
        _kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert final.stop_reason is StopReason.STOP
    assert final.content[0].text == "被切成两半"


def test_two_frames_arriving_in_one_read_are_both_parsed() -> None:
    plan = stream_plan(frame(delta(content="甲") + delta(content="乙") + done_frame()))
    with WireFixture([plan]) as fixture:
        kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert kinds.count("text_delta") == 2
    assert final.content[0].text == "甲乙"


def test_comment_and_ping_lines_are_ignored_not_turned_into_text() -> None:
    plan = stream_plan(frame(": keep-alive\n\n"), delta(content="正文"), frame('{"ignored": true}\n\n'),
                       delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        _kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert final.content[0].text == "正文"
    assert final.stop_reason is StopReason.STOP


def test_tool_call_arguments_arriving_in_fragments_become_one_call() -> None:
    plan = stream_plan(
        delta(tool_calls=[{"index": 0, "id": "c1", "type": "function", "function": {"name": "stage", "arguments": ""}}]),
        delta(tool_calls=[{"index": 0, "function": {"arguments": "{\"path\""}}]),
        delta(tool_calls=[{"index": 0, "function": {"arguments": ": \"第三章.md\"}"}}]),
        delta(finish_reason="tool_calls"),
        done_frame(),
    )
    with WireFixture([plan]) as fixture:
        kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    calls = [b for b in final.content if isinstance(b, ToolCall)]
    assert len(calls) == 1 and calls[0].id == "c1" and calls[0].name == "stage"
    assert calls[0].arguments == {"path": "第三章.md"}
    assert final.stop_reason is StopReason.TOOL_USE
    assert kinds.count("toolcall_delta") >= 1


def test_interleaved_tool_calls_are_kept_apart_by_index() -> None:
    """交错的两笔调用：按 index 分桶，否则会拼成一条参数坏掉的调用。"""
    plan = stream_plan(
        delta(tool_calls=[{"index": 0, "id": "c1", "type": "function", "function": {"name": "a", "arguments": "{\"p\":"}}]),
        delta(tool_calls=[{"index": 1, "id": "c2", "type": "function", "function": {"name": "b", "arguments": "{\"p\":"}}]),
        delta(tool_calls=[{"index": 0, "function": {"arguments": "1}"}}]),
        delta(tool_calls=[{"index": 1, "function": {"arguments": "2}"}}]),
        delta(finish_reason="tool_calls"),
        done_frame(),
    )
    with WireFixture([plan]) as fixture:
        _kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
        calls = [b for b in final.content if isinstance(b, ToolCall)]
    assert [(c.id, c.name, c.arguments) for c in calls] == [
        ("c1", "a", {"p": 1}), ("c2", "b", {"p": 2})
    ]


@pytest.mark.parametrize(
    ("finish", "expected"),
    [("stop", StopReason.STOP), ("tool_calls", StopReason.TOOL_USE), ("length", StopReason.LENGTH)],
)
def test_finish_reason_maps_onto_the_core_stop_reason(finish, expected) -> None:
    plan = stream_plan(delta(content="正文"), delta(finish_reason=finish), done_frame())
    with WireFixture([plan]) as fixture:
        _kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert final.stop_reason is expected


def test_unknown_finish_reason_is_not_faked_as_stop() -> None:
    plan = stream_plan(delta(content="正文"), delta(finish_reason="content_filter"), done_frame())
    with WireFixture([plan]) as fixture:
        _kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert final.raw_stop_reason == "content_filter"
    assert final.stop_reason is not StopReason.PENDING, "没有终态会让宿主以为还能继续等"


def test_usage_maps_to_core_usage_and_missing_fields_stay_none() -> None:
    """计划 §100：厂商没报的字段是 `None`，不是 0。"""
    plan = stream_plan(delta(content="正文"), delta(finish_reason="stop"),
                       frame('data: {"id":"x","object":"chat.completion.chunk","choices":[],'
                             '"usage":{"prompt_tokens":7,"completion_tokens":3}}\n\n'), done_frame())
    with WireFixture([plan]) as fixture:
        _kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert (final.usage.input, final.usage.output) == (7, 3)
    assert final.usage.total_tokens is None and final.usage.cache_read is None
    assert final.usage.reported is True


def test_usage_fields_are_reported_independently() -> None:
    """厂商只报 completion_tokens 时，其余字段必须逐个保持未知。

    P6 的第一版打不中这条：完全没有 usage 的用例根本不走映射函数（`_usage_from` 只在
    payload 带 usage 时被调用），所以「缺失被伪造成 0」在那里是隐形的。
    """
    plan = stream_plan(delta(content="正文"), delta(finish_reason="stop"),
                       frame('data: {"choices": [], "usage": {"completion_tokens": 5}}\n\n'), done_frame())
    with WireFixture([plan]) as fixture:
        _kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert final.usage.output == 5
    assert final.usage.input is None and final.usage.total_tokens is None
    assert final.usage.cache_read is None and final.usage.reported is True


def test_no_usage_at_all_stays_unreported() -> None:
    plan = stream_plan(delta(content="正文"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        _kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert final.usage.reported is False
    assert final.usage.input is None and final.usage.output is None


def test_one_frame_with_both_channels_delivers_both_channels() -> None:
    """一帧同时带 `content` 与 `reasoning_content` 时，两条通道都要送到，正文不许被覆盖。

    2026-09-25 §8-4 第一次真跑（NVIDIA 的 `z-ai/glm-5.3-flash`）量到的形状：终态 `stop`、
    正文 3 字到位，可 `frame_kinds` 只有 `start / thinking_delta / done`，**`text_delta` 0 条**。
    原因是适配器一帧只留一个标签，同帧的 reasoning 把刚贴上的 `text_delta` 覆盖了。
    下面那条既有用例把正文与 reasoning 放在**不同帧**，所以桩路上一路绿 —— 覆盖只发生在真模型身上。
    """
    plan = stream_plan(delta(content="正文一", reasoning="想一"),
                       delta(content="正文二", reasoning="想二"),
                       delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert kinds.count("text_delta") == 2, f"正文帧被同帧的 reasoning 吃掉了：{kinds}"
    assert kinds.count("thinking_delta") == 2, f"thinking 那一半也不能丢：{kinds}"
    assert "".join(b.text for b in final.content if isinstance(b, TextContent)) == "正文一正文二"


def test_mixed_frames_still_reach_the_product_delta_events() -> None:
    """同一个形状走到产品事件那一面：作者的流式界面要真收到字（不只在适配器里活着）。

    这条与 `test_adapter_frames_project_into_product_deltas_that_rebuild_the_answer` 同一接缝，
    差别只在**每帧同时带两个通道** —— 那正是作者看到的「界面不出字、最后蹦出全文」的形状。
    """
    from backend.agent_runtime.event_projection import EventProjector

    plan = stream_plan(delta(content="第一段", reasoning="想一下第一段"),
                       delta(content="第二段", reasoning="想一下第二段"),
                       delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        config = AgentLoopConfig(stream_fn=fn_for(fixture), model=Model(id="fixture-model"))
        sink = RecordingSink()
        run(run_agent_loop([UserMessage(content="混合帧")], AgentContext(messages=[]), config, None, sink))

    projector = EventProjector()
    projected = [event for core_event in sink.events for event in projector.project(core_event)]
    deltas = [str(e.payload.get("text_delta") or "") for e in projected if e.type == "assistant_message_delta"]
    assert deltas == ["第一段", "第二段"], (
        f"混合帧的正文没落到产品 delta 事件里：{deltas}；帧类型={[getattr(e, 'type', '?') for e in sink.events]}")


def test_reasoning_content_becomes_a_thinking_delta_not_body_text() -> None:
    plan = stream_plan(delta(reasoning="先想一下"), delta(content="正文"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert "thinking_delta" in kinds
    assert [b.text for b in final.content if isinstance(b, TextContent)] == ["正文"]


# --- 失败、超时、取消：一律终态，不得抛 ---------------------------------------


def test_the_wire_carries_the_client_identity_headers() -> None:
    """适配器必须自己带上客户端身份三件：Referer / X-Title / User-Agent。

    旧引擎的模型工厂一直在发这三条（0.4.0 的契约用例钉着它），一些 relay 按 UA/X-Title 做
    限流与归因。换 core 之后如果只搬「怎么发请求」不搬「以谁的身份发」，作者看到的症状是
    偶发 403 或被归到陌生客户端，而本地回归一条都不会红。
    """
    plan = stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        call_stream(fn_for(fixture), [UserMessage(content="问")])
    headers = requests_of("chat/completions")[-1]["headers"]
    assert headers["http-referer"] == "https://storyide.local"
    assert headers["x-title"] == "Yanxu Story"
    assert headers["user-agent"] == "Yanxu/0.6.0"


def test_opencode_go_disables_thinking_when_the_saved_effort_is_none() -> None:
    """`reasoning=none` 在 opencode-go 那一格不是「不发字段」，而是显式 `thinking.disabled`。

    该品牌的 DeepSeek/Kimi 默认开思考。不发这一条 = 悄悄把作者的设置改成「开」，
    而且回帧里会多出 reasoning 内容 —— 旧引擎显式发过，映射函数也早就支持 "none"，
    只有适配器在这里把空值短路掉了。
    """
    fn = OpenAICompatStreamFn(
        base_url="https://opencode.ai/zen/go/v1", provider="opencode-go", model_name="deepseek-v4-flash"
    )
    payload = fn.build_payload(
        object(), [SystemMessage(content="x"), UserMessage(content="问")], {"reasoning": None}
    )
    assert payload.get("thinking") == {"type": "disabled"}, payload


def test_command_code_chat_completions_reuses_session_id_and_keeps_brands_separate() -> None:
    plan = stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan, plan, plan, plan]) as fixture:
        first = fn_for(fixture, provider="command-code", session_id="conv-alpha")
        call_stream(first, [UserMessage(content="第一轮")])
        call_stream(first, [UserMessage(content="第二轮")])
        other = fn_for(fixture, provider="command-code", session_id="conv-beta")
        call_stream(other, [UserMessage(content="新对话")])
        neighbour = fn_for(fixture, provider="openai", session_id="conv-alpha")
        call_stream(neighbour, [UserMessage(content="别家")])

    sent = requests_of("chat/completions")
    assert [row["headers"].get("commandcode-session-id") for row in sent] == [
        "conv-alpha", "conv-alpha", "conv-beta", None,
    ]
    assert all("x-opencode-session" not in row["headers"] for row in sent)


def test_agent_wire_headers_include_only_the_declared_command_code_header() -> None:
    from backend.ai import agent_wire_headers

    assert agent_wire_headers("command-code", "agent-session-123") == {
        "CommandCode-Session-Id": "agent-session-123"
    }
    assert agent_wire_headers("openai", "agent-session-123") == {}
    derived = agent_wire_headers("command-code", "")
    assert derived["CommandCode-Session-Id"].startswith("storyide-")


def test_a_brand_without_a_session_contract_gets_no_session_header() -> None:
    """`x-opencode-session` 是 opencode-go 一家的约定，别家不能收到一个没声明过的头。"""
    from backend.ai import agent_wire_headers

    assert agent_wire_headers("opencode-go", "agent-session-123") == {"x-opencode-session": "agent-session-123"}
    assert agent_wire_headers("openai", "agent-session-123") == {}
    # 没有会话身份时退化成项目派生的稳定值，而不是干脆不发（旧引擎同款兜底）
    derived = agent_wire_headers("opencode-go", "")
    assert derived["x-opencode-session"].startswith("storyide-")


def test_http_error_status_becomes_an_error_terminal_without_raising() -> None:
    plan = {"kind": "status", "code": 503, "body": {"error": {"message": "容量不足"}}}
    with WireFixture([plan]) as fixture:
        kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert kinds == ["error"]
    assert final.stop_reason is StopReason.ERROR
    assert "503" in (final.error_message or "") and "容量不足" in (final.error_message or "")


@pytest.mark.parametrize(
    ("status", "body", "expected_code"),
    [
        (429, {"error": {"message": "slow down"}}, "provider_rate_limited"),
        (401, {"error": {"message": "bad key"}}, "provider_auth_failed"),
        (403, {"error": {"message": "forbidden"}}, "provider_auth_failed"),
        (404, {"error": {"message": "no such model"}}, "provider_model_or_endpoint_not_found"),
        (400, {"error": {"message": "bad request"}}, "provider_bad_request"),
        (400, {"error": {"type": "invalid_request_error", "code": "context_length_exceeded", "message": "too large"}}, "provider_context_overflow"),
        (400, {"error": {"message": "maximum context length exceeded"}}, "provider_bad_request"),
        (413, {"error": {"code": "context_length_exceeded", "message": "too large"}}, "provider_failed"),
        (402, {"error": {"message": "insufficient credits"}}, "provider_credits_exhausted"),
        (429, {"error": {"message": "CreditError: insufficient balance"}}, "provider_credits_exhausted"),
        (503, {"error": {"message": "容量不足"}}, "provider_failed"),
    ],
)
def test_each_provider_failure_kind_keeps_its_own_machine_readable_code(
    status: int, body: dict, expected_code: str
) -> None:
    """状态码这一格是 0.4.0 定下的公开面，不移除旧引擎时也得留在 core 这条路上。

    界面按代码决定给作者哪句话、哪颗按钮（稍后重试 / 换 Key / 补额度）。全部落到
    「provider returned HTTP 429」这句散文等于把所有失败说成同一种，而这是**不会变红**
    的退化：没有任何一条既有用例读 core 这条路。
    """
    with WireFixture([{"kind": "status", "code": status, "body": body}]) as fixture:
        _kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    message = final.error_message or ""
    assert message.split(":", 1)[0].strip() == expected_code, message
    assert message != expected_code, "只有代码没有正文：作者读不到可执行的解释"


@pytest.mark.parametrize(
    ("endpoint_kind", "payload"),
    [
        (
            "openai-chat-completions",
            {"error": {"type": "invalid_request_error", "code": "context_length_exceeded", "message": "too large"}},
        ),
        (
            "openai-responses",
            {"type": "response.failed", "response": {"error": {"type": "invalid_request_error", "code": "context_length_exceeded", "message": "too large"}}},
        ),
        (
            "anthropic-messages",
            {"type": "error", "error": {"type": "context_length_exceeded", "message": "too large"}},
        ),
    ],
)
def test_stream_protocols_preserve_only_structured_context_overflow_codes(endpoint_kind, payload):
    data = "data: " + json.dumps(payload) + "\n\n"
    with WireFixture([stream_plan(frame(data))]) as fixture:
        fn = fn_for(fixture, endpoint_kind=endpoint_kind)
        _kinds, final = call_stream(fn, [UserMessage(content="问")])

    assert (final.error_message or "").startswith("provider_context_overflow:")


def test_garbage_in_the_stream_is_reported_as_error_not_silently_dropped() -> None:
    plan = stream_plan(frame("data: {not json at all\n\n"))
    with WireFixture([plan]) as fixture:
        kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert kinds[-1] == "error" and final.stop_reason is StopReason.ERROR
    assert "json" in (final.error_message or "").lower()


def test_connection_closed_mid_stream_without_a_done_is_an_error_terminal() -> None:
    """半帧然后掐线：不能当成「说完了」。"""
    plan = stream_plan(delta(content="说了半"), {"kill_after": 1, "partial": 'data: {"id":"trunc'})
    with WireFixture([plan]) as fixture:
        kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert kinds[-1] == "error" and final.stop_reason is StopReason.ERROR
    assert "EOF" in (final.error_message or "") or "中断" in (final.error_message or "")


def test_stream_without_done_closes_as_an_error_terminal() -> None:
    plan = stream_plan(delta(content="正文"), delta(finish_reason="stop"), close_without_done=True)
    with WireFixture([plan]) as fixture:
        _kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert final.stop_reason is StopReason.ERROR


def test_a_server_that_hangs_hits_the_timeout_and_reports_error() -> None:
    with WireFixture([{"kind": "hang", "seconds": 3.0}]) as fixture:
        kinds, final = call_stream(fn_for(fixture, timeout_seconds=1.0), [UserMessage(content="问")])
    assert kinds[-1] == "error" and final.stop_reason is StopReason.ERROR
    assert "timed out" in (final.error_message or "").lower()


def test_cancellation_before_the_first_frame_yields_aborted() -> None:
    token = CancellationToken("run-x")
    token.cancel("作者停止")
    plan = stream_plan(delta(content="不该被读到"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")], options={"signal": token})
    assert kinds[-1] in ("error", "done")
    assert final.stop_reason is StopReason.ABORTED


@pytest.mark.parametrize("when", ["before_start", "during_key_lookup"])
def test_cancelled_dispatch_never_sends_project_text(when) -> None:
    token = CancellationToken("cancel-dispatch")
    lookups = []
    if when == "before_start":
        token.cancel("作者停止")

    async def resolve_key(provider):
        lookups.append(provider)
        token.cancel("作者停止")
        return SENTINEL_KEY

    with WireFixture([stream_plan(delta(content="未发送"), done_frame())]) as fixture:
        fn = fn_for(fixture, api_key="", get_api_key=resolve_key)

        async def scenario():
            stream = await fn(Model(id="fixture-model"), transcript(user("项目隐私")), {"signal": token})
            events = [event["type"] async for event in stream]
            if stream._thread:
                stream._thread.join(timeout=2)
            return events, await stream.result()

        kinds, final = run(asyncio.wait_for(scenario(), timeout=3))
    assert requests_of() == []
    assert len(lookups) == int(when == "during_key_lookup")
    assert kinds == ["error"] and final.stop_reason is StopReason.ABORTED


@pytest.mark.parametrize("failure", ["invalid_port", "invalid_header", "deep_json", "deep_arguments"])
def test_provider_reader_validation_failure_delivers_an_error_terminal(failure) -> None:
    nested = "[" * 20_000 + "]" * 20_000
    malformed = "data: " + nested + "\n\n"
    if failure == "deep_arguments":
        malformed = delta(tool_calls=[{"index": 0, "id": "c1", "function": {"name": "stage", "arguments": nested}}])
    with WireFixture([stream_plan(malformed, done_frame())]) as fixture:
        options = {}
        if failure == "invalid_port":
            options["base_url"] = "http://127.0.0.1:invalid/v1"
        elif failure == "invalid_header":
            options["api_key"] = "privateHeaderValue\ninvalid"
        fn = fn_for(fixture, **options)

        async def scenario():
            stream = await fn(Model(id="fixture-model"), transcript(user("问")))
            events = [event["type"] async for event in stream]
            return events, await stream.result()

        kinds, final = run(asyncio.wait_for(scenario(), timeout=2))
    assert kinds[-1] == "error" and final.stop_reason is StopReason.ERROR
    assert (final.error_message or "").startswith("provider_failed:")
    assert "privateHeaderValue" not in final.error_message


@pytest.mark.parametrize("shape", ["single_line", "multiline", "separate_events"])
def test_provider_limits_each_sse_event_in_wire_bytes(monkeypatch, shape) -> None:
    from backend.agent_runtime import provider

    monkeypatch.setattr(provider, "MAX_SSE_EVENT_BYTES", 512)
    short = delta(content="上一段")
    large = delta(content="界" * 120)
    if shape == "multiline":
        large = large.replace('"choices":', '\ndata: "choices":')
        assert all(len(line) < 512 for line in large.encode().splitlines())
    if shape == "separate_events":
        large = short * 5
    with WireFixture([stream_plan(short, large, delta(finish_reason="stop"), done_frame())]) as fixture:
        kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    if shape == "separate_events":
        assert kinds[-1] == "done" and final.stop_reason is StopReason.STOP
        assert final.content[0].text == "上一段" * 6
    else:
        assert kinds[-1] == "error" and final.stop_reason is StopReason.ERROR
        assert final.content[0].text == "上一段"
        assert "provider_failed" in final.error_message and "SSE" in final.error_message


def test_cancellation_mid_stream_stops_within_one_frame() -> None:
    """计划 §4.4「等待有界清理」：取消到真正停手之间最多再读一帧。"""
    token = CancellationToken("run-y")
    slow = stream_plan(
        {"sleep_before": 0.05}, delta(content="第一段"),
        {"sleep_before": 0.35}, delta(content="第二段"),
        {"sleep_before": 0.35}, delta(content="第三段"),
        delta(finish_reason="stop"), done_frame(),
    )
    with WireFixture([slow]) as fixture:
        async def scenario():
            stream = await fixture_plan_reader(fixture)(token)
            seen = 0
            async for _event in stream:
                seen += 1
                if seen == 2:
                    token.cancel("作者停止")
            # 读线程句柄是私有细节，但「有界清理」必须有个可等的对象；
            # P07/P08 的宿主也要同一个东西，所以这里直接用它而不是再造一层 API。
            return seen, await stream.result(), stream._thread

        frames_seen, final, reader = run(asyncio.wait_for(scenario(), timeout=20))
        reader.join(timeout=3.0)
        written = fixture.frames_written()

    assert final.stop_reason is StopReason.ABORTED
    assert frames_seen <= 4, f"取消后还在继续收：{frames_seen} 帧"
    assert not reader.is_alive(), "读线程没在有限时间内收手，等于取消没到 provider 边界"
    # 「消费者先返回」不算清理完成：只有服务端实际写出的帧数能证明读侧真的停了。
    # P11（两处停止检查一起摘）就是在这里被抓到的：它会一路把 5 帧全写完。
    assert written <= 4, f"取消后服务端还在写：{written} 帧"


def fixture_plan_reader(fixture):
    """把 adapter 包成一个「先拿到 stream，再逐帧消费」的闭包，好让用例能在中途取消。"""

    stream_fn = fn_for(fixture)

    async def open_stream(token):
        return await stream_fn(Model(id="fixture-model"), AgentContext(messages=[UserMessage(content="问")]), {"signal": token})

    return open_stream


def test_the_reader_thread_has_no_unhandled_exception_after_the_loop_closes() -> None:
    """取消 + 循环关闭之后，读线程还在收尾。它抛出来的是「线程异常」，宿主看不见。

    工作线程里的未捕获异常在生产上只会静悄悄消失（P08 的关停路径正需要这段时间），
    所以这条是把「静悄悄」变成断言：`threading.excepthook` 必须一次都没被调用。
    """
    import threading

    slow = stream_plan(
        {"sleep_before": 0.05}, delta(content="第一段"),
        {"sleep_before": 0.30}, delta(content="第二段"),
        {"sleep_before": 0.30}, delta(content="第三段"),
        delta(finish_reason="stop"), done_frame(),
    )
    captured: list[BaseException] = []
    previous = threading.excepthook
    threading.excepthook = lambda args: captured.append(args.exc_value)
    try:
        token = CancellationToken("run-closed-loop")
        with WireFixture([slow]) as fixture:
            async def scenario():
                stream = await fixture_plan_reader(fixture)(token)
                seen = 0
                async for _event in stream:
                    seen += 1
                    if seen == 2:
                        token.cancel("作者停止")
                return stream

            reader_stream = run(asyncio.wait_for(scenario(), timeout=20))
            reader_stream._thread.join(timeout=3.0)
    finally:
        threading.excepthook = previous

    assert [type(e).__name__ for e in captured] == [], f"读线程带着异常退出：{captured}"


def test_malformed_choice_shapes_do_not_crash_the_parser() -> None:
    plan = stream_plan(
        frame('data: {"choices": []}\n\n'),
        frame('data: {"choices": [{"index":0}]}\n\n'),
        frame('data: {"choices": [{"index":0,"delta":{"content":null}}]}\n\n'),
        delta(finish_reason="stop"), done_frame(),
    )
    with WireFixture([plan]) as fixture:
        _kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert final.stop_reason is StopReason.STOP
    assert final.content == [] or final.content[0].text == ""


def test_unparseable_tool_call_arguments_fail_instead_of_reaching_the_executor() -> None:
    """参数拼不回 JSON 就不是一次可用的调用；当成功调用发出去会让宿主按 operation 猜事实。"""
    plan = stream_plan(
        delta(tool_calls=[{"index": 0, "id": "c1", "type": "function",
                           "function": {"name": "stage", "arguments": "{\"path\": \"第三"}}]),
        delta(finish_reason="tool_calls"), done_frame(),
    )
    with WireFixture([plan]) as fixture:
        kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert kinds[-1] == "error" and final.stop_reason is StopReason.ERROR
    assert "do not parse as JSON" in (final.error_message or "")
    assert "indexes [0]" in (final.error_message or "")
    assert "{sorted(broken)}" not in (final.error_message or "")


def test_unparseable_provider_frame_includes_json_error_detail() -> None:
    plan = stream_plan(frame("data: {not json}\n\n"))
    with WireFixture([plan]) as fixture:
        kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert kinds[-1] == "error" and final.stop_reason is StopReason.ERROR
    assert "Expecting property name enclosed in double quotes" in (final.error_message or "")
    assert "{exc}" not in (final.error_message or "")


def test_command_code_selected_reasoning_effort_reaches_the_chat_completions_wire() -> None:
    """CommandCode documents reasoning-effort selection; preserve the selected wire value."""
    plan = stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())
    with WireFixture([plan]) as fixture:
        call_stream(fn_for(fixture, provider="command-code"), [UserMessage(content="问")], options={"reasoning": "high"})
        body = requests_of("chat/completions")[-1]["body"]
    assert body["reasoning_effort"] == "high"
    assert "thinking" not in body


def test_timeout_is_clamped_into_a_bounded_range() -> None:
    """计划 §4.4 的「有界清理」在这里的下限：0 秒/负数不能变成一个永不超时的连接。"""
    with WireFixture([]) as fixture:
        assert OpenAICompatStreamFn(base_url=fixture.base_url).timeout_seconds == 120.0
        assert OpenAICompatStreamFn(base_url=fixture.base_url, timeout_seconds=0.0).timeout_seconds == 1.0
        assert OpenAICompatStreamFn(base_url=fixture.base_url, timeout_seconds=180.0).timeout_seconds == 180.0
        assert OpenAICompatStreamFn(base_url=fixture.base_url, timeout_seconds=9999).timeout_seconds == 300.0
        with pytest.raises(ValueError):
            OpenAICompatStreamFn(base_url="", timeout_seconds=5)


def test_a_custom_role_reaching_the_wire_is_refused_not_dropped() -> None:
    """自定义消息必须在 `convertToLlm` 前被翻译掉；到 wire 还看不见就是实现缺陷。"""
    class FindingMessage:
        role = "finding"

        def __init__(self) -> None:
            self.content = "伏笔"

    with WireFixture([stream_plan(delta(content="好"), delta(finish_reason="stop"), done_frame())]) as fixture:
        with pytest.raises(ValueError, match="role"):
            call_stream(fn_for(fixture), [FindingMessage()])


# --- 单一职责与真集成 ---------------------------------------------------------


def test_one_call_sends_exactly_one_model_request_even_with_tool_calls() -> None:
    """计划 §80：StreamFn 只做一次请求及流解析，不私藏第二个工具循环。"""
    plan = stream_plan(
        delta(tool_calls=[{"index": 0, "id": "c1", "type": "function", "function": {"name": "stage", "arguments": "{}"}}]),
        delta(finish_reason="tool_calls"), done_frame(),
    )
    with WireFixture([plan]) as fixture:
        call_stream(fn_for(fixture), [UserMessage(content="问")])
    assert len(requests_of("chat/completions")) == 1


def test_the_core_loop_drives_a_two_turn_tool_round_trip_over_the_real_wire() -> None:
    """§8 第 2 条的 wire 版：core + 真 HTTP adapter 跑完「工具 → 结果 → 回答」。"""
    first = stream_plan(
        delta(tool_calls=[{"index": 0, "id": "c1", "type": "function",
                           "function": {"name": "stage_chapter", "arguments": '{"path":"第三章.md"}'}}]),
        delta(finish_reason="tool_calls"), done_frame(),
    )
    second = stream_plan(delta(content="已暂存第三章"), delta(finish_reason="stop"), done_frame())
    tools = [make_tool("stage_chapter", ok_result)]
    with WireFixture([first, second]) as fixture:
        stream_fn = fn_for(fixture)
        context = AgentContext(
            messages=[SystemMessage(content="基线", tools_added=[to_tool_declaration(t) for t in tools])],
            tools=tools,
        )
        config = AgentLoopConfig(stream_fn=stream_fn, model=Model(id="fixture-model"), tools=tools)
        new_messages = run(run_agent_loop([UserMessage(content="收紧第三章")], context, config, None, RecordingSink()))

    assert len(requests_of("chat/completions")) == 2
    results = [m for m in new_messages if isinstance(m, ToolResultMessage)]
    assert [m.tool_call_id for m in results] == ["c1"] and results[0].is_error is False
    assert new_messages[-1].content[0].text == "已暂存第三章"
    second_request = requests_of("chat/completions")[-1]["body"]["messages"]
    assert second_request[0]["role"] == "system"
    assert [m["role"] for m in second_request][-2:] == ["tool", "user"] or second_request[-1]["role"] == "tool"


def test_the_adapter_never_imports_pydantic_ai_or_vendor_http_clients() -> None:
    """P06 的 adapter 必须是 stdlib-only：P10 的移除计划不能被这里反向绑住。"""
    probe = (
        "import sys, json;"
        "import backend.agent_runtime.provider as p;"
        "print(json.dumps([m for m in sys.modules if m.split('.')[0] in "
        "{'pydantic_ai','httpx','httpx2','openai','requests','aiohttp','anyio'}]))"
    )
    out = run_python_child(["-c", probe], cwd=Path(__file__).resolve().parents[2])
    assert out.returncode == 0, out.stderr[-400:]
    assert json.loads(out.stdout.strip().splitlines()[-1]) == []


# --- 能力矩阵 ----------------------------------------------------------------


def test_every_configured_provider_has_a_matrix_row() -> None:
    """逐项矩阵：`ai.py` 里每个能配的真实品牌都要有一行，且都在同一条协议上。"""
    from backend.ai import PROVIDER_DEFAULTS

    real = [name for name, spec in PROVIDER_DEFAULTS.items() if spec.get("base_url")]
    assert real, "配置里应该有真实端点"
    for name in real:
        row = capability_for(name)
        assert row.protocol == "openai-chat-completions", f"{name} 落在别的协议上，计划 §1.1 的判定要重开"
        assert row.supports_streaming is True
        assert row.supports_tools is True
        assert row.reasoning_source in {"wire_field", "provider_specific", "none"}, name
        assert row.endpoint_is_configurable is True
    assert len({r.provider for r in CAPABILITY_MATRIX}) == len(CAPABILITY_MATRIX), "矩阵里有重复行"


def test_capability_row_routes_command_code_efforts_through_the_wire_field() -> None:
    """CommandCode uses the OpenAI-compatible reasoning_effort field for selectable levels."""
    row = capability_for("command-code")
    assert row.reasoning_source == "wire_field"
    assert capability_for("unknown-brand").protocol == "openai-chat-completions"


# --- provider 错误正文里的凭据：不许变成失败信息的一部分 --------------------------

PROVIDER_ECHOED_SECRET = "sk-SYNTHETIC-leak-me-9f3a"


@pytest.mark.parametrize("source", ["http", "openai-chat-completions", "openai-responses", "anthropic-messages"])
def test_error_preview_masks_the_exact_request_key_before_clipping(source) -> None:
    key = "customGatewayCredential98765"
    error = {"message": f"rejected {key} for project 42"}
    if source == "http":
        plan = {"kind": "status", "code": 401, "body": {"error": error}}
    else:
        payload = {"type": "error", "error": error}
        if source == "openai-responses":
            payload = {"type": "response.failed", "response": {"error": error}}
        plan = stream_plan(frame("data: " + json.dumps(payload) + "\n\n"))

    with WireFixture([plan]) as fixture:
        fn = fn_for(fixture, endpoint_kind=None if source == "http" else source)
        _kinds, final = call_stream(fn, [user("问")], options={"api_key": key})
    assert requests_of()[0]["headers"]["authorization"] == f"Bearer {key}"
    assert final.stop_reason is StopReason.ERROR
    message = final.error_message or ""
    assert key not in message
    assert "rejected" in message and "[redacted" in message
    assert message.startswith("provider_auth_failed:" if source == "http" else "provider_failed:")


def test_bounded_http_error_body_does_not_expose_a_clipped_credential_prefix() -> None:
    prefix = "opaquePrivateGatewayCredential"
    key = prefix + "k" * 2048
    plan = {"kind": "status", "code": 401, "message": f"rejected {key}"}
    with WireFixture([plan]) as fixture:
        _kinds, final = call_stream(fn_for(fixture, api_key=key), [user("问")])
    message = final.error_message or ""
    assert message.startswith("provider_auth_failed:")
    assert prefix not in message


def test_a_provider_error_body_cannot_carry_a_credential_into_the_failure_text() -> None:
    """有些网关会把凭据回显进错误正文（`Invalid API key: sk-…`），而这段正文**会被宿主写进
    durable 事件、时间线、浏览器**。既有那条哨兵用例只证「我们自己那张 key 没被我们抄进正文」，
    证不到「provider 抄回来的东西」—— 评审 astra 用本地桩实测出的是后者。

    同时不许把诊断价值一起扔了：机器可读代码、HTTP 状态、我们自己的解释句都要在，
    还要留一个可比对的摘要，让人能对上服务端日志里的那一条。
    """
    plan = {"kind": "status", "code": 401,
            "body": {"error": {"message": f"Invalid API key: {PROVIDER_ECHOED_SECRET} for project 42"}}}
    with WireFixture([plan]) as fixture:
        _kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
    message = final.error_message or ""
    assert PROVIDER_ECHOED_SECRET not in message, message
    assert "sk-" not in message, f"凭据形状的串还在往外走：{message}"
    assert message.split(":", 1)[0].strip() == "provider_auth_failed", message
    assert "401" in message and "API key" in message, "光剩代码不带解释，作者不知道怎么修"
    assert "[redacted" in message, message
    assert "body-digest" in message, "没有可比对的摘要，报错与日志对不上号"


def test_a_url_with_inline_credentials_does_not_leak_through_the_exception_text() -> None:
    """连不上时 `OSError` 的字符串里可能带 `https://user:***@host`；那条也要过红。"""
    import backend.agent_runtime.provider as provider

    safe = provider._safe('provider stream interrupted: OSError: cannot connect to '
                          'https://author:sk-live-ABCDEFGH1234567890@gw.internal/req')
    assert "sk-live-ABCDEFGH1234567890" not in safe, safe
    assert "author" not in safe.split("interrupted")[-1] or "****" in safe or "[redacted" in safe, safe


def test_the_machine_readable_codes_still_win_over_redaction() -> None:
    """脱敏不许顺手把 `classify_http_failure` 用来分类的那些串吃掉 —— 代码是公开面。

    做法上是「先按原文分类、再对要外发的文本做红」，这条用例钉住这个顺序不被写反。
    """
    for status, body, expected in (
        (429, {"error": {"message": "CreditError: insufficient balance, key sk-TOPUP-9f3a1b2c"}},
         "provider_credits_exhausted"),
        (401, {"error": {"message": "Invalid API key: sk-SYNTHETIC-leak-me-9f3a"}}, "provider_auth_failed"),
    ):
        with WireFixture([{"kind": "status", "code": status, "body": body}]) as fixture:
            _kinds, final = call_stream(fn_for(fixture), [UserMessage(content="问")])
        message = final.error_message or ""
        assert message.split(":", 1)[0].strip() == expected, message
        assert "sk-" not in message, message


def test_an_unknown_capability_brand_gets_no_reasoning_field_even_when_an_effort_is_requested() -> None:
    """能力未知（`reasoning_source == "none"`）的品牌：即使这次请求带了 effort，也不许往线上写 reasoning 字段。

    为什么单独一条：`capability_for("unknown-brand").reasoning_source` 的取值早有断言，但**真正的 payload**
    没人看过 —— 于是「把 `elif wire_field` 写成 `else`」这种改动（会让未知品牌也收到 `reasoning_effort`）
    在既有用例里完全看不见（P9 那一格）。
    """

    fn = OpenAICompatStreamFn(
        base_url="https://api.example.invalid/v1", provider="unknown-brand", model_name="m-1"
    )
    payload = fn.build_payload(
        object(), [SystemMessage(content="x"), UserMessage(content="问")], {"reasoning": "medium"}
    )
    assert "reasoning_effort" not in payload, sorted(payload)
    assert "thinking" not in payload, sorted(payload)
    # 对照：同一份 effort 在有 wire_field 能力行的品牌上**必须**写出去（否则上面那条会因为「永远不写」而假绿）。
    wire = OpenAICompatStreamFn(
        base_url="https://api.example.invalid/v1", provider="command-code", model_name="m-1"
    ).build_payload(object(), [SystemMessage(content="x"), UserMessage(content="问")], {"reasoning": "medium"})
    assert wire.get("reasoning_effort") == "medium", wire
