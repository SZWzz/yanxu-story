from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from yanxu_harness.goals import GoalService, MemoryGoalStore

from backend import agent_goals, agent_tool_goals
from backend.agent_tool_schemas import CreateGoalArgs, GetGoalArgs, UpdateGoalArgs
from backend.story_state import StoryStateStore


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


@pytest.mark.parametrize("operation", ["create", "get", "preview", "update"])
def test_goal_tools_bind_to_the_callers_vault_even_for_identical_session_ids(tmp_path, monkeypatch, operation):
    runtime_a, runtime_b = Runtime(tmp_path / "a"), Runtime(tmp_path / "b")
    monkeypatch.setattr(agent_goals, "current_runtime", lambda: runtime_a)
    ctx = _context()
    ctx.store = StoryStateStore(tmp_path / "b", project_id=ctx.project_id)
    goals_a = agent_goals.goal_service_for_runtime(runtime_a)
    goals_b = agent_goals.goal_service_for_runtime(runtime_b)

    async def scenario():
        async def seed(service, objective):
            return await service.create_goal(
                namespace=ctx.project_id, session_id=ctx.session_id,
                principal="author", request_id="seed", objective=objective,
            )

        first = await seed(goals_a, "A 初稿")
        await goals_a.update_goal(
            ctx.project_id, ctx.session_id, action="edit", expected_version=first.control_version,
            principal="author", request_id="edit", objective="A 私有目标",
        )
        if operation == "create":
            await agent_tool_goals.create_goal(ctx, CreateGoalArgs(objective="B 目标"))
        else:
            second = await seed(goals_b, "B 目标")
            if operation == "get":
                read = await agent_tool_goals.get_goal(ctx, GetGoalArgs())
                assert read["goal"]["goal"]["objective"] == "B 目标"
            elif operation == "preview":
                preview = agent_tool_goals.preview_update_goal(ctx, UpdateGoalArgs(action="pause"))
                assert preview["approval_baseline"]["expected_version"] == second.control_version
            elif operation == "update":
                await agent_tool_goals.update_goal(ctx, UpdateGoalArgs(action="pause"))

        a = await goals_a.read_live_goal(ctx.project_id, ctx.session_id)
        b = await goals_b.read_live_goal(ctx.project_id, ctx.session_id)
        assert a.objective == "A 私有目标" and a.status.value == "active"
        assert b.objective == "B 目标"
        assert b.status.value == ("paused" if operation == "update" else "active")

    asyncio.run(scenario())
    assert agent_goals.goal_service_for_runtime(runtime_a) is goals_a


def test_goal_tools_reuse_the_matching_runtime_service(tmp_path, monkeypatch):
    runtime = Runtime(tmp_path)
    runtime.goal_service = GoalService(MemoryGoalStore())
    monkeypatch.setattr(agent_goals, "current_runtime", lambda: runtime)
    ctx = _context()
    ctx.store = StoryStateStore(tmp_path, project_id=ctx.project_id)
    asyncio.run(agent_tool_goals.create_goal(ctx, CreateGoalArgs(objective="同库目标")))
    goal = asyncio.run(runtime.goal_service.read_live_goal(ctx.project_id, ctx.session_id))
    assert goal.objective == "同库目标"
    assert not (ctx.store.state_dir / "goals.sqlite3").exists()


@pytest.mark.parametrize("other_runtime", [False, True])
def test_bound_goal_tools_never_initialize_an_unrelated_runtime(tmp_path, monkeypatch, other_runtime):
    runtime = Runtime(tmp_path / "other")

    def detached_runtime():
        if other_runtime:
            return runtime
        raise RuntimeError("StoryIDE app runtime has not been configured")

    monkeypatch.setattr(agent_goals, "current_runtime", detached_runtime)
    ctx = _context()
    ctx.store = StoryStateStore(tmp_path / "bound", project_id=ctx.project_id)
    asyncio.run(agent_tool_goals.create_goal(ctx, CreateGoalArgs(objective="独立运行")))
    read = asyncio.run(agent_tool_goals.get_goal(ctx, GetGoalArgs()))
    assert read["goal"]["goal"]["objective"] == "独立运行"
    assert not hasattr(runtime, "goal_service")
    assert not agent_goals.goal_store_path(runtime).exists()


def test_goal_tools_do_not_reuse_a_cached_service_after_a_vault_switch(tmp_path, monkeypatch):
    runtime = Runtime(tmp_path / "a")
    monkeypatch.setattr(agent_goals, "current_runtime", lambda: runtime)
    ctx = _context()
    ctx.store = StoryStateStore(tmp_path / "a", project_id=ctx.project_id)
    asyncio.run(agent_tool_goals.create_goal(ctx, CreateGoalArgs(objective="A 私有目标")))
    runtime.config["storage"]["notes_dir"] = str(tmp_path / "b")
    ctx.store = StoryStateStore(tmp_path / "b", project_id=ctx.project_id)
    assert asyncio.run(agent_tool_goals.get_goal(ctx, GetGoalArgs())) == {"goal": None}


def test_goal_completion_evidence_follows_the_same_vault_switch(tmp_path):
    runtime = Runtime(tmp_path / "a")
    original = agent_goals.goal_evidence_for_runtime(runtime)
    original.add("novel", "session-1", "goal-1", kind="note", summary="A 的完成依据")
    runtime.config["storage"]["notes_dir"] = str(tmp_path / "b")
    switched = agent_goals.goal_evidence_for_runtime(runtime)
    assert switched.list("novel", "session-1", "goal-1") == []
    assert switched is agent_goals.goal_evidence_for_runtime(runtime)
