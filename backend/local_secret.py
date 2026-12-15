"""A stable, local-only session secret when the deployment did not configure one.

The session cookie is signed with this value. Generating a fresh secret on every process
start silently logs the author out on any restart (including a dev reload triggered by an
unrelated file under the workspace). Local-only and identity deployments have no explicit
``authentication.secret_key`` today, so persist one under the user config directory with
0600 permissions instead.
"""

from __future__ import annotations

import logging
import os
import secrets
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger("uvicorn.error")

MIN_SECRET_LENGTH = 32


def default_secret_path() -> Path:
    override = os.environ.get("STORYIDE_SESSION_SECRET_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "yanxu-story" / "session-secret"


def local_session_secret(config: dict[str, Any] | None = None) -> str:
    """Return the configured secret or a persisted local one.

    A read-only home directory falls back to an ephemeral value (sessions then do not
    survive restarts), because refusing to boot a local-only app would be worse.
    """

    configured = str(((config or {}).get("authentication") or {}).get("secret_key") or "").strip()
    if configured:
        return configured

    path = default_secret_path()
    try:
        if path.is_file():
            existing = path.read_text(encoding="utf-8").strip()
            if len(existing) >= MIN_SECRET_LENGTH:
                return existing
        secret = secrets.token_urlsafe(32)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(secret + "\n", encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        logger.info("Generated a local session secret at %s", path)
        return secret
    except OSError as exc:
        logger.warning(
            "Could not persist a local session secret (%s); sessions will not survive restarts",
            exc,
        )
        return secrets.token_urlsafe(32)
