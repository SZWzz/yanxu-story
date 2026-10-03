"""Folder lifecycle operations inside the vault."""

from __future__ import annotations

import logging
import shutil
import traceback
from pathlib import Path

from . import note_index
from .vault_paths import validate_path_security
from .vault_scan import _drop_prefix_caches, _scan_cache_invalidate

logger = logging.getLogger("uvicorn.error")


def create_folder(notes_dir: str, folder_path: str) -> bool:
    """Create a new folder in the notes directory."""
    full_path = Path(notes_dir) / folder_path
    if not validate_path_security(notes_dir, full_path):
        return False
    full_path.mkdir(parents=True, exist_ok=True)
    _scan_cache_invalidate()
    return True


def move_folder(notes_dir: str, old_path: str, new_path: str) -> tuple[bool, str]:
    """Move a folder. Returns (success, error_message)."""
    old_full_path = Path(notes_dir) / old_path
    new_full_path = Path(notes_dir) / new_path

    if not validate_path_security(notes_dir, old_full_path):
        return False, "Invalid source path"
    if not validate_path_security(notes_dir, new_full_path):
        return False, "Invalid destination path"
    if not old_full_path.exists() or not old_full_path.is_dir():
        return False, f"Source folder does not exist: {old_path}"
    if new_full_path.exists():
        return False, f"A folder already exists at: {new_path}"

    _drop_prefix_caches(old_full_path)

    try:
        new_full_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(old_full_path), str(new_full_path))
    except Exception as e:
        return False, f"Failed to move folder: {str(e)}"

    note_index.on_folder_renamed(notes_dir, old_full_path, new_full_path)
    _scan_cache_invalidate()
    return True, ""


def rename_folder(notes_dir: str, old_path: str, new_path: str) -> tuple[bool, str]:
    """Rename a folder (same as move, named for clarity)."""
    return move_folder(notes_dir, old_path, new_path)


def delete_folder(notes_dir: str, folder_path: str) -> bool:
    """Delete a folder and all its contents."""
    try:
        full_path = Path(notes_dir) / folder_path

        if not validate_path_security(notes_dir, full_path):
            logger.warning("Security: Path is outside notes directory: %s", full_path)
            return False
        if not full_path.exists():
            logger.warning("Folder does not exist: %s", full_path)
            return False
        if not full_path.is_dir():
            logger.warning("Path is not a directory: %s", full_path)
            return False

        _drop_prefix_caches(full_path)
        shutil.rmtree(full_path)
        note_index.on_folder_deleted(notes_dir, full_path)
        _scan_cache_invalidate()
        return True
    except Exception as e:
        logger.error("Error deleting folder '%s': %s", folder_path, e)
        logger.error(traceback.format_exc())
        return False
