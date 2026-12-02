"""用户级 MCP 服务配置（非秘密）。

这一层只回答「宿主准备连哪个外部服务、用哪种传输/协议、启动什么 argv、哪些名字是秘密」。
它**不**回答「这个项目准用哪几个工具」（那是 `mcp_grants.py`），也不落任何调用结果。

四条纪律：

* **配置不进项目库**：服务定义是用户级事实，与 `providers.json` 相邻；项目只有 grant。
* **先完整校验再原子写**：用已发行适配器的 `McpServerConfig` 校验协议/传输/argv/url 规则，
  校验不过就一个字节都不改；写失败同样不生效（旧 revision 继续有效）。
* **revision CAS**：每次成功写入推进 store 级 `revision`；并发的旧写被拒而不是覆盖。
* **秘密只写**：`secrets` 只在写入路径出现，落进 `mcp_secrets.py` 的加密命名空间；
  回显里的掩码占位不能当新密钥写回。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from threading import RLock
from typing import Any, Mapping

from yanxu_harness.integrations.mcp import (
    SUPPORTED_PROTOCOLS,
    McpConfigurationError,
    McpLimits,
    McpServerConfig,
    McpTransport,
)

from . import mcp_secrets
from .provider_credentials import atomic_write_private_file as _atomic_write
from .provider_credentials import encrypted_store_lock

_FILE_VERSION = 1
MCP_CONFIG_FILE_ENV = "STORYIDE_MCP_CONFIG_FILE"
_SERVER_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,127}$")
_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,127}$")
_STORE_LOCK = RLock()

_TRANSPORT_VALUES = tuple(item.value for item in McpTransport)
_HTTP_ONLY_FIELDS = ("url", "secret_headers", "allow_loopback_http")
_STDIO_ONLY_FIELDS = ("command", "args", "cwd", "env", "secret_env", "inherit_default_environment")
_RECORD_FIELDS = (
    "server_id",
    "display_name",
    "transport",
    "protocol",
    "enabled",
    "revision",
    "command",
    "args",
    "cwd",
    "env",
    "secret_env",
    "inherit_default_environment",
    "url",
    "secret_headers",
    "allow_loopback_http",
    "limits",
    "created_at",
    "updated_at",
)
_PAYLOAD_FIELDS = set(_RECORD_FIELDS) | {"secrets", "expected_revision"}


class McpSettingsError(RuntimeError):
    """The MCP server configuration cannot be used or written."""


@dataclass(frozen=True)
class McpServerRecord:
    """One server definition as the host stores it (never carries secret values)."""

    server_id: str
    display_name: str
    transport: str
    protocol: str
    enabled: bool
    revision: int
    command: str | None = None
    args: tuple[str, ...] = ()
    cwd: str | None = None
    env: Mapping[str, str] = field(default_factory=dict)
    secret_env: tuple[str, ...] = ()
    inherit_default_environment: bool = True
    url: str | None = None
    secret_headers: tuple[str, ...] = ()
    allow_loopback_http: bool = False
    limits: Mapping[str, Any] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""

    @property
    def transport_is_stdio(self) -> bool:
        return self.transport == McpTransport.STDIO.value

    def as_stored(self) -> dict[str, Any]:
        return {
            "server_id": self.server_id,
            "display_name": self.display_name,
            "transport": self.transport,
            "protocol": self.protocol,
            "enabled": self.enabled,
            "revision": self.revision,
            "command": self.command,
            "args": list(self.args),
            "cwd": self.cwd,
            "env": dict(self.env),
            "secret_env": list(self.secret_env),
            "inherit_default_environment": self.inherit_default_environment,
            "url": self.url,
            "secret_headers": list(self.secret_headers),
            "allow_loopback_http": self.allow_loopback_http,
            "limits": dict(self.limits),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    def public_summary(self) -> dict[str, Any]:
        """The bounded, secret-free DTO the settings API and events may carry."""

        return {
            "server_id": self.server_id,
            "display_name": self.display_name,
            "transport": self.transport,
            "protocol": self.protocol,
            "enabled": self.enabled,
            "revision": self.revision,
            "command": self.command,
            "args": list(self.args),
            "cwd": self.cwd,
            "env": dict(self.env),
            "secret_env": list(self.secret_env),
            "inherit_default_environment": self.inherit_default_environment,
            "url": self.url,
            "secret_headers": list(self.secret_headers),
            "allow_loopback_http": self.allow_loopback_http,
            "limits": dict(self.limits),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def _account_namespace() -> str:
    from .provider_credentials import account_secrets_namespace

    return account_secrets_namespace()


def base_mcp_settings_path() -> Path:
    """The machine-wide MCP registry, before any per-account namespace."""

    explicit = os.getenv(MCP_CONFIG_FILE_ENV, "").strip()
    if explicit:
        return Path(explicit).expanduser()
    xdg_config_home = os.getenv("XDG_CONFIG_HOME", "").strip()
    if xdg_config_home:
        return Path(xdg_config_home).expanduser() / "storyide" / "agent" / "mcp-servers.json"
    if sys.platform == "darwin":
        return (
            Path.home()
            / "Library"
            / "Application Support"
            / "StoryIDE"
            / "agent"
            / "mcp-servers.json"
        )
    if os.name == "nt":
        appdata = os.getenv("APPDATA", "").strip()
        root = Path(appdata).expanduser() if appdata else Path.home() / "AppData" / "Roaming"
        return root / "StoryIDE" / "agent" / "mcp-servers.json"
    return Path.home() / ".config" / "storyide" / "agent" / "mcp-servers.json"


def mcp_settings_path() -> Path:
    """The MCP server registry for the signed-in account (secrets never leave the machine)."""

    base = base_mcp_settings_path()
    account = _account_namespace()
    if not account:
        return base
    return base.parent / "accounts" / account / base.name


def mcp_settings_revision() -> int:
    return int(_read_state()["revision"])


def list_servers() -> tuple[McpServerRecord, ...]:
    state = _read_state()
    return tuple(
        _record_from_stored(entry) for _, entry in sorted(state["servers"].items())
    )


def get_server(server_id: str) -> McpServerRecord | None:
    state = _read_state()
    entry = state["servers"].get(str(server_id or ""))
    return None if entry is None else _record_from_stored(entry)


def create_server(payload: Mapping[str, Any]) -> McpServerRecord:
    data = _clean_payload(payload)
    if "server_id" not in data:
        raise McpSettingsError("server_id is required when creating an MCP server")
    server_id = _validate_server_id(data["server_id"])
    secrets = _extract_secrets(data)
    with _STORE_LOCK, encrypted_store_lock(mcp_settings_path()):
        state = _read_state()
        if server_id in state["servers"]:
            raise McpSettingsError(f"{server_id}: an MCP server with this id already exists")
        now = _now()
        record = _validated_record(
            {**data, "server_id": server_id},
            revision=1,
            created_at=now,
            updated_at=now,
        )
        stored = record.as_stored()
        state["servers"][server_id] = stored
        state["revision"] = int(state["revision"]) + 1
        _write_state(state)
        try:
            _apply_secrets(server_id, secrets)
        except Exception:
            # A failed secret write must not leave a half-created server behind.
            state = _read_state()
            state["servers"].pop(server_id, None)
            state["revision"] = max(0, int(state["revision"]) - 1)
            _write_state(state)
            raise
        return record


def update_server(
    server_id: str, payload: Mapping[str, Any], *, expected_revision: int
) -> McpServerRecord:
    server_id = _validate_server_id(server_id)
    data = _clean_payload(payload)
    if "server_id" in data and str(data["server_id"]) != server_id:
        raise McpSettingsError("server_id is immutable; create a new server instead")
    data.pop("server_id", None)
    secrets = _extract_secrets(data)
    with _STORE_LOCK, encrypted_store_lock(mcp_settings_path()):
        state = _read_state()
        current = state["servers"].get(server_id)
        if current is None:
            raise McpSettingsError(f"{server_id}: no such MCP server")
        _require_expected_revision(state, expected_revision)
        merged = _merge_for_update(current, data)
        record = _validated_record(
            merged,
            revision=int(current.get("revision") or 0) + 1,
            created_at=str(current.get("created_at") or _now()),
            updated_at=_now(),
        )
        stored = record.as_stored()
        state["servers"][server_id] = stored
        state["revision"] = int(state["revision"]) + 1
        _write_state(state)
        try:
            _apply_secrets(server_id, secrets)
        except Exception:
            state = _read_state()
            state["servers"][server_id] = current
            state["revision"] = max(0, int(state["revision"]) - 1)
            _write_state(state)
            raise
        return record


def delete_server(server_id: str, *, expected_revision: int) -> McpServerRecord:
    server_id = _validate_server_id(server_id)
    with _STORE_LOCK, encrypted_store_lock(mcp_settings_path()):
        state = _read_state()
        current = state["servers"].get(server_id)
        if current is None:
            raise McpSettingsError(f"{server_id}: no such MCP server")
        _require_expected_revision(state, expected_revision)
        record = _record_from_stored(current)
        # Secrets go first: leaving a server whose credentials are gone is an explicit
        # "secret missing" state, never a working-looking server with live credentials.
        try:
            mcp_secrets.clear_mcp_secrets(server_id)
        except mcp_secrets.McpSecretError as exc:
            raise McpSettingsError(f"{server_id}: cannot revoke its secrets: {exc}") from exc
        state["servers"].pop(server_id, None)
        state["revision"] = int(state["revision"]) + 1
        _write_state(state)
        return record


def build_server_config(
    record: McpServerRecord,
    *,
    authorization_scope: str,
    config_revision: str,
) -> McpServerConfig:
    """Materialize the pinned adapter config, resolving its secrets at this boundary.

    Only the connection owner calls this: the resolved values live in memory for the
    lifetime of one connection and are never written back into the settings file.
    """

    secrets = mcp_secrets.read_mcp_secrets(record.server_id)
    limits = McpLimits(**dict(record.limits)) if record.limits else McpLimits()
    try:
        if record.transport_is_stdio:
            missing = [name for name in record.secret_env if name not in secrets]
            if missing:
                raise McpSettingsError(
                    f"{record.server_id}: secret value(s) missing: {sorted(missing)}"
                )
            return McpServerConfig(
                server_id=record.server_id,
                transport=McpTransport.STDIO,
                protocol=record.protocol,
                authorization_scope=authorization_scope,
                limits=limits,
                config_revision=config_revision,
                command=record.command,
                args=tuple(record.args),
                cwd=record.cwd,
                env={**dict(record.env), **{name: secrets[name] for name in record.secret_env}},
                inherit_default_environment=record.inherit_default_environment,
            )
        missing = [name for name in record.secret_headers if name not in secrets]
        if missing:
            raise McpSettingsError(
                f"{record.server_id}: secret header(s) missing: {sorted(missing)}"
            )
        return McpServerConfig(
            server_id=record.server_id,
            transport=McpTransport.STREAMABLE_HTTP,
            protocol=record.protocol,
            authorization_scope=authorization_scope,
            limits=limits,
            config_revision=config_revision,
            url=record.url,
            headers={name: secrets[name] for name in record.secret_headers},
            allow_loopback_http=record.allow_loopback_http,
        )
    except McpConfigurationError as exc:
        raise McpSettingsError(f"{record.server_id}: {exc}") from exc


# -- validation --------------------------------------------------------------


def _validate_server_id(value: Any) -> str:
    text = str(value or "").strip()
    if not _SERVER_ID_RE.match(text):
        raise McpSettingsError(
            f"server_id {value!r} is not a stable id "
            "(lowercase letters, digits, dot, dash, underscore; max 64 chars)"
        )
    return text


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise McpSettingsError("an MCP server payload must be an object")
    unknown = sorted(set(payload) - _PAYLOAD_FIELDS)
    if unknown:
        raise McpSettingsError(f"unknown field(s): {unknown}")
    return {key: value for key, value in payload.items() if key != "expected_revision"}


def _extract_secrets(data: dict[str, Any]) -> dict[str, str | None]:
    raw = data.pop("secrets", None)
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise McpSettingsError("secrets must be an object of name -> value (or null)")
    updates: dict[str, str | None] = {}
    for name, value in raw.items():
        if not isinstance(name, str) or not name:
            raise McpSettingsError("secret names must be non-empty strings")
        if value is None:
            updates[name] = None
            continue
        if not isinstance(value, str):
            raise McpSettingsError(f"secret {name!r} must be a string or null")
        if mcp_secrets.looks_masked(value):
            raise McpSettingsError(
                f"secret {name!r} looks like a masked placeholder; "
                "send the real value or omit the field"
            )
        updates[name] = value
    return updates


def _apply_secrets(server_id: str, updates: Mapping[str, str | None]) -> None:
    if not updates:
        return
    try:
        mcp_secrets.write_mcp_secrets(server_id, updates)
    except mcp_secrets.McpSecretError as exc:
        raise McpSettingsError(f"{server_id}: {exc}") from exc


def _merge_for_update(current: Mapping[str, Any], data: Mapping[str, Any]) -> dict[str, Any]:
    """Apply ``data`` on top of the stored row, dropping fields of a replaced transport."""

    merged = dict(current)
    incoming_transport = data.get("transport")
    if incoming_transport is not None and incoming_transport != current.get("transport"):
        transport_value = str(incoming_transport)
        if transport_value not in _TRANSPORT_VALUES:
            raise McpSettingsError(
                f"transport {incoming_transport!r} is not one of {_TRANSPORT_VALUES}"
            )
        drop = _HTTP_ONLY_FIELDS if transport_value == McpTransport.STDIO.value else _STDIO_ONLY_FIELDS
        for name in drop:
            merged.pop(name, None)
    merged.update({key: value for key, value in data.items() if key != "secrets"})
    merged["server_id"] = str(current.get("server_id") or "")
    return merged


def _validated_record(
    payload: Mapping[str, Any],
    *,
    revision: int,
    created_at: str,
    updated_at: str,
) -> McpServerRecord:
    """Validate everything with the pinned adapter before any byte is written."""

    server_id = _validate_server_id(payload.get("server_id"))
    transport = str(payload.get("transport") or "")
    if transport not in _TRANSPORT_VALUES:
        raise McpSettingsError(
            f"transport {transport!r} is not one of {_TRANSPORT_VALUES}"
        )
    protocol = str(payload.get("protocol") or "")
    if protocol not in SUPPORTED_PROTOCOLS:
        raise McpSettingsError(
            f"protocol {protocol!r} is not one of the pinned revisions {SUPPORTED_PROTOCOLS}"
        )
    display_name = _bounded_text(payload.get("display_name") or server_id, label="display_name")
    enabled = payload.get("enabled", True)
    if not isinstance(enabled, bool):
        raise McpSettingsError("enabled must be a boolean")

    stdio = transport == McpTransport.STDIO.value
    command: str | None = None
    args: tuple[str, ...] = ()
    cwd: str | None = None
    env: dict[str, str] = {}
    secret_env: tuple[str, ...] = ()
    inherit_default_environment = True
    url: str | None = None
    secret_headers: tuple[str, ...] = ()
    allow_loopback_http = False

    if stdio:
        if any(payload.get(name) for name in _HTTP_ONLY_FIELDS):
            raise McpSettingsError("a stdio server must not carry url/secret_headers/allow_loopback_http")
        command = payload.get("command")
        if not isinstance(command, str) or not command.strip():
            raise McpSettingsError("a stdio server requires an explicit executable in `command`")
        command = command.strip()
        raw_args = payload.get("args") or ()
        if not isinstance(raw_args, (list, tuple)) or any(
            not isinstance(item, str) for item in raw_args
        ):
            raise McpSettingsError("args must be a list of strings")
        args = tuple(raw_args)
        cwd = payload.get("cwd")
        if cwd is not None and not isinstance(cwd, str):
            raise McpSettingsError("cwd must be a string or null")
        # An empty box in the settings UI means "inherit", not "start in ''": passing an
        # empty cwd to subprocess is ENOENT on some platforms and surprises on all.
        cwd = (cwd or "").strip() or None
        raw_env = payload.get("env") or {}
        if not isinstance(raw_env, Mapping):
            raise McpSettingsError("env must be an object of name -> non-secret value")
        for name, value in raw_env.items():
            _validate_env_name(name)
            if not isinstance(value, str) or "\x00" in value:
                raise McpSettingsError(f"env value for {name!r} must be a string without NUL bytes")
            env[str(name)] = value
        raw_secret_env = payload.get("secret_env") or ()
        if not isinstance(raw_secret_env, (list, tuple)):
            raise McpSettingsError("secret_env must be a list of environment names")
        for name in raw_secret_env:
            _validate_env_name(name)
        secret_env = tuple(str(name) for name in raw_secret_env)
        overlap = sorted(set(secret_env) & set(env))
        if overlap:
            raise McpSettingsError(f"names cannot be both non-secret env and secret env: {overlap}")
        inherit = payload.get("inherit_default_environment", True)
        if not isinstance(inherit, bool):
            raise McpSettingsError("inherit_default_environment must be a boolean")
        inherit_default_environment = inherit
    else:
        if any(payload.get(name) for name in _STDIO_ONLY_FIELDS):
            raise McpSettingsError(
                "a Streamable HTTP server must not carry stdio launch fields "
                "(command/args/cwd/env/secret_env/inherit_default_environment)"
            )
        url = payload.get("url")
        if not isinstance(url, str) or not url.strip():
            raise McpSettingsError("a Streamable HTTP server requires a `url`")
        url = url.strip()
        raw_headers = payload.get("secret_headers") or ()
        if not isinstance(raw_headers, (list, tuple)):
            raise McpSettingsError("secret_headers must be a list of header names")
        for name in raw_headers:
            _validate_header_name(name)
        secret_headers = tuple(str(name) for name in raw_headers)
        allow_loopback = payload.get("allow_loopback_http", False)
        if not isinstance(allow_loopback, bool):
            raise McpSettingsError("allow_loopback_http must be a boolean")
        allow_loopback_http = allow_loopback

    raw_limits = payload.get("limits") or {}
    # ``McpLimits`` fills the remaining bounds with the adapter's defaults; the host
    # stores only what the author actually chose, so a later adapter default change is
    # visible instead of frozen into every record.
    limits = _validated_limits(raw_limits)

    # The pinned adapter is the authority on protocol/transport/url/argv rules. It is
    # called with placeholder secrets so the host keeps one validation implementation.
    try:
        McpServerConfig(
            server_id=server_id,
            transport=McpTransport(transport),
            protocol=protocol,
            authorization_scope="validation",
            limits=limits,
            config_revision="validation",
            command=command,
            args=args,
            cwd=cwd,
            env={**env, **{name: "placeholder-secret" for name in secret_env}},
            inherit_default_environment=inherit_default_environment,
            url=url,
            headers={name: "placeholder-secret" for name in secret_headers},
            allow_loopback_http=allow_loopback_http,
        )
    except McpConfigurationError as exc:
        raise McpSettingsError(f"{server_id}: {exc}") from exc

    return McpServerRecord(
        server_id=server_id,
        display_name=display_name,
        transport=transport,
        protocol=protocol,
        enabled=enabled,
        revision=int(revision),
        command=command,
        args=args,
        cwd=cwd,
        env=env,
        secret_env=secret_env,
        inherit_default_environment=inherit_default_environment,
        url=url,
        secret_headers=secret_headers,
        allow_loopback_http=allow_loopback_http,
        limits=dict(raw_limits),
        created_at=created_at,
        updated_at=updated_at,
    )


def _validated_limits(raw: Any) -> McpLimits:
    if not isinstance(raw, Mapping):
        raise McpSettingsError("limits must be an object")
    allowed = set(McpLimits.__dataclass_fields__)
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise McpSettingsError(f"unknown limit(s): {unknown}")
    try:
        return McpLimits(**{key: value for key, value in raw.items()})
    except McpConfigurationError as exc:
        raise McpSettingsError(f"limits: {exc}") from exc


def _validate_env_name(name: Any) -> None:
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise McpSettingsError(f"environment name {name!r} is not usable")


def _validate_header_name(name: Any) -> None:
    if not isinstance(name, str) or not _HEADER_NAME_RE.match(name):
        raise McpSettingsError(f"header name {name!r} is not usable")


def _bounded_text(value: Any, *, label: str) -> str:
    if not isinstance(value, str):
        raise McpSettingsError(f"{label} must be a string")
    text = value.strip()
    if not text:
        raise McpSettingsError(f"{label} must not be empty")
    if len(text) > 200:
        raise McpSettingsError(f"{label} must be at most 200 characters")
    return text


def _require_expected_revision(state: Mapping[str, Any], expected_revision: Any) -> None:
    if not isinstance(expected_revision, int) or isinstance(expected_revision, bool):
        raise McpSettingsError("expected_revision must be an integer")
    current = int(state["revision"])
    if expected_revision != current:
        raise McpSettingsError(
            f"revision_conflict: expected {expected_revision}, current {current}"
        )


def _record_from_stored(entry: Mapping[str, Any]) -> McpServerRecord:
    return McpServerRecord(
        server_id=str(entry["server_id"]),
        display_name=str(entry.get("display_name") or entry["server_id"]),
        transport=str(entry["transport"]),
        protocol=str(entry["protocol"]),
        enabled=bool(entry.get("enabled", True)),
        revision=int(entry.get("revision") or 1),
        command=entry.get("command"),
        args=tuple(entry.get("args") or ()),
        cwd=entry.get("cwd"),
        env=dict(entry.get("env") or {}),
        secret_env=tuple(entry.get("secret_env") or ()),
        inherit_default_environment=bool(entry.get("inherit_default_environment", True)),
        url=entry.get("url"),
        secret_headers=tuple(entry.get("secret_headers") or ()),
        allow_loopback_http=bool(entry.get("allow_loopback_http", False)),
        limits=dict(entry.get("limits") or {}),
        created_at=str(entry.get("created_at") or ""),
        updated_at=str(entry.get("updated_at") or ""),
    )


def _read_state(*, path: Path | None = None) -> dict[str, Any]:
    target = mcp_settings_path() if path is None else path
    if path is None and not target.exists():
        # Upgraded deployments keep their existing servers readable from the shared file;
        # the next write lands in the account namespace.
        legacy = base_mcp_settings_path()
        if legacy != target and legacy.exists():
            target = legacy
    if not target.exists():
        return {"version": _FILE_VERSION, "revision": 0, "servers": {}}
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise McpSettingsError("the MCP settings file is unreadable") from exc
    if not isinstance(payload, dict) or payload.get("version") != _FILE_VERSION:
        raise McpSettingsError("the MCP settings file has an unsupported format")
    revision = payload.get("revision", 0)
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
        raise McpSettingsError("the MCP settings file has an invalid revision")
    servers = payload.get("servers")
    if not isinstance(servers, dict) or any(
        not isinstance(server_id, str) or not isinstance(entry, dict)
        for server_id, entry in servers.items()
    ):
        raise McpSettingsError("the MCP settings file has an invalid servers section")
    return {"version": _FILE_VERSION, "revision": revision, "servers": dict(servers)}


def _write_state(state: Mapping[str, Any]) -> None:
    payload = {
        "version": _FILE_VERSION,
        "revision": int(state["revision"]),
        "servers": {
            server_id: {key: entry.get(key) for key in _RECORD_FIELDS}
            for server_id, entry in sorted(dict(state["servers"]).items())
        },
    }
    serialized = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    try:
        _atomic_write(mcp_settings_path(), serialized)
    except OSError as exc:
        raise McpSettingsError(f"the MCP settings file could not be written: {exc}") from exc
