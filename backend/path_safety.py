"""Path checks shared by project file readers and writers."""

from __future__ import annotations

import os
import stat
from pathlib import Path, PureWindowsPath


def portable_member(name: str) -> bool:
    """A relative archive path that keeps its meaning on Windows and POSIX."""
    if any(c in '<>:"\\|?*' or ord(c) < 32 for c in name):
        return False
    return all(
        part and not part.endswith((" ", ".")) and not PureWindowsPath(part).is_reserved()
        for part in name.split("/")
    )


def is_link_or_junction(path: Path) -> bool:
    """Inspect the entry itself, including junctions missed by Path.is_symlink()."""
    if os.name != "nt":
        return path.is_symlink()
    try:
        return bool(path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except (FileNotFoundError, NotADirectoryError):
        return False


def has_link_below(root: Path, path: Path) -> bool:
    """Check each segment before resolving a descendant of a trusted root."""
    current = root
    for part in path.relative_to(root).parts:
        current /= part
        if is_link_or_junction(current):
            return True
    return False
