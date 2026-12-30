#!/usr/bin/env python3
"""Build the frozen Python sidecar for the Electron desktop app.

Run it with the interpreter that should be *bundled*: on macOS an arm64 build
needs an arm64 interpreter, an x64 build needs an x64 one. PyInstaller cannot
cross-compile, so the architecture of this process is the architecture of the
output, and the script records it instead of pretending otherwise.

    .venv/bin/python desktop/scripts/build-sidecar.py

Output: ``desktop/resources/sidecar/`` (onedir) with
``desktop/resources/sidecar/yanxu-sidecar`` and its ``_internal/`` resources.
That directory is a build artifact: it is not committed and it never contains a
vault, credentials, or model weights.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DESKTOP_ROOT = REPO_ROOT / "desktop"
SPEC_PATH = DESKTOP_ROOT / "sidecar" / "yanxu-sidecar.spec"
DEFAULT_OUTPUT = DESKTOP_ROOT / "resources"
WORK_PATH = DESKTOP_ROOT / "build" / "sidecar"


def _fail(message: str) -> "NoReturn":  # noqa: F821 - py3.8+ string annotation
    sys.stderr.write(f"build-sidecar: {message}\n")
    raise SystemExit(1)


def _check_frontend() -> Path:
    dist = REPO_ROOT / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        _fail("frontend/dist/index.html missing; run `npm --prefix frontend run build` first")
    # The public share page and print preview need the offline browser libraries;
    # a package without them is a broken install, not a smaller one.
    if not (dist / "vendor" / "MANIFEST.json").is_file():
        _fail(
            "frontend/dist/vendor is missing; run `python scripts/vendor_assets.py` "
            "before `npm --prefix frontend run build`"
        )
    return dist


def _check_pyinstaller() -> None:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        _fail(
            "PyInstaller is not installed for this interpreter; run "
            "`python -m pip install -r desktop/requirements-sidecar.txt`"
        )


def _probe_native_rag() -> dict[str, object]:
    ext_loading = hasattr(sqlite3.Connection, "enable_load_extension")
    installed = importlib.util.find_spec("sqlite_vec") is not None
    version: str | None = None
    if installed:
        try:
            version = importlib.metadata.version("sqlite-vec")
        except importlib.metadata.PackageNotFoundError:
            version = None
    return {
        "backend": "sqlite-vec" if (ext_loading and installed) else "python",
        "sqlite_vec_installed": installed,
        "sqlite_vec_version": version,
        "sqlite_extension_loading": ext_loading,
        "sqlite_version": sqlite3.sqlite_version,
    }


def _write_build_info(output: Path, *, version: str, native_rag: dict[str, object]) -> None:
    info = {
        "schema": 1,
        "app_version": version,
        "python": platform.python_version(),
        "machine": platform.machine(),
        "platform": platform.system().lower(),
        "frozen": True,
        "native_rag": native_rag,
        "entry": "desktop/sidecar/main.py",
        "contents": "_internal",
        "includes": [
            "backend",
            "yanxu_harness",
            "frontend/dist",
            "themes",
            "locales",
            "skills",
            "config.yaml",
            "VERSION",
        ],
        "excludes": [
            "data/",
            "plugins/",
            "vaults",
            "provider credentials",
            "model weights",
            ".src-digest.json",
            "direct_url.json",
            "docs/licenses/README.md",
            "docs/licenses/historical/",
            "skills/**/tests/",
            "__pycache__/",
        ],
    }
    (output / "build-info.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="distpath for the sidecar")
    parser.add_argument("--clean", action="store_true", help="remove the previous sidecar first")
    parser.add_argument(
        "--require-native-rag",
        action="store_true",
        help="fail if this interpreter cannot bundle and load sqlite-vec native acceleration",
    )
    args = parser.parse_args()

    _check_frontend()
    _check_pyinstaller()
    native_rag = _probe_native_rag()
    if args.require_native_rag and native_rag["backend"] != "sqlite-vec":
        _fail(
            "native sqlite-vec acceleration required but unavailable in this interpreter "
            f"(installed={native_rag['sqlite_vec_installed']}, "
            f"extension_loading={native_rag['sqlite_extension_loading']}, "
            f"sqlite={native_rag['sqlite_version']})"
        )

    version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    target = output / "sidecar"
    if args.clean or target.exists():
        shutil.rmtree(target, ignore_errors=True)

    env = {**os.environ, "YANXU_REPO_ROOT": str(REPO_ROOT)}
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        str(SPEC_PATH),
        "--noconfirm",
        "--clean",
        "--distpath",
        str(output),
        "--workpath",
        str(WORK_PATH),
    ]
    print(f"build-sidecar: machine={platform.machine()} python={platform.python_version()}")
    print("build-sidecar:", " ".join(command), flush=True)
    completed = subprocess.run(command, cwd=REPO_ROOT, env=env, check=False)
    if completed.returncode != 0:
        _fail(f"PyInstaller failed with exit code {completed.returncode}")

    executable = target / ("yanxu-sidecar.exe" if os.name == "nt" else "yanxu-sidecar")
    if not executable.is_file():
        _fail(f"expected executable missing: {executable}")
    if not (target / "_internal" / "frontend" / "dist" / "index.html").is_file():
        _fail(f"packaged UI missing under {target / '_internal' / 'frontend' / 'dist'}")

    _write_build_info(target, version=version, native_rag=native_rag)
    print(f"build-sidecar: ok -> {executable}")
    print(f"build-sidecar: resources -> {target / '_internal'}")
    print(f"build-sidecar: native_rag -> {native_rag['backend']} (version={native_rag['sqlite_vec_version']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
