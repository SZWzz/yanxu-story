"""Explicit plan/execution boundary contracts for the Agent harness.

0.6.0 P10 起，跑这些计划的是 `CoreHarness`（Python core 引擎）+ `core_script` 那条脚本流：
断言的东西一个字没改 —— 计划阶段先于模型、变更预算由服务端给出、写后不重读就不许报完成。
"""

from __future__ import annotations

import asyncio
import hashlib
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from backend.agent_core.messages import content_text
from backend.agent_core.types import SystemMessage, ToolResultMessage
from backend.agent_harness import build_execution_plan, instructions_for
from backend.agent_runtime.runner import CoreHarness
from backend.agent_store import AgentStore
from backend.agent_tools import (
    AgentLoopCircuitOpen,
    AgentPlanBudgetExceeded,
    AgentPlanPhaseViolation,
    AgentToolContext,
    AgentToolRegistry,
    ToolDefinition,
    ToolLoopGuard,
    build_story_tool_registry,
)
from backend.story_state import StoryStateStore
from core_script import core_script


class _Events:
    """宿主面的 `on_event` 是被 await 的：收集顺序就是作者时间线的顺序。"""

    def __init__(self) -> None:
        self.events: list[Any] = []

    async def __call__(self, event: Any) -> None:
        self.events.append(event)

    @property
    def types(self) -> list[str]:
        return [event.type for event in self.events]

    def results(self, script: Any) -> list[ToolResultMessage]:
        """模型在各次请求里看到的工具结果（按发生顺序）—— 拦截到底有没有回到模型，看这一格。"""
        return [
            message
            for call in script.calls
            for message in call.messages
            if isinstance(message, ToolResultMessage)
        ]


def _plan_guard(
    prompt: str, context_snapshot: dict[str, Any] | None = None, *, max_mutations: int | None = None,
) -> ToolLoopGuard:
    """把服务端那份计划摊成网关读的守卫状态 —— 与 `CoreHarness._begin` 同一步。"""

    plan = build_execution_plan(prompt, context_snapshot or {}, max_mutations=max_mutations)
    guard = ToolLoopGuard()
    guard.configure_plan(max_mutations=plan.max_mutations, require_inspection=plan.requires_inspection)
    return guard


def _tool_results(messages: list[ToolResultMessage]) -> list[tuple[str, bool, str]]:
    return [
        (message.tool_name, bool(message.is_error), message.content[0].text if message.content else "")
        for message in messages
    ]


def test_complex_story_request_gets_a_bounded_plan_before_execution():
    plan = build_execution_plan(
        "请读取本章和人物设定，找出矛盾，修改世界.md 并验证结果。",
        {"chapter_id": "chapter-1"},
    )

    assert plan.mode == "plan_execute"
    assert plan.steps
    assert plan.steps[0].startswith("inspect")
    assert plan.steps[-1].startswith("verify")


def test_simple_request_uses_direct_answer_path():
    plan = build_execution_plan("你好", {})

    assert plan.mode == "direct"
    assert plan.steps == ()


def test_story_direction_request_requires_context_before_agent_question():
    plan = build_execution_plan("继续本章，先问我故事走向", {"chapter_id": "chapter-1"})

    assert plan.mode == "plan_execute"
    assert plan.requires_inspection is True
    assert any("ask_story_direction" in step for step in plan.steps)


def test_story_direction_question_cannot_skip_context_inspection(tmp_path):
    """没读本章上下文之前不许提问：这道门在共享网关那一格，两条引擎共用同一处判定。

    P10 之后 `CoreHarness` 的每一次工具调用都走 `run_gateway_tool` → `registry.invoke_tool_neutral`，
    所以这里先在那座网关上钉住原样的拒绝（异常类型与措辞都不改），再跑一遍真引擎，钉的是
    「被拦下的提问不会变成作者看得见的一张提问卡」。
    """

    registry = build_story_tool_registry()
    args = {
        "chapter_id": "chapter-1",
        "question": "本章接下来要走向哪里？",
        "options": ["追查真相", "承担代价"],
    }
    prompt = "继续本章，先问我故事走向"

    def gateway_context() -> AgentToolContext:
        return AgentToolContext(
            project_id="alpha",
            session_id="session-1",
            turn_id="turn-1",
            run_id="run-1",
            attempt_id="attempt-1",
            store=StoryStateStore(tmp_path, project_id="alpha"),
            notes_root=tmp_path,
            context_snapshot={"chapter_id": "chapter-1"},
            loop_guard=_plan_guard(prompt, {"chapter_id": "chapter-1"}),
            defer_unapproved=True,
        )

    with pytest.raises(AgentPlanPhaseViolation, match="读取"):
        asyncio.run(
            registry.invoke_tool_neutral("ask_story_direction", gateway_context(), "call-1", args)
        )

    script = core_script(
        call_tools=["ask_story_direction"],
        args_for={"ask_story_direction": args},
        output_text="不应在未读取章节时提问。",
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        context_snapshot={"chapter_id": "chapter-1"},
    )
    events = _Events()

    outcome = asyncio.run(
        CoreHarness(registry, stream_fn=script).run(
            prompt=prompt, context=context, on_event=events
        )
    )

    assert outcome.pending is None, "被拦下的提问不许挂成一次等作者回答的交互"
    assert "user_question_required" not in events.types, events.types
    # 计划边界是「这一跑到此为止」的判定，不是给模型的一次报错：再问一次只会让它换个说法再问。
    assert outcome.status == "failed", outcome
    assert outcome.detail["code"] == "agent_plan_phase_violation", outcome.detail
    assert "已阻止本次提问" in outcome.detail["message"], outcome.detail
    assert len(script.calls) == 1, "被拦下之后不许再发第二次模型请求"


def test_broad_story_improvement_is_not_allowed_to_bypass_plan_execute():
    plan = build_execution_plan("帮我完善世界设定、人物设定、关系、故事线", {})

    assert plan.mode == "plan_execute"
    assert plan.max_mutations is None


def test_multi_record_story_plan_does_not_impose_a_fixed_write_count_limit():
    plan = build_execution_plan(
        "六条故事线全部同步到故事线.md，并校验结构化记录",
        {"chapter_id": "chapter-1"},
    )

    assert plan.mode == "plan_execute"
    assert plan.max_mutations is None
    assert plan.requires_inspection is True
    assert plan.requires_verification is True


@pytest.mark.parametrize("limit", [0, 3, 30])
@pytest.mark.parametrize("prompt", ["你来写入吧", "好", ""])
def test_server_can_explicitly_bound_mutating_attempts(limit, prompt):
    assert build_execution_plan(prompt, max_mutations=limit).max_mutations == limit


@pytest.mark.parametrize("limit", [-1, True, 1.5, "12"])
def test_server_mutation_limit_rejects_invalid_values(limit):
    with pytest.raises(ValueError, match="max_mutations"):
        build_execution_plan("写入", max_mutations=limit)


def test_default_plan_instructions_do_not_tell_the_model_to_stop_after_twelve_writes(tmp_path):
    text = instructions_for(_planned_context(tmp_path), build_execution_plan("你来写入吧"))
    assert "at most None" not in text
    assert "mutating tool calls in this batch" not in text
    assert "request/token/time budgets" in text


def test_harness_emits_plan_before_model_events(tmp_path):
    harness = CoreHarness(
        AgentToolRegistry(),
        stream_fn=core_script(output_text="已完成。"),
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        context_snapshot={},
    )

    async def collect():
        events = _Events()
        await harness.run(
            prompt="请读取设定并修改人物.md，最后检查结果。",
            context=context,
            on_event=events,
        )
        return events.events

    events = asyncio.run(collect())

    assert events[0].type == "execution_plan"
    assert events[0].payload["mode"] == "plan_execute"
    assert events[0].payload["mutation_budget"] is None
    # 计划事件必须先于任何模型/工具事件：作者先看见「这一跑打算怎么做」，再看见它做的事。
    assert events[1].type == "request_budget", events[1:]
    assert events[1].payload["fit"] in {True, None}
    # 2026-12-02：harness 在这一步先发 `context_dispatched`（上下文派发），再发工具/模型事件。
    # 判据不变：计划与预算必须在"真正要做的事"之前。
    assert events[2].type in {"context_dispatched", "tool_requested", "assistant_message_delta", "assistant_message_completed"}, events[2:]


def test_resume_keeps_original_plan_when_model_prompt_is_none(tmp_path):
    harness = CoreHarness(
        AgentToolRegistry(),
        stream_fn=core_script(output_text="继续完成。"),
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        context_snapshot={},
    )

    async def collect():
        events = _Events()
        await harness.run(
            prompt=None,
            planning_prompt="请读取设定并修改人物.md，最后检查结果。",
            context=context,
            on_event=events,
        )
        return events.events

    events = asyncio.run(collect())

    assert events[0].payload["mode"] == "plan_execute"


class _NoArgs(BaseModel):
    pass


def _planned_context(tmp_path):
    return AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        authorization_mode="full",
        loop_guard=ToolLoopGuard(),
    )


def _write_then_no_read_registry(applied: list[str]) -> AgentToolRegistry:
    return AgentToolRegistry(
        [
            ToolDefinition(
                name="mutate_story",
                description="Make a story mutation.",
                args_model=_NoArgs,
                category="story.propose",
                access="mutate",
                requires_approval=True,
                handler=lambda _ctx, _args: (applied.append("written"), {"applied": True})[1],
            )
        ]
    )


def test_plan_execute_blocks_mutation_before_inspection(tmp_path):
    """plan_execute 的写入必须先过一遍读取：门在网关，措辞与旧引擎一字不差。"""

    prompt = "请读取设定后修改人物设定。"
    applied: list[str] = []
    registry = _write_then_no_read_registry(applied)

    # 第一层：core 引擎每次调用都经过的那座网关，直接钉它抛出的类型与措辞。
    guard = _plan_guard(prompt)
    blocked_context = replace(_planned_context(tmp_path), loop_guard=guard, defer_unapproved=True)
    with pytest.raises(AgentPlanPhaseViolation, match="读取"):
        asyncio.run(registry.invoke_tool_neutral("mutate_story", blocked_context, "call-1", {}))
    assert applied == [], "被拦下的那一笔不许落到处理器"

    # 第二层：真引擎跑同一条脚本，钉「写没发生」与「模型看得见这次拦截」。
    script = core_script(call_tools=["mutate_story"], output_text="done")
    events = _Events()
    outcome = asyncio.run(
        CoreHarness(registry, stream_fn=script).run(
            prompt=prompt, context=_planned_context(tmp_path), on_event=events
        )
    )

    assert applied == []
    assert outcome.pending is None, "被计划挡住的写入不该变成一次审批等待"
    assert outcome.status == "failed", outcome
    assert outcome.detail["code"] == "agent_plan_phase_violation", outcome.detail
    assert "已阻止本次变更" in outcome.detail["message"], outcome.detail
    assert len(script.calls) == 1, "未检查就写入被挡下之后不许再问模型一次"


def test_chapter_write_preflights_current_revision_when_model_skips_visible_read(tmp_path):
    note = tmp_path / "chapter.md"
    original = "# 第一章\n\n旧正文。\n"
    updated = "# 第一章\n\n新正文。\n"
    note.write_text(original, encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = store.create_chapter(
        note_path="chapter.md",
        title="第一章",
        content_hash=hashlib.sha256(original.encode("utf-8")).hexdigest(),
        content_length=len(original),
    )

    script = core_script(
        call_tools=["write_chapter"],
        args_for={
            "write_chapter": {
                "chapter_id": chapter["id"],
                "content": updated,
                "expected_revision_id": chapter["current_revision_id"],
                "author_message": "作者确认写入",
            }
        },
        output_text="已写入。",
    )
    harness = CoreHarness(
        build_story_tool_registry(),
        stream_fn=script,
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        authorization_mode="full",
        context_snapshot={"chapter_id": chapter["id"]},
    )
    args = {
        "chapter_id": chapter["id"],
        "content": updated,
        "expected_revision_id": chapter["current_revision_id"],
        "author_message": "作者确认写入",
    }
    preview = harness.registry.preview_call(
        "write_chapter",
        context,
        args,
        operation_id="session-1:turn-1:planned-write",
    )
    context = replace(
        context,
        operation_id="session-1:turn-1:planned-write",
        approval_baseline=preview["approval_baseline"],
    )

    events = _Events()
    result = asyncio.run(
        harness.run(
            prompt="写入本章",
            context=context,
            on_event=events,
        )
    )

    assert [message.tool_name for message in events.results(script)] == ["write_chapter"], (
        "模型可以跳过可见读取，但服务端预检必须替它核对当前 revision"
    )
    assert result.output == "已写入。"
    assert note.read_text(encoding="utf-8") == updated


def test_applied_file_operation_is_server_verified_without_redundant_model_read(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "draft.md"
    target.write_text("before", encoding="utf-8")
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story_store)
    session = journal.create_session(authorization_mode="full")
    turn = journal.create_turn(
        session["id"],
        request_id="server-verified-write",
        prompt="写入 draft.md",
    )
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None

    script = core_script(
        call_tools=["write_file"],
        args_for={"write_file": {"path": "draft.md", "content": "after"}},
        output_text="已写入。",
    )
    harness = CoreHarness(
        build_story_tool_registry(),
        stream_fn=script,
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=story_store,
        notes_root=root,
        workspace_root=root,
        authorization_mode="full",
        operation_journal=journal,
        worker_id="worker",
        lease_token=claimed["lease_token"],
        lease_is_valid=lambda: journal.is_attempt_lease_valid(
            claimed["id"], worker_id="worker", lease_token=claimed["lease_token"]
        ),
    )
    events = _Events()

    result = asyncio.run(
        harness.run(
            prompt="请写入 draft.md",
            context=context,
            on_event=events,
        )
    )

    # 「不需要多余的模型重读」在服务端的证据：模型一次读都没发，落库凭据却是服务端给的。
    assert [message.tool_name for message in events.results(script)] == ["write_file"]
    assert result.output == "已写入。"
    assert target.read_text(encoding="utf-8") == "after"
    assert journal.list_operations(turn["id"])[0]["status"] == "applied"


def test_unrelated_read_does_not_count_as_mutation_verification():
    guard = ToolLoopGuard()
    guard.configure_plan(max_mutations=1, require_inspection=True)

    guard.observe_result({"chapter_id": "chapter-1"}, tool_name="read_chapter", read_only=True)
    guard.before_call("write_file", {"path": "draft.md"}, mutating=True)

    assert guard.inspection_complete is True
    assert guard.verification_complete is False


def test_plan_budget_counts_attempts_without_claiming_they_all_committed():
    guard = ToolLoopGuard(max_mutations=1)
    guard.before_call("write_material_change", {"entity_id": "old-preview"}, mutating=True)
    # A handler can reject this admitted attempt as stale. It still consumes
    # the bounded attempt budget, but is not evidence of a committed change.
    with pytest.raises(AgentPlanBudgetExceeded) as caught:
        guard.before_call("write_material_change", {"entity_id": "next"}, mutating=True)
    assert "写入尝试" in str(caught.value)
    assert "已完成" not in str(caught.value)
    assert "已成功提交的变更保留" in str(caught.value)
    assert guard.mutation_count == 1


@pytest.mark.parametrize("stop", ["budget", "inspection", "loop"])
def test_plan_guard_rejection_never_leaves_an_unexecuted_operation_running(tmp_path, stop):
    store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(store)
    session = journal.create_session(authorization_mode="full")
    turn = journal.create_turn(session["id"], request_id=f"guard-{stop}", prompt="写入")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    applied = []
    registry = _write_then_no_read_registry(applied)
    guard = ToolLoopGuard(
        max_mutations=0 if stop == "budget" else 1,
        require_inspection=stop == "inspection",
    )
    if stop == "loop":
        guard.before_call("mutate_story", {}, mutating=True)
    context = replace(
        _planned_context(tmp_path), store=store, operation_journal=journal,
        session_id=session["id"], turn_id=turn["id"], attempt_id=attempt["id"],
        run_id=attempt["run_id"], loop_guard=guard,
        worker_id="worker", lease_token=attempt["lease_token"],
        lease_is_valid=lambda: journal.is_attempt_lease_valid(
            attempt["id"], worker_id="worker", lease_token=attempt["lease_token"]
        ),
    )
    expected = {
        "budget": AgentPlanBudgetExceeded,
        "inspection": AgentPlanPhaseViolation,
        "loop": AgentLoopCircuitOpen,
    }[stop]
    with pytest.raises(expected):
        asyncio.run(registry.invoke_tool_neutral("mutate_story", context, "blocked", {}))
    assert applied == []
    operations = journal.list_operations(turn["id"])
    assert len(operations) == 1
    assert operations[0]["status"] == "failed"
    assert operations[0]["error"]["code"] == expected.code


def test_plan_execute_stops_before_model_request_limit_when_mutation_budget_is_exhausted(tmp_path):
    """变更预算是服务端给的数：超出预算的那几笔一笔都不许落，而且模型看得见原话。

    旧引擎里这一格由 `AgentPlanBudgetExceeded` 直接掀掉整跑；P10 之后 core 把网关的中立结果折成
    一次失败的工具结果（`agent_core/tool_execution._execute_prepared`），所以这里两层都钉：
    网关抛出的类型与措辞一个字不改，引擎那一侧钉「真正落地的写恰好等于计划预算」。
    """

    prompt = "请读取设定并完善世界、人物、关系和故事线。"
    budget = 3  # A deliberate server policy, independent of prompt heuristics.
    assert budget and budget < 26, f"夹具要求预算落在 26 笔之内，实际 {budget}"
    applied: list[str] = []
    definitions = [
        ToolDefinition(
            name="inspect_story",
            description="Inspect current story state.",
            args_model=_NoArgs,
            category="story.read",
            access="read",
            handler=lambda _ctx, _args: {"inspected": True},
        )
    ]
    for index in range(26):

        def handler(_ctx, _args, *, name=f"mutate_{index}"):
            applied.append(name)
            return {"applied": True}

        definitions.append(
            ToolDefinition(
                name=f"mutate_{index}",
                description="Make one story mutation.",
                args_model=_NoArgs,
                category="story.propose",
                access="mutate",
                requires_approval=True,
                handler=handler,
            )
        )
    registry = AgentToolRegistry(definitions)

    # 第一层：core 每次调用都经过的那座网关 —— 预算用尽的那一笔抛出原样的类型与措辞。
    gateway_context = replace(
        _planned_context(tmp_path), loop_guard=_plan_guard(prompt, max_mutations=budget), defer_unapproved=True
    )
    asyncio.run(registry.invoke_tool_neutral("inspect_story", gateway_context, "call-inspect", {}))
    for index in range(budget):
        asyncio.run(registry.invoke_tool_neutral(f"mutate_{index}", gateway_context, f"call-{index}", {}))
    assert len(applied) == budget
    with pytest.raises(AgentPlanBudgetExceeded, match="变更预算"):
        asyncio.run(registry.invoke_tool_neutral(f"mutate_{budget}", gateway_context, f"call-{budget}", {}))
    assert len(applied) == budget, "预算之外的第 N+1 笔不许落到处理器"

    # 第二层：整跑过 Python core，钉住「落地的写恰好等于预算」与「那句原话成为这一跑的终态」。
    applied.clear()
    script = core_script(
        call_tools=["inspect_story", *(f"mutate_{index}" for index in range(26))],
        output_text="done",
    )
    events = _Events()
    outcome = asyncio.run(
        CoreHarness(registry, stream_fn=script, max_mutations=budget).run(
            prompt=prompt, context=_planned_context(tmp_path), on_event=events
        )
    )

    assert len(applied) == budget, f"落地的写必须恰好等于预算 {budget}，实际 {len(applied)}"
    assert outcome.status == "failed", outcome
    assert outcome.detail["code"] == "agent_plan_budget_exhausted", outcome.detail
    assert "变更预算" in outcome.detail["message"], outcome.detail
    assert "assistant_message_completed" not in events.types, "被预算砍断的一跑不许报完成"


@pytest.mark.parametrize("request_limit", [1, 4])
def test_default_plan_can_commit_more_than_twenty_four_changes_with_request_limit_intact(tmp_path, request_limit):
    store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(store)
    session = journal.create_session(authorization_mode="full")
    turn = journal.create_turn(session["id"], request_id="large-authorized-plan", prompt="你来写入吧")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    applied = []
    definitions = [ToolDefinition(
        name="inspect_story", description="Inspect state", args_model=_NoArgs,
        category="story.read", access="read", handler=lambda _ctx, _args: {"inspected": True},
    )]
    for index in range(26):
        def handler(_ctx, _args, *, record=index):
            applied.append(record)
            return {"applied": True, "record": record}
        definitions.append(ToolDefinition(
            name=f"mutate_{index}", description="Authorized update", args_model=_NoArgs,
            category="story.propose", access="mutate", requires_approval=True,
            sequential=True, handler=handler,
        ))
    script = core_script(
        call_tools=["inspect_story", *(f"mutate_{index}" for index in range(26))],
        output_text="已核对全部变更。",
    )
    context = replace(
        _planned_context(tmp_path), store=store, operation_journal=journal,
        session_id=session["id"], turn_id=turn["id"], attempt_id=attempt["id"],
        run_id=attempt["run_id"], worker_id="worker", lease_token=attempt["lease_token"],
        lease_is_valid=lambda: journal.is_attempt_lease_valid(
            attempt["id"], worker_id="worker", lease_token=attempt["lease_token"]
        ),
    )
    events = _Events()
    legacy_instruction = SystemMessage(content=(
        "Follow author permissions. The server permits at most 12 mutating tool calls in this batch; "
        "continue in a smaller follow-up task after that budget is used."
    ))
    history = [legacy_instruction]
    outcome = asyncio.run(CoreHarness(
        AgentToolRegistry(definitions), stream_fn=script, max_turns=request_limit,
    ).run(prompt="你来写入吧", context=context, on_event=events, message_history=history))
    assert history == [legacy_instruction]
    model_instructions = [m for m in script.calls[0].messages
                          if isinstance(m, SystemMessage) and content_text(m.content).strip()]
    assert model_instructions[0] is legacy_instruction
    assert "no fixed mutation-count cap" in content_text(model_instructions[-1].content)
    assert applied == list(range(26))
    assert len(journal.list_operations(turn["id"])) == 26
    assert {op["status"] for op in journal.list_operations(turn["id"])} == {"applied"}
    if request_limit == 1:
        assert outcome.status == "failed"
        assert outcome.detail["code"] == "usage_limit_exceeded"
        assert len(script.calls) == 1
        assert "assistant_message_completed" not in events.types
    else:
        assert outcome.status == "completed"
        assert outcome.output == "已核对全部变更。"
        assert len(script.calls) == 2


def test_plan_execute_requires_a_read_after_mutation_before_completion(tmp_path):
    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="inspect_story",
                description="Inspect current story state.",
                args_model=_NoArgs,
                category="story.read",
                access="read",
                handler=lambda _ctx, _args: {"inspected": True},
            ),
            ToolDefinition(
                name="mutate_story",
                description="Make a story mutation.",
                args_model=_NoArgs,
                category="story.propose",
                access="mutate",
                requires_approval=True,
                handler=lambda _ctx, _args: {"applied": True},
            ),
        ]
    )
    harness = CoreHarness(
        registry,
        stream_fn=core_script(
            call_tools=["inspect_story", "mutate_story"],
            output_text="done",
        ),
    )

    async def run_once():
        await harness.run(
            prompt="请读取设定并修改人物设定。",
            context=_planned_context(tmp_path),
            on_event=_Events(),
        )

    with pytest.raises(AgentPlanPhaseViolation, match="读取结果"):
        asyncio.run(run_once())
