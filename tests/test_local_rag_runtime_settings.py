"""Focused tests for persisted local RAG runtime settings and stop-all endpoint."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from backend import main
from backend.local_rag_models import LocalRagModelManager


def test_configure_runtime_persists_and_validates(tmp_path: Path) -> None:
    manager = LocalRagModelManager(tmp_path)
    updated = manager.configure_runtime(
        hf_endpoint="https://hf-mirror.com",
        idle_timeout_seconds=1800,
    )
    assert updated["engine"]["hf_endpoint"] == "https://hf-mirror.com"
    assert updated["engine"]["idle_timeout_seconds"] == 1800.0

    # Reload from disk and verify persistence.
    reloaded = LocalRagModelManager(tmp_path)
    status = reloaded.status()
    assert status["engine"]["hf_endpoint"] == "https://hf-mirror.com"
    assert status["engine"]["idle_timeout_seconds"] == 1800.0

    # Reject insecure HTTP mirror and negative timeout.
    try:
        reloaded.configure_runtime(hf_endpoint="http://insecure.example.com")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for insecure hf_endpoint")

    try:
        reloaded.configure_runtime(idle_timeout_seconds=-5)
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for negative idle_timeout_seconds")


def test_stop_all_terminates_all_running_models_and_http_routes(monkeypatch, tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    if "identity" in main.config:
        monkeypatch.setitem(main.config["identity"], "url", "")

    from backend.http.routers import context as context_router

    manager = LocalRagModelManager(vault)
    fake_proc = MagicMock()
    fake_proc.poll.return_value = None
    manager._processes["embedding"] = fake_proc
    monkeypatch.setattr(context_router, "manager_for_runtime", lambda: manager)

    client = TestClient(main.app)
    patch_res = client.patch(
        "/api/story/local-rag-models/runtime",
        json={"hf_endpoint": "https://hf-mirror.com", "idle_timeout_seconds": 600},
    )
    assert patch_res.status_code == 200, patch_res.text
    assert patch_res.json()["engine"]["hf_endpoint"] == "https://hf-mirror.com"
    assert patch_res.json()["engine"]["idle_timeout_seconds"] == 600.0
    assert patch_res.json()["engine"]["running_count"] == 1

    bad_res = client.patch(
        "/api/story/local-rag-models/runtime",
        json={"hf_endpoint": "http://evil.example.com"},
    )
    assert bad_res.status_code == 400

    stop_res = client.post("/api/story/local-rag-models/stop-all")
    assert stop_res.status_code == 200, stop_res.text
    assert stop_res.json()["engine"]["running_count"] == 0
    fake_proc.terminate.assert_called_once()
