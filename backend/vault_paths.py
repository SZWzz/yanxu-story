"""Vault path safety, naming, media types, and folder discovery."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import List, Optional, Tuple

from .path_safety import has_link_below, is_link_or_junction


def validate_path_security(notes_dir: str, path: Path) -> bool:
    """
    Validate that a path is within the notes directory (security check).
    Prevents path traversal attacks.

    Args:
        notes_dir: Base notes directory
        path: Path to validate

    Returns:
        True if path is safe, False otherwise
    """
    try:
        relative = path.resolve().relative_to(Path(notes_dir).resolve())
    except ValueError:
        return False
    # Default project notes_root == vault_root, where .storyide holds databases,
    # auth sessions, share tokens, and non-default project notes.
    if any(part.lower() == ".storyide" for part in relative.parts):
        return False
    return True


def resolve_vault_folder(notes_dir: str, folder_path: str) -> Optional[Path]:
    """Absolute path of a folder inside the vault, or None if it is not usable.

    An empty ``folder_path`` is the vault root. Rejects anything that escapes the
    vault, does not exist, is not a directory, or is a symlink — a link could
    point anywhere, and following one would put files from outside the vault into
    an export.

    Dot-directories are refused as well, so asking for ``.git`` by name cannot do
    what walking into it already cannot. That also covers ``..`` and ``.``.
    """
    if any(part.startswith('.') for part in Path(folder_path).parts):
        return None

    root = Path(notes_dir)
    target = root / folder_path
    if not target.is_relative_to(root) or not validate_path_security(notes_dir, target):
        return None
    if has_link_below(root, target) or not target.is_dir():
        return None
    return target


def collect_folder_files(notes_dir: str, folder: Path) -> Tuple[List[Tuple[Path, str]], int]:
    """Every file under ``folder``, paired with its path relative to it, plus total bytes.

    The vault on disk is the source of truth, so note content is never parsed:
    whatever is in the folder comes out, attachments and unreferenced files
    included. Nothing is added from outside, so a note linking to media in
    another folder exports without it.

    Skipped: symlinks, and dot-files and dot-directories, which is where editor
    and tooling state lives (``.git``, ``.obsidian``) rather than anyone's notes.
    """
    collected: List[Tuple[Path, str]] = []
    total_bytes = 0

    for root, dirnames, filenames in os.walk(folder):
        root_path = Path(root)
        # Pruned in place so os.walk does not descend into them at all.
        dirnames[:] = sorted(
            d for d in dirnames
            if not d.startswith('.') and not is_link_or_junction(root_path / d)
        )

        for filename in sorted(filenames):
            if filename.startswith('.'):
                continue
            file_path = root_path / filename
            if is_link_or_junction(file_path) or not file_path.is_file():
                continue
            # Belt and braces: the walk starts inside the vault and skips links,
            # so this should always hold. It is cheap, and the alternative to
            # checking is shipping a file we cannot account for.
            if not validate_path_security(notes_dir, file_path):
                continue
            try:
                total_bytes += file_path.stat().st_size
            except OSError:
                continue
            collected.append((file_path, str(file_path.relative_to(folder)).replace(os.sep, '/')))

    return collected, total_bytes


def ensure_directories(config: dict):
    """Create necessary directories if they don't exist"""
    dirs = [
        config['storage']['notes_dir'],
        config['storage']['plugins_dir'],
    ]

    for dir_path in dirs:
        Path(dir_path).mkdir(parents=True, exist_ok=True)


def sanitize_filename(filename: str) -> str:
    """
    Sanitize a filename by removing/replacing dangerous filesystem characters.
    Supports Unicode characters (international text) while blocking:
    - Windows forbidden: \\ / : * ? " < > |
    - Control characters (0x00-0x1f)

    Note: This is a safety net - the frontend validates before sending.
    """
    if not filename:
        return filename

    # Get the extension first
    parts = filename.rsplit('.', 1)
    name = parts[0]
    ext = parts[1] if len(parts) > 1 else ''

    # Remove dangerous characters (replace with underscore)
    # Blocklist approach: only remove what's truly dangerous
    # Pattern: backslash, forward slash, colon, asterisk, question mark, quotes, angle brackets, pipe, control chars
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', name)

    # Collapse multiple underscores
    name = re.sub(r'_+', '_', name)

    # Strip leading/trailing underscores and spaces
    name = name.strip('_ ')

    # Ensure we have something left
    if not name:
        name = 'unnamed'

    # Rejoin with extension
    return f"{name}.{ext}" if ext else name


def get_attachment_dir(notes_dir: str, note_path: str) -> Path:
    """
    Get the attachments directory for a given note.
    If note is in root, returns /data/_attachments/
    If note is in folder, returns /data/folder/_attachments/
    """
    if not note_path:
        # Root level
        return Path(notes_dir) / "_attachments"

    note_path_obj = Path(note_path)
    folder = note_path_obj.parent

    if str(folder) == '.':
        # Note is in root
        return Path(notes_dir) / "_attachments"
    else:
        # Note is in a folder
        return Path(notes_dir) / folder / "_attachments"


# Media file type definitions
MEDIA_EXTENSIONS = {
    'image': {'.jpg', '.jpeg', '.png', '.gif', '.webp'},
    'audio': {'.mp3', '.wav', '.ogg', '.m4a'},
    'video': {'.mp4', '.webm', '.mov', '.avi'},
    'document': {'.pdf'},
}


# All supported media extensions (flat set for quick lookup)
ALL_MEDIA_EXTENSIONS = set().union(*MEDIA_EXTENSIONS.values())


def get_media_type(filename: str) -> Optional[str]:
    """
    Determine the media type based on file extension.
    Returns: 'image', 'audio', 'video', 'document', 'drawing', or None if not a media file.

    Drawings are PNG files stored like images but named drawing-*.png (editable canvas in the app).
    """
    name_lower = Path(filename).name.lower()
    if name_lower.startswith('drawing-') and name_lower.endswith('.png'):
        return 'drawing'
    ext = Path(filename).suffix.lower()
    for media_type, extensions in MEDIA_EXTENSIONS.items():
        if ext in extensions:
            return media_type
    return None
