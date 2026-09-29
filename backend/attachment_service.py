"""Project-local media attachment writes."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

logger = logging.getLogger("uvicorn.error")


def save_uploaded_image(
    notes_dir: str,
    note_path: str,
    filename: str,
    file_data: bytes,
    *,
    sibling_folder: Optional[str] = None,
) -> Optional[str]:
    """Save media inside a project's notes tree and return its relative path.

    Path containment is checked before creating attachment directories. A rejected
    traversal or symlink must not leave even an empty directory outside the project.
    """

    # Keep the legacy helper dependencies and their public import paths. This module
    # owns the filesystem write, while utils remains a compatibility facade.
    from . import utils

    base = Path(notes_dir)

    if sibling_folder is not None:
        folder = (sibling_folder or "").strip().replace("\\", "/")
        segments = [part for part in folder.split("/") if part and part != "."]
        if any(part == ".." for part in segments):
            return None
        destination_dir = base.joinpath(*segments) if segments else base
        full_path = destination_dir / f"drawing-{datetime.now().strftime('%Y%m%d%H%M%S')}.png"
        if not utils.validate_path_security(notes_dir, destination_dir / ".nd_probe"):
            return None
        try:
            destination_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None
        if not utils.validate_path_security(notes_dir, full_path):
            return None
    else:
        sanitized_name = utils.sanitize_filename(filename)
        extension = Path(sanitized_name).suffix
        name = Path(sanitized_name).stem
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        final_filename = f"{name}-{timestamp}{extension}"
        destination_dir = utils.get_attachment_dir(notes_dir, note_path)
        full_path = destination_dir / final_filename
        if not utils.validate_path_security(notes_dir, destination_dir / ".nd_probe"):
            return None
        try:
            destination_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None
        if not utils.validate_path_security(notes_dir, full_path):
            logger.warning("Security: Attempted to save image outside notes directory: %s", full_path)
            return None

    try:
        with full_path.open("wb") as stream:
            stream.write(file_data)
        utils._scan_cache_invalidate()
        return full_path.relative_to(base).as_posix()
    except OSError as exc:
        logger.error("Error saving image: %s", exc)
        return None
