"""Provider model metadata plus the cached models.dev catalog."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Mapping
from urllib import error as urllib_error
from urllib import request as urllib_request

from .provider_contracts import _positive_int


MODELS_DEV_URL = "https://models.dev/api.json"


MODELS_DEV_TTL_SECONDS = 4 * 60 * 60


# Some providers document model limits outside their OpenAI-compatible /models
# response. Keep source-backed limits here; API metadata still takes precedence,
# followed by these provider specs and then models.dev.
_PROVIDER_DOCUMENTED_MODEL_LIMITS: dict[str, dict[str, dict[str, int]]] = {
    "deepseek": {
        # DeepSeek API model catalog publishes these exact limits. The legacy
        # V4 Flash IDs are currently routed to V4.1 Flash by DeepSeek.
        "deepseek-flash": {
            "context_window": 1_048_576,
            "max_output_tokens": 393_216,
        },
        "deepseek-v4-flash": {
            "context_window": 1_048_576,
            "max_output_tokens": 393_216,
        },
        "deepseek-v4-flash-vision-exp": {
            "context_window": 1_048_576,
            "max_output_tokens": 393_216,
        },
    },
    "command-code": {
        # CommandCode exposes DeepSeek as a namespaced model. Keep the alias
        # here because its public /models response omits max-output metadata.
        "deepseek/deepseek-v4.1-flash": {
            "context_window": 1_048_576,
            "max_output_tokens": 393_216,
        },
        "deepseek-v4.1-flash": {
            "context_window": 1_048_576,
            "max_output_tokens": 393_216,
        },
    },
    "glm": {
        "glm-4.7-flash": {
            "context_window": 200_000,
            "max_output_tokens": 128 * 1024,
        },
    },
}

_PROVIDER_DOCUMENTATION_SOURCES = {
    "deepseek": "deepseek-docs",
    "command-code": "command-code-model-spec",
    "glm": "zhipu-docs",
}


def _provider_documentation_source(provider: str) -> str:
    provider_id = str(provider or "").strip().lower()
    return _PROVIDER_DOCUMENTATION_SOURCES.get(provider_id, "provider-docs")


def _provider_documentation_metadata_for_model(provider: str, model: str) -> dict[str, int]:
    provider_id = str(provider or "").strip().lower()
    model_id = str(model or "").strip().lower()
    if not provider_id or not model_id:
        return {}
    catalog = _PROVIDER_DOCUMENTED_MODEL_LIMITS.get(provider_id, {})
    for candidate in (model_id, model_id.rsplit("/", 1)[-1]):
        metadata = catalog.get(candidate)
        if metadata:
            return dict(metadata)
    return {}


def _model_metadata(row: Mapping[str, Any]) -> dict[str, int]:
    nested = row.get("limits") if isinstance(row.get("limits"), Mapping) else {}
    limit = row.get("limit") if isinstance(row.get("limit"), Mapping) else {}
    context_window = next(
        (
            _positive_int(source.get(key))
            for source in (row, nested, limit)
            for key in (
                "context_window",
                "context_length",
                "max_context_length",
                "max_input_tokens",
                "input_token_limit",
                "context_tokens",
                "context",
                "max_position_embeddings",
                "max_model_len",
                "max_sequence_length",
                "max_seq_len",
                "n_ctx_train",
                "n_ctx",
                "ctx_size",
            )
            if _positive_int(source.get(key)) is not None
        ),
        None,
    )
    max_output_tokens = next(
        (
            _positive_int(source.get(key))
            for source in (row, nested, limit)
            for key in (
                "max_output_tokens",
                "max_completion_tokens",
                "output_token_limit",
                "output",
            )
            if _positive_int(source.get(key)) is not None
        ),
        None,
    )
    metadata: dict[str, int] = {}
    if context_window is not None:
        metadata["context_window"] = context_window
    if max_output_tokens is not None:
        metadata["max_output_tokens"] = max_output_tokens
    return metadata


def _metadata_with_source(metadata: Mapping[str, Any] | None, source: str) -> dict[str, Any]:
    """Attach a provenance label to non-sensitive model capability metadata."""

    result = {
        name: value
        for name in ("context_window", "max_output_tokens")
        if (value := _positive_int((metadata or {}).get(name))) is not None
    }
    if result.get("context_window"):
        result["context_window_source"] = source
    if result:
        result["metadata_source"] = source
    return result


def _metadata_has_limits(metadata: Mapping[str, Any] | None) -> bool:
    return bool(
        _positive_int((metadata or {}).get("context_window"))
        or _positive_int((metadata or {}).get("max_output_tokens"))
    )


def _models_dev_cache_path() -> Path:
    explicit = os.getenv("STORYIDE_MODELS_DEV_CACHE_FILE", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    xdg_cache = os.getenv("XDG_CACHE_HOME", "").strip()
    if xdg_cache:
        return Path(xdg_cache).expanduser() / "storyide" / "models_dev_cache.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "StoryIDE" / "models_dev_cache.json"
    if os.name == "nt":
        local_app_data = os.getenv("LOCALAPPDATA", "").strip()
        root = Path(local_app_data).expanduser() if local_app_data else Path.home() / "AppData" / "Local"
        return root / "StoryIDE" / "models_dev_cache.json"
    return Path.home() / ".cache" / "storyide" / "models_dev_cache.json"


def _models_dev_normalize(payload: Any) -> dict[str, dict[str, dict[str, int]]]:
    """Normalize models.dev's provider/model registry to the Yanxu shape."""

    if not isinstance(payload, Mapping):
        return {}
    providers: dict[str, dict[str, dict[str, int]]] = {}
    for provider_id, provider_row in payload.items():
        if not isinstance(provider_row, Mapping):
            continue
        models = provider_row.get("models")
        if not isinstance(models, Mapping):
            continue
        normalized_models: dict[str, dict[str, int]] = {}
        for model_id, model_row in models.items():
            if not isinstance(model_row, Mapping):
                continue
            resolved_id = str(model_row.get("id") or model_id).strip()
            metadata = _model_metadata(model_row)
            if resolved_id and metadata:
                normalized_models[resolved_id] = metadata
        if normalized_models:
            providers[str(provider_id).strip().lower()] = normalized_models
    return providers


def _read_models_dev_cache(path: Path) -> dict[str, Any] | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError):
        return None
    if not isinstance(raw, Mapping):
        return None
    providers = raw.get("providers")
    fetched_at = raw.get("fetched_at")
    if not isinstance(providers, Mapping):
        return None
    try:
        fetched_at_value = float(fetched_at)
    except (TypeError, ValueError):
        return None
    return {
        "fetched_at": fetched_at_value,
        "etag": str(raw.get("etag") or ""),
        "providers": {
            str(provider).strip().lower(): dict(models)
            for provider, models in providers.items()
            if isinstance(models, Mapping)
        },
    }


def _write_models_dev_cache(path: Path, *, providers: Mapping[str, Any], etag: str) -> None:
    payload = {
        "fetched_at": time.time(),
        "etag": etag,
        "providers": providers,
    }
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


_MODELS_DEV_MEMORY_CACHE: dict[str, dict[str, Any]] = {}


def _load_models_dev_catalog(provider_id: str, *, timeout_seconds: float) -> dict[str, dict[str, int]]:
    """Resolve a provider-aware model catalog with a Hermes-style disk cache."""

    path = _models_dev_cache_path()
    cache_key = str(path.expanduser().resolve())
    now = time.time()
    cached = _MODELS_DEV_MEMORY_CACHE.get(cache_key) or _read_models_dev_cache(path)
    if cached:
        _MODELS_DEV_MEMORY_CACHE[cache_key] = cached
        if now - float(cached.get("fetched_at") or 0) < MODELS_DEV_TTL_SECONDS:
            providers = cached.get("providers") or {}
            return dict(providers.get(provider_id, {}))

    headers = {
        "Accept": "application/json",
        "User-Agent": "Yanxu/0.6.0a1",
    }
    if cached and cached.get("etag"):
        headers["If-None-Match"] = str(cached["etag"])
    http_request = urllib_request.Request(MODELS_DEV_URL, headers=headers, method="GET")
    try:
        with urllib_request.urlopen(
            http_request,
            timeout=max(1.0, min(float(timeout_seconds), 30.0)),
        ) as response:
            status = int(getattr(response, "status", 200) or 200)
            if status == 304 and cached:
                cached["fetched_at"] = now
                _MODELS_DEV_MEMORY_CACHE[cache_key] = cached
                _write_models_dev_cache(
                    path,
                    providers=cached.get("providers") or {},
                    etag=str(cached.get("etag") or ""),
                )
                return dict((cached.get("providers") or {}).get(provider_id, {}))
            payload = json.loads(response.read().decode("utf-8"))
            providers = _models_dev_normalize(payload)
            if not providers:
                raise ValueError("models.dev catalog was empty")
            response_headers = getattr(response, "headers", {})
            etag = str(response_headers.get("ETag") or response_headers.get("etag") or "")
            fresh = {"fetched_at": now, "etag": etag, "providers": providers}
            _MODELS_DEV_MEMORY_CACHE[cache_key] = fresh
            _write_models_dev_cache(path, providers=providers, etag=etag)
            return dict(providers.get(provider_id, {}))
    except urllib_error.HTTPError as exc:
        if exc.code == 304 and cached:
            cached["fetched_at"] = now
            _MODELS_DEV_MEMORY_CACHE[cache_key] = cached
            return dict((cached.get("providers") or {}).get(provider_id, {}))
    except (OSError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        pass

    # A stale registry is still more useful than losing a known model window.
    if cached:
        return dict((cached.get("providers") or {}).get(provider_id, {}))
    return {}


def _models_dev_metadata_for_model(
    catalog: Mapping[str, Mapping[str, Any]],
    model: str,
) -> dict[str, int]:
    requested = str(model or "").strip()
    if not requested:
        return {}
    candidates = [requested]
    if "/" in requested:
        candidates.append(requested.rsplit("/", 1)[-1])
    lower_index = {str(key).lower(): value for key, value in catalog.items()}
    for candidate in candidates:
        metadata = catalog.get(candidate) or lower_index.get(candidate.lower())
        if isinstance(metadata, Mapping):
            return {
                name: value
                for name in ("context_window", "max_output_tokens")
                if (value := _positive_int(metadata.get(name))) is not None
            }
    return {}
