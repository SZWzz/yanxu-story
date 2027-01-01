"""Temporary-file lifecycle for vault archive downloads."""

from __future__ import annotations

import logging
import os
import tempfile
import time
from pathlib import Path

from .process_liveness import process_is_running as _process_is_running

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
