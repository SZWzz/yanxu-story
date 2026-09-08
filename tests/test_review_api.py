from fastapi.testclient import TestClient

from backend import main


def test_review_and_backup_routes_use_the_same_story_project_boundary(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    assert client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "中文故事"},
    ).status_code == 200
    chapter = client.post(
        "/api/story/chapters?project_id=alpha",
        json={"note_path": "第一章.md", "content": "正文"},
    ).json()
    audit = client.post(
        "/api/story/audits?project_id=alpha",
        json={
            "chapter_id": chapter["id"],
            "chapter_revision_id": chapter["current_revision_id"],
            "run_rules": True,
        },
    )
    assert audit.status_code == 200
    committed = client.post(
        "/api/story/review/commit?project_id=alpha",
        json={
            "audit_id": audit.json()["id"],
            "message": "审阅提交",
            "idempotency_key": "review-api-1",
        },
    )
    assert committed.status_code == 200
    assert committed.json()["commit"]["id"]

    backup_path = tmp_path / "backups" / "alpha.zip"
    backup = client.post(
        "/api/story/backups?project_id=alpha",
        json={"path": str(backup_path)},
    )
    assert backup.status_code == 200
    restored = client.post(
        "/api/story/backups/restore?project_id=alpha",
        json={"path": str(backup_path), "target_name": "copy"},
    )
    assert restored.status_code == 200
    assert restored.json()["project_id"] == "alpha"

    assert client.get("/api/story/audits/unknown?project_id=default").status_code == 404
