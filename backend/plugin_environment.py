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

from .path_safety import has_link_below, portable_member

INSTALL_TIMEOUT_SECONDS = 180
MAX_WHEEL_UNCOMPRESSED_BYTES = 80 * 1024 * 1024
_COPY_CHUNK_BYTES = 64 * 1024
_ENV_ALLOWLIST = ("PATH", "SYSTEMROOT", "COMSPEC", "WINDIR", "TEMP", "TMP", "TMPDIR", "HOME")


def _minimal_pip_env() -> dict[str, str]:
    env = {key: os.environ[key] for key in _ENV_ALLOWLIST if key in os.environ}
    env.update(
        {
            "PIP_NO_INDEX": "1",
            "PIP_CONFIG_FILE": os.devnull,
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONNOUSERSITE": "1",
        }
    )
    return env


def _validate_wheel_archive(wheel: Path, *, max_total_bytes: int, running_total: int = 0) -> int:
    """Validate wheel archive members before installation (blocks traversal, symlinks, .pth, zip bombs)."""
    total = running_total
    try:
        with zipfile.ZipFile(wheel, "r") as archive:
            names = set()
            for info in archive.infolist():
                rel = PurePosixPath(info.filename)
                member = info.filename.removesuffix("/")
                if (not portable_member(member) or info.orig_filename != info.filename
                        or member.casefold() in names):
                    raise PluginEnvironmentError(f"插件依赖轮子路径非法：{info.filename}")
                names.add(member.casefold())
                if info.is_dir():
                    continue
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise PluginEnvironmentError(f"插件依赖轮子不允许符号链接：{info.filename}")
                if rel.suffix.lower() == ".pth" or rel.stem.casefold() in {"sitecustomize", "usercustomize"}:
                    raise PluginEnvironmentError(f"插件依赖不允许自动加载文件：{info.filename}")
                total += max(0, int(info.file_size))
                if total > max_total_bytes:
                    raise PluginEnvironmentError(f"插件依赖轮子解压总体积超过上限：{wheel.name}")
                if rel.name.casefold() == "metadata" and rel.parent.name.endswith(".dist-info"):
                    fields = Parser().parsestr(archive.read(info).decode("utf-8"), headersonly=True)
                    if any("@" in value for value in fields.get_all("Requires-Dist", [])):
                        raise PluginEnvironmentError("插件依赖仅支持离线 wheels，不能引用外部地址。")
    except PluginEnvironmentError:
        raise
    except (OSError, zipfile.BadZipFile, UnicodeError, RuntimeError) as exc:
        raise PluginEnvironmentError(f"插件依赖轮子无法读取：{wheel.name} ({exc})") from exc
    return total


class PluginEnvironmentError(RuntimeError):
    pass


def _venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def site_packages_for(data_dir: Path) -> tuple[Path, ...]:
    """Return all installed dependency directories for a plugin."""
    venv_dir = data_dir / "venv"
    if has_link_below(data_dir.parent.parent, venv_dir):
        raise PluginEnvironmentError("插件依赖目录不能使用链接。")
    candidates = [
        *venv_dir.glob("lib/python*/site-packages"),
        *venv_dir.glob("Lib/site-packages"),
        data_dir / "site-packages",
    ]
    if any(has_link_below(data_dir, path) for path in candidates):
        raise PluginEnvironmentError("插件依赖目录不能使用链接。")
    return tuple(path.resolve() for path in candidates if path.is_dir())


def _install_frozen_wheels(wheels: list[Path], target_dir: Path) -> tuple[Path, ...]:
    """Install pure-Python wheels offline without invoking a separate Python/pip binary."""
    staging = target_dir.with_name(f"{target_dir.name}.tmp")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    total_written = 0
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
                        if rel.is_absolute() or ".." in rel.parts:
                            raise PluginEnvironmentError(f"插件依赖轮子路径非法：{info.filename}")
                        if info.is_dir():
                            continue
                        mode = (info.external_attr >> 16) & 0o170000
                        if mode == 0o120000:
                            raise PluginEnvironmentError(f"插件依赖轮子不允许符号链接：{info.filename}")
                        if rel.suffix.lower() == ".pth":
                            raise PluginEnvironmentError(f"插件依赖轮子不允许 .pth 文件：{info.filename}")
                        destination = (staging / Path(*rel.parts)).resolve()
                        if staging.resolve() not in destination.parents:
                            raise PluginEnvironmentError(f"插件依赖轮子路径越界：{info.filename}")
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        with archive.open(info, "r") as src, destination.open("wb") as dst:
                            while True:
                                chunk = src.read(_COPY_CHUNK_BYTES)
                                if not chunk:
                                    break
                                total_written += len(chunk)
                                if total_written > MAX_WHEEL_UNCOMPRESSED_BYTES:
                                    raise PluginEnvironmentError(f"插件依赖轮子解压总体积超过上限：{wheel.name}")
                                dst.write(chunk)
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

    if not wheels:
        return ()
    running_total = 0
    for wheel in wheels:
        running_total = _validate_wheel_archive(
            wheel, max_total_bytes=MAX_WHEEL_UNCOMPRESSED_BYTES, running_total=running_total,
        )
    if getattr(sys, "frozen", False):
        return _install_frozen_wheels(wheels, data_dir / "site-packages")

    venv_dir = data_dir / "venv"
    if not _venv_python(venv_dir).is_file():
        data_dir.mkdir(parents=True, exist_ok=True)
        builder = venv.EnvBuilder(with_pip=True, symlinks=os.name != "nt", clear=True)
        try:
            builder.create(venv_dir)
        except Exception as exc:  # noqa: BLE001 - reported as an install failure
            raise PluginEnvironmentError(f"无法为插件创建 venv：{exc}") from exc

    command = [
        str(_venv_python(venv_dir)),
        "-I", "-m", "pip", "install",
        "--no-index",
        "--only-binary=:all:",
        "--no-build-isolation",
        "--find-links", str(wheels_dir),
        "--disable-pip-version-check",
        "--no-input",
        *[str(wheel) for wheel in wheels],
    ]
    try:
        completed = subprocess.run(
            command,
            cwd=str(venv_dir),
            env=_minimal_pip_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=INSTALL_TIMEOUT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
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
