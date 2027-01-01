"""OS-level confinement for plugin subprocesses.

The rule is: if the platform cannot establish confinement, the plugin does not run.
There is no silent fallback to an unsandboxed subprocess — a "sandbox" that only
promises good behaviour is worse than no sandbox, because the UI would claim isolation.

macOS uses sandbox-exec, Linux uses bwrap, and Windows requires a native
AppContainer launch. A Windows plan is deliberately not a Popen argv.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import os
import shutil
import sys
from pathlib import Path

READ_ONLY_ROOTS = ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/lib32", "/etc/ssl", "/etc/hosts", "/etc/resolv.conf", "/etc/nsswitch.conf", "/etc/ld.so.cache")


class SandboxUnavailable(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _app_read_roots() -> list[Path]:
    raw_roots = {Path(sys.prefix), Path(sys.base_prefix), Path(sys.executable).parent}
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        raw_roots.add(Path(str(meipass)))
    roots: set[Path] = set()
    for root in raw_roots:
        if not root.exists():
            continue
        roots.add(root.resolve())
        # Retain unresolved interpreter symlink roots (e.g. uv `cpython-3.12-*`
        # or Homebrew `python@3.12` directory symlinks) so macOS sandbox-exec
        # can traverse them during execvp() without opening parent user dirs.
        roots.add(root)
    return sorted(roots)


def _escape_profile(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _darwin_profile(*, package_dir: Path, storage_dir: Path, worker_path: Path, permissions: set[str], site_packages: tuple[Path, ...] = (), notes_read_dir: Path | None = None) -> str:
    """Deny-by-default profile that still lets Python start.

    Reads are allowed broadly at the system level, then the user's home, external
    volumes and /private/var/folders are denied; the interpreter, app runtime, package
    and private storage are re-allowed (a specific allow wins over the broad deny).
    That keeps ``~/Documents`` and other projects unreadable while Python can still
    load its standard library and FastAPI from the app's own environment.
    """
    reallow_paths = [
        package_dir,
        storage_dir,
        *([worker_path.parent] if worker_path.parent.exists() else []),
        *site_packages,
        *(_app_read_roots()),
    ]
    read_paths = [
        *reallow_paths,
        *([notes_read_dir] if notes_read_dir else []),
    ]
    deny_paths = ["/Users", "/Volumes", "/private/var/root", "/private/var/folders"]
    lines = [
        "(version 1)",
        "(deny default)",
        "(allow process*)",
        "(allow sysctl-read)",
        "(allow file-read*)",
        "(deny file-read* " + " ".join(f'(subpath "{_escape_profile(p)}")' for p in deny_paths) + ")",
        "(allow file-read* " + " ".join(f'(subpath "{_escape_profile(str(p))}")' for p in read_paths) + ")",
    ]
    if notes_read_dir is not None:
        # Default project notes_root == vault_root: block .storyide (databases, auth
        # sessions, other projects) even when notes:read is granted, then re-allow the
        # plugin's own package/storage/site_packages in case plugins_dir sits inside it.
        storyide_dir = notes_read_dir / ".storyide"
        lines.append(f'(deny file-read* (subpath "{_escape_profile(str(storyide_dir))}"))')
        lines.append(
            "(allow file-read* "
            + " ".join(f'(subpath "{_escape_profile(str(p))}")' for p in reallow_paths)
            + ")"
        )
    lines.extend([
        f'(allow file-write* (subpath "{_escape_profile(str(storage_dir))}"))',
        '(allow file-write* (literal "/dev/null"))',
    ])
    if "network" in permissions:
        lines.append("(allow network-outbound)")
        # Prevent plugins with outbound network permission from reaching the local
        # Yanxu API on localhost. macOS SBPL only accepts "*" or "localhost" in
        # `(remote ip "...")` — IP literals cause sandbox-exec to exit 65.
        lines.append('(deny network-outbound (remote ip "localhost:*"))')
    return "\n".join(lines)


def _sandbox_exec(python: str, args: list[str], *, package_dir: Path, storage_dir: Path, worker_path: Path, permissions: set[str], site_packages: tuple[Path, ...] = (), notes_read_dir: Path | None = None) -> list[str]:
    executable = shutil.which("sandbox-exec")
    if not executable:
        raise SandboxUnavailable("sandbox_unavailable", "macOS sandbox-exec 不可用，拒绝运行插件")
    profile = _darwin_profile(package_dir=package_dir, storage_dir=storage_dir, worker_path=worker_path, permissions=permissions, site_packages=site_packages, notes_read_dir=notes_read_dir)
    return [executable, "-p", profile, "--", python, *args]


def _bwrap(python: str, args: list[str], *, package_dir: Path, storage_dir: Path, worker_path: Path, permissions: set[str], site_packages: tuple[Path, ...] = (), notes_read_dir: Path | None = None) -> list[str]:
    executable = shutil.which("bwrap")
    if not executable:
        raise SandboxUnavailable(
            "sandbox_unavailable",
            "没有找到 bubblewrap（bwrap），无法在 Linux 上隔离插件；请安装 bwrap 后再试",
        )
    command = [
        executable,
        "--die-with-parent",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--new-session",
        "--proc", "/proc",
        "--dev", "/dev",
        "--chdir", str(package_dir),
    ]
    # bwrap uses a user namespace for an unprivileged caller; without it, creating
    # the network namespace fails on ``loopback: RTM_NEWADDR`` (measured 2026-12-14
    # inside a Linux container as uid 1000).
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        command.append("--unshare-user")
    if "network" not in permissions:
        command.append("--unshare-net")
    for root in READ_ONLY_ROOTS:
        if Path(root).exists():
            command += ["--ro-bind", root, root]
    for root in _app_read_roots():
        command += ["--ro-bind", str(root), str(root)]
    if notes_read_dir is not None:
        command += ["--ro-bind", str(notes_read_dir), str(notes_read_dir)]
        storyide_dir = notes_read_dir / ".storyide"
        if storyide_dir.exists():
            command += ["--tmpfs", str(storyide_dir)]
    for root in site_packages:
        command += ["--ro-bind", str(root), str(root)]
    if worker_path.parent.exists():
        command += ["--ro-bind", str(worker_path.parent), str(worker_path.parent)]
    command += [
        "--ro-bind", str(package_dir), str(package_dir),
        "--bind", str(storage_dir), str(storage_dir),
        "--",
        python, *args,
    ]
    return command


@dataclass(frozen=True)
class WindowsLaunch:
    frozen: bool


@lru_cache(maxsize=1)
def _windows_issue() -> str | None:
    try:
        from .windows_appcontainer import probe

        probe()
        return None
    except (OSError, ImportError, AttributeError, ValueError) as exc:
        return f"Windows 无法建立 AppContainer 隔离，暂时不能运行 Python 插件。{exc}"


def sandbox_availability() -> dict[str, object]:
    """Return whether OS-level plugin confinement is available on this host."""
    if sys.platform == "darwin":
        if shutil.which("sandbox-exec"):
            return {"sandbox_available": True, "sandbox_unavailable_reason": None}
        return {
            "sandbox_available": False,
            "sandbox_unavailable_reason": "macOS sandbox-exec 不可用，拒绝运行插件",
        }
    if sys.platform.startswith("linux"):
        if shutil.which("bwrap"):
            return {"sandbox_available": True, "sandbox_unavailable_reason": None}
        return {
            "sandbox_available": False,
            "sandbox_unavailable_reason": "没有找到 bubblewrap（bwrap），无法在 Linux 上隔离插件；请安装 bwrap 后再试",
        }
    if sys.platform == "win32" or os.name == "nt":
        reason = _windows_issue()
        return {"sandbox_available": reason is None, "sandbox_unavailable_reason": reason}
    return {
        "sandbox_available": False,
        "sandbox_unavailable_reason": f"当前平台 {sys.platform} 没有可用的插件隔离机制",
    }


def require_runtime(*, declarative: bool) -> None:
    """Check the signed manifest before changing trust, switches or the environment."""
    if declarative:
        return
    status = sandbox_availability()
    if status.get("sandbox_available") is not True:
        raise SandboxUnavailable(
            "sandbox_unavailable",
            str(status.get("sandbox_unavailable_reason") or "无法安全运行 Python 插件。"),
        )


def build_launch(
    *,
    python: str,
    worker_path: Path,
    package_dir: Path,
    storage_dir: Path,
    permissions: tuple[str, ...] | set[str],
    site_packages: tuple[Path, ...] = (),
    notes_read_dir: Path | None = None,
    frozen: bool | None = None,
) -> list[str] | WindowsLaunch:
    """Return the platform launch plan, or raise if confinement cannot be built."""
    package_dir = package_dir.resolve()
    storage_dir = storage_dir.resolve()
    if notes_read_dir is not None:
        notes_read_dir = notes_read_dir.resolve()
    granted = set(permissions)
    is_frozen = bool(getattr(sys, "frozen", False) if frozen is None else frozen)
    worker_entry = (
        ["--plugin-worker"]
        if is_frozen
        else ["-s", "-u", str(worker_path.resolve())]
    )
    args = [
        *worker_entry,
        "--package", str(package_dir),
        "--storage", str(storage_dir),
        *[arg for site in site_packages for arg in ("--site", str(site))],
    ]
    if sys.platform == "darwin":
        return _sandbox_exec(python, args, package_dir=package_dir, storage_dir=storage_dir, worker_path=worker_path, permissions=granted, site_packages=tuple(site_packages), notes_read_dir=notes_read_dir)
    if sys.platform.startswith("linux"):
        return _bwrap(python, args, package_dir=package_dir, storage_dir=storage_dir, worker_path=worker_path, permissions=granted, site_packages=tuple(site_packages), notes_read_dir=notes_read_dir)
    if sys.platform == "win32" or os.name == "nt":
        if reason := _windows_issue():
            raise SandboxUnavailable("windows_appcontainer_unavailable", reason)
        return WindowsLaunch(is_frozen)
    raise SandboxUnavailable(
        "sandbox_unavailable", f"当前平台 {sys.platform} 没有可用的插件隔离机制"
    )
