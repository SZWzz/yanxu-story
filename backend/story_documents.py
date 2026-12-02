"""Adapters that bind the current Markdown note components to story metadata."""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Mapping

from .story_state import StoryStateError, StoryStateStore
from .utils import get_note_content, save_note, validate_path_security


logger = logging.getLogger(__name__)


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


def _operation_args_fingerprint(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return content_fingerprint(encoded)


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
        operation_id: str | None = None,
        operation_args_hash: str | None = None,
    ) -> dict[str, Any]:
        normalized_path = normalize_note_path(note_path)
        self._full_path(normalized_path)
        existing_content = get_note_content(str(self.notes_root), normalized_path)
        actual_content = (
            existing_content if existing_content is not None else ""
        ) if content is None else content
        if not isinstance(actual_content, str):
            raise StoryDocumentError("content must be a string")
        title = str(title or Path(normalized_path).stem).strip()
        if not title:
            raise StoryDocumentError("title is required")

        resolved_operation_id = operation_id or f"chapter-create-{uuid.uuid4().hex}"
        operation_args_hash = operation_args_hash or _operation_args_fingerprint(
            {
                "operation": "chapter_create",
                "note_path": normalized_path,
                "title": title,
                "content": content,
                "status": status,
                "pov_entity_id": pov_entity_id,
                "participant_entity_ids": participant_entity_ids,
                "contract": contract,
                "author": author,
            }
        )
        from .document_service import DocumentService

        service = DocumentService(self.store, self.notes_root)
        chapter_create = {
            "title": title,
            "status": status,
            "pov_entity_id": pov_entity_id,
            "participant_entity_ids": participant_entity_ids,
            "contract": contract,
        }
        if service.operation_status(resolved_operation_id) is not None:
            result = service.save_path(
                normalized_path,
                actual_content,
                expected_fingerprint=None,
                if_absent=True,
                operation_id=resolved_operation_id,
                author=author,
                operation_args_hash=operation_args_hash,
                chapter_create=chapter_create,
            )
            chapter = self.store.get_chapter(str(result.get("chapter_id") or ""))
            if chapter is None:
                raise StoryDocumentError("chapter creation did not persist")
            return self._with_content(chapter)

        wrote_content = content is not None or existing_content is None
        if wrote_content:
            expected_fingerprint = (
                content_fingerprint(existing_content) if existing_content is not None else None
            )
            result = service.save_path(
                normalized_path,
                actual_content,
                expected_fingerprint=expected_fingerprint,
                if_absent=existing_content is None,
                operation_id=resolved_operation_id,
                author=author,
                operation_args_hash=operation_args_hash,
                chapter_create=chapter_create,
            )
            chapter = self.store.get_chapter(str(result.get("chapter_id") or ""))
            if chapter is None:
                raise StoryDocumentError("chapter creation did not persist")
        else:
            # Promoting an existing draft without replacement text changes only
            # story metadata; the author file stays untouched.
            chapter = self.store.create_chapter(
                note_path=normalized_path,
                title=title,
                content_hash=content_fingerprint(actual_content),
                content_length=len(actual_content),
                # 2026-11-28：修订要存正文快照，否则「历史版本」只是个 hash。
                content=actual_content,
                status=status,
                pov_entity_id=pov_entity_id,
                participant_entity_ids=participant_entity_ids,
                contract=contract,
                author=author,
            )
        return self._with_content(chapter)

    def update(
        self,
        chapter_id: str,
        *,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
        expected_content_fingerprint: str | None = None,
        pre_write_check: Callable[[], None] | None = None,
        after_update: Callable[[dict[str, Any]], Any] | None = None,
        content: str | None = None,
        content_supplied: bool = False,
        author: str = "author",
        operation_id: str | None = None,
        operation_args_hash: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        if content_supplied:
            chapter = self.store.get_chapter(chapter_id)
            if chapter is None:
                return None
            if not isinstance(content, str):
                raise StoryDocumentError("content must be a string")
            self._full_path(chapter["note_path"])
            resolved_operation_id = operation_id or f"chapter-update-{uuid.uuid4().hex}"
            operation_args_hash = operation_args_hash or _operation_args_fingerprint(
                {
                    "operation": "chapter_update",
                    "chapter_id": chapter_id,
                    "expected_revision_id": expected_revision_id,
                    "expected_updated_at": expected_updated_at,
                    "expected_content_fingerprint": expected_content_fingerprint,
                    "content": content,
                    "author": author,
                    "changes": changes,
                }
            )
            from .document_service import DocumentService

            service = DocumentService(self.store, self.notes_root)
            if service.operation_status(resolved_operation_id) is not None:
                service.save_path(
                    chapter["note_path"],
                    content,
                    expected_fingerprint=expected_content_fingerprint,
                    operation_id=resolved_operation_id,
                    expected_revision_id=expected_revision_id,
                    expected_updated_at=expected_updated_at,
                    author=author,
                    operation_args_hash=operation_args_hash,
                    chapter_changes=changes,
                    pre_write_check=pre_write_check,
                    after_update=after_update,
                )
                updated = self.store.get_chapter(chapter_id)
                return self._with_content(updated) if updated is not None else None

            if expected_revision_id is not None and expected_revision_id != chapter["current_revision_id"]:
                raise StoryStateError(
                    f"revision conflict: expected {expected_revision_id}, current {chapter['current_revision_id']}"
                )
            old_content = get_note_content(str(self.notes_root), chapter["note_path"])
            if expected_content_fingerprint is not None:
                if old_content is None or content_fingerprint(old_content) != expected_content_fingerprint:
                    raise StoryStateError("chapter content fingerprint conflict")

            expected_fingerprint = (
                expected_content_fingerprint
                if expected_content_fingerprint is not None
                else content_fingerprint(old_content) if old_content is not None else None
            )
            service.save_path(
                chapter["note_path"],
                content,
                expected_fingerprint=expected_fingerprint,
                if_absent=old_content is None,
                operation_id=resolved_operation_id,
                expected_revision_id=expected_revision_id,
                expected_updated_at=expected_updated_at,
                author=author,
                operation_args_hash=operation_args_hash,
                chapter_changes=changes,
                pre_write_check=pre_write_check,
                after_update=after_update,
            )
            updated = self.store.get_chapter(chapter_id)
            return self._with_content(updated) if updated is not None else None

        rollback_state: dict[str, Any] = {}
        try:
            if pre_write_check is not None or after_update is not None:
                with self.store.transaction(immediate=True):
                    updated = self._update_impl(
                        chapter_id,
                        expected_revision_id=expected_revision_id,
                        expected_updated_at=expected_updated_at,
                        expected_content_fingerprint=expected_content_fingerprint,
                        pre_write_check=pre_write_check,
                        after_update=after_update,
                        content=content,
                        content_supplied=content_supplied,
                        author=author,
                        rollback_state=rollback_state,
                        **changes,
                    )
            else:
                updated = self._update_impl(
                    chapter_id,
                    expected_revision_id=expected_revision_id,
                    expected_updated_at=expected_updated_at,
                    expected_content_fingerprint=expected_content_fingerprint,
                    content=content,
                    content_supplied=content_supplied,
                    author=author,
                    rollback_state=rollback_state,
                    **changes,
                )
        except Exception:
            if rollback_state:
                self._restore_content_if_untouched(
                    rollback_state["full_path"],
                    written=rollback_state["written"],
                    old_content=rollback_state["old_content"],
                )
            raise
        return self._with_content(updated) if updated is not None else None

    def _update_impl(
        self,
        chapter_id: str,
        *,
        expected_revision_id: str | None,
        expected_updated_at: str | None,
        expected_content_fingerprint: str | None,
        pre_write_check: Callable[[], None] | None = None,
        after_update: Callable[[dict[str, Any]], None] | None = None,
        content: str | None,
        content_supplied: bool,
        author: str,
        rollback_state: dict[str, Any],
        **changes: Any,
    ) -> dict[str, Any] | None:
        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            return None
        if content_supplied:
            raise StoryDocumentError("chapter content writes must go through DocumentService")
        if expected_revision_id is not None and expected_revision_id != chapter["current_revision_id"]:
            raise StoryStateError(
                f"revision conflict: expected {expected_revision_id}, current {chapter['current_revision_id']}"
            )
        old_content = get_note_content(str(self.notes_root), chapter["note_path"])
        if expected_content_fingerprint is not None:
            if old_content is None or content_fingerprint(old_content) != expected_content_fingerprint:
                raise StoryStateError("chapter content fingerprint conflict")
        if pre_write_check is not None:
            pre_write_check()
        updated = self.store.update_chapter(
            chapter_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
            author=author,
            **changes,
        )
        if after_update is not None and updated is not None:
            after_update(updated)
        return updated

    def _restore_content_if_untouched(
        self, full_path: Path, *, written: str | None, old_content: str | None
    ) -> None:
        """Roll our write back only if the file still holds exactly what we wrote.

        The previous version restored `old_content` on *any* store failure. When the
        store rejected the update because it had already accepted a concurrent
        commit, that restore overwrote the other author's text with our stale base
        (reproduced as audit F05, `file_after_conflict = "base"`). A rollback must
        never be able to eat someone else's work, so if the bytes on disk are not
        ours we leave them and report the conflict instead.
        """
        try:
            current = full_path.read_text(encoding="utf-8") if full_path.exists() else None
        except OSError:
            logger.warning("chapter rollback skipped: could not read %s", full_path)
            return
        if current != written:
            logger.warning(
                "chapter rollback skipped: %s no longer holds the rejected write", full_path
            )
            return
        self._restore_content(full_path, old_content)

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
