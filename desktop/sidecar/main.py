"""Frozen entry point for the Yanxu Story desktop sidecar.

The desktop main process launches this in place of `uvicorn backend.main:app`
so the packaged app can run without a system Python. It is deliberately tiny:
the one FastAPI app, one bind address, and the same graceful-shutdown contract
Docker uses (`SIGTERM` → stop accepting, wait for in-flight work).

Everything about *where data lives* arrives through the environment
(`NOTES_DIR`, `PLUGINS_DIR`, `STORYIDE_CONFIG_FILE`, `STORYIDE_RESOURCE_ROOT`),
so the process working directory never decides which vault is opened.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _resource_root() -> Path:
    override = str(os.environ.get("STORYIDE_RESOURCE_ROOT", "")).strip()
    if override:
        return Path(override).expanduser().resolve()
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        return Path(str(frozen)).resolve()
    return Path(__file__).resolve().parents[2]


def main() -> int:
    if len(sys.argv) >= 2 and sys.argv[1] == "--plugin-worker":
        from backend.plugin_sandbox.worker import main as plugin_worker_main

        return int(plugin_worker_main(sys.argv[2:]))

    host = str(os.environ.get("STORYIDE_HOST", "127.0.0.1")).strip() or "127.0.0.1"
    if host not in {"127.0.0.1", "localhost", "::1"}:
        sys.stderr.write(f"refusing non-loopback host: {host}\n")
        return 2
    try:
        port = int(str(os.environ.get("PORT", "8000")))
    except ValueError:
        sys.stderr.write("PORT must be an integer\n")
        return 2

    root = _resource_root()
    if not (root / "frontend" / "dist" / "index.html").is_file():
        sys.stderr.write(f"frontend build missing under {root / 'frontend' / 'dist'}\n")
        return 3

    import uvicorn

    from backend.main import app

    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info",
        access_log=False,
        timeout_graceful_shutdown=5,
        # The desktop shell owns reload/workers; a sidecar must be one process.
        reload=False,
        workers=1,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
