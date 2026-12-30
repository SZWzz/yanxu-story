"""Global provider credential storage for the StoryIDE Agent.

The credential registry is deliberately outside project state.  Provider
entries are grouped in one JSON file, while each API key is encrypted at rest
with a local Fernet key.  Deployments may provide ``STORYIDE_PROVIDER_CONFIG_KEY``
instead of using the adjacent local key file.
"""

from __future__ import annotations

from contextlib import contextmanager
import errno
import json
import hashlib
import hmac
import os
from pathlib import Path
import sys
import tempfile
import time
from threading import RLock, local
from typing import Any, Iterator, Mapping

from cryptography.fernet import Fernet, InvalidToken

from .provider_protocols import normalize_endpoint_kind


_FILE_VERSION = 1
_CONFIG_FILE_ENV = "STORYIDE_PROVIDER_CONFIG_FILE"
_MASTER_KEY_ENV = "STORYIDE_PROVIDER_CONFIG_KEY"
_STORE_LOCK = RLock()
_EXCLUSIVE_LOCK_STATE = local()
_REASONING_EFFORT_VALUES = (
    "none",
    "enabled",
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
    "endpoint_kind",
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


def account_secrets_namespace() -> str:
    """The account whose local secret namespaces this process is using.

    Secrets never leave the machine (author decision, plan §6): the account id only picks
    a directory. When nobody is signed in the namespace is empty and the legacy,
    machine-wide files stay the read/write target — that is the local-password mode.
    """

    try:
        from .bootstrap.runtime import current_runtime

        runtime = current_runtime()
    except Exception:  # noqa: BLE001 - CLI/scripts may run without an app runtime
        return ""
    account = str(getattr(runtime, "identity_account_id", "") or "").strip()
    if account:
        return account
    try:
        from .remote.identity_service import current_tokens

        tokens = current_tokens(runtime)
    except Exception:  # noqa: BLE001 - identity may be unconfigured
        return ""
    if tokens is None:
        return ""
    runtime.identity_account_id = tokens.user_id
    return str(tokens.user_id or "")


def base_credentials_path() -> Path:
    """The machine-wide registry location, before any per-account namespace."""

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


def provider_credentials_path() -> Path:
    """Return the provider registry path for the signed-in account.

    Tests and managed deployments can provide an explicit base path
    (``STORYIDE_PROVIDER_CONFIG_FILE``).  The default remains outside the
    project/vault so provider credentials cannot be copied by project backups;
    the account segment is appended to *either* base so a deployment cannot
    accidentally fall back to one shared file.
    """

    base = base_credentials_path()
    account = account_secrets_namespace()
    if not account:
        return base
    if (
        "/" in account
        or "\\" in account
        or "\x00" in account
        or account in {".", ".."}
        or Path(account).name != account
    ):
        raise ValueError(f"invalid account secrets namespace: {account!r}")
    return base.parent / "accounts" / account / base.name



def _master_key_path(path: Path) -> Path:
    return path.with_name(f"{path.stem}.key")


#: 加密文件存储的通用 primitive。MCP 秘密命名空间（`backend/mcp_secrets.py`）复用同一套
#: 加密、原子替换与跨进程文件锁，而不是再造一份；这里只是把模块私有的实现显式导出，
#: 语义与 provider 注册表当前用的完全一致（没有第二条代码路径）。
def atomic_write_private_file(path: Path, content: str | bytes, *, mode: int = 0o600) -> None:
    """Atomically replace ``path`` with ``content`` under owner-only permissions."""

    _atomic_write(path, content, mode=mode)


def encrypted_store_lock(path: Path) -> Iterator[None]:
    """Serialize updates of one encrypted store across threads and processes."""

    return _exclusive_store_lock(path)


def encrypted_file_cipher(
    path: Path, *, create: bool, key_env: str = _MASTER_KEY_ENV
) -> Fernet:
    """The Fernet used for one encrypted store (same key-file rule as providers)."""

    return _fernet_for(path, create=create, key_env=key_env)


def _read_paths() -> list[Path]:
    """Files to read, lowest priority first: legacy machine-wide, then the account."""

    account_path = provider_credentials_path()
    base = base_credentials_path()
    paths: list[Path] = []
    if base != account_path and base.exists():
        paths.append(base)
    paths.append(account_path)
    return paths


def legacy_registry_exists() -> bool:
    return base_credentials_path().exists()


def claim_legacy_credentials(account: str) -> dict[str, int]:
    """Copy the machine-wide registry into one account's namespace.

    The legacy file is left untouched: other vaults on this machine may still rely on it,
    and a claim is about *this* account taking ownership of the entries, not deleting the
    shared file. Reads are a merge, so the account copy wins from now on.
    """

    account = str(account or "").strip()
    if not account:
        raise ProviderCredentialError("claiming legacy credentials needs an account id")
    base = base_credentials_path()
    if not base.exists():
        return {"providers": 0}
    target = base.parent / "accounts" / account / base.name
    with _STORE_LOCK, _exclusive_store_lock(target):
        payload = _read_raw(base)
        credentials = _decrypt_entries(base, payload)
        profiles = _provider_profiles_from_payload(payload)
        secret_versions = _secret_versions_from_payload(payload)
        disabled = {
            normalize_provider_name(item)
            for item in payload.get("disabled", [])
            if normalize_provider_name(item)
        }
        if target.exists():
            existing = _read_raw(target)
            kept = _decrypt_entries(target, existing)
            credentials = {**credentials, **{k: v for k, v in kept.items() if v}}
            profiles = {**profiles, **_provider_profiles_from_payload(existing)}
        _write_provider_credentials_with_disabled(
            target,
            credentials,
            profiles=profiles,
            secret_versions=secret_versions,
            disabled=disabled,
        )
    return {"providers": len(credentials)}


def secret_file_paths() -> list[Path]:
    """Every file this process treats as provider secret material.

    The registry and the Fernet key next to it are both needed to read a key, so a
    backup that carries one carries the other.  The OpenCode credential is only listed
    when it was configured explicitly: its implicit default lives outside the vault.
    """

    registry = provider_credentials_path()
    paths = [registry, _master_key_path(registry)]
    base = base_credentials_path()
    paths.extend([base, _master_key_path(base)])
    accounts_root = base.parent / "accounts"
    if accounts_root.is_dir():
        for candidate in sorted(accounts_root.glob(f"*/{base.name}")):
            paths.extend([candidate, _master_key_path(candidate)])
    opencode = os.getenv("OPENCODE_AUTH_FILE", "").strip()
    if opencode:
        paths.append(Path(opencode).expanduser())
    # MCP 秘密是第二个加密命名空间（`mcp_secrets.py` 用同一套 primitive）。它在导入本模块时
    # 反过来 import 这里的 primitive，所以这里只能在**调用时**取，不能放到模块导入期。
    from .mcp_secrets import mcp_secret_file_paths

    paths.extend(mcp_secret_file_paths())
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
    fd_owned = True
    try:
        os.chmod(temporary_path, mode)
        if isinstance(content, bytes):
            fd_owned = False
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        else:
            fd_owned = False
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
        if fd_owned:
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

    lock_key = str(path.resolve())
    held_locks = getattr(_EXCLUSIVE_LOCK_STATE, "paths", None)
    if held_locks is None:
        held_locks = {}
        _EXCLUSIVE_LOCK_STATE.paths = held_locks
    if lock_key in held_locks:
        held_locks[lock_key] += 1
        try:
            yield
        finally:
            held_locks[lock_key] -= 1
        return

    lock_path = path.with_name(f".{path.name}.lock")
    _ensure_private_directory(path.parent)
    with lock_path.open("a+b") as lock_file:
        try:
            os.chmod(lock_path, 0o600)
        except OSError:
            pass
        backend: tuple[str, Any] | None = None
        if os.name == "nt":
            import msvcrt

            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write(b"\0")
                lock_file.flush()
            lock_file.seek(0)
            while True:
                try:
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError as exc:
                    # LK_LOCK retries for only ten seconds before raising
                    # EDEADLK. Provider dispatch can hold this lease longer,
                    # so keep waiting as POSIX flock does for the same lock.
                    if exc.errno != errno.EDEADLK:
                        raise
                    time.sleep(0.1)
            backend = ("msvcrt", msvcrt)
        else:
            try:
                import fcntl

                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                backend = ("fcntl", fcntl)
            except ImportError:
                # Atomic replacement still protects readers on platforms with
                # no advisory locking primitive; the process lock protects writes.
                backend = None
        held_locks[lock_key] = 1
        try:
            yield
        finally:
            held_locks.pop(lock_key, None)
            if backend is not None:
                try:
                    if backend[0] == "msvcrt":
                        lock_file.seek(0)
                        backend[1].locking(lock_file.fileno(), backend[1].LK_UNLCK, 1)
                    else:
                        backend[1].flock(lock_file.fileno(), backend[1].LOCK_UN)
                except OSError:
                    pass


def _fernet_for(path: Path, *, create: bool, key_env: str = _MASTER_KEY_ENV) -> Fernet:
    configured = os.getenv(key_env, "").strip()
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
        return {"version": _FILE_VERSION, "providers": {}, "disabled": [], "secret_versions": {}}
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
    secret_versions = payload.get("secret_versions", {})
    if not isinstance(secret_versions, dict) or any(
        not isinstance(provider, str)
        or not isinstance(version, int)
        or isinstance(version, bool)
        or version < 0
        for provider, version in secret_versions.items()
    ):
        raise ProviderCredentialError("provider credential file has invalid credential versions")
    return payload


def _secret_versions_from_payload(payload: Mapping[str, Any]) -> dict[str, int]:
    raw = payload.get("secret_versions", {})
    if not isinstance(raw, Mapping):
        raise ProviderCredentialError("provider credential file has invalid credential versions")
    versions: dict[str, int] = {}
    for provider, version in raw.items():
        name = normalize_provider_name(provider)
        if name and isinstance(version, int) and not isinstance(version, bool) and version >= 0:
            versions[name] = max(versions.get(name, 0), version)
    return versions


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
            "endpoint_kind": normalize_endpoint_kind(raw_profile.get("endpoint_kind"), fallback=""),
            "timeout_seconds": float(raw_profile.get("timeout_seconds") or 120),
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
        timeout_seconds = float(profile.get("timeout_seconds") or 120)
    except (TypeError, ValueError) as exc:
        raise ValueError("timeout_seconds must be a number") from exc
    if not 1 <= timeout_seconds <= 300:
        raise ValueError("timeout_seconds must be between 1 and 300")
    return {
        "base_url": str(profile.get("base_url") or "").strip().rstrip("/"),
        "model": str(profile.get("model") or "").strip(),
        "endpoint_kind": normalize_endpoint_kind(profile.get("endpoint_kind"), fallback=""),
        "timeout_seconds": timeout_seconds,
        "context_window": _positive_profile_int(profile.get("context_window")),
        "max_output_tokens": _positive_profile_int(profile.get("max_output_tokens")),
        "context_window_source": str(profile.get("context_window_source") or "").strip(),
        "reasoning_effort": _normalize_reasoning_effort(profile.get("reasoning_effort")),
    }


def read_provider_credentials() -> dict[str, str]:
    """Read all provider credentials without exposing them to public APIs.

    The account namespace wins over the machine-wide legacy file, so an upgraded
    deployment keeps its existing keys readable while new writes never touch the shared
    file again.
    """

    merged: dict[str, str] = {}
    with _STORE_LOCK:
        for path in _read_paths():
            merged.update(_decrypt_entries(path, _read_raw(path)))
    return merged


def read_provider_profiles() -> dict[str, dict[str, Any]]:
    """Read non-secret provider profiles from the same registry as API keys."""

    merged: dict[str, dict[str, Any]] = {}
    with _STORE_LOCK:
        for path in _read_paths():
            merged.update(_provider_profiles_from_payload(_read_raw(path)))
    return merged


def get_provider_api_key(provider: str) -> str:
    name = normalize_provider_name(provider)
    if not name:
        return ""
    return read_provider_credentials().get(name, "")


def get_provider_secret_version(provider: str) -> int:
    """Return the durable, non-secret rotation counter for one provider."""

    name = normalize_provider_name(provider)
    if not name:
        return 0
    with _STORE_LOCK:
        versions = [
            _secret_versions_from_payload(_read_raw(path)).get(name, 0)
            for path in _read_paths()
        ]
    return max(versions) if versions else 0


def provider_credential_fingerprint(provider: str, source: str, credential: str) -> str:
    """Build a stable keyed tag for a credential without persisting its value."""

    name = normalize_provider_name(provider)
    value = str(credential or "")
    source_name = str(source or "").strip()
    if not name or not source_name or not value:
        return ""
    path = provider_credentials_path()
    with _STORE_LOCK:
        fernet = _fernet_for(path, create=True)
        configured_key = os.getenv(_MASTER_KEY_ENV, "").strip()
        signing_key = configured_key.encode("ascii") if configured_key else _master_key_path(path).read_bytes().strip()
        message = "\0".join(
            ("storyide-provider-credential-v1", name, source_name, value)
        ).encode("utf-8")
        return hmac.new(signing_key, message, hashlib.sha256).hexdigest()


@contextmanager
def provider_credentials_guard() -> Iterator[None]:
    """Keep a credential snapshot stable while an adapter is constructed."""

    # Both locks are reentrant within a process. The file lock also fences a
    # credential mutation in another StoryIDE process through adapter dispatch.
    path = provider_credentials_path()
    with _STORE_LOCK, _exclusive_store_lock(path):
        yield


def get_provider_profile(provider: str) -> dict[str, Any]:
    name = normalize_provider_name(provider)
    if not name:
        return {}
    return read_provider_profiles().get(name, {})


def is_provider_disabled(provider: str) -> bool:
    name = normalize_provider_name(provider)
    if not name:
        return False
    with _STORE_LOCK:
        for path in _read_paths():
            disabled = _read_raw(path).get("disabled", [])
            if isinstance(disabled, list) and any(
                normalize_provider_name(item) == name for item in disabled
            ):
                return True
    return False


def _write_provider_credentials_with_disabled(
    path: Path,
    credentials: Mapping[str, str],
    *,
    profiles: Mapping[str, Mapping[str, Any]] | None = None,
    secret_versions: Mapping[str, int] | None = None,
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
    normalized_secret_versions = _secret_versions_from_payload(
        {"secret_versions": dict(secret_versions or {})}
    )
    payload = {
        "version": _FILE_VERSION,
        "providers": encrypted,
        "disabled": sorted(normalized_disabled),
        "secret_versions": normalized_secret_versions,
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
        secret_versions = _secret_versions_from_payload(payload)
        disabled = {
            normalize_provider_name(item)
            for item in payload.get("disabled", [])
            if normalize_provider_name(item)
        }
        disabled.discard(name)
        credentials[name] = value
        secret_versions[name] = secret_versions.get(name, 0) + 1
        _write_provider_credentials_with_disabled(
            path,
            credentials,
            profiles=profiles,
            secret_versions=secret_versions,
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
        secret_versions = _secret_versions_from_payload(payload)
        was_configured = name in credentials
        credentials.pop(name, None)
        secret_versions[name] = secret_versions.get(name, 0) + 1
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
            secret_versions=secret_versions,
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
        secret_versions = _secret_versions_from_payload(payload)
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
            secret_versions=secret_versions,
            disabled=disabled,
        )


def set_provider_disabled(provider: str, disabled: bool) -> None:
    """Toggle whether a provider is enabled in the shared pool without removing its key."""

    name = normalize_provider_name(provider)
    if not name:
        raise ValueError("provider is required")
    path = provider_credentials_path()
    with _STORE_LOCK, _exclusive_store_lock(path):
        payload = _read_raw(path)
        credentials = _decrypt_entries(path, payload)
        profiles = _provider_profiles_from_payload(payload)
        secret_versions = _secret_versions_from_payload(payload)
        disabled_set = {
            normalize_provider_name(item)
            for item in payload.get("disabled", [])
            if normalize_provider_name(item)
        }
        if disabled:
            disabled_set.add(name)
        else:
            disabled_set.discard(name)
        _write_provider_credentials_with_disabled(
            path,
            credentials,
            profiles=profiles,
            secret_versions=secret_versions,
            disabled=disabled_set,
        )
        if not disabled:
            # A legacy machine-wide disabled entry otherwise keeps shadowing
            # the account file forever. Re-enabling is an explicit user
            # decision, so clear it from the lower-priority legacy layer too.
            legacy = base_credentials_path()
            if legacy != path and legacy.is_file():
                with _exclusive_store_lock(legacy):
                    legacy_payload = _read_raw(legacy)
                    legacy_disabled = {
                        normalize_provider_name(item)
                        for item in legacy_payload.get("disabled", [])
                        if normalize_provider_name(item)
                    }
                    if name in legacy_disabled:
                        legacy_disabled.discard(name)
                        _write_provider_credentials_with_disabled(
                            legacy,
                            _decrypt_entries(legacy, legacy_payload),
                            profiles=_provider_profiles_from_payload(legacy_payload),
                            secret_versions=_secret_versions_from_payload(legacy_payload),
                            disabled=legacy_disabled,
                        )
