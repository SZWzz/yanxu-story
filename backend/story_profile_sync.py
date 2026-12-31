"""Shared document synchronization for profiles that own a set of Markdown fields."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .story_documents import content_fingerprint
from .story_state_base import StoryRevisionError, StoryStateError
from .utils import validate_path_security


def _document_sync(path: str | None = None, *, operation: dict | None = None) -> dict[str, Any]:
    return {
        "path": path,
        "changed": operation is not None,
        "operation_id": operation.get("operation_id") if operation else None,
        "chapter_revision_id": operation.get("chapter_revision_id") if operation else None,
    }


@dataclass(frozen=True)
class ProfileSync:
    """Bind one project's store and its profile methods for a single sync operation.

    The first kind names the canonical profile, followed by any legacy entity kinds.
    Only fields recognized by this profile can be replaced in an author's document.
    """

    store: Any
    kinds: tuple[str, ...]
    module: str
    normalize: Callable[[Any], dict[str, Any]]
    read: Callable[[str], dict[str, Any]]
    write: Callable[..., dict[str, Any]]
    is_owned_field: Callable[[str], bool]

    def apply_markdown(self, entity_id: str, profile: Any) -> bool:
        normalized = self.normalize(profile)
        if self.read(entity_id)["profile"] == normalized:
            return False
        entity = self.store.get_entity(entity_id)
        if entity is None:
            raise StoryStateError("entity not found")
        self.write(entity_id, normalized, expected_revision_id=entity["revision_id"])
        return True

    def update_record(
        self, notes_root: str | Path, entity_id: str, profile: Any, *, expected_revision_id: str | None,
    ) -> dict[str, Any]:
        entity = self.store.get_entity(entity_id)
        if entity is None:
            raise StoryStateError("entity not found")
        kind = self.kinds[0]
        if entity.get("kind") not in self.kinds:
            raise StoryStateError(f"{kind} profile is only available for {' or '.join(self.kinds)} entities")
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
        if expected_revision_id != entity.get("revision_id"):
            raise StoryRevisionError("revision_conflict", "revision conflict: the entity version is stale", status=409)

        normalized = self.normalize(profile)
        current = self.read(entity_id)
        if current["profile"] == normalized:
            return {**current, "document_sync": _document_sync()}

        def save_profile() -> dict[str, Any]:
            return self.write(entity_id, normalized, expected_revision_id=expected_revision_id)

        source = (entity.get("metadata") or {}).get("story_rule_source")
        if not isinstance(source, dict) or not source:
            return {**save_profile(), "document_sync": _document_sync()}

        # The Markdown importer calls back into these profiles, so import the renderer lazily.
        from .story_record_markdown import _replace_story_entity_block, _story_entity_document_block
        from .story_rule_documents import STORY_ENTRY_DEFINITIONS, _write_story_document

        definition = STORY_ENTRY_DEFINITIONS.get(self.module)
        invalid_identity = f"the linked {kind} document identity is invalid"
        if (
            definition is None
            or source.get("module") != self.module
            or source.get("document_path") != definition["path"]
            or str(source.get("entry_key") or "") != f"entity:{entity_id}"
        ):
            raise StoryRevisionError("story_document_source_conflict", invalid_identity, status=409)
        path = str(definition["path"])
        root = Path(notes_root).expanduser().resolve()
        target = (root / path).resolve()
        if not validate_path_security(str(root), target):
            raise StoryStateError("invalid story rule document path")
        if not target.is_file():
            raise StoryRevisionError(
                "story_document_source_conflict", f"the linked {kind} document is missing", status=409,
            )
        try:
            content = target.read_text(encoding="utf-8")
        except OSError as exc:
            raise StoryStateError("failed to read story rule document") from exc

        module, _section, marker, block = _story_entity_document_block(entity, **{f"{kind}_profile": normalized})
        if module != self.module:
            raise StoryRevisionError("story_document_source_conflict", invalid_identity, status=409)
        new_content = _replace_story_entity_block(
            content, module, marker, block, is_owned_field=self.is_owned_field,
        )
        if new_content == content:
            return {**save_profile(), "document_sync": _document_sync(path)}

        updated: dict[str, Any] = {}

        def finalize_profile(_document_result: dict[str, Any]) -> None:
            updated.update(save_profile())

        operation = _write_story_document(
            self.store, root, path, new_content,
            expected_fingerprint=content_fingerprint(content), before_finalize=finalize_profile,
        )
        updated["document_sync"] = _document_sync(path, operation=operation)
        return updated
