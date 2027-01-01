"""
Share Token Management for StoryIDE
Handles creating, storing, and revoking share tokens for public note access.
"""

from contextlib import contextmanager
import json
import os
import logging
import re
import secrets
import string
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional, Dict, Any
import threading

from .provider_credentials import atomic_write_private_file
from .vault_paths import validate_path_security

logger = logging.getLogger("uvicorn.error")

# Thread lock for safe concurrent access
_lock = threading.RLock()

# A custom slug replaces the generated token, so it lands in a URL path segment and
# has to survive being typed and read aloud: same alphabet as generate_token, no
# separators. The minimum length keeps single letters out of the shared namespace.
SLUG_MIN_LENGTH = 3
SLUG_MAX_LENGTH = 64
_SLUG_RE = re.compile(r'^[A-Za-z0-9_-]+$')


class ShareSlugError(ValueError):
    """
    A requested slug cannot be used.

    `reason` is a stable code ('too_short', 'too_long', 'invalid_chars', 'taken')
    rather than prose, because the message the user sees is translated client-side.
    """

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def validate_slug(slug: Any) -> str:
    """
    Check a user-supplied slug and return it in the form it should be stored.

    Raises ShareSlugError for anything the URL or the tokens file cannot hold.
    """
    if not isinstance(slug, str):
        raise ShareSlugError('invalid_chars')

    candidate = slug.strip()
    if len(candidate) < SLUG_MIN_LENGTH:
        raise ShareSlugError('too_short')
    if len(candidate) > SLUG_MAX_LENGTH:
        raise ShareSlugError('too_long')
    if not _SLUG_RE.match(candidate):
        raise ShareSlugError('invalid_chars')
    return candidate


def _find_conflicting_token(
    tokens: Dict[str, Dict[str, Any]], slug: str, note_path: Optional[str] = None
) -> Optional[str]:
    """
    Return an existing token that would collide with slug, or None.

    Matching ignores case: two links differing only in case read as the same name to
    whoever types one. A token already pointing at note_path is not a conflict, so
    re-submitting a note's current name is a no-op rather than an error.
    """
    target = slug.casefold()
    for token, info in tokens.items():
        if token.casefold() != target:
            continue
        if note_path is not None and info.get('path') == note_path:
            continue
        return token
    return None


def is_slug_available(data_dir: str, slug: str, note_path: Optional[str] = None) -> bool:
    """
    Report whether slug is free, optionally treating note_path's own token as free.

    Advisory only: callers still have to handle ShareSlugError from the write, since
    another request can claim the name in between.
    """
    return _find_conflicting_token(load_tokens(data_dir), slug, note_path) is None


def _token_references_accessible_file(storage_dir: str, rel_path: Any) -> bool:
    """
    Return True if rel_path is a string that resolves to a regular file under storage_dir
    and passes the same path boundary check used elsewhere in the app.
    """
    if not rel_path or not isinstance(rel_path, str):
        return False
    try:
        full = (Path(storage_dir) / rel_path).resolve()
    except (OSError, ValueError, RuntimeError):
        return False
    if not validate_path_security(str(storage_dir), full):
        return False
    return full.is_file()


def _prune_inaccessible_unsafe(data_dir: str) -> int:
    """
    Remove share tokens whose stored path is missing or not under the notes directory.
    Call only while holding _lock. Returns the number of tokens removed.
    """
    tokens = load_tokens(data_dir)
    if not tokens:
        return 0
    kept: Dict[str, Dict[str, Any]] = {}
    for token, info in tokens.items():
        path = info.get("path")
        if _token_references_accessible_file(data_dir, path):
            kept[token] = info
    removed = len(tokens) - len(kept)
    if removed and not save_tokens(data_dir, kept):
        return 0
    return removed


def prune_inaccessible_share_tokens(data_dir: str) -> int:
    """
    Remove entries whose path no longer resolves to a file under the storage root.
    Called automatically after create/revoke share; may also be used from tests or one-off maintenance.
    """
    with _lock:
        return _prune_inaccessible_unsafe(data_dir)


def generate_token(length: int = 16) -> str:
    """Generate a URL-safe random token."""
    # Use alphanumeric + underscore/hyphen (URL-safe)
    alphabet = string.ascii_letters + string.digits + '_-'
    return ''.join(secrets.choice(alphabet) for _ in range(length))


def get_tokens_file_path(data_dir: str) -> Path:
    """Get the path to the share tokens file."""
    return Path(data_dir) / '.share-tokens.json'


class ShareIndexError(OSError):
    """A path must not change if the corresponding share records cannot be secured."""


def load_tokens(data_dir: str) -> Dict[str, Dict[str, Any]]:
    """A missing index is empty. An unreadable one must never be overwritten."""
    tokens_file = get_tokens_file_path(data_dir)
    with _lock:
        try:
            if tokens_file.is_symlink():
                raise ShareIndexError("分享记录不能是符号链接")
            payload = json.loads(tokens_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (ValueError, OSError) as exc:
            raise ShareIndexError("无法读取分享记录") from exc
    if not isinstance(payload, dict) or not all(
        isinstance(info, dict) and isinstance(info.get("path"), str) and info["path"]
        for info in payload.values()
    ):
        raise ShareIndexError("分享记录格式有误")
    return payload


def save_tokens(data_dir: str, tokens: Dict[str, Dict[str, Any]]) -> bool:
    """Publish one complete private index, keeping the previous file on failure."""
    try:
        atomic_write_private_file(
            get_tokens_file_path(data_dir), json.dumps(tokens, indent=2, ensure_ascii=False)
        )
        return True
    except OSError as exc:
        logger.error("Failed to save share tokens: %s", type(exc).__name__)
        return False


@contextmanager
def changing_note_path(root: Path, source: Path | None, destination: Path):
    """Keep shares attached to moved notes, never to vacated or reused names.

    All lookups take the same lock. Publish the new index before the rename so a
    write failure leaves the original note and link intact. A restore from trash
    or a fresh creation also retires old grants left on its destination.
    """
    data_dir = str(root)
    with _lock:
        previous = load_tokens(data_dir)
        if not previous:
            yield
            return
        in_notes = destination.is_relative_to(root) and validate_path_security(data_dir, destination)
        updated = {}
        for token, info in previous.items():
            path = root / os.path.normpath(info["path"])
            if source is not None and path.is_relative_to(source):
                if in_notes and _token_references_accessible_file(data_dir, info["path"]):
                    target = destination / path.relative_to(source)
                    updated[token] = {**info, "path": target.relative_to(root).as_posix()}
            elif not path.is_relative_to(destination):
                updated[token] = info
        if updated == previous:
            yield
            return
        if not save_tokens(data_dir, updated):
            raise ShareIndexError("无法更新分享记录")
        try:
            yield
        except BaseException:
            if source is not None and source.exists() and not destination.exists():
                if not save_tokens(data_dir, previous):
                    logger.error("Failed to restore share records after a failed rename")
            raise


def _rename_token_unsafe(
    data_dir: str,
    tokens: Dict[str, Dict[str, Any]],
    note_path: str,
    old_token: str,
    new_slug: str,
) -> Optional[str]:
    """
    Move a note's share entry to a new token, keeping theme and creation date.

    The old URL stops working: a note has one token, so the rename is a swap rather
    than an addition. Both halves happen in one dict and one write, so a reader can
    never see the note shared twice or not at all.
    Call only while holding _lock.
    """
    if _find_conflicting_token(tokens, new_slug, note_path) is not None:
        raise ShareSlugError('taken')

    tokens[new_slug] = tokens.pop(old_token)

    if not save_tokens(data_dir, tokens):
        _prune_inaccessible_unsafe(data_dir)
        return None
    _prune_inaccessible_unsafe(data_dir)
    return new_slug


def create_share_token(
    data_dir: str, note_path: str, theme: str = "light", slug: Optional[str] = None
) -> Optional[str]:
    """
    Create a share token for a note.
    If the note already has a token, returns the existing one.
    
    Args:
        data_dir: Path to the data directory
        note_path: Path to the note (relative to notes_dir)
        theme: The theme to use when viewing the shared note
        slug: Optional custom token. On an already-shared note a slug that differs
            from the current token renames the link, which retires the old URL;
            passing None leaves an existing link untouched.
    
    Returns:
        The share token, or None on error
    
    Raises:
        ShareSlugError: the slug is malformed or already in use.
    """
    desired = validate_slug(slug) if slug is not None else None

    with _lock:
        if not _token_references_accessible_file(data_dir, note_path):
            return None
        tokens = load_tokens(data_dir)

        # Check if note already has a token
        for token, info in tokens.items():
            if info.get('path') == note_path:
                if desired is None or desired == token:
                    _prune_inaccessible_unsafe(data_dir)
                    return token
                return _rename_token_unsafe(data_dir, tokens, note_path, token, desired)

        if desired is not None:
            if _find_conflicting_token(tokens, desired, note_path) is not None:
                raise ShareSlugError('taken')
            token = desired
        else:
            # Generate new token
            token = generate_token()
            
            # Ensure uniqueness (extremely unlikely collision, but check anyway)
            while token in tokens:
                token = generate_token()
        
        # Store token with theme
        tokens[token] = {
            'path': note_path,
            'theme': theme,
            'created': datetime.now(timezone.utc).isoformat()
        }
        
        if save_tokens(data_dir, tokens):
            _prune_inaccessible_unsafe(data_dir)
            return token
        _prune_inaccessible_unsafe(data_dir)
        return None


def get_share_token(data_dir: str, note_path: str) -> Optional[str]:
    """
    Get the share token for a note, if it exists.
    
    Args:
        data_dir: Path to the data directory
        note_path: Path to the note
    
    Returns:
        The share token, or None if not shared
    """
    tokens = load_tokens(data_dir)
    
    for token, info in tokens.items():
        if info.get('path') == note_path:
            return token
    
    return None


def get_note_by_token(data_dir: str, token: str) -> Optional[Dict[str, Any]]:
    """
    Get the note info for a share token.
    
    Args:
        data_dir: Path to the data directory
        token: The share token
    
    Returns:
        Dict with 'path' and 'theme', or None if token not found
    """
    tokens = load_tokens(data_dir)
    
    if token in tokens:
        return {
            'path': tokens[token].get('path'),
            'theme': tokens[token].get('theme', 'light')
        }
    
    return None


def get_all_shared_paths(data_dir: str) -> list:
    """
    Get a list of all currently shared note paths.
    Used for displaying share indicators in the UI.
    
    Args:
        data_dir: Path to the data directory
    
    Returns:
        List of note paths that are currently shared
    """
    tokens = load_tokens(data_dir)
    return [info.get('path') for info in tokens.values() if info.get('path')]


def revoke_share_token(data_dir: str, note_path: str) -> bool:
    """
    Revoke (delete) the share token for a note.
    
    Args:
        data_dir: Path to the data directory
        note_path: Path to the note
    
    Returns:
        True if token was revoked, False if not found or error
    """
    with _lock:
        tokens = load_tokens(data_dir)
        
        # Find and remove token for this note
        token_to_remove = None
        for token, info in tokens.items():
            if info.get('path') == note_path:
                token_to_remove = token
                break
        
        if token_to_remove:
            del tokens[token_to_remove]
            if not save_tokens(data_dir, tokens):
                _prune_inaccessible_unsafe(data_dir)
                return False
            _prune_inaccessible_unsafe(data_dir)
            return True

        _prune_inaccessible_unsafe(data_dir)
        return False


def get_share_info(data_dir: str, note_path: str) -> Optional[Dict[str, Any]]:
    """
    Get share information for a note.
    
    Args:
        data_dir: Path to the data directory
        note_path: Path to the note
    
    Returns:
        Dict with token, theme, and created date, or None if not shared
    """
    tokens = load_tokens(data_dir)
    
    for token, info in tokens.items():
        if info.get('path') == note_path:
            return {
                'token': token,
                'theme': info.get('theme', 'light'),
                'created': info.get('created'),
                'shared': True
            }
    
    return {'shared': False}


def update_token_path(data_dir: str, old_path: str, new_path: str) -> bool:
    """
    Update the path for a token when a note is moved/renamed.
    
    Args:
        data_dir: Path to the data directory
        old_path: Old note path
        new_path: New note path
    
    Returns:
        True if updated, False if not found or error
    """
    with _lock:
        tokens = load_tokens(data_dir)
        
        for token, info in tokens.items():
            if info.get('path') == old_path:
                info['path'] = new_path
                return save_tokens(data_dir, tokens)
        
        return False


def delete_token_for_note(data_dir: str, note_path: str) -> bool:
    """
    Delete the share token when a note is deleted.
    Alias for revoke_share_token for clarity.
    """
    return revoke_share_token(data_dir, note_path)
