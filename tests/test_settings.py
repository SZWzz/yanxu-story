import json
import os
import stat
import threading
import urllib.request
import zipfile

import pytest
from http.server import ThreadingHTTPServer

from server import make_handler
from storyos_legacy import commits
from storyos_legacy import llm_client
from storyos_legacy import project_store as ps
from storyos_legacy import settings


def _request(base, path, *, method="GET", body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        base + path, data=data,
        headers={"Content-Type": "application/json"} if data else {},
        method=method,
    )
    with urllib.request.urlopen(request) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


@pytest.fixture
def clean_env(monkeypatch):
    for key in ("STORYOS_BASE_URL", "STORYOS_API_KEY", "STORYOS_MODEL"):
        monkeypatch.delenv(key, raising=False)


def test_settings_defaults_persist_and_mask_key(tmp_path, clean_env):
    root = tmp_path / "novel"
    ps.create_project(root)

    defaults = settings.load(root)
    assert defaults == {
        "base_url": "https://api.openai.com/v1",
        "api_key": "",
        "model": "gpt-4o-mini",
    }

    settings.save(root, base_url="https://api.moonshot.cn/v1",
                  model="kimi-k2", api_key="sk-local-1234")
    assert settings.load(root)["api_key"] == "sk-local-1234"
    public = settings.public(root)
    assert public["base_url"] == "https://api.moonshot.cn/v1"
    assert public["model"] == "kimi-k2"
    assert public["has_api_key"] is True
    assert public["api_key_hint"].endswith("1234")
    assert "sk-local-1234" not in json.dumps(public, ensure_ascii=False)

    path = settings.settings_path(root)
    assert path == root / ".storyos" / "settings.json"
    if os.name != "nt":
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_settings_preserve_key_and_explicit_clear(tmp_path, clean_env):
    root = tmp_path / "novel"
    ps.create_project(root)
    settings.save(root, base_url="http://localhost:11434/v1",
                  model="qwen", api_key="sk-keep")

    settings.save(root, base_url="http://localhost:11434/v1",
                  model="qwen2")
    assert settings.load(root)["api_key"] == "sk-keep"

    settings.save(root, base_url="http://localhost:11434/v1",
                  model="qwen2", clear_api_key=True)
    assert settings.load(root)["api_key"] == ""
    assert settings.public(root)["has_api_key"] is False


def test_settings_reject_invalid_base_url(tmp_path, clean_env):
    root = tmp_path / "novel"
    ps.create_project(root)
    with pytest.raises(settings.SettingsError, match="Base URL"):
        settings.save(root, base_url="not-a-url", model="gpt-4o-mini")


def test_settings_api_is_redacted_and_updates_demo_mode(tmp_path, clean_env):
    root = tmp_path / "novel"
    ps.create_project(root, title="设置测试")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(root, True))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    try:
        _, initial = _request(base, "/api/settings")
        assert initial["has_api_key"] is False
        assert initial["model"] == "gpt-4o-mini"

        _, saved = _request(
            base, "/api/settings", method="POST",
            body={"base_url": "https://example.test/v1",
                  "model": "story-model", "api_key": "sk-secret-5678"},
        )
        assert saved["has_api_key"] is True
        assert "sk-secret-5678" not in json.dumps(saved, ensure_ascii=False)

        _, state = _request(base, "/api/state")
        assert state["demo_mode"] is False

        _, cleared = _request(
            base, "/api/settings", method="POST",
            body={"base_url": "https://example.test/v1",
                  "model": "story-model", "api_key": "",
                  "clear_api_key": True},
        )
        assert cleared["has_api_key"] is False
        _, state = _request(base, "/api/state")
        assert state["demo_mode"] is True
    finally:
        httpd.shutdown()
        thread.join(timeout=2)


def test_settings_test_uses_unsaved_values_without_writing(tmp_path, clean_env, monkeypatch):
    root = tmp_path / "novel"
    ps.create_project(root)
    seen = {}

    def fake_test_connection(config):
        seen.update(config)
        return {"ok": True, "message": "连接成功", "model": config["model"]}

    monkeypatch.setattr(llm_client, "test_connection", fake_test_connection)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(root, True))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    try:
        _, result = _request(
            base, "/api/settings/test", method="POST",
            body={"base_url": "http://localhost:11434/v1",
                  "model": "local-model", "api_key": "sk-transient"},
        )
        assert result == {"ok": True, "message": "连接成功", "model": "local-model"}
        assert seen["api_key"] == "sk-transient"
        assert not settings.settings_path(root).exists()
    finally:
        httpd.shutdown()
        thread.join(timeout=2)


def test_settings_file_is_omitted_from_export(tmp_path, clean_env):
    root = tmp_path / "novel"
    ps.create_project(root)
    settings.save(root, base_url="https://example.test/v1",
                  model="story-model", api_key="sk-secret")
    out = commits.export_zip(root)
    with zipfile.ZipFile(out["path"]) as archive:
        assert ".storyos/settings.json" not in archive.namelist()


def test_settings_file_is_omitted_from_snapshot(tmp_path, clean_env):
    root = tmp_path / "novel"
    ps.create_project(root)
    ps.create_chapter(root, title="第一章", pov="林昭")
    settings.save(root, base_url="https://example.test/v1",
                  model="story-model", api_key="sk-secret")
    manifest = commits.commit(root, chapter_id="ch-001")
    snapshot = root / "snapshots" / manifest["id"]
    assert not (snapshot / ".storyos").exists()
