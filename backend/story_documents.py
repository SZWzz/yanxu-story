"""Adapters that bind the current Markdown note components to story metadata."""

from __future__ import annotations

import hashlib
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

from .story_state import StoryStateError, StoryStateStore
from .utils import get_note_content, save_note, validate_path_security


class StoryDocumentError(StoryStateError):
    """Raised when a story document cannot be safely read or written."""


def normalize_note_path(note_path: Any) -> str:
    """Return a safe Markdown-relative path using the note base's conventions."""
    raw = str(note_path or "").strip().replace("\\", "/")
    if not raw:
        raise StoryDocumentError("note_path is required")
    candidate = PurePosixPath(raw)
    if candidate.is_absolute() or any(part in {"", ".", ".."} for part in candidate.parts):
        raise StoryDocumentError("note_path must be a safe relative path")
    if any("\x00" in part for part in candidate.parts):
        raise StoryDocumentError("note_path contains a NUL byte")
    if candidate.suffix.lower() != ".md":
        candidate = candidate.with_suffix(".md")
    return candidate.as_posix()


def content_fingerprint(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class ChapterDocumentAdapter:
    """Use the existing note file/editor path for chapter content."""

    def __init__(self, notes_root: str | Path, store: StoryStateStore) -> None:
        self.notes_root = Path(notes_root).expanduser().resolve()
        self.store = store

    def _full_path(self, note_path: str) -> Path:
        normalized = normalize_note_path(note_path)
        full_path = self.notes_root / normalized
        if not validate_path_security(str(self.notes_root), full_path):
            raise StoryDocumentError("note_path escapes the project document root")
        return full_path

    def _with_content(self, chapter: dict[str, Any]) -> dict[str, Any]:
        content = get_note_content(str(self.notes_root), chapter["note_path"])
        item = dict(chapter)
        item["content"] = content if content is not None else ""
        item["content_available"] = content is not None
        return item

    def list(self, *, status: str | None = None) -> list[dict[str, Any]]:
        return self.store.list_chapters(status=status)

    def get(self, chapter_id: str, *, include_content: bool = True) -> dict[str, Any] | None:
        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            return None
        return self._with_content(chapter) if include_content else chapter

    def create(
        self,
        *,
        note_path: str,
        title: str | None = None,
        content: str | None = None,
        status: str = "planned",
        pov_entity_id: str | None = None,
        participant_entity_ids: list[str] | None = None,
        contract: Mapping[str, Any] | None = None,
        author: str = "author",
    ) -> dict[str, Any]:
        normalized_path = normalize_note_path(note_path)
        full_path = self._full_path(normalized_path)
        existing_content = get_note_content(str(self.notes_root), normalized_path)
        actual_content = existing_content if content is None else content
        if not isinstance(actual_content, str):
            raise StoryDocumentError("content must be a string")
        title = str(title or Path(normalized_path).stem).strip()
        if not title:
            raise StoryDocumentError("title is required")

        wrote_content = content is not None or existing_content is None
        if wrote_content and not save_note(str(self.notes_root), normalized_path, actual_content):
            raise StoryDocumentError("could not save chapter note")
        try:
            chapter = self.store.create_chapter(
                note_path=normalized_path,
                title=title,
                content_hash=content_fingerprint(actual_content),
                content_length=len(actual_content),
                status=status,
                pov_entity_id=pov_entity_id,
                participant_entity_ids=participant_entity_ids,
                contract=contract,
                author=author,
            )
        except Exception:
            self._restore_content(full_path, existing_content)
            raise
        return self._with_content(chapter)

    def update(
        self,
        chapter_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
        content: str | None = None,
        content_supplied: bool = False,
        author: str = "author",
        **changes: Any,
    ) -> dict[str, Any]:
        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            return None  # type: ignore[return-value]
        if content_supplied and not isinstance(content, str):
            raise StoryDocumentError("content must be a string")
        if expected_revision_id is not None and expected_revision_id != chapter["current_revision_id"]:
            raise StoryStateError(
                f"revision conflict: expected {expected_revision_id}, current {chapter['current_revision_id']}"
            )
        old_content = get_note_content(str(self.notes_root), chapter["note_path"])
        new_hash = content_fingerprint(content) if content_supplied else None
        new_length = len(content) if content_supplied else None
        if content_supplied:
            if not save_note(str(self.notes_root), chapter["note_path"], content):
                raise StoryDocumentError("could not save chapter note")
        try:
            updated = self.store.update_chapter(
                chapter_id,
                expected_revision_id=expected_revision_id,
                expected_updated_at=expected_updated_at,
                content_hash=new_hash,
                content_length=new_length,
                author=author,
                **changes,
            )
        except Exception:
            if content_supplied:
                self._restore_content(self._full_path(chapter["note_path"]), old_content)
            raise
        return self._with_content(updated)

    def _restore_content(self, full_path: Path, content: str | None) -> None:
        if content is None:
            try:
                full_path.unlink(missing_ok=True)
            except OSError as exc:
                raise StoryDocumentError("could not remove rolled-back chapter note") from exc
            if full_path.exists():
                raise StoryDocumentError("chapter note rollback could not be verified")
            return
        relative = str(full_path.relative_to(self.notes_root))
        if not save_note(str(self.notes_root), relative, content):
            raise StoryDocumentError("could not restore rolled-back chapter note")
        if get_note_content(str(self.notes_root), relative) != content:
            raise StoryDocumentError("chapter note rollback could not be verified")
