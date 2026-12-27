"""Focused tests for read-only batch chapter summary proposals."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend import main
from tests.stub_openai_server import StubProvider


def _setup_project(monkeypatch, tmp_path: Path) -> TestClient:
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    if "identity" in main.config:
        monkeypatch.setitem(main.config["identity"], "url", "")
    client = TestClient(main.app)
    res = client.post("/api/story/projects", json={"project_id": "batch-sum", "name": "批量摘要测试"})
    assert res.status_code in (200, 201), res.text
    return client


def test_propose_batch_is_read_only_skips_existing_and_reports_failures(monkeypatch, tmp_path: Path) -> None:
    client = _setup_project(monkeypatch, tmp_path)
    c1_res = client.post(
        "/api/story/chapters?project_id=batch-sum",
        json={"note_path": "chapters/c1.md", "title": "第一章", "content": "林夜在雨夜进入城门。"},
    )
    assert c1_res.status_code == 200, c1_res.text
    c1 = c1_res.json()
    p1 = client.patch(
        f"/api/story/chapters/{c1['id']}?project_id=batch-sum",
        json={"contract": {"summary": "已有作者确认摘要"}},
    )
    assert p1.status_code == 200, p1.text
    c2_res = client.post(
        "/api/story/chapters?project_id=batch-sum",
        json={"note_path": "chapters/c2.md", "title": "第二章", "content": "沈墨交出火漆信并约定时辰。"},
    )
    assert c2_res.status_code == 200, c2_res.text
    c2 = c2_res.json()
    c3_res = client.post(
        "/api/story/chapters?project_id=batch-sum",
        json={"note_path": "chapters/c3.md", "title": "第三章", "content": ""},
    )
    assert c3_res.status_code == 200, c3_res.text
    c3 = c3_res.json()

    with StubProvider("沈墨交付火漆信并与林夜约定行动时辰。") as stub:
        cfg = client.put(
            "/api/story/model-settings?project_id=batch-sum",
            json={
                "provider": "openai",
                "base_url": stub.base_url,
                "model": "stub-model",
                "api_key": "sk-stub",
                "timeout_seconds": 10,
            },
        )
        assert cfg.status_code == 200, cfg.text

        res = client.post(
            "/api/story/chapters/summary/propose-batch?project_id=batch-sum",
            json={"only_missing": True, "limit": 5},
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["staged"] is True
        assert data["total_proposed"] == 1
        assert data["total_skipped"] == 2
        assert data["total_failed"] == 0
        by_id = {item["chapter_id"]: item for item in data["items"]}
        assert by_id[c1["id"]]["status"] == "skipped"
        assert by_id[c2["id"]]["status"] == "proposed"
        assert "火漆信" in by_id[c2["id"]]["summary_draft"]
        assert by_id[c3["id"]]["status"] == "skipped"

        # Read-only invariant: chapter 2 MUST NOT have a persisted summary yet.
        after_c2 = client.get(f"/api/story/chapters/{c2['id']}?project_id=batch-sum").json()
        assert not (after_c2.get("contract") or {}).get("summary")
        assert json.dumps(after_c2)


def test_propose_batch_reports_body_truncated_and_supports_include_existing(monkeypatch, tmp_path: Path) -> None:
    client = _setup_project(monkeypatch, tmp_path)
    c1_res = client.post(
        "/api/story/chapters?project_id=batch-sum",
        json={"note_path": "chapters/c1.md", "title": "长章", "content": "风" * 12500},
    )
    assert c1_res.status_code == 200, c1_res.text
    c1 = c1_res.json()
    p1 = client.patch(
        f"/api/story/chapters/{c1['id']}?project_id=batch-sum",
        json={"contract": {"summary": "旧摘要"}},
    )
    assert p1.status_code == 200, p1.text

    c2_res = client.post(
        "/api/story/chapters?project_id=batch-sum",
        json={"note_path": "chapters/c2.md", "title": "短章", "content": "雨停了。"},
    )
    assert c2_res.status_code == 200, c2_res.text
    c2 = c2_res.json()

    with StubProvider("重新起草的摘要。") as stub:
        cfg = client.put(
            "/api/story/model-settings?project_id=batch-sum",
            json={
                "provider": "openai",
                "base_url": stub.base_url,
                "model": "stub-model",
                "api_key": "sk-stub",
                "timeout_seconds": 10,
            },
        )
        assert cfg.status_code == 200, cfg.text

        res = client.post(
            "/api/story/chapters/summary/propose-batch?project_id=batch-sum",
            json={"only_missing": False, "limit": 6},
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["total_proposed"] == 2
        by_id = {item["chapter_id"]: item for item in data["items"]}
        assert by_id[c1["id"]]["body_truncated"] is True
        assert by_id[c2["id"]]["body_truncated"] is False
