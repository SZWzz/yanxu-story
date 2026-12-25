"""Bounded automatic retry for transient provider stream disconnects."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from backend.agent_core.cancellation import CancellationToken
from backend.agent_core.types import (
    AssistantMessage,
    Model,
    StopReason,
    TextContent,
    ThinkingContent,
    ToolCall,
    Usage,
)
from backend.agent_harness import HarnessEvent
from backend.agent_runtime import runner as runner_module
from backend.agent_runtime.runner import CoreHarness
from backend.agent_tools import AgentToolContext, AgentToolRegistry
from backend.story_state import StoryStateStore


def _run(coro: Any) -> Any:
    async def guard() -> Any:
        return await asyncio.wait_for(coro, timeout=5)

    return asyncio.run(guard())


class _Sink:
    def __init__(self) -> None:
        self.events: list[HarnessEvent] = []

    async def __call__(self, event: HarnessEvent) -> None:
        self.events.append(event)

    def of(self, name: str) -> list[HarnessEvent]:
        return [event for event in self.events if event.type == name]


def _setup(tmp_path) -> AgentToolContext:
    from backend.agent_store import AgentStore

    store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="disc-retry", prompt="检查资料")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    return AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        context_snapshot={"scope": "author"},
        authorization_mode="ask",
        operation_journal=journal,
    )


def _msg(
    *blocks: Any,
    stop: StopReason = StopReason.STOP,
    error: str | None = None,
) -> AssistantMessage:
    return AssistantMessage(
        content=list(blocks),
        stop_reason=stop,
        usage=Usage(),
        error_message=error,
    )


class _FakeStream:
    def __init__(
        self,
        final: AssistantMessage,
        frames: list[dict[str, Any]],
        *,
        diagnostics: dict[str, Any] | None = None,
    ) -> None:
        self._final = final
        self._frames = list(frames)
        self.transport_diagnostics = dict(diagnostics or {})

    def __aiter__(self):
        async def iterate():
            for frame in self._frames:
                await asyncio.sleep(0)
                yield frame

        return iterate()

    async def result(self) -> AssistantMessage:
        return self._final


class _SequencedStreamFn:
    def __init__(self, *streams: _FakeStream, on_call: Any = None) -> None:
        self._streams = list(streams)
        self._on_call = on_call
        self.calls = 0

    def __call__(self, _model: Any, _context: Any, _options: Any) -> _FakeStream:
        self.calls += 1
        if self._on_call is not None:
            self._on_call(self.calls)
        index = min(self.calls - 1, len(self._streams) - 1)
        return self._streams[index]


def _eof_stream(
    *,
    thinking: str = "",
    text: str = "",
    tool_call: bool = False,
) -> _FakeStream:
    frames: list[dict[str, Any]] = []
    blocks: list[Any] = []
    if thinking or text or tool_call:
        frames.append({"type": "start", "partial": _msg(stop=StopReason.PENDING)})
    if thinking:
        blocks.append(ThinkingContent(thinking=thinking))
        frames.append({
            "type": "thinking_delta",
            "thinking_delta": thinking,
            "partial": _msg(*blocks, stop=StopReason.PENDING),
        })
    if text:
        blocks.append(TextContent(text=text))
        frames.append({
            "type": "text_delta",
            "text_delta": text,
            "partial": _msg(*blocks, stop=StopReason.PENDING),
        })
    if tool_call:
        blocks.append(ToolCall(id="call-1", name="get_story_project", arguments={}))
        frames.append({
            "type": "toolcall_delta",
            "toolcall_delta": "",
            "partial": _msg(*blocks, stop=StopReason.PENDING),
        })
    frames.append({"type": "error"})
    return _FakeStream(
        _msg(
            *blocks,
            stop=StopReason.ERROR,
            error="provider_failed: 模型服务没说完就收线了（provider stream ended without a terminal frame (EOF)）",
        ),
        frames,
        diagnostics={
            "schema_version": 1,
            "http_status": 200,
            "content_type": "text/event-stream",
            "close_reason": "eof",
            "done_seen": False,
            "frames_received": 15 if thinking else 1,
            "sse_bytes_received": 3776 if thinking else 243,
            "thinking_chars": len(thinking),
            "text_chars": len(text),
            "elapsed_ms": 6183,
            "upstream_request_ids": {"x-trace-id": "trace-eof-1", "cf-ray": "ray-eof-1"},
        },
    )


def _ok_stream(output: str = "已完成。") -> _FakeStream:
    final = _msg(TextContent(text=output), stop=StopReason.STOP)
    return _FakeStream(
        final,
        [
            {"type": "start", "partial": _msg(stop=StopReason.PENDING)},
            {"type": "text_delta", "text_delta": output, "partial": _msg(TextContent(text=output), stop=StopReason.PENDING)},
            {"type": "done"},
        ],
        diagnostics={
            "schema_version": 1,
            "http_status": 200,
            "content_type": "text/event-stream",
            "close_reason": "terminal",
            "done_seen": True,
            "frames_received": 3,
            "text_chars": len(output),
            "elapsed_ms": 1200,
        },
    )


def _model() -> Model:
    return Model(id="deepseek/deepseek-v4.1-flash", provider="command-code", context_window=1_000_000, max_output_tokens=256)


@pytest.fixture(autouse=True)
def _zero_backoff(monkeypatch):
    monkeypatch.setattr(runner_module, "DISCONNECT_RETRY_DELAYS_SECONDS", (0.0, 0.0))


def test_pre_content_eof_retries_and_succeeds(tmp_path):
    context = _setup(tmp_path)
    stream = _SequencedStreamFn(_eof_stream(), _ok_stream("恢复成功。"))
    sink = _Sink()

    outcome = _run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, model=_model()).run(
            prompt="检查资料", context=context, on_event=sink
        )
    )

    assert outcome.status == "completed"
    assert outcome.output == "恢复成功。"
    assert stream.calls == 2
    retries = sink.of("provider_stream_retry")
    assert len(retries) == 1
    assert retries[0].status == "retrying"
    assert retries[0].payload["reason"] == "eof"
    assert retries[0].payload["retry_count"] == 1
    assert retries[0].payload["request_ordinal"] == 1
    assert retries[0].payload["next_request_ordinal"] == 2
    assert retries[0].payload["upstream_request_ids"] == {"x-trace-id": "trace-eof-1", "cf-ray": "ray-eof-1"}
    diags = sink.of("provider_stream_diagnostics")
    assert [d.payload["request_ordinal"] for d in diags] == [1, 2]
    assert [d.payload["close_reason"] for d in diags] == ["eof", "terminal"]


def test_thinking_only_eof_retries_and_succeeds_without_duplicate_start(tmp_path):
    context = _setup(tmp_path)
    stream = _SequencedStreamFn(_eof_stream(thinking="Let's check"), _ok_stream("思考后重试成功。"))
    sink = _Sink()

    outcome = _run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, model=_model()).run(
            prompt="检查资料", context=context, on_event=sink
        )
    )

    assert outcome.status == "completed"
    assert outcome.output == "思考后重试成功。"
    assert stream.calls == 2
    assert len(sink.of("provider_stream_retry")) == 1
    assert len(sink.of("assistant_message_completed")) == 1


@pytest.mark.parametrize(
    "error_message",
    [
        "provider_unavailable: 模型服务连接失败（provider stream interrupted: RemoteDisconnected: Remote end closed connection without response）",
        "provider_unavailable: 模型服务连接失败（provider stream interrupted: ConnectionResetError: reset）",
    ],
)
def test_transient_transport_disconnect_retries_and_succeeds(tmp_path, error_message):
    context = _setup(tmp_path)
    dropped = _FakeStream(
        _msg(stop=StopReason.ERROR, error=error_message),
        [{"type": "error"}],
        diagnostics={"schema_version": 1, "close_reason": "transport_error", "done_seen": False, "frames_received": 0},
    )
    stream = _SequencedStreamFn(dropped, _ok_stream("断联后重连成功。"))
    sink = _Sink()

    outcome = _run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, model=_model()).run(
            prompt="检查文风", context=context, on_event=sink
        )
    )

    assert outcome.status == "completed"
    assert outcome.output == "断联后重连成功。"
    assert stream.calls == 2
    assert sink.of("provider_stream_retry")[0].payload["reason"] == "transport_disconnect"


@pytest.mark.parametrize(
    "failing_stream",
    [
        _eof_stream(text="已经说出半句"),
        _eof_stream(tool_call=True),
        _FakeStream(
            _msg(stop=StopReason.ERROR, error="provider_unavailable: ConnectionRefusedError: [Errno 61] Connection refused"),
            [{"type": "error"}],
            diagnostics={"schema_version": 1, "close_reason": "transport_error"},
        ),
        _FakeStream(
            _msg(stop=StopReason.ERROR, error="provider_timeout: timed out"),
            [{"type": "error"}],
            diagnostics={"schema_version": 1, "close_reason": "timeout"},
        ),
        _FakeStream(
            _msg(stop=StopReason.ERROR, error="provider_failed: HTTP 503"),
            [{"type": "error"}],
            diagnostics={"schema_version": 1, "close_reason": "http_error", "http_status": 503},
        ),
        _FakeStream(
            _msg(stop=StopReason.ABORTED, error="cancelled"),
            [{"type": "error"}],
            diagnostics={"schema_version": 1, "close_reason": "cancelled"},
        ),
    ],
)
def test_non_retryable_or_visible_output_failures_do_not_retry(tmp_path, failing_stream):
    context = _setup(tmp_path)
    stream = _SequencedStreamFn(failing_stream, _ok_stream("不该被调用"))
    sink = _Sink()

    outcome = _run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, model=_model()).run(
            prompt="检查资料", context=context, on_event=sink
        )
    )

    assert outcome.status in {"failed", "canceled"}
    assert stream.calls == 1
    assert not sink.of("provider_stream_retry")


def test_disconnect_retry_is_bounded_and_surfaces_final_error(tmp_path):
    context = _setup(tmp_path)
    stream = _SequencedStreamFn(_eof_stream(), _eof_stream(), _eof_stream(), _ok_stream("不该到达"))
    sink = _Sink()

    outcome = _run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, model=_model()).run(
            prompt="检查资料", context=context, on_event=sink
        )
    )

    assert outcome.status == "failed"
    assert stream.calls == 3  # 1 initial + 2 retries
    assert len(sink.of("provider_stream_retry")) == 2
    assert [d.payload["request_ordinal"] for d in sink.of("provider_stream_diagnostics")] == [1, 2, 3]


def test_disconnect_retry_respects_dispatch_guard_refusal(tmp_path):
    context = _setup(tmp_path)
    checks = 0

    def guard() -> str:
        nonlocal checks
        checks += 1
        return "" if checks == 1 else "child-budget-exhausted: no remaining requests"

    stream = _SequencedStreamFn(_eof_stream(), _ok_stream("不该被调用"))
    sink = _Sink()

    outcome = _run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, model=_model(), dispatch_guard=guard).run(
            prompt="检查资料", context=context, on_event=sink
        )
    )

    assert outcome.status == "failed"
    assert stream.calls == 1
    assert not sink.of("provider_stream_retry")
    assert any(
        event.status == "dispatch_refused" and event.payload.get("reason") == "retry_dispatch_refused"
        for event in sink.of("request_budget")
    )


def test_disconnect_retry_stops_when_cancelled(tmp_path):
    context = _setup(tmp_path)
    token = CancellationToken("run-1")

    def on_call(call_index: int) -> None:
        if call_index == 1:
            token.cancel("作者停止")

    stream = _SequencedStreamFn(_eof_stream(), _ok_stream("不该被调用"), on_call=on_call)
    sink = _Sink()

    outcome = _run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, model=_model()).run(
            prompt="检查资料", context=context, on_event=sink, cancellation_token=token
        )
    )

    assert outcome.status in {"failed", "canceled"}
    assert stream.calls == 1
    assert not sink.of("provider_stream_retry")


def test_disconnect_retry_reserves_distinct_dispatch_meter_identity(tmp_path):
    context = _setup(tmp_path)
    reserved: list[str] = []
    settled: list[str] = []

    class _Meter:
        async def reserve(self, *, dispatch_identity: str, request_instance: str) -> str:
            reserved.append(dispatch_identity)
            return dispatch_identity

        async def settle(self, reservation: Any) -> None:
            settled.append(str(reservation))

        async def unknown(self, reservation: Any, reason: str) -> None:
            raise AssertionError(f"unexpected unknown: {reservation} {reason}")

    stream = _SequencedStreamFn(_eof_stream(), _ok_stream("计量成功。"))
    sink = _Sink()

    outcome = _run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, model=_model(), dispatch_meter=_Meter()).run(
            prompt="检查资料", context=context, on_event=sink
        )
    )

    assert outcome.status == "completed"
    assert outcome.output == "计量成功。"
    assert stream.calls == 2
    assert len(reserved) == 2
    assert len(set(reserved)) == 2
    assert reserved[1].endswith(":disconnect:1")
    assert settled == reserved
