import json

from backend.ai import (
    get_model_settings,
    provider_for,
    resolve_provider_api_key,
    update_model_settings,
)
from backend.provider_credentials import read_provider_credentials
from backend.provider_credentials import is_provider_disabled
from backend.provider_credentials import set_provider_profile
from backend.story_state import StoryStateStore


def test_provider_credentials_are_persisted_per_provider_and_reloaded(tmp_path, monkeypatch):
    credentials_path = tmp_path / "agent" / "providers.json"
    monkeypatch.setenv("STORYIDE_PROVIDER_CONFIG_FILE", str(credentials_path))

    store = StoryStateStore(tmp_path / "story", project_id="alpha")
    update_model_settings(store, provider="deepseek", api_key="deepseek-secret")
    update_model_settings(store, provider="openai", api_key="openai-secret")

    assert resolve_provider_api_key(store, "deepseek") == "deepseek-secret"
    assert resolve_provider_api_key(store, "openai") == "openai-secret"

    payload = json.loads(credentials_path.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert set(payload["providers"]) == {"deepseek", "openai"}
    assert payload["providers"]["deepseek"]["api_key"] != "deepseek-secret"
    assert read_provider_credentials() == {
        "deepseek": "deepseek-secret",
        "openai": "openai-secret",
    }
    assert "deepseek-secret" not in store.db_path.read_bytes().decode("utf-8", errors="ignore")

    # A fresh settings read must use the same file-backed credential source.
    settings = get_model_settings(store)
    assert settings["secret_storage"] == "provider-file"
    assert settings["has_api_key"] is True
    for provider in ("deepseek", "openai"):
        assert settings["provider_credentials"][provider]["has_api_key"] is True
        assert settings["provider_credentials"][provider]["secret_storage"] == "provider-file"
        assert settings["provider_credentials"][provider]["reasoning_effort"] == "none"
        assert settings["provider_credentials"][provider]["reasoning_effort_options"]


def test_provider_config_file_keeps_each_provider_profile_with_the_credential(tmp_path, monkeypatch):
    credentials_path = tmp_path / "agent" / "providers.json"
    monkeypatch.setenv("STORYIDE_PROVIDER_CONFIG_FILE", str(credentials_path))

    store = StoryStateStore(tmp_path / "story", project_id="alpha")
    update_model_settings(
        store,
        provider="openai",
        base_url="https://example.test/v1",
        model="gpt-5-mini",
        timeout_seconds=42,
        context_window_override=131072,
        reasoning_effort="high",
        api_key="openai-secret",
    )

    payload = json.loads(credentials_path.read_text(encoding="utf-8"))
    profile = payload["providers"]["openai"]["config"]
    assert profile == {
        "base_url": "https://example.test/v1",
        "context_window": 131072,
        "context_window_source": "manual",
        "max_output_tokens": None,
        "model": "gpt-5-mini",
        "reasoning_effort": "high",
        "timeout_seconds": 42.0,
    }
    assert payload["providers"]["openai"]["api_key"] != "openai-secret"


def test_reasoning_effort_is_kept_per_provider_and_returned_without_secrets(tmp_path, monkeypatch):
    credentials_path = tmp_path / "agent" / "providers.json"
    monkeypatch.setenv("STORYIDE_PROVIDER_CONFIG_FILE", str(credentials_path))

    store = StoryStateStore(tmp_path / "story", project_id="alpha")
    update_model_settings(store, provider="openai", model="gpt-5", reasoning_effort="high")
    update_model_settings(store, provider="deepseek", model="deepseek-v4-flash", reasoning_effort="low")

    deepseek = get_model_settings(store)
    assert deepseek["reasoning_effort"] == "low"
    assert deepseek["effective_reasoning_effort"] == "low"
    assert deepseek["reasoning_effort_fallback"] is None
    assert {item["value"] for item in deepseek["reasoning_effort_options"]} >= {"none", "low", "medium", "high"}

    update_model_settings(store, provider="opencode-go", model="deepseek-v4-flash", reasoning_effort="high")
    opencode = get_model_settings(store)
    assert opencode["reasoning_effort"] == "high"
    assert opencode["effective_reasoning_effort"] == "high"
    assert opencode["reasoning_effort_options"][-1]["value"] == "max"

    update_model_settings(store, provider="openai")
    assert get_model_settings(store)["reasoning_effort"] == "high"
    update_model_settings(store, provider="deepseek")
    assert get_model_settings(store)["reasoning_effort"] == "low"

    raw = json.loads(credentials_path.read_text(encoding="utf-8"))
    assert raw["providers"]["openai"]["config"]["reasoning_effort"] == "high"
    assert raw["providers"]["deepseek"]["config"]["reasoning_effort"] == "low"


def test_ui_and_agent_read_the_same_file_backed_provider_profile(tmp_path, monkeypatch):
    credentials_path = tmp_path / "agent" / "providers.json"
    monkeypatch.setenv("STORYIDE_PROVIDER_CONFIG_FILE", str(credentials_path))

    store = StoryStateStore(tmp_path / "story", project_id="alpha")
    update_model_settings(store, provider="openai", api_key="openai-secret")
    set_provider_profile(
        "openai",
        {
            "base_url": "https://profile.example/v1",
            "model": "gpt-5",
            "timeout_seconds": 33,
            "context_window": 65536,
            "max_output_tokens": 4096,
            "context_window_source": "models.dev",
        },
    )

    settings = get_model_settings(store)
    runtime_provider = provider_for(store)
    assert settings["base_url"] == "https://profile.example/v1"
    assert settings["model"] == "gpt-5"
    assert settings["context_window"] == 65536
    assert settings["context_window_source"] == "models.dev"
    assert runtime_provider.base_url == "https://profile.example/v1"
    assert runtime_provider.model == "gpt-5"
    assert runtime_provider.context_window == 65536


def test_clearing_one_provider_credential_keeps_other_provider_credentials(tmp_path, monkeypatch):
    credentials_path = tmp_path / "agent" / "providers.json"
    monkeypatch.setenv("STORYIDE_PROVIDER_CONFIG_FILE", str(credentials_path))

    store = StoryStateStore(tmp_path / "story", project_id="alpha")
    update_model_settings(store, provider="deepseek", api_key="deepseek-secret")
    update_model_settings(store, provider="openai", api_key="openai-secret")

    update_model_settings(store, provider="deepseek", clear_api_key=True)

    assert resolve_provider_api_key(store, "deepseek") == ""
    assert resolve_provider_api_key(store, "openai") == "openai-secret"
    assert is_provider_disabled("deepseek") is True


def test_legacy_global_key_only_applies_to_active_provider(monkeypatch, tmp_path):
    monkeypatch.setenv("STORYIDE_API_KEY", "legacy-active-key")
    store = StoryStateStore(tmp_path / "story", project_id="alpha")

    update_model_settings(
        store,
        provider="openai",
        model="gpt-5-mini",
        api_key=None,
    )

    settings = get_model_settings(store)
    assert settings["has_api_key"] is True
    assert settings["secret_storage"] == "environment"
    assert settings["provider_credentials"]["openai"]["has_api_key"] is True
    assert settings["provider_credentials"]["openai"]["secret_storage"] == "environment"
    assert settings["provider_credentials"]["deepseek"]["has_api_key"] is False
    assert settings["provider_credentials"]["offline"]["has_api_key"] is False
