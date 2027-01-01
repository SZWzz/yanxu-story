"""Real redirectors in temporary test directories, including unprivileged Windows."""
from __future__ import annotations

import os
from pathlib import Path


def directory_link(link: Path, target: Path) -> None:
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target.absolute()), str(link.absolute()))
    else:
        link.symlink_to(target, target_is_directory=True)


def try_file_link(link: Path, target: Path) -> bool:
    """Allow a directory-junction case only on ERROR_PRIVILEGE_NOT_HELD."""
    try:
        link.symlink_to(target)
    except OSError as exc:
        if os.name != "nt" or getattr(exc, "winerror", None) != 1314:
            raise
        return False
    return True


def linked_file(link: Path, target: Path) -> Path:
    """Return a path resolving to the same real file through a redirector."""
    if try_file_link(link, target):
        return link
    directory_link(link, target.parent)
    return link / target.name
