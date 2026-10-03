"""Compatibility facade for the vault-note modules split out of this file.

Callers keep importing ``backend.utils``; the implementations now live in
``pagination``, ``vault_paths``, ``vault_scan``, ``vault_notes``,
``vault_folders`` and ``note_templates``. Every name here is the *same object*
the owner module exposes (guarded by tests/test_utils_split_contract.py),
including the historical accidental re-exports (``Path``, ``note_index``) that
callers such as document_service reach through this module.

Split plan: docs/superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md
"""

from __future__ import annotations

# Legacy stdlib re-exports: callers historically reached these through this module.
import json  # noqa: F401
import logging
import os  # noqa: F401
import re  # noqa: F401
import shutil  # noqa: F401
import threading  # noqa: F401
import time  # noqa: F401
import traceback  # noqa: F401
import urllib.parse  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from dataclasses import dataclass  # noqa: F401
from datetime import datetime, timezone  # noqa: F401
from pathlib import Path  # noqa: F401
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar  # noqa: F401

from . import note_index  # noqa: F401
from .note_index import NoteRecord, extract_links_from_content  # noqa: F401
from .note_templates import (  # noqa: F401
    _STRFTIME_PLACEHOLDER_RE,
    apply_template_placeholders,
    get_template_content,
    get_templates,
)
from .pagination import PaginationResult, T, paginate  # noqa: F401
from .vault_folders import create_folder, delete_folder, move_folder, rename_folder  # noqa: F401
from .vault_notes import (  # noqa: F401
    EMBEDDED_MARKER_RE,
    _extract_backlink_references,
    create_note_metadata,
    delete_note,
    get_backlinks,
    get_note_content,
    move_note,
    save_note,
    search_notes,
)
from .vault_paths import (  # noqa: F401
    ALL_MEDIA_EXTENSIONS,
    MEDIA_EXTENSIONS,
    collect_folder_files,
    ensure_directories,
    get_attachment_dir,
    get_media_type,
    resolve_vault_folder,
    sanitize_filename,
    validate_path_security,
)
from .vault_scan import (  # noqa: F401
    _SCAN_WALK_CACHE,
    _SCAN_WALK_CACHE_LOCK,
    _SCAN_WALK_CACHE_TTL_SECONDS,
    _drop_path_caches,
    _drop_prefix_caches,
    _links_cache,
    _scan_cache_get,
    _scan_cache_invalidate,
    _scan_cache_set,
    _tag_cache,
    ensure_index_built,
    get_all_tags,
    get_notes_by_tag,
    get_tags_and_links_cached,
    parse_tags,
    scan_notes_fast_walk,
)

logger = logging.getLogger("uvicorn.error")


def save_uploaded_image(
    notes_dir: str,
    note_path: str,
    filename: str,
    file_data: bytes,
    *,
    sibling_folder: Optional[str] = None,
) -> Optional[str]:
    """Compatibility facade for the project attachment writer."""

    from .attachment_service import save_uploaded_image as write_attachment

    return write_attachment(
        notes_dir,
        note_path,
        filename,
        file_data,
        sibling_folder=sibling_folder,
    )


__all__ = [
    "ALL_MEDIA_EXTENSIONS",
    "EMBEDDED_MARKER_RE",
    "MEDIA_EXTENSIONS",
    "PaginationResult",
    "T",
    "_SCAN_WALK_CACHE",
    "_SCAN_WALK_CACHE_LOCK",
    "_SCAN_WALK_CACHE_TTL_SECONDS",
    "_STRFTIME_PLACEHOLDER_RE",
    "_drop_path_caches",
    "_drop_prefix_caches",
    "_extract_backlink_references",
    "_links_cache",
    "_scan_cache_get",
    "_scan_cache_invalidate",
    "_scan_cache_set",
    "_tag_cache",
    "apply_template_placeholders",
    "collect_folder_files",
    "create_folder",
    "create_note_metadata",
    "delete_folder",
    "delete_note",
    "ensure_directories",
    "ensure_index_built",
    "get_all_tags",
    "get_attachment_dir",
    "get_backlinks",
    "get_media_type",
    "get_note_content",
    "get_notes_by_tag",
    "get_tags_and_links_cached",
    "get_template_content",
    "get_templates",
    "logger",
    "move_folder",
    "move_note",
    "paginate",
    "parse_tags",
    "rename_folder",
    "resolve_vault_folder",
    "sanitize_filename",
    "save_note",
    "save_uploaded_image",
    "scan_notes_fast_walk",
    "search_notes",
    "validate_path_security",
]
