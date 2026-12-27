from fastapi.testclient import TestClient

from backend import main
from backend.http.routers import story_workflows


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

    backup_path = tmp_path / ".storyide" / "backups" / "alpha.zip"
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
    # Restoring always registers a new project id derived from target_name; the
    # source project (alpha) is left untouched.
    assert restored.json()["project_id"] == "copy"
    assert restored.json()["restored_project_id"] == "copy"

    assert client.get("/api/story/audits/unknown?project_id=default").status_code == 404


def test_story_audit_write_budget_is_preflighted_and_oversized_read_is_not_truncated(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "预算.md", "content": "正文"},
    ).json()

    too_large_write = client.post(
        "/api/story/audits",
        json={
            "chapter_id": chapter["id"],
            "chapter_revision_id": chapter["current_revision_id"],
            "run_rules": False,
            "report": {"large": "审查证据" * 100_000},
        },
    )
    assert too_large_write.status_code == 413
    assert too_large_write.json()["detail"]["code"] == "request_too_large"
    assert client.get("/api/story/audits", params={"chapter_id": chapter["id"]}).json()["audits"] == []

    store = main.get_story_store(None)
    from backend.story_review import ReviewService

    audit = ReviewService(store, notes_root=str(tmp_path)).create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        run_rules=False,
        report={"large": "长审阅快照" * 100_000},
    )
    response = client.get(f"/api/story/audits/{audit['id']}")

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "response_too_large"
    assert "长审阅快照".encode("utf-8") not in response.content
    stored = ReviewService(store, notes_root=str(tmp_path)).get_audit(audit["id"])
    assert stored["report"]["manual_report"]["large"] == "长审阅快照" * 100_000


def test_review_commit_write_budget_is_preflighted_before_commit(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    calls = []

    class Review:
        def commit(self, **kwargs):
            calls.append(kwargs)
            return {"commit": {"id": "commit-1"}, "replayed": False}

    monkeypatch.setattr(story_workflows, "get_story_review", lambda project_id=None: Review())
    client = TestClient(main.app)
    response = client.post(
        "/api/story/review/commit?project_id=alpha",
        json={
            "audit_id": "audit-1",
            "message": "x" * (500 * 1024),
            "idempotency_key": "review-budget-1",
        },
    )

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "request_too_large"
    assert calls == []


def test_review_commit_oversized_receipt_is_unknown_with_commit_id(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    calls = []

    class Review:
        def commit(self, **kwargs):
            calls.append(kwargs)
            return {
                "commit": {"id": "commit-large", "snapshot": {"body": "快照" * 200_000}},
                "replayed": False,
            }

    monkeypatch.setattr(story_workflows, "get_story_review", lambda project_id=None: Review())
    client = TestClient(main.app)
    response = client.post(
        "/api/story/review/commit?project_id=alpha",
        json={"audit_id": "audit-1", "message": "review", "idempotency_key": "review-budget-2"},
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "outcome_unknown"
    assert response.json()["detail"]["resource_id"] == "commit-large"
    assert "快照".encode("utf-8") not in response.content
    assert len(calls) == 1


def test_review_commit_unserializable_receipt_is_unknown_with_commit_id(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))

    class Review:
        def commit(self, **kwargs):
            return {
                "commit": {"id": "commit-unserializable", "snapshot": {"legacy": float("nan")}},
                "replayed": False,
            }

    monkeypatch.setattr(story_workflows, "get_story_review", lambda project_id=None: Review())
    client = TestClient(main.app)
    response = client.post(
        "/api/story/review/commit?project_id=alpha",
        json={"audit_id": "audit-1", "message": "review", "idempotency_key": "review-budget-3"},
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "outcome_unknown"
    assert response.json()["detail"]["resource_id"] == "commit-unserializable"
