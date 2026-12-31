"""章成果投影 HTTP：形状、404/409、64 KiB 预算与只读（B08，vaultguard）。"""

from __future__ import annotations

import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore


@pytest.fixture
def client(monkeypatch, tmp_path):
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client


def _project(client, project_id: str = "alpha") -> None:
    response = client.post("/api/story/projects", json={"project_id": project_id, "name": project_id.title()})
    assert response.status_code == 200, response.text


def _chapter(tmp_path, project_id: str = "alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    AgentStore(store)
    (tmp_path / "章节").mkdir(exist_ok=True)
    chapter_file = tmp_path / "章节" / "1.md"
    chapter_file.write_text("章节正文。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    return store, chapter, chapter_file


def _run(store, chapter_id: str, run_id: str, *, status: str = "failed", kind: str = "outline") -> None:
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO narrative_runs
            (id, project_id, chapter_id, kind, idempotency_key, input_json, result_json, error_json,
             input_fingerprint, context_fingerprint, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, '{}', '{}', '{"code":"provider_unavailable"}', 'fp', 'ctx', ?, ?, ?)
            """,
            (run_id, store.project_id, chapter_id, kind, f"key-{run_id}", status,
             "2026-10-04T00:00:01Z", "2026-10-04T00:00:09Z"),
        )


def _snapshot(store, chapter_file):
    return {
        "db": hashlib.sha256(store.db_path.read_bytes()).hexdigest(),
        "markdown": chapter_file.read_bytes(),
    }


def test_workflow_endpoint_returns_a_bounded_projection_and_never_writes(client, tmp_path):
    _project(client)
    store, chapter, chapter_file = _chapter(tmp_path)
    _run(store, chapter["id"], "run_bad")
    before = _snapshot(store, chapter_file)

    response = client.get(
        f"/api/story/chapters/{chapter['id']}/workflow",
        params={"project_id": "alpha", "limit": 20},
    )

    assert response.status_code == 200, response.text
    page = response.json()
    assert page["chapter_id"] == chapter["id"]
    assert page["latest_attempt"]["status"] == "failed"
    assert page["items"][0]["locator"] == {"kind": "narrative_run", "run_id": "run_bad"}
    assert page["items"][0]["freshness"]["state"] in {"fresh", "stale", "unverifiable"}
    # 投影里没有正文，也没有别的项目的行。
    assert "content" not in page["items"][0]
    assert len(json.dumps(page, ensure_ascii=False).encode("utf-8")) <= 64 * 1024

    # 读取零 mutation：数据库文件与 Markdown 字节都不变。
    assert _snapshot(store, chapter_file) == before


def test_workflow_endpoint_reports_a_missing_or_foreign_chapter_as_404(client, tmp_path):
    _project(client)
    _project(client, "beta")
    _store, chapter, _file = _chapter(tmp_path)

    missing = client.get(
        "/api/story/chapters/chapter_missing/workflow", params={"project_id": "alpha"}
    )
    assert missing.status_code == 404
    assert "第一章" not in missing.text

    foreign = client.get(
        f"/api/story/chapters/{chapter['id']}/workflow", params={"project_id": "beta"}
    )
    assert foreign.status_code == 404


def test_workflow_endpoint_refuses_a_stale_cursor_with_409(client, tmp_path):
    _project(client)
    store, chapter, _file = _chapter(tmp_path)
    for index in range(3):
        _run(store, chapter["id"], f"run_{index}")

    first = client.get(
        f"/api/story/chapters/{chapter['id']}/workflow",
        params={"project_id": "alpha", "limit": 1},
    )
    assert first.status_code == 200
    cursor = first.json()["next_cursor"]
    assert cursor

    _run(store, chapter["id"], "run_new")
    stale = client.get(
        f"/api/story/chapters/{chapter['id']}/workflow",
        params={"project_id": "alpha", "limit": 1, "cursor": cursor},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "blueprint_cursor_stale"


def test_workflow_route_uses_the_shared_budget_owner_at_64_kib():
    from backend.http.routers.chapters import api_router
    from backend.story_chapter_workflow import BUDGET_BYTES

    route = next(
        item for item in api_router.routes
        if getattr(item, "path", "") == "/story/chapters/{chapter_id}/workflow"
    )
    assert route.max_response_bytes == BUDGET_BYTES == 64 * 1024
    # 同一个预算 owner（类属性来自 StoryRecordBudgetRoute），不是第二套实现。
    assert route.max_request_bytes > 0


def test_chapter_picker_can_follow_the_same_order_as_continuation(client, tmp_path):
    _project(client)
    store = StoryStateStore(tmp_path, project_id="alpha")
    for name in ["第十章", "第三章", "第二章"]:
        store.create_chapter(note_path=f"第一卷/{name}.md", title=name)
    response = client.get("/api/story/chapters?project_id=alpha&order=manuscript")
    assert response.status_code == 200
    assert [row["title"] for row in response.json()["chapters"]] == ["第二章", "第三章", "第十章"]
    unchanged = client.get("/api/story/chapters?project_id=alpha")
    assert [row["id"] for row in unchanged.json()["chapters"]] == [row["id"] for row in store.list_chapters()]
