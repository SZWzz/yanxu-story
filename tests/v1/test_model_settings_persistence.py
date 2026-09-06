"""L05 RED tests for durable nonsecret model settings and external keys."""

from pathlib import Path

from storyos.api.http import api_request
from storyos.ai import settings as model_settings
from storyos.context.secrets import SecretStoreUnavailable
from storyos.storage.db import open_project


class FakeSecretStore:
    name = "fake-keychain"
    durable = True

    def __init__(self):
        self.values = {}

    def get(self, account):
        return self.values.get(account, "")

    def set(self, account, value):
        self.values[account] = value

    def delete(self, account):
        self.values.pop(account, None)


def test_model_settings_survive_engine_restart_and_remain_project_isolated(tmp_path: Path, monkeypatch):
    store = FakeSecretStore()
    monkeypatch.setattr(model_settings, "_SECRET_STORE", store)
    model_settings._SETTINGS.clear()
    first = open_project(tmp_path / "first")
    second = open_project(tmp_path / "second")
    api_request(first, "PUT", "/api/v1/settings/model", {"base_url": "http://model-a/v1", "model": "a", "api_key": "key-a"})
    api_request(second, "PUT", "/api/v1/settings/model", {"base_url": "http://model-b/v1", "model": "b", "api_key": "key-b"})

    model_settings._SETTINGS.clear()
    first_reopened = open_project(tmp_path / "first")
    second_reopened = open_project(tmp_path / "second")
    first_loaded = api_request(first_reopened, "GET", "/api/v1/settings/model").json["settings"]
    second_loaded = api_request(second_reopened, "GET", "/api/v1/settings/model").json["settings"]
    assert first_loaded["model"] == "a" and first_loaded["has_api_key"] is True
    assert second_loaded["model"] == "b" and second_loaded["has_api_key"] is True
    assert first_loaded["storage_scope"] == "project"
    assert first_loaded["secret_storage"] == "fake-keychain"


def test_blank_key_preserves_saved_key_and_clear_overrides_environment(tmp_path: Path, monkeypatch):
    store = FakeSecretStore()
    monkeypatch.setattr(model_settings, "_SECRET_STORE", store)
    monkeypatch.setenv("STORYOS_API_KEY", "environment-key")
    model_settings._SETTINGS.clear()
    session = open_project(tmp_path / "book")
    saved = api_request(session, "PUT", "/api/v1/settings/model", {"base_url": "http://model/v1", "model": "local", "api_key": "saved-key"})
    assert saved.json["settings"]["has_api_key"] is True
    preserved = api_request(session, "PUT", "/api/v1/settings/model", {"api_key": ""})
    assert preserved.json["settings"]["has_api_key"] is True
    cleared = api_request(session, "PUT", "/api/v1/settings/model", {"clear_api_key": True})
    assert cleared.json["settings"]["has_api_key"] is False
    model_settings._SETTINGS.clear()
    reopened = api_request(open_project(tmp_path / "book"), "GET", "/api/v1/settings/model")
    assert reopened.json["settings"]["has_api_key"] is False


def test_copy_does_not_reuse_original_key_slot(tmp_path: Path, monkeypatch):
    store = FakeSecretStore()
    monkeypatch.setattr(model_settings, "_SECRET_STORE", store)
    model_settings._SETTINGS.clear()
    original = open_project(tmp_path / "original")
    api_request(original, "PUT", "/api/v1/settings/model", {"base_url": "http://model/v1", "model": "local", "api_key": "original-key"})
    copied = open_project(tmp_path / "copy")
    with copied.transaction() as connection:
        connection.execute("UPDATE project_meta SET project_id = ?", (original.project_id,))
    model_settings._SETTINGS.clear()
    # The copy is a separate database path even when a migration/import keeps
    # the same logical project id.
    loaded = api_request(open_project(tmp_path / "copy"), "GET", "/api/v1/settings/model")
    assert loaded.json["settings"]["has_api_key"] is False


def test_unavailable_secret_store_is_not_reported_as_saved(tmp_path: Path, monkeypatch):
    class UnavailableStore(FakeSecretStore):
        name = "os-keychain"

        def set(self, account, value):
            raise SecretStoreUnavailable("keychain locked")

    monkeypatch.setattr(model_settings, "_SECRET_STORE", UnavailableStore())
    model_settings._SETTINGS.clear()
    response = api_request(
        open_project(tmp_path / "locked"),
        "PUT",
        "/api/v1/settings/model",
        {"base_url": "http://model/v1", "model": "local", "api_key": "secret"},
    )
    assert response.status == 503
    assert response.json["error"]["code"] == "secret_store_unavailable"
