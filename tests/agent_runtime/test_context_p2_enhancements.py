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
    Usage,
    UserMessage,
)
from backend.agent_harness import (
    DEFAULT_CONTEXT_RETRIEVAL_TOKENS,
    context_budget_details,
    context_retrieval_token_budget,
    instructions_for,
)
from backend.agent_runtime.provider import OpenAICompatStreamFn, build_wire_payload
from backend.agent_runtime.request_budget import RequestBudgetExceeded, inspect_request_budget
from backend.agent_runtime.runner import CoreHarness
from backend.agent_tools import AgentToolContext, AgentToolRegistry
from backend.context_prep import (
    CONTINUATION_TAIL_CHARS,
    REWRITE_WINDOW_CHARS,
    _current_text_candidates,
    prepare_task_context,
)
from backend.story_state import StoryStateStore


class _FakeStream:
    def __init__(self, final: AssistantMessage) -> None:
        self._final = final

    async def __aiter__(self):
        yield {"type": "done"}

    async def result(self) -> AssistantMessage:
        return self._final


def _tool_context(tmp_path, snapshot: dict) -> AgentToolContext:
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    return AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot=snapshot,
    )


def _setup_long_chapter(tmp_path, length: int = 5_000) -> tuple[StoryStateStore, dict]:
    notes_root = tmp_path / "notes"
    notes_root.mkdir(parents=True, exist_ok=True)
    body = "".join(f"第{i:04d}段海雾。" for i in range(length // 8 + 10))[:length]
    assert len(body) == length
    note_path = "chapters/ch1.md"
    file_path = notes_root / note_path
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(body, encoding="utf-8")

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    chapter = store.create_chapter(
        note_path=note_path,
        title="第一章",
        status="drafting",
    )
    return store, chapter


# ---------------------------------------------------------------------------
# P2-1: Suppress redundant <agent-session-summary> when compressed context active
# ---------------------------------------------------------------------------


def test_session_summary_injected_when_no_compressed_context(tmp_path) -> None:
    ctx = _tool_context(
        tmp_path,
        {
            "policy_fingerprint": "fp-1",
            "agent_session_summary_scope_fingerprint": "fp-1",
            "agent_session_summary": "本会话正在修订灯塔场景。",
            "agent_compressed_context_summary": "   ",
        },
    )
    prompt = instructions_for(ctx, base="base instructions")
    assert "<agent-session-summary>" in prompt
    assert "本会话正在修订灯塔场景。" in prompt
    assert "<agent-compressed-context" not in prompt


def test_session_summary_suppressed_when_compressed_context_active(tmp_path) -> None:
    ctx = _tool_context(
        tmp_path,
        {
            "policy_fingerprint": "fp-1",
            "agent_session_summary_scope_fingerprint": "fp-1",
            "agent_session_summary": "REDUNDANT_SESSION_SUMMARY",
            "agent_compressed_context_summary": "已确认的压缩检查点摘要。",
            "agent_compressed_context_version": 3,
        },
    )
    prompt = instructions_for(ctx, base="base instructions")
    assert "<agent-session-summary>" not in prompt
    assert "REDUNDANT_SESSION_SUMMARY" not in prompt
    assert '<agent-compressed-context version="3">' in prompt
    assert "已确认的压缩检查点摘要。" in prompt


def test_session_summary_policy_fingerprint_still_enforced(tmp_path) -> None:
    ctx = _tool_context(
        tmp_path,
        {
            "policy_fingerprint": "fp-b",
            "agent_session_summary_scope_fingerprint": "fp-a",
            "agent_session_summary": "LEAKED_SUMMARY",
            "agent_compressed_context_summary": "",
        },
    )
    prompt = instructions_for(ctx, base="base instructions")
    assert "<agent-session-summary>" not in prompt
    assert "LEAKED_SUMMARY" not in prompt


# ---------------------------------------------------------------------------
# P2-2a: Elastic story retrieval token budget
# ---------------------------------------------------------------------------


def test_context_retrieval_token_budget_scaling_and_caps() -> None:
    assert DEFAULT_CONTEXT_RETRIEVAL_TOKENS == 16_000

    # Unknown and small/medium windows stay capped at 16,000
    assert context_retrieval_token_budget(None) <= 16_000
    assert context_retrieval_token_budget(4_096) < 16_000
    assert context_retrieval_token_budget(64_000) == 16_000

    # 128K window expands elastically (~20% of effective_input_tokens)
    details_128k = context_budget_details(131_072)
    expected_128k = int(int(details_128k["effective_input_tokens"] or 0) * 0.20)
    budget_128k = context_retrieval_token_budget(131_072)
    assert budget_128k == expected_128k
    assert 16_000 < budget_128k < 32_000

    # 200K and 1M windows stay strictly bounded at 32,000
    assert context_retrieval_token_budget(200_000) == 32_000
    assert context_retrieval_token_budget(1_000_000) == 32_000


# ---------------------------------------------------------------------------
# P2-2b: Elastic scene tail & rewrite window
# ---------------------------------------------------------------------------


def test_scene_window_preserves_floor_for_small_and_default_budgets(tmp_path) -> None:
    store, chapter = _setup_long_chapter(tmp_path, length=5_000)
    notes_root = str(tmp_path / "notes")

    # Direct callers with defaults preserve 1200 / 1600
    cont_default = _current_text_candidates(
        store,
        task_type="continue",
        notes_root=notes_root,
        chapter=chapter,
        selection=None,
        terms=[],
    )
    assert len(cont_default[0]["text"]) == CONTINUATION_TAIL_CHARS == 1200

    rw_default = _current_text_candidates(
        store,
        task_type="rewrite",
        notes_root=notes_root,
        chapter=chapter,
        selection={"start": 100},
        terms=[],
    )
    assert len(rw_default[0]["text"]) == REWRITE_WINDOW_CHARS == 1600

    # Standard/small budgets keep exact floor
    cont_small = _current_text_candidates(
        store,
        task_type="continue",
        notes_root=notes_root,
        chapter=chapter,
        selection=None,
        terms=[],
        max_chars=16_000,
        max_tokens=None,
    )
    assert len(cont_small[0]["text"]) == 1200

    # Large chars with small token budget (< 12,000) also keeps floor
    rw_token_limited = _current_text_candidates(
        store,
        task_type="rewrite",
        notes_root=notes_root,
        chapter=chapter,
        selection={"start": 100},
        terms=[],
        max_chars=40_000,
        max_tokens=8_000,
    )
    assert len(rw_token_limited[0]["text"]) == 1600


def test_scene_window_expands_boundedly_for_large_budgets(tmp_path) -> None:
    store, chapter = _setup_long_chapter(tmp_path, length=5_000)
    notes_root = str(tmp_path / "notes")

    # Intermediate large budget (20K chars, 12K tokens)
    cont_mid = _current_text_candidates(
        store,
        task_type="continue",
        notes_root=notes_root,
        chapter=chapter,
        selection=None,
        terms=[],
        max_chars=20_000,
        max_tokens=12_000,
    )
    assert len(cont_mid[0]["text"]) == 2400

    rw_mid = _current_text_candidates(
        store,
        task_type="rewrite",
        notes_root=notes_root,
        chapter=chapter,
        selection={"start": 100},
        terms=[],
        max_chars=20_000,
        max_tokens=12_000,
    )
    assert len(rw_mid[0]["text"]) == 2800

    # Very large budget caps at 3200 (continue) and 3600 (rewrite)
    cont_bundle = prepare_task_context(
        store,
        task_type="continue",
        notes_root=notes_root,
        chapter_id=chapter["id"],
        purpose="author_view",
        budget={"max_chars": 40_000, "max_tokens": 20_000},
    )
    scene_cont = next(
        row for row in cont_bundle["included"] if str(row.get("source_id") or "").endswith("#scene")
    )
    assert scene_cont["locator"] == f"{5_000 - 3200}-5000"

    rw_bundle = prepare_task_context(
        store,
        task_type="rewrite",
        notes_root=notes_root,
        chapter_id=chapter["id"],
        purpose="author_view",
        selection={"start": 100},
        budget={"max_chars": 40_000, "max_tokens": 20_000},
    )
    scene_rw = next(
        row for row in rw_bundle["included"] if str(row.get("source_id") or "").endswith("#scene")
    )
    assert scene_rw["locator"] == "100-3700"


# ---------------------------------------------------------------------------
# Token calibration wire closure: provider.py + runner.py
# ---------------------------------------------------------------------------


def test_build_payload_and_wire_payload_apply_calibration_without_leaking_option() -> None:
    transcript = [UserMessage(content="海" * 2_000)]
    base_model = Model(id="fixture-model", provider="openai", context_window=4_096, max_output_tokens=512)
    fn = OpenAICompatStreamFn(base_url="http://127.0.0.1:1", provider="openai", model_name="fixture-model")

    base_payload = fn.build_payload(base_model, transcript, {})
    assert "token_calibration_factor" not in base_payload
    assert build_wire_payload(base_model, transcript, {}) == base_payload

    base_report = inspect_request_budget(base_payload, context_window=4_096)
    raw_tokens = base_report["raw_estimated_input_tokens"]
    reserves = base_report["output_reserve"] + base_report["safety_reserve"]
    up_tokens = max(1, int(math.ceil(raw_tokens * 1.4)))
    tight_window = raw_tokens + reserves + 100
    assert tight_window < up_tokens + reserves
    tight_model = Model(id="fixture-model", provider="openai", context_window=tight_window, max_output_tokens=512)

    # Without calibration, fits
    uncal = fn.build_payload(tight_model, transcript, {})
    assert "token_calibration_factor" not in uncal
    assert "token_calibration_factor" not in build_wire_payload(tight_model, transcript, {})

    # With upward calibration, both gates reject with calibrated report
    with pytest.raises(RequestBudgetExceeded) as exc_fn:
        fn.build_payload(tight_model, transcript, {"token_calibration_factor": 1.4})
    assert exc_fn.value.report["calibration_factor"] == 1.4
    assert exc_fn.value.report["estimated_input_tokens"] == up_tokens

    with pytest.raises(RequestBudgetExceeded) as exc_wire:
        build_wire_payload(tight_model, transcript, {"token_calibration_factor": 1.4})
    assert exc_wire.value.report["calibration_factor"] == 1.4
    assert exc_wire.value.report["estimated_input_tokens"] == up_tokens

    # With downward calibration, fits AND never leaks token_calibration_factor
    cal_payload = fn.build_payload(tight_model, transcript, {"token_calibration_factor": 0.8})
    assert "token_calibration_factor" not in cal_payload
    cal_wire = build_wire_payload(tight_model, transcript, {"token_calibration_factor": 0.8})
    assert "token_calibration_factor" not in cal_wire


def test_runner_forwards_calibration_option_only_when_non_unit(tmp_path) -> None:
    seen_payload_options: list[dict] = []
    seen_stream_options: list[dict] = []
    events = []

    class _RecordingStreamFn:
        provider = "anthropic"
        model_name = "claude-fixture"

        def build_payload(self, model, transcript, options):
            seen_payload_options.append(dict(options))
            return build_wire_payload(
                model,
                transcript,
                options,
                provider=self.provider,
                model_name=self.model_name,
            )

        async def __call__(self, _model, _context, options):
            seen_stream_options.append(dict(options))
            return _FakeStream(
                AssistantMessage(
                    provider="anthropic",
                    api="anthropic-messages",
                    content=[TextContent(text="ok")],
                    usage=Usage(input=3_000, output=10, total_tokens=3_010),
                    stop_reason=StopReason.STOP,
                )
            )

    async def collect(event):
        events.append(event)

    harness = CoreHarness(
        AgentToolRegistry(),
        stream_fn=_RecordingStreamFn(),
        model=Model(id="claude-fixture", provider="anthropic", context_window=8_192, max_output_tokens=512),
    )

    async def scenario():
        dispatch = harness._budgeted_stream_fn(collect)
        messages = [UserMessage(content="海" * 2_000)]

        # Step 1: factor == 1.0 -> key omitted
        resp1 = await dispatch(harness.model, SimpleNamespace(messages=messages), {"reasoning": "none"})
        _ = [f async for f in resp1]
        await resp1.result()

        factor_after_1 = harness._token_calibration_factor
        assert factor_after_1 != 1.0

        # Step 2: factor != 1.0 -> key forwarded
        resp2 = await dispatch(harness.model, SimpleNamespace(messages=messages), {"reasoning": "none"})
        _ = [f async for f in resp2]
        await resp2.result()
        return factor_after_1

    factor_after_1 = asyncio.run(scenario())

    assert "token_calibration_factor" not in seen_payload_options[0]
    assert "token_calibration_factor" not in seen_stream_options[0]
    assert seen_payload_options[1]["token_calibration_factor"] == pytest.approx(factor_after_1)
    assert seen_stream_options[1]["token_calibration_factor"] == pytest.approx(factor_after_1)
