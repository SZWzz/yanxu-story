"""Process-local model settings and provider selection.

V1 deliberately does not put API keys in the project SQLite database, backup
artifacts, or browser storage.  A desktop keyring/server secret adapter can be
added later without changing the provider contract; until then settings live
only for the current engine process and can be supplied again on restart.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from threading import RLock
from urllib.parse import urlsplit

from .provider import OpenAICompatibleProvider, Provider, ProviderUnavailable, UnconfiguredProvider


class SettingsError(ValueError):
    pass


@dataclass(frozen=True)
class ModelSettings:
    base_url: str = ""
    model: str = ""
    api_key: str = ""

    def public(self) -> dict[str, str | bool]:
        hint = f"…{self.api_key[-4:]}" if len(self.api_key) >= 4 else ""
        model_status = "configured_unverified" if self.base_url and self.model else "unconfigured"
        return {"base_url": self.base_url, "model": self.model, "has_api_key": bool(self.api_key), "api_key_hint": hint, "storage_scope": "process", "model_status": model_status}


_LOCK = RLock()
_SETTINGS: dict[str, ModelSettings] = {}


def _validate_base_url(value: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        return ""
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise SettingsError("base_url must be an http(s) URL")
    if parsed.username or parsed.password:
        raise SettingsError("base_url must not contain credentials")
    return value


def get_settings(project_id: str) -> ModelSettings:
    with _LOCK:
        if project_id in _SETTINGS:
            return _SETTINGS[project_id]
        return ModelSettings(base_url=os.getenv("STORYOS_BASE_URL", ""), model=os.getenv("STORYOS_MODEL", ""), api_key=os.getenv("STORYOS_API_KEY", ""))


def update_settings(project_id: str, *, base_url: str | None = None, model: str | None = None, api_key: str | None = None, clear_api_key: bool = False) -> ModelSettings:
    with _LOCK:
        current = _SETTINGS.get(project_id) or get_settings(project_id)
        next_settings = ModelSettings(
            base_url=_validate_base_url(current.base_url if base_url is None else base_url),
            model=current.model if model is None else str(model).strip(),
            api_key="" if clear_api_key else (current.api_key if api_key is None or api_key == "" else str(api_key)),
        )
        _SETTINGS[project_id] = next_settings
        return next_settings


def provider_for(project_id: str) -> Provider:
    settings = get_settings(project_id)
    if not settings.base_url or not settings.model:
        return UnconfiguredProvider()
    try:
        return OpenAICompatibleProvider(base_url=settings.base_url, model=settings.model, api_key=settings.api_key)
    except ProviderUnavailable:
        return UnconfiguredProvider()


def provider_for_values(*, base_url: str, model: str, api_key: str = "") -> Provider:
    base_url = _validate_base_url(base_url)
    if not base_url or not model.strip():
        raise ProviderUnavailable("model provider is not configured")
    return OpenAICompatibleProvider(base_url=base_url, model=model, api_key=api_key)
