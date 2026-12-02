"""First-use facts must survive clearing content and never guess from browser flags."""

import sqlite3

from fastapi.testclient import TestClient

from backend import main
from backend.story_state import StoryStateStore


def test_readiness_before_creation_is_read_only_and_workspace_scoped(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path / "a"))
    client = TestClient(main.app)
    first = client.get("/api/story/projects/default/onboarding").json()
    assert first["eligible"] is True
    assert first["exists"] is False
    assert client.get("/api/story/projects").json()["projects"] == []
    assert client.get("/api/story/projects/default/onboarding").json()["scope"] == first["scope"]
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path / "b"))
    assert client.get("/api/story/projects/default/onboarding").json()["scope"] != first["scope"]


def test_project_instance_changes_only_on_recreation_and_usage_survives_clear(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    client.post("/api/story/projects", json={"project_id": "alpha", "name": "Alpha"}).raise_for_status()
    first = client.get("/api/story/projects/alpha/onboarding").json()
    assert first["eligible"] is True
    client.post("/api/story/entities?project_id=alpha", json={"kind": "character", "name": "顾宁"}).raise_for_status()
    store = StoryStateStore(tmp_path, project_id="alpha")
    with store._connect() as connection:
        connection.execute("DELETE FROM entities WHERE project_id = 'alpha'")
        connection.execute("DELETE FROM story_commits WHERE project_id = 'alpha'")
    after = client.get("/api/story/projects/alpha/onboarding").json()
    assert after["eligible"] is False
    assert after["scope"] == first["scope"]
    client.request("DELETE", "/api/story/projects/alpha", json={"confirm": True}).raise_for_status()
    client.post("/api/story/projects", json={"project_id": "alpha", "name": "Again"}).raise_for_status()
    assert client.get("/api/story/projects/alpha/onboarding").json()["scope"] != first["scope"]


def test_legacy_blank_projects_are_not_treated_as_new(tmp_path):
    store = StoryStateStore(tmp_path)
    with store._connect() as connection:
        connection.execute("INSERT INTO projects (id, name, created_at, updated_at) VALUES ('legacy', 'Old', 'old', 'old')")
    # An old row without an instance marker is deliberately conservative.
    reopened = StoryStateStore(tmp_path, project_id="legacy")
    project = reopened.get_project(create_if_missing=False)
    assert project["onboarding_fresh"] == 0
    assert len(project["onboarding_instance"]) == 32


def test_unknown_project_is_not_manufactured(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    assert client.get("/api/story/projects/missing/onboarding").status_code == 404
    with sqlite3.connect(tmp_path / ".storyide/story.sqlite3") as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0


def test_naming_the_initial_project_does_not_reset_its_guide_scope(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    before = client.get("/api/story/projects/default/onboarding").json()["scope"]
    client.post("/api/story/projects", json={"project_id": "default", "name": "我的故事"}).raise_for_status()
    assert client.get("/api/story/projects/default/onboarding").json()["scope"] == before
