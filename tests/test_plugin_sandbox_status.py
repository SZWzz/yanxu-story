"""Tests for plugin sandbox availability reporting in GET /api/plugins."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

from backend import main
from backend.plugin_sandbox import confinement


def _setup_client(monkeypatch, tmp_path: Path) -> TestClient:
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    if "identity" in main.config:
        monkeypatch.setitem(main.config["identity"], "url", "")
    return TestClient(main.app)


def test_plugins_endpoint_reports_sandbox_status_on_current_platform(monkeypatch, tmp_path: Path) -> None:
    client = _setup_client(monkeypatch, tmp_path)
    res = client.get("/api/plugins")
    assert res.status_code == 200, res.text
    body = res.json()
    assert isinstance(body["sandbox_available"], bool)
    assert "sandbox_unavailable_reason" in body


def test_plugins_endpoint_reports_failure_when_windows_cannot_isolate(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(confinement.sys, "platform", "win32")
    monkeypatch.setattr(confinement, "_windows_issue", lambda: "Windows AppContainer 拒绝创建")
    client = _setup_client(monkeypatch, tmp_path)
    res = client.get("/api/plugins")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["sandbox_available"] is False
    assert "Windows" in str(body["sandbox_unavailable_reason"])


def test_plugins_endpoint_reports_unavailable_on_linux_without_bwrap(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(confinement.sys, "platform", "linux")
    monkeypatch.setattr(confinement.shutil, "which", lambda _name: None)
    client = _setup_client(monkeypatch, tmp_path)
    res = client.get("/api/plugins")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["sandbox_available"] is False
    assert "bwrap" in str(body["sandbox_unavailable_reason"])
