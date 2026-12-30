from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from backend.agent_context_policy import (
    DEFAULT_SOFT_COMPACTION_MAX_TOKENS,
    DEFAULT_SOFT_COMPACTION_MIN_WINDOW,
    DEFAULT_SOFT_COMPACTION_RATIO,
    ContextPolicyError,
    resolve_context_policy,
)
from backend.agent_core.messages import content_text
from backend.agent_core.types import (
    AssistantMessage,
    Model,
    StopReason,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)
from backend.agent_runtime.runner import CoreHarness, HarnessEvent
from backend.agent_service import AgentService
from backend.agent_tools import AgentToolContext, AgentToolRegistry
from backend.story_state import StoryStateStore
from core_script import core_script


def _run(coro):
    return asyncio.run(coro)


class _Sink:
    def __init__(self) -> None:
        self.events: list[HarnessEvent] = []

    async def __call__(self, event: HarnessEvent) -> None:
        self.events.append(event)

    def of(self, kind: str) -> list[HarnessEvent]:
        return [event for event in self.events if event.type == kind]


class _FrameStream:
    def __init__(self, final: AssistantMessage, frames: list[dict[str, Any]] | None = None) -> None:
        self._final = final
        self._frames = list(frames if frames is not None else [{"type": "done"}])

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for frame in self._frames:
            yield frame

    async def result(self) -> AssistantMessage:
        return self._final


class _SequencedStream:
    def __init__(self, *streams: _FrameStream) -> None:
        self._streams = list(streams)
        self.calls: list[list[Any]] = []

    def __call__(self, _model: Any, context: Any, _options: Any = None):
        self.calls.append(list(context.messages))
        return self._streams.pop(0)


def _assistant_reply(text: str = "", *, stop: StopReason = StopReason.STOP, error: str | None = None) -> AssistantMessage:
    return AssistantMessage(
        content=[TextContent(text=text)] if text else [],
        stop_reason=stop,
        error_message=error,
    )


def _tool_pair(call_id: str, name: str, text: str, *, details: Any = None) -> tuple[AssistantMessage, ToolResultMessage]:
    return (
        AssistantMessage(
            content=[ToolCall(id=call_id, name=name, arguments={"id": call_id})],
            stop_reason=StopReason.TOOL_USE,
        ),
        ToolResultMessage(
            tool_call_id=call_id,
            tool_name=name,
            content=[TextContent(text=text)],
            details=details,
        ),
    )


def _tool_context(tmp_path) -> AgentToolContext:
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    return AgentToolContext(
        project_id="alpha",
        session_id="sess-test",
        turn_id="turn-test",
        run_id="run-test",
        attempt_id="attempt-test",
        store=story_store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
    )


# ---------------------------------------------------------------------------
# 1. Soft proactive compaction threshold
# ---------------------------------------------------------------------------


def test_soft_compaction_threshold_windows_and_override():
    assert DEFAULT_SOFT_COMPACTION_MIN_WINDOW == 100_000
    assert DEFAULT_SOFT_COMPACTION_RATIO == 0.75
    assert DEFAULT_SOFT_COMPACTION_MAX_TOKENS == 140_000

    small = resolve_context_policy(4_096, output_tokens=1_024)
    assert small.effective_soft_threshold == small.trigger_threshold == 2_560
    assert small.needs_soft_compaction(2_560) is False
    assert small.needs_soft_compaction(2_561) is True

    below_min = resolve_context_policy(64_000, output_tokens=8_000)
    assert below_min.effective_soft_threshold == below_min.trigger_threshold

    medium = resolve_context_policy(128_000, output_tokens=16_384)
    assert medium.trigger_threshold == 111_104
    assert medium.effective_soft_threshold == 96_000
    assert medium.needs_soft_compaction(96_000) is False
    assert medium.needs_soft_compaction(96_001) is True
    assert medium.decide(100_000).needs_compaction is False

    large_200k = resolve_context_policy(200_000, output_tokens=16_384)
    assert large_200k.effective_soft_threshold == 140_000
    assert large_200k.needs_soft_compaction(140_000) is False
    assert large_200k.needs_soft_compaction(140_001) is True

    large_1m = resolve_context_policy(1_000_000, output_tokens=16_384)
    assert large_1m.trigger_threshold == 983_104
    assert large_1m.effective_soft_threshold == 140_000
    assert large_1m.decide(500_000).dispatch_allowed is True

    custom = resolve_context_policy(
        128_000,
        output_tokens=16_384,
        global_overrides={"soft_compaction_tokens": 50_000},
    )
    assert custom.effective_soft_threshold == 50_000
    assert custom.needs_soft_compaction(50_001) is True

    clamped = resolve_context_policy(
        128_000,
        output_tokens=16_384,
        global_overrides={"soft_compaction_tokens": 500_000},
    )
    assert clamped.effective_soft_threshold == clamped.trigger_threshold

    disabled = resolve_context_policy(
        128_000,
        output_tokens=16_384,
        global_overrides={"enabled": False},
    )
    assert disabled.effective_soft_threshold is None
    assert disabled.needs_soft_compaction(120_000) is False

    unknown = resolve_context_policy(None, output_tokens=16_384)
    assert unknown.effective_soft_threshold is None
    assert unknown.needs_soft_compaction(200_000) is False


@pytest.mark.parametrize("bad_value", [0, -100, True, "50000"])
def test_soft_compaction_override_validation_rejects_invalid_values(bad_value):
    with pytest.raises(ContextPolicyError, match="soft_compaction_tokens"):
        resolve_context_policy(
            128_000,
            output_tokens=16_384,
            global_overrides={"soft_compaction_tokens": bad_value},
        )


def test_soft_compaction_override_accepts_none():
    policy = resolve_context_policy(
        128_000,
        output_tokens=16_384,
        global_overrides={"soft_compaction_tokens": None},
    )
    assert policy.soft_compaction_tokens is None
    assert policy.effective_soft_threshold == 96_000


# ---------------------------------------------------------------------------
# 2. Lightweight in-memory micro-compaction
# ---------------------------------------------------------------------------


def test_microcompact_core_messages_folds_old_large_tool_results_and_preserves_pointers():
    from backend.agent_context_compaction import microcompact_core_messages

    old_body = (
        "开头锚点。"
        + "正文内容" * 800
        + "\nartifact_ref: art-12345 (use read_tool_output to inspect)\n"
        + "artifact_id: id-99999\n"
        + "结尾锚点。"
    )
    messages: list[Any] = [UserMessage(content="开始")]
    for idx in range(8):
        text = old_body if idx == 0 else f"tool-{idx}-" + ("资料" * 1_200)
        call, result = _tool_pair(f"call-{idx}", f"tool_{idx}", text, details={"seq": idx})
        messages.extend([call, result])

    original_snapshot = [
        (m.tool_call_id, m.tool_name, content_text(m.content))
        for m in messages
        if isinstance(m, ToolResultMessage)
    ]

    projected, stats = microcompact_core_messages(
        messages,
        keep_recent_tool_results=6,
        min_chars_to_fold=2_000,
        head_chars=400,
        tail_chars=200,
    )

    assert stats["applied"] is True
    assert stats["folded_count"] == 2
    assert stats["chars_saved"] > 2_000

    # Input list and ToolResultMessage objects must remain untouched.
    for idx, (call_id, tool_name, text) in enumerate(
        (m.tool_call_id, m.tool_name, content_text(m.content))
        for m in messages
        if isinstance(m, ToolResultMessage)
    ):
        assert (call_id, tool_name, text) == original_snapshot[idx]

    tool_results = [m for m in projected if isinstance(m, ToolResultMessage)]
    assert len(tool_results) == 8

    # First two are folded with header, pointers, preview, and intact IDs.
    first = tool_results[0]
    first_text = content_text(first.content)
    assert first.tool_call_id == "call-0"
    assert first.tool_name == "tool_0"
    assert first.details == {"seq": 0}
    assert f"[早期工具结果已微折叠: tool=tool_0, original_chars={len(old_body)}; 原文已保留在会话归档中]" in first_text
    assert "artifact_ref: art-12345" in first_text
    assert "artifact_id: id-99999" in first_text
    assert "开头锚点。" in first_text
    assert "结尾锚点。" in first_text
    assert len(first_text) < len(old_body)

    # Last 6 are untouched.
    for idx in range(2, 8):
        assert content_text(tool_results[idx].content) == original_snapshot[idx][2]


def test_microcompact_core_messages_supports_dicts_and_skips_non_shrinking_entries():
    from backend.agent_context_compaction import microcompact_core_messages

    big = "A" * 2_500 + "\nartifact_ref: ref-dict-1\n" + "Z" * 300
    messages = [
        {"role": "toolResult", "toolCallId": "c1", "toolName": "read_doc", "content": [{"type": "text", "text": big}]},
        {"role": "tool", "tool_call_id": "c2", "tool_name": "short_tool", "content": "small"},
        {"role": "toolResult", "toolCallId": "c3", "toolName": "recent_tool", "content": [{"type": "text", "text": "R" * 3_000}]},
    ]
    projected, stats = microcompact_core_messages(messages, keep_recent_tool_results=1, min_chars_to_fold=2_000)

    assert stats["applied"] is True
    assert stats["folded_count"] == 1
    assert messages[0]["content"][0]["text"] == big  # unmutated
    assert projected[0]["toolCallId"] == "c1"
    assert projected[0]["toolName"] == "read_doc"
    folded_text = projected[0]["content"][0]["text"]
    assert "artifact_ref: ref-dict-1" in folded_text
    assert len(folded_text) < len(big)
    assert projected[1] == messages[1]
    assert projected[2] == messages[2]

    # When head+tail would not shrink the text, do not fold.
    _, no_shrink_stats = microcompact_core_messages(
        [{"role": "toolResult", "toolCallId": "c1", "toolName": "read_doc", "content": "X" * 200}],
        keep_recent_tool_results=0,
        min_chars_to_fold=100,
        head_chars=150,
        tail_chars=150,
    )
    assert no_shrink_stats == {"folded_count": 0, "chars_saved": 0, "applied": False}


# ---------------------------------------------------------------------------
# 3. Cache-friendly _prepare_context triggering in CoreHarness
# ---------------------------------------------------------------------------


def test_prepare_context_skips_microcompact_when_under_soft_threshold(tmp_path):
    tool_context = _tool_context(tmp_path)
    history: list[Any] = []
    for idx in range(8):
        call, result = _tool_pair(f"call-{idx}", "read_doc", "甲" * 1_500)
        history.extend([call, result])

    stream = _SequencedStream(_FrameStream(_assistant_reply("正常完成")))
    projector_calls = 0

    async def project(_messages, _active, _model, _report, _signal):
        nonlocal projector_calls
        projector_calls += 1
        return None

    sink = _Sink()
    outcome = _run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=stream,
            model=Model(id="fixture", provider="fixture", context_window=128_000, max_output_tokens=4_096),
            context_projector=project,
        ).run(
            prompt="继续",
            context=tool_context,
            on_event=sink,
            message_history=history,
        )
    )

    assert outcome.status == "completed"
    assert projector_calls == 0
    sent_results = [m for m in stream.calls[0] if isinstance(m, ToolResultMessage)]
    assert all("早期工具结果已微折叠" not in content_text(m.content) for m in sent_results)
    budget_event = sink.of("request_budget")[-1].payload
    assert "microcompact_folded_count" not in budget_event
    assert "microcompact_chars_saved" not in budget_event


def test_prepare_context_microcompacts_on_soft_threshold_and_skips_llm_projector(tmp_path):
    tool_context = _tool_context(tmp_path)
    # Use a 128K window with a custom soft_compaction_tokens override below the payload size.
    history: list[Any] = []
    for idx in range(8):
        text = ("早期材料" * 2_000) if idx < 2 else f"近期-{idx}"
        call, result = _tool_pair(f"call-{idx}", "read_doc", text)
        history.extend([call, result])

    class _PolicyStream(_SequencedStream):
        context_policy_options = {"global": {"soft_compaction_tokens": 5_000}, "models": {}}

        def build_payload(self, model, messages, options):
            from backend.agent_runtime.provider import build_wire_payload

            return build_wire_payload(
                model,
                messages,
                options,
                context_policy_options=self.context_policy_options,
            )

    stream = _PolicyStream(_FrameStream(_assistant_reply("微折叠后完成")))
    projector_calls = 0

    async def project(_messages, _active, _model, _report, _signal):
        nonlocal projector_calls
        projector_calls += 1
        return None

    sink = _Sink()
    outcome = _run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=stream,
            model=Model(id="fixture", provider="fixture", context_window=128_000, max_output_tokens=4_096),
            context_projector=project,
        ).run(
            prompt="继续",
            context=tool_context,
            on_event=sink,
            message_history=history,
        )
    )

    assert outcome.status == "completed"
    assert projector_calls == 0, "微折叠足够降到 soft_threshold 以下时不应调用 LLM 摘要器"
    sent_results = [m for m in stream.calls[0] if isinstance(m, ToolResultMessage)]
    assert sum("早期工具结果已微折叠" in content_text(m.content) for m in sent_results) == 2
    budget_event = sink.of("request_budget")[-1].payload
    assert budget_event["microcompact_folded_count"] == 2
    assert budget_event["microcompact_chars_saved"] > 0
    assert budget_event["projection_applied"] is True
    assert budget_event["pre_projection_input_tokens"] > budget_event["estimated_input_tokens"]
    # Archive stays unmutated.
    orig_results = [m for m in outcome.messages if isinstance(m, ToolResultMessage)]
    assert all("早期工具结果已微折叠" not in content_text(m.content) for m in orig_results)


def test_prepare_context_passes_unmutated_messages_to_projector_when_microcompact_insufficient(tmp_path):
    tool_context = _tool_context(tmp_path)
    history: list[Any] = []
    for idx in range(8):
        text = ("大材料" * 2_000) if idx < 2 else ("近期大材料" * 1_500)
        call, result = _tool_pair(f"call-{idx}", "read_doc", text)
        history.extend([call, result])

    stream = _SequencedStream(_FrameStream(_assistant_reply("摘要后完成")))
    seen_projector_messages: list[list[Any]] = []

    async def project(messages, active_messages, _model, _report, _signal):
        seen_projector_messages.append(list(messages))
        systems = [m for m in messages if getattr(m, "role", "") == "system"]
        users = [m for m in active_messages if isinstance(m, UserMessage)]
        return [*systems, UserMessage(content="摘要结果"), *users]

    sink = _Sink()
    outcome = _run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=stream,
            model=Model(id="fixture", provider="fixture", context_window=8_192, max_output_tokens=256),
            context_projector=project,
        ).run(
            prompt="继续",
            context=tool_context,
            on_event=sink,
            message_history=history,
        )
    )

    assert outcome.status == "completed"
    assert len(seen_projector_messages) == 1
    proj_results = [m for m in seen_projector_messages[0] if isinstance(m, ToolResultMessage)]
    assert all(
        "早期工具结果已微折叠" not in content_text(m.content)
        for m in proj_results
    ), "传给 context_projector 的必须是未改动的原始前缀以保持 fingerprint 校验一致"


def test_prepare_context_soft_threshold_never_blocks_on_llm_projector_when_fitting(tmp_path):
    tool_context = _tool_context(tmp_path)
    history: list[Any] = []
    for idx in range(8):
        text = ("大材料" * 2_000) if idx < 2 else ("近期大材料" * 1_500)
        call, result = _tool_pair(f"call-{idx}", "read_doc", text)
        history.extend([call, result])

    class _PolicyStream(_SequencedStream):
        context_policy_options = {"global": {"soft_compaction_tokens": 5_000}, "models": {}}

        def build_payload(self, model, messages, options):
            from backend.agent_runtime.provider import build_wire_payload

            return build_wire_payload(
                model,
                messages,
                options,
                context_policy_options=self.context_policy_options,
            )

    stream = _PolicyStream(_FrameStream(_assistant_reply("不阻塞直接回复")))
    projector_calls = 0

    async def project(*_args):
        nonlocal projector_calls
        projector_calls += 1
        return None

    sink = _Sink()
    outcome = _run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=stream,
            model=Model(id="fixture", provider="fixture", context_window=128_000, max_output_tokens=4_096),
            context_projector=project,
        ).run(
            prompt="很奇怪这句话",
            context=tool_context,
            on_event=sink,
            message_history=history,
        )
    )

    assert outcome.status == "completed"
    assert projector_calls == 0, "请求仍能放进模型窗口时，软阈值只做零成本微折叠，绝不阻塞调用 LLM 摘要器"
    budget_event = sink.of("request_budget")[-1].payload
    assert budget_event["microcompact_folded_count"] == 2


# ---------------------------------------------------------------------------
# 4. Unknown context_window overflow recovery
# ---------------------------------------------------------------------------


def test_runtime_context_projector_unknown_window_inert_until_provider_overflow(tmp_path):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    script = core_script(output_text="压缩后的连续性摘要。")
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: script,
    )
    session = service.create_session("alpha")
    store = service._store("alpha")
    old_assistant_text = "已记录该段设定。" * 1_500
    old_user = {"role": "user", "content": "很久以前的大段设定。" * 1_500}
    old_assistant = {"role": "assistant", "content": [{"type": "text", "text": old_assistant_text}]}
    latest_user = {"role": "user", "content": "继续写下一章"}
    base_history = [old_user, old_assistant]
    store.update_session_history(session["id"], base_history)
    turn = store.create_turn(
        session["id"],
        request_id="unknown-window-overflow",
        prompt="继续写下一章",
        provider="fixture",
        model="fixture-unknown",
        config={"context_window": None, "max_output_tokens": 1_024},
    )
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id=service.worker_id)
    assert attempt is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story_store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        operation_journal=store,
    )
    attempt_config = {
        "provider": "fixture",
        "model": "fixture-unknown",
        "reasoning_effort": "none",
        "context_window": None,
        "max_output_tokens": 1_024,
        "context_policy_options": {"global": {"keep_recent_tokens": 20_000}, "models": {}},
    }

    projector = service._runtime_context_projector(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        lease_token=attempt["lease_token"],
        store=store,
        context=context,
        base_history=base_history,
        restore_history=[],
        turn_scope={"scope": "author"},
        task_policy_fingerprint="",
        attempt_config=attempt_config,
    )
    assert callable(projector)

    from backend.agent_runtime.history import core_history_objects

    request_messages = [
        *core_history_objects(base_history),
        UserMessage(content=latest_user["content"]),
    ]
    active_messages = [UserMessage(content=latest_user["content"])]
    unknown_model = Model(id="fixture-unknown", provider="fixture", context_window=None, max_output_tokens=1_024)

    # Normal pre-dispatch report must stay inert.
    assert _run(projector(request_messages, active_messages, unknown_model, {"fit": None}, None)) is None

    # Provider-confirmed overflow triggers summarization and returns shrunk projection.
    overflow_report = {
        "fit": False,
        "reason": "provider_context_overflow",
        "estimated_input_tokens": 25_000,
    }
    projected = _run(projector(request_messages, active_messages, unknown_model, overflow_report, None))
    assert projected is not None
    joined = "\n".join(content_text(m.content) for m in projected)
    assert "压缩后的连续性摘要。" in joined
    assert "继续写下一章" in joined

    # Disabled policy still returns None even when window is unknown.
    disabled_projector = service._runtime_context_projector(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        lease_token=attempt["lease_token"],
        store=store,
        context=context,
        base_history=base_history,
        restore_history=[],
        turn_scope={"scope": "author"},
        task_policy_fingerprint="",
        attempt_config={
            **attempt_config,
            "context_policy_options": {"global": {"enabled": False}, "models": {}},
        },
    )
    assert disabled_projector is None


def test_recover_falls_back_to_aggressive_microcompact_for_unknown_window(tmp_path):
    tool_context = _tool_context(tmp_path)
    history: list[Any] = []
    for idx in range(4):
        call, result = _tool_pair(f"call-{idx}", "read_chapter", f"旧内容-{idx}-" + ("详" * 1_200))
        history.extend([call, result])

    overflow = _FrameStream(
        _assistant_reply(stop=StopReason.ERROR, error="provider_context_overflow: too many tokens"),
        [{"type": "error"}],
    )
    retry_ok = _FrameStream(_assistant_reply("微折叠降级重试成功"))
    stream = _SequencedStream(overflow, retry_ok)
    sink = _Sink()
    guard_calls = 0

    def guard() -> str:
        nonlocal guard_calls
        guard_calls += 1
        return ""

    outcome = _run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=stream,
            model=Model(id="fixture-unknown", provider="fixture", context_window=None, max_output_tokens=1_024),
            context_projector=None,
            dispatch_guard=guard,
        ).run(
            prompt="继续",
            context=tool_context,
            on_event=sink,
            message_history=history,
        )
    )

    assert outcome.status == "completed"
    assert outcome.output == "微折叠降级重试成功"
    assert len(stream.calls) == 2
    assert guard_calls == 2, "微折叠降级重试必须经过同一道 dispatch_guard"
    retry_results = [m for m in stream.calls[1] if isinstance(m, ToolResultMessage)]
    assert sum("早期工具结果已微折叠" in content_text(m.content) for m in retry_results) == 2
    lineage = [e.payload for e in sink.of("request_budget") if "request_ordinal" in e.payload]
    assert [item["request_ordinal"] for item in lineage] == [1, 1, 2]
    assert [item["overflow_retry_count"] for item in lineage] == [0, 0, 1]
    assert lineage[-1]["microcompact_folded_count"] == 2
    assert lineage[-1]["microcompact_chars_saved"] > 0


def test_recover_falls_back_to_aggressive_microcompact_when_projector_returns_none(tmp_path):
    tool_context = _tool_context(tmp_path)
    history: list[Any] = []
    for idx in range(4):
        call, result = _tool_pair(f"call-{idx}", "read_chapter", f"旧-{idx}-" + ("长" * 1_000))
        history.extend([call, result])

    overflow = _FrameStream(
        _assistant_reply(stop=StopReason.ERROR, error="provider_context_overflow: too many tokens"),
        [{"type": "error"}],
    )
    retry_ok = _FrameStream(_assistant_reply("回退成功"))
    stream = _SequencedStream(overflow, retry_ok)

    async def unavailable_projector(_messages, _active, _model, _report, _signal):
        return None

    sink = _Sink()
    outcome = _run(
        CoreHarness(
            AgentToolRegistry(),
            stream_fn=stream,
            model=Model(id="fixture-unknown", provider="fixture", context_window=None, max_output_tokens=1_024),
            context_projector=unavailable_projector,
        ).run(
            prompt="继续",
            context=tool_context,
            on_event=sink,
            message_history=history,
        )
    )

    assert outcome.status == "completed"
    assert outcome.output == "回退成功"
    assert len(stream.calls) == 2
    retry_results = [m for m in stream.calls[1] if isinstance(m, ToolResultMessage)]
    assert sum("早期工具结果已微折叠" in content_text(m.content) for m in retry_results) == 2
