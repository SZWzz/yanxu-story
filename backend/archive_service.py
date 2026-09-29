"""Temporary-file lifecycle for vault archive downloads."""

from __future__ import annotations

import logging
import errno
import os
import tempfile
import time
from pathlib import Path

logger = logging.getLogger("uvicorn.error")

ARCHIVE_TEMP_PREFIX = "storyide-archive-"
LEGACY_ARCHIVE_TEMP_PREFIX = "notediscovery-archive-"

# Already-compressed formats do not benefit from deflating a second time.
STORED_ARCHIVE_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif",
    ".mp3", ".m4a", ".ogg", ".oga", ".opus", ".flac",
    ".mp4", ".webm", ".mov", ".mkv", ".avi",
    ".pdf", ".zip", ".gz", ".bz2", ".xz", ".7z", ".rar",
}


def create_archive_temp_file() -> Path:
    """Reserve a disk-backed archive path for one download response."""

    handle = tempfile.NamedTemporaryFile(
        prefix=f"{ARCHIVE_TEMP_PREFIX}{os.getpid()}-",
        suffix=".zip",
        delete=False,
    )
    handle.close()
    return Path(handle.name)


def _archive_owner_pid(path: Path, prefix: str) -> int | None:
    suffix = path.name[len(prefix):].split("-", 1)[0]
    return int(suffix) if suffix.isdigit() and int(suffix) > 0 else None


def _process_is_running(pid: int) -> bool:
    """Return false only when the OS confirms that the archive owner is gone."""

    if os.name == "nt":
        # os.kill(pid, 0) can terminate a process on Windows. Query its process
        # handle instead; any uncertain result is treated as live to avoid deleting
        # a file that might still be serving a response.
        try:
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            open_process = kernel32.OpenProcess
            open_process.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
            open_process.restype = ctypes.c_void_p
            get_exit_code = kernel32.GetExitCodeProcess
            get_exit_code.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
            get_exit_code.restype = ctypes.c_int
            close_handle = kernel32.CloseHandle
            close_handle.argtypes = (ctypes.c_void_p,)
            close_handle.restype = ctypes.c_int

            handle = open_process(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return ctypes.get_last_error() not in {87, 1168}  # invalid parameter / not found
            try:
                exit_code = ctypes.c_ulong()
                if not get_exit_code(handle, ctypes.byref(exit_code)):
                    return True
                return exit_code.value == 259  # STILL_ACTIVE
            finally:
                close_handle(handle)
        except Exception:
            return True

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError as exc:
        return exc.errno != errno.ESRCH
    return True


def sweep_stale_archives(
    *,
    temp_directory: str | Path | None = None,
    current_time: float | None = None,
    max_age_seconds: float = 3600,
) -> None:
    """Remove abandoned archive files after their download window has elapsed."""

    root = Path(temp_directory) if temp_directory is not None else Path(tempfile.gettempdir())
    now = time.time() if current_time is None else float(current_time)
    cutoff = now - max_age_seconds
    for archive_prefix in (ARCHIVE_TEMP_PREFIX, LEGACY_ARCHIVE_TEMP_PREFIX):
        for stale in root.glob(f"{archive_prefix}*.zip"):
            try:
                if stale.stat().st_mtime >= cutoff:
                    continue
                owner_pid = _archive_owner_pid(stale, archive_prefix)
                if owner_pid is not None and _process_is_running(owner_pid):
                    continue
                stale.unlink()
                logger.info("Removed stale archive %s", stale.name)
            except OSError:
                # Being tidy is not worth failing startup over.
                pass
