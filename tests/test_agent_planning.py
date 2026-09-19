"""Explicit plan/execution boundary contracts for the Agent harness."""

from __future__ import annotations

import asyncio
import hashlib

import pytest
from pydantic import BaseModel
from pydantic_ai.models.test import TestModel

from backend.agent_harness import AgentHarness, build_execution_plan
from backend.agent_store import AgentStore
from backend.agent_tools import (
    AgentPlanBudgetExceeded,
    AgentPlanPhaseViolation,
    AgentToolContext,
    AgentToolRegistry,
    ToolDefinition,
    ToolLoopGuard,
    build_story_tool_registry,
)
from backend.story_state import StoryStateStore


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
    class DirectionModel(TestModel):
        def gen_tool_args(self, tool_def):
            if tool_def.name == "ask_story_direction":
                return {
                    "chapter_id": "chapter-1",
                    "question": "本章接下来要走向哪里？",
                    "options": ["追查真相", "承担代价"],
                }
            return super().gen_tool_args(tool_def)

    harness = AgentHarness(
        build_story_tool_registry(),
        model_factory=lambda _request: DirectionModel(
            call_tools=["ask_story_direction"],
            custom_output_text="不应在未读取章节时提问。",
        ),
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

    async def run_once():
        await harness.run(
            prompt="继续本章，先问我故事走向",
            context=context,
            on_event=lambda _event: None,
        )

    with pytest.raises(AgentPlanPhaseViolation, match="读取"):
        asyncio.run(run_once())


def test_broad_story_improvement_is_not_allowed_to_bypass_plan_execute():
    plan = build_execution_plan("帮我完善世界设定、人物设定、关系、故事线", {})

    assert plan.mode == "plan_execute"
    assert plan.max_mutations >= 12


def test_multi_record_story_plan_reserves_headroom_for_repairs():
    plan = build_execution_plan(
        "六条故事线全部同步到故事线.md，并校验结构化记录",
        {"chapter_id": "chapter-1"},
    )

    assert plan.mode == "plan_execute"
    assert plan.max_mutations >= 16
    assert plan.max_mutations <= 24


def test_harness_emits_plan_before_model_events(tmp_path):
    harness = AgentHarness(
        AgentToolRegistry(),
        model_factory=lambda _request: TestModel(custom_output_text="已完成。"),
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
        events = []
        await harness.run(
            prompt="请读取设定并修改人物.md，最后检查结果。",
            context=context,
            on_event=events.append,
        )
        return events

    events = asyncio.run(collect())

    assert events[0].type == "execution_plan"
    assert events[0].payload["mode"] == "plan_execute"
    assert events[0].payload["mutation_budget"] >= 12


def test_resume_keeps_original_plan_when_model_prompt_is_none(tmp_path):
    harness = AgentHarness(
        AgentToolRegistry(),
        model_factory=lambda _request: TestModel(custom_output_text="继续完成。"),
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
        events = []
        await harness.run(
            prompt=None,
            planning_prompt="请读取设定并修改人物.md，最后检查结果。",
            context=context,
            on_event=events.append,
        )
        return events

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


def test_plan_execute_blocks_mutation_before_inspection(tmp_path):
    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="mutate_story",
                description="Make a story mutation.",
                args_model=_NoArgs,
                category="story.propose",
                access="mutate",
                requires_approval=True,
                handler=lambda _ctx, _args: {"applied": True},
            )
        ]
    )
    harness = AgentHarness(
        registry,
        model_factory=lambda _request: TestModel(
            call_tools=["mutate_story"],
            custom_output_text="done",
        ),
    )

    async def run_once():
        await harness.run(
            prompt="请读取设定后修改人物设定。",
            context=_planned_context(tmp_path),
            on_event=lambda _event: None,
        )

    with pytest.raises(AgentPlanPhaseViolation, match="读取"):
        asyncio.run(run_once())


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

    class ChapterWriteModel(TestModel):
        def gen_tool_args(self, tool_def):
            if tool_def.name == "write_chapter":
                return {
                    "chapter_id": chapter["id"],
                    "content": updated,
                    "expected_revision_id": chapter["current_revision_id"],
                    "author_message": "作者确认写入",
                }
            return super().gen_tool_args(tool_def)

    harness = AgentHarness(
        build_story_tool_registry(),
        model_factory=lambda _request: ChapterWriteModel(
            call_tools=["write_chapter"],
            custom_output_text="已写入。",
        ),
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

    result = asyncio.run(
        harness.run(
            prompt="写入本章",
            context=context,
            on_event=lambda _event: None,
        )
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

    class FileWriteModel(TestModel):
        def gen_tool_args(self, tool_def):
            if tool_def.name == "write_file":
                return {"path": "draft.md", "content": "after"}
            return super().gen_tool_args(tool_def)

    harness = AgentHarness(
        build_story_tool_registry(),
        model_factory=lambda _request: FileWriteModel(
            call_tools=["write_file"],
            custom_output_text="已写入。",
        ),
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

    result = asyncio.run(
        harness.run(
            prompt="请写入 draft.md",
            context=context,
            on_event=lambda _event: None,
        )
    )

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


def test_plan_execute_stops_before_model_request_limit_when_mutation_budget_is_exhausted(tmp_path):
    definitions = []
    for index in range(26):
        definitions.append(
            ToolDefinition(
                name=f"mutate_{index}",
                description="Make one story mutation.",
                args_model=_NoArgs,
                category="story.propose",
                access="mutate",
                requires_approval=True,
                handler=lambda _ctx, _args: {"applied": True},
            )
        )
    definitions.insert(
        0,
        ToolDefinition(
            name="inspect_story",
            description="Inspect current story state.",
            args_model=_NoArgs,
            category="story.read",
            access="read",
            handler=lambda _ctx, _args: {"inspected": True},
        ),
    )
    registry = AgentToolRegistry(definitions)
    harness = AgentHarness(
        registry,
        model_factory=lambda _request: TestModel(
            call_tools=["inspect_story", *(f"mutate_{index}" for index in range(26))],
            custom_output_text="done",
        ),
    )

    async def run_once():
        await harness.run(
            prompt="请读取设定并完善世界、人物、关系和故事线。",
            context=_planned_context(tmp_path),
            on_event=lambda _event: None,
        )

    with pytest.raises(AgentPlanBudgetExceeded, match="变更预算"):
        asyncio.run(run_once())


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
    harness = AgentHarness(
        registry,
        model_factory=lambda _request: TestModel(
            call_tools=["inspect_story", "mutate_story"],
            custom_output_text="done",
        ),
    )

    async def run_once():
        await harness.run(
            prompt="请读取设定并修改人物设定。",
            context=_planned_context(tmp_path),
            on_event=lambda _event: None,
        )

    with pytest.raises(AgentPlanPhaseViolation, match="读取结果"):
        asyncio.run(run_once())
