"""TDD tests for subagent truncation recovery, 16-req budget cap, 40k artifact read, and get_story_rules modules filter."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from yanxu_harness.tasks import BudgetUnit

from backend.agent_child_policy import (
    CHILD_POLICY_VERSION,
    DEFAULT_CHILD_POLICY,
    ChildRequest,
)
from backend.agent_child_runner import (
    COMPLETION_NONE,
    COMPLETION_PARTIAL,
    READONLY_CHILD_INSTRUCTIONS,
    STAGED_CHILD_INSTRUCTIONS,
    STOP_OUTPUT_TRUNCATED,
    ReadonlyChildRunner,
    _FinalizationState,
    _extract_last_assistant_text,
    _finalization_message,
    _last_assistant_stop_reason,
)
from backend.agent_harness import canonical_instructions_for_fingerprint, instructions_for
from backend.agent_runtime.artifact_read_tool import (
    ARTIFACT_READ_RESULT_HEADROOM,
    SESSION_ARTIFACT_READ_MAX_CHARS,
    ArtifactReadArgs,
    artifact_read_tool,
    session_artifact_read_tool,
)
from backend.agent_runtime.resume_messages import _child_wait_result
from backend.agent_runtime.tool_output_store import AgentToolOutputStore, bounded_view_for
from backend.agent_store import AgentStore
from backend.agent_tool_schemas import DelegateReadonlyAnalysisArgs, GetStoryRulesArgs
from backend.agent_tool_story_reads import _get_story_rules
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.story_state import StoryStateStore
from yanxu_harness.core.types import ToolCall
from yanxu_harness.tools.artifact_read import DEFAULT_MAX_CHARS


def _run(coro):
    return asyncio.run(coro)


def _bare_runner(tmp_path: Path) -> ReadonlyChildRunner:
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    ctx = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=story,
        notes_root=tmp_path / "notes",
        workspace_root=tmp_path / "notes",
        operation_journal=journal,
        authorization_mode="auto",
        context_snapshot={"scope": "author"},
    )
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=journal,
        story_store=story,
        notes_root=tmp_path / "notes",
        stream_fn=None,
        model=None,
        parent_context=ctx,
        scope_refs=(),
        parent_remaining_budget=16.0,
        visible_tool_names=(),
        child_run_id_factory=lambda: "child-trunc-1",
    )
    runner._last_materials = []
    runner._last_failure_code = ""
    return runner


# ---------------------------------------------------------------------------
# Item 1: truncation recovery & finalization prompt
# ---------------------------------------------------------------------------


def test_extract_last_assistant_text_and_stop_reason_handle_dict_and_string() -> None:
    history_blocks = [
        {"role": "user", "content": "请核查"},
        {
            "role": "assistant",
            "stop_reason": "length",
            "content": [
                {"type": "thinking", "thinking": "先看下人物"},
                {"type": "text", "text": "已核查结论第一部分。"},
                {"type": "text", "text": "第二部分尚未写完"},
            ],
        },
    ]
    assert _extract_last_assistant_text(history_blocks) == "已核查结论第一部分。第二部分尚未写完"
    assert _last_assistant_stop_reason(history_blocks) == "length"

    history_str = [
        {"role": "assistant", "stop_reason": "stop", "content": "  字符串结论  "},
    ]
    assert _extract_last_assistant_text(history_str) == "字符串结论"
    assert _last_assistant_stop_reason(history_str) == "stop"

    assert _extract_last_assistant_text([{"role": "user", "content": "hi"}]) == ""
    assert _last_assistant_stop_reason([{"role": "user", "content": "hi"}]) == ""


def test_completion_facts_recovers_truncated_output_from_output_incomplete(tmp_path: Path) -> None:
    runner = _bare_runner(tmp_path)
    runner._last_failure_code = "output_incomplete"
    history = [
        {
            "role": "assistant",
            "stop_reason": "length",
            "content": [{"type": "text", "text": "这是被截断前已经写出的8000字有效结论。"}],
        }
    ]
    outcome = SimpleNamespace(status="failed", output="")
    finalization = _FinalizationState(granted=8.0, charged=8.0, final_request_used=True)

    facts = runner._completion_facts(
        outcome=outcome,
        history=history,
        used=8.0,
        granted=8.0,
        finalization=finalization,
        archive_head={},
    )
    assert facts["completion"] == COMPLETION_PARTIAL
    assert facts["stop_reason"] == STOP_OUTPUT_TRUNCATED
    assert facts["findings"] == "这是被截断前已经写出的8000字有效结论。"
    assert facts["finalization"]["final_request_used"] is True
    assert any("长度上限被截断" in item for item in facts["unverified"])
    assert not any("没有产出可交付的正文" in item for item in facts["unverified"])


def test_completion_facts_recovers_truncated_output_from_history_stop_reason_length(tmp_path: Path) -> None:
    runner = _bare_runner(tmp_path)
    runner._last_failure_code = ""
    history = [
        {
            "role": "assistant",
            "stop_reason": "length",
            "content": "只来得及写出半份报告。",
        }
    ]
    outcome = SimpleNamespace(status="failed", output="")
    finalization = _FinalizationState(granted=8.0, charged=3.0, final_request_used=False)

    facts = runner._completion_facts(
        outcome=outcome,
        history=history,
        used=3.0,
        granted=8.0,
        finalization=finalization,
        archive_head={},
    )
    assert facts["completion"] == COMPLETION_PARTIAL
    assert facts["stop_reason"] == STOP_OUTPUT_TRUNCATED
    assert facts["findings"] == "只来得及写出半份报告。"
    assert any("长度上限被截断" in item for item in facts["unverified"])
    assert not any("额度未用完就停了" in item for item in facts["unverified"])


def test_completion_facts_empty_output_incomplete_stays_none_with_truncated_stop_reason(tmp_path: Path) -> None:
    runner = _bare_runner(tmp_path)
    runner._last_failure_code = "output_incomplete"
    outcome = SimpleNamespace(status="failed", output="")
    finalization = _FinalizationState(granted=8.0, charged=8.0, final_request_used=True)

    facts = runner._completion_facts(
        outcome=outcome,
        history=[],
        used=8.0,
        granted=8.0,
        finalization=finalization,
        archive_head={},
    )
    assert facts["completion"] == COMPLETION_NONE
    assert facts["stop_reason"] == STOP_OUTPUT_TRUNCATED
    assert any("没有产出可交付的正文" in item for item in facts["unverified"])


def test_execute_and_child_wait_result_preserve_truncated_findings(tmp_path: Path) -> None:
    from backend.agent_child_scope import build_scope_fact
    from backend.agent_runtime.artifact_read_tool import ARTIFACT_READ_TOOL_NAME

    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(
        session["id"],
        request_id="req-trunc",
        prompt="核查全书规则",
        provider="stub",
        model="stub-model",
    )
    attempt = journal.get_attempt(turn["current_attempt_id"])
    assert attempt is not None

    ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=tmp_path / "notes",
        workspace_root=tmp_path / "notes",
        operation_journal=journal,
        authorization_mode="auto",
        context_snapshot={"scope": "author"},
    )
    scope_fact = build_scope_fact({"scope": "author"})

    async def _fake_stream(*_args, **_kwargs):  # pragma: no cover - never called
        raise AssertionError("should not be called")

    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=journal,
        story_store=story,
        notes_root=tmp_path / "notes",
        stream_fn=_fake_stream,
        model=None,
        parent_context=ctx,
        scope_fact=scope_fact,
        scope_refs=(),
        scope_validator=lambda _ref: True,
        parent_remaining_budget=16.0,
        visible_tool_names=("get_story_rules", ARTIFACT_READ_TOOL_NAME),
        child_run_id_factory=lambda: "child-trunc-e2e",
        root_task_id=turn["id"],
        root_budget_limit=64.0,
    )

    started = _run(
        runner.start(
            {
                "instruction": "核查世界观冲突",
                "material_refs": [],
                "tools": ["get_story_rules"],
                "budget": 8.0,
                "call_id": "call-trunc",
                "model_action_id": "act-trunc",
            }
        )
    )
    assert started["status"] == "waiting", started
    child_run_id = started["child_run_id"]

    # Inject a simulated truncated run where outcome.output is empty but history holds the text.
    recovered_text = "已保留的截断前分析正文：世界观时间线存在两处不一致。"

    async def _fake_run_child(plan, request, **kwargs):
        runner._last_failure_code = "output_incomplete"
        history = [
            {
                "role": "assistant",
                "stop_reason": "length",
                "content": [{"type": "text", "text": recovered_text}],
            }
        ]
        outcome = SimpleNamespace(status="failed", output="")
        finalization = _FinalizationState(granted=8.0, charged=8.0, final_request_used=True)
        facts = runner._completion_facts(
            outcome=outcome,
            history=history,
            used=8.0,
            granted=8.0,
            finalization=finalization,
            archive_head={},
        )
        return "failed", 8.0, history, facts

    runner._run_child = _fake_run_child  # type: ignore[method-assign]
    payload = _run(runner.execute(child_run_id))

    assert payload["status"] == "failed"
    assert payload["code"] == "output_incomplete"
    assert payload["completion"] == COMPLETION_PARTIAL
    assert payload["stop_reason"] == STOP_OUTPUT_TRUNCATED
    assert payload["findings"] == recovered_text
    assert payload["partial"] is True

    # Verify _child_wait_result surfaces the recovered partial findings to the parent turn.
    call = ToolCall(id="call-trunc", name="delegate_readonly_analysis", arguments={})
    decision = {
        "child_status": "failed",
        "code": payload["code"],
        "reason": "输出被截断",
        "result": {
            "findings": payload["findings"],
            "sources": payload["sources"],
            "completion": payload["completion"],
            "stop_reason": payload["stop_reason"],
            "checked": payload["checked"],
            "unverified": payload["unverified"],
            "budget": payload["budget"],
        },
        "version": payload["version"],
    }
    msg = _child_wait_result(call, {"interaction_id": "ix-1"}, decision)
    assert not isinstance(msg, str)
    import json

    body = json.loads(msg.content[0].text)
    assert body["completion"] == COMPLETION_PARTIAL
    assert body["stop_reason"] == STOP_OUTPUT_TRUNCATED
    assert body["partial"]["findings"] == recovered_text
    assert body["partial"]["completion"] == COMPLETION_PARTIAL
    assert body["partial"]["stop_reason"] == STOP_OUTPUT_TRUNCATED


def test_finalization_message_asks_for_brief_thinking_and_concise_output() -> None:
    msg = _finalization_message(granted=16.0, charged=15.0, read_sources=[])
    text = msg.content
    assert "简短" in text or "推理" in text or "思考" in text
    assert '"completion"' in text


# ---------------------------------------------------------------------------
# Item 2: budget policy v3 (16), 40k session artifact.read, delegation guidance
# ---------------------------------------------------------------------------


def test_child_policy_v3_and_delegation_args_support_16_requests() -> None:
    assert DEFAULT_CHILD_POLICY.budget_units[BudgetUnit.MODEL_REQUESTS.value] == 64.0
    assert CHILD_POLICY_VERSION == "child-policy-v5"
    assert ChildRequest(instruction="核对").budget_amount == 48.0
    assert DelegateReadonlyAnalysisArgs(instruction="核对").budget == 48.0
    assert DelegateReadonlyAnalysisArgs(instruction="核对", budget=16.0).budget == 16.0


def test_session_artifact_read_tool_uses_40k_window_while_keeping_helper_default(tmp_path: Path) -> None:
    assert SESSION_ARTIFACT_READ_MAX_CHARS == 40_000
    reg_tool = session_artifact_read_tool()
    assert reg_tool.max_result_chars == SESSION_ARTIFACT_READ_MAX_CHARS + ARTIFACT_READ_RESULT_HEADROOM

    # Explicit helper default remains backward-compatible.
    helper_tool = artifact_read_tool(object())  # type: ignore[arg-type]
    assert helper_tool.max_result_chars == DEFAULT_MAX_CHARS + ARTIFACT_READ_RESULT_HEADROOM

    # Live session read returns up to 40,000 chars in one step.
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    store = AgentToolOutputStore(journal, session_id=session["id"])
    big_text = "字" * 55_000
    view = bounded_view_for(
        store,
        big_text,
        call_id="call-big",
        tool_name="get_story_rules",
        head_chars=1_000,
        tail_chars=1_000,
        max_chars=4_000,
    )
    ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id="",
        run_id="r1",
        attempt_id="a1",
        store=story,
        notes_root=tmp_path / "notes",
        workspace_root=tmp_path / "notes",
        operation_journal=journal,
        authorization_mode="auto",
    )
    res = reg_tool.handler(ctx, ArtifactReadArgs(artifact_ref=view.ref.artifact_id, offset=0))
    body = res["content"][0]["text"]
    window = body.split("\n", 1)[1].split("\n[next offset: ", 1)[0]
    assert res["details"]["returned_from"] == 0
    assert len(window) == 40_000
    assert res["details"]["truncated"] is True


def test_delegation_descriptions_and_instructions_mention_cap_and_splitting(tmp_path: Path) -> None:
    registry = build_story_tool_registry()
    ro = registry.get("delegate_readonly_analysis")
    st = registry.get("delegate_staged_task")
    assert "64" in ro.description
    assert "split" in ro.description
    assert "64" in st.description
    assert "split" in st.description

    story = StoryStateStore(tmp_path, project_id="alpha")
    def _ctx(enabled: bool) -> AgentToolContext:
        return AgentToolContext(
            project_id="alpha",
            session_id="s1",
            turn_id="t1",
            run_id="r1",
            attempt_id="a1",
            store=story,
            notes_root=tmp_path,
            workspace_root=tmp_path,
            authorization_mode="auto",
            context_snapshot={
                "_team_collaboration_enabled": enabled,
                "_team_collaboration_source": "author" if enabled else "none",
                "_team_collaboration_licensed": True,
            },
        )

    enabled_text = instructions_for(_ctx(True))
    standby_text = instructions_for(_ctx(False))
    assert "64" in enabled_text and "48" in enabled_text
    assert "64" in standby_text and "48" in standby_text
    assert canonical_instructions_for_fingerprint(enabled_text) == canonical_instructions_for_fingerprint(standby_text)


# ---------------------------------------------------------------------------
# Item 3: get_story_rules optional modules filter
# ---------------------------------------------------------------------------


def test_get_story_rules_supports_modules_filter_and_backward_compat(tmp_path: Path) -> None:
    registry = build_story_tool_registry()
    assert registry.get("get_story_rules").args_model is GetStoryRulesArgs

    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    (notes / "世界.md").write_text("## 世界规则\n\n- 潮汐守恒。\n", encoding="utf-8")
    (notes / "人物.md").write_text("## 人物\n\n### 林舟\n- 类型：人物\n- 简介：守塔人\n", encoding="utf-8")
    story = StoryStateStore(tmp_path, project_id="alpha")
    ctx = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=story,
        notes_root=notes,
        workspace_root=notes,
        authorization_mode="auto",
        context_snapshot={"scope": "author"},
    )

    # No args / empty list returns all modules identically.
    full_none = _run(_get_story_rules(ctx, GetStoryRulesArgs()))
    full_empty = _run(_get_story_rules(ctx, GetStoryRulesArgs(modules=[])))
    assert len(full_none["documents"]) == 5
    assert full_none == full_empty

    # Filtering by modules returns only matched documents, preserves full summary & available_modules.
    filtered = _run(_get_story_rules(ctx, GetStoryRulesArgs(modules=["World", " entities ", "WORLD"])))
    assert set(filtered["documents"].keys()) == {"world", "entities"}
    assert set(filtered["available_modules"]) == set(full_none["documents"].keys())
    assert filtered["summary"] == full_none["summary"]
    assert "unknown_modules" not in filtered

    # Unknown modules do not crash and are reported.
    with_unknown = _run(_get_story_rules(ctx, GetStoryRulesArgs(modules=["world", "nonexistent"])))
    assert set(with_unknown["documents"].keys()) == {"world"}
    assert with_unknown["unknown_modules"] == ["nonexistent"]
    assert "available_modules" in with_unknown

    # Child instructions mention using modules=[...].
    assert "get_story_rules(modules=" in READONLY_CHILD_INSTRUCTIONS
    assert "get_story_rules(modules=" in STAGED_CHILD_INSTRUCTIONS
