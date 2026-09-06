"""Project-scoped RAG settings and embedding provider selection.

Non-sensitive settings are persisted in the project database. Provider keys
are resolved through the OS secret store (or an explicit process-local
fallback) and never written to project data or returned by the API.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import hashlib
import os
from threading import RLock
from typing import Any
from urllib.parse import urlsplit

from .embeddings import EmbeddingProvider, EmbeddingUnavailable, create_embedding_provider
from .reranker import HttpRerankerProvider, RerankerProvider, RerankerUnavailable
from .secrets import SecretStore, SecretStoreUnavailable, create_secret_store


class RagSettingsError(ValueError):
    """The RAG configuration is invalid or internally inconsistent."""


RAG_MODES = frozenset({"local", "cloud", "auto"})
RAG_PROFILES = frozenset({"local-lite", "local-quality", "local-hybrid", "cloud-cn", "cloud-global"})
_LOCAL_PROFILES = frozenset({"local-lite", "local-quality", "local-hybrid"})
_CLOUD_PROFILES = frozenset({"cloud-cn", "cloud-global"})

_PROFILE_DEFAULTS: dict[str, tuple[str, int]] = {
    "local-lite": ("Qwen3-Embedding-0.6B", 1024),
    "local-quality": ("Qwen3-Embedding-4B", 1024),
    "local-hybrid": ("BAAI/bge-m3", 1024),
    "cloud-cn": ("text-embedding-v4", 1024),
    "cloud-global": ("text-embedding-3-large", 1024),
}


@dataclass(frozen=True)
class RagSettings:
    enabled: bool = True
    mode: str = "auto"
    profile: str = "local-lite"
    model: str = "Qwen3-Embedding-0.6B"
    dimensions: int = 1024
    base_url: str = ""
    model_path: str = ""
    reranker_model: str = ""
    api_key: str = ""

    def public(self, *, secret_storage: str = "process-memory") -> dict[str, Any]:
        hint = f"…{self.api_key[-4:]}" if len(self.api_key) >= 4 else ""
        if not self.enabled:
            status = "disabled"
        elif self.mode == "cloud" and not self.base_url:
            status = "unconfigured"
        elif self.mode == "cloud":
            status = "cloud_unverified"
        elif self.mode == "local":
            status = "local_unverified"
        else:
            status = "local_first_unverified"
        return {
            "enabled": self.enabled,
            "mode": self.mode,
            "profile": self.profile,
            "model": self.model,
            "dimensions": self.dimensions,
            "base_url": self.base_url,
            "model_path": self.model_path,
            "reranker_model": self.reranker_model,
            "has_api_key": bool(self.api_key),
            "api_key_hint": hint,
            "storage_scope": "project",
            "secret_storage": secret_storage,
            "rag_status": status,
        }

    def provider_values(self) -> dict[str, Any]:
        # ``auto`` is deliberately local-first. Remote access is selected only
        # by the explicit cloud mode, so indexing cannot upload text by surprise.
        provider = "cloud" if self.mode == "cloud" else "local"
        profile = self.profile
        if provider == "local" and profile in _CLOUD_PROFILES:
            profile = "local-lite"
        return {
            "provider": provider,
            "profile": profile,
            "model": self.model,
            "dimensions": self.dimensions,
            "base_url": self.base_url,
            "model_path": self.model_path,
            "api_key": self.api_key,
        }


_LOCK = RLock()
_SETTINGS: dict[str, RagSettings] = {}
_SECRET_STORE: SecretStore = create_secret_store()


def secret_storage_name() -> str:
    return _SECRET_STORE.name


def _settings_key(project_id: str, session: Any | None) -> str:
    return str(session.database_path.resolve()) if session is not None else str(project_id)


def _secret_account(project_id: str, session: Any | None) -> str:
    # A copied database may retain its logical project id. Key slots therefore
    # follow the database path whenever a session is available.
    if session is None:
        return f"project:{project_id}"
    digest = hashlib.sha256(str(session.database_path.resolve()).encode("utf-8")).hexdigest()[:32]
    return f"project-path:{digest}"


def _persisted_values(settings: RagSettings) -> dict[str, Any]:
    return {
        "enabled": settings.enabled,
        "mode": settings.mode,
        "profile": settings.profile,
        "model": settings.model,
        "dimensions": settings.dimensions,
        "base_url": settings.base_url,
        "model_path": settings.model_path,
        "reranker_model": settings.reranker_model,
    }


def _load_persisted_values(session: Any) -> dict[str, Any]:
    connection = session.connect()
    try:
        raw = connection.execute("SELECT rag_settings_json FROM project_meta WHERE project_id = ?", (session.project_id,)).fetchone()[0]
    finally:
        connection.close()
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _settings_from_values(base: RagSettings, values: dict[str, Any], api_key: str) -> RagSettings:
    return RagSettings(
        enabled=bool(values.get("enabled", base.enabled)),
        mode=_validate_mode(values.get("mode", base.mode)),
        profile=_validate_profile(values.get("profile", base.profile)),
        model=str(values.get("model", base.model)).strip() or base.model,
        dimensions=_validate_dimensions(values.get("dimensions", base.dimensions)),
        base_url=_validate_base_url(values.get("base_url", base.base_url)),
        model_path=str(values.get("model_path", base.model_path)).strip(),
        reranker_model=str(values.get("reranker_model", base.reranker_model)).strip(),
        api_key=api_key,
    )


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def _validate_base_url(value: str) -> str:
    value = str(value or "").strip().rstrip("/")
    if not value:
        return ""
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise RagSettingsError("base_url must be an http(s) URL")
    if parsed.username or parsed.password:
        raise RagSettingsError("base_url must not contain credentials")
    return value


def _validate_mode(value: str) -> str:
    value = str(value or "").strip().lower()
    if value not in RAG_MODES:
        raise RagSettingsError(f"mode must be one of: {', '.join(sorted(RAG_MODES))}")
    return value


def _validate_profile(value: str) -> str:
    value = str(value or "").strip().lower()
    if value not in RAG_PROFILES:
        raise RagSettingsError(f"profile must be one of: {', '.join(sorted(RAG_PROFILES))}")
    return value


def _validate_dimensions(value: Any) -> int:
    try:
        dimensions = int(value)
    except (TypeError, ValueError) as exc:
        raise RagSettingsError("dimensions must be a positive integer") from exc
    if dimensions < 1 or dimensions > 16384:
        raise RagSettingsError("dimensions must be between 1 and 16384")
    return dimensions


def _from_environment() -> RagSettings:
    profile = _validate_profile(os.getenv("STORYOS_RAG_PROFILE", "local-lite"))
    default_model, default_dimensions = _PROFILE_DEFAULTS[profile]
    return RagSettings(
        enabled=_env_bool("STORYOS_RAG_ENABLED", True),
        mode=_validate_mode(os.getenv("STORYOS_RAG_MODE", "auto")),
        profile=profile,
        model=str(os.getenv("STORYOS_RAG_MODEL", default_model)).strip() or default_model,
        dimensions=_validate_dimensions(os.getenv("STORYOS_RAG_DIMENSIONS", str(default_dimensions))),
        base_url=_validate_base_url(os.getenv("STORYOS_RAG_BASE_URL", "")),
        model_path=str(os.getenv("STORYOS_RAG_MODEL_PATH", "")).strip(),
        reranker_model=str(os.getenv("STORYOS_RAG_RERANKER_MODEL", "")).strip(),
        api_key=str(os.getenv("STORYOS_RAG_API_KEY", "")),
    )


def get_rag_settings(project_id: str, *, session: Any | None = None) -> RagSettings:
    with _LOCK:
        key = _settings_key(project_id, session)
        if key in _SETTINGS:
            return _SETTINGS[key]
        base = _from_environment()
        if session is None:
            return base
        values = _load_persisted_values(session)
        stored_key = _SECRET_STORE.get(_secret_account(project_id, session))
        settings = _settings_from_values(base, values, stored_key or base.api_key) if values else base
        _SETTINGS[key] = settings
        return settings


def update_rag_settings(
    project_id: str,
    *,
    enabled: bool | None = None,
    mode: str | None = None,
    profile: str | None = None,
    model: str | None = None,
    dimensions: Any = None,
    base_url: str | None = None,
    model_path: str | None = None,
    reranker_model: str | None = None,
    api_key: str | None = None,
    clear_api_key: bool = False,
    session: Any | None = None,
) -> RagSettings:
    with _LOCK:
        key = _settings_key(project_id, session)
        current = _SETTINGS.get(key) or get_rag_settings(project_id, session=session)
        next_settings = RagSettings(
            enabled=current.enabled if enabled is None else bool(enabled),
            mode=current.mode if mode is None else _validate_mode(mode),
            profile=current.profile if profile is None else _validate_profile(profile),
            model=current.model if model is None else str(model).strip(),
            dimensions=current.dimensions if dimensions is None else _validate_dimensions(dimensions),
            base_url=current.base_url if base_url is None else _validate_base_url(base_url),
            model_path=current.model_path if model_path is None else str(model_path).strip(),
            reranker_model=current.reranker_model if reranker_model is None else str(reranker_model).strip(),
            api_key="" if clear_api_key else (current.api_key if api_key is None or api_key == "" else str(api_key)),
        )
        if not next_settings.model:
            raise RagSettingsError("model is required")
        if clear_api_key:
            _SECRET_STORE.delete(_secret_account(project_id, session))
        elif api_key:
            _SECRET_STORE.set(_secret_account(project_id, session), str(api_key))
        if session is not None:
            with session.transaction() as connection:
                connection.execute("UPDATE project_meta SET rag_settings_json = ?, updated_at = CURRENT_TIMESTAMP WHERE project_id = ?", (json.dumps(_persisted_values(next_settings), ensure_ascii=False, sort_keys=True, separators=(",", ":")), project_id))
        _SETTINGS[key] = next_settings
        return next_settings


def provider_for(project_id: str, *, session: Any | None = None) -> EmbeddingProvider:
    settings = get_rag_settings(project_id, session=session)
    if not settings.enabled:
        raise EmbeddingUnavailable("embedding retrieval is disabled")
    if settings.mode == "cloud" and not settings.base_url:
        raise EmbeddingUnavailable("cloud embedding provider requires base_url")
    return create_embedding_provider(settings.provider_values())


def provider_for_values(values: dict[str, Any]) -> EmbeddingProvider:
    """Build a provider from request values without storing them."""

    settings = RagSettings(
        enabled=bool(values.get("enabled", True)),
        mode=_validate_mode(values.get("mode", "auto")),
        profile=_validate_profile(values.get("profile", "local-lite")),
        model=str(values.get("model", "")).strip(),
        dimensions=_validate_dimensions(values.get("dimensions", 1024)),
        base_url=_validate_base_url(values.get("base_url", "")),
        model_path=str(values.get("model_path", "")).strip(),
        reranker_model=str(values.get("reranker_model", "")).strip(),
        api_key=str(values.get("api_key", "")),
    )
    if not settings.model:
        raise RagSettingsError("model is required")
    if not settings.enabled:
        raise EmbeddingUnavailable("embedding retrieval is disabled")
    if settings.mode == "cloud" and not settings.base_url:
        raise EmbeddingUnavailable("cloud embedding provider requires base_url")
    return create_embedding_provider(settings.provider_values())


def reranker_for(project_id: str, *, session: Any | None = None) -> RerankerProvider | None:
    """Resolve the optional second-stage reranker without enabling it implicitly."""

    settings = get_rag_settings(project_id, session=session)
    if not settings.enabled or not settings.reranker_model:
        return None
    if settings.mode != "cloud" or not settings.base_url:
        raise RerankerUnavailable("configured reranker requires cloud mode and base_url")
    return HttpRerankerProvider(base_url=settings.base_url, model=settings.reranker_model, api_key=settings.api_key)


def reranker_for_values(values: dict[str, Any]) -> RerankerProvider:
    """Build a one-shot reranker from unsaved settings for connection tests."""

    model = str(values.get("reranker_model", "")).strip()
    if not model:
        raise RerankerUnavailable("reranker_model is required")
    mode = _validate_mode(values.get("mode", "auto"))
    base_url = _validate_base_url(values.get("base_url", ""))
    if mode != "cloud" or not base_url:
        raise RerankerUnavailable("configured reranker requires cloud mode and base_url")
    return HttpRerankerProvider(base_url=base_url, model=model, api_key=str(values.get("api_key", "")))
