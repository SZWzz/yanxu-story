from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from backend import agent_goals, agent_tool_goals
from backend.agent_tool_schemas import CreateGoalArgs, GetGoalArgs, UpdateGoalArgs


class Runtime:
    def __init__(self, root):
        self.config = {"storage": {"notes_dir": str(root)}}


def _context(tool_call_id="call-1"):
    return SimpleNamespace(
        project_id="novel",
        session_id="session-1",
        tool_call_id=tool_call_id,
        context_snapshot={"principal": "author"},
    )


def test_goal_store_lives_in_the_vault_and_tools_control_it(tmp_path, monkeypatch):
    runtime = Runtime(tmp_path)
    monkeypatch.setattr(agent_goals, "current_runtime", lambda: runtime)

    created = asyncio.run(agent_tool_goals.create_goal(_context(), CreateGoalArgs(objective="完成第一卷", max_rounds=3)))
    assert created["goal"]["status"] == "active"
    assert created["goal"]["max_rounds"] == 3
    assert (tmp_path / ".storyide" / "goals.sqlite3").is_file()

    read = asyncio.run(agent_tool_goals.get_goal(_context(), GetGoalArgs()))
    assert read["goal"]["goal"]["objective"] == "完成第一卷"

    updated = asyncio.run(agent_tool_goals.update_goal(_context(), UpdateGoalArgs(action="pause")))
    assert updated["goal"]["status"] == "paused"

    with pytest.raises(Exception) as caught:
        asyncio.run(agent_tool_goals.update_goal(
            _context("call-complete"), UpdateGoalArgs(action="complete", summary="第一卷完成", expected_version=updated["goal"]["control_version"]),
        ))
    assert "goal_completion_requires_author" in str(caught.value)
    assert asyncio.run(agent_tool_goals.get_goal(_context(), GetGoalArgs()))["goal"]["goal"]["status"] == "paused"


def test_only_one_live_goal_per_session(tmp_path, monkeypatch):
    runtime = Runtime(tmp_path)
    monkeypatch.setattr(agent_goals, "current_runtime", lambda: runtime)
    asyncio.run(agent_tool_goals.create_goal(_context(), CreateGoalArgs(objective="目标一")))

    with pytest.raises(Exception) as caught:
        asyncio.run(agent_tool_goals.create_goal(_context("call-2"), CreateGoalArgs(objective="目标二")))
    assert "goal_conflict" in str(caught.value)
