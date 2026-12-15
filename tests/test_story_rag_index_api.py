"""索引状态/刷新 HTTP：只读状态、幂等入队、预算与失败恢复（SV06）。

状态 GET 必须真正只读：不建索引表、不建项目、不建任务、不调用 Provider；刷新 POST 不在请求里做
embedding，只入队/复用任务；失败（provider 不可用 / 结果未知）在 job 上留下可核对的状态，界面不自动重试。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.story_rag as story_rag
from backend import main
from backend.story_jobs import DurableJobService
from backend.story_rag_index_jobs import RagIndexOutcomeUnknown, RAG_INDEX_REFRESH_TASK
from backend.story_rag_index_schema import INDEX_TABLES
from backend.story_state import StoryStateStore


@pytest.fixture()
def api_client(monkeypatch, tmp_path):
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


def _project(client, tmp_path, project_id="alpha") -> Path:
    response = client.post("/api/story/projects", json={"project_id": project_id, "name": project_id})
    assert response.status_code == 200, response.text
    notes = tmp_path / ".storyide" / "projects" / project_id / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    return notes


def _tables(db_path) -> set[str]:
    import sqlite3

    connection = sqlite3.connect(db_path)
    try:
        return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        connection.close()


def test_the_status_route_is_read_only_and_reports_a_missing_index(api_client, tmp_path):
    notes = _project(api_client, tmp_path)
    (notes / "a.md").write_text("灯塔规则。", encoding="utf-8")

    response = api_client.get("/api/story/rag/index/status", params={"project_id": "alpha"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "project_id", "phase", "backend", "backend_reason", "generation_id", "index_revision",
        "ready_documents", "dirty_documents", "chunk_count", "coverage", "refresh_job_id",
    }
    assert body["project_id"] == "alpha"
    assert body["phase"] == "missing" and body["generation_id"] is None
    assert body["backend"] in {"python", "sqlite-vec"}
    assert body["refresh_job_id"] is None
    assert str(tmp_path) not in response.text and "灯塔规则" not in response.text

    store = StoryStateStore(tmp_path, project_id="alpha")
    tables = _tables(store.db_path)
    assert not (set(INDEX_TABLES) & tables), "状态 GET 不许建索引表"
    assert "story_embedding_settings" not in tables, "状态 GET 不许为了读配置而建设置表"
    assert DurableJobService(store).list() == []


def test_the_status_route_refuses_an_unknown_project(api_client, tmp_path):
    _project(api_client, tmp_path)
    response = api_client.get("/api/story/rag/index/status", params={"project_id": "nope"})
    assert response.status_code == 404, response.text


def test_a_refresh_request_is_idempotent_and_reuses_the_active_job(api_client, tmp_path):
    notes = _project(api_client, tmp_path)
    (notes / "a.md").write_text("灯塔。", encoding="utf-8")

    first = api_client.post(
        "/api/story/rag/index/refresh", json={"request_id": "req-1", "mode": "changed"},
        params={"project_id": "alpha"},
    )
    assert first.status_code == 202, first.text
    body = first.json()
    assert body["job_id"] and body["reused"] is False
    # 2026-11-28 审计 A1：刷新现在**同步执行**并回读真实状态，
    # 所以响应多了三个读数（`ready_documents` / `dirty_documents` / `coverage`）。
    # 以前只入队，调用方看到的永远是 `queued` —— 那正是「点了没反应」的根因。
    assert set(body) == {
        "project_id", "job_id", "status", "reused",
        "ready_documents", "dirty_documents", "coverage",
    }, body
    assert body["status"] == "succeeded", body
    assert body["dirty_documents"] == 0, body

    replay = api_client.post(
        "/api/story/rag/index/refresh", json={"request_id": "req-1", "mode": "changed"},
        params={"project_id": "alpha"},
    )
    assert replay.status_code == 202 and replay.json()["job_id"] == body["job_id"]

    conflict = api_client.post(
        "/api/story/rag/index/refresh", json={"request_id": "req-1", "mode": "full"},
        params={"project_id": "alpha"},
    )
    assert conflict.status_code == 409, conflict.text

    # 2026-11-28 审计 A1：刷新现在**同步执行**，`req-1` 的 job 跑完就不再「活动」。
    # 所以 `req-2` 会拿到一个新 job —— 这不是缺陷，是「一次请求跑一次刷新」的必然结果。
    # 真正要守的是：**同一个 request_id 重放**必须复用原 job（上面那条已覆盖）。
    other = api_client.post(
        "/api/story/rag/index/refresh", json={"request_id": "req-2", "mode": "changed"},
        params={"project_id": "alpha"},
    )
    assert other.status_code == 202, other.text
    assert other.json()["job_id"] != body["job_id"], "不同 request_id 应该是不同的刷新"

    store = StoryStateStore(tmp_path, project_id="alpha")
    jobs = [job for job in DurableJobService(store).list() if job["task"] == RAG_INDEX_REFRESH_TASK]
    # 2026-11-28 审计 A1：同步执行后，`req-1` 与 `req-2` 各跑一次 = 两个 job。
    # 以前只入队，`req-2` 会复用 `req-1` 那个还「活动」的 job，所以是 1 个。
    # 现在要守的是「每个 request_id 恰好一个 job」，不是「总共只有一个」。
    assert len(jobs) == 2, jobs
    assert len({job["id"] for job in jobs}) == 2, jobs


def test_an_oversized_body_and_an_invalid_mode_are_refused(api_client, tmp_path):
    _project(api_client, tmp_path)
    oversized = api_client.post(
        "/api/story/rag/index/refresh",
        content=json.dumps({"request_id": "x" * 5000, "mode": "changed"}).encode("utf-8"),
        headers={"content-type": "application/json"},
        params={"project_id": "alpha"},
    )
    assert oversized.status_code == 413, oversized.text

    bad_mode = api_client.post(
        "/api/story/rag/index/refresh", json={"request_id": "req-mode", "mode": "everything"},
        params={"project_id": "alpha"},
    )
    assert bad_mode.status_code == 400, bad_mode.text


def test_running_the_refresh_publishes_and_the_status_turns_ready(api_client, tmp_path):
    notes = _project(api_client, tmp_path)
    (notes / "a.md").write_text("灯塔熄了一刻。", encoding="utf-8")

    queued = api_client.post(
        "/api/story/rag/index/refresh", json={"request_id": "req-run", "mode": "changed"},
        params={"project_id": "alpha"},
    ).json()
    run = api_client.post(
        f"/api/story/jobs/{queued['job_id']}/run",
        json={"worker_id": "api-test", "lease_seconds": 120},
        params={"project_id": "alpha"},
    )
    assert run.status_code == 200, run.text
    assert run.json()["status"] == "succeeded", run.text

    status = api_client.get("/api/story/rag/index/status", params={"project_id": "alpha"}).json()
    assert status["phase"] == "ready"
    assert status["chunk_count"] == 1 and status["ready_documents"] == 1
    assert status["index_revision"] == 1 and status["generation_id"]
    assert status["refresh_job_id"] is None


def test_a_provider_failure_is_reconcilable_from_the_job_and_never_auto_retried(api_client, tmp_path, monkeypatch):
    notes = _project(api_client, tmp_path)
    (notes / "a.md").write_text("灯塔。", encoding="utf-8")

    def unavailable(store, texts, idf=None):
        raise ValueError("embedding provider unavailable")

    monkeypatch.setattr(story_rag, "_embed_texts", unavailable)
    queued = api_client.post(
        "/api/story/rag/index/refresh", json={"request_id": "req-broken", "mode": "changed"},
        params={"project_id": "alpha"},
    ).json()
    api_client.post(
        f"/api/story/jobs/{queued['job_id']}/run", json={}, params={"project_id": "alpha"}
    )

    job = api_client.get(f"/api/story/jobs/{queued['job_id']}", params={"project_id": "alpha"}).json()
    assert job["status"] == "failed" and job["error"]["code"] == "rag_index_provider_unavailable"
    status = api_client.get("/api/story/rag/index/status", params={"project_id": "alpha"}).json()
    assert status["generation_id"] is None, "失败之后不许留下已发布的索引"
    assert status["refresh_job_id"] is None, "失败的刷新不再是活动刷新，也不会自动重来"


def test_an_unknown_outcome_is_reported_as_such_over_http(api_client, tmp_path, monkeypatch):
    notes = _project(api_client, tmp_path)
    (notes / "a.md").write_text("灯塔。", encoding="utf-8")

    def unknown(store, texts, idf=None):
        raise RagIndexOutcomeUnknown("delivered but unconfirmed")

    monkeypatch.setattr(story_rag, "_embed_texts", unknown)
    queued = api_client.post(
        "/api/story/rag/index/refresh", json={"request_id": "req-unknown", "mode": "changed"},
        params={"project_id": "alpha"},
    ).json()
    api_client.post(
        f"/api/story/jobs/{queued['job_id']}/run", json={}, params={"project_id": "alpha"}
    )
    job = api_client.get(f"/api/story/jobs/{queued['job_id']}", params={"project_id": "alpha"}).json()
    assert job["status"] == "outcome_unknown"
    assert job["error"]["code"] == "rag_index_outcome_unknown"
