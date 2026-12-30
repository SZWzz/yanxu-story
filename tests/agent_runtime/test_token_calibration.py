from __future__ import annotations

import asyncio
import math
from types import SimpleNamespace

import pytest

from backend.agent_core.types import (
    AgentContext,
    AssistantMessage,
    Model,
    StopReason,
    TextContent,
    ToolCall,
    ToolResultMessage,
    Usage,
    UserMessage,
)
from backend.agent_runtime.request_budget import (
    MAX_TOKEN_CALIBRATION_FACTOR,
    MIN_CALIBRATION_SAMPLE_TOKENS,
    MIN_TOKEN_CALIBRATION_FACTOR,
    clamp_calibration_factor,
    effective_provider_input_tokens,
    inspect_request_budget,
    update_token_calibration_factor,
)
from backend.agent_runtime.runner import CoreHarness
from backend.agent_tools import AgentToolContext, AgentToolRegistry
from backend.story_state import StoryStateStore


def _make_context(tmp_path, *, project_id: str = "alpha") -> AgentToolContext:
    story = StoryStateStore(tmp_path / "vault", project_id=project_id)
    return AgentToolContext(
        project_id=project_id,
        session_id="session",
        turn_id="turn",
        run_id="run",
        attempt_id="attempt",
        store=story,
        notes_root=tmp_path,
    )


class _FakeStream:
    def __init__(self, final: AssistantMessage, frames: list[dict] | None = None) -> None:
        self._final = final
        self._frames = frames if frames is not None else [{"type": "done"}]

    async def __aiter__(self):
        for frame in self._frames:
            yield frame

    async def result(self) -> AssistantMessage:
        return self._final


def test_clamp_calibration_factor_bounds_and_invalid_values() -> None:
    assert MIN_TOKEN_CALIBRATION_FACTOR == 0.65
    assert MAX_TOKEN_CALIBRATION_FACTOR == 1.50
    assert MIN_CALIBRATION_SAMPLE_TOKENS == 500

    for invalid in (None, float("nan"), float("inf"), float("-inf"), 0, 0.0, -1.5, True, False, "bad"):
        assert clamp_calibration_factor(invalid) == 1.0  # type: ignore[arg-type]

    assert clamp_calibration_factor(0.1) == 0.65
    assert clamp_calibration_factor(0.64) == 0.65
    assert clamp_calibration_factor(0.65) == 0.65
    assert clamp_calibration_factor(1.0) == 1.0
    assert clamp_calibration_factor(1.23) == 1.23
    assert clamp_calibration_factor(1.50) == 1.50
    assert clamp_calibration_factor(2.5) == 1.50


def test_update_token_calibration_factor_ignores_small_or_missing_samples() -> None:
    assert update_token_calibration_factor(
        1.1,
        raw_estimated_tokens=1_000,
        provider_input_tokens=None,
    ) == (1.1, False)
    assert update_token_calibration_factor(
        1.1,
        raw_estimated_tokens=1_000,
        provider_input_tokens=0,
    ) == (1.1, False)
    assert update_token_calibration_factor(
        1.1,
        raw_estimated_tokens=1_000,
        provider_input_tokens=-50,
    ) == (1.1, False)
    assert update_token_calibration_factor(
        1.1,
        raw_estimated_tokens=1_000,
        provider_input_tokens=True,  # type: ignore[arg-type]
    ) == (1.1, False)
    assert update_token_calibration_factor(
        1.1,
        raw_estimated_tokens=MIN_CALIBRATION_SAMPLE_TOKENS - 1,
        provider_input_tokens=900,
    ) == (1.1, False)
    assert update_token_calibration_factor(
        float("nan"),
        raw_estimated_tokens=100,
        provider_input_tokens=200,
    ) == (1.0, False)


def test_update_token_calibration_factor_ema_smoothing_up_and_down() -> None:
    # Underestimation (e.g., Claude CJK ~1.4x)
    factor, updated = update_token_calibration_factor(
        1.0,
        raw_estimated_tokens=1_000,
        provider_input_tokens=1_400,
        has_previous_sample=False,
    )
    assert updated is True
    assert factor == pytest.approx(round(0.3 * 1.0 + 0.7 * 1.4, 4))

    factor2, updated2 = update_token_calibration_factor(
        factor,
        raw_estimated_tokens=1_000,
        provider_input_tokens=1_400,
        has_previous_sample=True,
    )
    assert updated2 is True
    assert factor2 == pytest.approx(round(0.5 * factor + 0.5 * 1.4, 4))
    assert factor2 > factor

    # Overestimation (e.g., Qwen/DeepSeek ~0.7x)
    low1, low_ok1 = update_token_calibration_factor(
        1.0,
        raw_estimated_tokens=1_000,
        provider_input_tokens=700,
        has_previous_sample=False,
    )
    assert low_ok1 is True
    assert low1 == pytest.approx(round(0.3 * 1.0 + 0.7 * 0.7, 4))

    low2, low_ok2 = update_token_calibration_factor(
        low1,
        raw_estimated_tokens=1_000,
        provider_input_tokens=700,
        has_previous_sample=True,
    )
    assert low_ok2 is True
    assert low2 == pytest.approx(round(0.5 * low1 + 0.5 * 0.7, 4))
    assert low2 < low1

    # Outliers clamp before blending
    high_clamped, _ = update_token_calibration_factor(
        1.0,
        raw_estimated_tokens=1_000,
        provider_input_tokens=5_000,
        has_previous_sample=False,
    )
    assert high_clamped == pytest.approx(round(0.3 * 1.0 + 0.7 * 1.50, 4))

    low_clamped, _ = update_token_calibration_factor(
        1.0,
        raw_estimated_tokens=1_000,
        provider_input_tokens=100,
        has_previous_sample=False,
    )
    assert low_clamped == pytest.approx(round(0.3 * 1.0 + 0.7 * 0.65, 4))


def test_inspect_request_budget_default_and_calibrated() -> None:
    payload = {
        "model": "fixture",
        "messages": [{"role": "user", "content": "海" * 2_000}],
        "tools": [],
        "max_tokens": 512,
    }
    base = inspect_request_budget(payload, context_window=4096)
    raw_tokens = base["estimated_input_tokens"]
    assert base["raw_estimated_input_tokens"] == raw_tokens
    assert "calibration_factor" not in base

    # Invalid factor falls back to 1.0
    nan_report = inspect_request_budget(payload, context_window=4096, calibration_factor=float("nan"))
    assert nan_report["estimated_input_tokens"] == raw_tokens
    assert "calibration_factor" not in nan_report

    # Choose window between base total and 1.4x total so fit flips True -> False
    reserve_total = base["output_reserve"] + base["safety_reserve"]
    up_expected = max(1, int(math.ceil(raw_tokens * 1.4)))
    tight_window = raw_tokens + reserve_total + 100
    tight_base = inspect_request_budget(payload, context_window=tight_window)
    tight_reserves = tight_base["output_reserve"] + tight_base["safety_reserve"]
    assert tight_base["fit"] is True
    assert tight_window < up_expected + tight_reserves

    up_report = inspect_request_budget(payload, context_window=tight_window, calibration_factor=1.4)
    assert up_report["raw_estimated_input_tokens"] == raw_tokens
    assert up_report["estimated_input_tokens"] == up_expected
    assert up_report["calibration_factor"] == 1.4
    assert up_report["estimated_total"] == up_expected + tight_reserves
    assert up_report["fit"] is False

    # Downward calibration flips fit False -> True
    down_expected = max(1, int(math.ceil(raw_tokens * 0.7)))
    low_window = down_expected + reserve_total + 100
    low_base = inspect_request_budget(payload, context_window=low_window)
    low_reserves = low_base["output_reserve"] + low_base["safety_reserve"]
    assert low_base["fit"] is False
    assert low_window > down_expected + low_reserves

    down_report = inspect_request_budget(payload, context_window=low_window, calibration_factor=0.7)
    assert down_report["raw_estimated_input_tokens"] == raw_tokens
    assert down_report["estimated_input_tokens"] == down_expected
    assert down_report["calibration_factor"] == 0.7
    assert down_report["estimated_total"] == down_expected + low_reserves
    assert down_report["fit"] is True


def test_effective_provider_input_tokens_openai_vs_anthropic() -> None:
    assert effective_provider_input_tokens(None) is None
    assert effective_provider_input_tokens(Usage()) is None

    # OpenAI prompt_tokens already includes cached_tokens -> do NOT double count
    assert (
        effective_provider_input_tokens(
            Usage(input=2_000, cache_read=1_500, cache_write=None),
            provider="openai",
            api="openai-chat-completions",
        )
        == 2_000
    )
    assert (
        effective_provider_input_tokens(
            Usage(input=1_800, cache_read=1_000, cache_write=None),
            provider="openai",
            api="openai-responses",
        )
        == 1_800
    )

    # Anthropic input_tokens excludes cache_read & cache_write -> sum all three
    assert (
        effective_provider_input_tokens(
            Usage(input=50, cache_read=1_200, cache_write=300),
            provider="anthropic",
            api="anthropic-messages",
        )
        == 1_550
    )
    # Custom proxy with anthropic-messages protocol & zero uncached input
    assert (
        effective_provider_input_tokens(
            Usage(input=0, cache_read=1_400, cache_write=100),
            provider="my-claude-proxy",
            api="anthropic-messages",
        )
        == 1_500
    )
    # OpenAI-compat proxy that exposes cache_write (Anthropic-only field)
    assert (
        effective_provider_input_tokens(
            Usage(input=100, cache_read=900, cache_write=0),
            provider="custom",
            api="",
        )
        == 1_000
    )


def test_core_harness_underestimation_calibrates_and_triggers_proactive_compaction(tmp_path) -> None:
    events = []
    projector_calls = []

    async def collect(event):
        events.append(event)

    async def fake_projector(messages, _new_user_messages, _model, report, _signal):
        projector_calls.append(dict(report))
        return list(messages)

    call_count = [0]

    async def stream_fn(_model, _context, _options):
        call_count[0] += 1
        if call_count[0] == 1:
            return _FakeStream(
                AssistantMessage(
                    provider="anthropic",
                    api="anthropic-messages",
                    content=[TextContent(text="step1")],
                    usage=Usage(input=3_360, output=10, total_tokens=3_370),
                    stop_reason=StopReason.STOP,
                )
            )
        return _FakeStream(
            AssistantMessage(
                provider="anthropic",
                api="anthropic-messages",
                content=[TextContent(text="step2")],
                usage=Usage(input=3_360, output=10, total_tokens=3_370),
                stop_reason=StopReason.STOP,
            )
        )

    context = _make_context(tmp_path)
    harness = CoreHarness(
        AgentToolRegistry(),
        stream_fn=stream_fn,
        model=Model(id="claude-fixture", provider="anthropic", context_window=4_096, max_output_tokens=512),
        context_projector=fake_projector,
    )

    async def scenario():
        dispatch = harness._budgeted_stream_fn(collect)
        prepare = harness._prepare_context(collect, "none")

        # Step 1: raw ~2420 tokens fits in 4096 (2420 + 819 + 512 = 3751 <= 4096)
        step1_messages = [UserMessage(content="海" * 2_400)]
        await prepare(SimpleNamespace(messages=step1_messages, model=harness.model, signal=None))
        resp1 = await dispatch(harness.model, SimpleNamespace(messages=step1_messages), {})
        _ = [f async for f in resp1]
        await resp1.result()

        factor_after_1 = harness._token_calibration_factor
        samples_after_1 = harness._token_calibration_samples

        # Step 2: same raw ~2420 tokens, now calibrated upward (~3080 + 819 + 512 = 4411 > 4096)
        # -> must trigger proactive compaction!
        step2_messages = [UserMessage(content="海" * 2_400)]
        await prepare(SimpleNamespace(messages=step2_messages, model=harness.model, signal=None))
        resp2 = await dispatch(harness.model, SimpleNamespace(messages=step2_messages), {})
        _ = [f async for f in resp2]
        await resp2.result()
        return factor_after_1, samples_after_1

    factor_after_1, samples_after_1 = asyncio.run(scenario())

    assert samples_after_1 == 1
    assert factor_after_1 > 1.2
    budget_events = [e for e in events if e.type == "request_budget"]
    assert budget_events[0].status == "accepted"
    assert "calibration_factor" not in budget_events[0].payload
    # Step 2 triggered proactive projection because calibrated input exceeded window / soft threshold
    assert len(projector_calls) == 1
    assert projector_calls[0]["calibration_factor"] == pytest.approx(factor_after_1)
    assert projector_calls[0]["estimated_input_tokens"] > projector_calls[0]["raw_estimated_input_tokens"]


def test_core_harness_overestimation_avoids_false_overflow_and_resets_between_runs(tmp_path) -> None:
    events = []

    async def collect(event):
        events.append(event)

    step = [0]

    async def stream_fn(_model, _context, _options):
        step[0] += 1
        return _FakeStream(
            AssistantMessage(
                provider="deepseek",
                api="openai-chat-completions",
                content=[TextContent(text="ok")],
                usage=Usage(input=1_000, cache_read=400, output=10, total_tokens=1_010),
                stop_reason=StopReason.STOP,
            )
        )

    context = _make_context(tmp_path)
    harness = CoreHarness(
        AgentToolRegistry(),
        stream_fn=stream_fn,
        model=Model(id="deepseek-fixture", provider="deepseek", context_window=4_096, max_output_tokens=512),
    )

    async def scenario():
        dispatch = harness._budgeted_stream_fn(collect)

        # Step 1: raw ~2000 tokens fits; provider reports 1000 (0.5 -> clamped to 0.65 -> blended 0.755)
        step1_messages = [UserMessage(content="海" * 2_000)]
        resp1 = await dispatch(harness.model, SimpleNamespace(messages=step1_messages), {})
        _ = [f async for f in resp1]
        await resp1.result()
        factor_after_1 = harness._token_calibration_factor

        # Step 2: raw ~3000 tokens would exceed 4096 with reserves (3000 + 819 + 512 = 4331 > 4096)
        # With factor ~0.755, calibrated input is ~2265 (2265 + 819 + 512 = 3596 <= 4096) -> fits!
        step2_messages = [UserMessage(content="海" * 3_000)]
        resp2 = await dispatch(harness.model, SimpleNamespace(messages=step2_messages), {})
        _ = [f async for f in resp2]
        await resp2.result()

        factor_after_2 = harness._token_calibration_factor

        # A new run() must reset calibration back to 1.0 / 0
        await harness.run(prompt="hi", context=context, on_event=collect)
        return factor_after_1, factor_after_2

    factor_after_1, factor_after_2 = asyncio.run(scenario())

    assert factor_after_1 == pytest.approx(0.755)
    assert factor_after_2 < factor_after_1
    budget_events = [e for e in events if e.type == "request_budget"]
    # Step 1 accepted, Step 2 accepted despite raw > window - reserves!
    assert budget_events[0].status == "accepted"
    assert budget_events[1].status == "accepted"
    assert budget_events[1].payload["calibration_factor"] == pytest.approx(factor_after_1)
    assert budget_events[1].payload["estimated_input_tokens"] < budget_events[1].payload["raw_estimated_input_tokens"]
    assert budget_events[1].payload["fit"] is True
    # Run 2 started fresh at calibration_factor=1.0 (then updated only if sample >= 500)
    assert "calibration_factor" not in budget_events[2].payload


def test_core_harness_does_not_calibrate_from_error_response(tmp_path) -> None:
    events = []

    async def collect(event):
        events.append(event)

    async def stream_fn(_model, _context, _options):
        return _FakeStream(
            AssistantMessage(
                provider="openai",
                usage=Usage(input=2_500, output=0, total_tokens=2_500),
                stop_reason=StopReason.ERROR,
                error_message="provider_failed: boom",
            )
        )

    harness = CoreHarness(
        AgentToolRegistry(),
        stream_fn=stream_fn,
        model=Model(id="fixture", provider="openai", context_window=4_096, max_output_tokens=512),
    )

    async def scenario():
        dispatch = harness._budgeted_stream_fn(collect)
        resp = await dispatch(harness.model, SimpleNamespace(messages=[UserMessage(content="海" * 1_500)]), {})
        _ = [f async for f in resp]
        await resp.result()

    asyncio.run(scenario())
    assert harness._token_calibration_factor == 1.0
    assert harness._token_calibration_samples == 0


def test_core_harness_calibrates_anthropic_total_input_including_cache(tmp_path) -> None:
    events = []

    async def collect(event):
        events.append(event)

    async def stream_fn(_model, _context, _options):
        return _FakeStream(
            AssistantMessage(
                provider="anthropic",
                api="anthropic-messages",
                content=[TextContent(text="ok")],
                usage=Usage(input=100, cache_read=1_000, cache_write=300, output=10, total_tokens=1_410),
                stop_reason=StopReason.STOP,
            )
        )

    harness = CoreHarness(
        AgentToolRegistry(),
        stream_fn=stream_fn,
        model=Model(id="claude-fixture", provider="anthropic", context_window=8_192, max_output_tokens=512),
    )

    async def scenario():
        dispatch = harness._budgeted_stream_fn(collect)
        resp = await dispatch(harness.model, SimpleNamespace(messages=[UserMessage(content="海" * 1_000)]), {})
        _ = [f async for f in resp]
        await resp.result()

    asyncio.run(scenario())
    budget = next(e.payload for e in events if e.type == "request_budget")
    expected_factor, _ = update_token_calibration_factor(
        1.0,
        raw_estimated_tokens=budget["raw_estimated_input_tokens"],
        provider_input_tokens=1_400,
        has_previous_sample=False,
    )
    assert harness._token_calibration_samples == 1
    assert harness._token_calibration_factor == pytest.approx(expected_factor)
    assert harness._token_calibration_factor > 1.0


def test_core_harness_overflow_retry_calibrates_against_retry_raw_tokens(tmp_path) -> None:
    events = []
    calls = [0]

    async def collect(event):
        events.append(event)

    async def projector(messages, _new_user_messages, _model, _report, _signal):
        # Shrink significantly on overflow retry
        return [UserMessage(content="海" * 800)]

    async def stream_fn(_model, _context, _options):
        calls[0] += 1
        if calls[0] == 1:
            return _FakeStream(
                AssistantMessage(
                    provider="openai",
                    stop_reason=StopReason.ERROR,
                    error_message="provider_context_overflow: too long",
                ),
                frames=[],
            )
        # Provider reports 800 tokens (matches shrunk payload ~800, NOT initial ~2000!)
        return _FakeStream(
            AssistantMessage(
                provider="openai",
                content=[TextContent(text="recovered")],
                usage=Usage(input=850, output=10, total_tokens=860),
                stop_reason=StopReason.STOP,
            )
        )

    harness = CoreHarness(
        AgentToolRegistry(),
        stream_fn=stream_fn,
        model=Model(id="fixture", provider="openai", context_window=8_192, max_output_tokens=512),
        context_projector=projector,
    )

    async def scenario():
        dispatch = harness._budgeted_stream_fn(collect)
        resp = await dispatch(harness.model, AgentContext(messages=[UserMessage(content="海" * 2_000)]), {})
        _ = [f async for f in resp]
        await resp.result()

    asyncio.run(scenario())
    accepted_events = [e.payload for e in events if e.type == "request_budget" and e.status == "accepted"]
    assert len(accepted_events) == 2
    retry_raw = accepted_events[1]["raw_estimated_input_tokens"]
    expected_factor, _ = update_token_calibration_factor(
        1.0,
        raw_estimated_tokens=retry_raw,
        provider_input_tokens=850,
        has_previous_sample=False,
    )
    assert harness._token_calibration_samples == 1
    assert harness._token_calibration_factor == pytest.approx(expected_factor)
    # Must be close to 1.0 (NOT ~0.75 from comparing 850 to ~2000)
    assert harness._token_calibration_factor > 0.90
