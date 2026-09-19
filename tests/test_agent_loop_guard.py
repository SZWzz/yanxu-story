"""Harness loop-safety contracts."""

from __future__ import annotations

import pytest
from pydantic import BaseModel
from pydantic_ai.models.test import TestModel

from backend.agent_harness import AgentHarness
from backend.agent_tools import (
    AgentLoopCircuitOpen,
    AgentToolContext,
    AgentToolRegistry,
    ToolDefinition,
    ToolLoopGuard,
)
from backend.story_state import StoryStateStore


class _NoArgs(BaseModel):
    pass


def test_duplicate_tool_arguments_open_the_circuit_on_second_attempt():
    guard = ToolLoopGuard()

    guard.before_call("search_story_context", {"query": "时间"})
    with pytest.raises(AgentLoopCircuitOpen, match="重复"):
        guard.before_call("search_story_context", {"query": "时间"})


def test_three_consecutive_empty_results_open_the_circuit():
    guard = ToolLoopGuard()

    for index in range(3):
        guard.before_call("search_story_context", {"query": f"q-{index}"})
        if index < 2:
            guard.observe_result({})
        else:
            with pytest.raises(AgentLoopCircuitOpen, match="空结果"):
                guard.observe_result([])


def test_repeated_non_empty_state_opens_the_circuit_before_the_hard_limit():
    guard = ToolLoopGuard(max_identical_state_consecutive=2)

    guard.before_call("list_story_entities", {})
    guard.observe_result({"entities": [{"id": "ent-1"}]}, read_only=True)
    guard.before_call("list_story_entities", {"page": 2})
    with pytest.raises(AgentLoopCircuitOpen, match="无进展|状态"):
        guard.observe_result({"entities": [{"id": "ent-1"}]}, read_only=True)


def test_repeated_error_payloads_do_not_count_as_converged_read_state():
    guard = ToolLoopGuard(max_identical_state_consecutive=2)
    error_result = {"error": "payload_too_large", "limit": 20_000}

    guard.before_call("get_current_context", {})
    guard.observe_result(error_result, read_only=True)
    guard.before_call("get_story_rules", {})
    guard.observe_result(error_result, read_only=True)


def test_alternating_states_are_treated_as_oscillation():
    guard = ToolLoopGuard(max_identical_state_consecutive=3)

    for index, state in enumerate(("a", "b", "a", "b")):
        guard.before_call("read_story", {"index": index})
        if state == "b" and index == 3:
            with pytest.raises(AgentLoopCircuitOpen, match="振荡"):
                guard.observe_result({"state": state}, read_only=True)
        else:
            guard.observe_result({"state": state}, read_only=True)


def test_harness_propagates_duplicate_circuit_as_terminal_signal(tmp_path):
    registry = AgentToolRegistry()

    async def empty_tool(_context, _args):
        return {"results": []}

    registry.register(
        ToolDefinition(
            name="empty_search",
            description="Return an empty result.",
            args_model=_NoArgs,
            category="test",
            access="read",
            handler=empty_tool,
        )
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        loop_guard=ToolLoopGuard(),
    )

    async def run_once():
        return await AgentHarness(
            registry,
            model_factory=lambda _request: TestModel(
                call_tools=["empty_search", "empty_search"],
                custom_output_text="done",
            ),
        ).run(prompt="重复检索", context=context, on_event=lambda _event: None)

    with pytest.raises(AgentLoopCircuitOpen, match="重复"):
        import asyncio

        asyncio.run(run_once())
