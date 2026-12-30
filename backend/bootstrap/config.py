"""Resolve one isolated Yanxu configuration snapshot.

The resolver performs no vault or plugin I/O. Callers receive a fresh mutable
view from ``ConfigSnapshot.as_dict()`` so apps and tests cannot share nested
configuration dictionaries accidentally.
"""

from __future__ import annotations

import copy
import importlib.metadata
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any
from urllib.parse import urlparse

import bcrypt
import yaml

from ..resource_paths import resource_root

logger = logging.getLogger("uvicorn.error")


class ConfigError(ValueError):
    """A configuration document has an invalid shape or value."""


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, tuple):
        return tuple(_freeze(item) for item in value)
    return copy.deepcopy(value)


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return copy.deepcopy(value)


@dataclass(frozen=True)
class ConfigSnapshot:
    """Validated settings and the sources used to construct them."""

    _values: Mapping[str, Any]
    config_path: Path
    version_path: Path | None
    project_id: str
    demo_mode: bool
    options: Mapping[str, Any]

    def as_dict(self) -> dict[str, Any]:
        """Return an independent mutable copy for legacy call sites."""

        return _thaw(self._values)


def _startup_file(
    filename: str,
    env_var: str | None = None,
    *,
    source_root: Path,
    cwd: Path,
    environ: Mapping[str, str],
) -> Path | None:
    override = str(environ.get(env_var, "")).strip() if env_var else ""
    if override:
        path = Path(override).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"{env_var} points at a missing file: {path}")
        return path
    for path in (source_root / filename, cwd / filename):
        if path.is_file():
            return path
    return None


def _section(config: dict[str, Any], name: str) -> dict[str, Any]:
    value = config.get(name)
    if not isinstance(value, dict):
        raise ConfigError(f"{name} must be a mapping")
    return value


def _validate_and_default(config: Any) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise ConfigError("configuration root must be a mapping")

    app = _section(config, "app")
    server = _section(config, "server")
    storage = _section(config, "storage")
    authentication = _section(config, "authentication")
    story = config.setdefault("story", {})
    if not isinstance(story, dict):
        raise ConfigError("story must be a mapping")
    search = config.setdefault("search", {})
    identity = config.setdefault("identity", {})
    if not isinstance(identity, dict):
        raise ConfigError("identity must be a mapping")
    identity.setdefault("url", "")
    identity.setdefault("device_name", "")
    identity.setdefault("ca_bundle", "")
    identity_url = str(identity.get("url") or "").strip().rstrip("/")
    if identity_url and not identity_url.startswith(("http://", "https://")):
        raise ConfigError("identity.url must be an http(s) URL or empty")
    identity["url"] = identity_url
    identity["device_name"] = str(identity.get("device_name") or "").strip()
    identity["ca_bundle"] = str(identity.get("ca_bundle") or "").strip()
    licensing = config.setdefault("licensing", {})
    if not isinstance(licensing, dict):
        raise ConfigError("licensing must be a mapping")
    # 默认 false：合入闸门代码当天零行为变化；作者装好自己的买断 license 后再打开。
    raw_enforce = licensing.get("enforce", False)
    if isinstance(raw_enforce, str):
        licensing["enforce"] = raw_enforce.strip().lower() in {"1", "true", "yes", "on"}
    elif isinstance(raw_enforce, bool):
        licensing["enforce"] = raw_enforce
    else:
        raise ConfigError("licensing.enforce must be a boolean")
    ui = config.setdefault("ui", {})
    if not isinstance(search, dict):
        raise ConfigError("search must be a mapping")
    if not isinstance(ui, dict):
        raise ConfigError("ui must be a mapping")
    search.setdefault("enabled", True)
    ui.setdefault("default_theme", "light")
    ui.setdefault("autosave_delay_ms", 1000)

    app.setdefault("name", "Yanxu Story")
    app_name = str(app.get("name") or "").strip()
    if not app_name:
        raise ConfigError("app.name must be a non-empty string")
    app["name"] = app_name

    server.setdefault("host", "127.0.0.1")
    server["host"] = str(server.get("host") or "").strip()
    if not server["host"]:
        raise ConfigError("server.host must be a non-empty string")
    raw_port = server.get("port", 8000)
    if isinstance(raw_port, bool):
        raise ConfigError("server.port must be an integer between 1 and 65535")
    try:
        port = int(raw_port)
    except (TypeError, ValueError) as exc:
        raise ConfigError("server.port must be an integer between 1 and 65535") from exc
    if not 1 <= port <= 65535:
        raise ConfigError("server.port must be an integer between 1 and 65535")
    server["port"] = port
    allowed_origins = server.get("allowed_origins", ["http://127.0.0.1:8000"])
    if not isinstance(allowed_origins, list) or any(not isinstance(item, str) for item in allowed_origins):
        raise ConfigError("server.allowed_origins must be a list of strings")
    server["allowed_origins"] = [item.strip() for item in allowed_origins]

    for key, default in (("notes_dir", "./data"), ("plugins_dir", "./plugins")):
        value = storage.get(key, default)
        if not isinstance(value, (str, os.PathLike)) or not str(value).strip():
            raise ConfigError(f"storage.{key} must be a non-empty path")
        storage[key] = str(value)
    if "backup_keep" in storage:
        raw_keep = storage["backup_keep"]
        if isinstance(raw_keep, bool) or not isinstance(raw_keep, int) or raw_keep < 1:
            raise ConfigError("storage.backup_keep must be a positive integer")
    if "backup_max_bytes" in storage:
        raw_max = storage["backup_max_bytes"]
        if isinstance(raw_max, bool) or not isinstance(raw_max, int) or raw_max < 0:
            raise ConfigError("storage.backup_max_bytes must be a non-negative integer")

    enabled = authentication.setdefault("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError("authentication.enabled must be a boolean")
    authentication.setdefault("password", "")
    authentication.setdefault("password_hash", "")
    authentication.setdefault("api_key", "")
    authentication.setdefault("secret_key", "")
    cookie_secure = authentication.setdefault("cookie_secure", "auto")
    if isinstance(cookie_secure, bool):
        pass
    elif str(cookie_secure).strip().lower() in {"auto", "true", "false", "yes", "no", "1", "0", "on", "off"}:
        authentication["cookie_secure"] = str(cookie_secure).strip().lower()
    else:
        raise ConfigError("authentication.cookie_secure must be auto, true or false")
    for name, default in (("login_max_attempts", 5), ("login_lockout_seconds", 300)):
        raw_limit = authentication.setdefault(name, default)
        if isinstance(raw_limit, bool):
            raise ConfigError(f"authentication.{name} must be an integer")
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"authentication.{name} must be an integer") from exc
        if limit < 1:
            raise ConfigError(f"authentication.{name} must be one or greater")
        authentication[name] = limit
    trusted_proxy = authentication.setdefault("trusted_proxy", False)
    if not isinstance(trusted_proxy, bool):
        raise ConfigError("authentication.trusted_proxy must be a boolean")
    authentication.setdefault("proxy_secret", "")
    story.setdefault("project_id", "default")
    story_id = str(story.get("project_id") or "default").strip()
    if not story_id:
        story_id = "default"
    story["project_id"] = story_id
    return config


_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def resolve_cookie_secure(server: Mapping[str, Any], authentication: Mapping[str, Any]) -> bool:
    """Resolve whether the session cookie must carry ``Secure``.

    ``auto`` follows the bind host: a loopback deployment is normally plain HTTP, so
    marking the cookie Secure there would make login impossible; anything else is
    reachable from another machine and must not send a session over cleartext.
    """

    raw = authentication.get("cookie_secure", "auto")
    if isinstance(raw, bool):
        return raw
    text = str(raw or "auto").strip().lower()
    if text in {"true", "yes", "1", "on"}:
        return True
    if text in {"false", "no", "0", "off"}:
        return False
    return str(server.get("host") or "").strip().lower() not in _LOOPBACK_HOSTS


def validate_runtime_security(resolved_config: Mapping[str, Any]) -> None:
    """Reject deployment combinations that make local-first defaults public."""

    server = resolved_config.get("server") or {}
    authentication = resolved_config.get("authentication") or {}
    host = str(server.get("host") or "").strip().lower()
    auth_enabled = bool(authentication.get("enabled", False))
    allowed_origins = [str(origin).strip() for origin in (server.get("allowed_origins") or [])]

    if host not in {"127.0.0.1", "localhost", "::1"} and not auth_enabled:
        raise RuntimeError(
            f"Refusing non-loopback host '{host or '<empty>'}' with authentication disabled; "
            "bind to loopback or enable authentication with explicit credentials."
        )
    if bool(authentication.get("trusted_proxy", False)) and not auth_enabled:
        raise RuntimeError(
            "authentication.trusted_proxy is enabled while authentication.enabled is false; "
            "the engine would accept an unsigned identity, so this combination is refused."
        )
    if not auth_enabled:
        return

    secret_key = str(authentication.get("secret_key") or "").strip()
    if secret_key in {"", "change_this_to_a_random_secret_key_in_production", "insecure_default_key_change_this"}:
        raise RuntimeError(
            "Authentication is enabled but authentication.secret_key is empty or uses a default value. "
            "Set AUTHENTICATION_SECRET_KEY to a random secret before starting."
        )
    trusted_proxy = bool(authentication.get("trusted_proxy", False))
    proxy_secret = str(authentication.get("proxy_secret") or "").strip()
    if trusted_proxy and not proxy_secret:
        raise RuntimeError(
            "Authentication is enabled with trusted_proxy but authentication.proxy_secret "
            "is empty; set STORYIDE_PROXY_SECRET to the gateway's per-user secret."
        )
    has_password = bool(str(authentication.get("password_hash") or "").strip())
    has_api_key = bool(str(authentication.get("api_key") or "").strip())
    # A gateway deployment authenticates at the edge; the engine then needs no local
    # password of its own, only the shared secret that signs the injected identity.
    if not has_password and not has_api_key and not trusted_proxy:
        raise RuntimeError(
            "Authentication is enabled but no password or API key is configured. "
            "Set AUTHENTICATION_PASSWORD or AUTHENTICATION_API_KEY before starting."
        )
    if "*" in allowed_origins:
        raise RuntimeError(
            "Authentication is enabled but CORS allowed_origins contains a wildcard; "
            "set explicit browser origins before starting."
        )
    if host not in _LOOPBACK_HOSTS and not resolve_cookie_secure(server, authentication):
        raise RuntimeError(
            f"Refusing to serve cookies without Secure on non-loopback host '{host}'; "
            "set authentication.cookie_secure to auto or true (AUTHENTICATION_COOKIE_SECURE)."
        )


def resolve_server_bind(
    server: Mapping[str, Any], environ: Mapping[str, str] | None = None
) -> tuple[str, int]:
    """Resolve the bind host and port with the shared CLI/config precedence."""

    env = os.environ if environ is None else environ
    host = str(env.get("STORYIDE_HOST", "")).strip() or str(
        server.get("host") or "127.0.0.1"
    ).strip()
    port_raw = str(env.get("PORT", "")).strip() or server.get("port") or 8000
    try:
        port = int(port_raw)
    except (TypeError, ValueError) as exc:
        raise ConfigError("server.port must be an integer between 1 and 65535") from exc
    if not 1 <= port <= 65535:
        raise ConfigError("server.port must be an integer between 1 and 65535")
    if not host:
        raise ConfigError("server.host must be a non-empty string")
    return host, port


def load_config_snapshot(
    *,
    source_root: str | os.PathLike[str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> ConfigSnapshot:
    """Load and validate config without importing the app or opening a vault."""

    env = os.environ if environ is None else environ
    app_root = Path(source_root or resource_root()).expanduser().resolve()
    workdir = Path(cwd or Path.cwd()).expanduser().resolve()
    config_path = _startup_file(
        "config.yaml", "STORYIDE_CONFIG_FILE", source_root=app_root, cwd=workdir, environ=env
    )
    if config_path is None:
        raise FileNotFoundError(
            "config.yaml not found. Looked in the application root "
            f"({app_root / 'config.yaml'}) and the working directory "
            f"({workdir / 'config.yaml'}); an installed distribution can be pointed at "
            "one with the STORYIDE_CONFIG_FILE environment variable."
        )

    logger.info("Config loaded from %s", config_path)
    try:
        with config_path.open("r", encoding="utf-8") as stream:
            loaded = yaml.safe_load(stream)
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {config_path}: {exc}") from exc
    config = _validate_and_default(loaded)
    config["server"]["host"], config["server"]["port"] = resolve_server_bind(
        config["server"], env
    )

    version_path = _startup_file("VERSION", source_root=app_root, cwd=workdir, environ=env)
    if version_path is None:
        try:
            try:
                version = importlib.metadata.version("yanxu-story")
            except importlib.metadata.PackageNotFoundError:
                # Existing installations may still expose the legacy distribution name.
                version = importlib.metadata.version("storyide")
        except importlib.metadata.PackageNotFoundError as exc:
            raise FileNotFoundError(
                "VERSION file not found (checked "
                f"{app_root / 'VERSION'} and {workdir / 'VERSION'}), and this is "
                "not an installed distribution either, so there is no package metadata to "
                "read the version from."
            ) from exc
    else:
        version = version_path.read_text(encoding="utf-8").strip()
    config["app"]["version"] = version

    if str(env.get("APP_NAME", "")).strip():
        config["app"]["name"] = str(env["APP_NAME"]).strip()
    if "AUTHENTICATION_ENABLED" in env:
        config["authentication"]["enabled"] = str(env.get("AUTHENTICATION_ENABLED", "false")).lower() in {
            "true", "1", "yes"
        }
    if "AUTHENTICATION_PASSWORD" in env:
        plain_password = str(env.get("AUTHENTICATION_PASSWORD", "")).strip()
        if plain_password:
            config["authentication"]["password_hash"] = bcrypt.hashpw(
                plain_password.encode("utf-8"), bcrypt.gensalt()
            ).decode("utf-8")
    elif str(config["authentication"].get("password") or "").strip():
        plain_password = str(config["authentication"]["password"]).strip()
        config["authentication"]["password_hash"] = bcrypt.hashpw(
            plain_password.encode("utf-8"), bcrypt.gensalt()
        ).decode("utf-8")
        del config["authentication"]["password"]
    if "STORYIDE_IDENTITY_URL" in env:
        config.setdefault("identity", {})["url"] = str(env.get("STORYIDE_IDENTITY_URL", "")).strip()
    if "STORYIDE_IDENTITY_DEVICE_NAME" in env:
        config.setdefault("identity", {})["device_name"] = str(
            env.get("STORYIDE_IDENTITY_DEVICE_NAME", "")
        ).strip()
    if "STORYIDE_IDENTITY_CA" in env:
        config.setdefault("identity", {})["ca_bundle"] = str(
            env.get("STORYIDE_IDENTITY_CA", "")
        ).strip()
    if "STORYIDE_TRUSTED_PROXY" in env:
        config["authentication"]["trusted_proxy"] = str(env.get("STORYIDE_TRUSTED_PROXY", "")).lower() in {
            "true",
            "1",
            "yes",
            "on",
        }
    if "STORYIDE_PROXY_SECRET" in env:
        config["authentication"]["proxy_secret"] = str(env.get("STORYIDE_PROXY_SECRET", "")).strip()
    if "STORYIDE_LOGIN_MAX_ATTEMPTS" in env:
        config["authentication"]["login_max_attempts"] = str(env.get("STORYIDE_LOGIN_MAX_ATTEMPTS", ""))
    if "STORYIDE_LOGIN_LOCKOUT_SECONDS" in env:
        config["authentication"]["login_lockout_seconds"] = str(env.get("STORYIDE_LOGIN_LOCKOUT_SECONDS", ""))
    if "AUTHENTICATION_COOKIE_SECURE" in env:
        config["authentication"]["cookie_secure"] = str(env.get("AUTHENTICATION_COOKIE_SECURE", "auto"))
    if "AUTHENTICATION_SECRET_KEY" in env:
        config["authentication"]["secret_key"] = str(env.get("AUTHENTICATION_SECRET_KEY", ""))
    if "AUTHENTICATION_API_KEY" in env:
        config["authentication"]["api_key"] = str(env.get("AUTHENTICATION_API_KEY", "")).strip()
    for env_key, config_key in (("NOTES_DIR", "notes_dir"), ("PLUGINS_DIR", "plugins_dir")):
        if env_key in env:
            config["storage"][config_key] = str(env.get(env_key, ""))
    if "AGENT_PLANS_ENABLED" in env:
        config["storage"]["agent_plans_enabled"] = str(env.get("AGENT_PLANS_ENABLED", "")).strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
    if "STORY_PROJECT_ID" in env:
        story_id = str(env.get("STORY_PROJECT_ID", "")).strip()
        if story_id:
            config["story"]["project_id"] = story_id

    config = _validate_and_default(config)
    validate_runtime_security(config)
    demo_mode = str(env.get("DEMO_MODE", "false")).lower() in {"true", "1", "yes"}

    def env_int(name: str, default: int, *, fallback_on_invalid: bool = False) -> int:
        try:
            value = int(str(env.get(name, default)))
        except (TypeError, ValueError) as exc:
            if fallback_on_invalid:
                return default
            raise ConfigError(f"{name} must be an integer") from exc
        if value < 0:
            raise ConfigError(f"{name} must be zero or greater")
        return value

    autosave_raw = env_int(
        "AUTOSAVE_DELAY_MS",
        int(config["ui"].get("autosave_delay_ms", 1000)),
        fallback_on_invalid=True,
    )
    theme_raw = str(env.get("DEFAULT_THEME") or config["ui"].get("default_theme") or "light").strip()
    share_raw = str(env.get("SHARE_PUBLIC_ORIGIN") or config["server"].get("share_public_origin") or "")
    parsed_share = urlparse(share_raw.strip()) if share_raw.strip() else None
    share_origin = (
        f"{parsed_share.scheme}://{parsed_share.netloc}"
        if parsed_share and parsed_share.scheme in {"http", "https"} and parsed_share.netloc
        else ""
    )
    auth_required = bool(config["authentication"].get("enabled", False)) or bool(
        config.get("identity", {}).get("url")
    )
    raw_rate_env = env.get("RATE_LIMIT_ENABLED")
    if raw_rate_env is not None and str(raw_rate_env).strip() != "":
        norm_rate = str(raw_rate_env).strip().lower()
        if norm_rate in {"true", "1", "yes", "on"}:
            rate_limit_enabled = True
        elif norm_rate in {"false", "0", "no", "off"}:
            rate_limit_enabled = False
        else:
            raise ConfigError("RATE_LIMIT_ENABLED must be a boolean")
    elif "rate_limiting_enabled" in config["server"]:
        cfg_rate = config["server"]["rate_limiting_enabled"]
        if not isinstance(cfg_rate, bool):
            raise ConfigError("server.rate_limiting_enabled must be a boolean")
        rate_limit_enabled = cfg_rate
    else:
        # Automatically enforce SlowAPI limits whenever a deployment is exposed
        # (demo mode, authentication/identity enabled, or public share origin set).
        rate_limit_enabled = bool(demo_mode or auth_required or share_origin)
    options = {
        "already_donated": str(env.get("ALREADY_DONATED", "false")).lower() in {"true", "1", "yes"},
        "rate_limit_enabled": rate_limit_enabled,
        "upload_max_image_mb": env_int("UPLOAD_MAX_IMAGE_MB", 10),
        "upload_max_audio_mb": env_int("UPLOAD_MAX_AUDIO_MB", 50),
        "upload_max_video_mb": env_int("UPLOAD_MAX_VIDEO_MB", 100),
        "upload_max_pdf_mb": env_int("UPLOAD_MAX_PDF_MB", 20),
        "upload_max_note_mb": env_int("UPLOAD_MAX_NOTE_MB", 10),
        "archive_max_folder_mb": env_int("ARCHIVE_MAX_FOLDER_MB", 500),
        "autosave_delay_ms": max(250, min(60000, autosave_raw)),
        "default_theme": theme_raw or "light",
        "share_public_origin": share_origin,
        "share_public_origin_raw": share_raw,
    }
    return ConfigSnapshot(
        _values=_freeze(config),
        config_path=config_path,
        version_path=version_path,
        project_id=str(config["story"]["project_id"]),
        demo_mode=demo_mode,
        options=_freeze(options),
    )


def startup_file(filename: str, env_var: str | None = None) -> Path | None:
    """Compatibility path resolver used by older imports."""

    return _startup_file(
        filename,
        env_var,
        source_root=resource_root(),
        cwd=Path.cwd(),
        environ=os.environ,
    )
