from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from backend.agent_goal_launcher import AgentServiceRoundLauncher
from backend.agent_service import AgentService
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from yanxu_harness.goals import GoalDriver, GoalService, SqliteGoalStore

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core_script import CoreScript  # noqa: E402


def test_goal_round_uses_the_real_agent_service_turn(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    story.get_project()
    script = CoreScript(output_text="第一轮目标已完成一部分。")
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: script,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="ask")
    goals = GoalService(SqliteGoalStore(tmp_path / "vault" / ".storyide" / "goals.sqlite3"))

    async def scenario():
        await goals.create_goal(
            namespace="alpha", session_id=session["id"], objective="完成第一卷",
            principal="author", request_id="goal-e2e", max_rounds=3,
        )
        launcher = AgentServiceRoundLauncher(
            service, "alpha", session["id"], poll_seconds=0.01, timeout_seconds=30,
        )
        report = await GoalDriver(goals, launcher).drive(
            namespace="alpha", session_id=session["id"], principal="author", max_rounds=1,
        )
        snapshot = await goals.read_goal("alpha", session["id"])
        timeline = service.timeline("alpha", session["id"])
        return report, snapshot, timeline

    report, snapshot, timeline = asyncio.run(scenario())
    assert report.rounds_started == 1
    assert snapshot.goal.rounds_started == 1
    assert snapshot.rounds[0].status.value == "completed"
    assistant = [
        row for row in timeline["turns"][0].get("assistant", [])
        if row.get("text")
    ] if timeline["turns"] else []
    assert "第一轮目标已完成一部分" in str(assistant) or "第一轮目标已完成一部分" in str(timeline)
