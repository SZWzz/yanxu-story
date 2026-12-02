"""Account-scoped settings: what follows the author, and what never leaves the machine.

Hard constraint from the plan (author decision): **API keys never go to the NAS**. This
module therefore owns only a *non-secret* document — provider/model choice, timeouts,
context window, routing strategy — validated against an explicit allow-list so a key can
never ride along by accident.

Behaviour kept here:

* local-first: a save is written locally and returned before any network call;
* an unsynced change is an explicit state (``pending``), never "saved" pretending;
* a revision clash is a ``conflict`` that a human resolves as a whole (no per-key merge),
  and the side that loses is written next to the file instead of being discarded;
* an account service that has no settings endpoint (404) degrades to ``unsupported``:
  local-only, no retry, no error;
* loopback base URLs are machine-bound and are never trusted from the account copy.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

from .remote.identity import IdentityError
from .remote.token_store import identity_store_path

#: The complete set of keys the engine will ever sync. Everything else is refused.
ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "model.provider",
        "model.base_url",
        "model.model",
        "model.timeout_seconds",
        "model.context_window",
        "model.max_output_tokens",
        "model.reasoning_effort",
        "web_search.provider",
        "routing.strategy",
        "agentic_rag.provider",
        "agentic_rag.model",
    }
)

_STRING_KEYS = frozenset(
    {
        "model.provider",
        "model.base_url",
        "model.model",
        "model.reasoning_effort",
        "web_search.provider",
        "routing.strategy",
        "agentic_rag.provider",
        "agentic_rag.model",
    }
)
_INT_KEYS = frozenset({"model.timeout_seconds", "model.context_window", "model.max_output_tokens"})

#: Refuse anything that smells like a credential even if it were allow-listed by mistake.
_FORBIDDEN_HINTS = ("key", "token", "secret", "password", "cookie", "credential")

#: Never taken from the account copy: these point at *this* machine.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0"})

FILE_VERSION = 1

STATE_SYNCED = "synced"
STATE_PENDING = "pending"
STATE_CONFLICT = "conflict"
STATE_LOCAL_ONLY = "local_only"
STATE_UNSUPPORTED = "unsupported"
STATE_SIGNED_OUT = "signed_out"


class AccountSettingsError(ValueError):
    """A rejected settings document (unknown key or bad value)."""


# ── serialization (the invariant lives here) ─────────────────────────────


def sanitize(values: Mapping[str, Any]) -> dict[str, Any]:
    """Return only allow-listed, non-secret keys, with their types fixed."""

    cleaned: dict[str, Any] = {}
    for raw_key, raw_value in dict(values or {}).items():
        key = str(raw_key or "").strip()
        if key not in ALLOWED_KEYS:
            raise AccountSettingsError(f"not an account setting: {key or '<empty>'}")
        if any(hint in key.lower() for hint in _FORBIDDEN_HINTS):
            raise AccountSettingsError(f"refusing a credential-shaped setting: {key}")
        if key in _INT_KEYS:
            number = _as_int(raw_value, key)
            if number is not None:
                cleaned[key] = number
        else:
            text = _as_text(raw_value, key)
            if text is not None:
                cleaned[key] = text
    _assert_no_secret_material(cleaned)
    return cleaned


def _as_text(value: Any, key: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise AccountSettingsError(f"{key} must be a string")
    text = value.strip()
    if len(text) > 400:
        raise AccountSettingsError(f"{key} is too long")
    return text


def _as_int(value: Any, key: str) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise AccountSettingsError(f"{key} must be a number")
    try:
        number = int(float(value))
    except (TypeError, ValueError) as exc:
        raise AccountSettingsError(f"{key} must be a number") from exc
    if number < 0:
        raise AccountSettingsError(f"{key} must not be negative")
    return number


def _assert_no_secret_material(document: Mapping[str, Any]) -> None:
    for key, value in document.items():
        if isinstance(value, str) and _looks_like_secret(value):
            raise AccountSettingsError(f"{key} looks like a credential")


def _looks_like_secret(value: str) -> bool:
    text = value.strip()
    if text.startswith(("sk-", "yxat_", "yxrt_", "yxinv_")):
        return True
    if len(text) >= 40 and " " not in text and "://" not in text:
        # Long opaque blobs are how keys look; a URL or a sentence is not.
        has_digit = any(char.isdigit() for char in text)
        has_alpha = any(char.isalpha() for char in text)
        return has_digit and has_alpha
    return False


# ── machine-bound values ─────────────────────────────────────────────────


def is_machine_bound_base_url(value: str) -> bool:
    try:
        parsed = urlparse(str(value or "").strip())
    except ValueError:
        return False
    return (parsed.hostname or "").lower() in LOOPBACK_HOSTS


def for_sync(values: Mapping[str, Any]) -> dict[str, Any]:
    """The document that may be sent to the account service (never a key, no loopback)."""

    cleaned = sanitize(values)
    if is_machine_bound_base_url(str(cleaned.get("model.base_url", ""))):
        # Another machine has a different local runtime; syncing this URL would point it
        # at an empty port and look "configured". The machine keeps it instead.
        cleaned["model.base_url"] = ""
    return cleaned


def merge_account_over_machine(incoming: Mapping[str, Any], current: Mapping[str, Any]) -> dict[str, Any]:
    """Apply an account document, keeping machine-bound values from the local side."""

    merged = dict(current or {})
    for key, value in sanitize(incoming).items():
        if key == "model.base_url" and not value and is_machine_bound_base_url(
            str(merged.get("model.base_url", ""))
        ):
            continue
        merged[key] = value
    return merged


# ── local storage ────────────────────────────────────────────────────────


def settings_dir(account: str) -> Path:
    return identity_store_path().parent / "accounts" / str(account)


def settings_path(account: str) -> Path:
    return settings_dir(account) / "settings.json"


def pending_path(account: str) -> Path:
    return settings_dir(account) / "settings.pending.json"


def conflict_path(account: str, stamp: str | None = None) -> Path:
    suffix = stamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return settings_dir(account) / f"settings.conflict-{suffix}.json"


def read_local(account: str) -> dict[str, Any]:
    payload = _read_json(settings_path(account))
    if not isinstance(payload, dict) or payload.get("version") != FILE_VERSION:
        return {"version": FILE_VERSION, "revision": 0, "settings": {}, "updated_at": 0}
    settings = payload.get("settings")
    return {
        "version": FILE_VERSION,
        "revision": int(payload.get("revision") or 0),
        "settings": dict(settings) if isinstance(settings, dict) else {},
        "updated_at": int(payload.get("updated_at") or 0),
    }


def write_local(account: str, *, revision: int, settings: Mapping[str, Any]) -> dict[str, Any]:
    payload = {
        "version": FILE_VERSION,
        "revision": int(revision),
        "settings": sanitize(settings),
        "updated_at": int(_now()),
    }
    _write_json(settings_path(account), payload)
    return payload


def read_pending(account: str) -> dict[str, Any] | None:
    payload = _read_json(pending_path(account))
    if not isinstance(payload, dict) or payload.get("version") != FILE_VERSION:
        return None
    settings = payload.get("settings")
    if not isinstance(settings, dict):
        return None
    return {
        "version": FILE_VERSION,
        "base_revision": int(payload.get("base_revision") or 0),
        "settings": dict(settings),
    }


def write_pending(account: str, *, base_revision: int, settings: Mapping[str, Any]) -> None:
    _write_json(
        pending_path(account),
        {
            "version": FILE_VERSION,
            "base_revision": int(base_revision),
            "settings": sanitize(settings),
            "updated_at": int(_now()),
        },
    )


def clear_pending(account: str) -> None:
    try:
        pending_path(account).unlink()
    except FileNotFoundError:
        return


def save_conflict(account: str, side: str, document: Mapping[str, Any]) -> Path:
    path = conflict_path(account)
    _write_json(path, {"side": side, "saved_at": int(_now()), "settings": sanitize(document)})
    return path


# ── account id ───────────────────────────────────────────────────────────


def current_account(runtime: Any) -> str:
    account = str(getattr(runtime, "identity_account_id", "") or "").strip()
    if account:
        return account
    from .remote.identity_service import current_tokens

    tokens = current_tokens(runtime)
    return str(tokens.user_id or "").strip() if tokens is not None else ""


# ── helpers ──────────────────────────────────────────────────────────────


def _now() -> int:
    return int(datetime.now(timezone.utc).timestamp())


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    from .provider_credentials import atomic_write_private_file

    atomic_write_private_file(
        path,
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        mode=0o600,
    )


def status_for(runtime: Any) -> dict[str, Any]:
    """A browser-safe snapshot: never a token, never a raw account-service body."""

    account = current_account(runtime)
    if not account:
        return {"state": STATE_SIGNED_OUT, "account": "", "revision": 0, "settings": {}, "pending": False}
    local = read_local(account)
    pending = read_pending(account)
    state = str(getattr(runtime, "account_settings_state", "") or STATE_LOCAL_ONLY)
    return {
        "state": state,
        "account": account,
        "revision": int(local["revision"]),
        "settings": dict(local["settings"]),
        "pending": pending is not None,
        "detail": str(getattr(runtime, "account_settings_detail", "") or ""),
    }


def account_defaults_for(runtime: Any) -> dict[str, Any]:
    """Model defaults for a vault that has never configured one."""

    account = current_account(runtime)
    if not account:
        return {}
    settings = read_local(account)["settings"]
    return {
        "provider": settings.get("model.provider", ""),
        "base_url": settings.get("model.base_url", ""),
        "model": settings.get("model.model", ""),
        "timeout_seconds": settings.get("model.timeout_seconds"),
        "context_window": settings.get("model.context_window"),
        "max_output_tokens": settings.get("model.max_output_tokens"),
        "reasoning_effort": settings.get("model.reasoning_effort", ""),
    }


def environment_defaults() -> dict[str, Any]:
    """Kept for symmetry with the env fallbacks in ``model_settings``."""

    return {
        "provider": os.getenv("STORYIDE_PROVIDER", "offline").strip() or "offline",
        "base_url": os.getenv("STORYIDE_BASE_URL", "").strip(),
        "model": os.getenv("STORYIDE_MODEL", "").strip(),
    }


__all__ = [
    "ALLOWED_KEYS",
    "AccountSettingsError",
    "STATE_CONFLICT",
    "STATE_LOCAL_ONLY",
    "STATE_PENDING",
    "STATE_SIGNED_OUT",
    "STATE_SYNCED",
    "STATE_UNSUPPORTED",
    "account_defaults_for",
    "clear_pending",
    "current_account",
    "for_sync",
    "is_machine_bound_base_url",
    "merge_account_over_machine",
    "read_local",
    "read_pending",
    "save_conflict",
    "sanitize",
    "status_for",
    "write_local",
    "write_pending",
]
