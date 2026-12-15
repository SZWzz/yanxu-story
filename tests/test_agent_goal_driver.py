from __future__ import annotations

import asyncio
from types import SimpleNamespace

from yanxu_harness.goals import GoalDriver, GoalService, MemoryGoalStore

from backend.agent_goal_launcher import AgentServiceRoundLauncher


class Store:
    def __init__(self):
        self.turn = {"id": "turn-1", "status": "succeeded", "error_code": "", "error_message": ""}

    def get_turn(self, turn_id):
        return self.turn

    def find_turn_by_request(self, session_id, request_id):
        return self.turn


class Service:
    def __init__(self):
        self.store = Store()
        self.content = ""

    async def start_message_submission(self, project_id, session_id, *, request_id, content, context=None):
        self.content = content
        return SimpleNamespace(turn={"id": "turn-1"})

    def _store(self, project_id):
        return self.store


def test_driver_consumes_one_round_through_the_normal_app_turn():
    async def scenario():
        goals = GoalService(MemoryGoalStore())
        await goals.create_goal(namespace="novel", session_id="s1", objective="完成第一卷", principal="author", request_id="c1")
        app = Service()
        launcher = AgentServiceRoundLauncher(app, "novel", "s1", poll_seconds=0.001)
        report = await GoalDriver(goals, launcher).drive(
            namespace="novel", session_id="s1", principal="author", max_rounds=1
        )
        snapshot = await goals.read_goal("novel", "s1")
        return report, snapshot, app.content

    report, snapshot, content = asyncio.run(scenario())
    assert report.rounds_started == 1
    assert snapshot.goal.rounds_started == 1
    assert snapshot.rounds[0].status.value == "completed"
    assert "完成第一卷" in content
    assert "round 1 of 20" in content
