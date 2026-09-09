import sqlite3

from fastapi.testclient import TestClient

from backend import main


def test_story_project_catalog_is_read_only_before_explicit_creation(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    response = client.get("/api/story/projects")

    assert response.status_code == 200
    assert response.json()["projects"] == []
    with sqlite3.connect(tmp_path / ".storyide" / "story.sqlite3") as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0


def test_story_project_catalog_still_lists_explicit_default_and_named_projects(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    created_default = client.post(
        "/api/story/projects",
        json={"project_id": "default", "name": "我的故事"},
    )
    created_named = client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "另一个故事"},
    )

    assert created_default.status_code == 200
    assert created_named.status_code == 200
    assert {item["id"] for item in client.get("/api/story/projects").json()["projects"]} == {
        "default",
        "alpha",
    }
