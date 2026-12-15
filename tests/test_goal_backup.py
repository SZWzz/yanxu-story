from __future__ import annotations

import asyncio
import sqlite3
import zipfile
from pathlib import Path

from backend.agent_goal_evidence import GoalEvidenceStore
from backend.story_backup import create_story_backup, restore_story_backup
from backend.story_state import StoryStateStore
from yanxu_harness.goals import GoalService, SqliteGoalStore


def _project(tmp_path: Path) -> StoryStateStore:
    catalog = StoryStateStore(tmp_path, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id="novel", name="目标备份")
    return StoryStateStore(tmp_path, project_id="novel")


def test_backup_carries_only_this_projects_goals_and_evidence(tmp_path):
    store = _project(tmp_path)
    goals = GoalService(SqliteGoalStore(tmp_path / ".storyide" / "goals.sqlite3"))
    asyncio.run(goals.create_goal(namespace="novel", session_id="s1", objective="完成第一卷", principal="author", request_id="c1"))
    asyncio.run(goals.create_goal(namespace="other", session_id="s2", objective="别项目", principal="author", request_id="c2"))
    evidence = GoalEvidenceStore(tmp_path / ".storyide" / "goal_evidence.sqlite3")
    evidence.add("novel", "s1", "g", kind="test", summary="pytest 通过")

    artifact = tmp_path / "backup.zip"
    create_story_backup(store, tmp_path, artifact)
    with zipfile.ZipFile(artifact) as archive:
        names = set(archive.namelist())
        assert "goals/goals.sqlite3" in names
        assert "goals/evidence.sqlite3" in names

    restored = tmp_path / "restored"
    restore_story_backup(artifact, restored, project_id="novel")
    goal_db = sqlite3.connect(restored / ".storyide" / "goals.sqlite3")
    try:
        rows = goal_db.execute("SELECT namespace, session_id, objective FROM goal_records").fetchall()
    finally:
        goal_db.close()
    assert rows == [("novel", "s1", "完成第一卷")]
    assert (restored / ".storyide" / "goal_evidence.sqlite3").is_file()
