"""Coordinate world-rule profile persistence with the linked world Markdown block."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from .story_documents import content_fingerprint
from .story_rule_documents import STORY_ENTRY_DEFINITIONS, _write_story_document
from .story_state import StoryRevisionError, StoryStateError
from .story_world_rule_profile_rules import normalize_world_rule_profile
from .utils import validate_path_security


def _document_sync(path: str | None = None, *, changed: bool = False, operation: dict | None = None) -> dict:
    return {
        "path": path,
        "changed": changed,
        "operation_id": operation.get("operation_id") if operation else None,
        "chapter_revision_id": operation.get("chapter_revision_id") if operation else None,
    }


def apply_markdown_world_rule_profile(store: Any, entity_id: str, profile: Any) -> bool:
    """Apply profile fields present in Markdown without changing legacy blocks that omit them."""

    normalized = normalize_world_rule_profile(profile)
    current_profile = store.get_world_rule_profile(entity_id)
    if current_profile.get("profile") == normalized:
        return False
    entity = store.get_entity(entity_id)
    if entity is None:
        raise StoryStateError("entity not found")
    store.update_world_rule_profile(
        entity_id,
        normalized,
        expected_revision_id=entity["revision_id"],
    )
    return True


def update_story_world_rule_profile_record(
    notes_root: str | Path,
    store: Any,
    entity_id: str,
    profile: Any,
    *,
    expected_revision_id: str | None,
) -> dict[str, Any]:
    """Save one structured profile and, when linked, its generated Markdown block."""

    current_entity = store.get_entity(entity_id)
    if current_entity is None:
        raise StoryStateError("entity not found")
    if current_entity.get("kind") != "world_rule":
        raise StoryStateError("world rule profile is only available for world_rule entities")
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
    if expected_revision_id != current_entity.get("revision_id"):
        raise StoryRevisionError("revision_conflict", "revision conflict: the entity version is stale", status=409)

    normalized = normalize_world_rule_profile(profile)
    current_profile = store.get_world_rule_profile(entity_id)
    if current_profile.get("profile") == normalized:
        return {**current_profile, "document_sync": _document_sync()}

    source = (current_entity.get("metadata") or {}).get("story_rule_source")
    if not isinstance(source, dict) or not source:
        updated = store.update_world_rule_profile(
            entity_id, normalized, expected_revision_id=expected_revision_id
        )
        updated["document_sync"] = _document_sync()
        return updated

    source_module = str(source.get("module") or "").strip()
    source_path = str(source.get("document_path") or "").strip()
    definition = STORY_ENTRY_DEFINITIONS.get(source_module)
    if (
        source_module != "world"
        or definition is None
        or source_path != definition["path"]
        or str(source.get("entry_key") or "") != f"entity:{entity_id}"
    ):
        raise StoryRevisionError(
            "story_document_source_conflict", "the linked world-rule document identity is invalid", status=409
        )

    root = Path(notes_root).expanduser().resolve()
    target = (root / source_path).resolve()
    if not validate_path_security(str(root), target):
        raise StoryStateError("invalid story rule document path")
    if not target.is_file():
        raise StoryRevisionError(
            "story_document_source_conflict", "the linked world-rule document is missing", status=409
        )
    try:
        content = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise StoryStateError("failed to read story rule document") from exc

    from .story_record_markdown import _replace_story_entity_block, _story_entity_document_block

    owner = store.get_world_rule_owner(entity_id)
    owner_name = (owner.get("owner_world") or {}).get("name")
    _module, _section, marker, block = _story_entity_document_block(
        current_entity,
        owner_world_name=owner_name,
        world_rule_profile=normalized,
    )
    if _module != source_module:
        raise StoryRevisionError(
            "story_document_source_conflict", "the linked world-rule document identity is invalid", status=409
        )
    new_content = _replace_story_entity_block(content, source_module, marker, block)
    if new_content == content:
        updated = store.update_world_rule_profile(
            entity_id, normalized, expected_revision_id=expected_revision_id
        )
        updated["document_sync"] = _document_sync(source_path)
        return updated

    updated_profile: dict[str, Any] = {}

    def finalize_profile(_document_result: dict[str, Any]) -> None:
        updated_profile.update(
            store.update_world_rule_profile(
                entity_id, normalized, expected_revision_id=expected_revision_id
            )
        )

    operation = _write_story_document(
        store,
        root,
        source_path,
        new_content,
        expected_fingerprint=content_fingerprint(content),
        before_finalize=finalize_profile,
    )
    updated_profile["document_sync"] = _document_sync(source_path, changed=True, operation=operation)
    return updated_profile
