"""Per-plugin Python environment (offline dependency isolation).

Each installed plugin gets its own venv under ``<plugins_dir>/data/<id>/venv``. Wheels
shipped in the package are installed with ``--no-index`` so installation never reaches
the network. Only the plugin's own ``site-packages`` is added to the worker's path; the
app's environment stays separate.
"""

from __future__ import annotations

import os
import subprocess
import sys
import venv
from pathlib import Path

INSTALL_TIMEOUT_SECONDS = 180


class PluginEnvironmentError(RuntimeError):
    pass


def _venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def ensure_plugin_environment(package_dir: Path, data_dir: Path) -> tuple[Path, ...]:
    """Create the plugin venv if needed and install bundled wheels offline."""
    venv_dir = data_dir / "venv"
    if not _venv_python(venv_dir).is_file():
        data_dir.mkdir(parents=True, exist_ok=True)
        builder = venv.EnvBuilder(with_pip=True, symlinks=os.name != "nt", clear=True)
        try:
            builder.create(venv_dir)
        except Exception as exc:  # noqa: BLE001 - reported as an install failure
            raise PluginEnvironmentError(f"无法为插件创建 venv：{exc}") from exc

    wheels_dir = package_dir / "wheels"
    wheels = sorted(wheels_dir.glob("*.whl")) if wheels_dir.is_dir() else []
    if wheels:
        command = [
            str(_venv_python(venv_dir)),
            "-m", "pip", "install",
            "--no-index",
            "--find-links", str(wheels_dir),
            "--disable-pip-version-check",
            "--no-input",
            *[str(wheel) for wheel in wheels],
        ]
        try:
            completed = subprocess.run(
                command,
                cwd=str(package_dir),
                env={**os.environ, "PIP_NO_INDEX": "1", "PYTHONIOENCODING": "utf-8"},
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=INSTALL_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PluginEnvironmentError(f"安装插件依赖失败：{exc}") from exc
        if completed.returncode != 0:
            tail = (completed.stderr or completed.stdout or "").strip().splitlines()[-5:]
            raise PluginEnvironmentError(
                "插件依赖安装失败（离线 wheels 不完整？）：" + " / ".join(tail)
            )

    candidates = [
        *venv_dir.glob("lib/python*/site-packages"),
        *venv_dir.glob("Lib/site-packages"),
    ]
    return tuple(path for path in candidates if path.is_dir())


def remove_plugin_environment(data_dir: Path) -> None:
    import shutil

    shutil.rmtree(data_dir / "venv", ignore_errors=True)


# Kept for callers that need the interpreter the venv was built with.
def environment_interpreter() -> str:
    return sys.executable
