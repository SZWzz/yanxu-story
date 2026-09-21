"""Global provider credential storage for the StoryIDE Agent.

The credential registry is deliberately outside project state.  Provider
entries are grouped in one JSON file, while each API key is encrypted at rest
with a local Fernet key.  Deployments may provide ``STORYIDE_PROVIDER_CONFIG_KEY``
instead of using the adjacent local key file.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import tempfile
from threading import RLock
from typing import Any, Iterator, Mapping

from cryptography.fernet import Fernet, InvalidToken


_FILE_VERSION = 1
_CONFIG_FILE_ENV = "STORYIDE_PROVIDER_CONFIG_FILE"
_MASTER_KEY_ENV = "STORYIDE_PROVIDER_CONFIG_KEY"
_STORE_LOCK = RLock()
_REASONING_EFFORT_VALUES = (
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
    "ultra",
)
_PROFILE_FIELDS = (
    "base_url",
    "model",
    "timeout_seconds",
    "context_window",
    "max_output_tokens",
    "context_window_source",
    "reasoning_effort",
)
_PROVIDER_ALIASES = {
    "commandcode": "command-code",
    "command_code": "command-code",
    "command code": "command-code",
}


class ProviderCredentialError(RuntimeError):
    """A safe error raised when the provider credential store is unusable."""


def normalize_provider_name(provider: Any) -> str:
    """Return the persisted provider id for UI/API spelling variants."""

    normalized = str(provider or "").strip().lower()
    return _PROVIDER_ALIASES.get(normalized, normalized)


def provider_credentials_path() -> Path:
    """Return the global provider registry path.

    Tests and managed deployments can provide an explicit path.  The default
    remains outside the project/vault so provider credentials cannot be copied
    by project backups.
    """

    explicit = os.getenv(_CONFIG_FILE_ENV, "").strip()
    if explicit:
        return Path(explicit).expanduser()

    xdg_config_home = os.getenv("XDG_CONFIG_HOME", "").strip()
    if xdg_config_home:
        return Path(xdg_config_home).expanduser() / "storyide" / "agent" / "providers.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "StoryIDE" / "agent" / "providers.json"
    if os.name == "nt":
        appdata = os.getenv("APPDATA", "").strip()
        root = Path(appdata).expanduser() if appdata else Path.home() / "AppData" / "Roaming"
        return root / "StoryIDE" / "agent" / "providers.json"
    return Path.home() / ".config" / "storyide" / "agent" / "providers.json"


def _master_key_path(path: Path) -> Path:
    return path.with_name(f"{path.stem}.key")


def secret_file_paths() -> list[Path]:
    """Every file this process treats as provider secret material.

    The registry and the Fernet key next to it are both needed to read a key, so a
    backup that carries one carries the other.  The OpenCode credential is only listed
    when it was configured explicitly: its implicit default lives outside the vault.
    """

    registry = provider_credentials_path()
    paths = [registry, _master_key_path(registry)]
    opencode = os.getenv("OPENCODE_AUTH_FILE", "").strip()
    if opencode:
        paths.append(Path(opencode).expanduser())
    return paths


def _ensure_private_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _atomic_write(path: Path, content: str | bytes, *, mode: int = 0o600) -> None:
    _ensure_private_directory(path.parent)
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    temporary_path = Path(temporary_name)
    try:
        os.chmod(temporary_path, mode)
        if isinstance(content, bytes):
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        os.replace(temporary_path, path)
        try:
            os.chmod(path, mode)
        except OSError:
            pass
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            temporary_path.unlink()
        except OSError:
            pass
        raise


@contextmanager
def _exclusive_store_lock(path: Path) -> Iterator[None]:
    """Serialize file updates within and across local service processes."""

    lock_path = path.with_name(f".{path.name}.lock")
    _ensure_private_directory(path.parent)
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        try:
            os.chmod(lock_path, 0o600)
        except OSError:
            pass
        try:
            import fcntl

            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        except (ImportError, OSError):
            # Atomic replacement still protects readers on platforms without
            # POSIX advisory locks; the process lock protects this process.
            pass
        try:
            yield
        finally:
            try:
                import fcntl

                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            except (ImportError, OSError):
                pass


def _fernet_for(path: Path, *, create: bool) -> Fernet:
    configured = os.getenv(_MASTER_KEY_ENV, "").strip()
    if configured:
        try:
            return Fernet(configured.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise ProviderCredentialError("provider credential encryption key is invalid") from exc

    key_path = _master_key_path(path)
    if key_path.exists():
        try:
            key = key_path.read_bytes().strip()
            fernet = Fernet(key)
            try:
                os.chmod(key_path, 0o600)
            except OSError:
                pass
            return fernet
        except (OSError, ValueError) as exc:
            raise ProviderCredentialError("provider credential encryption key is unreadable") from exc

    if not create:
        raise ProviderCredentialError("provider credential encryption key is missing")

    key = Fernet.generate_key()
    _atomic_write(key_path, key + b"\n")
    return Fernet(key)


def _read_raw(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"version": _FILE_VERSION, "providers": {}, "disabled": []}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProviderCredentialError("provider credential file is unreadable") from exc
    if not isinstance(payload, dict) or payload.get("version") != _FILE_VERSION:
        raise ProviderCredentialError("provider credential file has an unsupported format")
    providers = payload.get("providers")
    if not isinstance(providers, dict):
        raise ProviderCredentialError("provider credential file has invalid providers")
    disabled = payload.get("disabled", [])
    if not isinstance(disabled, list) or any(not isinstance(item, str) for item in disabled):
        raise ProviderCredentialError("provider credential file has invalid disabled providers")
    return payload


def _decrypt_entries(path: Path, payload: Mapping[str, Any]) -> dict[str, str]:
    providers = payload.get("providers")
    if not isinstance(providers, Mapping):
        raise ProviderCredentialError("provider credential file has invalid providers")
    entries = [
        entry
        for entry in providers.values()
        if isinstance(entry, Mapping) and str(entry.get("api_key") or "").strip()
    ]
    if not entries:
        return {}
    fernet = _fernet_for(path, create=False)
    result: dict[str, str] = {}
    for provider, entry in providers.items():
        provider_name = normalize_provider_name(provider)
        if not provider_name or not isinstance(entry, Mapping):
            continue
        token = str(entry.get("api_key") or "").strip()
        if not token:
            continue
        try:
            value = fernet.decrypt(token.encode("ascii")).decode("utf-8").strip()
        except (UnicodeEncodeError, UnicodeDecodeError, InvalidToken) as exc:
            raise ProviderCredentialError("provider credential file cannot be decrypted") from exc
        if value:
            result[provider_name] = value
    return result


def _provider_profiles_from_payload(payload: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Return only bounded, non-secret provider configuration profiles."""

    providers = payload.get("providers")
    if not isinstance(providers, Mapping):
        raise ProviderCredentialError("provider credential file has invalid providers")
    profiles: dict[str, dict[str, Any]] = {}
    for provider, entry in providers.items():
        name = normalize_provider_name(provider)
        if not name or not isinstance(entry, Mapping):
            continue
        raw_profile = entry.get("config")
        if not isinstance(raw_profile, Mapping):
            continue
        profile: dict[str, Any] = {
            "base_url": str(raw_profile.get("base_url") or "").strip(),
            "model": str(raw_profile.get("model") or "").strip(),
            "timeout_seconds": float(raw_profile.get("timeout_seconds") or 30),
            "context_window": _positive_profile_int(raw_profile.get("context_window")),
            "max_output_tokens": _positive_profile_int(raw_profile.get("max_output_tokens")),
            "context_window_source": str(raw_profile.get("context_window_source") or "").strip(),
            "reasoning_effort": _normalize_reasoning_effort(raw_profile.get("reasoning_effort")),
        }
        profiles[name] = profile
    return profiles


def _positive_profile_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _normalize_reasoning_effort(value: Any) -> str:
    normalized = str(value or "none").strip().lower()
    return normalized if normalized in _REASONING_EFFORT_VALUES else "none"


def _normalize_provider_profile(profile: Mapping[str, Any]) -> dict[str, Any]:
    try:
        timeout_seconds = float(profile.get("timeout_seconds") or 30)
    except (TypeError, ValueError) as exc:
        raise ValueError("timeout_seconds must be a number") from exc
    if not 1 <= timeout_seconds <= 120:
        raise ValueError("timeout_seconds must be between 1 and 120")
    return {
        "base_url": str(profile.get("base_url") or "").strip().rstrip("/"),
        "model": str(profile.get("model") or "").strip(),
        "timeout_seconds": timeout_seconds,
        "context_window": _positive_profile_int(profile.get("context_window")),
        "max_output_tokens": _positive_profile_int(profile.get("max_output_tokens")),
        "context_window_source": str(profile.get("context_window_source") or "").strip(),
        "reasoning_effort": _normalize_reasoning_effort(profile.get("reasoning_effort")),
    }


def read_provider_credentials() -> dict[str, str]:
    """Read all provider credentials without exposing them to public APIs."""

    path = provider_credentials_path()
    with _STORE_LOCK:
        payload = _read_raw(path)
        return _decrypt_entries(path, payload)


def read_provider_profiles() -> dict[str, dict[str, Any]]:
    """Read non-secret provider profiles from the same registry as API keys."""

    path = provider_credentials_path()
    with _STORE_LOCK:
        payload = _read_raw(path)
        return _provider_profiles_from_payload(payload)


def get_provider_api_key(provider: str) -> str:
    name = normalize_provider_name(provider)
    if not name:
        return ""
    return read_provider_credentials().get(name, "")


def get_provider_profile(provider: str) -> dict[str, Any]:
    name = normalize_provider_name(provider)
    if not name:
        return {}
    return read_provider_profiles().get(name, {})


def is_provider_disabled(provider: str) -> bool:
    name = normalize_provider_name(provider)
    if not name:
        return False
    path = provider_credentials_path()
    with _STORE_LOCK:
        payload = _read_raw(path)
        disabled = payload.get("disabled", [])
        return (
            any(normalize_provider_name(item) == name for item in disabled)
            if isinstance(disabled, list)
            else False
        )


def _write_provider_credentials_with_disabled(
    path: Path,
    credentials: Mapping[str, str],
    *,
    profiles: Mapping[str, Mapping[str, Any]] | None = None,
    disabled: set[str] | tuple[str, ...] | list[str],
) -> None:
    profiles = profiles or {}
    fernet = _fernet_for(path, create=True) if credentials else None
    encrypted: dict[str, dict[str, str]] = {}
    normalized_credentials = {
        normalize_provider_name(provider): str(secret or "").strip()
        for provider, secret in credentials.items()
        if normalize_provider_name(provider)
    }
    normalized_profiles = {
        normalize_provider_name(provider): profile
        for provider, profile in profiles.items()
        if normalize_provider_name(provider)
    }
    provider_names = set(normalized_credentials) | set(normalized_profiles)
    for provider_name in sorted(provider_names):
        secret = normalized_credentials.get(provider_name, "")
        if not provider_name:
            continue
        entry: dict[str, Any] = {}
        if secret and fernet is not None:
            entry["api_key"] = fernet.encrypt(secret.encode("utf-8")).decode("ascii")
        profile = normalized_profiles.get(provider_name)
        if isinstance(profile, Mapping):
            entry["config"] = _normalize_provider_profile(profile)
        if entry:
            encrypted[provider_name] = entry
    normalized_disabled = {
        normalize_provider_name(item)
        for item in disabled
        if normalize_provider_name(item)
    }
    payload = {
        "version": _FILE_VERSION,
        "providers": encrypted,
        "disabled": sorted(normalized_disabled),
    }
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    _atomic_write(path, serialized)


def set_provider_api_key(provider: str, api_key: str) -> None:
    name = normalize_provider_name(provider)
    value = str(api_key or "").strip()
    if not name or not value:
        raise ValueError("provider and api_key are required")
    path = provider_credentials_path()
    with _STORE_LOCK, _exclusive_store_lock(path):
        payload = _read_raw(path)
        credentials = _decrypt_entries(path, payload)
        profiles = _provider_profiles_from_payload(payload)
        disabled = {
            normalize_provider_name(item)
            for item in payload.get("disabled", [])
            if normalize_provider_name(item)
        }
        disabled.discard(name)
        credentials[name] = value
        _write_provider_credentials_with_disabled(
            path,
            credentials,
            profiles=profiles,
            disabled=disabled,
        )


def clear_provider_api_key(provider: str) -> bool:
    name = normalize_provider_name(provider)
    if not name:
        return False
    path = provider_credentials_path()
    with _STORE_LOCK, _exclusive_store_lock(path):
        payload = _read_raw(path)
        credentials = _decrypt_entries(path, payload)
        profiles = _provider_profiles_from_payload(payload)
        was_configured = name in credentials
        credentials.pop(name, None)
        disabled = {
            normalize_provider_name(item)
            for item in payload.get("disabled", [])
            if normalize_provider_name(item)
        }
        disabled.add(name)
        _write_provider_credentials_with_disabled(
            path,
            credentials,
            profiles=profiles,
            disabled=disabled,
        )
        return was_configured


def set_provider_profile(provider: str, profile: Mapping[str, Any]) -> None:
    """Persist non-secret connection metadata beside the provider key."""

    name = normalize_provider_name(provider)
    if not name:
        raise ValueError("provider is required")
    normalized = _normalize_provider_profile(profile)
    path = provider_credentials_path()
    with _STORE_LOCK, _exclusive_store_lock(path):
        payload = _read_raw(path)
        credentials = _decrypt_entries(path, payload)
        profiles = _provider_profiles_from_payload(payload)
        profiles[name] = normalized
        disabled = {
            normalize_provider_name(item)
            for item in payload.get("disabled", [])
            if normalize_provider_name(item)
        }
        _write_provider_credentials_with_disabled(
            path,
            credentials,
            profiles=profiles,
            disabled=disabled,
        )
