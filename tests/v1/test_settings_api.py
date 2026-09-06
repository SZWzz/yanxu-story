from pathlib import Path
from unittest.mock import patch

from storyos.api.http import api_request
from storyos.ai.provider import FakeProvider
from storyos.ai.settings import get_settings, update_settings
from storyos.storage.db import open_project


def test_model_settings_are_project_scoped_and_redacted(tmp_path: Path):
    session = open_project(tmp_path / "settings")
    saved = api_request(session, "PUT", "/api/v1/settings/model", {"base_url": "http://127.0.0.1:11434/v1", "model": "local", "api_key": "secret-key"})
    assert saved.status == 200
    assert saved.json["settings"]["has_api_key"] is True
    assert saved.json["settings"]["storage_scope"] == "project"
    assert "secret-key" not in str(saved.json)

    loaded = api_request(session, "GET", "/api/v1/settings/model")
    assert loaded.json["settings"]["api_key_hint"].endswith("-key")
    assert "secret-key" not in str(loaded.json)

    cleared = api_request(session, "PUT", "/api/v1/settings/model", {"clear_api_key": True})
    assert cleared.json["settings"]["has_api_key"] is False


def test_model_connection_test_reuses_saved_key_when_form_key_is_blank(tmp_path: Path):
    session = open_project(tmp_path / "saved-key")
    payload = {"base_url": "http://127.0.0.1:11434/v1", "model": "local", "api_key": "saved-secret"}
    api_request(session, "PUT", "/api/v1/settings/model", payload)

    with patch("storyos.api.http.provider_for_values", return_value=FakeProvider("OK")) as factory:
        tested = api_request(session, "POST", "/api/v1/settings/model/test", {**payload, "api_key": ""})

    assert tested.status == 200
    assert factory.call_args.kwargs["api_key"] == "saved-secret"

    with patch("storyos.api.http.provider_for_values", return_value=FakeProvider("OK")) as factory:
        tested_without_key = api_request(session, "POST", "/api/v1/settings/model/test", {**payload, "api_key": "", "clear_api_key": True})

    assert tested_without_key.status == 200
    assert factory.call_args.kwargs["api_key"] == ""


def test_blank_key_save_preserves_environment_key_and_explicit_clear_removes_it(monkeypatch):
    monkeypatch.setenv("STORYOS_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("STORYOS_MODEL", "env-model")
    monkeypatch.setenv("STORYOS_API_KEY", "env-secret")
    project_id = "environment-settings-regression"

    assert get_settings(project_id).api_key == "env-secret"
    preserved = update_settings(project_id, base_url="http://127.0.0.1:11434/v1", model="changed-model", api_key="")
    assert preserved.api_key == "env-secret"

    replaced = update_settings(project_id, api_key="new-secret")
    assert replaced.api_key == "new-secret"
    cleared = update_settings(project_id, clear_api_key=True)
    assert cleared.api_key == ""
