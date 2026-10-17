"""Shared coordination for Story records and their author-facing documents.

The store remains the authority for structured values and the existing document,
chapter, and marker protocols remain the only writers. This module resolves the
server-owned source identity and routes callers through those protocols.
"""

from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from pathlib import Path
import re
from typing import Any, Mapping

from .document_service import DocumentService
from .story_record_markdown import (
    sync_story_record,
    sync_story_rule_documents,
    update_story_entity_record,
    update_story_relationship_record,
)
from .story_rule_documents import (
    STORY_ENTRY_DEFINITIONS,
    parse_story_rule_content,
    story_rule_module_for_path,
)
from .story_state import StoryStateError


def _record_target(proposal: Mapping[str, Any]) -> tuple[str, str]:
    kind = str(proposal.get("kind") or "").strip().lower()
    payload = proposal.get("payload") or {}
    if not isinstance(payload, Mapping):
        return "", ""
    record_type = kind.split("_", 1)[0]
    if kind == "material_update":
        record_type = "entity"
    if record_type == "relation":
        record_type = "relationship"
    id_key = {
        "entity": "entity_id",
        "relationship": "relationship_id",
        "fact": "fact_id",
        "thread": "thread_id",
    }.get(record_type, "")
    return record_type, str(payload.get(id_key) or "").strip() if id_key else ""


def preview_record_change(
    store: Any,
    notes_root: str | Path | None,
    proposal: Mapping[str, Any],
    *,
    operation_id: str | None = None,
) -> dict[str, Any]:
    """Freeze the server-resolved record/source identity used by a write preview."""

    record_type, record_id = _record_target(proposal)
    getter = {
        "entity": store.get_entity,
        "relationship": store.get_relationship,
        "fact": store.get_fact,
        "thread": store.get_thread,
    }.get(record_type)
    record = getter(record_id) if getter is not None and record_id else None
    source = (record.get("metadata") or {}).get("story_rule_source") if record else None
    source_result: dict[str, Any] | None = None
    if isinstance(source, Mapping) and source:
        module = str(source.get("module") or "").strip()
        definition = STORY_ENTRY_DEFINITIONS.get(module)
        source_path = str(source.get("document_path") or "").strip()
        expected_key = f"{record_type}:{record_id}"
        if (
            definition is None
            or source_path != str(definition["path"])
            or str(source.get("entry_key") or "") != expected_key
        ):
            raise StoryStateError("the linked Story document identity is invalid")
        if notes_root is not None:
            target = (Path(notes_root).expanduser().resolve() / source_path).resolve()
            if not target.is_file():
                raise StoryStateError("the linked Story document is missing")
            fingerprint = DocumentService(store, notes_root).current_fingerprint_by_path(source_path)
        else:
            fingerprint = None
        source_result = {
            "module": module,
            "path": source_path,
            "entry_key": expected_key,
            "fingerprint": fingerprint,
        }
    profile_revisions: dict[str, str] = {}
    if record_type == "entity" and record is not None:
        profile_getters = {
            "character": store.get_character_profile,
            "world_rule": store.get_world_rule_profile,
            "world": store.get_world_profile,
            "organization": store.get_organization_profile,
            "faction": store.get_faction_profile,
            "place": store.get_place_profile,
            "location": store.get_place_profile,
            "term": store.get_term_profile,
            "object": store.get_object_profile,
            "item": store.get_object_profile,
        }
        profile_getter = profile_getters.get(str(record.get("kind") or ""))
        if profile_getter is not None:
            profile = profile_getter(record_id)
            revision = str(profile.get("revision_id") or "")
            if revision:
                profile_revisions[str(record.get("kind") or "")] = revision
    source_fingerprint = str((source_result or {}).get("fingerprint") or "")
    approval_baseline = {
        "target_id": record_id or None,
        "record_type": record_type,
        "record_revision": str(record.get("revision_id") or "") or None if record else None,
        "record_updated_at": str(record.get("updated_at") or "") or None if record else None,
        "entity_revision": (
            str(record.get("revision_id") or "") or None
            if record_type == "entity" and record else None
        ),
        "profile_revisions": profile_revisions,
        "file_fingerprint": source_fingerprint or None,
        "source_fingerprint": source_fingerprint or None,
    }
    return {
        "project_id": store.project_id,
        "operation_id": str(operation_id or "") or None,
        "proposal_id": str(proposal.get("id") or "") or None,
        "record_type": record_type,
        "record_id": record_id or None,
        "record_revision": str(record.get("revision_id") or "") or None if record else None,
        "source": source_result,
        "approval_baseline": approval_baseline,
    }


def commit_record_change(
    store: Any,
    notes_root: str | Path | None,
    proposal: Mapping[str, Any],
    *,
    operation_id: str | None = None,
) -> dict[str, Any]:
    """Apply supported typed record writes through their existing source protocol."""

    kind = str(proposal.get("kind") or "").strip().lower()
    payload = proposal.get("payload") or {}
    if not isinstance(payload, Mapping):
        raise StoryStateError(f"{kind} proposal payload must be an object")
    root = Path(notes_root).expanduser().resolve() if notes_root is not None else None

    if kind == "entity_update":
        entity_id = str(payload.get("entity_id") or "").strip()
        if not entity_id:
            raise StoryStateError("entity_update proposal requires entity_id")
        before = proposal.get("before") or {}
        changes = dict(payload.get("changes") or {})
        entity = update_story_entity_record(
            root or store.vault_root,
            store,
            entity_id,
            expected_revision_id=payload.get("expected_revision_id") or before.get("revision_id"),
            expected_updated_at=payload.get("expected_updated_at") or before.get("updated_at"),
            **changes,
        )
        return {"entity": entity}

    if kind == "relationship_update":
        relationship_id = str(payload.get("relationship_id") or "").strip()
        if not relationship_id:
            raise StoryStateError("relationship_update proposal requires relationship_id")
        before = proposal.get("before") or {}
        relationship = update_story_relationship_record(
            root or store.vault_root,
            store,
            relationship_id,
            expected_revision_id=payload.get("expected_revision_id") or before.get("revision_id"),
            expected_updated_at=payload.get("expected_updated_at") or before.get("updated_at"),
            **dict(payload.get("changes") or {}),
        )
        return {"relationship": relationship}

    if kind == "entity_create":
        entity_payload = payload.get("entity")
        if not isinstance(entity_payload, Mapping):
            raise StoryStateError("entity_create proposal payload must contain entity")
        from .story_material_profile_schema import (
            merge_profile_values,
            normalize_profile_patch,
            profile_writer,
        )

        entity_kind = str(entity_payload.get("kind", "")).strip().lower()
        raw_profile = entity_payload.get("profile")
        profile_patch = normalize_profile_patch(entity_kind, raw_profile) if raw_profile is not None else {}
        writer = profile_writer(store, entity_kind) if profile_patch else None
        if profile_patch and writer is None:
            raise StoryStateError("material_profile_not_supported_for_entity_kind")

        with store.transaction(immediate=True):
            entity = store.create_entity(
                kind=entity_kind,
                name=entity_payload.get("name", ""),
                summary=entity_payload.get("summary", ""),
                aliases=entity_payload.get("aliases", []),
                status=entity_payload.get("status", "active"),
                metadata=entity_payload.get("metadata", {}),
            )
            profile_record = None
            if writer is not None:
                profile_record = writer(
                    str(entity["id"]),
                    merge_profile_values({}, profile_patch),
                    expected_revision_id=str(entity.get("revision_id") or ""),
                )
                refreshed = store.get_entity(str(entity["id"]))
                if refreshed is None:
                    raise StoryStateError("entity not found after profile creation")
                entity = refreshed
            if root is not None:
                entity["document_sync"] = sync_story_record(root, store, "entity", entity)
            result = {"entity": entity}
            if profile_record is not None:
                result["profile"] = profile_record
            return result

    if kind in {"relationship_create", "fact_create", "thread_create", "fact", "relationship", "relation"}:
        record_type = "relationship" if kind in {"relationship", "relation"} else kind.split("_", 1)[0]
        if record_type == "relationship":
            changes = dict(payload.get("changes") or payload)
            relationship = store.create_relationship(**changes)
            if root is not None:
                relationship["document_sync"] = sync_story_record(root, store, "relationship", relationship)
            return {"relationship": relationship}
        if record_type == "fact":
            if kind == "fact":
                changes = {
                    "subject_entity_id": payload.get("subject_entity_id", ""),
                    "predicate": payload.get("predicate", ""),
                    "object_entity_id": payload.get("object_entity_id"),
                    "object_value": payload.get("object_value"),
                    "status": payload.get("status", "active"),
                    "evidence": payload.get("evidence", []),
                    "valid_from": payload.get("valid_from"),
                    "valid_to": payload.get("valid_to"),
                    "source": "author",
                    "confidence": payload.get("confidence", "confirmed"),
                    "source_stamp": payload.get("source_stamp", payload.get("revision_id", "proposal")),
                    "notes": payload.get("notes", ""),
                }
            else:
                changes = dict(payload.get("changes") or {})
            fact = store.create_fact(**changes)
            if root is not None:
                fact["document_sync"] = sync_story_record(root, store, "fact", fact)
            return {"fact": fact}
        if record_type == "thread":
            thread = store.create_thread(**dict(payload.get("changes") or {}))
            if root is not None:
                thread["document_sync"] = sync_story_record(root, store, "thread", thread)
            return {"thread": thread}

    raise StoryStateError(f"unsupported coordinated record change: {kind}")


def commit_material_candidate_change(
    store: Any,
    notes_root: str | Path | None,
    proposal: Mapping[str, Any],
    *,
    expected_revision_id: str,
    changes: Mapping[str, Any],
    profile_changes: Mapping[str, Any],
    extension_suggestions: list[Mapping[str, Any]] | None = None,
    extension_values: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Adopt selected material owners in one preflighted record operation.

    Entity fields and the typed profile share an entity revision. The source,
    profile, field-definition, and entity baselines are checked before either
    owner advances that revision; subsequent writes use the revision produced
    by the prior write so the operation cannot conflict with itself.
    """

    from .story_material_candidates import _field_definition_revision, validate_candidate
    from .story_material_profile_schema import (
        material_profile_schema,
        merge_profile_values,
        profile_reader,
        profile_writer,
    )
    from .story_material_field_service import MaterialFieldService

    with store.transaction(immediate=True):
        validated = validate_candidate(store, proposal)
        entity_id = str(validated["entity_id"])
        entity = store.get_entity(entity_id)
        if entity is None or str(entity.get("revision_id") or "") != str(expected_revision_id):
            raise StoryStateError("material_candidate_revision_moved: entity revision changed")

        payload = proposal.get("payload") if isinstance(proposal.get("payload"), Mapping) else {}
        expected_source = payload.get("expected_source_fingerprint")
        expected_profiles = payload.get("expected_profile_revisions")
        expected_definitions = payload.get("expected_field_definition_revisions")
        expected_extension_definitions = payload.get("expected_extension_definition_revisions")
        current_preview = preview_record_change(
            store,
            notes_root,
            {"kind": "entity_update", "payload": {"entity_id": entity_id}},
        )
        baseline = dict(current_preview.get("approval_baseline") or {})
        if expected_source is not None and str(expected_source or "") != str(baseline.get("source_fingerprint") or ""):
            raise StoryStateError("proposal_stale: linked Story document changed after candidate preview")
        if expected_profiles is not None and dict(expected_profiles or {}) != dict(baseline.get("profile_revisions") or {}):
            raise StoryStateError("proposal_stale: material profile changed after candidate preview")

        kind = str(entity.get("kind") or "")
        schema = material_profile_schema(kind)
        available_definitions = {
            str(path): _field_definition_revision(str(path), kind)
            for path in dict(expected_definitions or {})
        }
        if dict(expected_definitions or {}) != available_definitions:
            raise StoryStateError("proposal_stale: material profile field definition changed")
        if profile_changes and not schema["fields"]:
            raise StoryStateError("material_profile_not_supported_for_entity_kind")

        reader = profile_reader(store, kind) if profile_changes else None
        writer = profile_writer(store, kind) if profile_changes else None
        if profile_changes and (reader is None or writer is None):
            raise StoryStateError("material_profile_not_supported_for_entity_kind")
        profile_record = reader(entity_id) if reader is not None else None
        profile_before_values = dict((profile_record or {}).get("profile") or {})
        next_profile = (
            merge_profile_values(profile_record.get("profile") or {}, profile_changes)
            if profile_record is not None
            else None
        )
        custom_fields = list(extension_suggestions or [])
        extension_writes = dict(extension_values or {})
        field_service = MaterialFieldService(store) if custom_fields or extension_writes else None
        extension_before_values: dict[str, Any] = {}
        extension_type_key = ""
        if field_service is not None:
            extension_snapshot = field_service.read_values(entity_id)
            extension_type_key = str(extension_snapshot["type_key"])
            extension_before_values = dict(extension_snapshot.get("values") or {})
            if extension_writes:
                checked_values = field_service.validate_values(entity_id, extension_writes)
                current_extension_definitions = {
                    field_id: str(field["revision_id"])
                    for field_id, field in checked_values["definitions"].items()
                }
                if not isinstance(expected_extension_definitions, Mapping) or dict(expected_extension_definitions) != current_extension_definitions:
                    raise StoryStateError("proposal_stale: material extension field definition changed")
                extension_writes = dict(checked_values["values"])
            existing_names = {
                str(field["label"]).casefold()
                for field in field_service.list_fields(extension_type_key, include_inactive=True)
                if field.get("owner_entity_id") is None
                or str(field.get("owner_entity_id") or "") == entity_id
            }
            requested_names: set[str] = set()
            for suggestion in custom_fields:
                if not isinstance(suggestion, Mapping):
                    raise StoryStateError("new attribute suggestion must be an object")
                label = str(suggestion.get("name") or "").strip()
                value_type = str(suggestion.get("kind") or "text").strip().lower()
                if not label or "value" not in suggestion:
                    raise StoryStateError("new attribute suggestion requires a name and value")
                if value_type not in {"text", "long_text", "number"}:
                    raise StoryStateError("new attribute suggestion has an unsupported value type")
                folded = label.casefold()
                if folded in existing_names or folded in requested_names:
                    raise StoryStateError(f"material_attribute_already_exists: {label}")
                requested_names.add(folded)

        applied_extension_fields: list[dict[str, str]] = []

        def persist_owners() -> dict[str, Any]:
            current = store.get_entity(entity_id)
            if current is None or str(current.get("revision_id") or "") != str(expected_revision_id):
                raise StoryStateError("material_candidate_revision_moved: entity revision changed")
            if next_profile is not None and writer is not None:
                writer(
                    entity_id,
                    next_profile,
                    expected_revision_id=str(current.get("revision_id") or ""),
                )
                current = store.get_entity(entity_id)
                if current is None:
                    raise StoryStateError("entity not found after profile adoption")
            if changes:
                current = store.update_entity(
                    entity_id,
                    expected_revision_id=str(current.get("revision_id") or ""),
                    expected_updated_at=str(current.get("updated_at") or ""),
                    **dict(changes),
                )
            if field_service is not None:
                for suggestion in custom_fields:
                    field = field_service.create_field(
                        extension_type_key,
                        str(suggestion["name"]),
                        str(suggestion.get("kind") or "text"),
                    )
                    extension_writes[str(field["id"])] = suggestion["value"]
                    applied_extension_fields.append(
                        {"field_id": str(field["id"]), "label": str(field["label"])}
                    )
                if extension_writes:
                    current = store.get_entity(entity_id)
                    if current is None:
                        raise StoryStateError("entity not found before writing extension values")
                    field_service.write_values(
                        entity_id,
                        extension_writes,
                        expected_revision_id=str(current.get("revision_id") or ""),
                    )
                    current = store.get_entity(entity_id)
                    if current is None:
                        raise StoryStateError("entity not found after writing extension values")
            effective_position_id = str(payload.get("effective_position_id") or "").strip()
            if effective_position_id:
                temporal: list[dict[str, Any]] = []

                def add_temporal(field_kind: str, field_id: str, before: Any, after: Any) -> None:
                    before_json = json.dumps(before, ensure_ascii=False, sort_keys=True, default=str)
                    after_json = json.dumps(after, ensure_ascii=False, sort_keys=True, default=str)
                    if before_json == after_json:
                        return
                    temporal.append(
                        {
                            "field_kind": field_kind,
                            "field_id": field_id,
                            "before": before,
                            "after": after,
                            "evidence": ([{"kind": "author_note", "text": str(payload.get("reason") or "")}]
                                         if str(payload.get("reason") or "").strip() else []),
                        }
                    )

                for field_id in changes:
                    if field_id in {"name", "summary"}:
                        add_temporal("core", field_id, entity.get(field_id), changes[field_id])
                if next_profile is not None:
                    for path in profile_changes:
                        field_name = str(path).removeprefix("builtin:")
                        add_temporal(
                            "profile",
                            str(path),
                            profile_before_values.get(field_name),
                            next_profile.get(field_name),
                        )
                for field_id, value in extension_writes.items():
                    add_temporal(
                        "extension", str(field_id), extension_before_values.get(str(field_id)), value
                    )
                if temporal:
                    store.record_story_state_changes(
                        entity_id=entity_id,
                        effective_position_id=effective_position_id,
                        changes=temporal,
                        source=str(proposal.get("actor") or "agent"),
                    )
            return current

        source = (entity.get("metadata") or {}).get("story_rule_source")
        document_sync: dict[str, Any] = {
            "path": None,
            "changed": False,
            "operation_id": None,
            "content_fingerprint": None,
        }
        if isinstance(source, Mapping) and source:
            module = str(source.get("module") or "").strip()
            source_path = str(source.get("document_path") or "").strip()
            definition = STORY_ENTRY_DEFINITIONS.get(module)
            if (
                definition is None
                or source_path != str(definition["path"])
                or str(source.get("entry_key") or "") != f"entity:{entity_id}"
            ):
                raise StoryStateError("the linked Story document identity is invalid")
            if notes_root is None:
                raise StoryStateError("material update requires the linked Story document root")
            from .document_service import DocumentService
            from .story_record_markdown import _replace_story_entity_block, _story_entity_document_block
            from .story_rule_documents import _write_story_document
            from .story_organization_profile_markdown import is_organization_profile_field
            from .story_faction_profile_markdown import is_faction_profile_field
            from .story_place_profile_markdown import is_place_profile_field
            from .story_term_profile_markdown import is_term_profile_field
            from .story_object_profile_markdown import is_object_profile_field
            from .utils import validate_path_security

            root = Path(notes_root).expanduser().resolve()
            target = (root / source_path).resolve()
            if not validate_path_security(str(root), target):
                raise StoryStateError("invalid story rule document path")
            if not target.is_file():
                raise StoryStateError("the linked Story document is missing")
            content = target.read_text(encoding="utf-8")
            profiles = dict((profile_record or {}).get("profile") or {})
            if next_profile is not None:
                profiles = next_profile
            profile_kwargs: dict[str, Any] = {}
            if kind == "character":
                profile_kwargs["character_profile"] = profiles
            elif kind == "world_rule":
                profile_kwargs["world_rule_profile"] = profiles
            elif kind == "world":
                profile_kwargs["world_profile"] = profiles
            elif kind == "organization":
                profile_kwargs["organization_profile"] = profiles
            elif kind == "faction":
                profile_kwargs["faction_profile"] = profiles
            elif kind in {"place", "location"}:
                profile_kwargs["place_profile"] = profiles
            elif kind == "term":
                profile_kwargs["term_profile"] = profiles
            elif kind in {"object", "item"}:
                profile_kwargs["object_profile"] = profiles
            owner_world_name = None
            if kind == "world_rule":
                owner_world_name = (store.get_world_rule_owner(entity_id).get("owner_world") or {}).get("name")
            updated_record = {**entity, **dict(changes)}
            updated_module, _section, marker, block = _story_entity_document_block(
                updated_record, owner_world_name=owner_world_name, **profile_kwargs
            )
            if updated_module != module:
                raise StoryStateError("changing this entity type would move its linked document")
            owned_field = (
                is_organization_profile_field if kind == "organization"
                else is_faction_profile_field if kind == "faction"
                else is_place_profile_field if kind in {"place", "location"}
                else is_term_profile_field if kind == "term"
                else is_object_profile_field if kind in {"object", "item"}
                else None
            )
            content_after = _replace_story_entity_block(
                content, module, marker, block, is_owned_field=owned_field
            )
            fingerprint = DocumentService(store, root).current_fingerprint_by_path(source_path)
            if content_after != content:
                operation = _write_story_document(
                    store,
                    root,
                    source_path,
                    content_after,
                    expected_fingerprint=fingerprint,
                    before_finalize=lambda _result: persist_owners(),
                )
                document_sync = {
                    "path": source_path,
                    "changed": True,
                    "operation_id": operation.get("operation_id"),
                    "content_fingerprint": operation.get("content_fingerprint"),
                }
                current_entity = store.get_entity(entity_id)
            else:
                current_entity = persist_owners()
                document_sync["path"] = source_path
        else:
            current_entity = persist_owners()
        if current_entity is None:
            raise StoryStateError("entity not found after material adoption")

        extension_document_sync: dict[str, Any] = {
            "path": None,
            "changed": False,
            "operation_id": None,
            "content_fingerprint": None,
        }
        if field_service is not None and notes_root is not None:
            from .story_material_sync import sync_material_extension

            field_snapshot = field_service.read_values(entity_id)
            type_row = field_service._type_row_for(current_entity)
            field_values = field_service._extension_field_values(
                current_entity, field_snapshot.get("values") or {}
            )
            receipt = sync_material_extension(
                store,
                notes_root,
                entity_id,
                type_id=str(type_row["id"]),
                type_label=str(type_row["label"]),
                field_values=field_values,
                create_if_missing=True,
            )
            extension_document_sync = {
                "path": receipt["path"],
                "changed": bool(receipt.get("changed")),
                "operation_id": receipt.get("operation_id"),
                "content_fingerprint": receipt.get("fingerprint"),
            }
        return {
            "entity": current_entity,
            "profile": reader(entity_id).get("profile", {}) if profile_changes else None,
            "document_sync": document_sync,
            "extension_document_sync": extension_document_sync,
            "applied_suggestions": applied_extension_fields,
        }


def preflight_rule_document_write(
    store: Any,
    relative_path: str,
    content: str,
) -> dict[str, Any] | None:
    """Reject duplicate explicit marker identities before an Agent write starts."""

    module = story_rule_module_for_path(relative_path)
    if module is None:
        return None
    parsed = parse_story_rule_content(content, store.project_id, module, relative_path)
    seen: set[tuple[str, str]] = set()
    for match in re.finditer(
        r"<!--\s*storyide:(entity|relationship|fact|thread):([^>\s]+)\s*-->",
        content,
        flags=re.IGNORECASE,
    ):
        identity = (match.group(1).lower(), match.group(2).strip())
        if identity in seen:
            raise StoryStateError(
                f"ambiguous stable Story identity: {identity[0]}:{identity[1]} appears more than once"
            )
        seen.add(identity)
    return {"module": module, "valid": bool(parsed.get("valid", True)), "entry_count": int(parsed.get("entry_count") or 0)}


def coordinate_rule_document_write(
    service: DocumentService,
    operation_result: dict[str, Any],
    *,
    sync_fn: Any | None = None,
    author: str = "author",
) -> dict[str, Any] | None:
    """Synchronize a just-written managed rule document inside DocumentService's transaction."""

    path = str(operation_result.get("path") or "")
    module = story_rule_module_for_path(path)
    if module is None:
        return None
    selected_sync = sync_fn or sync_story_rule_documents
    try:
        sync = selected_sync(service.notes_root, service.store)
    except Exception as exc:
        raise StoryStateError(f"rule document source synchronization failed: {exc}") from exc
    module_result = sync.get("documents", {}).get(module, {})
    module_errors = [
        str(error)
        for error in sync.get("errors", [])
        if str(error).startswith(f"{module}:")
    ]
    if module_result.get("valid") is False:
        # An author may save an in-progress, syntactically invalid rule document.
        # Preserve the explicit sync state in the operation receipt; never describe
        # the structured projection as current.
        pass
    elif module_errors or module_result.get("sync_status") == "needs_author_decision":
        raise StoryStateError(
            f"rule document source synchronization failed: {'; '.join(module_errors) or 'identity requires author decision'}"
        )
    serializable = dict(sync)
    serializable["applied_entries"] = {
        key: [asdict(item) if is_dataclass(item) else dict(item) for item in entries]
        for key, entries in (sync.get("applied_entries") or {}).items()
    }
    operation_result["story_sync"] = serializable
    if sync.get("changed"):
        operation_id = str(operation_result.get("operation_id") or "")
        if not operation_id:
            raise StoryStateError("rule document sync is missing its durable operation id")
        operation_result["story_commit"] = service.store.create_commit(
            message=f"同步规则文档 {module} [document-operation:{operation_id}]",
            author=author,
        )
    return sync
