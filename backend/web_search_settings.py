"""Global, non-secret configuration and encrypted credentials for web search."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .provider_credentials import (
    ProviderCredentialError,
    _atomic_write,
    _exclusive_store_lock,
    clear_provider_api_key,
    get_provider_api_key,
    provider_credentials_path,
    set_provider_api_key,
)

WEB_SEARCH_PROVIDERS = ("auto", "tavily", "exa", "brave", "searxng", "duckduckgo")
API_KEY_PROVIDERS = ("tavily", "exa", "brave")
API_KEY_ENV_NAMES = {
    "tavily": ("STORYIDE_TAVILY_API_KEY", "TAVILY_API_KEY"),
    "exa": ("STORYIDE_EXA_API_KEY", "EXA_API_KEY"),
    "brave": ("STORYIDE_BRAVE_API_KEY", "BRAVE_SEARCH_API_KEY"),
}
SEARXNG_URL_ENV_NAMES = ("STORYIDE_SEARXNG_BASE_URL", "SEARXNG_BASE_URL")
PROVIDER_ENV_NAME = "STORYIDE_WEB_SEARCH_PROVIDER"

_CONFIG_VERSION = 1
_FILE_LOCK = threading.RLock()


class WebSearchSettingsError(ValueError):
    """A safe validation or storage error for web search settings."""


def _settings_path() -> Path:
    credentials_path = provider_credentials_path()
    return credentials_path.with_name(f"{credentials_path.stem}.web-search.json")


def _readable_settings_path() -> Path:
    path = _settings_path()
    if path.exists():
        return path
    from .provider_credentials import base_credentials_path

    credentials_path = base_credentials_path()
    legacy = credentials_path.with_name(f"{credentials_path.stem}.web-search.json")
    return legacy if legacy.exists() else path


def _default_config() -> dict[str, str]:
    return {"provider": "auto", "searxng_base_url": ""}


def _normalize_searxng_url(value: Any) -> str:
    base_url = str(value or "").strip().rstrip("/")
    if not base_url:
        return ""
    if len(base_url) > 2048:
        raise WebSearchSettingsError("SearXNG 地址不能超过 2048 个字符。")
    try:
        parts = urlsplit(base_url)
        hostname = parts.hostname
        _ = parts.port
    except ValueError:
        raise WebSearchSettingsError("SearXNG 地址格式无效。") from None
    if (
        parts.scheme not in {"http", "https"}
        or not hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
    ):
        raise WebSearchSettingsError("请输入不带账号、查询参数或片段的 HTTP(S) SearXNG 地址。")
    if parts.scheme == "http" and hostname.casefold() not in {"localhost", "127.0.0.1", "::1"}:
        raise WebSearchSettingsError("远程 SearXNG 实例必须使用 HTTPS。")
    if any(segment in {".", ".."} for segment in parts.path.split("/")):
        raise WebSearchSettingsError("SearXNG 地址路径无效。")
    return base_url


def _read_config() -> dict[str, str]:
    path = _readable_settings_path()
    if not path.exists():
        return _default_config()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProviderCredentialError("web search settings file is unreadable") from exc
    if not isinstance(payload, dict) or payload.get("version") != _CONFIG_VERSION:
        raise ProviderCredentialError("web search settings file has an unsupported format")
    provider = payload.get("provider", "auto")
    if not isinstance(provider, str) or provider not in WEB_SEARCH_PROVIDERS:
        raise ProviderCredentialError("web search settings file has an invalid provider")
    try:
        searxng_base_url = _normalize_searxng_url(payload.get("searxng_base_url", ""))
    except WebSearchSettingsError as exc:
        raise ProviderCredentialError("web search settings file has an invalid SearXNG URL") from exc
    return {"provider": provider, "searxng_base_url": searxng_base_url}


def read_web_search_config() -> dict[str, str]:
    path = _readable_settings_path()
    with _FILE_LOCK, _exclusive_store_lock(path):
        return _read_config()


def _write_config(config: Mapping[str, str]) -> None:
    path = _settings_path()
    payload = {
        "version": _CONFIG_VERSION,
        "provider": config["provider"],
        "searxng_base_url": config["searxng_base_url"],
    }
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    with _FILE_LOCK, _exclusive_store_lock(path):
        _atomic_write(path, serialized)


def _environment_value(names: tuple[str, ...]) -> str:
    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return ""


def configured_search_api_key(provider: str) -> str:
    if provider not in API_KEY_ENV_NAMES:
        return ""
    return _environment_value(API_KEY_ENV_NAMES[provider]) or get_provider_api_key(
        f"storyide-web-search-{provider}"
    )


def configured_searxng_url() -> str:
    return _environment_value(SEARXNG_URL_ENV_NAMES) or read_web_search_config()["searxng_base_url"]


def get_web_search_settings_payload() -> dict[str, Any]:
    config = read_web_search_config()
    api_keys: dict[str, dict[str, bool]] = {}
    for provider in API_KEY_PROVIDERS:
        api_keys[provider] = {
            "saved": bool(get_provider_api_key(f"storyide-web-search-{provider}")),
            "environment": bool(_environment_value(API_KEY_ENV_NAMES[provider])),
        }
    return {
        "provider": config["provider"],
        "searxng_base_url": config["searxng_base_url"],
        "provider_from_environment": bool(os.getenv(PROVIDER_ENV_NAME, "").strip()),
        "searxng_url_from_environment": bool(_environment_value(SEARXNG_URL_ENV_NAMES)),
        "api_keys": api_keys,
    }


def update_web_search_settings(data: Mapping[str, Any]) -> dict[str, Any]:
    path = _settings_path()
    with _FILE_LOCK, _exclusive_store_lock(path):
        return _update_web_search_settings_locked(data)


def _update_web_search_settings_locked(data: Mapping[str, Any]) -> dict[str, Any]:
    allowed = {"provider", "searxng_base_url", "api_key_provider", "api_key", "clear_api_key"}
    unknown = set(data) - allowed
    if unknown:
        raise WebSearchSettingsError("网页搜索设置包含不支持的字段。")

    config = read_web_search_config()
    if "provider" in data:
        provider = data["provider"]
        if not isinstance(provider, str) or provider not in WEB_SEARCH_PROVIDERS:
            raise WebSearchSettingsError("请选择有效的网页搜索服务。")
        config["provider"] = provider
    if "searxng_base_url" in data:
        config["searxng_base_url"] = _normalize_searxng_url(data["searxng_base_url"])

    api_key_provider = data.get("api_key_provider")
    api_key = data.get("api_key")
    clear_api_key = data.get("clear_api_key", False)
    if not isinstance(clear_api_key, bool):
        raise WebSearchSettingsError("密钥清除标记无效。")
    if clear_api_key and api_key:
        raise WebSearchSettingsError("不能同时替换和清除 API 密钥。")
    if api_key_provider is not None and api_key_provider not in API_KEY_PROVIDERS:
        raise WebSearchSettingsError("请选择有效的 API 密钥服务。")
    if api_key and api_key_provider is None:
        raise WebSearchSettingsError("保存 API 密钥时必须指定服务。")
    if api_key is not None and (not isinstance(api_key, str) or len(api_key) > 8192):
        raise WebSearchSettingsError("API 密钥格式无效或长度超出限制。")

    # Validate the full update before either store is changed.
    if api_key:
        set_provider_api_key(f"storyide-web-search-{api_key_provider}", api_key)
    elif clear_api_key:
        if api_key_provider is None:
            raise WebSearchSettingsError("清除 API 密钥时必须指定服务。")
        clear_provider_api_key(f"storyide-web-search-{api_key_provider}")

    if "provider" in data or "searxng_base_url" in data:
        _write_config(config)
    return get_web_search_settings_payload()
