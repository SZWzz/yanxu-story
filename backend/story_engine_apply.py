"""Atomic application of a previously staged Story Engine ChangeSet.

This module deliberately has no approval policy.  The caller must be an existing
ReviewService commit path; this module revalidates the staged source and applies
all domain mutations inside the caller's active SQLite transaction.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .story_engine_changes import (
    RULE_VERSION,
    SCHEMA_VERSION,
    StoryEngineChangeError,
    StoryEngineChangeService,
)
from .story_engine_queries import StoryQueryScope
from .story_material_field_service import MaterialFieldService
from .story_material_profile_schema import material_profile_values, profile_writer
from .story_state_base import StoryStateError


_SCOPE_FIELDS = frozenset({
    "project_id", "viewer_entity_id", "story_position_id", "reader_position_id",
    "filtered", "session_id", "mode",
})
_PAYLOAD_FIELDS = frozenset({
    "schema_version", "rule_version", "intent_category", "actions", "read_set",
    "source_fingerprint", "request_hash", "scope",
})
_CHAPTER_SOURCE_FIELDS = frozenset({"chapter_id", "revision_id", "content_hash"})


class StoryEngineApplyError(StoryStateError):
    """Stable rejection raised before an aggregate Story ChangeSet is applied."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(f"{code}: {message or code}")


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def validate_story_changeset_proposal(
    store: Any,
    proposal: Mapping[str, Any],
    *,
    notes_root: str | Path | None,
    allow_file_backed: bool,
) -> dict[str, Any]:
    """Recheck both the frozen scope and any server-bound settlement source."""
    preview = validate_story_changeset_payload(
        store, proposal.get("payload") or {}, notes_root=notes_root, allow_file_backed=allow_file_backed,
    )
    prefix = "continuity:settlement_resync:"
    operation = str(proposal.get("operation_id") or "")
    key = str(proposal.get("idempotency_key") or "")
    if not operation.startswith(prefix) and not key.startswith(prefix):
        return preview

    # This existing key also identifies pre-upgrade proposals. The two IDs
    # point to an append-only settlement; retries may have a suffix.
    from .story_continuity_service import ChapterSettlementService, SettlementError

    chapter_id, _, rest = operation.removeprefix(prefix).partition(":")
    settlement_id = rest.partition(":")[0]
    if operation != key or not settlement_id or proposal.get("actor") != "continuity:settlement_resync":
        raise StoryEngineApplyError("validation_expired", "无法核实原章末回顾。")
    chapter = store.get_chapter(chapter_id)
    if not chapter:
        raise StoryEngineApplyError("validation_expired", "找不到回顾对应的章节。")
    service = ChapterSettlementService(store, notes_root)
    try:
        service.require_canon_source(chapter, settlement_id)
    except SettlementError as exc:
        raise StoryEngineApplyError("validation_expired", exc.message) from exc

    adopted = service.adopted_settlement_actions(chapter_id, settlement_id)
    targets = {}
    for action in preview["actions"]:
        if action["action_id"] in adopted:
            raise StoryEngineApplyError("validation_expired", "这份回顾中的部分变更已采用，请重新生成剩余提案。")
        target = action["target"]["id"]
        if action["type"] == "record_fact":
            name = (store.get_entity(target) or {}).get("name")
        elif action["type"] == "update_thread_status":
            name = (store.get_thread(target) or {}).get("title")
        else:
            raise StoryEngineApplyError("validation_blocked", "回顾提案中有不支持的变更。")
        if not name:
            raise StoryEngineApplyError("validation_expired", "找不到提案对应的资料或故事线。")
        targets[action["action_id"]] = name
    preview["settlement_review"] = {
        "chapter_id": chapter_id,
        "settlement_id": settlement_id,
        "chapter_title": chapter["title"],
        "targets": targets,
    }
    return preview


def validate_story_changeset_payload(
    store: Any,
    payload: Mapping[str, Any],
    *,
    notes_root: str | Path | None = None,
    allow_file_backed: bool = False,
) -> dict[str, Any]:
    """Recompute the full preview/read-set and refuse any staged drift."""

    if not isinstance(payload, Mapping) or frozenset(payload) not in {
        _PAYLOAD_FIELDS, _PAYLOAD_FIELDS | {"chapter_source"}
    }:
        raise StoryEngineApplyError("validation_blocked", "changeset payload fields are invalid")
    if payload.get("schema_version") != SCHEMA_VERSION or payload.get("rule_version") != RULE_VERSION:
        raise StoryEngineApplyError("validation_blocked", "changeset contract or rule version is unsupported")
    if payload.get("intent_category") not in {"explicit_write", "candidate", "chapter_analysis"}:
        raise StoryEngineApplyError("validation_blocked", "changeset intent is unsupported")

    raw_scope = payload.get("scope")
    if not isinstance(raw_scope, Mapping) or set(raw_scope) != _SCOPE_FIELDS:
        raise StoryEngineApplyError("validation_blocked", "changeset scope binding is invalid")
    if raw_scope.get("project_id") != store.project_id:
        raise StoryEngineApplyError("scope_denied", "changeset belongs to another project")
    if not isinstance(raw_scope.get("filtered"), bool):
        raise StoryEngineApplyError("validation_blocked", "changeset scope binding is invalid")
    for key in ("viewer_entity_id", "story_position_id", "reader_position_id", "session_id"):
        value = raw_scope.get(key)
        if value is not None and not isinstance(value, str):
            raise StoryEngineApplyError("validation_blocked", "changeset scope binding is invalid")
    if not isinstance(raw_scope.get("mode"), str):
        raise StoryEngineApplyError("validation_blocked", "changeset scope binding is invalid")

    actions = payload.get("actions")
    expected_read_set = payload.get("read_set")
    expected_source = payload.get("source_fingerprint")
    expected_request = payload.get("request_hash")
    if (
        not isinstance(actions, list)
        or not isinstance(expected_read_set, Mapping)
        or not isinstance(expected_source, str)
        or not isinstance(expected_request, str)
    ):
        raise StoryEngineApplyError("validation_blocked", "changeset source binding is invalid")

    chapter_source = payload.get("chapter_source")
    if "chapter_source" in payload:
        if not isinstance(chapter_source, Mapping) or set(chapter_source) != _CHAPTER_SOURCE_FIELDS:
            raise StoryEngineApplyError("validation_blocked", "chapter source binding is invalid")
        if any(not isinstance(chapter_source.get(key), str) or not chapter_source[key] for key in _CHAPTER_SOURCE_FIELDS):
            raise StoryEngineApplyError("validation_blocked", "chapter source binding is invalid")
        if notes_root is None:
            raise StoryEngineApplyError("validation_expired", "the frozen chapter source cannot be rechecked")
        from .story_engine_evidence import StoryEngineEvidenceService

        chapter_check = StoryEngineEvidenceService(store, notes_root).verify_chapter_snapshot(
            str(chapter_source["chapter_id"]),
            revision_id=str(chapter_source["revision_id"]),
            content_hash=str(chapter_source["content_hash"]),
            scope=StoryQueryScope(**dict(raw_scope)),
        )
        if chapter_check.get("status") != "verified":
            raise StoryEngineApplyError("validation_expired", "the frozen chapter source has moved")
        bound_record = next((
            row for row in expected_read_set.get("records", [])
            if isinstance(row, Mapping)
            and row.get("type") == "chapter_content"
            and row.get("id") == chapter_source["chapter_id"]
        ), None)
        if (
            bound_record is None
            or bound_record.get("revision_id") != chapter_source["revision_id"]
            or bound_record.get("content_hash") != chapter_source["content_hash"]
        ):
            raise StoryEngineApplyError("validation_blocked", "chapter evidence is not part of the changeset read-set")

    request = {"schema_version": SCHEMA_VERSION, "actions": actions}
    scope = StoryQueryScope(**dict(raw_scope))
    try:
        preview = StoryEngineChangeService(
            store, notes_root=str(notes_root) if notes_root is not None else None
        ).simulate(request, scope=scope)
    except StoryEngineChangeError as exc:
        raise StoryEngineApplyError("validation_expired", "the staged changeset no longer validates") from exc

    if (
        preview.get("status") != "valid"
        or preview.get("request_hash") != expected_request
        or preview.get("source_fingerprint") != expected_source
        or _canonical(preview.get("read_set")) != _canonical(expected_read_set)
    ):
        raise StoryEngineApplyError("validation_expired", "the staged changeset source or read-set has moved")

    # File-backed material writes need the existing document journal and recovery
    # owner; until that phase lands, fail closed before touching any domain row.
    if notes_root is not None and not allow_file_backed and any(
        action.get("type") == "set_material_fields" for action in preview["normalized_actions"]
    ):
        raise StoryEngineApplyError("sync_pending", "file-backed material application requires document recovery")

    return preview


def apply_story_changeset(
    store: Any,
    payload: Mapping[str, Any],
    *,
    notes_root: str | Path | None = None,
    allow_file_backed: bool = False,
    actor: str | None = None,
) -> dict[str, Any]:
    """Apply a whole ChangeSet atomically; Story Commit is created by ReviewService."""

    with store.transaction(immediate=True):
        preview = validate_story_changeset_payload(
            store,
            payload,
            notes_root=notes_root,
            allow_file_backed=allow_file_backed,
        )
        applied: list[dict[str, Any]] = []
        for action in preview["normalized_actions"]:
            action_type = str(action["type"])
            if action_type == "set_material_fields":
                result = _apply_material_fields(store, action)
            elif action_type == "record_event":
                metadata: dict[str, Any] = {}
                participants = list(action.get("participant_entity_ids") or [])
                if participants:
                    metadata["participant_entity_ids"] = participants
                event = store.create_event(
                    title=action["title"],
                    summary=action.get("summary", ""),
                    position_id=action["position_id"],
                    occurrence=action.get("occurrence", "occurred"),
                    evidence=action.get("evidence", []),
                    metadata=metadata,
                )
                result = {"created_id": str(event["id"])}
            elif action_type == "record_relationship_episode":
                episode = store.add_relationship_episode(
                    str(action["relationship_id"]),
                    status=str(action["status"]),
                    start_position_id=action["start_position_id"],
                    end_position_id=action.get("end_position_id"),
                    occurrence=str(action.get("occurrence", "occurred")),
                    notes=str(action.get("notes", "")),
                    evidence=action.get("evidence", []),
                )
                result = {"created_id": str(episode["id"])}
            elif action_type == "record_cognition":
                cognition = store.record_cognition(
                    str(action["knower_entity_id"]),
                    record_type=str(action["record_type"]),
                    record_id=str(action["record_id"]),
                    stance=str(action["stance"]),
                    content=str(action.get("content", "")),
                    from_position_id=action["from_position_id"],
                    until_position_id=action.get("until_position_id"),
                    evidence=action.get("evidence", []),
                )
                result = {"created_id": str(cognition["id"])}
            elif action_type == "record_disclosure":
                disclosure = store.record_disclosure(
                    record_type=str(action["record_type"]),
                    record_id=str(action["record_id"]),
                    audience="reader",
                    position_id=action["position_id"],
                    evidence=action.get("evidence", []),
                )
                result = {"created_id": str(disclosure["id"])}
            elif action_type == "record_resource_delta":
                delta = store.record_resource_delta(
                    entity_id=str(action["entity_id"]),
                    name=str(action["name"]),
                    category=str(action.get("category", "item")),
                    unit=str(action.get("unit", "")),
                    chapter_id=action.get("chapter_id"),
                    position_id=action.get("position_id"),
                    delta_type=str(action.get("delta_type", "set")),
                    value_after=str(action.get("value_after", "")),
                    quantity_after=action.get("quantity_after"),
                    quantity_delta=action.get("quantity_delta"),
                    status_badge=action.get("status_badge"),
                    evidence_paragraph=action.get("evidence_paragraph"),
                    note=str(action.get("note", "")),
                )
                result = {"created_id": str(delta["id"])}
            elif action_type == "record_fact":
                predicate = str(action.get("predicate") or "fact").strip() or "fact"
                raw_object_value = action.get("object_value")
                object_value = (
                    str(raw_object_value).strip() or None
                    if raw_object_value is not None
                    else None
                )
                raw_object_entity_id = action.get("object_entity_id")
                object_entity_id = (
                    str(raw_object_entity_id).strip() or None
                    if raw_object_entity_id is not None
                    else None
                )
                source_stamp = str(action.get("source_stamp") or "").strip() or None
                notes = str(action.get("notes") or "").strip()
                if str(actor or "").strip() == "continuity:settlement_resync":
                    source_stamp = source_stamp or "continuity:settlement_resync"
                    notes = notes or "来自章节结算同步提案；作者采用后写入。"
                fact = store.create_fact(
                    subject_entity_id=str(action["subject_entity_id"]),
                    predicate=predicate,
                    object_entity_id=object_entity_id,
                    object_value=object_value,
                    evidence=action.get("evidence", []),
                    source="ai-proposal",
                    confidence="probable",
                    source_stamp=source_stamp,
                    notes=notes,
                )
                result = {"created_id": str(fact["id"])}
            elif action_type == "update_thread_status":
                current = store.get_thread(str(action["thread_id"]))
                if current is None:
                    raise StoryEngineApplyError("validation_expired", "thread disappeared")
                updated = store.update_thread(
                    str(action["thread_id"]),
                    expected_revision_id=str(current["revision_id"]),
                    status=str(action["status"]).strip().lower(),
                )
                result = {"created_id": str(updated["id"])}
            else:
                node = store.add_thread_node(
                    str(action["thread_id"]),
                    stage=str(action["stage"]),
                    event_id=str(action["event_id"]),
                    position_id=action["position_id"],
                    occurrence=action.get("occurrence"),
                    note=str(action.get("note", "")),
                    evidence=action.get("evidence", []),
                )
                result = {"created_id": str(node["id"])}
            applied.append({"action_id": str(action["action_id"]), "type": action_type, **result})

        return {
            "schema_version": SCHEMA_VERSION,
            "source_fingerprint": preview["source_fingerprint"],
            "actions": applied,
        }


class _PreparedDocuments(Exception):
    def __init__(self, files: list[dict[str, Any]], affected_records: list[str]) -> None:
        self.files = files
        self.affected_records = affected_records


def prepare_story_engine_documents(
    store: Any,
    payload: Mapping[str, Any],
    *,
    notes_root: str | Path,
) -> dict[str, Any]:
    """Render all material document targets from a rolled-back DB projection."""

    from .document_service import DocumentService
    from .story_material_field_service import MaterialFieldService
    from .story_material_markdown import parse_marker, render_extension_block, upsert_block
    from .story_material_sync import material_document_path
    from .story_record_markdown import prepare_story_entity_document_update

    root = Path(notes_root).expanduser().resolve()
    documents = DocumentService(store, root)
    plans: dict[str, dict[str, str | None]] = {}
    affected_records: set[str] = set()

    def read_document(path: str) -> tuple[str, str | None]:
        normalized = documents.normalize_path(path)
        target = documents.target_for(normalized)
        if target.is_symlink():
            raise StoryEngineApplyError("document_unverifiable", "a linked document uses a symbolic link")
        if not target.exists():
            return normalized, None
        if not target.is_file():
            raise StoryEngineApplyError("document_unverifiable", "a linked document is not a regular file")
        try:
            return normalized, target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise StoryEngineApplyError("document_unverifiable", "a linked document cannot be read") from exc

    class _RollbackPrepared(Exception):
        pass

    try:
        with store.transaction(immediate=True):
            preview = validate_story_changeset_payload(
                store, payload, notes_root=root, allow_file_backed=True
            )
            apply_story_changeset(
                store, payload, notes_root=root, allow_file_backed=True
            )
            material_actions = [
                item
                for item in preview["normalized_actions"]
                if item.get("type") == "set_material_fields"
            ]
            fields = MaterialFieldService(store)

            for action in material_actions:
                entity_id = str(action["entity_id"])
                affected_records.add(f"entity:{entity_id}")
                entity = store.get_entity(entity_id)
                if entity is None:
                    raise StoryEngineApplyError("validation_expired", "material target disappeared")

                if action.get("core") or action.get("profile"):
                    source = (entity.get("metadata") or {}).get("story_rule_source")
                    if isinstance(source, Mapping) and source:
                        path, disk_before = read_document(str(source.get("document_path") or ""))
                        prior = plans.get(path)
                        if prior is not None and prior["before"] != disk_before:
                            raise StoryEngineApplyError("document_stale", "linked document changed during preparation")
                        current_content = (
                            str(prior["after"]) if prior is not None else str(disk_before or "")
                        )
                        prepared = prepare_story_entity_document_update(
                            root,
                            store,
                            entity,
                            entity,
                            content_override=current_content,
                        )
                        if prepared is None:
                            raise StoryEngineApplyError("document_unverifiable", "linked entity source disappeared")
                        plans[path] = {
                            "before": disk_before,
                            "after": str(prepared["after"]),
                        }

                extensions = action.get("extensions")
                if isinstance(extensions, Mapping) and extensions:
                    path, disk_before = read_document(material_document_path("material_extension"))
                    prior = plans.get(path)
                    if prior is not None and prior["before"] != disk_before:
                        raise StoryEngineApplyError("document_stale", "linked document changed during preparation")
                    current_content = str(prior["after"] if prior is not None else (disk_before or ""))
                    type_row = fields._type_row_for(entity)
                    value_projection = fields.read_values(entity_id)
                    field_values = fields._extension_field_values(
                        entity, value_projection.get("values") or {}
                    )
                    block = render_extension_block(
                        entity_id,
                        type_id=str(type_row["id"]),
                        type_label=str(type_row["label"]),
                        field_values=field_values,
                    )
                    body = [line for line in block.split("\n")[1:] if parse_marker(line) is None]
                    updated = upsert_block(current_content, "material_extension", entity_id, body)
                    plans[path] = {"before": disk_before, "after": updated}

            files = [
                {"path": path, "before": item["before"], "after": item["after"]}
                for path, item in sorted(plans.items())
                if item["before"] != item["after"]
            ]
            raise _RollbackPrepared()
    except _RollbackPrepared:
        # The sentinel exits the SQLite context as an exception, rolling back every
        # simulated repository write while keeping the pure rendered file targets.
        pass

    return {
        "files": files,
        "affected_records": sorted(affected_records),
        "source_fingerprint": str(preview["source_fingerprint"]),
        "request_hash": str(preview["request_hash"]),
    }


def _apply_material_fields(
    store: Any,
    action: Mapping[str, Any],
) -> dict[str, Any]:
    entity_id = str(action["entity_id"])
    current = store.get_entity(entity_id)
    if current is None:
        raise StoryEngineApplyError("validation_expired", "material target disappeared")
    before_values: dict[tuple[str, str], Any] = {}
    changes: list[dict[str, Any]] = []

    core = dict(action.get("core") or {})
    if core:
        before_values.update({("core", key): current.get(key) for key in core})
        current = store.update_entity(
            entity_id,
            expected_revision_id=str(current["revision_id"]),
            **core,
        )
        changes.extend(
            {"field_kind": "core", "field_id": key, "before": before_values[("core", key)], "after": value}
            for key, value in core.items()
        )

    profile = dict(action.get("profile") or {})
    if profile:
        before_profile = material_profile_values(store, entity_id, str(current.get("kind") or ""))
        writer = profile_writer(store, str(current.get("kind") or ""))
        if writer is None:
            raise StoryEngineApplyError("validation_blocked", "material profile owner is unavailable")
        writer(
            entity_id,
            {str(key).removeprefix("builtin:"): value for key, value in profile.items()},
            expected_revision_id=str(current["revision_id"]),
        )
        current = store.get_entity(entity_id)
        if current is None:
            raise StoryEngineApplyError("validation_expired", "material target disappeared")
        changes.extend(
            {
                "field_kind": "profile",
                "field_id": key,
                "before": before_profile.get(key),
                "after": value,
            }
            for key, value in profile.items()
        )

    extensions = dict(action.get("extensions") or {})
    if extensions:
        fields = MaterialFieldService(store, notes_root=None)
        before_extensions = fields.read_values(entity_id)["values"]
        fields.write_values(entity_id, extensions, expected_revision_id=str(current["revision_id"]))
        current = store.get_entity(entity_id)
        if current is None:
            raise StoryEngineApplyError("validation_expired", "material target disappeared")
        changes.extend(
            {
                "field_kind": "extension",
                "field_id": key,
                "before": before_extensions.get(key),
                "after": value,
            }
            for key, value in extensions.items()
        )

    position_id = action.get("effective_position_id")
    if position_id and changes:
        evidence = list(action.get("evidence") or [])
        for change in changes:
            change["evidence"] = evidence
        store.record_story_state_changes(
            entity_id=entity_id,
            effective_position_id=str(position_id),
            changes=changes,
            source="author",
        )

    return {"entity_id": entity_id, "revision_id": str(current["revision_id"])}
