"""Project-scoped verification of chapter evidence references."""

from __future__ import annotations

import hashlib
import os
import stat
from contextlib import ExitStack
from pathlib import Path
from typing import Any, Mapping

from .document_service import DocumentService
from .path_safety import is_link_or_junction as _is_link
from .story_documents import normalize_note_path
from .story_engine_queries import SCHEMA_VERSION, StoryEngineQueryError, StoryQueryScope
from .story_state import StoryStateError


MAX_EVIDENCE_QUOTE_CHARS = 8_000
MAX_EVIDENCE_DOCUMENT_BYTES = 20 * 1024 * 1024
MAX_EVIDENCE_PATH_CHARS = 512
MAX_EVIDENCE_LOCATOR_CHARS = 512


def _open_windows_evidence(root: Path, parts: tuple[str, ...], stack: ExitStack) -> int:
    """Pin every parent and inspect the opened objects, including Windows junctions."""
    import _winapi
    import ctypes
    import msvcrt
    from ctypes import wintypes

    # CreateFileW does not implement dir_fd. Do not share write/delete access
    # while walking, and open each reparse point itself, never its target.
    share_read = 0x00000001
    open_reparse_point = 0x00200000
    backup_semantics = 0x02000000  # allow a directory handle
    final_path = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
    final_path.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    final_path.restype = wintypes.DWORD
    name = ctypes.create_unicode_buffer(32768)

    path = root
    for index, part in enumerate(("", *parts)):
        path = path / part
        is_dir = index < len(parts)
        flags = open_reparse_point | (backup_semantics if is_dir else 0)
        handle = _winapi.CreateFile(
            str(path), _winapi.GENERIC_READ, share_read, 0, _winapi.OPEN_EXISTING, flags, 0
        )
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY | os.O_NOINHERIT)
        except BaseException:
            _winapi.CloseHandle(handle)
            raise
        stack.callback(os.close, fd)
        info = os.fstat(fd)
        if (
            info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or stat.S_ISDIR(info.st_mode) != is_dir
            or _winapi.GetFileType(handle) != _winapi.FILE_TYPE_DISK
        ):
            raise StoryStateError("evidence path is not a regular project file")
        # Check the actual handle, not a second lookup of the supplied name.
        length = final_path(handle, name, len(name), 0)
        if not 0 < length < len(name):
            raise StoryStateError("cannot verify the opened evidence path")
        opened = name.value.removeprefix("\\\\?\\")
        if opened.startswith("UNC\\"):
            opened = "\\\\" + opened[4:]
        if Path(opened) != path:
            raise StoryStateError("evidence path moved while opening")
    return fd


def _open_posix_evidence(root: Path, parts: tuple[str, ...], stack: ExitStack) -> int:
    if (
        os.open not in getattr(os, "supports_dir_fd", set())
        or not hasattr(os, "O_NOFOLLOW")
        or not hasattr(os, "O_DIRECTORY")
    ):
        raise StoryStateError("secure project file reads are unavailable on this platform")
    flags = os.O_RDONLY | os.O_NOFOLLOW
    parent_fd = os.open(root, flags | os.O_DIRECTORY)
    stack.callback(os.close, parent_fd)
    for part in parts[:-1]:
        parent_fd = os.open(part, flags | os.O_DIRECTORY, dir_fd=parent_fd)
        stack.callback(os.close, parent_fd)
    fd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=parent_fd)
    stack.callback(os.close, fd)
    return fd


class StoryEngineEvidenceService:
    """Recheck a stored citation against its current project-owned chapter file.

    SQLite and the Markdown vault do not share a transaction. This service binds a
    reference to the chapter's current revision/hash and reads the file twice,
    retrying once if the bytes move between those reads.
    """

    def __init__(self, store: Any, notes_root: str | Path) -> None:
        self.store = store
        self.documents = DocumentService(store, notes_root)
        self.notes_root = self.documents.notes_root

    def verify_reference(
        self, reference: Mapping[str, Any], *, scope: StoryQueryScope | None = None
    ) -> dict[str, Any]:
        active_scope = scope or StoryQueryScope(project_id=self.store.project_id)
        if active_scope.project_id != self.store.project_id:
            raise StoryEngineQueryError("scope_denied", "scope belongs to another project")
        if not isinstance(reference, Mapping):
            return {"schema_version": SCHEMA_VERSION, "status": "unverifiable"}

        source = reference.get("source")
        if not isinstance(source, str) or not source.strip() or len(source) > MAX_EVIDENCE_PATH_CHARS:
            return {"schema_version": SCHEMA_VERSION, "status": "unverifiable"}
        try:
            canonical_source = normalize_note_path(source)
            # Evidence must name the exact stored project-relative chapter path.
            # Normalizing a forged alias into a valid path would weaken identity.
            if source.replace("\\", "/") != canonical_source:
                return {"schema_version": SCHEMA_VERSION, "status": "unverifiable"}
            safe_source = self.documents.normalize_path(canonical_source)
            if safe_source != canonical_source or not self._path_has_no_symlinks(canonical_source):
                return {"schema_version": SCHEMA_VERSION, "status": "unverifiable"}
        except (StoryStateError, OSError, ValueError):
            return {"schema_version": SCHEMA_VERSION, "status": "unverifiable"}

        chapter = self.store.find_chapter_by_note_path(canonical_source)
        if chapter is None:
            return {"schema_version": SCHEMA_VERSION, "status": "unverifiable"}

        if active_scope.viewer_entity_id:
            try:
                verdict = self.store.record_scope(
                    record_type="chapter",
                    record_id=str(chapter["id"]),
                    viewer_entity_id=active_scope.viewer_entity_id,
                    at_position_id=active_scope.story_position_id,
                    reader_position_id=active_scope.reader_position_id,
                )
            except StoryStateError:
                return {"schema_version": SCHEMA_VERSION, "status": "scope_denied"}
            if not verdict.get("allowed"):
                return {"schema_version": SCHEMA_VERSION, "status": "scope_denied"}

        locator = reference.get("locator")
        quote = reference.get("quote")
        revision_id = reference.get("revision_id")
        start = reference.get("start")
        end = reference.get("end")
        supplied_hash = reference.get("content_hash")
        supplied_chapter_id = reference.get("chapter_id")
        if (
            not isinstance(locator, str)
            or not locator.strip()
            or len(locator) > MAX_EVIDENCE_LOCATOR_CHARS
            or not isinstance(quote, str)
            or not quote
            or len(quote) > MAX_EVIDENCE_QUOTE_CHARS
            or not isinstance(revision_id, str)
            or not revision_id
            or not isinstance(start, int)
            or isinstance(start, bool)
            or not isinstance(end, int)
            or isinstance(end, bool)
            or start < 0
            or end < start
        ):
            return {"schema_version": SCHEMA_VERSION, "status": "unverifiable"}

        current_revision = str(chapter.get("current_revision_id") or "")
        current_hash = str(chapter.get("content_hash") or "")
        if supplied_chapter_id is not None and supplied_chapter_id != chapter.get("id"):
            return {"schema_version": SCHEMA_VERSION, "status": "source_stale"}
        if revision_id != current_revision:
            return {"schema_version": SCHEMA_VERSION, "status": "source_stale"}
        if not current_hash or (supplied_hash is not None and supplied_hash != current_hash):
            return {"schema_version": SCHEMA_VERSION, "status": "source_stale"}

        read_status, text, actual_hash = self._read_stable(canonical_source)
        if read_status != "verified" or text is None or actual_hash is None:
            return {"schema_version": SCHEMA_VERSION, "status": read_status}
        if actual_hash != current_hash:
            return {"schema_version": SCHEMA_VERSION, "status": "source_stale"}
        if supplied_hash is not None and actual_hash != supplied_hash:
            return {"schema_version": SCHEMA_VERSION, "status": "source_stale"}
        latest_chapter = self._current_chapter(canonical_source)
        if (
            latest_chapter is None
            or str(latest_chapter.get("id") or "") != str(chapter.get("id") or "")
            or str(latest_chapter.get("current_revision_id") or "") != current_revision
            or str(latest_chapter.get("content_hash") or "") != current_hash
        ):
            return {"schema_version": SCHEMA_VERSION, "status": "source_stale"}
        if end > len(text) or text[start:end] != quote:
            return {"schema_version": SCHEMA_VERSION, "status": "quote_mismatch"}

        return {
            "schema_version": SCHEMA_VERSION,
            "status": "verified",
            "source": canonical_source,
            "chapter_id": str(chapter["id"]),
            "revision_id": current_revision,
            "content_hash": actual_hash,
            "locator": {"unit": "unicode_codepoint_range", "start": start, "end": end},
            "start": start,
            "end": end,
            "quote": quote,
        }

    def verify_chapter_snapshot(
        self,
        chapter_id: str,
        *,
        revision_id: str,
        content_hash: str,
        scope: StoryQueryScope | None = None,
    ) -> dict[str, Any]:
        """Verify that a frozen workflow chapter still names its current bytes."""

        active_scope = scope or StoryQueryScope(project_id=self.store.project_id)
        if active_scope.project_id != self.store.project_id:
            raise StoryEngineQueryError("scope_denied", "scope belongs to another project")
        if (
            not isinstance(chapter_id, str) or not chapter_id.strip()
            or not isinstance(revision_id, str) or not revision_id.strip()
            or not isinstance(content_hash, str) or not content_hash.strip()
        ):
            return {"schema_version": SCHEMA_VERSION, "status": "unverifiable"}

        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            return {"schema_version": SCHEMA_VERSION, "status": "source_stale"}
        if active_scope.viewer_entity_id:
            try:
                verdict = self.store.record_scope(
                    record_type="chapter",
                    record_id=chapter_id,
                    viewer_entity_id=active_scope.viewer_entity_id,
                    at_position_id=active_scope.story_position_id,
                    reader_position_id=active_scope.reader_position_id,
                )
            except StoryStateError:
                return {"schema_version": SCHEMA_VERSION, "status": "scope_denied"}
            if not verdict.get("allowed"):
                return {"schema_version": SCHEMA_VERSION, "status": "scope_denied"}

        note_path = str(chapter.get("note_path") or "")
        try:
            canonical_path = normalize_note_path(note_path)
            if canonical_path != note_path or not self._path_has_no_symlinks(canonical_path):
                return {"schema_version": SCHEMA_VERSION, "status": "unverifiable"}
        except (StoryStateError, OSError, ValueError):
            return {"schema_version": SCHEMA_VERSION, "status": "unverifiable"}

        current_revision = str(chapter.get("current_revision_id") or "")
        current_hash = str(chapter.get("content_hash") or "")
        if current_revision != revision_id or current_hash != content_hash:
            return {"schema_version": SCHEMA_VERSION, "status": "source_stale"}
        read_status, _text, actual_hash = self._read_stable(canonical_path)
        if read_status != "verified" or actual_hash != content_hash:
            return {
                "schema_version": SCHEMA_VERSION,
                "status": "source_stale" if read_status == "verified" else read_status,
            }
        latest = self._current_chapter(canonical_path)
        if (
            latest is None
            or str(latest.get("id") or "") != chapter_id
            or str(latest.get("current_revision_id") or "") != revision_id
            or str(latest.get("content_hash") or "") != content_hash
        ):
            return {"schema_version": SCHEMA_VERSION, "status": "source_stale"}
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "verified",
            "chapter_id": chapter_id,
            "source": canonical_path,
            "revision_id": revision_id,
            "content_hash": content_hash,
        }

    def _path_has_no_symlinks(self, relative_path: str) -> bool:
        candidate = Path(relative_path)
        if candidate.anchor or not candidate.parts or ".." in candidate.parts:
            return False
        if os.name == "nt" and any(
            ":" in part or part.endswith((" ", ".")) or Path(part).is_reserved() for part in candidate.parts
        ):
            return False
        current = self.notes_root
        if _is_link(current) or not current.is_dir():
            return False
        for part in candidate.parts:
            current = current / part
            if _is_link(current):
                return False
        try:
            return current.resolve(strict=False).is_relative_to(self.notes_root)
        except OSError:
            return False

    def _current_chapter(self, relative_path: str) -> dict[str, Any] | None:
        """Read a fresh chapter binding even when the caller has a DB snapshot open."""
        connection = self.store._open_connection()
        try:
            row = connection.execute(
                "SELECT * FROM chapters WHERE project_id = ? AND note_path = ?",
                (self.store.project_id, relative_path),
            ).fetchone()
            return self.store._chapter(row) if row is not None else None
        finally:
            connection.close()

    def _read_stable(self, relative_path: str) -> tuple[str, str | None, str | None]:
        for _attempt in range(2):
            try:
                before_text, before_hash = self._read_secure_file(relative_path)
                after_text, after_hash = self._read_secure_file(relative_path)
            except FileNotFoundError:
                return "source_stale", None, None
            except (UnicodeDecodeError, StoryStateError):
                return "unverifiable", None, None
            except OSError:
                return "unverifiable", None, None
            if before_hash == after_hash and before_text == after_text:
                return "verified", before_text, before_hash
        return "source_changed", None, None

    def _read_secure_file(self, relative_path: str) -> tuple[str, str]:
        """Read beneath the configured root without following any symlink."""
        if not self._path_has_no_symlinks(relative_path):
            raise StoryStateError("evidence path is not a regular project file")

        parts = Path(relative_path).parts
        open_file = _open_windows_evidence if os.name == "nt" else _open_posix_evidence
        with ExitStack() as stack:
            file_fd = open_file(self.notes_root, parts, stack)
            info = os.fstat(file_fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_EVIDENCE_DOCUMENT_BYTES:
                raise StoryStateError("evidence document is unavailable or too large")
            with os.fdopen(file_fd, "rb", closefd=False) as stream:
                raw = stream.read(MAX_EVIDENCE_DOCUMENT_BYTES + 1)
            if len(raw) > MAX_EVIDENCE_DOCUMENT_BYTES:
                raise StoryStateError("evidence document is too large")
            content = raw.decode("utf-8")
            return content, hashlib.sha256(raw).hexdigest()
