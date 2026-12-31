"""Regression tests for the subagent overhaul (P0 + P1 + P2).

Covers:
- P0-1: In-run automatic context compaction (preflight & provider_context_overflow retry)
        with strict isolation from the parent's persistent context_checkpoint.
- P0-2: Dynamic scaling of material projection, instruction length, inline child results,
        and bounded tool-output limits with model.context_window (preserving POV safety).
- P0-3: Full model config inheritance (including reasoning_effort & custom agent overrides),
        no false "budget unused" unverified warning on clean early complete, and default
        budget 8.0 in _delegate_child_task.
- P1-1: Real concurrent execution in run_pending_child_runs (verified with overlap barrier)
        plus full drain under default global slot cap 1.
- P1-2 & P2: Updated child policy v4 quotas (max_children=8, readonly=24, staged=32) and
             distinguishable delivery_state for sourced partial results vs operational failures.
"""

from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from backend.agent_child_policy import (
    CHILD_POLICY_VERSION,
    CHILD_PROFILE_READONLY,
    CHILD_PROFILE_STAGED,
    DEFAULT_CHILD_CONCURRENCY,
    DEFAULT_CHILD_POLICY,
)
from backend.agent_child_runner import (
    CHILD_RESULT_INLINE_CHARS,
    COMPLETION_COMPLETE,
    COMPLETION_PARTIAL,
    ReadonlyChildRunner,
)
from backend.agent_child_scope import (
    CHILD_MATERIAL_TEXT_LIMIT,
    ChildMaterialScope,
    build_scope_fact,
)
from backend.agent_contracts import public_child_run
from backend.agent_core.cancellation import CancellationToken
from backend.agent_core.types import (
    AssistantMessage,
    Model,
    StopReason,
    SystemMessage,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)
from backend.agent_runtime.tool_output_store import (
    TOOL_OUTPUT_HEAD_CHARS,
    TOOL_OUTPUT_MAX_CHARS,
    TOOL_OUTPUT_TAIL_CHARS,
    bounded_view_for_result,
)
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tool_schemas import DelegateReadonlyAnalysisArgs, DelegateStagedTaskArgs
from backend.agent_tools import (
    AgentToolContext,
    ToolDefinition,
    _delegate_child_task,
    build_story_tool_registry,
)
from backend.story_state import StoryStateStore
from yanxu_harness.tasks import BudgetUnit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import core_script  # noqa: E402


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=30))


class _Stream:
    def __init__(self, message: AssistantMessage, *, error: bool = False):
        self._message = message
        self._error = error

    async def result(self) -> AssistantMessage:
        return self._message

    def __aiter__(self):
        async def gen():
            if self._error:
                yield {"type": "error", "error": self._message}
            else:
                yield {"type": "done", "reason": self._message.stop_reason, "message": self._message}

        return gen()


def _text_msg(text: str, *, stop: StopReason = StopReason.STOP, error: str | None = None) -> AssistantMessage:
    return AssistantMessage(
        content=[TextContent(text=text)],
        stop_reason=stop,
        error_message=error,
    )


def _tool_msg(name: str, args: dict[str, Any], *, call_id: str) -> AssistantMessage:
    return AssistantMessage(
        content=[ToolCall(id=call_id, name=name, arguments=args)],
        stop_reason=StopReason.TOOL_USE,
    )


def _setup_scene(tmp_path: Path, *, scope: str = "author"):
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="overhaul", prompt="主任务")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="parent-worker")
    assert attempt is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=notes,
        workspace_root=notes,
        operation_journal=journal,
        authorization_mode="auto",
        worker_id="parent-worker",
        lease_token=attempt["lease_token"],
        context_snapshot={"scope": scope},
    )
    return SimpleNamespace(
        story=story,
        journal=journal,
        session=session,
        turn=turn,
        attempt=attempt,
        context=context,
        notes=notes,
    )


def _is_summary_call(context: Any) -> bool:
    for message in getattr(context, "messages", ()) or ():
        if isinstance(message, (SystemMessage, UserMessage)):
            text = str(getattr(message, "content", "") or "")
            if "<summary-source>" in text or "上下文压缩" in text or "continuity summary" in text.lower():
                return True
    return False


# ---------------------------------------------------------------------------
# P0-1: In-run automatic context compaction
# ---------------------------------------------------------------------------


def test_child_compacts_context_before_dispatch_without_touching_parent_checkpoint(tmp_path: Path):
    """Oversized history triggers pre-dispatch compaction inside the child run only."""

    scene = _setup_scene(tmp_path)
    entity = scene.story.create_entity(kind="character", name="顾宁", summary="守灯人")
    big_blob = "档案记录：" + ("甲乙丙丁" * 1_600)

    from pydantic import BaseModel

    class _NoArgs(BaseModel):
        pass

    registry = build_story_tool_registry()
    registry.register(
        ToolDefinition(
            name="read_verbose_fixture",
            description="Returns a verbose record to trigger child context compaction.",
            args_model=_NoArgs,
            category="story.read",
            access="read",
            handler=lambda _ctx, _args: {"text": big_blob, "ref": entity["id"]},
            max_result_chars=40_000,
        )
    )

    summary_calls: list[Any] = []
    normal_calls: list[Any] = []

    async def stream_fn(_model: Any, context: Any, _options: Any = None):
        if _is_summary_call(context):
            summary_calls.append(context)
            return _Stream(_text_msg(f"摘要：已读取 {entity['id']}（顾宁，守灯人）。"))
        normal_calls.append(context)
        tool_results = [m for m in context.messages if isinstance(m, ToolResultMessage)]
        if not tool_results:
            return _Stream(_tool_msg("read_verbose_fixture", {}, call_id="v1"))
        if len(tool_results) == 1:
            return _Stream(_tool_msg("read_verbose_fixture", {}, call_id="v2"))
        return _Stream(_text_msg(f"结论：{entity['id']} 已核对，见 read_verbose_fixture。"))

    model = Model(id="test-small", provider="fixture", context_window=8_000, max_output_tokens=1_000)
    runner = ReadonlyChildRunner(
        registry=registry,
        journal=scene.journal,
        story_store=scene.story,
        notes_root=scene.notes,
        stream_fn=stream_fn,
        model=model,
        parent_context=scene.context,
        scope_refs=(entity["id"],),
        parent_remaining_budget=24.0,
        visible_tool_names=("read_verbose_fixture",),
        child_run_id_factory=lambda: "child-compact-preflight",
        material_reader=lambda ref: scene.story.get_entity(str(ref)),
        call_id="compact-call-1",
        model_action_id="compact-action-1",
    )

    payload = _run(
        runner.delegate(
            {
                "instruction": "核对顾宁的详细档案并报告结论",
                "material_refs": (entity["id"],),
                "tools": ("read_verbose_fixture",),
                "budget": 10.0,
            }
        )
    )
    assert payload["status"] == "succeeded", payload
    assert payload["completion"] == COMPLETION_COMPLETE, payload
    assert summary_calls, "Expected in-run preflight compaction to call summarizer"
    # Parent session context checkpoint must remain untouched.
    assert scene.journal.get_context_checkpoint(scene.session["id"]) is None
    # Child compaction metadata is recorded cleanly on the result.
    compaction = payload.get("compaction") or {}
    assert int(compaction.get("count") or 0) >= 1, compaction


def test_child_recovers_from_provider_context_overflow_via_in_run_compaction(tmp_path: Path):
    """provider_context_overflow triggers compaction + retry using child's stream_fn."""

    scene = _setup_scene(tmp_path)
    entity = scene.story.create_entity(kind="character", name="沈砚", summary="旧船长")
    overflow_fired = False
    summary_calls = 0

    async def stream_fn(_model: Any, context: Any, _options: Any = None):
        nonlocal overflow_fired, summary_calls
        if _is_summary_call(context):
            summary_calls += 1
            return _Stream(_text_msg(f"摘要：已查 {entity['id']}（沈砚）规则。"))
        tool_results = [m for m in context.messages if isinstance(m, ToolResultMessage)]
        if not tool_results:
            return _Stream(_tool_msg("get_material_detail", {"entity_id": entity["id"]}, call_id="ov-1"))
        if not overflow_fired:
            overflow_fired = True
            return _Stream(
                AssistantMessage(
                    content=[],
                    stop_reason=StopReason.ERROR,
                    error_message="provider_context_overflow: context window exceeded",
                ),
                error=True,
            )
        return _Stream(_text_msg(f"重试完成：{entity['id']} 与 get_material_detail 已核。"))

    model = Model(id="test-ov", provider="fixture", context_window=64_000, max_output_tokens=1_000)
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=scene.journal,
        story_store=scene.story,
        notes_root=scene.notes,
        stream_fn=stream_fn,
        model=model,
        parent_context=scene.context,
        scope_refs=(entity["id"],),
        parent_remaining_budget=16.0,
        visible_tool_names=("get_material_detail",),
        child_run_id_factory=lambda: "child-compact-overflow",
        material_reader=lambda ref: scene.story.get_entity(str(ref)),
        call_id="ov-call-1",
        model_action_id="ov-action-1",
    )

    payload = _run(
        runner.delegate(
            {
                "instruction": "核对沈砚",
                "material_refs": (entity["id"],),
                "tools": ("get_material_detail",),
                "budget": 8.0,
            }
        )
    )
    assert overflow_fired is True
    assert summary_calls >= 1, "Expected overflow recovery to invoke child summarizer"
    assert payload["status"] == "succeeded", payload
    assert payload["completion"] == COMPLETION_COMPLETE, payload
    assert scene.journal.get_context_checkpoint(scene.session["id"]) is None


def test_child_compaction_respects_cancellation_token(tmp_path: Path):
    """Cancelled token prevents compaction summarizer from firing provider calls."""

    scene = _setup_scene(tmp_path)
    entity = scene.story.create_entity(kind="character", name="取消测试", summary="摘要")
    big_blob = "内容" * 4_000

    from pydantic import BaseModel

    class _NoArgs(BaseModel):
        pass

    registry = build_story_tool_registry()
    registry.register(
        ToolDefinition(
            name="read_cancel_fixture",
            description="Returns large text.",
            args_model=_NoArgs,
            category="story.read",
            access="read",
            handler=lambda _ctx, _args: {"text": big_blob},
            max_result_chars=40_000,
        )
    )

    token = CancellationToken("cancel-child")
    summary_calls = 0

    async def stream_fn(_model: Any, context: Any, _options: Any = None):
        nonlocal summary_calls
        if _is_summary_call(context):
            summary_calls += 1
            return _Stream(_text_msg("不该发出摘要"))
        token.cancel("author cancelled during tool read")
        return _Stream(_tool_msg("read_cancel_fixture", {}, call_id="c1"))

    model = Model(id="test-cancel", provider="fixture", context_window=8_000, max_output_tokens=1_000)
    runner = ReadonlyChildRunner(
        registry=registry,
        journal=scene.journal,
        story_store=scene.story,
        notes_root=scene.notes,
        stream_fn=stream_fn,
        model=model,
        parent_context=scene.context,
        scope_refs=(entity["id"],),
        parent_remaining_budget=10.0,
        visible_tool_names=("read_cancel_fixture",),
        child_run_id_factory=lambda: "child-compact-cancel",
        material_reader=lambda ref: scene.story.get_entity(str(ref)),
        cancellation_token=token,
        call_id="cancel-call-1",
        model_action_id="cancel-action-1",
    )
    payload = _run(
        runner.delegate(
            {
                "instruction": "读取后取消",
                "material_refs": (entity["id"],),
                "tools": ("read_cancel_fixture",),
                "budget": 6.0,
            }
        )
    )
    assert summary_calls == 0
    assert payload["status"] != "succeeded", payload


# ---------------------------------------------------------------------------
# P0-2: Dynamic scaling with model.context_window + POV safety
# ---------------------------------------------------------------------------


def test_material_text_limit_scales_with_window_and_preserves_pov_firewall(tmp_path: Path):
    from backend.agent_child_scope import material_text_limit

    assert CHILD_MATERIAL_TEXT_LIMIT == 4_000
    assert material_text_limit(None) == 4_000
    assert material_text_limit(8_000) == 4_000
    assert material_text_limit(128_000) >= 24_000
    assert material_text_limit(256_000) <= 64_000

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    long_summary = "甲" * 10_000
    entity = story.create_entity(kind="character", name="长档案角色", summary=long_summary)
    author_scope = ChildMaterialScope(story, build_scope_fact({"scope": "author"}), context_window=128_000)
    projected = author_scope.material(entity["id"])
    assert projected is not None
    assert long_summary in projected["summary"]
    assert len(projected["summary"]) >= 10_000

    # POV belief projection still never leaks canonical secret text even with a large window.
    viewer = story.create_entity(kind="character", name="视角甲")["id"]
    other = story.create_entity(kind="character", name="角色乙")["id"]
    chapter = story.create_chapter(title="第1章", note_path="c1.md", pov_entity_id=viewer)
    pos = story.create_position(label="开场", chapter_id=chapter["id"], ordinal=1)
    sentinel = "CANON_SECRET_LEAK_GUARD"
    fact = story.create_fact(
        subject_entity_id=other, predicate="hides", object_value=f"正典真相 {sentinel}", status="active"
    )
    story.record_cognition(
        viewer, record_type="fact", record_id=fact["id"], stance="believes", content="误以为是普通钥匙"
    )
    pov_scope = ChildMaterialScope(
        story,
        build_scope_fact(
            {
                "scope": "pov",
                "chapter_id": chapter["id"],
                "viewer_entity_id": viewer,
                "story_position_id": pos["id"],
                "reader_position_id": pos["id"],
            }
        ),
        context_window=128_000,
    )
    pov_projected = pov_scope.material(fact["id"])
    assert pov_projected is not None
    assert sentinel not in json.dumps(pov_projected, ensure_ascii=False)
    assert "误以为是普通钥匙" in pov_projected["summary"]


def test_delegation_instruction_limit_raised_to_16000():
    long_instruction = "核对章节细节。" * 1_800  # 12,600 chars
    assert 10_000 < len(long_instruction) < 16_000
    assert DelegateReadonlyAnalysisArgs(instruction=long_instruction).instruction == long_instruction
    assert DelegateStagedTaskArgs(instruction=long_instruction).instruction == long_instruction
    with pytest.raises(Exception):
        DelegateReadonlyAnalysisArgs(instruction="字" * 16_001)


def test_child_result_inline_chars_scales_with_model_context_window(tmp_path: Path):
    from backend.agent_child_runner import child_result_inline_chars

    assert CHILD_RESULT_INLINE_CHARS == 4_000
    assert child_result_inline_chars(None) == 4_000
    assert child_result_inline_chars(128_000) == 16_000
    assert child_result_inline_chars(256_000) == 32_000

    scene = _setup_scene(tmp_path)
    entity = scene.story.create_entity(kind="character", name="长结论角色", summary="档案")
    medium_answer = f"结论：{entity['id']} " + ("稳" * 10_000)
    model = Model(id="big", provider="fixture", context_window=128_000, max_output_tokens=8_000)
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=scene.journal,
        story_store=scene.story,
        notes_root=scene.notes,
        stream_fn=core_script(output_text=medium_answer),
        model=model,
        parent_context=scene.context,
        scope_refs=(entity["id"],),
        parent_remaining_budget=16.0,
        visible_tool_names=("get_material_detail",),
        child_run_id_factory=lambda: "child-inline-big",
        material_reader=lambda ref: scene.story.get_entity(str(ref)),
        call_id="inline-call-1",
        model_action_id="inline-action-1",
    )
    payload = _run(runner.delegate({"instruction": "输出长结论", "material_refs": (entity["id"],), "budget": 4.0}))
    assert payload["truncated"] is False
    assert len(payload["findings"]) == len(medium_answer)

    huge_answer = f"结论：{entity['id']} " + ("长" * 20_000)
    runner2 = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=scene.journal,
        story_store=scene.story,
        notes_root=scene.notes,
        stream_fn=core_script(output_text=huge_answer),
        model=model,
        parent_context=scene.context,
        scope_refs=(entity["id"],),
        parent_remaining_budget=16.0,
        visible_tool_names=("get_material_detail",),
        child_run_id_factory=lambda: "child-inline-huge",
        material_reader=lambda ref: scene.story.get_entity(str(ref)),
        call_id="inline-call-2",
        model_action_id="inline-action-2",
    )
    payload2 = _run(runner2.delegate({"instruction": "输出超长结论", "material_refs": (entity["id"],), "budget": 4.0}))
    assert payload2["truncated"] is True
    assert len(payload2["findings"]) == 16_000
    assert str(payload2["result_ref"]).startswith("sha256:")


def test_tool_output_store_scales_for_large_window_without_breaking_tool_cap(tmp_path: Path):
    from backend.agent_runtime.tool_output_store import scaled_tool_output_limits

    assert (TOOL_OUTPUT_HEAD_CHARS, TOOL_OUTPUT_TAIL_CHARS, TOOL_OUTPUT_MAX_CHARS) == (16_000, 1_500, 18_000)
    assert scaled_tool_output_limits(None) == (16_000, 1_500, 18_000)
    big_head, big_tail, big_max = scaled_tool_output_limits(128_000)
    assert big_head > TOOL_OUTPUT_HEAD_CHARS and big_tail > TOOL_OUTPUT_TAIL_CHARS and big_max > TOOL_OUTPUT_MAX_CHARS

    scene = _setup_scene(tmp_path)
    content = "行" * 90_000
    view_big = bounded_view_for_result(
        content,
        journal=scene.journal,
        session_id=scene.session["id"],
        turn_id=scene.turn["id"],
        call_id="scale-big",
        tool_name="get_story_rules",
        result_cap=80_000,
        context_window=128_000,
    )
    assert view_big.ref.artifact_id.startswith("sha256:")
    assert len(view_big.text) > TOOL_OUTPUT_MAX_CHARS
    assert len(view_big.text) <= 80_000

    # Small cap tool (20,000) remains strictly bounded inside 20,000.
    view_small = bounded_view_for_result(
        content,
        journal=scene.journal,
        session_id=scene.session["id"],
        turn_id=scene.turn["id"],
        call_id="scale-small",
        tool_name="list_story_entities",
        result_cap=20_000,
        context_window=128_000,
    )
    assert len(view_small.text) <= 20_000


# ---------------------------------------------------------------------------
# P0-3: Model config inheritance + 2 explicit bug fixes
# ---------------------------------------------------------------------------


def test_child_runner_forwards_reasoning_effort_and_settings_snapshot(tmp_path: Path, monkeypatch):
    scene = _setup_scene(tmp_path)
    entity = scene.story.create_entity(kind="character", name="透传测试", summary="摘要")
    captured: dict[str, Any] = {}

    from backend.agent_runtime import runner as runner_mod

    orig_run = runner_mod.CoreHarness.run

    async def spy_run(self, **kwargs):
        captured.update(kwargs)
        return await orig_run(self, **kwargs)

    monkeypatch.setattr(runner_mod.CoreHarness, "run", spy_run)

    model = Model(id="deepseek-reasoner", provider="deepseek", context_window=128_000, max_output_tokens=16_000)
    snapshot = {"provider": "deepseek", "model": "deepseek-reasoner", "reasoning_effort": "high", "context_window": 128_000}
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=scene.journal,
        story_store=scene.story,
        notes_root=scene.notes,
        stream_fn=core_script(output_text=f"完成：{entity['id']}"),
        model=model,
        parent_context=scene.context,
        scope_refs=(entity["id"],),
        parent_remaining_budget=16.0,
        visible_tool_names=("get_material_detail",),
        child_run_id_factory=lambda: "child-pass-through",
        material_reader=lambda ref: scene.story.get_entity(str(ref)),
        call_id="pt-call-1",
        model_action_id="pt-action-1",
        reasoning_effort="high",
        settings_snapshot=snapshot,
    )
    payload = _run(runner.delegate({"instruction": "核对", "material_refs": (entity["id"],), "budget": 4.0}))
    assert payload["status"] == "succeeded", payload
    assert captured.get("reasoning_effort") == "high"
    assert captured.get("provider") == "deepseek"
    assert captured.get("model") == "deepseek-reasoner"
    assert captured.get("settings_snapshot", {}).get("reasoning_effort") == "high"


def test_early_complete_child_does_not_report_unused_budget_as_unverified(tmp_path: Path):
    scene = _setup_scene(tmp_path)
    entity = scene.story.create_entity(kind="character", name="提前完成", summary="摘要")
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=scene.journal,
        story_store=scene.story,
        notes_root=scene.notes,
        stream_fn=core_script(output_text=f"结论：{entity['id']} 已核。"),
        model=None,
        parent_context=scene.context,
        scope_refs=(entity["id"],),
        parent_remaining_budget=16.0,
        visible_tool_names=("get_material_detail",),
        child_run_id_factory=lambda: "child-early-complete",
        material_reader=lambda ref: scene.story.get_entity(str(ref)),
        call_id="early-call-1",
        model_action_id="early-action-1",
    )
    payload = _run(runner.delegate({"instruction": "核对", "material_refs": (entity["id"],), "budget": 8.0}))
    assert payload["status"] == "succeeded", payload
    assert payload["completion"] == COMPLETION_COMPLETE
    assert payload["budget"]["charged"] == 1.0
    assert payload["budget"]["remaining"] == 7.0
    assert not any("任务提前结束，模型请求已用" in str(item) for item in payload["unverified"]), payload["unverified"]


def test_delegate_child_task_defaults_budget_to_8_and_preserves_zero():
    seen: list[dict[str, Any]] = []

    class _FakeDelegator:
        async def start(self, payload):
            seen.append(dict(payload))
            return {"status": "refused", "reason": "stop"}

    ctx = SimpleNamespace(child_delegator=_FakeDelegator(), tool_call_id="c1", model_action_id="a1")
    with pytest.raises(Exception):
        _run(
            _delegate_child_task(
                ctx,  # type: ignore[arg-type]
                SimpleNamespace(instruction="test"),
                profile="readonly-analysis",
                unavailable_message="n/a",
                waiting_message="wait",
            )
        )
    assert seen[-1]["budget"] == 48.0

    with pytest.raises(Exception):
        _run(
            _delegate_child_task(
                ctx,  # type: ignore[arg-type]
                SimpleNamespace(instruction="test", budget=0.0),
                profile="readonly-analysis",
                unavailable_message="n/a",
                waiting_message="wait",
            )
        )
    assert seen[-1]["budget"] == 0.0


# ---------------------------------------------------------------------------
# P1-1: Real concurrent child execution
# ---------------------------------------------------------------------------


def test_run_pending_child_runs_executes_concurrently_when_pool_allows(tmp_path: Path, monkeypatch):
    """When admission pool allows >=2 slots, two children overlap in flight via Semaphore + gather."""

    from backend import execution_admission

    monkeypatch.setattr(execution_admission, "MAX_ACTIVE_RUNS_GLOBAL", 2)
    monkeypatch.setattr(execution_admission, "MAX_ACTIVE_RUNS_PER_PROJECT", 2)
    scene = _setup_scene(tmp_path)
    e1 = scene.story.create_entity(kind="character", name="甲", summary="甲说明")
    e2 = scene.story.create_entity(kind="character", name="乙", summary="乙说明")

    # Release parent slot so children can claim.
    with scene.journal._connect() as conn:
        conn.execute(
            "UPDATE agent_v2_attempts SET status = 'waiting_user', lease_token = NULL, lease_expires_at = NULL "
            "WHERE project_id = ? AND id = ?",
            (scene.journal.project_id, scene.attempt["id"]),
        )

    service = AgentService(
        lambda _p: scene.story,
        lambda _p: scene.notes,
        registry_factory=build_story_tool_registry,
    )
    delegator = service._child_delegator_for_run(
        project_id="alpha",
        session_id=scene.session["id"],
        store=scene.journal,
        context=scene.context,
        registry=build_story_tool_registry(),
        settings={},
        provider="",
    )
    _run(delegator.start({"instruction": "查甲", "material_refs": (e1["id"],), "budget": 2.0, "call_id": "conc-1", "model_action_id": "act-1"}))
    _run(delegator.start({"instruction": "查乙", "material_refs": (e2["id"],), "budget": 2.0, "call_id": "conc-2", "model_action_id": "act-1"}))

    entered: list[str] = []
    both_entered = asyncio.Event()

    async def barrier_stream(_model: Any, context: Any, _options: Any = None):
        prompt = " ".join(str(getattr(m, "content", "") or "") for m in context.messages)
        tag = "A" if "查甲" in prompt else "B"
        entered.append(tag)
        if len(entered) >= 2:
            both_entered.set()
        await asyncio.wait_for(both_entered.wait(), timeout=5.0)
        ref = e1["id"] if tag == "A" else e2["id"]
        return _Stream(_text_msg(f"并发完成 {tag}: {ref}"))

    service.stream_fn_factory = lambda **_kwargs: barrier_stream
    reports = _run(service.run_pending_child_runs("alpha", limit=4))
    assert len(reports) == 2, reports
    assert set(entered) == {"A", "B"}
    assert {r["payload"]["status"] for r in reports} == {"succeeded"}
    assert DEFAULT_CHILD_CONCURRENCY >= 2


# ---------------------------------------------------------------------------
# P1-2 & P2: Policy v4 quotas & partial_with_evidence semantics
# ---------------------------------------------------------------------------


def test_policy_v4_quotas_and_staged_profile_budget():
    from backend.agent_child_policy import STAGED_CHILD_POLICY, policy_for_child_profile

    assert CHILD_POLICY_VERSION == "child-policy-v5"
    assert DEFAULT_CHILD_POLICY.max_children_per_parent == 12
    assert DEFAULT_CHILD_POLICY.budget_units[BudgetUnit.MODEL_REQUESTS.value] == 64.0
    assert STAGED_CHILD_POLICY.max_children_per_parent == 12
    assert STAGED_CHILD_POLICY.budget_units[BudgetUnit.MODEL_REQUESTS.value] == 64.0
    assert policy_for_child_profile(CHILD_PROFILE_READONLY) is DEFAULT_CHILD_POLICY
    assert policy_for_child_profile(CHILD_PROFILE_STAGED) is STAGED_CHILD_POLICY


def test_partial_with_evidence_is_distinguishable_from_operational_failure(tmp_path: Path):
    scene = _setup_scene(tmp_path)
    missing = "ent-missing-1"
    entity = scene.story.create_entity(kind="character", name="已知角色", summary="已知说明")
    stream = core_script(
        call_tools=["get_story_rules"],
        output_text=f"已核 {entity['id']}（get_story_rules），缺 {missing}。",
    )
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=scene.journal,
        story_store=scene.story,
        notes_root=scene.notes,
        stream_fn=stream,
        model=None,
        parent_context=scene.context,
        scope_refs=(entity["id"], missing),
        parent_remaining_budget=16.0,
        visible_tool_names=("get_story_rules",),
        child_run_id_factory=lambda: "child-partial-ev",
        material_reader=lambda ref: scene.story.get_entity(str(ref)) if str(ref) == entity["id"] else None,
        call_id="part-call-1",
        model_action_id="part-action-1",
    )
    payload = _run(
        runner.delegate(
            {"instruction": "核对两位角色", "material_refs": (entity["id"], missing), "budget": 4.0}
        )
    )
    # Honest reporting: still failed/partial, never masquerading as complete.
    assert payload["status"] == "failed", payload
    assert payload["completion"] == COMPLETION_PARTIAL, payload
    assert payload["partial"] is True
    assert payload["delivery_state"] == "partial_with_evidence", payload
    assert payload["code"] != "child_run_failed", payload

    row = scene.journal.get_child_run("child-partial-ev")
    projected = public_child_run(row)
    assert projected is not None
    assert projected["delivery_state"] == "partial_with_evidence"
    assert projected["partial"] is True
