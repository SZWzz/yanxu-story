from __future__ import annotations

from fastapi.testclient import TestClient

from backend import agent_goals, main


class Runtime:
    def __init__(self, root):
        self.config = {"storage": {"notes_dir": str(root)}}


def test_goal_api_creates_reads_and_controls(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_goals, "current_runtime", lambda: Runtime(tmp_path))
    client = TestClient(main.app)

    created = client.post(
        "/api/agent/sessions/session-goal/goal",
        json={"objective": "完成第一卷", "max_rounds": 4},
    )
    assert created.status_code == 200, created.text
    assert created.json()["goal"]["status"] == "active"

    read = client.get("/api/agent/sessions/session-goal/goal")
    assert read.json()["goal"]["goal"]["objective"] == "完成第一卷"

    paused = client.post(
        "/api/agent/sessions/session-goal/goal/action", json={"action": "pause"}
    )
    assert paused.status_code == 200
    assert paused.json()["goal"]["status"] == "paused"

    resumed = client.post(
        "/api/agent/sessions/session-goal/goal/action", json={"action": "resume"}
    )
    assert resumed.json()["goal"]["status"] == "active"

    assert client.post(
        "/api/agent/sessions/session-goal/goal/action",
        json={"action": "complete", "summary": "done"},
    ).status_code == 409
    client.post(
        "/api/agent/sessions/session-goal/goal/evidence",
        json={"kind": "test", "summary": "pytest 通过"},
    )
    completed = client.post(
        "/api/agent/sessions/session-goal/goal/action",
        json={"action": "complete", "summary": "done"},
    )
    assert completed.json()["goal"]["status"] == "completed"
    assert client.get("/api/agent/sessions/session-goal/goal").json()["goal"] is None


def test_goal_drive_runs_one_explicit_round(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from yanxu_harness.core.outcome import RunStatus
    from yanxu_harness.goals import GoalRoundOutcome

    from backend import agent_goal_launcher
    from backend.http.routers import agent as agent_router

    monkeypatch.setattr(agent_goals, "current_runtime", lambda: Runtime(tmp_path))
    monkeypatch.setattr(agent_router, "get_story_agent_service", lambda: SimpleNamespace())

    class FakeLauncher:
        def __init__(self, *args, **kwargs):
            pass

        async def launch(self, goal, round, run_id, *, cancellation):
            return GoalRoundOutcome(run_id=run_id, status=RunStatus.COMPLETED, turns_used=1)

        async def read_outcome(self, run_id):
            return None

    monkeypatch.setattr(agent_goal_launcher, "AgentServiceRoundLauncher", FakeLauncher)
    client = TestClient(main.app)
    client.post("/api/agent/sessions/session-drive/goal", json={"objective": "完成第一卷"})
    driven = client.post("/api/agent/sessions/session-drive/goal/drive", json={"max_rounds": 1})
    assert driven.status_code == 200, driven.text
    assert driven.json()["rounds_started"] == 1
    assert driven.json()["goal"]["rounds_started"] == 1
