"""Coordinate world-rule ownership writes with their linked Markdown blocks."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from .story_documents import content_fingerprint
from .story_rule_documents import STORY_ENTRY_DEFINITIONS, _write_story_document
from .story_state_base import StoryRevisionError, StoryStateError
from .story_world_rule_markdown import parse_owner_world_field
from .utils import validate_path_security


def resolve_markdown_owner_world_id(store: Any, raw_owner_name: Any) -> str | None:
    """Resolve the optional Markdown owner label within the active project."""

    owner_name = parse_owner_world_field(raw_owner_name)
    if not owner_name:
        return None
    from .story_record_markdown import _resolve_story_entity

    owner = _resolve_story_entity(store.list_entities(kind="world", status=None), owner_name)
    if owner is None:
        raise StoryStateError(f"owner world not found: {owner_name}")
    return str(owner["id"])


def apply_markdown_world_rule_owner(
    store: Any,
    rule_id: str,
    owner_world_id: str | None,
) -> bool:
    """Apply an imported owner label; report whether the relation changed."""

    current_owner = store.get_world_rule_owner(rule_id)
    if current_owner.get("owner_world_id") == owner_world_id:
        return False
    rule = store.get_entity(rule_id)
    if rule is None:
        raise StoryStateError("entity not found")
    store.set_world_rule_owner(
        rule_id,
        owner_world_id,
        expected_revision_id=rule["revision_id"],
    )
    return True


def update_story_world_rule_owner_record(
    notes_root: str | Path,
    store: Any,
    rule_id: str,
    owner_world_id: str | None,
    *,
    expected_revision_id: str | None,
) -> dict[str, Any]:
    """Change one world-rule owner and its generated Markdown field together."""

    current_owner = store.get_world_rule_owner(rule_id)
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
    if expected_revision_id != current_owner["revision_id"]:
        raise StoryRevisionError("revision_conflict", "revision conflict: world rule version is stale", status=409)
    normalized_owner_id = str(owner_world_id or "").strip() or None
    owner_world = store.get_entity(normalized_owner_id) if normalized_owner_id else None
    if normalized_owner_id and owner_world is None:
        raise StoryStateError("owner world must belong to the same project or does not exist")
    if owner_world is not None and owner_world.get("kind") != "world":
        raise StoryStateError("owner must be a world entity")
    if normalized_owner_id == current_owner.get("owner_world_id"):
        return {
            **current_owner,
            "document_sync": {"path": None, "changed": False, "operation_id": None, "chapter_revision_id": None},
        }

    record = store.get_entity(rule_id)
    if record is None:
        raise StoryStateError("entity not found")
    source = (record.get("metadata") or {}).get("story_rule_source")
    if not isinstance(source, Mapping) or not source:
        updated = store.set_world_rule_owner(
            rule_id, normalized_owner_id, expected_revision_id=expected_revision_id
        )
        updated["document_sync"] = {
            "path": None, "changed": False, "operation_id": None, "chapter_revision_id": None,
        }
        return updated

    source_path = str(source.get("document_path") or "").strip()
    definition = STORY_ENTRY_DEFINITIONS.get("world")
    if (
        source.get("module") != "world"
        or definition is None
        or source_path != definition["path"]
        or str(source.get("entry_key") or "") != f"entity:{rule_id}"
    ):
        raise StoryRevisionError(
            "story_document_source_conflict", "the linked world rule document identity is invalid", status=409
        )

    root = Path(notes_root).expanduser().resolve()
    target = (root / source_path).resolve()
    if not validate_path_security(str(root), target):
        raise StoryStateError("invalid story rule document path")
    if not target.is_file():
        raise StoryRevisionError(
            "story_document_source_conflict", "the linked world rule document is missing", status=409
        )
    try:
        content = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise StoryStateError("failed to read story rule document") from exc

    from .story_record_markdown import _replace_story_entity_block, _story_entity_document_block

    owner_name = str(owner_world["name"]) if owner_world is not None else None
    rule_profile = store.get_world_rule_profile(rule_id).get("profile") or {}
    _module, _section, marker, block = _story_entity_document_block(
        record, owner_world_name=owner_name, world_rule_profile=rule_profile
    )
    new_content = _replace_story_entity_block(content, "world", marker, block)

    if new_content == content:
        updated = store.set_world_rule_owner(
            rule_id, normalized_owner_id, expected_revision_id=expected_revision_id
        )
        updated["document_sync"] = {
            "path": source_path, "changed": False, "operation_id": None, "chapter_revision_id": None,
        }
        return updated

    updated_owner: dict[str, Any] = {}

    def finalize_owner(_document_result: dict[str, Any]) -> None:
        updated_owner.update(
            store.set_world_rule_owner(
                rule_id, normalized_owner_id, expected_revision_id=expected_revision_id
            )
        )

    operation = _write_story_document(
        store,
        root,
        source_path,
        new_content,
        expected_fingerprint=content_fingerprint(content),
        before_finalize=finalize_owner,
    )
    updated_owner["document_sync"] = {
        "path": source_path,
        "changed": True,
        "operation_id": operation.get("operation_id"),
        "chapter_revision_id": operation.get("chapter_revision_id"),
    }
    return updated_owner
