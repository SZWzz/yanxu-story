"""MCP 秘密命名空间：外部服务的 header 值与秘密 env 值。

为什么单独一个文件：MCP 服务不是 provider 品牌，把远端工具的凭据塞进
`providers.json` 会伪造一个不存在的 provider，也会让轮换 provider key 顺手动到外部工具。
但它**复用** provider 那套加密设施 —— 同一个 Fernet 规则、同一个原子替换、同一把
跨进程文件锁（`provider_credentials` 导出的三个 primitive），所以不是第二份实现。

四条硬规则：

* **只写不回读**：设置 API 只看到名字与 saved/missing；值只在这里解密，交给连接构造器。
* **掩码不是密钥**：`[REDACTED]`/`********` 这类回显占位不能覆盖真值。
* **原子**：一次调用的全部变更在同一个加密文件里一次落地；写失败不改旧文件。
* **revision 单调**：包括删除（留空墓碑）—— 凭据轮换/删除都要让旧绑定失效，
  不能让 rev 回到 0 去和一份旧快照重新对上。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from threading import RLock
from typing import Any, Iterator, Mapping

from cryptography.fernet import InvalidToken

from .provider_credentials import (
    atomic_write_private_file,
    encrypted_file_cipher,
    encrypted_store_lock,
)

_FILE_VERSION = 1
MCP_SECRETS_FILE_ENV = "STORYIDE_MCP_SECRETS_FILE"
MCP_SECRETS_KEY_ENV = "STORYIDE_MCP_CONFIG_KEY"
_STORE_LOCK = RLock()

#: 设置界面回显用的占位；把它当新密钥写回来等于用掩码覆盖真值。
_MASKED_VALUES = ("[REDACTED]", "********", "••••••••")
_MASKED_PREFIXES = ("••••",)


class McpSecretError(RuntimeError):
    """The MCP secret store cannot be used (never silently treated as empty)."""


def _account_namespace() -> str:
    from .provider_credentials import account_secrets_namespace

    return account_secrets_namespace()


def base_mcp_secrets_path() -> Path:
    """The machine-wide MCP secret registry, before any per-account namespace."""

    explicit = os.getenv(MCP_SECRETS_FILE_ENV, "").strip()
    if explicit:
        return Path(explicit).expanduser()
    xdg_config_home = os.getenv("XDG_CONFIG_HOME", "").strip()
    if xdg_config_home:
        return Path(xdg_config_home).expanduser() / "storyide" / "agent" / "mcp-secrets.json"
    if sys.platform == "darwin":
        return (
            Path.home()
            / "Library"
            / "Application Support"
            / "StoryIDE"
            / "agent"
            / "mcp-secrets.json"
        )
    if os.name == "nt":
        appdata = os.getenv("APPDATA", "").strip()
        root = Path(appdata).expanduser() if appdata else Path.home() / "AppData" / "Roaming"
        return root / "StoryIDE" / "agent" / "mcp-secrets.json"
    return Path.home() / ".config" / "storyide" / "agent" / "mcp-secrets.json"


def mcp_secrets_path() -> Path:
    """The MCP secret registry for the signed-in account."""

    base = base_mcp_secrets_path()
    account = _account_namespace()
    if not account:
        return base
    return base.parent / "accounts" / account / base.name


def mcp_secret_file_paths() -> list[Path]:
    """Registry + key, legacy and every account namespace.

    A backup carrying one of these carries the key next to it, so all of them must make
    the vault guard refuse rather than silently archiving secret material.
    """

    paths: list[Path] = []
    seen: set[Path] = set()
    for path in (mcp_secrets_path(), base_mcp_secrets_path()):
        for candidate in (path, path.with_name(f"{path.stem}.key")):
            if candidate not in seen:
                seen.add(candidate)
                paths.append(candidate)
    accounts_root = base_mcp_secrets_path().parent / "accounts"
    if accounts_root.is_dir():
        for candidate in sorted(accounts_root.glob("*/mcp-secrets.json")):
            for item in (candidate, candidate.with_name(f"{candidate.stem}.key")):
                if item not in seen:
                    seen.add(item)
                    paths.append(item)
    return paths


def looks_masked(value: Any) -> bool:
    """True when ``value`` is a UI echo placeholder rather than a new secret."""

    if not isinstance(value, str):
        return False
    stripped = value.strip()
    return stripped in _MASKED_VALUES or stripped.startswith(_MASKED_PREFIXES)


def mcp_secret_revision(server_id: str) -> int:
    state = _read_state()
    entry = state["servers"].get(_server_key(server_id))
    return 0 if entry is None else int(entry.get("revision") or 0)


def mcp_secret_names(server_id: str) -> tuple[str, ...]:
    state = _read_state()
    entry = state["servers"].get(_server_key(server_id))
    if entry is None:
        return ()
    return tuple(sorted(str(name) for name in (entry.get("secrets") or {})))


def read_mcp_secrets(server_id: str) -> dict[str, str]:
    """Decrypt one server's secrets. Only the connection builder may call this."""

    state = _read_state()
    entry = state["servers"].get(_server_key(server_id))
    if entry is None:
        return {}
    secrets = entry.get("secrets") or {}
    if not secrets:
        return {}
    path = mcp_secrets_path()
    try:
        fernet = encrypted_file_cipher(path, create=False, key_env=MCP_SECRETS_KEY_ENV)
    except Exception as exc:  # noqa: BLE001 - unreadable key is an explicit error
        raise McpSecretError(f"MCP secret key is unusable: {exc}") from exc
    decrypted: dict[str, str] = {}
    for name, token in secrets.items():
        try:
            decrypted[str(name)] = fernet.decrypt(str(token).encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeEncodeError, ValueError) as exc:
            raise McpSecretError(
                f"{server_id}: the stored secret {name!r} cannot be decrypted"
            ) from exc
    return decrypted


def has_mcp_secret(server_id: str, name: str) -> bool:
    return name in mcp_secret_names(server_id)


def set_mcp_secret(server_id: str, name: str, value: str) -> int:
    """Write one secret; returns the namespace's new revision."""

    return write_mcp_secrets(server_id, {name: value})


def write_mcp_secrets(server_id: str, updates: Mapping[str, str | None]) -> int:
    """Apply several secret changes in one atomic write.

    ``None`` deletes a name. Values are validated *before* the file is touched: a
    masked placeholder or a non-string is refused, not silently skipped.
    """

    key = _server_key(server_id)
    clean: dict[str, str | None] = {}
    for name, value in dict(updates or {}).items():
        _validate_name(name, label="secret name")
        if value is None:
            clean[str(name)] = None
            continue
        if not isinstance(value, str):
            raise McpSecretError(f"{server_id}: secret {name!r} must be a string or null")
        if looks_masked(value):
            raise McpSecretError(
                f"{server_id}: secret {name!r} looks like a masked placeholder; "
                "send the real value or omit the field"
            )
        if not value:
            raise McpSecretError(f"{server_id}: secret {name!r} must not be empty")
        clean[str(name)] = value
    if not clean:
        return mcp_secret_revision(server_id)

    path = mcp_secrets_path()
    with _STORE_LOCK, encrypted_store_lock(path):
        state = _read_state(path=path)
        entry = dict(state["servers"].get(key) or {"revision": 0, "secrets": {}})
        secrets = dict(entry.get("secrets") or {})
        changed = False
        fernet = None
        for name, value in clean.items():
            if value is None:
                if name in secrets:
                    secrets.pop(name)
                    changed = True
                continue
            if fernet is None:
                fernet = encrypted_file_cipher(path, create=True, key_env=MCP_SECRETS_KEY_ENV)
            secrets[name] = fernet.encrypt(value.encode("utf-8")).decode("ascii")
            changed = True
        if not changed:
            return int(entry.get("revision") or 0)
        entry["secrets"] = secrets
        entry["revision"] = int(entry.get("revision") or 0) + 1
        state["servers"][key] = entry
        _write_state(state, path=path)
        return int(entry["revision"])


def clear_mcp_secrets(server_id: str) -> int:
    """Drop every value but keep a tombstone with a higher revision.

    The tombstone is deliberate: a re-created server must not start at revision 0 and
    silently match a binding frozen against the old credentials.
    """

    names = mcp_secret_names(server_id)
    updates = {name: None for name in names}
    revision = write_mcp_secrets(server_id, updates) if updates else mcp_secret_revision(server_id)
    if not names:
        # Still advance: "this namespace was cleared" is a fact bindings must see.
        revision = _bump_empty_namespace(server_id)
    return revision


# -- internals ---------------------------------------------------------------


def _bump_empty_namespace(server_id: str) -> int:
    key = _server_key(server_id)
    path = mcp_secrets_path()
    with _STORE_LOCK, encrypted_store_lock(path):
        state = _read_state(path=path)
        entry = dict(state["servers"].get(key) or {"revision": 0, "secrets": {}})
        entry["secrets"] = dict(entry.get("secrets") or {})
        entry["revision"] = int(entry.get("revision") or 0) + 1
        state["servers"][key] = entry
        _write_state(state, path=path)
        return int(entry["revision"])


def _server_key(server_id: str) -> str:
    value = str(server_id or "").strip()
    if not value or any(ch in value for ch in "\r\n\x00"):
        raise McpSecretError("a secret namespace needs a stable server id")
    return value


def _validate_name(name: Any, *, label: str) -> None:
    if not isinstance(name, str) or not name or any(ch in name for ch in "\r\n\x00"):
        raise McpSecretError(f"{label} {name!r} is not usable")


def _read_state(*, path: Path | None = None) -> dict[str, Any]:
    target = mcp_secrets_path() if path is None else path
    if path is None and not target.exists():
        legacy = base_mcp_secrets_path()
        if legacy != target and legacy.exists():
            target = legacy
    if not target.exists():
        return {"version": _FILE_VERSION, "servers": {}}
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise McpSecretError("the MCP secret file is unreadable") from exc
    if not isinstance(payload, dict) or payload.get("version") != _FILE_VERSION:
        raise McpSecretError("the MCP secret file has an unsupported format")
    servers = payload.get("servers")
    if not isinstance(servers, dict):
        raise McpSecretError("the MCP secret file has an invalid servers section")
    for server_id, entry in servers.items():
        if not isinstance(server_id, str) or not isinstance(entry, dict):
            raise McpSecretError("the MCP secret file has an invalid entry")
        revision = entry.get("revision", 0)
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
            raise McpSecretError("the MCP secret file has an invalid revision")
        secrets = entry.get("secrets", {})
        if not isinstance(secrets, dict) or any(
            not isinstance(name, str) or not isinstance(token, str)
            for name, token in secrets.items()
        ):
            raise McpSecretError("the MCP secret file has invalid secrets")
    return {"version": _FILE_VERSION, "servers": dict(servers)}


def _write_state(state: Mapping[str, Any], *, path: Path) -> None:
    payload = {
        "version": _FILE_VERSION,
        "servers": {
            str(server_id): {
                "revision": int(entry.get("revision") or 0),
                "secrets": dict(entry.get("secrets") or {}),
            }
            for server_id, entry in sorted(dict(state["servers"]).items())
        },
    }
    serialized = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    try:
        atomic_write_private_file(path, serialized)
    except OSError as exc:
        raise McpSecretError(f"the MCP secret file could not be written: {exc}") from exc


def secret_values_for(server_id: str, names: Mapping[str, Any] | Iterator[str]) -> dict[str, str]:
    """Resolve the requested names, refusing when a configured name has no value."""

    wanted = list(names)
    values = read_mcp_secrets(server_id)
    missing = [name for name in wanted if name not in values]
    if missing:
        raise McpSecretError(f"{server_id}: secret value(s) missing: {sorted(missing)}")
    return {name: values[name] for name in wanted}
