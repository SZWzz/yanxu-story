"""0.6.0 P09 第 3 片 3b 第 1 步：Python core 驱动一次回合，产出与旧 harness 同形的宿主面。

这一步**不碰服务**：先让 `CoreHarness` 自己满足三条硬要求，再谈接线。

* **产品事件词汇一字不改**。浏览器、时间线、SSE 与 `append_event` 吃的是
  `agent_harness.HarnessEvent` 那一套类型；`EventProjector` 已经证明了 core→这套词汇的
  映射（P08#3），本文件钉的是**投影之外**的两条：`execution_plan` 与
  `assistant_message_completed` —— 少发一条，时间线就少一段而没人报错。
* **宿主事实必须原样带出**：挂起批次是中立 dict（服务层落 durable interaction 吃的形状），
  transcript 是 core 消息（可 `message_to_json` 往返），终态用 `HOST_TERMINAL_STATUSES` 五个值。
  这里不许出现任何 PydanticAI 类型 —— 出现了 P10 就拔不掉。
* **失败/取消不许被写成成功**。旧 harness 在这两格上有既有的产品语义（不产生
  `assistant_message_completed`、不返回文本、失败不报 usage），换引擎不能悄悄放宽。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from backend.agent_core.messages import (
    content_text,
    create_initial_system_message,
    get_current_tools,
    to_tool_declaration,
)
from backend.agent_core.types import (
    AgentContext,
    AssistantMessage,
    StopReason,
    SystemMessage,
    TextContent,
    ThinkingContent,
    ToolCall,
    ToolResultMessage,
    Usage,
    UserMessage,
    Model,
    message_from_json,
    message_to_json,
)
from backend.agent_harness import HarnessEvent, instructions_for
from backend.agent_runtime.extensions import base_only, core_tools_for
from backend.agent_runtime import runner as runner_module
from backend.agent_core.agent_loop import AgentLoopConfig, run_agent_loop
from backend.agent_runtime.request_budget import BudgetRejectedStream, RequestBudgetExceeded
from backend.agent_runtime.runner import CoreHarness
from backend.agent_runtime.tool_semantic_router import SemanticRouteOutcome
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tools import (
    AgentPlanPhaseViolation,
    AgentToolContext,
    AgentToolRegistry,
    ToolDefinition,
    ToolLoopGuard,
    _tool_args_hash,
    build_story_tool_registry,
)
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_core"))
from loop_helpers import ScriptedStream, make_tool, ok_result, stepping  # noqa: E402


def run(coro: Any) -> Any:
    async def guard() -> Any:
        return await asyncio.wait_for(coro, timeout=5)

    return asyncio.run(guard())


class _Sink:
    """宿主面只收 `HarnessEvent`：收到 core 原生事件就该在这里炸，而不是让服务层去认。"""

    def __init__(self) -> None:
        self.events: list[HarnessEvent] = []

    async def __call__(self, event: HarnessEvent) -> None:
        assert isinstance(event, HarnessEvent), f"宿主面只认 HarnessEvent，收到 {type(event).__name__}"
        self.events.append(event)

    def types(self) -> list[str]:
        return [event.type for event in self.events]

    def of(self, name: str) -> list[HarnessEvent]:
        return [event for event in self.events if event.type == name]


def _text(text: str) -> TextContent:
    return TextContent(text=text)


def _call(call_id: str, name: str, arguments: dict) -> ToolCall:
    return ToolCall(id=call_id, name=name, arguments=arguments)


def _said(*blocks: Any, stop: StopReason = StopReason.STOP, usage: Usage | None = None, error: str | None = None) -> AssistantMessage:
    return AssistantMessage(
        content=list(blocks), stop_reason=stop, usage=usage if usage is not None else Usage(), error_message=error
    )


class _ProviderFrameStream:
    def __init__(self, final: AssistantMessage, frames: list[dict] | None = None) -> None:
        self.final = final
        self.frames = list(frames or [])

    def __aiter__(self):
        async def iterate():
            for frame in self.frames:
                await asyncio.sleep(0)
                yield frame

        return iterate()

    async def result(self) -> AssistantMessage:
        return self.final


class _SequencedProvider:
    def __init__(self, *responses: _ProviderFrameStream) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[Any, list[Any], dict[str, Any]]] = []

    async def __call__(self, model: Any, context: Any, options: Any = None) -> _ProviderFrameStream:
        await asyncio.sleep(0)
        self.calls.append((model, list(context.messages), dict(options or {})))
        if not self.responses:
            raise AssertionError("provider was called more times than the scripted responses")
        return self.responses.pop(0)


def _setup(tmp_path: Path):
    (tmp_path / "a.md").write_text("海边的信号塔", encoding="utf-8")
    body = "# 第一章\n\n[[林默]]看见了[[顾遥]]。\n"
    (tmp_path / "chapter.md").write_text(body, encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_entity(kind="character", name="林默")
    chapter = store.create_chapter(
        note_path="chapter.md",
        title="第一章",
        status="drafting",
        content_hash=hashlib.sha256(body.encode("utf-8")).hexdigest(),
        content_length=len(body),
    )
    journal = AgentStore(store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="p09-3b", prompt="写")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        context_snapshot={"chapter_id": chapter["id"], "scope": "author"},
        authorization_mode="ask",
        operation_journal=journal,
    )
    return store, journal, chapter, context


def _harness(context: AgentToolContext, stream: Any) -> CoreHarness:
    return CoreHarness(build_story_tool_registry(), stream_fn=stream)


def _approve(registry, context, name: str, raw_args: dict, tool_call_id: str):
    """作者点「批准」时宿主绑的东西：preview + args 指纹 + 同一个 operation_id。"""
    preview = registry.preview_call(name, context, raw_args, operation_id=f"op-{tool_call_id}")
    return replace(
        context,
        approved_interactions={
            tool_call_id: {"status": "resolved", "args_hash": _tool_args_hash(raw_args), "preview": preview}
        },
    )


CALL_ID = "call-1"


# --- 事件词汇与终态 ------------------------------------------------------------


def _frames_for(*chunks: str) -> list[dict]:
    """core 的流协议：每帧都带 `partial`，并以 `done` 收尾。

    少一个 `partial` 就没有 `message_update`（`_stream_assistant_response` 只在拿到
    partial 时才发增量），delta 通路会「测试全绿而浏览器一个字都不动」。
    """
    frames: list[dict] = [{"type": "start", "partial": AssistantMessage(content=[], stop_reason=StopReason.PENDING)}]
    accumulated: list[Any] = []
    for chunk in chunks:
        accumulated = [*accumulated, _text(chunk)]
        frames.append(
            {
                "type": "text_delta",
                "text_delta": chunk,
                "partial": AssistantMessage(content=list(accumulated), stop_reason=StopReason.PENDING),
            }
        )
    frames.append({"type": "done"})
    return frames


def test_a_plain_answer_projects_the_legacy_event_vocabulary(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = ScriptedStream(
        _said(_text("信号塔亮着。")),
        frames=_frames_for("信号塔", "亮着。"),
    )
    sink = _Sink()

    outcome = run(_harness(context, stream).run(prompt="塔亮着吗？", context=context, on_event=sink))

    assert outcome.status == "completed"
    assert outcome.output == "信号塔亮着。"
    # 这两条是投影器不管、必须由 runner 自己发的：少了就是时间线上悄悄少一段。
    assert sink.types()[0] == "execution_plan", sink.types()
    assert sink.types().count("assistant_message_delta") == 2, sink.types()
    assert [event.payload["text"] for event in sink.of("assistant_message_completed")] == ["信号塔亮着。"]
    assert sink.of("run_usage")
    assert "run_failed" not in sink.types() and "run_canceled" not in sink.types()


def test_max_turns_one_allows_a_completed_core_harness_answer(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("信号塔亮着。")))
    sink = _Sink()

    outcome = run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, max_turns=1).run(
            prompt="塔亮着吗？", context=context, on_event=sink
        )
    )

    assert len(stream.calls) == 1
    assert outcome.status == "completed"
    assert outcome.output == "信号塔亮着。"
    assert content_text(outcome.messages[-1].content) == outcome.output
    assert outcome.usage["requests"] == 1
    assert sink.of("run_usage")[0].payload["requests"] == 1
    assert [event.payload["text"] for event in sink.of("assistant_message_completed")] == ["信号塔亮着。"]


def test_max_turns_one_reports_an_incomplete_tool_turn_as_limited(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_call("bounded-tool", "not_registered", {}), stop=StopReason.TOOL_USE))
    sink = _Sink()

    outcome = run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, max_turns=1).run(
            prompt="继续处理", context=context, on_event=sink
        )
    )

    assert len(stream.calls) == 1
    assert outcome.status == "failed"
    assert outcome.detail["code"] == "usage_limit_exceeded"
    assert not sink.of("assistant_message_completed")


def test_pending_question_suspension_precedes_a_reached_turn_limit(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(
            _call("bounded-question", "ask_user_question", {"question": "选哪种？", "options": ["甲", "乙"]}),
            stop=StopReason.TOOL_USE,
        )
    )
    sink = _Sink()

    outcome = run(
        CoreHarness(
            build_story_tool_registry(),
            stream_fn=stream,
            enabled_extensions=base_only(),
            max_turns=1,
        ).run(prompt="帮我决定", context=context, on_event=sink)
    )

    assert len(stream.calls) == 1
    assert outcome.status == "suspended"
    assert outcome.pending and outcome.pending["kind"] == "question"
    assert not sink.of("assistant_message_completed")


def test_invalid_max_turns_returns_failure_before_host_events_or_dispatch(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("不应发送")))
    sink = _Sink()

    outcome = run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, max_turns=True).run(
            prompt="塔亮着吗？", context=context, on_event=sink
        )
    )

    assert outcome.status == "failed"
    assert outcome.detail["code"] == "invalid_max_turns"
    assert sink.events == []
    assert stream.calls == []


def test_invalid_max_turns_fails_before_resume_reads_or_emits(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("不应发送")))
    sink = _Sink()

    outcome = run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, max_turns=0).resume(
            context=context,
            on_event=sink,
            turn_id=context.turn_id,
        )
    )

    assert outcome.status == "failed"
    assert outcome.detail["code"] == "invalid_max_turns"
    assert sink.events == []
    assert stream.calls == []


@pytest.mark.parametrize(
    ("max_turns", "expected_calls", "expected_status"),
    [(1, 1, "failed"), (2, 2, "completed")],
)
def test_output_continuation_uses_the_same_turn_budget(
    tmp_path, max_turns, expected_calls, expected_status
):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(_text("前半段"), stop=StopReason.LENGTH),
        _said(_text("后半段")),
    )
    sink = _Sink()

    outcome = run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, max_turns=max_turns).run(
            prompt="续写", context=context, on_event=sink
        )
    )

    assert len(stream.calls) == expected_calls
    assert outcome.status == expected_status
    if max_turns == 1:
        assert outcome.detail["code"] == "output_incomplete"
        assert not sink.of("assistant_message_completed")
    else:
        assert outcome.output == "前半段后半段"
        assert [event.payload["text"] for event in sink.of("assistant_message_completed")] == ["前半段后半段"]


@pytest.mark.parametrize(
    ("message", "expected_status", "expected_code"),
    [
        (_said(stop=StopReason.ABORTED), "canceled", "canceled"),
        (_said(stop=StopReason.ERROR, error="provider_failure: offline"), "failed", "provider_failure"),
    ],
)
def test_cancellation_and_provider_failure_precede_max_turns(
    tmp_path, message, expected_status, expected_code
):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(message)
    sink = _Sink()

    outcome = run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, max_turns=1).run(
            prompt="继续", context=context, on_event=sink
        )
    )

    assert len(stream.calls) == 1
    assert outcome.status == expected_status
    assert outcome.detail["code"] == expected_code


def test_over_budget_dispatch_projects_complete_tool_history_without_changing_archive(tmp_path):
    _store, _journal, _chapter, tool_context = _setup(tmp_path)
    call = _said(_call("call-large", "read_chapter", {"chapter_id": "chapter-1"}), stop=StopReason.TOOL_USE)
    large_result = ToolResultMessage(
        tool_call_id="call-large",
        tool_name="read_chapter",
        content=[_text("原始章节资料。" * 5_000)],
    )

    class BudgetedStream:
        def __init__(self):
            self.sent = []
            self.inner = stepping(_said(_text("已基于压缩后的上下文继续。")))

        def build_payload(self, model, messages, options):
            return runner_module.build_wire_payload(model, messages, options)

        def __call__(self, model, context, options=None):
            self.sent.append(list(context.messages))
            return self.inner(model, context, options)

    stream = BudgetedStream()
    projection_calls = []

    async def project(messages, active_messages, _model, report, _signal):
        projection_calls.append(report)
        active_user_messages = [
            message for message in active_messages if isinstance(message, UserMessage)
        ]
        retained = [
            message
            for message in messages
            if not isinstance(message, (AssistantMessage, ToolResultMessage, UserMessage))
        ]
        retained.extend(active_user_messages)
        retained.append(UserMessage(content="此前工具结果摘要：章节已完整读取。"))
        return retained

    history = [UserMessage(content="读取章节"), call, large_result]
    sink = _Sink()
    outcome = run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=stream,
            model=Model(id="fixture", provider="fixture", context_window=4096, max_output_tokens=256),
            context_projector=project,
        ).run(
            prompt="继续",
            context=tool_context,
            on_event=sink,
            message_history=history,
        )
    )

    assert outcome.status == "completed"
    assert len(projection_calls) == 1 and projection_calls[0]["fit"] is False
    assert len(stream.sent) == 1, "请求必须在最终 payload 通过预算门后才发出"
    assert not any(
        isinstance(message, ToolResultMessage) and "原始章节资料" in str(message.content)
        for message in stream.sent[0]
    )
    assert any("此前工具结果摘要" in content_text(message.content) for message in stream.sent[0])
    assert large_result in outcome.messages, "压缩只能替换活动请求视图，原始归档仍须完整"
    assert call in outcome.messages, "原始工具调用 ID 与参数不能被投影改写"
    budget = sink.of("request_budget")[-1].payload
    assert budget["fit"] is True and budget["projection_applied"] is True
    # 圆环（`context_state`）读的就是这几个键：投影前后两个数必须都在，且前 > 后。
    # 这把「投影事实」与「ring 的数据契约」接起来（ring 那一侧的用例见
    # `tests/test_agent_event_recovery.py::test_projected_request_reduces_context_state_at_the_dispatch_boundary`）。
    assert budget["projection_attempted"] is True
    assert isinstance(budget.get("pre_projection_input_tokens"), int)
    assert budget["pre_projection_input_tokens"] > budget["estimated_input_tokens"]


def test_dynamic_capability_expansion_and_steering_share_the_final_budget_gate():
    large_tool_result = "原始工具结果。" * 2_000

    async def read_large(_id, _args, _signal=None, _on_update=None):
        return {"content": [_text(large_tool_result)]}

    read_tool = make_tool("read_large", read_large)
    expanded_tool = make_tool("expanded_capability", ok_result)
    model = Model(id="fixture", provider="fixture", context_window=4096, max_output_tokens=256)
    scripted = stepping(_said(_call("call-large", "read_large", {}), stop=StopReason.TOOL_USE))
    steering_queue = [UserMessage(content="作者临时补充的 steering 内容。" * 1_200)]
    steering_polls = 0

    class GatedStream:
        def __init__(self):
            self.payloads: list[dict[str, Any]] = []
            self.reports: list[dict[str, Any]] = []
            self.rejected_contexts: list[list[Any]] = []
            self.rejected_tools: list[list[Any]] = []
            self.scripted_calls = 0

        def __call__(self, current_model, context, options=None):
            try:
                payload = runner_module.build_wire_payload(current_model, context.messages, options or {})
            except RequestBudgetExceeded as exc:
                self.payloads.append({})
                self.reports.append(exc.report)
                self.rejected_contexts.append(list(context.messages))
                self.rejected_tools.append(get_current_tools(context.messages))
                return BudgetRejectedStream(current_model, exc.report)
            self.payloads.append(payload)
            self.reports.append({"fit": True})
            self.scripted_calls += 1
            return scripted(current_model, context, options)

    async def prepare_next_turn(completed):
        return {
            "context": AgentContext(
                messages=list(completed.context.messages),
                tools=[read_tool, expanded_tool],
            )
        }

    async def get_steering():
        nonlocal steering_polls
        steering_polls += 1
        if steering_polls > 1 and steering_queue:
            return [steering_queue.pop(0)]
        return []

    async def project(messages, _signal=None):
        projected = []
        for message in messages:
            if isinstance(message, ToolResultMessage) and message.tool_name == "read_large":
                projected.append(SystemMessage(content="工具结果摘要：完整章节已读取。"))
            else:
                projected.append(message)
        return projected

    async def ignore_event(_event):
        return None

    stream = GatedStream()
    tools = [read_tool]
    outcome = run(
        run_agent_loop(
            [UserMessage(content="读取章节")],
            AgentContext(messages=[], tools=tools),
            AgentLoopConfig(
                stream_fn=stream,
                model=model,
                tools=tools,
                prepare_next_turn=prepare_next_turn,
                get_steering_messages=get_steering,
                transform_context=project,
            ),
            None,
            ignore_event,
        )
    )

    assert len(stream.payloads) == 2
    assert stream.reports[0]["fit"] is True
    assert stream.reports[1]["fit"] is False
    assert stream.scripted_calls == 1, "超预算的第二次请求不得到达注入的 Provider stream"
    second_context = stream.rejected_contexts[0]
    assert "expanded_capability" in {tool.name for tool in stream.rejected_tools[0]}, (
        "动态扩展的 tool schema 必须进入最终 payload 计量"
    )
    assert any(
        isinstance(message, UserMessage) and "作者临时补充的 steering 内容" in str(message.content)
        for message in second_context
    ), "新 steering 必须进入最终 payload 计量"
    assert not any(
        isinstance(message, ToolResultMessage) and large_tool_result in str(message.content)
        for message in second_context
    ), "摘要投影不能把大工具原文带入超预算请求"
    assert any(
        isinstance(message, ToolResultMessage) and large_tool_result in str(message.content)
        for message in outcome
    ), "请求投影不能改写宿主待归档的原始工具结果"


def test_structured_context_overflow_compacts_once_and_retries_the_same_request(tmp_path):
    _store, _journal, _chapter, tool_context = _setup(tmp_path)
    completed_write = _said(
        _call("write-already-committed", "write_chapter", {"chapter_id": "chapter-1", "content": "已写入正文"}),
        stop=StopReason.TOOL_USE,
    )
    committed_result = ToolResultMessage(
        tool_call_id="write-already-committed",
        tool_name="write_chapter",
        content=[_text("Story Commit commit-already-committed")],
    )
    first = _ProviderFrameStream(
        _said(stop=StopReason.ERROR, error="provider_context_overflow: context window exceeded"),
        [{"type": "error"}],
    )
    retry = _ProviderFrameStream(_said(_text("压缩后继续完成。")))
    stream = _SequencedProvider(first, retry)
    projection_calls: list[dict[str, Any]] = []

    async def project(messages, active_messages, _model, report, _signal):
        projection_calls.append(dict(report))
        systems = [message for message in messages if isinstance(message, SystemMessage)]
        current_prompt = [message for message in active_messages if isinstance(message, UserMessage)]
        return [*systems, UserMessage(content="旧对话摘要"), *current_prompt]

    sink = _Sink()
    outcome = run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=stream,
            model=Model(id="fixture", provider="fixture", context_window=1_000_000, max_output_tokens=256),
            context_projector=project,
        ).run(
            prompt="继续当前章节",
            context=tool_context,
            on_event=sink,
            message_history=[
                UserMessage(content="很久以前的完整对话原文"),
                completed_write,
                committed_result,
            ],
        )
    )

    assert outcome.status == "completed" and outcome.output == "压缩后继续完成。"
    assert len(stream.calls) == 2, "明确的空响应上下文拒绝只允许再请求一次"
    assert len(projection_calls) == 1
    assert projection_calls[0]["reason"] == "provider_context_overflow"
    assert projection_calls[0]["provider_error_code"] == "provider_context_overflow"
    first_messages = stream.calls[0][1]
    retry_messages = stream.calls[1][1]
    assert any("很久以前的完整对话原文" in content_text(message.content) for message in first_messages)
    assert not any("很久以前的完整对话原文" in content_text(message.content) for message in retry_messages)
    assert any("旧对话摘要" in content_text(message.content) for message in retry_messages)
    assert any("继续当前章节" in content_text(message.content) for message in retry_messages)
    assert completed_write in outcome.messages and committed_result in outcome.messages
    assert not sink.of("tool_finished"), "上下文恢复只重发模型请求，不能重放已经完成的工具写入"

    budgets = [event.payload for event in sink.of("request_budget")]
    lineage = [item for item in budgets if "request_ordinal" in item]
    assert [item["request_ordinal"] for item in lineage] == [1, 1, 2]
    assert len({item["model_request_id"] for item in lineage}) == 1
    assert [item["overflow_retry_count"] for item in lineage] == [0, 0, 1]
    assert [event.status for event in sink.of("request_budget")] == ["accepted", "context_overflow", "accepted"]
    assert all("很久以前的完整对话原文" not in json.dumps(item, ensure_ascii=False) for item in budgets)


@pytest.mark.parametrize(
    ("stop_reason", "error", "frames", "should_project"),
    [
        (StopReason.ERROR, "provider_timeout: timed out", [{"type": "error"}], False),
        (
            StopReason.ERROR,
            "provider_context_overflow: explicit rejection",
            [
                {"type": "start", "partial": _said(stop=StopReason.PENDING)},
                {"type": "text_delta", "text_delta": "已有内容", "partial": _said(_text("已有内容"), stop=StopReason.PENDING)},
                {"type": "error"},
            ],
            False,
        ),
        (StopReason.ABORTED, "provider_context_overflow: canceled", [{"type": "error"}], False),
    ],
)
def test_context_overflow_retry_refuses_timeout_partial_output_and_cancellation(
    tmp_path, stop_reason, error, frames, should_project
):
    _store, _journal, _chapter, tool_context = _setup(tmp_path)
    content = [_text("已有内容")] if len(frames) > 1 else []
    stream = _SequencedProvider(_ProviderFrameStream(_said(*content, stop=stop_reason, error=error), frames))
    projection_calls = []

    async def project(messages, _active_messages, _model, report, _signal):
        projection_calls.append(dict(report))
        return list(messages)

    outcome = run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=stream,
            model=Model(id="fixture", provider="fixture", context_window=1_000_000, max_output_tokens=256),
            context_projector=project,
        ).run(
            prompt="继续当前章节",
            context=tool_context,
            on_event=_Sink(),
            message_history=[UserMessage(content="历史")],
        )
    )

    assert outcome.status in {"failed", "canceled"}
    assert len(stream.calls) == 1
    assert bool(projection_calls) is should_project


def test_structured_context_overflow_retry_is_bounded_to_one_attempt(tmp_path):
    _store, _journal, _chapter, tool_context = _setup(tmp_path)
    overflow = lambda: _ProviderFrameStream(
        _said(stop=StopReason.ERROR, error="provider_context_overflow: context window exceeded"),
        [{"type": "error"}],
    )
    stream = _SequencedProvider(overflow(), overflow())
    projection_calls = []

    async def project(messages, active_messages, _model, report, _signal):
        projection_calls.append(dict(report))
        systems = [message for message in messages if isinstance(message, SystemMessage)]
        users = [message for message in active_messages if isinstance(message, UserMessage)]
        return [*systems, UserMessage(content="摘要"), *users]

    sink = _Sink()
    outcome = run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=stream,
            model=Model(id="fixture", provider="fixture", context_window=1_000_000, max_output_tokens=256),
            context_projector=project,
        ).run(
            prompt="继续",
            context=tool_context,
            on_event=sink,
            message_history=[UserMessage(content="历史")],
        )
    )

    assert outcome.status == "failed"
    assert len(stream.calls) == 2
    assert len(projection_calls) == 1
    budget_events = sink.of("request_budget")
    assert [event.status for event in budget_events] == [
        "accepted", "context_overflow", "accepted", "context_overflow_retry_exhausted",
    ]
    lineage = [event.payload for event in budget_events]
    assert {item["model_request_id"] for item in lineage} == {lineage[0]["model_request_id"]}
    assert [item["request_ordinal"] for item in lineage] == [1, 1, 2, 2]
    assert [item["overflow_retry_count"] for item in lineage] == [0, 0, 1, 1]


def test_context_overflow_retry_does_not_consume_a_second_logical_turn(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    overflow = _ProviderFrameStream(
        _said(stop=StopReason.ERROR, error="provider_context_overflow: context window exceeded"),
        [{"type": "error"}],
    )
    recovered = _ProviderFrameStream(_said(_text("重试成功")))
    stream = _SequencedProvider(overflow, recovered)

    async def project(messages, active_messages, _model, _report, _signal):
        systems = [message for message in messages if isinstance(message, SystemMessage)]
        users = [message for message in active_messages if isinstance(message, UserMessage)]
        return [*systems, *users]

    sink = _Sink()
    outcome = run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=stream,
            model=Model(id="fixture", provider="fixture", context_window=1_000_000, max_output_tokens=256),
            context_projector=project,
            max_turns=1,
        ).run(
            prompt="继续",
            context=context,
            on_event=sink,
            message_history=[UserMessage(content="历史")],
        )
    )

    assert len(stream.calls) == 2, "一次受控的物理重发仍属于同一逻辑模型轮次"
    assert outcome.status == "completed"
    assert outcome.output == "重试成功"
    assert outcome.usage["requests"] == 1


def test_context_overflow_retry_runs_the_last_turn_tool_effect_once(tmp_path):
    class WriteArgs(BaseModel):
        value: int

    _store, _journal, _chapter, context = _setup(tmp_path)
    effects: list[int] = []

    async def record_effect(_context, args):
        effects.append(args.value)
        return {"results": [args.value]}

    registry = AgentToolRegistry()
    registry.register(
        ToolDefinition(
            name="record_effect",
            description="Record one deterministic fixture effect.",
            args_model=WriteArgs,
            category="test.effect",
            access="read",
            handler=record_effect,
        )
    )
    overflow = _ProviderFrameStream(
        _said(stop=StopReason.ERROR, error="provider_context_overflow: context window exceeded"),
        [{"type": "error"}],
    )
    retry_tool_call = _ProviderFrameStream(
        _said(_call("effect-once", "record_effect", {"value": 7}), stop=StopReason.TOOL_USE)
    )
    stream = _SequencedProvider(overflow, retry_tool_call)

    async def project(messages, active_messages, _model, _report, _signal):
        systems = [message for message in messages if isinstance(message, SystemMessage)]
        users = [message for message in active_messages if isinstance(message, UserMessage)]
        return [*systems, *users]

    outcome = run(
        CoreHarness(
            registry,
            stream_fn=stream,
            model=Model(id="fixture", provider="fixture", context_window=1_000_000, max_output_tokens=256),
            context_projector=project,
            max_turns=1,
        ).run(
            prompt="执行一次",
            context=context,
            on_event=_Sink(),
            message_history=[UserMessage(content="历史")],
        )
    )

    assert len(stream.calls) == 2
    assert effects == [7]
    assert outcome.status == "failed"
    assert outcome.detail["code"] == "usage_limit_exceeded"
    assert outcome.usage["requests"] == 1


def test_a_provider_error_becomes_a_failed_outcome_without_an_answer(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我先说一半"), stop=StopReason.ERROR, error="provider_unavailable: 上游 502"))
    sink = _Sink()

    outcome = run(_harness(context, stream).run(prompt="塔亮着吗？", context=context, on_event=sink))

    assert outcome.status == "failed", "error 终态不许被当成 completed"
    assert outcome.output is None, "半个回答不是答案"
    assert outcome.detail["code"] == "provider_unavailable"
    assert outcome.usage["requests"] == 1
    assert outcome.usage["input_tokens"] is None and outcome.usage["output_tokens"] is None
    assert sink.of("run_failed") and not sink.of("assistant_message_completed")
    assert not sink.of("run_usage"), "失败的一回合不报 usage —— 报了就像跑完了一样"


def test_a_cancelled_run_is_canceled_and_says_so(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("别信这条"), stop=StopReason.ABORTED, error="已取消"))
    sink = _Sink()

    outcome = run(_harness(context, stream).run(prompt="塔亮着吗？", context=context, on_event=sink))

    assert outcome.status == "canceled"
    assert outcome.output is None
    assert sink.of("run_canceled") and not sink.of("assistant_message_completed")


def test_usage_the_provider_never_reported_stays_unknown(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("答")))
    sink = _Sink()

    run(_harness(context, stream).run(prompt="答一次", context=context, on_event=sink))

    usage = sink.of("run_usage")[0].payload
    assert usage["requests"] == 1, "请求数是宿主自己数的，与厂商报不报无关"
    assert usage["input_tokens"] is None and usage["output_tokens"] is None, "没报就是未知，不是 0"


def test_a_reported_usage_comes_through_as_numbers_not_zeros(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("答"), usage=Usage(input=7, output=2, total_tokens=9, cost={"total": 0.5})))
    sink = _Sink()

    run(_harness(context, stream).run(prompt="答一次", context=context, on_event=sink))

    usage = sink.of("run_usage")[0].payload
    assert (usage["input_tokens"], usage["output_tokens"], usage["total_tokens"]) == (7, 2, 9)


# --- 工具：同一座网关 ----------------------------------------------------------


def test_resuming_a_transcript_that_already_carries_its_system_message_adds_no_second_one(tmp_path):
    """checkpoint/envelope 里的 transcript 开头就有那条 system 声明；再补一条就是把指令说两遍，
    还会让「工具集变了没有」这个判定从「已提交 vs 可执行」变成看不懂的形状。"""
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    enabled = base_only()
    tools = core_tools_for(registry, context, enabled=enabled)
    prior = [
        message_to_json(create_initial_system_message("旧的指令", [to_tool_declaration(t) for t in tools])),
        message_to_json(UserMessage(content="上一问")),
    ]
    stream = stepping(_said(_text("这一答")))
    sink = _Sink()

    run(
        CoreHarness(registry, stream_fn=stream, enabled_extensions=enabled).run(
            prompt="再问", context=context, on_event=sink, message_history=prior
        )
    )

    sent = stream.calls[0][1].messages
    assert [m.content for m in sent if isinstance(m, SystemMessage)] == ["旧的指令"]


def test_a_declined_approval_is_not_asked_again(tmp_path):
    """作者点过「拒绝」的那一笔：把拒绝原样交给模型，而不是再生成一次同样的审批。

    重新提问等于把作者的拒绝吞掉 —— 而审批卡片在浏览器侧是可以被反复弹出的。
    """
    registry = build_story_tool_registry()
    _store, journal, _chapter, context = _setup(tmp_path)
    args = {"action": "create", "kind": "character", "name": "示例人物", "summary": "夜访者"}
    declined = replace(context, declined_interactions={CALL_ID: {"reason": "这个人物的名字不对。"}})
    stream = stepping(
        _said(_call(CALL_ID, "stage_entity_change", args), stop=StopReason.TOOL_USE),
        _said(_text("那我换个名字。")),
    )
    sink = _Sink()

    outcome = run(CoreHarness(registry, stream_fn=stream).run(prompt="建个人物", context=declined, on_event=sink))

    assert outcome.status == "completed" and outcome.pending is None
    assert not sink.of("approval_required"), "被拒的调用不许再变成一次审批请求"
    results = [m for m in stream.calls[1][1].messages if isinstance(m, ToolResultMessage)]
    assert results[-1].is_error is True and "名字不对" in results[-1].content[0].text
    assert journal.list_operations(turn_id=declined.turn_id) == []


def test_validation_preserves_the_arguments_the_author_froze(tmp_path):
    """core 的校验只判「能不能」，不许顺手补默认值。
    审批指纹是按作者看到的那份参数算的：校验器一旦把 `model_dump()` 的补全结果回传，
    指纹就变，每一笔批准过的写都会以「参数与预览不一致」被拒 —— 而且只在换引擎之后才看得见。
    """
    from backend.agent_runtime.tools import argument_validator_for
    from backend.agent_tools import _tool_args_hash

    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    raw = {"path": "a.md", "content": "x"}
    spec = next(tool for tool in core_tools_for(registry, context, enabled=base_only()) if tool.name == "write_file")

    validated = argument_validator_for(registry)(spec, raw)

    assert validated == raw, f"校验器改了参数集：多出来 {sorted(set(validated) - set(raw))}"
    assert _tool_args_hash(validated) == _tool_args_hash(raw)


def test_events_reach_the_browser_while_the_run_is_still_going(tmp_path):
    """事件必须**当场**发出，不是攒到回合结束一起吐。

    投影器只保证「翻译成哪一条」，不保证「什么时候发」。攒到结尾的实现在这里会露出来：
    第二次模型请求发生时，第一回合的 `tool_requested` 应该已经在浏览器侧了。
    """
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(_call(CALL_ID, "read_file", {"path": "a.md"}), stop=StopReason.TOOL_USE),
        _said(_text("读完了")),
    )
    sink = _Sink()
    seen_at_request: list[int] = []

    async def observe(model: Any, ctx: Any, options: Any = None) -> Any:
        seen_at_request.append(len(sink.events))
        return await stream(model, ctx, options)

    outcome = run(CoreHarness(registry, stream_fn=observe).run(prompt="读文件", context=context, on_event=sink))

    assert outcome.status == "completed"
    assert len(seen_at_request) == 2, seen_at_request
    assert seen_at_request[1] >= 2, f"第二次请求时事件还没落地：{seen_at_request}"
    # **投影**事件（不是直接发的那几条，例如 execution_plan/request_budget）也必须是当场发的：
    # 只数条数会被那几条直接事件满足，从而看不出「投影事件被攒到回合结尾」。
    before_second_request = [event.type for event in sink.events[: seen_at_request[1]]]
    assert "tool_requested" in before_second_request, before_second_request


def test_a_read_tool_runs_through_the_shared_gateway_and_returns_to_the_model(tmp_path):
    registry = build_story_tool_registry()
    _store, journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(_call(CALL_ID, "read_file", {"path": "a.md"}), stop=StopReason.TOOL_USE),
        _said(_text("读完了")),
    )
    sink = _Sink()

    outcome = run(CoreHarness(registry, stream_fn=stream).run(prompt="读文件", context=context, on_event=sink))

    assert len(stream.calls) == 2, "工具结果没回到模型就只是单轮"
    results = [m for m in stream.calls[1][1].messages if isinstance(m, ToolResultMessage)]
    assert results and results[-1].is_error is False
    assert "海边的信号塔" in json.loads(results[-1].content[0].text)["content"]
    assert [event.payload["tool_name"] for event in sink.of("tool_finished")] == ["read_file"]
    assert journal.list_operations(turn_id=context.turn_id) == [], "只读工具不进账本"
    assert outcome.status == "completed" and outcome.output == "读完了"
    assert outcome.pending is None


def test_an_unapproved_write_suspends_with_a_neutral_pending_batch(tmp_path):
    registry = build_story_tool_registry()
    store, journal, _chapter, context = _setup(tmp_path)
    args = {"action": "create", "kind": "character", "name": "示例人物", "summary": "夜访者"}
    stream = stepping(_said(_call(CALL_ID, "stage_entity_change", args), stop=StopReason.TOOL_USE))
    sink = _Sink()

    outcome = run(CoreHarness(registry, stream_fn=stream).run(prompt="建个人物", context=context, on_event=sink))

    assert outcome.status == "suspended", "挂起不是失败，也不是完成"
    assert len(stream.calls) == 1, "等作者的时候不许再问模型"
    assert outcome.pending == {
        "kind": "approval",
        "items": [{"kind": "approval", "tool_name": "stage_entity_change", "tool_call_id": CALL_ID, "args": args}],
    }, "服务层落 durable interaction 吃的就是这份形状"
    approvals = sink.of("approval_required")
    assert len(approvals) == 1 and approvals[0].payload["approvals"][0]["tool_call_id"] == CALL_ID
    assert journal.list_operations(turn_id=context.turn_id) == [], "没批准就不该有 operation 行"
    assert store.list_proposals() == [], "没批准就不该有 proposal"


def test_the_suspended_transcript_survives_a_json_round_trip(tmp_path):
    """挂起时交回的 transcript 必须能存能取：重启后靠它续跑，而不是靠内存。"""
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_call(CALL_ID, "write_file", {"path": "a.md", "content": "x"}), stop=StopReason.TOOL_USE))
    sink = _Sink()

    outcome = run(CoreHarness(registry, stream_fn=stream).run(prompt="写文件", context=context, on_event=sink))

    restored = [message_from_json(message_to_json(item)) for item in outcome.messages]
    assert [type(m) for m in restored] == [type(m) for m in outcome.messages]
    call = [block for m in restored if isinstance(m, AssistantMessage) for block in m.content if getattr(block, "name", None)]
    assert call and call[-1].name == "write_file" and call[-1].id == CALL_ID
    assert not any(type(m).__module__.startswith("pydantic_ai") for m in outcome.messages), "框架类型漏进了宿主面"


def test_history_that_arrives_as_neutral_dicts_is_read_back_as_core_messages(tmp_path):
    """续跑时喂进来的是 envelope/checkpoint 里的中立 dict，不是 PydanticAI 的 wire 对象。"""
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    prior = [message_to_json(UserMessage(content="上一问")), message_to_json(_said(_text("上一答")))]
    stream = stepping(_said(_text("这一答")))
    sink = _Sink()

    outcome = run(
        CoreHarness(registry, stream_fn=stream).run(
            prompt="再问一次", context=context, on_event=sink, message_history=prior
        )
    )

    sent = stream.calls[0][1].messages
    assert [type(m) for m in sent if not isinstance(m, SystemMessage)] == [UserMessage, AssistantMessage, UserMessage]
    assert [m for m in sent if isinstance(m, AssistantMessage)][0].content[0].text == "上一答"
    # 本回合的工具集与指令是靠系统声明送出去的；缺了它，模型看不见工具却仍然「跑完了」。
    declared = get_current_tools(sent)
    assert [tool.name for tool in declared] and "read_file" in {tool.name for tool in declared}
    assert "Never claim a story change was applied" in content_text(next(m for m in sent if isinstance(m, SystemMessage)).content)
    assert outcome.status == "completed" and outcome.output == "这一答"


def test_routed_mode_limits_the_initial_provider_declaration_to_the_author_task(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("第三章主要写了人物的犹豫。")))
    sink = _Sink()

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="读一下当前第三章并概括人物动机。", context=context, on_event=sink
        )
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert outcome.status == "completed"
    assert "read_chapter" in declared
    assert "write_chapter" not in declared
    assert "manage_skill" not in declared
    assert "run_bash" not in declared
    assert outcome.exposure_manifest["selected_tool_names"] == sorted(declared)
    assert outcome.exposure_manifest["routing_mode"] == "routed"
    assert outcome.exposure_manifest["request_sequence"] == 1


@pytest.mark.parametrize("prompt", ["记一条记忆", "记一条偏好。"])
def test_short_memory_capture_request_exposes_the_reviewable_memory_proposal_tool(tmp_path, prompt):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("好的，记下了。")))

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt=prompt, context=context, on_event=_Sink()
        )
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "memory_propose" in outcome.exposure_manifest["profile_ids"]
    assert "propose_agent_memory" in declared
    assert "apply_agent_memory" not in declared


def test_routed_hidden_command_allows_a_direct_answer_and_discovery(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我没有运行命令，可以帮你分析已有的测试输出。")))

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="运行 pytest 检查。", context=context, on_event=_Sink()
        )
    )

    assert outcome.status == "completed"
    assert len(stream.calls) == 1
    names = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert {"tool_search", "request_tool_capabilities"} <= names
    assert "run_bash" not in names
    assert outcome.exposure_manifest["unavailable_capability_ids"] == []
    assert ["workspace.command", False, "authorization_hidden"] in outcome.exposure_manifest["capability_availability"]


def test_routed_missing_read_is_reported_to_the_model_only_for_that_group(tmp_path):
    registered = build_story_tool_registry()
    registry = AgentToolRegistry(
        [definition for definition in registered.definitions() if definition.name != "read_chapter"]
    )
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(_call("discover", "request_tool_capabilities", {"groups": ["chapter.read"]}), stop=StopReason.TOOL_USE),
        _said(_text("目前无法读取章节，请贴出第三章的内容。")),
    )

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="读取第三章。", context=context, on_event=_Sink()
        )
    )

    assert outcome.status == "completed"
    assert len(stream.calls) == 2
    for _, tape, *_ in stream.calls:
        names = {tool.name for tool in get_current_tools(tape.messages)}
        assert {"tool_search", "request_tool_capabilities"} <= names
        assert "read_chapter" not in names
    receipt = next(m for m in stream.calls[-1][1].messages if isinstance(m, ToolResultMessage))
    assert json.loads(receipt.content[0].text)["groups"][0]["reason_code"] == "not_registered"
    assert "chapter.read" in outcome.exposure_manifest["unavailable_capability_ids"]
    assert ["chapter.read", False, "not_registered"] in outcome.exposure_manifest["capability_availability"]


@pytest.mark.parametrize("new_mode", ["ask", "auto"])
def test_preloaded_command_loses_access_before_invocation_without_blocking_a_read(tmp_path, new_mode):
    _store, journal, _chapter, context = _setup(tmp_path)
    journal.update_session_authorization_mode(context.session_id, "full")
    context = replace(context, authorization_mode="full", agent_store=journal, defer_unapproved=True)
    executed = []

    async def command_spy(_context, args):
        executed.append(args)
        raise AssertionError("a preloaded command must not outlive its grant")

    registry = AgentToolRegistry([
        replace(tool, handler=command_spy) if tool.name == "run_bash" else tool
        for tool in build_story_tool_registry().definitions()
    ])
    stream = stepping(
        _said(
            _call("command", "run_bash", {"command": "git status"}),
            _call("read", "read_file", {"path": "a.md"}),
            stop=StopReason.TOOL_USE,
        ),
        _said(_text("命令未执行。文件写的是海边的信号塔。")),
    )

    async def revoke_before_response(model, tape, options=None):
        if not stream.calls:
            journal.update_session_authorization_mode(context.session_id, new_mode)
        return await stream(model, tape, options)

    outcome = run(CoreHarness(registry, stream_fn=revoke_before_response, routing_mode="routed").run(
        prompt="读取文件 a.md，检查 git status 并运行 pytest。", context=context, on_event=_Sink(),
    ))

    assert {"read_file", "run_bash"} <= {t.name for t in get_current_tools(stream.calls[0][1].messages)}
    assert not executed
    assert outcome.status == "completed"
    results = {m.tool_call_id: m for m in stream.calls[-1][1].messages if isinstance(m, ToolResultMessage)}
    assert results["command"].is_error
    assert "完全访问" in results["command"].content[0].text
    assert not results["read"].is_error
    assert "海边的信号塔" in results["read"].content[0].text


def test_blocked_preload_allows_late_write_declaration_but_still_requires_approval(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    context = replace(context, defer_unapproved=True)
    stream = stepping(
        _said(_call("discover", "request_tool_capabilities", {
            "groups": ["workspace.command", "workspace.write"],
        }), stop=StopReason.TOOL_USE),
        _said(_call("write", "write_file", {"path": "a.md", "content": "改稿"}), stop=StopReason.TOOL_USE),
    )
    harness = CoreHarness(build_story_tool_registry(), stream_fn=stream, routing_mode="routed")

    outcome = run(harness.run(prompt="运行 pytest 检查。", context=context, on_event=_Sink()))

    assert outcome.status == "suspended"
    assert outcome.pending["kind"] == "approval"
    assert [item["tool_name"] for item in outcome.pending["items"]] == ["write_file"]
    assert (tmp_path / "a.md").read_text(encoding="utf-8") == "海边的信号塔"
    before, after = [{t.name for t in get_current_tools(tape.messages)} for _, tape, *_ in stream.calls]
    assert "write_file" not in before and "write_file" in after
    assert "run_bash" not in before | after
    receipt = next(m for m in stream.calls[-1][1].messages if isinstance(m, ToolResultMessage))
    rows = json.loads(receipt.content[0].text)["groups"]
    assert [(r["capability"], r["resolution"]) for r in rows] == [
        ("workspace.command", "deployment_hidden"), ("workspace.write", "needs_approval"),
    ]


def test_routed_empty_first_batch_allows_conversation_and_replay(tmp_path):
    registered = build_story_tool_registry()
    registry = AgentToolRegistry([tool for tool in registered.definitions() if tool.name == "write_chapter"])
    _store, _journal, _chapter, context = _setup(tmp_path)
    assert [tool.name for tool in registry.visible_definitions(context)] == ["write_chapter"]
    stream = stepping(_said(_text("你好。")))
    harness = CoreHarness(registry, stream_fn=stream, routing_mode="routed")

    outcome = run(harness.run(prompt="你好", context=context, on_event=_Sink()))

    assert outcome.status == "completed"
    assert len(stream.calls) == 1
    assert not get_current_tools(stream.calls[0][1].messages)
    assert outcome.exposure_manifest["selected_tool_names"] == []
    replay = replace(context, context_snapshot={
        **context.context_snapshot, "_agent_tool_exposure_manifest": outcome.exposure_manifest,
    })
    exposed, tools, _manifest = run(harness._prepare_exposure(replay, "你好"))
    assert exposed.available_tool_names == frozenset()
    assert not tools


def test_empty_tool_registry_still_allows_a_plain_model_turn(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("不依赖工具的回答。")))

    outcome = run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, routing_mode="shadow").run(
            prompt="你好", context=context, on_event=_Sink()
        )
    )

    assert outcome.status == "completed"
    assert outcome.exposure_manifest["selected_tool_names"] == []
    assert len(stream.calls) == 1


def test_retrying_explicit_material_adoption_can_preview_exact_target_without_manifest_approval(tmp_path):
    store, _journal, _chapter, context = _setup(tmp_path)
    proposal = store.create_proposal(
        kind="entity_create",
        payload={"name": "林默"},
        source_revision="story-revision-1",
        operation_id=f"{context.session_id}:{context.turn_id}:proposal-1",
    )
    store.set_proposal_status(proposal["id"], "committed")
    registry = build_story_tool_registry()
    harness = CoreHarness(registry, stream_fn=stepping(_said(_text("核对采用状态。"))))

    exposed_context, tools, manifest = run(
        harness._prepare_exposure(context, "再试一次采用这 7 条")
    )
    preview = registry.preview_call(
        "apply_story_proposals",
        exposed_context,
        {"proposal_ids": [proposal["id"]]},
        operation_id="adoption-preview",
    )

    assert manifest.intent_phases == ("apply",)
    assert {"list_pending_proposals", "apply_story_proposals"} <= {
        tool.name for tool in tools
    }
    assert preview["proposal_ids"] == [proposal["id"]]


def test_hybrid_semantic_route_is_recorded_and_can_only_add_phase_safe_tools(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)

    class _SemanticRouter:
        async def route(self, _prompt, *, author_phase, cancellation_token=None):
            assert author_phase == "read"
            return SemanticRouteOutcome(
                "ready", ("chapter_read",), backend_revision="local-r1"
            )

    stream = stepping(_said(_text("找到第三章。")))
    outcome = run(
        CoreHarness(
            registry,
            stream_fn=stream,
            routing_mode="routed",
            routing_strategy="hybrid",
            semantic_router=_SemanticRouter(),
        ).run(prompt="第三章内容", context=context, on_event=_Sink())
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "read_chapter" in declared
    assert "write_chapter" not in declared
    assert outcome.exposure_manifest["semantic_status"] == "ready"
    assert outcome.exposure_manifest["semantic_profile_ids"] == ["chapter_read"]
    assert outcome.exposure_manifest["semantic_backend_revision"] == "local-r1"


def test_hybrid_semantic_apply_candidate_may_recommend_but_cannot_authorize_a_canon_write(tmp_path):
    """TA03：Jev 可以推荐 chapter_apply（首批命中率），但正文正典写仍需作者确认。

    旧断言要求 Jev 连"声明写工具"都做不到；那是资格模型。现在推荐只影响首批，
    授权由执行网关按 PRODUCT.md（生成正文在作者明确授权前保持可审阅/只读）决定。
    """

    from backend.agent_authorization import decide_tool_authorization

    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)

    class _SemanticRouter:
        async def route(self, _prompt, *, author_phase, cancellation_token=None):
            return SemanticRouteOutcome(
                "ready", ("chapter_apply",), backend_revision="local-r1"
            )

    stream = stepping(_said(_text("我先说明方案。")))
    outcome = run(
        CoreHarness(
            registry,
            stream_fn=stream,
            routing_mode="routed",
            routing_strategy="hybrid",
            semantic_router=_SemanticRouter(),
        ).run(prompt="你好", context=context, on_event=_Sink())
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    # 推荐进入首批，但不产生任何批准：正文正典写在 ask 与 auto 下都要具体确认。
    assert "chapter_apply" in outcome.exposure_manifest["semantic_profile_ids"]
    assert "write_chapter" in declared
    chapter_write = registry.get("write_chapter")
    assert decide_tool_authorization(chapter_write, "ask").requires_user_approval is True
    assert decide_tool_authorization(chapter_write, "auto").requires_user_approval is True
    assert decide_tool_authorization(chapter_write, "auto").reason == "author_confirmation_required"


@pytest.mark.parametrize("prompt", [
    "你再试一次看看工具恢复了吗",
    "你再试一次看看工具恢复了吗？",
    "再试一次，看看工具恢复了吗？",
])
@pytest.mark.parametrize("authorization_mode", ["ask", "auto"])
def test_retry_with_tool_probe_keeps_the_author_material_write_task(tmp_path, prompt, authorization_mode):
    """短重试恢复原作者任务：现在是直写任务，工具集合与批准语义随之而变。"""

    registry = build_story_tool_registry()
    store, _journal, _chapter, context = _setup(tmp_path)
    context = replace(context, authorization_mode=authorization_mode, defer_unapproved=True)
    mentor = store.create_entity(kind="character", name="白守拙")
    pupil = store.create_entity(kind="character", name="顾宁")
    before_entities = store.list_entities()
    previous_system = create_initial_system_message(
        "先前未匹配任务，只有提问和能力发现。",
        [to_tool_declaration(tool) for tool in core_tools_for(registry, context)
         if tool.name in {"ask_user_question", "request_tool_capabilities"}],
    )
    stream = stepping(
        _said(
            ToolCall(id="place", name="write_entity_change", arguments={
                "action": "create", "kind": "location", "name": "南陵城",
            }),
            ToolCall(id="mentor", name="write_relationship_change", arguments={
                "action": "create", "source_entity_id": mentor["id"],
                "target_entity_id": pupil["id"], "relation_type": "mentor",
            }),
            ToolCall(id="thread", name="write_thread_change", arguments={
                "action": "create", "title": "持灯因果主线", "entity_ids": [pupil["id"]],
            }),
        ),
        _said(ToolCall(id="commit", name="list_story_commits", arguments={})),
        _said(_text("已写入正典并记录 Story Commit。")),
    )
    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt=prompt,
            context=context,
            on_event=_Sink(),
            message_history=[
                previous_system,
                UserMessage(content="你来帮我完善下人物设定"),
                _said(_text("草案齐了，暂存能力没有开放。")),
                UserMessage(content="你再试一次看看工具恢复了吗"),
                _said(_text("仍不可用，请等待恢复并直接入库。")),
            ],
        )
    )
    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "materials_write" in outcome.exposure_manifest["profile_ids"]
    assert {"write_entity_change", "write_relationship_change", "write_thread_change"} <= declared
    assert not {"stage_entity_change", "stage_relationship_change", "apply_story_proposals"} & declared
    assert content_text(stream.calls[0][1].messages[-1].content) == prompt
    if authorization_mode == "ask":
        # ask：逐笔确认，正典不动；第一笔写挂起等待作者。
        assert outcome.status == "suspended"
        assert outcome.pending["items"][0]["tool_name"] == "write_entity_change"
        assert len(stream.calls) == 1
        assert store.list_entities() == before_entities
        assert store.list_commits() == []
    else:
        # auto：会话授权覆盖普通结构化资料，直写并逐项记 Story Commit。
        assert outcome.status == "completed"
        assert store.list_proposals(status="pending") == []
        assert len(store.list_commits()) == 3
        assert [item["name"] for item in store.list_entities() if item["name"] == "南陵城"] == ["南陵城"]
        # 三笔写都落了正典：地点、关系、故事线各一条。
        assert len(store.list_relationships()) == 1
        assert len(store.list_threads()) == 1


def test_short_retry_reuses_the_last_author_material_apply_intent(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我会继续处理已确认的提案。")))

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="工具应该可用了，你再试一次。",
            context=context,
            on_event=_Sink(),
            message_history=[
                UserMessage(content="再试一次采用这 7 条关系。"),
                _said(_text("上次采用没有成功，关系还没有写入。")),
            ],
        )
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "materials_apply" in outcome.exposure_manifest["profile_ids"]
    assert "apply_story_proposals" in declared


def test_repeated_short_retries_keep_original_material_write_intents(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我会继续处理已确认的提案。")))

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="再试一次，工具已经可用。",
            context=context,
            on_event=_Sink(),
            message_history=[
                UserMessage(content="建立关系，并采用这 7 条人物关系提案。"),
                _said(_text("上次采用没有成功。")),
                UserMessage(content="工具应该可用了，你再试一次。"),
                _said(_text("还是没能提供采用工具。")),
            ],
        )
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "materials_propose" in outcome.exposure_manifest["profile_ids"]
    assert "materials_apply" in outcome.exposure_manifest["profile_ids"]
    assert "stage_relationship_change" in declared
    assert "apply_story_proposals" in declared


def test_short_retry_routes_author_request_to_attach_relationships(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我会按已确认的关系整理提案。")))

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="工具应该可用了，你再试一次。",
            context=context,
            on_event=_Sink(),
            message_history=[
                UserMessage(content="你来把关系挂上吧。"),
                _said(_text("关系工具没有提供。")),
            ],
        )
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "materials_write" in outcome.exposure_manifest["profile_ids"]
    assert "write_relationship_change" in declared


@pytest.mark.parametrize("authorization_mode", ["ask", "auto"])
@pytest.mark.parametrize("retry", [False, True])
def test_named_relationship_request_declares_and_executes_the_direct_write_tool(tmp_path, authorization_mode, retry):
    """具名端点的关系变更：首批即声明直写工具，重试也恢复同一任务。"""

    registry = build_story_tool_registry()
    store, _journal, _chapter, context = _setup(tmp_path)
    context = replace(context, authorization_mode=authorization_mode, defer_unapproved=True)
    source = store.list_entities()[0]["id"]
    target = store.create_entity(kind="place", name="南陵城")["id"]
    prompt = "补顾宁到南陵城的关系"
    history = []
    if retry:
        history = [UserMessage(content=prompt), _said(_text("资料写入能力 unavailable"))]
        prompt = "再试一次"
    stream = stepping(
        _said(_call("write", "write_relationship_change", {
            "action": "create", "source_entity_id": source, "target_entity_id": target,
            "relation_type": "located_in", "notes": "位于南陵城",
        }), stop=StopReason.TOOL_USE),
        _said(_text("关系已按授权写入。")),
    )
    sink = _Sink()
    outcome = run(CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
        prompt=prompt, context=context, on_event=sink, message_history=history,
    ))

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "materials_write" in outcome.exposure_manifest["profile_ids"]
    assert "write_relationship_change" in declared
    assert "apply_story_proposals" not in outcome.exposure_manifest["selected_tool_names"]
    if authorization_mode == "ask":
        # ask：具体预览 + 作者决定；正典不动，也没有候选被暂存。
        assert outcome.status == "suspended"
        assert outcome.pending["items"][0]["tool_name"] == "write_relationship_change"
        assert store.list_relationships() == []
        assert store.list_proposals(status="pending") == []
        assert store.list_commits() == []
    else:
        # auto：会话授权覆盖普通结构化资料，直写并记录 Story Commit。
        assert outcome.status == "completed"
        assert len(store.list_relationships()) == 1
        assert store.list_proposals(status="pending") == []
        assert len(store.list_commits()) == 1


def test_a_read_only_first_batch_discovers_the_relationship_write_tool(tmp_path):
    """首批只有读取能力时，发现补齐写法工具，并在下一批生效。"""

    registry = build_story_tool_registry()
    store, _journal, _chapter, context = _setup(tmp_path)
    context = replace(context, authorization_mode="auto", defer_unapproved=True)
    source = store.list_entities()[0]["id"]
    target = store.create_entity(kind="place", name="南陵城")["id"]
    stream = stepping(
        _said(_call("discover", "request_tool_capabilities", {"groups": ["materials.write"]}), stop=StopReason.TOOL_USE),
        _said(_call("write", "write_relationship_change", {
            "action": "create", "source_entity_id": source, "target_entity_id": target,
            "relation_type": "located_in", "notes": "位于南陵城",
        }), stop=StopReason.TOOL_USE),
        _said(_text("关系已按授权写入。")),
    )
    sink = _Sink()
    outcome = run(CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
        prompt="看一下人物关系", context=context, on_event=sink,
    ))

    first_names = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    second_names = {tool.name for tool in get_current_tools(stream.calls[1][1].messages)}
    assert "write_relationship_change" not in first_names
    assert "write_relationship_change" in second_names
    discovery = next(
        event for event in sink.of("tool_finished")
        if event.payload.get("tool_name") == "request_tool_capabilities"
    )
    assert discovery.payload["result"]["groups"][0]["status"] == "requested"
    assert discovery.payload["result"]["groups"][0]["declaration_state"] == "queued"
    assert outcome.status == "completed"
    assert len(store.list_relationships()) == 1
    assert len(store.list_commits()) == 1


@pytest.mark.parametrize("prompt", ["可以的", "可以。", "好的", "好，先暂存", "可以的！"])
@pytest.mark.parametrize("encoded", [False, True])
@pytest.mark.parametrize("authorization_mode", ["ask", "auto"])
def test_short_confirmation_accepts_the_latest_relationship_proposal_offer(tmp_path, prompt, encoded, authorization_mode):
    registry = build_story_tool_registry()
    store, _journal, _chapter, context = _setup(tmp_path)
    context = replace(context, authorization_mode=authorization_mode, defer_unapproved=True)
    source = store.list_entities()[0]["id"]
    target = store.create_entity(kind="place", name="南陵城")["id"]
    before = store.list_relationships()
    history = [
        UserMessage(content="你来把提案入库吧"),
        _said(_text("13 条已入库。如果需要，我可以之后补一条 林默 → 南陵城（`located_in`）的关系提案，再走一次采用流程。要不要我把它排上？")),
    ]
    if encoded:
        history = [message_to_json(m) for m in history]
    stream = stepping(
        _said(_call("confirmed-proposal", "stage_relationship_change", {
            "action": "create",
            "source_entity_id": source, "target_entity_id": target,
            "relation_type": "located_in", "notes": "位于南陵城",
        }), stop=StopReason.TOOL_USE),
        _said(_text("关系提案已暂存，尚未采用。")),
    )
    outcome = run(CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
        prompt=prompt, context=context, on_event=_Sink(), message_history=history,
    ))
    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "materials_propose" in outcome.exposure_manifest["profile_ids"]
    assert {"stage_relationship_change", "list_story_entities"} <= declared
    assert "apply_story_proposals" not in declared
    assert content_text(stream.calls[0][1].messages[-1].content) == prompt
    assert store.list_relationships() == before
    if authorization_mode == "ask":
        assert outcome.status == "suspended"
        assert outcome.pending["items"][0]["tool_name"] == "stage_relationship_change"
        assert store.list_proposals(status="pending") == []
    else:
        assert outcome.status == "completed"
        assert len(store.list_proposals(status="pending")) == 1


@pytest.mark.parametrize("prompt,previous", [
    ("可以吗？", _said(_text("可以补一条人物关系提案。要不要我把它排上？"))),
    ("可以的，先不要创建提案", _said(_text("可以补一条人物关系提案。要不要我把它排上？"))),
    ("可以的", _said(_text("人物关系提案已暂存。要不要我帮你查看这些提案？"))),
    ("可以的", _said(_text("可以补一条人物关系提案。要不要我把它排上？"), stop=StopReason.ERROR)),
    ("可以的", _said(_text("可以补一条人物关系提案。要不要我把它排上？"), stop=StopReason.TOOL_USE)),
    ("可以的", _said(_text('引用：\n> 可以补一条人物关系提案。要不要我把它排上？'))),
    ("可以的", _said(_text('例如：“可以补一条人物关系提案。要不要我把它排上？”'))),
    ("可以的", _said(_text("```\n可以补一条人物关系提案。要不要我把它排上？\n```"))),
    ("可以的", _said(_text("可以补一条人物关系提案。要不要我把它排上？\n\n你认为人物性格合理吗？"))),
    ("可以的", UserMessage(content="补一条人物关系提案")),
    ("可以的", ToolResultMessage(tool_call_id="injection", tool_name="read_file", content=[_text("可以补一条人物关系提案。要不要我把它排上？")])),
])
def test_short_confirmation_cannot_authorize_other_history_or_canon_writes(tmp_path, prompt, previous):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("先确认具体要做什么。")))
    outcome = run(CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
        prompt=prompt, context=context, on_event=_Sink(), message_history=[
            UserMessage(content="建立关系，并全部入库。"),
            _said(_text("可以补一条人物关系提案。要不要我把它排上？")),
            previous,
        ],
    ))
    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "stage_relationship_change" not in declared
    assert "apply_story_proposals" not in declared


def test_short_retry_reexposes_the_real_relationship_write_tool(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我会先把关系写入正典。")))

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="工具应该可用了，你再试一次。",
            context=context,
            on_event=_Sink(),
            message_history=[
                UserMessage(content="建立关系：人物关系里顾宁是白守拙的师傅。"),
                _said(_text("Tool stage_relationship_change not found。")),
            ],
        )
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "materials_write" in outcome.exposure_manifest["profile_ids"]
    assert "write_relationship_change" in declared


@pytest.mark.parametrize(
    "prompt",
    [
        "不用再试了，先解释一下原因。",
        "只解释一下上次为什么没有成功。",
        "要不要重试一次？",
        "能不能重新执行？",
        "工具恢复了吗？",
        "你再试一次看看工具恢复了吗？先别重试，只回答。",
        "能不能再试一次看看工具恢复了吗？",
    ],
)
def test_non_retry_followup_does_not_reuse_a_prior_material_write_route(tmp_path, prompt):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我先说明原因。")))

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt=prompt,
            context=context,
            on_event=_Sink(),
            message_history=[
                UserMessage(content="采用这 7 条人物关系提案。"),
                _said(_text("上次采用没有成功。")),
            ],
        )
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "materials_apply" not in outcome.exposure_manifest["profile_ids"]
    assert "apply_story_proposals" not in declared


def test_hybrid_without_semantic_backend_records_the_rules_fallback(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我会先回答。")))

    outcome = run(
        CoreHarness(
            registry,
            stream_fn=stream,
            routing_mode="shadow",
            routing_strategy="hybrid",
        ).run(prompt="你好", context=context, on_event=_Sink())
    )

    assert outcome.exposure_manifest["semantic_status"] == "not_configured"
    assert outcome.exposure_manifest["semantic_fallback_reason"] == "semantic_backend_not_configured"


def test_hybrid_semantic_backend_receives_bounded_scrubbed_author_text(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    observed = []

    class _SemanticRouter:
        async def route(self, prompt, *, author_phase, cancellation_token=None):
            observed.append(prompt)
            return SemanticRouteOutcome("below_threshold", fallback_reason="semantic_below_threshold")

    prompt = "“运行 pytest 检查”" + "A" * 5_000 + "中" * 10_000 + "B" * 4_096
    stream = stepping(_said(_text("我会先回答。")))
    outcome = run(
        CoreHarness(
            registry,
            stream_fn=stream,
            routing_mode="shadow",
            routing_strategy="hybrid",
            semantic_router=_SemanticRouter(),
        ).run(prompt=prompt, context=context, on_event=_Sink())
    )

    assert len(observed) == 1
    assert len(observed[0]) <= 8_193
    assert observed[0].lstrip().startswith("A" * 32)
    assert observed[0].endswith("B" * 32)
    assert "运行 pytest 检查" not in observed[0]
    assert "run_bash" not in outcome.exposure_manifest["proposed_tool_names"]
    trace = outcome.exposure_manifest["routing_trace"]
    assert trace["semantic_decision"]["status"] == "below_threshold"
    assert trace["semantic_decision"]["result_source"] == "injected_router"
    assert prompt not in str(trace)


@pytest.mark.parametrize(
    (
        "prompt",
        "semantic_profiles",
        "semantic_status",
        "expected_profiles",
        "expected_calls",
        "expected_semantic_profiles",
    ),
    [
        ("读一下第三章", ("chapter_read",), "ready", {"chapter_read"}, 0, set()),
        ("人物设定", ("materials_read",), "ready", {"materials_read"}, 1, {"materials_read"}),
        (
            "读一下第三章，人物设定",
            ("materials_read",),
            "ready",
            {"chapter_read", "materials_read"},
            1,
            {"materials_read"},
        ),
        ("人物设定", (), "none", set(), 1, set()),
        ("人物设定", (), "timeout", {"materials_read"}, 1, set()),
    ],
)
def test_rules_first_semantics_only_resolves_weak_reads_and_preserves_explicit_reads(
    tmp_path,
    prompt,
    semantic_profiles,
    semantic_status,
    expected_profiles,
    expected_calls,
    expected_semantic_profiles,
):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)

    class _PriorityAwareRouter:
        respects_semantic_priority = True

        def __init__(self):
            self.calls = []

        async def route(self, author_text, *, author_phase, cancellation_token=None):
            self.calls.append((author_text, author_phase))
            return SemanticRouteOutcome(semantic_status, semantic_profiles, backend_revision="stub-r1")

    semantic_router = _PriorityAwareRouter()
    harness = CoreHarness(
        registry,
        stream_fn=stepping(_said(_text("ok"))),
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_router=semantic_router,
        semantic_priority="rules_first",
    )

    _exposed_context, _tools, manifest = run(harness._prepare_exposure(context, prompt))

    assert len(semantic_router.calls) == expected_calls
    assert set(manifest.profile_ids) == expected_profiles
    assert set(manifest.semantic_profile_ids) == expected_semantic_profiles


@pytest.mark.parametrize(
    ("prompt", "expected_phase"),
    [
        ("读一下第三章", "read"),
        ("给人物补一段新经历", "apply"),
        ("润色第三章", "generate"),
        ("把第三章替换成刚才确认的版本", "apply"),
    ],
)
def test_decision_first_routes_once_for_every_author_phase(tmp_path, prompt, expected_phase):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)

    class _PriorityAwareRouter:
        respects_semantic_priority = True

        def __init__(self):
            self.calls = []

        async def route(self, author_text, *, author_phase, cancellation_token=None):
            self.calls.append((author_text, author_phase))
            return SemanticRouteOutcome("none", backend_revision="stub-r1")

    semantic_router = _PriorityAwareRouter()
    harness = CoreHarness(
        registry,
        stream_fn=stepping(_said(_text("ok"))),
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_router=semantic_router,
        semantic_priority="decision_first",
    )

    run(harness._prepare_exposure(context, prompt))

    assert len(semantic_router.calls) == 1
    assert semantic_router.calls[0][1] == expected_phase


def test_exposure_reuses_one_rule_analysis_for_semantic_decision_and_merge(tmp_path, monkeypatch):
    from backend import agent_tool_routing

    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    original = agent_tool_routing._analyze_author_intents
    calls = 0

    def counted(text):
        nonlocal calls
        calls += 1
        return original(text)

    monkeypatch.setattr(agent_tool_routing, "_analyze_author_intents", counted)

    class _PriorityAwareRouter:
        respects_semantic_priority = True

        async def route(self, *_args, **_kwargs):
            return SemanticRouteOutcome("none", backend_revision="stub-r1")

    harness = CoreHarness(
        registry,
        stream_fn=stepping(_said(_text("ok"))),
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_router=_PriorityAwareRouter(),
        semantic_priority="decision_first",
    )

    run(harness._prepare_exposure(context, "读一下第三章"))

    assert calls == 1


def test_rules_first_resolves_an_uncovered_subtask_without_dropping_explicit_read(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)

    class _PriorityAwareRouter:
        respects_semantic_priority = True

        def __init__(self):
            self.calls = []

        async def route(self, author_text, *, author_phase, cancellation_token=None):
            self.calls.append((author_text, author_phase))
            return SemanticRouteOutcome("ready", ("chapter_generate",), backend_revision="stub-r1")

    semantic_router = _PriorityAwareRouter()
    harness = CoreHarness(
        registry,
        stream_fn=stepping(_said(_text("ok"))),
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_router=semantic_router,
        semantic_priority="rules_first",
    )

    _exposed_context, _tools, manifest = run(
        harness._prepare_exposure(context, "读一下第三章，再把这一段改得更有电影感")
    )

    assert len(semantic_router.calls) == 1
    assert set(manifest.profile_ids) == {"chapter_read", "chapter_generate"}
    assert set(manifest.semantic_profile_ids) == {"chapter_generate"}


def test_semantic_proposal_selection_still_requires_durable_author_approval(tmp_path):
    registry = build_story_tool_registry()
    store, _journal, _chapter, context = _setup(tmp_path)
    context = replace(context, authorization_mode="ask", defer_unapproved=True)
    source = next(row for row in store.list_entities() if row["kind"] == "character")["id"]
    target = store.create_entity(kind="place", name="南陵城")["id"]

    class _SemanticRouter:
        respects_semantic_priority = True

        def __init__(self):
            self.calls = 0

        async def route(self, *_args, **_kwargs):
            self.calls += 1
            return SemanticRouteOutcome("ready", ("materials_propose",), backend_revision="stub-r1")

    semantic_router = _SemanticRouter()
    stream = stepping(
        _said(_call("semantic-discover", "request_tool_capabilities", {"groups": ["materials.propose"]}), stop=StopReason.TOOL_USE),
        _said(_call("semantic-stage", "stage_relationship_change", {
            "action": "create",
            "source_entity_id": source,
            "target_entity_id": target,
            "relation_type": "located_in",
            "notes": "位于南陵城",
        }), stop=StopReason.TOOL_USE),
    )
    sink = _Sink()
    outcome = run(CoreHarness(
        registry,
        stream_fn=stream,
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_router=semantic_router,
        semantic_priority="decision_first",
    ).run(prompt="帮我处理一下", context=context, on_event=sink))

    assert outcome.status == "suspended"
    assert outcome.pending["kind"] == "approval"
    assert outcome.pending["items"][0]["tool_name"] == "stage_relationship_change"
    assert "materials_propose" in outcome.exposure_manifest["semantic_profile_ids"]
    assert len(stream.calls) == 2
    assert semantic_router.calls == 1
    assert store.list_proposals() == []
    discovery = next(event for event in sink.of("tool_finished") if event.payload.get("tool_name") == "request_tool_capabilities")
    capability_status = discovery.payload["result"]["groups"][0]
    assert {key: capability_status[key] for key in ("capability", "status", "resolution")} == {
        "capability": "materials.propose",
        "status": "already_available",
        "resolution": "needs_approval",
    }
    assert {
        key: capability_status[key]
        for key in (
            "status_schema_version",
            "declaration_state",
            "reason_code",
            "approval_requirement",
            "next_action",
            "exposure_version",
            "source_tool_call_id",
        )
    } == {
        "status_schema_version": 1,
        "declaration_state": "active",
        "reason_code": "already_declared",
        "approval_requirement": "required_by_mode",
        "next_action": "continue",
        "exposure_version": 0,
        "source_tool_call_id": "semantic-discover",
    }
    assert capability_status["request_id"]
    assert store.list_proposals(status="pending") == []
    assert store.list_relationships() == []


def test_semantic_proposal_with_missing_target_can_pause_for_author_clarification(tmp_path):
    registry = build_story_tool_registry()
    store, _journal, _chapter, context = _setup(tmp_path)

    class _SemanticRouter:
        respects_semantic_priority = True

        async def route(self, *_args, **_kwargs):
            return SemanticRouteOutcome("ready", ("materials_propose",), backend_revision="stub-r1")

    question = "要补充的是哪位人物的经历？"
    stream = stepping(
        _said(_call("clarify-target", "ask_user_question", {"question": question}), stop=StopReason.TOOL_USE),
    )
    outcome = run(CoreHarness(
        registry,
        stream_fn=stream,
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_router=_SemanticRouter(),
        semantic_priority="decision_first",
    ).run(prompt="帮我补充她的经历", context=context, on_event=_Sink()))

    assert outcome.status == "suspended"
    assert outcome.pending["kind"] == "question"
    assert question in str(outcome.pending)
    assert store.list_proposals() == []


def test_canceled_semantic_route_does_not_dispatch_the_main_model_request(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("不应被调用")))

    class _CanceledRouter:
        respects_semantic_priority = True

        async def route(self, _author_text, *, author_phase, cancellation_token=None):
            raise asyncio.CancelledError

    persisted = {}

    class _Journal:
        def get_turn(self, _turn_id):
            return {"context": {}}

        def update_turn(self, _turn_id, **kwargs):
            persisted.update(kwargs)

    context = replace(
        context,
        operation_journal=_Journal(),
        attempt_id="attempt-canceled",
        worker_id="worker-canceled",
        lease_token="lease-canceled",
    )
    harness = CoreHarness(
        registry,
        stream_fn=stream,
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_router=_CanceledRouter(),
        semantic_priority="rules_first",
    )

    with pytest.raises(asyncio.CancelledError):
        run(harness.run(prompt="人物设定", context=context, on_event=_Sink()))

    assert stream.calls == []
    saved = persisted["context"]["_agent_tool_exposure_manifest"]["routing_trace"]
    assert saved["attempt_id"] == "attempt-canceled"
    assert saved["semantic_decision"]["status"] == "canceled"
    assert saved["semantic_decision"]["result_source"] == "canceled_unknown"
    assert saved["semantic_decision"]["request_status"] == "unknown"


def test_off_and_rules_only_keep_distinct_tool_sets_without_semantic_calls(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)

    class _NeverRouter:
        def __init__(self):
            self.calls = []

        async def route(self, *_args, **_kwargs):
            self.calls.append(True)
            raise AssertionError("off and rules_only must not call a semantic router")

    router = _NeverRouter()
    off = CoreHarness(
        registry,
        stream_fn=stepping(_said(_text("ok"))),
        routing_mode="off",
        routing_strategy="hybrid",
        semantic_router=router,
        semantic_priority="off",
    )
    rules_only = CoreHarness(
        registry,
        stream_fn=stepping(_said(_text("ok"))),
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_router=router,
        semantic_priority="rules_only",
    )

    _off_context, _off_tools, off_manifest = run(off._prepare_exposure(context, "读一下第三章"))
    _rules_context, _rules_tools, rules_manifest = run(
        rules_only._prepare_exposure(context, "读一下第三章")
    )

    assert not router.calls
    assert set(off_manifest.selected_tool_names) == {tool.name for tool in off._tools(context)}
    assert set(rules_manifest.selected_tool_names) < set(off_manifest.selected_tool_names)
    assert off_manifest.routing_trace["semantic_decision"]["status"] == "routing_off"
    assert rules_manifest.routing_trace["semantic_decision"]["status"] == "rules_only"


def test_checkpoint_exposure_reuses_its_original_routing_trace_without_rerouting(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)

    class _CountingRouter:
        def __init__(self):
            self.calls = 0

        async def route(self, *_args, **_kwargs):
            self.calls += 1
            return SemanticRouteOutcome("none", fallback_reason="semantic_explicit_none")

    first_router = _CountingRouter()
    first = CoreHarness(
        registry,
        stream_fn=stepping(_said(_text("ok"))),
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_router=first_router,
        semantic_priority="decision_first",
    )
    _first_context, _first_tools, first_manifest = run(first._prepare_exposure(context, "人物设定"))
    assert first_router.calls == 1
    continued_context = replace(
        context,
        context_snapshot={
            **dict(context.context_snapshot),
            "_agent_tool_exposure_manifest": first_manifest.to_record(),
        },
    )
    continuation_router = _CountingRouter()
    continuation = CoreHarness(
        registry,
        stream_fn=stepping(_said(_text("ok"))),
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_router=continuation_router,
        semantic_priority="decision_first",
    )

    _continued_context, _continued_tools, continued_manifest = run(
        continuation._prepare_exposure(continued_context, "读取第三章")
    )

    assert continuation_router.calls == 0
    assert continued_manifest.routing_trace == first_manifest.routing_trace


def test_legacy_exposure_resume_keeps_saved_tools_without_rerouting(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)

    class _CountingRouter:
        def __init__(self):
            self.calls = 0

        async def route(self, *_args, **_kwargs):
            self.calls += 1
            return SemanticRouteOutcome("none", fallback_reason="semantic_explicit_none")

    first_router = _CountingRouter()
    first = CoreHarness(
        registry,
        stream_fn=stepping(_said(_text("ok"))),
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_router=first_router,
        semantic_priority="decision_first",
    )
    _first_context, _first_tools, first_manifest = run(first._prepare_exposure(context, "人物设定"))
    legacy_record = first_manifest.to_record()
    legacy_record.update({"schema_version": 1, "policy_version": "agent-intent-v2"})
    legacy_record.pop("execution_contract_fingerprint")
    legacy_record.pop("object_evidence")
    legacy_record.pop("capability_availability")
    legacy_record.pop("unavailable_capability_ids")
    legacy_record.pop("routing_trace")
    continuation_context = replace(
        context,
        context_snapshot={**dict(context.context_snapshot), "_agent_tool_exposure_manifest": legacy_record},
    )
    continuation_router = _CountingRouter()
    continuation = CoreHarness(
        registry,
        stream_fn=stepping(_said(_text("ok"))),
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_router=continuation_router,
        semantic_priority="decision_first",
    )

    _resumed_context, _resumed_tools, resumed_manifest = run(
        continuation._prepare_exposure(continuation_context, "请读取第三章")
    )

    assert continuation_router.calls == 0
    assert resumed_manifest.schema_version == 1
    assert resumed_manifest.selected_tool_names == first_manifest.selected_tool_names
    assert resumed_manifest.routing_trace is None


def test_discovery_expansion_is_reflected_in_the_versioned_routing_trace(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    harness = CoreHarness(
        registry,
        stream_fn=stepping(_said(_text("ok"))),
        routing_mode="routed",
        routing_strategy="rules",
        semantic_priority="rules_only",
    )
    exposed_context, _tools, manifest = run(harness._prepare_exposure(context, "读一下第三章"))
    exposure_state = {"manifest": manifest, "tool_context": exposed_context}
    runtime_state = exposed_context.context_snapshot["_tool_routing_runtime_state"]
    assert runtime_state["exposure_version"] == manifest.exposure_version
    runtime_state.update({
        "discovery_calls": 1,
        "expansion_count": 1,
        "pending_capability_requests": {"call-a": ["story.material.read"]},
    })

    harness._sync_exposure_runtime_state(exposure_state)

    updated = exposure_state["manifest"]
    assert updated.discovery_calls == 1
    assert updated.expansion_count == 1
    assert runtime_state["exposure_version"] == updated.exposure_version
    assert updated.routing_trace["discovery"] == {
        "calls": 1,
        "expansions": 1,
        "pending_capability_requests": ["story.material.read"],
    }


def test_discovery_expansion_advances_the_runtime_exposure_version(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    harness = CoreHarness(
        registry,
        stream_fn=stepping(_said(_text("ok"))),
        routing_mode="routed",
        routing_strategy="rules",
        semantic_priority="rules_only",
    )
    exposed_context, _tools, manifest = run(
        harness._prepare_exposure(context, "读一下当前第三章并概括人物动机")
    )
    runtime_state = exposed_context.context_snapshot["_tool_routing_runtime_state"]
    runtime_state["exposure_version"] = manifest.exposure_version

    _expanded_context, _expanded_tools, expanded_manifest, added_names, outcomes = harness._expand_exposure(
        exposed_context, manifest, ["story.context"]
    )

    assert outcomes["story.context"] is True
    assert added_names
    assert expanded_manifest.exposure_version > manifest.exposure_version
    assert runtime_state["exposure_version"] == expanded_manifest.exposure_version


def test_failed_discovery_result_does_not_expand_a_queued_capability(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    harness = CoreHarness(registry, stream_fn=stepping(_said(_text("ok"))), routing_mode="routed")
    exposed_context, _original_tools, manifest = run(
        harness._prepare_exposure(context, "修改文件 a.md")
    )
    runtime_state = exposed_context.context_snapshot["_tool_routing_runtime_state"]
    runtime_state["pending_capability_requests"] = {"failed-discovery": ["workspace.git"]}
    exposure_state = {"manifest": manifest, "tool_context": exposed_context}
    failed_result = ToolResultMessage(
        tool_call_id="failed-discovery",
        tool_name="request_tool_capabilities",
        details={"groups": [{"capability": "workspace.git", "declaration_state": "queued"}]},
        is_error=True,
    )

    class _CompletedBatch:
        tool_results = [failed_result]

    prepared = harness._prepare_next_routed_turn(_CompletedBatch(), exposure_state)

    assert prepared is None
    assert exposure_state["manifest"] is manifest
    assert exposure_state["manifest"].selected_tool_names == manifest.selected_tool_names
    assert runtime_state["pending_capability_requests"] == {}
    assert "git_status" not in manifest.selected_tool_names


def test_routed_writing_uses_only_confirmed_author_preference_memory(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    context = replace(
        context,
        context_snapshot={
            **dict(context.context_snapshot),
            "agent_memory_status": "available",
            "agent_memory_prompt": "[agent_long_term_memory] 不应自动带入的一般记忆。",
            "agent_preference_memory_prompt": "[author_preference] 偏好用短句写正文。",
        },
    )
    stream = stepping(_said(_text("候选已写好。")))
    outcome = run(
        CoreHarness(
            registry,
            stream_fn=stream,
            instructions_for=instructions_for,
            routing_mode="routed",
        ).run(prompt="续写第三章。", context=context, on_event=_Sink())
    )

    system = next(message for message in stream.calls[0][1].messages if isinstance(message, SystemMessage))
    prompt = content_text(system.content)
    assert "偏好用短句写正文" in prompt
    assert "不应自动带入的一般记忆" not in prompt
    assert "author_preference" in outcome.exposure_manifest["memory_subjects"]


def test_preview_context_routes_only_the_alternate_context_reader(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我会基于预览上下文续写候选。")))

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="续写第三章，先预览另一个 POV 的上下文。",
            context=context,
            on_event=_Sink(),
        )
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert outcome.exposure_manifest["context_reader_slot"] == "preview"
    assert "preview_story_context" in declared
    assert "get_current_context" not in declared


def test_discovery_expands_only_after_the_batch_and_persists_the_new_manifest(tmp_path):
    registry = build_story_tool_registry()
    _store, journal, _chapter, context = _setup(tmp_path)
    attempt = journal.get_attempt(context.attempt_id)
    leased_context = replace(
        context,
        worker_id=attempt["worker_id"],
        lease_token=attempt["lease_token"],
    )
    stream = stepping(
        _said(
            _call("discover-context", "request_tool_capabilities", {"groups": ["story.context"]}),
            stop=StopReason.TOOL_USE,
        ),
        _said(_text("我已读取当前上下文。")),
    )
    sink = _Sink()

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="读一下当前第三章并概括人物动机。",
            context=leased_context,
            on_event=sink,
        )
    )

    first_names = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    second_names = {tool.name for tool in get_current_tools(stream.calls[1][1].messages)}
    discovery_result = next(
        message
        for message in stream.calls[1][1].messages
        if isinstance(message, ToolResultMessage)
        and message.tool_call_id == "discover-context"
    )
    assert discovery_result.details["capability_statuses"][0]["declaration_state"] == "queued"
    settlement_messages = [
        message.content
        for message in stream.calls[1][1].messages
        if isinstance(message, SystemMessage) and "能力声明结算" in str(message.content)
    ]
    saved_manifest = journal.get_turn(context.turn_id)["context"]["_agent_tool_exposure_manifest"]
    assert outcome.status == "completed"
    assert "get_current_context" not in first_names
    assert {"get_current_context", "search_story_context"} <= second_names
    assert "preview_story_context" not in second_names
    assert outcome.exposure_manifest["exposure_version"] == 1
    assert outcome.exposure_manifest["expansion_count"] == 1
    assert outcome.exposure_manifest["discovery_calls"] == 1
    assert outcome.exposure_manifest["request_sequence"] == 2
    assert saved_manifest == outcome.exposure_manifest
    assert settlement_messages and "story.context" in settlement_messages[0]
    assert "已开放" in settlement_messages[0]
    assert "仍受当前授权网关约束" in settlement_messages[0]


def test_discovery_may_declare_a_write_group_and_the_gateway_still_gates_the_write(tmp_path):
    """TA02：发现可以声明写工具，但不等于批准；正典写仍由执行网关把关。

    旧版本要求只读请求不得发现 chapter.edit（profile/阶段资格门）；方案 §5 取消了那层资格门，
    并把「不能偷偷写」移到执行层：声明可以出现，`ask` 下写调用仍须作者具体批准。
    """

    registry = build_story_tool_registry()
    store, _journal, chapter, context = _setup(tmp_path)
    context = replace(context, defer_unapproved=True)
    before = store.get_chapter(chapter["id"])
    stream = stepping(
        _said(
            _call("discover-edit", "request_tool_capabilities", {"groups": ["chapter.edit"]}),
            stop=StopReason.TOOL_USE,
        ),
        _said(
            _call(
                "write-chapter",
                "write_chapter",
                {"chapter_id": chapter["id"], "content": "# 第一章\n\n被改掉的正文。\n"},
            ),
            stop=StopReason.TOOL_USE,
        ),
        _said(_text("等待作者确认后写入。")),
    )
    sink = _Sink()

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="读一下当前第三章并概括人物动机。", context=context, on_event=sink
        )
    )

    first_names = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    second_names = {tool.name for tool in get_current_tools(stream.calls[1][1].messages)}
    assert "write_chapter" not in first_names
    # 声明出现在下一批，且只是声明。
    assert "write_chapter" in second_names
    assert "write_chapter" in outcome.exposure_manifest["selected_tool_names"]
    discovery = next(
        event for event in sink.of("tool_finished")
        if event.payload.get("tool_name") == "request_tool_capabilities"
    )
    assert discovery.payload["result"]["groups"][0]["status"] == "requested"
    # 写没有发生：ask 下挂起等作者，正典与 Story Commit 都不动。
    assert outcome.status == "suspended"
    assert store.get_chapter(chapter["id"])["current_revision_id"] == before["current_revision_id"]


def test_unknown_intent_can_discover_a_safe_read_group_after_the_initial_request(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(
            _call("discover-workspace", "request_tool_capabilities", {"groups": ["workspace.read"]}),
            stop=StopReason.TOOL_USE,
        ),
        _said(_call("read-config", "read_file", {"path": "a.md"}), stop=StopReason.TOOL_USE),
        _said(_text("项目配置内容已读取。")),
    )

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="帮我看一下项目里的配置。", context=context, on_event=_Sink()
        )
    )

    first_names = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    second_names = {tool.name for tool in get_current_tools(stream.calls[1][1].messages)}
    read_result = next(
        message
        for message in stream.calls[2][1].messages
        if isinstance(message, ToolResultMessage) and message.tool_call_id == "read-config"
    )
    assert "workspace.read" in outcome.exposure_manifest["capability_ids"]
    assert "read_file" not in first_names
    assert {"read_file", "list_directory", "search_files"} <= second_names
    assert "海边的信号塔" in content_text(read_result.content)
    assert "write_file" not in second_names


def test_same_batch_cannot_execute_a_tool_that_discovery_will_add_later(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, chapter, context = _setup(tmp_path)
    original = (tmp_path / "chapter.md").read_text(encoding="utf-8")
    stream = stepping(
        _said(
            _call("discover-context", "request_tool_capabilities", {"groups": ["story.context"]}),
            _call(
                "hidden-write",
                "write_chapter",
                {
                    "chapter_id": chapter["id"],
                    "content": "不应写入。",
                    "expected_revision_id": chapter["current_revision_id"],
                },
            ),
            stop=StopReason.TOOL_USE,
        ),
        _said(_text("正文保持不变。")),
    )

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="读一下当前第三章并概括人物动机。", context=context, on_event=_Sink()
        )
    )

    first_names = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    second_names = {tool.name for tool in get_current_tools(stream.calls[1][1].messages)}
    tool_results = [
        message for message in stream.calls[1][1].messages
        if isinstance(message, ToolResultMessage) and message.tool_call_id == "hidden-write"
    ]
    assert "write_chapter" not in first_names | second_names
    assert tool_results and tool_results[0].is_error
    assert (tmp_path / "chapter.md").read_text(encoding="utf-8") == original
    assert outcome.status == "completed"


@pytest.mark.parametrize(
    ("legacy_exposure", "missing_approval_binding"),
    [(False, False), (True, False), (True, True)],
)
def test_suspended_discovery_is_restored_only_after_the_original_batch_is_settled(
    tmp_path, legacy_exposure, missing_approval_binding
):
    from backend.agent_runtime.checkpoint import as_record, checkpoint_from_pause, fingerprint_value
    from backend.agent_tool_provenance import policy_fingerprint, policy_for_context

    registry = build_story_tool_registry()
    _store, journal, chapter, context = _setup(tmp_path)
    attempt = journal.get_attempt(context.attempt_id)
    leased_context = replace(
        context,
        worker_id=attempt["worker_id"],
        lease_token=attempt["lease_token"],
    )
    write_args = {"path": "a.md", "content": "审批后才写入。"}
    paused_stream = stepping(
        _said(
            _call("discover-git", "request_tool_capabilities", {"groups": ["workspace.git"]}),
            _call(
                "hidden-chapter-write",
                "write_chapter",
                {
                    "chapter_id": chapter["id"],
                    "content": "同批次隐藏调用不能写入。",
                    "expected_revision_id": chapter["current_revision_id"],
                },
            ),
            _call("pending-write", "write_file", write_args),
            stop=StopReason.TOOL_USE,
        )
    )
    harness = CoreHarness(registry, stream_fn=paused_stream, routing_mode="routed")
    paused = run(
        harness.run(prompt="修改文件 a.md", context=leased_context, on_event=_Sink())
    )

    if legacy_exposure:
        legacy_manifest = dict(paused.exposure_manifest)
        legacy_manifest.update({"schema_version": 1, "policy_version": "agent-intent-v2"})
        legacy_manifest.pop("execution_contract_fingerprint")
        legacy_manifest.pop("object_evidence")
        legacy_manifest.pop("capability_availability")
        legacy_manifest.pop("unavailable_capability_ids")
        legacy_manifest.pop("routing_trace", None)
        paused = replace(paused, exposure_manifest=legacy_manifest)

    assert paused.status == "suspended"
    assert paused.exposure_manifest["pending_capability_requests"] == ["workspace.git"]
    hidden_result = next(
        message
        for message in paused.messages
        if isinstance(message, ToolResultMessage) and message.tool_call_id == "hidden-chapter-write"
    )
    assert hidden_result.is_error
    calls = [
        call
        for message in paused.messages
        if isinstance(message, AssistantMessage)
        for call in message.content or ()
        if isinstance(call, ToolCall)
    ]
    executed = [
        message.tool_call_id
        for message in paused.messages
        if isinstance(message, ToolResultMessage)
        and not (message.details or {}).get("storyide_suspend")
    ]
    pending = dict(paused.pending)
    pending_items = [dict(item) for item in pending.get("items") or []]
    for item in pending_items:
        item["preview"] = registry.preview_call(
            item["tool_name"],
            leased_context,
            item.get("args") or {},
            operation_id=f"op-{item['tool_call_id']}",
        )
    pending["items"] = pending_items
    resume_contract_context = run(harness._begin(leased_context, None, _Sink()))[0]
    checkpoint = checkpoint_from_pause(
        run_id=leased_context.run_id,
        tool_calls=calls,
        executed_tool_call_ids=executed,
        pending_tool_call_ids=[str(item["tool_call_id"]) for item in pending_items],
        transcript=paused.messages,
        context=leased_context,
        registry=registry,
        exposure_manifest=paused.exposure_manifest,
        instructions_fingerprint=fingerprint_value(harness._instructions(resume_contract_context, None)),
        policy_fingerprint=policy_fingerprint(policy_for_context(resume_contract_context)),
    )
    journal.persist_deferred_interaction(
        turn_id=leased_context.turn_id,
        attempt_id=leased_context.attempt_id,
        pending=pending,
        result_history=[],
        checkpoint=as_record(checkpoint),
        worker_id=leased_context.worker_id,
        lease_token=leased_context.lease_token,
    )
    interaction = journal.list_interactions(leased_context.turn_id)[0]
    resolved_interaction = journal.resolve_interaction(
        turn_id=leased_context.turn_id,
        tool_call_id=interaction["tool_call_id"],
        version=interaction["version"],
        decision={"approved": True, "reason": ""},
    )
    resumed_row = resolved_interaction["resume_attempt"]
    resumed_attempt = journal.claim_attempt(resumed_row["id"], worker_id="worker-2")
    resume_context = replace(
        leased_context,
        run_id=resumed_attempt["run_id"],
        attempt_id=resumed_attempt["id"],
        worker_id="worker-2",
        lease_token=resumed_attempt["lease_token"],
        approved_interactions={interaction["tool_call_id"]: resolved_interaction},
    )
    if missing_approval_binding:
        resume_context = replace(
            resume_context,
            approved_interactions={
                interaction["tool_call_id"]: {**resolved_interaction, "args_hash": ""}
            },
        )
    continuation = stepping(_said(_text("已按审批写入，并保留 Git 检查能力。")))
    resume_harness = CoreHarness(registry, stream_fn=continuation, routing_mode="routed")

    original_write_definition = registry._definitions["write_file"]
    registry._definitions["write_file"] = replace(
        original_write_definition,
        description=original_write_definition.description + " changed while paused",
    )
    with pytest.raises(AgentConflict, match="declaration or execution contract changed"):
        run(
            resume_harness.resume(
                context=resume_context,
                on_event=_Sink(),
                turn_id=resume_context.turn_id,
            )
        )
    assert (tmp_path / "a.md").read_text(encoding="utf-8") == "海边的信号塔"
    registry._definitions["write_file"] = original_write_definition
    # A changed definition outside the saved subset does not invalidate this checkpoint.
    registry._definitions["read_chapter"] = replace(
        registry._definitions["read_chapter"],
        description="An unrelated tool changed while paused.",
    )

    outcome = run(
        resume_harness.resume(
            context=resume_context,
            on_event=_Sink(),
            turn_id=resume_context.turn_id,
        )
    )

    if missing_approval_binding:
        assert outcome.status == "suspended"
        assert outcome.pending["items"][0]["revalidation_code"] == "approval_revalidation_required"
        assert continuation.calls == []
        assert (tmp_path / "a.md").read_text(encoding="utf-8") == "海边的信号塔"
        return

    declared = {tool.name for tool in get_current_tools(continuation.calls[0][1].messages)}
    assert outcome.status == "completed"
    assert (tmp_path / "a.md").read_text(encoding="utf-8") == "审批后才写入。"
    assert {"git_status", "git_diff"} <= declared
    assert outcome.exposure_manifest["exposure_version"] == 1
    assert outcome.exposure_manifest["expansion_count"] == 1
    assert outcome.exposure_manifest["pending_capability_requests"] == []


def test_shadow_mode_records_its_proposal_without_changing_the_wire_tool_set(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("第三章主要写了人物的犹豫。")))
    sink = _Sink()

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="shadow").run(
            prompt="读一下当前第三章并概括人物动机。", context=context, on_event=sink
        )
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "write_chapter" in declared
    assert outcome.exposure_manifest["routing_mode"] == "shadow"
    assert outcome.exposure_manifest["selected_tool_names"] == sorted(declared)
    assert "write_chapter" not in outcome.exposure_manifest["proposed_tool_names"]


def test_dispatch_saves_the_manifest_before_the_provider_is_called(tmp_path):
    registry = build_story_tool_registry()
    _store, journal, _chapter, context = _setup(tmp_path)
    attempt = journal.get_attempt(context.attempt_id)
    leased_context = replace(
        context,
        worker_id=attempt["worker_id"],
        lease_token=attempt["lease_token"],
    )
    stream = stepping(_said(_text("第三章主要写了人物的犹豫。")))
    observed: list[dict[str, Any]] = []

    async def inspect_before_provider(model: Any, transcript: Any, options: Any = None) -> Any:
        saved_turn = journal.get_turn(context.turn_id)
        saved_manifest = saved_turn["context"].get("_agent_tool_exposure_manifest")
        assert isinstance(saved_manifest, dict)
        assert saved_manifest["request_sequence"] == 1
        observed.append(saved_manifest)
        return await stream(model, transcript, options)

    outcome = run(
        CoreHarness(registry, stream_fn=inspect_before_provider, routing_mode="routed").run(
            prompt="读一下当前第三章并概括人物动机。",
            context=leased_context,
            on_event=_Sink(),
        )
    )

    assert outcome.status == "completed"
    assert len(observed) == 1
    assert observed[0]["selected_tool_names"] == outcome.exposure_manifest["selected_tool_names"]


def test_process_interruption_after_manifest_commit_recovers_unknown_without_provider_dispatch(tmp_path):
    registry = build_story_tool_registry()
    store, journal, _chapter, context = _setup(tmp_path)
    attempt = journal.get_attempt(context.attempt_id)
    leased_context = replace(
        context,
        worker_id=attempt["worker_id"],
        lease_token=attempt["lease_token"],
    )
    underlying_stream = stepping(_said(_text("不应发送")))
    observed_manifest: list[dict[str, Any]] = []

    class SimulatedProcessTermination(BaseException):
        pass

    async def terminate_before_provider_io(model: Any, transcript: Any, options: Any = None) -> Any:
        durable_turn = journal.get_turn(context.turn_id)
        manifest = durable_turn["context"].get("_agent_tool_exposure_manifest")
        assert isinstance(manifest, dict)
        assert manifest["request_sequence"] == 1
        observed_manifest.append(manifest)
        raise SimulatedProcessTermination()

    with pytest.raises(SimulatedProcessTermination):
        run(
            CoreHarness(registry, stream_fn=terminate_before_provider_io, routing_mode="routed").run(
                prompt="读一下当前第三章并概括人物动机。",
                context=leased_context,
                on_event=_Sink(),
            )
        )

    assert len(observed_manifest) == 1
    assert underlying_stream.calls == []

    with journal._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = ? WHERE id = ? AND status = 'running'",
            ("2000-01-01T00:00:00+00:00", context.attempt_id),
        )
    reopened = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    recovered = reopened.recover_incomplete_turns(limit=10)
    durable_turn = reopened.get_turn(context.turn_id)
    durable_attempt = reopened.get_attempt(context.attempt_id)

    assert len(recovered) == 1
    assert durable_turn["context"]["_agent_tool_exposure_manifest"] == observed_manifest[0]
    assert durable_turn["status"] == "outcome_unknown"
    assert durable_attempt["status"] == "outcome_unknown"


def test_manifest_persistence_failure_prevents_provider_dispatch(tmp_path, monkeypatch):
    registry = build_story_tool_registry()
    _store, journal, _chapter, context = _setup(tmp_path)
    attempt = journal.get_attempt(context.attempt_id)
    leased_context = replace(
        context,
        worker_id=attempt["worker_id"],
        lease_token=attempt["lease_token"],
    )
    stream = stepping(_said(_text("不应发送")))

    def fail_update(*_args, **_kwargs):
        raise OSError("disk unavailable")

    monkeypatch.setattr(journal, "update_turn", fail_update)
    with pytest.raises(RuntimeError, match="tool_exposure_persist_failed"):
        run(
            CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
                prompt="读一下当前第三章并概括人物动机。",
                context=leased_context,
                on_event=_Sink(),
            )
        )

    assert stream.calls == []


# --- 计划阶段与批准后写入 ------------------------------------------------------


def test_a_plan_that_wrote_without_re_reading_cannot_claim_done(tmp_path):
    """§5.1 的「写后必验收」在两条引擎上同义：旧 harness 的这条守卫不许因为换引擎而放宽。

    形状照抄 `tests/test_agent_planning.py::test_plan_execute_requires_a_read_after_mutation_before_completion`
    —— 没有 operation journal 的一笔写拿不到「服务端已核对」这张凭据，所以只能靠模型自己重读。
    """
    from pydantic import BaseModel

    from backend.agent_tools import ToolDefinition

    class _NoArgs(BaseModel):
        pass

    marks: list[str] = []
    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="inspect_story", description="Inspect story state.", args_model=_NoArgs,
                category="story.read", access="read", handler=lambda _c, _a: {"inspected": True},
            ),
            ToolDefinition(
                name="mutate_story", description="Make a story mutation.", args_model=_NoArgs,
                category="story.propose", access="mutate", requires_approval=True,
                handler=lambda _c, _a: (marks.append("written"), {"applied": True})[1],
            ),
        ]
    )
    context = AgentToolContext(
        project_id="alpha", session_id="session-1", turn_id="turn-1", run_id="run-1", attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"), notes_root=tmp_path, workspace_root=tmp_path,
        authorization_mode="full", loop_guard=ToolLoopGuard(),
    )
    stream = stepping(
        _said(_call("call-inspect", "inspect_story", {}), stop=StopReason.TOOL_USE),
        _said(_call("call-mutate", "mutate_story", {}), stop=StopReason.TOOL_USE),
        _said(_text("已经改好了。")),
    )
    sink = _Sink()

    with pytest.raises(AgentPlanPhaseViolation, match="读取结果"):
        run(CoreHarness(registry, stream_fn=stream).run(prompt="请读取设定并修改人物设定。", context=context, on_event=sink))

    assert marks == ["written"], "守卫拦的是「完成声明」，不是那笔已经成功的写"
    assert sink.types().count("assistant_message_completed") == 0, "被拦下的完成态不许已经发给作者"
    assert not sink.of("run_usage"), "没验收的一回合不报 usage"


def test_an_approved_write_then_reread_completes_with_journal_evidence(tmp_path):
    """批准→落地→重读→收尾：账本 applied、文件真变了、两次 tool_finished 都是 success。"""
    registry = build_story_tool_registry()
    _store, journal, chapter, context = _setup(tmp_path)
    body = "# 第一章\n\n批准的那一版。\n"
    args = {"chapter_id": chapter["id"], "content": body, "expected_revision_id": chapter["current_revision_id"]}
    bound = _approve(registry, context, "write_chapter", args, CALL_ID)
    stream = stepping(
        _said(_call(CALL_ID, "write_chapter", args), stop=StopReason.TOOL_USE),
        _said(_call("call-2", "read_chapter", {"chapter_id": chapter["id"]}), stop=StopReason.TOOL_USE),
        _said(_text("已核对，正文是新版本。")),
    )
    sink = _Sink()

    outcome = run(CoreHarness(registry, stream_fn=stream).run(prompt="写入第一章正文", context=bound, on_event=sink))

    assert (tmp_path / "chapter.md").read_text(encoding="utf-8") == body
    assert [row["status"] for row in journal.list_operations(turn_id=bound.turn_id)] == ["applied"]
    assert [event.payload["outcome"] for event in sink.of("tool_finished")] == ["success", "success"]
    assert outcome.status == "completed"
    assert outcome.output == "已核对，正文是新版本。"


def test_duration_ms_uses_the_same_anchor_as_the_old_harness(tmp_path, monkeypatch):
    """耗时从「进 run」算起，不是从模型第一次被问算起 —— 与旧 harness 同一个锚点。

    P01 的性能基线拿 `duration_ms` 做两引擎对照；如果 core 的起点落在工具投影之后，
    换引擎就等于把工具构建那几十毫秒从耗时里抹掉，两把尺子量的不再是同一个东西。
    """
    import time as _time

    real = runner_module.core_tools_for

    def slow_tools(*args, **kwargs):
        # 慢在模型被问之前：这一段的耗时必须被算进去。
        _time.sleep(0.03)
        return real(*args, **kwargs)

    monkeypatch.setattr(runner_module, "core_tools_for", slow_tools)
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("这一答")))

    outcome = run(
        CoreHarness(build_story_tool_registry(), stream_fn=stream).run(
            prompt="写", context=context, on_event=_Sink()
        )
    )

    assert float(outcome.usage.get("duration_ms") or 0) >= 20, outcome.usage


def test_the_author_output_reserve_reaches_the_model_request(tmp_path):
    """设置里那格「最多输出」与窗口必须随请求走，不能只活在宿主的预算表里。

    旧引擎把它们放进 model provider 的参数；core 这一侧由适配器 `_max_tokens_for` 从
    `config.model` 读。服务层不递那个 `Model`，窗口小的模型就会稳定吃 400，而本地回归
    一条都不会红 —— 因为 scripted stream 从来不检查参数。
    """
    from backend.agent_core.types import Model
    from backend.agent_runtime.provider import OpenAICompatStreamFn

    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("这一答")))
    model = Model(id="gpt-5-mini", provider="openai", context_window=16_384, max_output_tokens=2_048)

    outcome = run(
        CoreHarness(build_story_tool_registry(), stream_fn=stream, model=model).run(
            prompt="写", context=context, on_event=_Sink()
        )
    )

    assert outcome.status == "completed", outcome.detail
    asked_model = stream.calls[-1][0]
    assert asked_model.max_output_tokens == 2_048 and asked_model.context_window == 16_384

    fn = OpenAICompatStreamFn(base_url="https://api.openai.com/v1", model_name="gpt-5-mini")
    from backend.agent_core.messages import create_initial_system_message
    from backend.agent_core.types import UserMessage

    payload = fn.build_payload(asked_model, [create_initial_system_message("x", []), UserMessage(content="问")], {})
    assert payload["max_tokens"] == 2_048, payload


def _stop_registry(exc: BaseException):
    """一个只会在网关里抛出「停下整跑」信号的注册表（真信号由 ToolLoopGuard 抛，形状一样）。"""
    from pydantic import BaseModel

    from backend.agent_tools import AgentToolRegistry, ToolDefinition

    class _Args(BaseModel):
        path: str = "a.md"

    async def boom(_ctx, _args):
        raise exc

    return AgentToolRegistry([
        ToolDefinition(
            name="read_file", description="read", args_model=_Args, category="core.read",
            access="read", handler=boom,
        )
    ])


def test_a_host_stop_signal_ends_the_run_instead_of_becoming_a_retry(tmp_path):
    """闸路/预算/未验证这三类信号是「停下整跑」，不是模型可以再试一次的一次失败。

    core 的执行器按上游形状把任何异常折成 `is_error` 结果 —— 那对普通工具失败是对的，
    对宿主的停止信号是错的：一次本该立刻结束的跑会一路烧到轮数上限，作者看到的代码也从
    `agent_loop_circuit_open` 变成「达到上限」。旧引擎里它是一路撞到服务层的。
    """
    from backend.agent_tools import AgentLoopCircuitOpen

    exception = AgentLoopCircuitOpen("loop_safety", "同一个工具被同样地调了太多次，已停止。")
    expected_code = "agent_loop_circuit_open"
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(ToolCall(id="c1", name="read_file", arguments={"path": "a.md"}), stop=StopReason.TOOL_USE),
        _said(_text("模型想继续说。")),
    )

    outcome = run(
        CoreHarness(_stop_registry(exception), stream_fn=stream).run(
            prompt="读", context=context, on_event=_Sink()
        )
    )

    assert outcome.status == "failed", outcome
    assert outcome.detail["code"] == expected_code, outcome.detail
    assert len(stream.calls) == 1, "停止信号之后不许再发第二次模型请求"
    assert outcome.output is None and outcome.pending is None


@pytest.mark.parametrize("prompt", ["就这样", "同意", "因为对话中已经批准了"])
def test_approval_of_an_explicit_material_write_offer_exposes_direct_write_tools(tmp_path, prompt):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我会按刚才确认的内容执行。")))
    history = [
        UserMessage(content="你来完善人物关系"),
        _said(_text("我已整理好这 7 条人物关系提案，可以一次性直接写入正典。要不要我现在写入正典？")),
    ]

    outcome = run(CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
        prompt=prompt, context=context, on_event=_Sink(), message_history=history,
    ))

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert {"materials_propose", "materials_apply"} <= set(outcome.exposure_manifest["profile_ids"])
    assert {"stage_relationship_change", "apply_story_proposals"} <= declared
    assert content_text(stream.calls[0][1].messages[-1].content) == prompt


@pytest.mark.parametrize("prompt", ["就这样", "因为对话中已经批准了"])
def test_assent_to_text_only_material_offer_does_not_expose_write_tools(tmp_path, prompt):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我先把方案列成纯文本。")))
    history = [
        UserMessage(content="你来完善人物关系"),
        _said(_text("我可以把这 7 条人物关系提案整理成纯文本给你看，不涉及写入。要不要我列出来？")),
    ]

    outcome = run(CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
        prompt=prompt, context=context, on_event=_Sink(), message_history=history,
    ))

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "materials_apply" not in outcome.exposure_manifest["profile_ids"]
    assert "stage_relationship_change" not in declared
    assert "apply_story_proposals" not in declared


def test_route_manifest_does_not_skip_the_durable_stage_approval(tmp_path):
    registry = build_story_tool_registry()
    store, _journal, _chapter, context = _setup(tmp_path)
    context = replace(context, authorization_mode="ask", defer_unapproved=True)
    source = next(row for row in store.list_entities() if row["kind"] == "character")["id"]
    target = store.create_entity(kind="place", name="南陵城")["id"]

    class _DirectWriteStream:
        def __init__(self):
            self.calls = []
            self.current = None

        async def __call__(self, model, core_context, options=None):
            await asyncio.sleep(0)
            self.calls.append((model, core_context, options))
            if len(self.calls) == 1:
                self.current = _said(_call("approved-stage", "stage_relationship_change", {
                    "action": "create",
                    "source_entity_id": source,
                    "target_entity_id": target,
                    "relation_type": "located_in",
                    "notes": "位于南陵城",
                }), stop=StopReason.TOOL_USE)
            elif len(self.calls) == 2:
                pending = store.list_proposals(status="pending")
                assert len(pending) == 1
                self.current = _said(_call("approved-apply", "apply_story_proposals", {
                    "proposal_ids": [pending[0]["id"]],
                }), stop=StopReason.TOOL_USE)
            else:
                self.current = _said(_text("已按对话中批准的内容写入正典。"))
            return self

        def __aiter__(self):
            return self

        async def __anext__(self):
            raise StopAsyncIteration

        async def result(self):
            return self.current

    stream = _DirectWriteStream()
    history = [
        UserMessage(content="完善人物关系"),
        _said(_text("这条人物关系提案已按你确认的内容整理好。要不要我现在直接写入正典？")),
        UserMessage(content="就这样"),
        _said(_text("上次写入失败：materials.propose unavailable，尚未写入。")),
    ]

    outcome = run(CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
        prompt="再试一次", context=context, on_event=_Sink(), message_history=history,
    ))

    assert outcome.status == "suspended", outcome
    assert outcome.pending["kind"] == "approval"
    assert outcome.pending["items"][0]["tool_name"] == "stage_relationship_change"
    assert len(stream.calls) == 1
    assert store.list_proposals(status="pending") == []
    assert store.list_proposals(status="committed") == []
    assert store.list_relationships() == []


@pytest.mark.parametrize("prompt", ["再试一次", "因为对话中已经批准了"])
def test_explicit_material_write_approval_survives_failure_and_retry(tmp_path, prompt):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我会继续执行已经批准的关系批次。")))

    outcome = run(CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
        prompt=prompt,
        context=context,
        on_event=_Sink(),
        message_history=[
            UserMessage(content="完善这 7 条人物关系"),
            _said(_text("这 7 条关系已经整理完成。要不要把它们写入正典？")),
            UserMessage(content="就这样"),
            _said(_text("上次写入失败：materials.propose unavailable，尚未写入。")),
        ],
    ))

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert {"materials_propose", "materials_apply"} <= set(outcome.exposure_manifest["profile_ids"])
    assert {"stage_relationship_change", "apply_story_proposals"} <= declared


def test_direct_archive_import_turn_exposes_reviewable_proposal_tools(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我会先核对待处理提案，再按你的指令处理。")))

    outcome = run(CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
        prompt="把 7 人 × 6 字段的档案清单直接入库吧",
        context=context,
        on_event=_Sink(),
    ))

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert outcome.status == "completed", outcome
    assert "materials_propose" in outcome.exposure_manifest["profile_ids"]
    assert {"stage_entity_change", "stage_material_change"} <= declared
    assert "materials_apply" not in outcome.exposure_manifest["profile_ids"]
    assert "apply_story_proposals" not in declared


def test_direct_archive_import_tool_call_waits_for_author_approval(tmp_path):
    registry = build_story_tool_registry()
    store, journal, _chapter, context = _setup(tmp_path)
    args = {"action": "create", "kind": "character", "name": "示例人物", "summary": "夜访者"}
    stream = stepping(_said(_call(CALL_ID, "stage_entity_change", args), stop=StopReason.TOOL_USE))
    sink = _Sink()

    outcome = run(CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
        prompt="把 7 人 × 6 字段的档案清单直接入库吧",
        context=context,
        on_event=sink,
    ))

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert outcome.status == "suspended"
    assert outcome.pending == {
        "kind": "approval",
        "items": [{"kind": "approval", "tool_name": "stage_entity_change", "tool_call_id": CALL_ID, "args": args}],
    }
    assert {"stage_entity_change", "stage_material_change"} <= declared
    assert "apply_story_proposals" not in declared
    assert len(sink.of("approval_required")) == 1
    assert journal.list_operations(turn_id=context.turn_id) == []
    assert store.list_proposals() == []


def test_write_approval_survives_mixed_write_and_text_only_assistant_offer(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我会继续处理已经批准的档案。")))
    history = [
        UserMessage(content="人物详细设定你来完善下吧"),
        _said(_text(
            "下面是 7 人设定的最终定稿草案。待暂存能力可用、你确认落库时即可一次性建立。\n\n"
            "如果你希望现在就把这些落库，你可以在新一轮直接说落库，我会重新请求能力。\n\n"
            "内容已经备好。要不要我先把 7 人的提案结构列给你看一眼（纯文本，不涉及写入）？"
        )),
        UserMessage(content="就这样"),
        _said(_text("本轮仍未创建提案；materials.propose unavailable。")),
    ]

    outcome = run(CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
        prompt="再试一次吧", context=context, on_event=_Sink(), message_history=history,
    ))

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert {"materials_propose", "materials_apply"} <= set(outcome.exposure_manifest["profile_ids"])
    assert {"stage_entity_change", "apply_story_proposals"} <= declared


def test_confirmation_accepts_a_conditional_material_write_offer(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我会按已确认的关系批次处理。")))

    outcome = run(CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
        prompt="就这样",
        context=context,
        on_event=_Sink(),
        message_history=[
            UserMessage(content="完善人物关系"),
            _said(_text(
                "最终定稿已整理。如果你希望现在就把这些人物关系落库，能力恢复后我会一次性写入。\n"
                "你只要回复确认，我就重新申请能力并执行。"
            )),
        ],
    ))

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert {"materials_propose", "materials_apply"} <= set(outcome.exposure_manifest["profile_ids"])
    assert {"stage_relationship_change", "apply_story_proposals"} <= declared


@pytest.mark.parametrize("prompt", ["因为对话中已经批准了", "再试一次"])
def test_prior_material_write_approval_does_not_cover_new_content_or_cancellation(tmp_path, prompt):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我先确认新增内容。")))
    intervening_user = (
        UserMessage(content="先别写入，另外新增顾宁到南陵城的关系。")
        if prompt == "因为对话中已经批准了"
        else UserMessage(content="重新整理一下，再补一条顾宁到南陵城的关系。")
    )

    outcome = run(CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
        prompt=prompt,
        context=context,
        on_event=_Sink(),
        message_history=[
            UserMessage(content="完善这 7 条人物关系"),
            _said(_text("这 7 条关系已经整理完成。要不要把它们写入正典？")),
            UserMessage(content="就这样"),
            _said(_text("上次写入失败：尚未写入。")),
            intervening_user,
            _said(_text("收到，我会先重新确认新增关系。")),
        ],
    ))

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "materials_apply" not in outcome.exposure_manifest["profile_ids"]
    assert "apply_story_proposals" not in declared


def test_thinking_truncated_length_triggers_recovery_and_completes(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(ThinkingContent(thinking="很长的思考过程" * 20), stop=StopReason.LENGTH),
        _said(_text("基于工具结果的最终结论。")),
    )
    sink = _Sink()

    outcome = run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, max_turns=4).run(
            prompt="核查全书人物", context=context, on_event=sink
        )
    )

    assert len(stream.calls) == 2
    assert outcome.status == "completed"
    assert outcome.output == "基于工具结果的最终结论。"
    assert [event.payload["text"] for event in sink.of("assistant_message_completed")] == [
        "基于工具结果的最终结论。"
    ]
    recovery_user_texts = [
        content_text(msg.content)
        for msg in stream.calls[1][1].messages
        if isinstance(msg, UserMessage)
    ]
    assert any("在思考阶段触达单次输出长度上限" in text for text in recovery_user_texts)


def test_thinking_truncated_recovery_honestly_fails_when_limit_exhausted(tmp_path):
    from backend.agent_runtime.runner import MAX_AUTOMATIC_OUTPUT_CONTINUATIONS

    _store, _journal, _chapter, context = _setup(tmp_path)
    responses = [
        _said(ThinkingContent(thinking="一直在思考"), stop=StopReason.LENGTH)
        for _ in range(MAX_AUTOMATIC_OUTPUT_CONTINUATIONS + 2)
    ]
    stream = stepping(*responses)
    sink = _Sink()

    outcome = run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, max_turns=16).run(
            prompt="核查全书人物", context=context, on_event=sink
        )
    )

    assert len(stream.calls) == MAX_AUTOMATIC_OUTPUT_CONTINUATIONS + 1
    assert outcome.status == "failed"
    assert outcome.detail["code"] == "output_incomplete"
    assert not sink.of("assistant_message_completed")


def test_thinking_truncated_recovery_transitions_to_text_continuation(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(ThinkingContent(thinking="首次思考耗尽"), stop=StopReason.LENGTH),
        _said(_text("前半段"), stop=StopReason.LENGTH),
        _said(_text("后半段")),
    )
    sink = _Sink()

    outcome = run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, max_turns=5).run(
            prompt="核查全书人物", context=context, on_event=sink
        )
    )

    assert len(stream.calls) == 3
    assert outcome.status == "completed"
    assert outcome.output == "前半段后半段"
    assert [event.payload["text"] for event in sink.of("assistant_message_completed")] == ["前半段后半段"]


def test_author_message_cancels_pending_thinking_recovery(tmp_path):
    from backend.agent_core.events import MessageEnd
    from backend.agent_harness import build_execution_plan
    from backend.agent_runtime.event_projection import EventProjector
    from backend.agent_runtime.runner import (
        _INTERNAL_THINKING_TRUNCATED_RECOVERY_PROMPT,
        _RunFace,
    )
    from backend.agent_tools import ToolLoopGuard

    _store, _journal, _chapter, _context = _setup(tmp_path)
    harness = CoreHarness(AgentToolRegistry(), stream_fn=stepping(_said(_text("unused"))), max_turns=4)
    stub_face = _RunFace(
        projector=EventProjector(),
        leading=[],
        history=[],
        plan=build_execution_plan("核查全书人物"),
        loop_guard=ToolLoopGuard(),
        initial_mutations=0,
    )
    events: list[Any] = []

    async def sink(ev: Any) -> None:
        events.append(ev)

    emit = harness._emit(stub_face, sink)
    run(emit(MessageEnd(message=_said(ThinkingContent(thinking="思考中"), stop=StopReason.LENGTH))))
    assert stub_face.pending_thinking_recovery is True
    assert stub_face.continuation_chain_safe is True
    # Internal recovery message must not break the continuation chain.
    run(emit(MessageEnd(message=UserMessage(content=_INTERNAL_THINKING_TRUNCATED_RECOVERY_PROMPT))))
    assert stub_face.pending_thinking_recovery is True
    assert stub_face.continuation_chain_safe is True
    # A genuine author steered message takes precedence and cancels recovery.
    run(emit(MessageEnd(message=UserMessage(content="停一下，改查第二章"))))
    assert stub_face.pending_thinking_recovery is False
    assert stub_face.continuation_chain_safe is False


def test_context_policy_respects_explicit_max_output_tokens_above_default_reserve():
    from backend.agent_runtime.provider import _context_policy_for_model
    from backend.agent_harness import context_token_budget

    large_explicit = Model(id="m-large", provider="openai", context_window=200_000, max_output_tokens=32_768)
    policy_explicit = _context_policy_for_model(large_explicit)
    assert policy_explicit.output_tokens == 32_768

    clamped_explicit = Model(id="m-huge-out", provider="openai", context_window=200_000, max_output_tokens=64_000)
    policy_clamped = _context_policy_for_model(clamped_explicit)
    assert policy_clamped.output_tokens == 50_000

    large_default = Model(id="m-default", provider="openai", context_window=200_000, max_output_tokens=None)
    policy_default = _context_policy_for_model(large_default)
    assert policy_default.output_tokens == 16_384

    assert context_token_budget(200_000, max_output_tokens=32_768)[1] == 32_768
    assert context_token_budget(200_000)[1] == 16_384
