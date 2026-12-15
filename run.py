#!/usr/bin/env python3
"""
Quick start script for Yanxu Story
Run this to start the application without Docker
"""

import sys
import os
import subprocess
from pathlib import Path

try:
    import colorama
    colorama.just_fix_windows_console()
except ImportError:
    colorama = None

def get_port():
    """Get port from: 1) PORT env var, 2) config.yaml, 3) default 8000."""
    if os.getenv("PORT"):
        return os.getenv("PORT")
    config_path = Path("config.yaml")
    if config_path.exists():
        try:
            import yaml
            with open(config_path, 'r', encoding='utf-8') as f:
                cfg = yaml.safe_load(f) or {}
                return str(cfg.get('server', {}).get('port', 8000))
        except Exception:
            pass
    return "8000"


def get_host():
    """Get the bind host from STORYIDE_HOST, config.yaml, or localhost."""
    if os.getenv("STORYIDE_HOST", "").strip():
        return os.getenv("STORYIDE_HOST").strip()
    config_path = Path("config.yaml")
    if config_path.exists():
        try:
            import yaml
            with open(config_path, 'r', encoding='utf-8') as f:
                cfg = yaml.safe_load(f) or {}
                return str(cfg.get('server', {}).get('host', '127.0.0.1')).strip() or '127.0.0.1'
        except Exception:
            pass
    return "127.0.0.1"


def ensure_frontend_assets():
    """Download frontend/vendor/ on first start, so `python run.py` just works.

    Not fatal on failure: only the web UI needs these, the API and MCP do not.
    """
    script = Path(__file__).parent / "scripts" / "vendor_assets.py"
    if not script.exists():
        return

    already_present = subprocess.call(
        [sys.executable, str(script), "--check"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) == 0
    if already_present:
        return

    # flush: the subprocess writes to the same stdout right after this
    print("Downloading frontend libraries...", flush=True)
    if subprocess.call([sys.executable, str(script)]) != 0:
        print("WARNING: frontend libraries could not be downloaded.")
        print("         The web UI will not load until you run:")
        print("         python scripts/vendor_assets.py")


def main():
    try:
        import fastapi  # noqa: F401
        import uvicorn  # noqa: F401
    except ImportError:
        print("Installing dependencies...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"])

    ensure_frontend_assets()

    host = get_host()
    port = get_port()
    display_host = "localhost" if host in {"127.0.0.1", "::1"} else host
    print(f"📝 Yanxu Story → http://{display_host}:{port}  (Ctrl+C to stop)")
    print()

    subprocess.call([
        sys.executable, "-m", "uvicorn",
        "backend.main:app",
        "--reload",
        # Plugin installs/uninstalls create and delete thousands of .py files under
        # plugins/ (venvs), and note saves touch data/. Neither is application code;
        # reloading on them restarts the live workspace for no reason.
        "--reload-exclude", "plugins",
        "--reload-exclude", "data",
        "--host", host,
        "--port", port,
        "--timeout-graceful-shutdown", "2"
    ])

if __name__ == "__main__":
    main()
