"""Per-plugin Python environment (offline dependency isolation).

Each installed plugin gets its own venv under ``<plugins_dir>/data/<id>/venv``. Wheels
shipped in the package are installed with ``--no-index`` so installation never reaches
the network. Only the plugin's own ``site-packages`` is added to the worker's path; the
app's environment stays separate.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import venv
import zipfile
from email.parser import Parser
from pathlib import Path, PurePosixPath

INSTALL_TIMEOUT_SECONDS = 180


class PluginEnvironmentError(RuntimeError):
    pass


def _venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def site_packages_for(data_dir: Path) -> tuple[Path, ...]:
    """Return all installed dependency directories for a plugin."""
    venv_dir = data_dir / "venv"
    candidates = [
        *venv_dir.glob("lib/python*/site-packages"),
        *venv_dir.glob("Lib/site-packages"),
        data_dir / "site-packages",
    ]
    return tuple(path.resolve() for path in candidates if path.is_dir())


def _install_frozen_wheels(wheels: list[Path], target_dir: Path) -> tuple[Path, ...]:
    """Install pure-Python wheels offline without invoking a separate Python/pip binary."""
    staging = target_dir.with_name(f"{target_dir.name}.tmp")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    try:
        for wheel in wheels:
            try:
                with zipfile.ZipFile(wheel, "r") as archive:
                    infos = archive.infolist()
                    wheel_metas = [
                        info for info in infos if PurePosixPath(info.filename).name == "WHEEL"
                        and PurePosixPath(info.filename).parts[0].endswith(".dist-info")
                    ]
                    if not wheel_metas:
                        raise PluginEnvironmentError(f"插件依赖轮子缺少 WHEEL 元数据：{wheel.name}")
                    parsed = Parser().parsestr(archive.read(wheel_metas[0]).decode("utf-8"))
                    purelib = str(parsed.get("Root-Is-Purelib") or "").strip().lower() == "true"
                    tags = [str(tag).strip() for tag in parsed.get_all("Tag") or ()]
                    if not purelib or not any(tag.endswith("-none-any") for tag in tags):
                        raise PluginEnvironmentError(
                            f"冻结桌面版暂不支持非纯 Python 插件依赖：{wheel.name}"
                        )
                    for info in infos:
                        rel = PurePosixPath(info.filename)
                        if rel.is_absolute() or ".." in rel.parts or info.is_dir():
                            if rel.is_absolute() or ".." in rel.parts:
                                raise PluginEnvironmentError(f"插件依赖轮子路径非法：{info.filename}")
                            continue
                        destination = (staging / Path(*rel.parts)).resolve()
                        if staging.resolve() not in destination.parents:
                            raise PluginEnvironmentError(f"插件依赖轮子路径越界：{info.filename}")
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        with archive.open(info, "r") as src, destination.open("wb") as dst:
                            shutil.copyfileobj(src, dst)
            except PluginEnvironmentError:
                raise
            except (OSError, zipfile.BadZipFile, UnicodeError) as exc:
                raise PluginEnvironmentError(f"插件依赖轮子无法读取：{wheel.name} ({exc})") from exc
        shutil.rmtree(target_dir, ignore_errors=True)
        staging.replace(target_dir)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return (target_dir.resolve(),)


def ensure_plugin_environment(package_dir: Path, data_dir: Path) -> tuple[Path, ...]:
    """Create the plugin venv if needed and install bundled wheels offline."""
    wheels_dir = package_dir / "wheels"
    wheels = sorted(wheels_dir.glob("*.whl")) if wheels_dir.is_dir() else []

    if getattr(sys, "frozen", False):
        if not wheels:
            return ()
        return _install_frozen_wheels(wheels, data_dir / "site-packages")

    venv_dir = data_dir / "venv"
    if not _venv_python(venv_dir).is_file():
        data_dir.mkdir(parents=True, exist_ok=True)
        builder = venv.EnvBuilder(with_pip=True, symlinks=os.name != "nt", clear=True)
        try:
            builder.create(venv_dir)
        except Exception as exc:  # noqa: BLE001 - reported as an install failure
            raise PluginEnvironmentError(f"无法为插件创建 venv：{exc}") from exc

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

    return site_packages_for(data_dir)


def remove_plugin_environment(data_dir: Path) -> None:
    import shutil

    shutil.rmtree(data_dir / "venv", ignore_errors=True)


# Kept for callers that need the interpreter the venv was built with.
def environment_interpreter() -> str:
    return sys.executable
