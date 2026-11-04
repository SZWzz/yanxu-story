"""作者手工完成章节：版本绑定、幂等回执和 Story Commit 原子提交。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.project_context import ProjectContextRegistry


def test_manuscript_order_matches_chinese_and_numeric_chapter_numbers():
    from backend.story_state import StoryStateStore
    paths = ["章节/第十章.md", "章节/第三章.md", "章节/第二章.md", "章节/第七章.md", "章节/第一章.md", "章节/第二十一章.md"]
    assert sorted(paths, key=StoryStateStore._note_path_key) == [
        "章节/第一章.md", "章节/第二章.md", "章节/第三章.md", "章节/第七章.md", "章节/第十章.md", "章节/第二十一章.md",
    ]


@pytest.fixture()
def status_world(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path / "notes"))
    monkeypatch.setattr(main, "_project_contexts", ProjectContextRegistry(default_project_id="default"))
    with TestClient(main.app) as client:
        response = client.post("/api/story/chapters?project_id=default", json={
            "note_path": "第一章.md", "title": "第一章", "content": "作者手工写完的正文。", "status": "planned",
        })
        assert response.status_code == 200, response.text
        chapter = response.json()
        payload = {"status": "completed", "expected_revision_id": chapter["current_revision_id"],
                   "expected_updated_at": chapter["updated_at"], "expected_content_hash": chapter["content_hash"],
                   "operation_id": "author-status-test-1"}
        yield client, chapter, payload


def test_author_completion_is_version_bound_and_replayed_once(status_world):
    client, chapter, payload = status_world
    url = f"/api/story/chapters/{chapter['id']}/author-status?project_id=default"
    before = client.get("/api/story/commits?project_id=default").json()
    first = client.post(url, json=payload)
    assert first.status_code == 200, first.text
    second = client.post(url, json=payload)
    assert second.status_code == 200, second.text
    assert first.json() == second.json()
    current = client.get(f"/api/story/chapters/{chapter['id']}?project_id=default").json()
    assert current["status"] == "completed"
    assert current["content"] == chapter["content"]
    assert current["current_revision_id"] == chapter["current_revision_id"]
    after = client.get("/api/story/commits?project_id=default").json()
    assert len(after["commits"]) == len(before["commits"]) + 1
    receipt = client.get(url.replace('/author-status?', '/author-status/author-status-test-1?'))
    assert receipt.status_code == 200
    assert receipt.json()["result"] == first.json()
    preview = client.get("/api/story/deliveries/preview?project_id=default&format=markdown")
    assert preview.status_code == 200, preview.text
    assert preview.json()["status"] == "ready"


@pytest.mark.parametrize("field", ["expected_revision_id", "expected_updated_at", "expected_content_hash"])
def test_stale_completion_does_not_write_or_create_a_receipt(status_world, field):
    client, chapter, payload = status_world
    payload[field] = "stale"
    response = client.post(f"/api/story/chapters/{chapter['id']}/author-status?project_id=default", json=payload)
    assert response.status_code == 409, response.text
    current = client.get(f"/api/story/chapters/{chapter['id']}?project_id=default").json()
    assert current["status"] == "planned"
    receipt = client.get(f"/api/story/chapters/{chapter['id']}/author-status/author-status-test-1?project_id=default")
    assert receipt.status_code == 404


def test_completion_rolls_back_status_and_receipt_if_commit_fails(status_world, monkeypatch):
    from backend.story_state import StoryStateStore
    client, chapter, payload = status_world
    def refuse_commit(*args, **kwargs):
        raise RuntimeError("injected commit failure")
    monkeypatch.setattr(StoryStateStore, "create_commit", refuse_commit)
    with pytest.raises(RuntimeError, match="injected commit failure"):
        client.post(f"/api/story/chapters/{chapter['id']}/author-status?project_id=default", json=payload)
    assert client.get(f"/api/story/chapters/{chapter['id']}?project_id=default").json()["status"] == "planned"
    assert client.get(f"/api/story/chapters/{chapter['id']}/author-status/author-status-test-1?project_id=default").status_code == 404


def test_status_receipts_are_scoped_and_operation_arguments_cannot_change(status_world):
    client, chapter, payload = status_world
    url = f"/api/story/chapters/{chapter['id']}/author-status"
    first = client.post(url + "?project_id=default", json=payload)
    assert first.status_code == 200, first.text
    assert client.post(url + "?project_id=default", json={**payload, "status": "drafting"}).status_code == 400
    created = client.post("/api/story/projects", json={"project_id": "other", "name": "其他项目"})
    assert created.status_code == 200, created.text
    assert client.get(url + "/author-status-test-1?project_id=other").status_code == 404
    assert client.post(url + "?project_id=other", json=payload).status_code == 404
    current = client.get(f"/api/story/chapters/{chapter['id']}?project_id=default").json()
    restore = {**payload, "status": "drafting", "operation_id": "author-restore-1", "expected_updated_at": current["updated_at"]}
    response = client.post(url + "?project_id=default", json=restore)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "drafting"
    assert client.get(f"/api/story/chapters/{chapter['id']}?project_id=default").json()["content"] == chapter["content"]
