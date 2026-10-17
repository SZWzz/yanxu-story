"""Persistent, redacted settings for optional System One semantic routing."""

from __future__ import annotations

import math
import os
from threading import RLock
from typing import Any

from .model_settings import resolve_provider_api_key
from .provider_credentials import (
    clear_provider_api_key,
    get_provider_api_key,
    normalize_provider_name,
    set_provider_api_key,
)
from .story_state import StoryStateStore

SEMANTIC_ROUTING_PROVIDERS: dict[str, dict[str, str]] = {
    "typesafe": {
        "label": "TypeSafe",
        "base_url": "https://api.typesafe.ai/v1",
        "model": "jev-latest",
    },
    "command-code": {
        "label": "CommandCode",
        "base_url": "https://api.commandcode.ai/provider/v1",
        "model": "typesafe/jev",
    },
}
SEMANTIC_ROUTING_DEFAULT_TIMEOUT = 5.0
SEMANTIC_ROUTING_MAX_TIMEOUT = 30.0
_SETTINGS_LOCK = RLock()
_DEFAULT_SETTINGS = {
    "scope_id": "__global__",
    "strategy": "rules_first",
    "provider": "typesafe",
    "model": SEMANTIC_ROUTING_PROVIDERS["typesafe"]["model"],
    "timeout_seconds": SEMANTIC_ROUTING_DEFAULT_TIMEOUT,
}


def _ensure_table(store: StoryStateStore) -> None:
    with store.transaction() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS story_semantic_routing_settings (
                scope_id TEXT PRIMARY KEY,
                strategy TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                timeout_seconds REAL NOT NULL,
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )


def _values(store: StoryStateStore) -> dict[str, Any]:
    _ensure_table(store)
    with store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM story_semantic_routing_settings WHERE scope_id = ?",
            ("__global__",),
        ).fetchone()
    return dict(row) if row else dict(_DEFAULT_SETTINGS)


def _secret_status(store: StoryStateStore, provider: str) -> tuple[bool, str]:
    key = resolve_provider_api_key(store, provider)
    if not key:
        return False, "none"
    if get_provider_api_key(provider):
        return True, "provider-file"
    return True, "environment"


def get_semantic_routing_settings(store: StoryStateStore) -> dict[str, Any]:
    """Return the active choice and credential presence without returning secrets."""

    with _SETTINGS_LOCK:
        values = _values(store)
        provider = normalize_provider_name(values.get("provider") or "typesafe")
        if provider not in SEMANTIC_ROUTING_PROVIDERS:
            provider = "typesafe"
        credentials = {
            name: {
                "has_api_key": _secret_status(store, name)[0],
                "secret_storage": _secret_status(store, name)[1],
            }
            for name in SEMANTIC_ROUTING_PROVIDERS
        }
        has_api_key, secret_storage = _secret_status(store, provider)
        model = str(values.get("model") or SEMANTIC_ROUTING_PROVIDERS[provider]["model"])
        jev_context_window = 32_768 if "jev" in model.casefold() else None
        configured_routing_mode = str(
            os.environ.get("STORYIDE_AGENT_TOOL_ROUTING_MODE") or "shadow"
        ).strip().lower()
        routing_mode_explicit = "STORYIDE_AGENT_TOOL_ROUTING_MODE" in os.environ
        strategy = str(values.get("strategy") or "rules_first")
        if routing_mode_explicit:
            effective_routing_mode = configured_routing_mode
            routing_override_reason = "environment"
        elif strategy == "off":
            effective_routing_mode = "off"
            routing_override_reason = "semantic_strategy"
        elif configured_routing_mode == "shadow":
            effective_routing_mode = "routed"
            routing_override_reason = "semantic_strategy"
        else:
            effective_routing_mode = configured_routing_mode
            routing_override_reason = "default"
        routing_status = (
            "routing_off" if strategy == "off"
            else "rules_only" if strategy == "rules_only"
            else "configured_unverified" if has_api_key
            else "missing_api_key"
        )
        return {
            "scope": "global",
            "strategy": strategy,
            "provider": provider,
            "provider_label": SEMANTIC_ROUTING_PROVIDERS[provider]["label"],
            "base_url": SEMANTIC_ROUTING_PROVIDERS[provider]["base_url"],
            "model": model,
            "context_window_tokens": jev_context_window,
            "context_window_source": "user-reported" if jev_context_window else "unknown",
            "timeout_seconds": float(values.get("timeout_seconds") or SEMANTIC_ROUTING_DEFAULT_TIMEOUT),
            "has_api_key": has_api_key,
            "secret_storage": secret_storage,
            "provider_credentials": credentials,
            "status": "configured_unverified" if has_api_key else "missing_api_key",
            "routing_status": routing_status,
            "configured_tool_routing_mode": configured_routing_mode,
            "tool_routing_mode_explicit": routing_mode_explicit,
            "tool_routing_mode": effective_routing_mode,
            "tool_routing_mode_override_reason": routing_override_reason,
        }


def update_semantic_routing_settings(
    store: StoryStateStore,
    *,
    strategy: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    timeout_seconds: float | None = None,
    api_key: str | None = None,
    clear_api_key: bool = False,
) -> dict[str, Any]:
    """Persist settings while keeping the TypeSafe key in the shared secret store.

    CommandCode always resolves its key from the existing model-connection
    credential. This endpoint intentionally cannot overwrite or delete it.
    """

    with _SETTINGS_LOCK:
        values = _values(store)
        next_provider = normalize_provider_name(provider if provider is not None else values.get("provider") or "typesafe")
        if next_provider not in SEMANTIC_ROUTING_PROVIDERS:
            raise ValueError("semantic routing provider must be typesafe or command-code")
        provider_changed = next_provider != normalize_provider_name(values.get("provider") or "typesafe")

        next_strategy = str(strategy if strategy is not None else values.get("strategy") or "rules_first").strip().lower()
        if next_strategy not in {"off", "rules_only", "rules_first", "decision_first"}:
            raise ValueError("semantic routing strategy must be off, rules_only, rules_first, or decision_first")

        default_model = SEMANTIC_ROUTING_PROVIDERS[next_provider]["model"]
        next_model = str(model if model is not None else (default_model if provider_changed else values.get("model") or default_model)).strip()
        if not next_model or len(next_model) > 256:
            raise ValueError("semantic routing model must contain 1 to 256 characters")

        try:
            next_timeout = float(timeout_seconds if timeout_seconds is not None else values.get("timeout_seconds", SEMANTIC_ROUTING_DEFAULT_TIMEOUT))
        except (TypeError, ValueError) as exc:
            raise ValueError("timeout_seconds must be a number") from exc
        if not math.isfinite(next_timeout) or not 1 <= next_timeout <= SEMANTIC_ROUTING_MAX_TIMEOUT:
            raise ValueError(f"timeout_seconds must be between 1 and {SEMANTIC_ROUTING_MAX_TIMEOUT:g}")

        supplied_key = str(api_key or "").strip()
        if (supplied_key or clear_api_key) and next_provider != "typesafe":
            raise ValueError("CommandCode API Key is shared with 模型与连接; change it there instead")
        if supplied_key and clear_api_key:
            raise ValueError("api_key cannot be set and cleared together")

        with store.transaction() as connection:
            connection.execute(
                """
                INSERT INTO story_semantic_routing_settings
                    (scope_id, strategy, provider, model, timeout_seconds, updated_at)
                VALUES (?, ?, ?, ?, ?, datetime('now'))
                ON CONFLICT(scope_id) DO UPDATE SET
                    strategy = excluded.strategy,
                    provider = excluded.provider,
                    model = excluded.model,
                    timeout_seconds = excluded.timeout_seconds,
                    updated_at = excluded.updated_at
                """,
                ("__global__", next_strategy, next_provider, next_model, next_timeout),
            )

        if clear_api_key:
            clear_provider_api_key("typesafe")
        elif supplied_key:
            set_provider_api_key("typesafe", supplied_key)

        return get_semantic_routing_settings(store)
