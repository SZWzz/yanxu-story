"""Project-scoped model settings with external provider secrets."""

from __future__ import annotations

from dataclasses import dataclass
import os
import hashlib
import json
from threading import RLock
from typing import Any
from urllib.parse import urlsplit

from .provider import OpenAICompatibleProvider, Provider, ProviderUnavailable, UnconfiguredProvider
from ..context.secrets import SecretStore, SecretStoreUnavailable, create_secret_store


class SettingsError(ValueError):
    pass


@dataclass(frozen=True)
class ModelSettings:
    base_url: str = ""
    model: str = ""
    api_key: str = ""
    api_key_cleared: bool = False

    def public(self, *, secret_storage: str = "process-memory") -> dict[str, str | bool]:
        hint = f"…{self.api_key[-4:]}" if len(self.api_key) >= 4 else ""
        model_status = "configured_unverified" if self.base_url and self.model else "unconfigured"
        return {"base_url": self.base_url, "model": self.model, "has_api_key": bool(self.api_key), "api_key_hint": hint, "storage_scope": "project", "secret_storage": secret_storage, "model_status": model_status}


_LOCK = RLock()
_SETTINGS: dict[str, ModelSettings] = {}
_SECRET_STORE: SecretStore = create_secret_store(service="StoryOS/Model")


def secret_storage_name() -> str:
    return _SECRET_STORE.name


def _settings_key(project_id: str, session: Any | None) -> str:
    return str(session.database_path.resolve()) if session is not None else str(project_id)


def _secret_account(project_id: str, session: Any | None) -> str:
    if session is None:
        return f"project:{project_id}"
    digest = hashlib.sha256(str(session.database_path.resolve()).encode("utf-8")).hexdigest()[:32]
    return f"project-path:{digest}"


def _load_persisted_values(session: Any) -> dict[str, Any]:
    connection = session.connect()
    try:
        raw = connection.execute("SELECT model_settings_json FROM project_meta WHERE project_id = ?", (session.project_id,)).fetchone()[0]
    finally:
        connection.close()
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _persisted_values(settings: ModelSettings) -> dict[str, Any]:
    return {"base_url": settings.base_url, "model": settings.model, "api_key_cleared": settings.api_key_cleared}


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


def get_settings(project_id: str, *, session: Any | None = None) -> ModelSettings:
    with _LOCK:
        key = _settings_key(project_id, session)
        if key in _SETTINGS:
            return _SETTINGS[key]
        values = _load_persisted_values(session) if session is not None else {}
        cleared = bool(values.get("api_key_cleared", False))
        stored_key = _SECRET_STORE.get(_secret_account(project_id, session))
        settings = ModelSettings(
            base_url=_validate_base_url(values.get("base_url", os.getenv("STORYOS_BASE_URL", ""))),
            model=str(values.get("model", os.getenv("STORYOS_MODEL", ""))).strip(),
            api_key="" if cleared else (stored_key or os.getenv("STORYOS_API_KEY", "")),
            api_key_cleared=cleared,
        )
        _SETTINGS[key] = settings
        return settings


def update_settings(project_id: str, *, base_url: str | None = None, model: str | None = None, api_key: str | None = None, clear_api_key: bool = False, session: Any | None = None) -> ModelSettings:
    with _LOCK:
        key = _settings_key(project_id, session)
        current = _SETTINGS.get(key) or get_settings(project_id, session=session)
        account = _secret_account(project_id, session)
        cleared = current.api_key_cleared
        if clear_api_key:
            _SECRET_STORE.delete(account)
            cleared = True
        elif api_key:
            _SECRET_STORE.set(account, str(api_key))
            cleared = False
        next_settings = ModelSettings(
            base_url=_validate_base_url(current.base_url if base_url is None else base_url),
            model=current.model if model is None else str(model).strip(),
            api_key="" if clear_api_key else (current.api_key if api_key is None or api_key == "" else str(api_key)),
            api_key_cleared=cleared,
        )
        if session is not None:
            with session.transaction() as connection:
                connection.execute("UPDATE project_meta SET model_settings_json = ?, updated_at = CURRENT_TIMESTAMP WHERE project_id = ?", (json.dumps(_persisted_values(next_settings), ensure_ascii=False, sort_keys=True, separators=(",", ":")), project_id))
        _SETTINGS[key] = next_settings
        return next_settings


def provider_for(project_id: str, *, session: Any | None = None) -> Provider:
    settings = get_settings(project_id, session=session)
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
