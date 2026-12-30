"""Strict, read-only Story ChangeSet validation and simulation."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from collections.abc import Callable, Mapping
from typing import Any

from .story_engine_evidence import StoryEngineEvidenceService
from .story_engine_queries import SCHEMA_VERSION, StoryQueryScope
from .story_material_field_service import MaterialError, MaterialFieldService
from .story_material_profile_schema import material_profile_values, normalize_profile_patch
from .story_state_base import StoryRevisionError, StoryStateError
from .story_state_base import (
    COGNITION_BEARING_RECORD_TYPES,
    ENTITY_STATUSES,
    RELATION_STATUSES,
    SCOPE_RECORD_TYPES,
    STORY_ENTITY_NAME_MAX_CHARS,
    STORY_ENTITY_SUMMARY_MAX_CHARS,
    STORY_QUERY_MAX_CHARS,
    THREAD_STATUSES,
)
from .story_timeline_rules import EPISODE_OCCURRENCES


MAX_CHANGESET_ACTIONS = 16
MAX_CHANGESET_REQUEST_BYTES = 65_536
MAX_CHANGESET_QUOTE_CHARS = 8_000
MAX_CHANGESET_PREVIEW_BYTES = 262_144
MAX_EVENT_PARTICIPANTS = 50
VALIDATION_TOKEN_TTL_SECONDS = 15 * 60
RULE_VERSION = "story-engine-changes.v1"

_ACTION_FIELDS: dict[str, frozenset[str]] = {
    "set_material_fields": frozenset({
        "action_id", "type", "entity_id", "core", "profile", "extensions",
        "effective_position_id", "evidence",
    }),
    "record_event": frozenset({
        "action_id", "type", "title", "summary", "position_id", "occurrence",
        "participant_entity_ids", "evidence",
    }),
    "record_relationship_episode": frozenset({
        "action_id", "type", "relationship_id", "status", "start_position_id",
        "end_position_id", "occurrence", "notes", "evidence",
    }),
    "record_cognition": frozenset({
        "action_id", "type", "knower_entity_id", "record_type", "record_id", "stance",
        "content", "from_position_id", "until_position_id", "evidence",
    }),
    "record_disclosure": frozenset({
        "action_id", "type", "record_type", "record_id", "audience", "position_id", "evidence",
    }),
    "link_storyline_event": frozenset({
        "action_id", "type", "thread_id", "event_id", "stage", "position_id",
        "occurrence", "note", "evidence",
    }),
    "record_resource_delta": frozenset({
        "action_id", "type", "entity_id", "name", "category", "unit", "chapter_id",
        "position_id", "delta_type", "value_after", "quantity_after", "quantity_delta",
        "status_badge", "evidence_paragraph", "note", "evidence",
    }),
    # WP-04：结算同步提案用到的两个受控动作（仍只产候选，作者采用后才落库）。
    "record_fact": frozenset({
        "action_id", "type", "subject_entity_id", "predicate", "object_entity_id",
        "object_value", "evidence",
    }),
    "update_thread_status": frozenset({
        "action_id", "type", "thread_id", "status", "evidence",
    }),
}
_EVIDENCE_FIELDS = frozenset({
    "source", "locator", "quote", "revision_id", "start", "end", "content_hash", "chapter_id",
})
_RECORD_TABLES = {
    "entity": "entities",
    "fact": "facts",
    "relationship": "relationships",
    "relationship_episode": "relationship_episodes",
    "event": "story_events",
    "thread": "threads",
    "thread_node": "story_thread_nodes",
    "chapter": "chapters",
    "asset": "story_assets",
    "catalog": "story_catalogs",
}


class StoryEngineChangeError(ValueError):
    """Stable, machine-readable Story ChangeSet rejection."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


class _Diagnostic(Exception):
    def __init__(self, code: str, message: str, *, needs_position: bool = False) -> None:
        self.code = code
        self.message = message
        self.needs_position = needs_position
        super().__init__(message)


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


class StoryEngineChangeService:
    """Validate, simulate, and stage a versioned aggregate candidate.

    ``simulate`` opens one database read transaction and never writes canon,
    history, proposal rows, files, or Story Commits. ``stage`` writes only an
    existing proposal row; applying that proposal belongs to a later phase.
    """

    def __init__(
        self,
        store: Any,
        notes_root: str | None = None,
        *,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.store = store
        self.notes_root = notes_root
        self.clock = clock or time.time
        self.fields = MaterialFieldService(store)
        self.evidence = (
            StoryEngineEvidenceService(store, notes_root) if notes_root is not None else None
        )

    def simulate(
        self, request: Mapping[str, Any], *, scope: StoryQueryScope | None = None
    ) -> dict[str, Any]:
        clean_request, actions, request_hash = self._normalize_request(request)
        active_scope = scope or StoryQueryScope(project_id=self.store.project_id)
        if active_scope.project_id != self.store.project_id:
            raise StoryEngineChangeError("scope_denied", "scope belongs to another project")

        read_records: dict[tuple[str, str], dict[str, Any]] = {}
        predicates: dict[tuple[str, str], dict[str, Any]] = {}
        diagnostics: list[dict[str, str]] = []
        previews: list[dict[str, Any]] = []
        write_keys: set[tuple[str, str]] = set()
        planned_episodes: dict[str, list[dict[str, Any]]] = {}

        with self.store.transaction():
            for action in actions:
                action_id = str(action["action_id"])
                try:
                    preview, action_writes = self._simulate_action(
                        action,
                        active_scope,
                        read_records,
                        predicates,
                        planned_episodes,
                    )
                except _Diagnostic as exc:
                    diagnostics.append({"action_id": action_id, "code": exc.code, "message": exc.message})
                    continue
                for write_key in action_writes:
                    if write_key in write_keys:
                        raise StoryEngineChangeError(
                            "duplicate_field_write", "the changeset writes the same target field more than once"
                        )
                    write_keys.add(write_key)
                previews.append(preview)

        read_set = {
            "records": sorted(read_records.values(), key=lambda item: (item["type"], item["id"])),
            "predicates": sorted(predicates.values(), key=lambda item: (item["kind"], item["key"])),
        }
        scope_binding = {
            "project_id": active_scope.project_id,
            "viewer_entity_id": active_scope.viewer_entity_id,
            "story_position_id": active_scope.story_position_id,
            "reader_position_id": active_scope.reader_position_id,
            "filtered": active_scope.filtered,
            "session_id": active_scope.session_id,
            "mode": active_scope.mode,
        }
        source_fingerprint = _digest({
            "project_id": self.store.project_id,
            "scope": scope_binding,
            "read_set": read_set,
            "rule_version": RULE_VERSION,
        })
        validation_digest = _digest({
            "schema_version": SCHEMA_VERSION,
            "request_hash": request_hash,
            "source_fingerprint": source_fingerprint,
            "scope": scope_binding,
            "rule_version": RULE_VERSION,
        })
        issued_at = int(self.clock())
        token_payload = {
            "version": 1,
            "digest": validation_digest,
            "expires_at": issued_at + VALIDATION_TOKEN_TTL_SECONDS,
        }
        validation_token = base64.urlsafe_b64encode(_canonical_bytes(token_payload)).decode("ascii").rstrip("=")
        status = (
            "needs_position" if any(item["code"] == "needs_position" for item in diagnostics)
            else "blocked" if diagnostics
            else "valid"
        )
        response: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "rule_version": RULE_VERSION,
            "status": status,
            "request_hash": request_hash,
            "source_fingerprint": source_fingerprint,
            "validation_token": validation_token,
            "validation_expires_at": token_payload["expires_at"],
            "read_set": read_set,
            "actions": previews,
            "normalized_actions": clean_request["actions"],
            "affected": [
                {"type": action["target"]["type"], "id": action["target"]["id"]}
                for action in previews
            ],
            "diagnostics": diagnostics,
            "coverage": {
                "all_actions_simulated": len(previews) == len(actions),
                "action_count": len(actions),
                "explicit_rules_only": True,
                "semantic_inference": "not_evaluated",
            },
        }
        if len(_canonical_bytes(response)) > MAX_CHANGESET_PREVIEW_BYTES:
            raise StoryEngineChangeError("capacity_exceeded", "the complete preview exceeds its byte limit")
        return response

    def validate_token(
        self,
        request: Mapping[str, Any],
        token: str,
        *,
        scope: StoryQueryScope | None = None,
    ) -> dict[str, Any]:
        supplied = self._decode_token(token)
        preview = self.simulate(request, scope=scope)
        if supplied is None or supplied["expires_at"] <= int(self.clock()):
            return {"status": "validation_expired", "diagnostics": preview["diagnostics"]}
        current = self._decode_token(preview["validation_token"])
        if current is None or supplied["digest"] != current["digest"]:
            return {"status": "validation_expired", "diagnostics": preview["diagnostics"]}
        if preview["status"] != "valid":
            return {"status": "validation_expired", "diagnostics": preview["diagnostics"]}
        return {
            "status": "valid",
            "source_fingerprint": preview["source_fingerprint"],
            "validation_expires_at": supplied["expires_at"],
        }

    def stage(
        self,
        request: Mapping[str, Any],
        *,
        idempotency_key: str,
        operation_id: str | None = None,
        scope: StoryQueryScope | None = None,
        intent_category: str = "candidate",
        actor: str = "agent",
        chapter_source: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if intent_category not in {"explicit_write", "candidate", "chapter_analysis"}:
            raise StoryEngineChangeError("invalid_request", "intent_category must be server resolved")
        resolved_actor = self._required_text(actor, "actor")
        if len(resolved_actor) > 200:
            raise StoryEngineChangeError("invalid_request", "actor exceeds its identity limit")
        bound_chapter: dict[str, str] | None = None
        if chapter_source is not None:
            if not isinstance(chapter_source, Mapping) or set(chapter_source) != {
                "chapter_id", "revision_id", "content_hash"
            }:
                raise StoryEngineChangeError("invalid_request", "chapter source binding is invalid")
            if any(not isinstance(chapter_source.get(key), str) or not chapter_source[key] for key in chapter_source):
                raise StoryEngineChangeError("invalid_request", "chapter source binding is invalid")
            bound_chapter = {key: str(chapter_source[key]) for key in (
                "chapter_id", "revision_id", "content_hash"
            )}
            if self.evidence is None:
                raise StoryEngineChangeError("chapter_source_stale", "the frozen chapter source cannot be verified")
            source_check = self.evidence.verify_chapter_snapshot(
                bound_chapter["chapter_id"],
                revision_id=bound_chapter["revision_id"],
                content_hash=bound_chapter["content_hash"],
                scope=scope,
            )
            if source_check.get("status") != "verified":
                code = str(source_check.get("status") or "unverifiable")
                if code not in {"source_stale", "source_changed", "scope_denied"}:
                    code = "chapter_source_stale"
                raise StoryEngineChangeError(code, "the frozen chapter source is no longer current")
        active_scope = scope or StoryQueryScope(project_id=self.store.project_id)
        if bound_chapter is not None and idempotency_key:
            _normalized, _actions, request_hash = self._normalize_request(request)
            scope_binding = {
                "project_id": active_scope.project_id,
                "viewer_entity_id": active_scope.viewer_entity_id,
                "story_position_id": active_scope.story_position_id,
                "reader_position_id": active_scope.reader_position_id,
                "filtered": active_scope.filtered,
                "session_id": active_scope.session_id,
                "mode": active_scope.mode,
            }
            with self.store._connect() as connection:
                existing = connection.execute(
                    "SELECT id FROM proposals WHERE project_id = ? AND idempotency_key = ?",
                    (self.store.project_id, idempotency_key),
                ).fetchone()
            if existing is not None:
                proposal = self.store.get_proposal(str(existing["id"]))
                payload = proposal.get("payload") if isinstance(proposal, Mapping) else None
                if (
                    not isinstance(payload, Mapping)
                    or str(proposal.get("kind") or "") != "story_changeset"
                    or payload.get("chapter_source") != bound_chapter
                    or payload.get("request_hash") != request_hash
                    or payload.get("scope") != scope_binding
                ):
                    raise StoryEngineChangeError(
                        "operation_id_conflict", "the chapter candidate key is bound to different content"
                    )
                if proposal.get("status") not in {"pending", "committed"}:
                    raise StoryEngineChangeError(
                        "chapter_candidate_resolved", "the matching chapter candidate was already resolved"
                    )
                source_check = self.evidence.verify_chapter_snapshot(
                    bound_chapter["chapter_id"],
                    revision_id=bound_chapter["revision_id"],
                    content_hash=bound_chapter["content_hash"],
                    scope=active_scope,
                )
                if source_check.get("status") != "verified":
                    raise StoryEngineChangeError(
                        "chapter_source_stale", "the frozen chapter source moved before the replay"
                    )
                return {
                    "schema_version": SCHEMA_VERSION,
                    "proposal_id": str(proposal["id"]),
                    "kind": str(proposal["kind"]),
                    "status": str(proposal["status"]),
                    "payload_hash": str(proposal.get("payload_hash") or ""),
                    "source_fingerprint": str(payload.get("source_fingerprint") or ""),
                }
        preview = self.simulate(request, scope=scope)
        if preview["status"] != "valid":
            code = "needs_position" if preview["status"] == "needs_position" else "validation_blocked"
            raise StoryEngineChangeError(code, "the changeset must pass validation before staging")
        if bound_chapter is not None:
            source_check = self.evidence.verify_chapter_snapshot(
                bound_chapter["chapter_id"],
                revision_id=bound_chapter["revision_id"],
                content_hash=bound_chapter["content_hash"],
                scope=scope,
            )
            if source_check.get("status") != "verified":
                raise StoryEngineChangeError("chapter_source_stale", "the frozen chapter source moved during staging")
        payload = {
            "schema_version": SCHEMA_VERSION,
            "rule_version": RULE_VERSION,
            "intent_category": intent_category,
            "actions": preview["normalized_actions"],
            "read_set": preview["read_set"],
            "source_fingerprint": preview["source_fingerprint"],
            "request_hash": preview["request_hash"],
            "scope": {
                "project_id": active_scope.project_id,
                "viewer_entity_id": active_scope.viewer_entity_id,
                "story_position_id": active_scope.story_position_id,
                "reader_position_id": active_scope.reader_position_id,
                "filtered": active_scope.filtered,
                "session_id": active_scope.session_id,
                "mode": active_scope.mode,
            },
        }
        if bound_chapter is not None:
            payload["chapter_source"] = bound_chapter
        try:
            proposal = self.store.create_proposal(
                kind="story_changeset",
                payload=payload,
                source_revision=preview["source_fingerprint"],
                before={item["action_id"]: item["before"] for item in preview["actions"]},
                after={item["action_id"]: item["after"] for item in preview["actions"]},
                affected={"records": preview["affected"]},
                risks=[],
                conflicts=[],
                source_fingerprint=preview["source_fingerprint"],
                idempotency_key=idempotency_key,
                actor=resolved_actor,
                operation_id=operation_id,
            )
        except StoryStateError as exc:
            raise StoryEngineChangeError("operation_id_conflict", "proposal idempotency key conflicts") from exc
        return {
            "schema_version": SCHEMA_VERSION,
            "proposal_id": str(proposal["id"]),
            "kind": str(proposal["kind"]),
            "status": str(proposal["status"]),
            "payload_hash": str(proposal.get("payload_hash") or ""),
            "source_fingerprint": preview["source_fingerprint"],
        }

    def _normalize_request(
        self, request: Mapping[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
        if not isinstance(request, Mapping):
            raise StoryEngineChangeError("invalid_request", "request must be an object")
        try:
            encoded = _canonical_bytes(request)
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise StoryEngineChangeError("invalid_request", "request must contain JSON values only") from exc
        if len(encoded) > MAX_CHANGESET_REQUEST_BYTES:
            raise StoryEngineChangeError("capacity_exceeded", "the request exceeds 65,536 UTF-8 bytes")
        if set(request) != {"schema_version", "actions"}:
            raise StoryEngineChangeError("invalid_request", "request fields are strict")
        if request.get("schema_version") != SCHEMA_VERSION:
            raise StoryEngineChangeError("unsupported_contract_version", "unsupported story changeset version")
        raw_actions = request.get("actions")
        if not isinstance(raw_actions, list) or not raw_actions:
            raise StoryEngineChangeError("invalid_request", "actions must be a non-empty array")
        if len(raw_actions) > MAX_CHANGESET_ACTIONS:
            raise StoryEngineChangeError("capacity_exceeded", "a changeset can contain at most 16 actions")

        actions: list[dict[str, Any]] = []
        action_ids: set[str] = set()
        quote_chars = 0
        for raw in raw_actions:
            if not isinstance(raw, Mapping):
                raise StoryEngineChangeError("invalid_request", "each action must be an object")
            action_type = raw.get("type")
            if not isinstance(action_type, str) or action_type not in _ACTION_FIELDS:
                raise StoryEngineChangeError("unsupported_action", "the action type is not registered")
            if set(raw) - _ACTION_FIELDS[action_type] or not {"action_id", "type"} <= set(raw):
                raise StoryEngineChangeError("invalid_request", "action fields are strict")
            action_id = raw.get("action_id")
            if not isinstance(action_id, str) or not action_id.strip() or len(action_id) > 128:
                raise StoryEngineChangeError("invalid_request", "action_id must be non-empty text up to 128 characters")
            action_id = action_id.strip()
            if action_id in action_ids:
                raise StoryEngineChangeError("duplicate_action_id", "action_id values must be unique")
            action_ids.add(action_id)
            evidence = raw.get("evidence", [])
            if not isinstance(evidence, list):
                raise StoryEngineChangeError("invalid_request", "evidence must be an array")
            for reference in evidence:
                if not isinstance(reference, Mapping) or set(reference) - _EVIDENCE_FIELDS:
                    raise StoryEngineChangeError("invalid_request", "evidence references use a strict schema")
                quote = reference.get("quote", "")
                if quote is not None and not isinstance(quote, str):
                    raise StoryEngineChangeError("invalid_request", "evidence quote must be text")
                quote_chars += len(quote or "")
            entry = {**dict(raw), "action_id": action_id, "type": action_type, "evidence": list(evidence)}
            if action_type == "record_fact":
                entry["predicate"] = str(entry.get("predicate") or "fact").strip() or "fact"
                if "object_value" in entry and entry["object_value"] is not None:
                    if not isinstance(entry["object_value"], str):
                        raise StoryEngineChangeError("invalid_request", "object_value must be text")
                    entry["object_value"] = entry["object_value"].strip() or None
                if "object_entity_id" in entry and entry["object_entity_id"] is not None:
                    if not isinstance(entry["object_entity_id"], str):
                        raise StoryEngineChangeError("invalid_request", "object_entity_id must be text")
                    entry["object_entity_id"] = entry["object_entity_id"].strip() or None
            elif action_type == "update_thread_status":
                entry["status"] = str(entry.get("status") or "").strip().lower()
            actions.append(entry)
        if quote_chars > MAX_CHANGESET_QUOTE_CHARS:
            raise StoryEngineChangeError("capacity_exceeded", "evidence quotes exceed 8,000 Unicode characters")
        normalized = {"schema_version": SCHEMA_VERSION, "actions": actions}
        return normalized, actions, _digest(normalized)

    def _simulate_action(
        self,
        action: Mapping[str, Any],
        scope: StoryQueryScope,
        read_records: dict[tuple[str, str], dict[str, Any]],
        predicates: dict[tuple[str, str], dict[str, Any]],
        planned_episodes: dict[str, list[dict[str, Any]]],
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        action_type = str(action["type"])
        if action_type == "set_material_fields":
            return self._set_material_fields(action, scope, read_records, predicates)
        if action_type == "record_event":
            return self._record_event(action, scope, read_records)
        if action_type == "record_relationship_episode":
            return self._record_relationship_episode(action, scope, read_records, predicates, planned_episodes)
        if action_type == "record_cognition":
            return self._record_cognition(action, scope, read_records)
        if action_type == "record_disclosure":
            return self._record_disclosure(action, scope, read_records)
        if action_type == "record_resource_delta":
            return self._record_resource_delta(action, scope, read_records)
        if action_type == "record_fact":
            return self._record_fact(action, scope, read_records)
        if action_type == "update_thread_status":
            return self._update_thread_status(action, scope, read_records)
        return self._link_storyline_event(action, scope, read_records)

    def _set_material_fields(
        self,
        action: Mapping[str, Any],
        scope: StoryQueryScope,
        read_records: dict,
        predicates: dict,
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        entity_id = self._required_id(action.get("entity_id"), "entity_id")
        entity = self.store.get_entity(entity_id)
        if entity is None:
            raise StoryEngineChangeError("reference_not_found", "material target is not in this project")
        self._require_visible("entity", entity_id, scope)
        self._add_version(read_records, "entity", entity)
        core = action.get("core", {})
        profile = action.get("profile", {})
        extensions = action.get("extensions", {})
        if not isinstance(core, Mapping) or not isinstance(profile, Mapping) or not isinstance(extensions, Mapping):
            raise StoryEngineChangeError("invalid_request", "core, profile, and extensions must be objects")
        if not core and not profile and not extensions:
            raise StoryEngineChangeError("invalid_request", "set_material_fields requires at least one field")
        core_after = self._normalize_core_patch(core)
        profile_after: dict[str, Any] = {}
        profile_before: dict[str, Any] = {}
        if profile:
            try:
                profile_after = normalize_profile_patch(str(entity.get("kind") or ""), profile)
                current_profile = material_profile_values(self.store, entity_id, str(entity.get("kind") or ""))
                profile_before = {key: current_profile.get(key) for key in profile_after}
            except StoryStateError as exc:
                raise _Diagnostic("validation_blocked", "built-in profile fields do not match the target schema") from exc
            predicates[("profile_schema", str(entity.get("kind") or ""))] = {
                "kind": "profile_schema",
                "key": str(entity.get("kind") or ""),
                "fingerprint": _digest({"kind": entity.get("kind"), "profile": sorted(profile_after)}),
            }
        extension_after: dict[str, Any] = {}
        extension_before: dict[str, Any] = {}
        extensions_withheld: list[str] = []
        extension_definitions: dict[str, dict[str, Any]] = {}
        if extensions:
            try:
                current_values = self.fields.read_values(entity_id)
                validated = self.fields.validate_values(entity_id, extensions)
            except (MaterialError, StoryStateError) as exc:
                raise _Diagnostic("validation_blocked", "extension field values failed their registered schema") from exc
            extension_after = dict(validated["values"])
            extension_before = {key: current_values["values"].get(key) for key in extension_after}
            extension_definitions = dict(validated["definitions"])
            for field_id, definition in extension_definitions.items():
                read_records[("material_field", field_id)] = {
                    "type": "material_field", "id": field_id,
                    "revision_id": str(definition.get("revision_id") or ""),
                }
                if definition.get("value_type") != "reference":
                    continue
                old_reference = (current_values.get("references") or {}).get(field_id) or {}
                old_target_id = str(old_reference.get("target_entity_id") or "")
                if old_target_id:
                    try:
                        self._require_visible("entity", old_target_id, scope)
                    except StoryEngineChangeError as exc:
                        if exc.code != "scope_denied":
                            raise
                        # Keep the change reviewable without exposing a hidden or
                        # suspended target through the before-value projection.
                        extension_before[field_id] = None
                        extensions_withheld.append(field_id)
                    else:
                        old_target = self.store.get_entity(old_target_id)
                        if old_target is not None:
                            self._add_version(read_records, "entity", old_target)

                new_target_id = str(extension_after.get(field_id) or "")
                if new_target_id:
                    self._require_visible("entity", new_target_id, scope)
                    new_target = self.store.get_entity(new_target_id)
                    if new_target is not None:
                        self._add_version(read_records, "entity", new_target)
        effective_position_id = action.get("effective_position_id")
        position = None
        if effective_position_id:
            position = self._require_position(effective_position_id, read_records)
        evidence, evidence_diagnostics = self._verify_evidence(action.get("evidence", []), scope, read_records)
        if evidence_diagnostics:
            raise _Diagnostic(evidence_diagnostics[0]["code"], evidence_diagnostics[0]["message"])
        after = {
            "core": core_after,
            "profile": profile_after,
            "extensions": extension_after,
            "effective_position_id": position["id"] if position else None,
            "evidence": evidence,
        }
        before = {
            "core": {key: entity.get(key) for key in core_after},
            "profile": profile_before,
            "extensions": extension_before,
            "extensions_withheld": sorted(extensions_withheld),
        }
        writes = [
            (entity_id, f"core.{key}") for key in core_after
        ] + [
            (entity_id, f"profile.{key}") for key in profile_after
        ] + [
            (entity_id, f"extension.{key}") for key in extension_after
        ]
        return {
            "action_id": str(action["action_id"]), "type": "set_material_fields",
            "target": {"type": "entity", "id": entity_id}, "before": before, "after": after,
        }, writes

    def _normalize_core_patch(self, values: Mapping[str, Any]) -> dict[str, Any]:
        allowed = {"name", "summary", "aliases", "status"}
        if set(values) - allowed:
            raise StoryEngineChangeError("invalid_request", "unsupported core material field")
        normalized: dict[str, Any] = {}
        for field, value in values.items():
            if field == "name":
                text = self._required_text(value, "name")
                if len(text) > STORY_ENTITY_NAME_MAX_CHARS:
                    raise _Diagnostic("validation_blocked", "entity name exceeds its field limit")
                normalized[field] = text
            elif field == "summary":
                if not isinstance(value, str):
                    raise StoryEngineChangeError("invalid_request", "summary must be text")
                text = value.strip()
                if len(text) > STORY_ENTITY_SUMMARY_MAX_CHARS:
                    raise _Diagnostic("validation_blocked", "entity summary exceeds its field limit")
                normalized[field] = text
            elif field == "status":
                if not isinstance(value, str) or value not in ENTITY_STATUSES:
                    raise _Diagnostic("validation_blocked", "entity status is not registered")
                normalized[field] = value
            else:
                if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                    raise StoryEngineChangeError("invalid_request", "aliases must be an array of text")
                normalized[field] = [item.strip() for item in value if item.strip()]
        return normalized

    def _record_event(
        self, action: Mapping[str, Any], scope: StoryQueryScope, read_records: dict
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        title = self._required_text(action.get("title"), "title")
        if len(title) > STORY_QUERY_MAX_CHARS:
            raise _Diagnostic("validation_blocked", "event title exceeds its field limit")
        summary = action.get("summary", "")
        if not isinstance(summary, str):
            raise StoryEngineChangeError("invalid_request", "event summary must be text")
        position_id = action.get("position_id")
        if not position_id:
            raise _Diagnostic("needs_position", "an event update needs an explicit story position", needs_position=True)
        position = self._require_position(position_id, read_records)
        occurrence = action.get("occurrence", "occurred")
        if occurrence not in EPISODE_OCCURRENCES:
            raise _Diagnostic("validation_blocked", "event occurrence is not registered")
        participant_ids = action.get("participant_entity_ids", [])
        if (
            not isinstance(participant_ids, list)
            or len(participant_ids) > MAX_EVENT_PARTICIPANTS
            or any(not isinstance(item, str) for item in participant_ids)
        ):
            raise StoryEngineChangeError("invalid_request", "event participants must be a bounded entity ID array")
        normalized_participant_ids: list[str] = []
        for participant_id in participant_ids:
            clean_id = self._required_id(participant_id, "participant_entity_id")
            if clean_id in normalized_participant_ids:
                raise StoryEngineChangeError("invalid_request", "event participant IDs must be unique")
            entity = self.store.get_entity(clean_id)
            if entity is None:
                raise StoryEngineChangeError("reference_not_found", "event participant is not in this project")
            self._require_visible("entity", clean_id, scope)
            self._add_version(read_records, "entity", entity)
            normalized_participant_ids.append(clean_id)
        evidence, evidence_diagnostics = self._verify_evidence(action.get("evidence", []), scope, read_records)
        if evidence_diagnostics:
            raise _Diagnostic(evidence_diagnostics[0]["code"], evidence_diagnostics[0]["message"])
        after = {
            "title": title, "summary": summary.strip(), "position_id": position["id"],
            "occurrence": occurrence, "participant_entity_ids": normalized_participant_ids,
            "evidence": evidence,
        }
        return {
            "action_id": str(action["action_id"]), "type": "record_event",
            "target": {"type": "event", "id": f"pending:{action['action_id']}"},
            "before": None, "after": after,
        }, []

    def _record_relationship_episode(
        self,
        action: Mapping[str, Any],
        scope: StoryQueryScope,
        read_records: dict,
        predicates: dict,
        planned_episodes: dict[str, list[dict[str, Any]]],
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        relationship_id = self._required_id(action.get("relationship_id"), "relationship_id")
        relationship = self.store.get_relationship(relationship_id)
        if relationship is None:
            raise StoryEngineChangeError("reference_not_found", "relationship is not in this project")
        self._require_visible("relationship", relationship_id, scope)
        self._add_version(read_records, "relationship", relationship)
        for endpoint in (relationship.get("source_entity_id"), relationship.get("target_entity_id")):
            self._require_visible("entity", str(endpoint or ""), scope)
            row = self.store.get_entity(str(endpoint or ""))
            if row is not None:
                self._add_version(read_records, "entity", row)
        start_id = action.get("start_position_id")
        end_id = action.get("end_position_id")
        if not start_id:
            raise _Diagnostic("needs_position", "a relationship episode needs a start position", needs_position=True)
        start = self._require_position(start_id, read_records)
        end = self._require_position(end_id, read_records) if end_id else None
        status = action.get("status")
        occurrence = action.get("occurrence", "occurred")
        if status not in RELATION_STATUSES or occurrence not in EPISODE_OCCURRENCES:
            raise _Diagnostic("validation_blocked", "relationship episode status or occurrence is not registered")
        notes = action.get("notes", "")
        if not isinstance(notes, str) or len(notes) > STORY_QUERY_MAX_CHARS:
            raise StoryEngineChangeError("invalid_request", "relationship episode notes must be bounded text")
        existing = self.store.list_relationship_episodes(relationship_id)
        predicate_payload = [
            {key: item.get(key) for key in (
                "id", "status", "start_position_id", "end_position_id", "occurrence", "revision_id", "updated_at"
            )}
            for item in existing
        ]
        predicate_key = f"relationship_episodes:{relationship_id}"
        predicates[("relationship_episodes", relationship_id)] = {
            "kind": "relationship_episodes", "key": predicate_key,
            "fingerprint": _digest(predicate_payload),
        }
        ordinal_ids = [start["id"], *( [end["id"]] if end else [] )]
        for item in existing:
            ordinal_ids.extend([item.get("start_position_id"), item.get("end_position_id")])
        ordinals = self.store._ordinals(self.store._connect(), ordinal_ids)
        interval = self.store._interval(start["id"], end["id"] if end else None, ordinals)
        if interval is None:
            raise _Diagnostic("validation_blocked", "story position order is not explicit enough to validate the interval")
        lower, upper = interval
        if upper is not None and upper <= lower:
            raise _Diagnostic("validation_blocked", "relationship episode end must follow its start")
        for item in [*existing, *planned_episodes.get(relationship_id, [])]:
            old_interval = self.store._interval(item.get("start_position_id"), item.get("end_position_id"), ordinals)
            if item.get("status") == status:
                continue
            if old_interval is None:
                if not item.get("start_position_id") and not item.get("end_position_id"):
                    # The legacy relationship status has no temporal claim yet;
                    # a first explicitly placed phase can establish one.
                    continue
                raise _Diagnostic(
                    "validation_blocked",
                    "an existing contradictory relationship phase cannot be placed in story order",
                )
            if self.store._intervals_conflict(interval, old_interval):
                raise _Diagnostic("episode_overlap", "relationship episode conflicts with an existing phase")
        staged = {
            "status": status, "start_position_id": start["id"],
            "end_position_id": end["id"] if end else None,
        }
        planned_episodes.setdefault(relationship_id, []).append(staged)
        evidence, evidence_diagnostics = self._verify_evidence(action.get("evidence", []), scope, read_records)
        if evidence_diagnostics:
            raise _Diagnostic(evidence_diagnostics[0]["code"], evidence_diagnostics[0]["message"])
        return {
            "action_id": str(action["action_id"]), "type": "record_relationship_episode",
            "target": {"type": "relationship", "id": relationship_id}, "before": None,
            "after": {
                **staged, "occurrence": occurrence, "notes": notes.strip(), "evidence": evidence,
            },
        }, []

    def _record_cognition(
        self, action: Mapping[str, Any], scope: StoryQueryScope, read_records: dict
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        knower_id = self._required_id(action.get("knower_entity_id"), "knower_entity_id")
        knower = self.store.get_entity(knower_id)
        if knower is None:
            raise StoryEngineChangeError("reference_not_found", "cognition knower is not in this project")
        self._require_visible("entity", knower_id, scope)
        self._add_version(read_records, "entity", knower)
        record_type, record_id, target = self._require_record_reference(
            action.get("record_type"), action.get("record_id"), scope, read_records
        )
        if record_type not in COGNITION_BEARING_RECORD_TYPES:
            raise StoryEngineChangeError("reference_type_mismatch", "target record cannot carry cognition")
        from_id = action.get("from_position_id")
        if not from_id:
            raise _Diagnostic("needs_position", "cognition needs an explicit start position", needs_position=True)
        start = self._require_position(from_id, read_records)
        until_id = action.get("until_position_id")
        until = self._require_position(until_id, read_records) if until_id else None
        if until is not None:
            ordinals = self.store._ordinals(
                self.store._connect(), [start["id"], until["id"]]
            )
            if start["id"] not in ordinals or until["id"] not in ordinals:
                raise _Diagnostic("validation_blocked", "cognition position order is unknown")
            if ordinals[until["id"]] <= ordinals[start["id"]]:
                raise _Diagnostic("validation_blocked", "cognition end position must follow its start")
        try:
            stance = self.store._resolve_cognition_stance(action.get("stance"))
        except StoryStateError as exc:
            raise _Diagnostic("validation_blocked", "cognition stance is not registered") from exc
        content = action.get("content", "")
        if not isinstance(content, str) or len(content) > STORY_QUERY_MAX_CHARS:
            raise StoryEngineChangeError("invalid_request", "cognition content must be bounded text")
        evidence, evidence_diagnostics = self._verify_evidence(action.get("evidence", []), scope, read_records)
        if evidence_diagnostics:
            raise _Diagnostic(evidence_diagnostics[0]["code"], evidence_diagnostics[0]["message"])
        return {
            "action_id": str(action["action_id"]), "type": "record_cognition",
            "target": {"type": record_type, "id": record_id}, "before": None,
            "after": {
                "knower_entity_id": knower_id, "record_type": record_type, "record_id": record_id,
                "stance": stance, "content": content.strip(), "from_position_id": start["id"],
                "until_position_id": until["id"] if until else None, "evidence": evidence,
            },
        }, []

    def _record_resource_delta(
        self, action: Mapping[str, Any], scope: StoryQueryScope, read_records: dict
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        from .story_resource_repository import (
            RESOURCE_CATEGORIES,
            RESOURCE_DELTA_TYPES,
            RESOURCE_STATUS_BADGES,
        )

        entity_id = self._required_id(action.get("entity_id"), "entity_id")
        entity = self.store.get_entity(entity_id)
        if entity is None:
            raise StoryEngineChangeError("reference_not_found", "resource target entity is not in this project")
        self._require_visible("entity", entity_id, scope)
        self._add_version(read_records, "entity", entity)

        name = str(action.get("name") or "").strip()
        if not name or len(name) > 160:
            raise StoryEngineChangeError("invalid_request", "resource name must be 1..160 chars")
        category = str(action.get("category") or "item").strip().lower()
        if category not in RESOURCE_CATEGORIES:
            raise StoryEngineChangeError("invalid_request", "unsupported resource category")
        delta_type = str(action.get("delta_type") or "set").strip().lower()
        if delta_type not in RESOURCE_DELTA_TYPES:
            raise StoryEngineChangeError("invalid_request", "unsupported resource delta_type")
        status_badge = str(action.get("status_badge") or "holding").strip().lower()
        if status_badge not in RESOURCE_STATUS_BADGES:
            raise StoryEngineChangeError("invalid_request", "unsupported resource status_badge")
        chapter_id = str(action.get("chapter_id") or "").strip() or None
        if chapter_id and self.store.get_chapter(chapter_id) is None:
            raise StoryEngineChangeError("reference_not_found", "resource chapter is not in this project")

        evidence, evidence_diagnostics = self._verify_evidence(action.get("evidence", []), scope, read_records)
        if evidence_diagnostics:
            raise _Diagnostic(evidence_diagnostics[0]["code"], evidence_diagnostics[0]["message"])

        return {
            "action_id": str(action["action_id"]),
            "type": "record_resource_delta",
            "target": {"type": "entity", "id": entity_id},
            "before": None,
            "after": {
                "entity_id": entity_id,
                "name": name,
                "category": category,
                "unit": str(action.get("unit") or "").strip()[:32],
                "chapter_id": chapter_id,
                "position_id": str(action.get("position_id") or "").strip() or None,
                "delta_type": delta_type,
                "value_after": str(action.get("value_after") or "").strip(),
                "quantity_after": action.get("quantity_after"),
                "quantity_delta": action.get("quantity_delta"),
                "status_badge": status_badge,
                "evidence_paragraph": action.get("evidence_paragraph"),
                "note": str(action.get("note") or "").strip(),
                "evidence": evidence,
            },
        }, []

    def _record_fact(
        self, action: Mapping[str, Any], scope: StoryQueryScope, read_records: dict
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        subject_id = self._required_id(action.get("subject_entity_id"), "subject_entity_id")
        subject = self.store.get_entity(subject_id)
        if subject is None:
            raise StoryEngineChangeError("reference_not_found", "fact subject is not in this project")
        self._require_visible("entity", subject_id, scope)
        self._add_version(read_records, "entity", subject)
        predicate = str(action.get("predicate") or "fact").strip() or "fact"
        object_entity_id = str(action.get("object_entity_id") or "").strip() or None
        if object_entity_id:
            target = self.store.get_entity(object_entity_id)
            if target is None:
                raise StoryEngineChangeError("reference_not_found", "fact object is not in this project")
            self._require_visible("entity", object_entity_id, scope)
            self._add_version(read_records, "entity", target)
        object_value = str(action.get("object_value") or "").strip() or None
        if object_entity_id is None and object_value is None:
            raise StoryEngineChangeError("invalid_request", "fact requires object_entity_id or object_value")
        evidence, evidence_diagnostics = self._verify_evidence(action.get("evidence", []), scope, read_records)
        if evidence_diagnostics:
            raise _Diagnostic(evidence_diagnostics[0]["code"], evidence_diagnostics[0]["message"])
        return {
            "action_id": str(action["action_id"]),
            "type": "record_fact",
            "target": {"type": "entity", "id": subject_id},
            "before": None,
            "after": {
                "subject_entity_id": subject_id,
                "predicate": predicate,
                "object_entity_id": object_entity_id,
                "object_value": object_value,
                "evidence": evidence,
            },
        }, []

    def _update_thread_status(
        self, action: Mapping[str, Any], scope: StoryQueryScope, read_records: dict
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        thread_id = self._required_id(action.get("thread_id"), "thread_id")
        thread = self.store.get_thread(thread_id)
        if thread is None:
            raise StoryEngineChangeError("reference_not_found", "thread is not in this project")
        self._require_visible("thread", thread_id, scope)
        self._add_version(read_records, "thread", thread)
        status = str(action.get("status") or "").strip().lower()
        if status not in THREAD_STATUSES:
            raise _Diagnostic("validation_blocked", "thread status is not registered")
        evidence, evidence_diagnostics = self._verify_evidence(action.get("evidence", []), scope, read_records)
        if evidence_diagnostics:
            raise _Diagnostic(evidence_diagnostics[0]["code"], evidence_diagnostics[0]["message"])
        return {
            "action_id": str(action["action_id"]),
            "type": "update_thread_status",
            "target": {"type": "thread", "id": thread_id},
            "before": {"status": str(thread.get("status") or "open")},
            "after": {
                "thread_id": thread_id,
                "status": status,
                "evidence": evidence,
            },
        }, [(thread_id, "status")]

    def _record_disclosure(
        self, action: Mapping[str, Any], scope: StoryQueryScope, read_records: dict
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        record_type, record_id, _target = self._require_record_reference(
            action.get("record_type"), action.get("record_id"), scope, read_records
        )
        position_id = action.get("position_id")
        if not position_id:
            raise _Diagnostic("needs_position", "reader disclosure needs an explicit position", needs_position=True)
        position = self._require_position(position_id, read_records)
        audience = action.get("audience", "reader")
        if audience != "reader":
            raise StoryEngineChangeError("invalid_request", "this action records reader disclosure only")
        evidence, evidence_diagnostics = self._verify_evidence(action.get("evidence", []), scope, read_records)
        if evidence_diagnostics:
            raise _Diagnostic(evidence_diagnostics[0]["code"], evidence_diagnostics[0]["message"])
        return {
            "action_id": str(action["action_id"]), "type": "record_disclosure",
            "target": {"type": record_type, "id": record_id}, "before": None,
            "after": {
                "record_type": record_type, "record_id": record_id,
                "audience": "reader", "position_id": position["id"], "evidence": evidence,
            },
        }, []

    def _link_storyline_event(
        self, action: Mapping[str, Any], scope: StoryQueryScope, read_records: dict
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        thread_id = self._required_id(action.get("thread_id"), "thread_id")
        event_id = self._required_id(action.get("event_id"), "event_id")
        thread = self.store.get_thread(thread_id)
        event = self.store.get_event(event_id)
        if thread is None:
            raise StoryEngineChangeError("reference_not_found", "storyline is not in this project")
        if event is None:
            raise StoryEngineChangeError("reference_not_found", "event is not in this project")
        self._require_visible("thread", thread_id, scope)
        self._require_visible("event", event_id, scope)
        self._add_version(read_records, "thread", thread)
        self._add_version(read_records, "event", event)
        try:
            stage = self.store._resolve_thread_node_stage(action.get("stage"))
        except StoryStateError as exc:
            raise _Diagnostic("validation_blocked", "storyline stage is not registered") from exc
        position_id = action.get("position_id") or event.get("position_id")
        if not position_id:
            raise _Diagnostic("needs_position", "linking a storyline event needs a known position", needs_position=True)
        position = self._require_position(position_id, read_records)
        occurrence = action.get("occurrence", event.get("occurrence"))
        if occurrence not in EPISODE_OCCURRENCES or occurrence != event.get("occurrence"):
            raise _Diagnostic("validation_blocked", "storyline occurrence must match the linked event")
        note = action.get("note", "")
        if not isinstance(note, str) or len(note) > STORY_QUERY_MAX_CHARS:
            raise StoryEngineChangeError("invalid_request", "storyline note must be bounded text")
        evidence, evidence_diagnostics = self._verify_evidence(action.get("evidence", []), scope, read_records)
        if evidence_diagnostics:
            raise _Diagnostic(evidence_diagnostics[0]["code"], evidence_diagnostics[0]["message"])
        return {
            "action_id": str(action["action_id"]), "type": "link_storyline_event",
            "target": {"type": "thread", "id": thread_id}, "before": None,
            "after": {
                "thread_id": thread_id, "event_id": event_id, "stage": stage,
                "position_id": position["id"], "occurrence": occurrence,
                "note": note.strip(), "evidence": evidence,
            },
        }, []

    def _require_record_reference(
        self,
        record_type: Any,
        record_id: Any,
        scope: StoryQueryScope,
        read_records: dict,
    ) -> tuple[str, str, dict[str, Any]]:
        clean_type = str(record_type or "").strip().lower()
        clean_id = self._required_id(record_id, "record_id")
        if clean_type not in SCOPE_RECORD_TYPES:
            raise StoryEngineChangeError("reference_type_mismatch", "record type is not supported")
        table = SCOPE_RECORD_TYPES[clean_type]
        row = self.store._connect().execute(
            f"SELECT * FROM {table} WHERE id = ? AND project_id = ?",  # noqa: S608 - allowlisted table
            (clean_id, self.store.project_id),
        ).fetchone()
        if row is None:
            for other_type, other_table in _RECORD_TABLES.items():
                if other_type == clean_type:
                    continue
                if self.store._connect().execute(
                    f"SELECT 1 FROM {other_table} WHERE id = ? AND project_id = ?",  # noqa: S608 - allowlisted table
                    (clean_id, self.store.project_id),
                ).fetchone() is not None:
                    raise StoryEngineChangeError("reference_type_mismatch", "record ID has a different type")
            raise StoryEngineChangeError("reference_not_found", "record reference is not in this project")
        self._require_visible(clean_type, clean_id, scope)
        record = dict(row)
        self._add_version(read_records, clean_type, record)
        return clean_type, clean_id, record

    def _require_position(self, position_id: Any, read_records: dict) -> dict[str, Any]:
        clean_id = self._required_id(position_id, "position_id")
        row = self.store._position(self.store._connect(), clean_id)
        if row is None:
            for table in ("entities", "facts", "relationships", "story_events", "threads", "chapters"):
                if self.store._connect().execute(
                    f"SELECT 1 FROM {table} WHERE id = ? AND project_id = ?",  # noqa: S608 - fixed allowlist
                    (clean_id, self.store.project_id),
                ).fetchone() is not None:
                    raise StoryEngineChangeError("reference_type_mismatch", "position reference has a different type")
            raise StoryEngineChangeError("reference_not_found", "story position is not in this project")
        self._add_version(read_records, "position", row)
        return row

    def _verify_evidence(
        self, evidence: list[Any], scope: StoryQueryScope, read_records: dict
    ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        verified: list[dict[str, Any]] = []
        diagnostics: list[dict[str, str]] = []
        for reference in evidence:
            if not isinstance(reference, Mapping):
                raise StoryEngineChangeError("invalid_request", "evidence references must be objects")
            if self.evidence is None:
                diagnostics.append({"code": "unverifiable", "message": "chapter evidence cannot be verified without a project notes root"})
                continue
            result = self.evidence.verify_reference(reference, scope=scope)
            status = str(result.get("status") or "unverifiable")
            if status != "verified":
                if status == "scope_denied":
                    raise StoryEngineChangeError("scope_denied", "an evidence source is outside the current scope")
                code = status if status in {"source_stale", "source_changed", "quote_mismatch"} else "unverifiable"
                diagnostics.append({"code": code, "message": "one or more evidence sources could not be verified"})
                continue
            verified.append({key: result[key] for key in (
                "source", "chapter_id", "revision_id", "content_hash", "locator", "start", "end", "quote"
            )})
            chapter = self.store.get_chapter(str(result["chapter_id"]))
            if chapter is not None:
                self._add_version(read_records, "chapter", chapter)
                read_records[("chapter_content", str(result["chapter_id"]))] = {
                    "type": "chapter_content", "id": str(result["chapter_id"]),
                    "revision_id": str(result["revision_id"]),
                    "content_hash": str(result["content_hash"]),
                }
        return verified, diagnostics

    def _require_visible(self, record_type: str, record_id: str, scope: StoryQueryScope) -> None:
        if not scope.viewer_entity_id:
            return
        try:
            verdict = self.store.record_scope(
                record_type=record_type,
                record_id=record_id,
                viewer_entity_id=scope.viewer_entity_id,
                at_position_id=scope.story_position_id,
                reader_position_id=scope.reader_position_id,
            )
        except StoryStateError as exc:
            raise StoryEngineChangeError("scope_denied", "a target is outside the current scope") from exc
        if not verdict.get("allowed"):
            raise StoryEngineChangeError("scope_denied", "a target is outside the current scope")

    @staticmethod
    def _add_version(read_records: dict, record_type: str, row: Mapping[str, Any]) -> None:
        record_id = str(row.get("id") or row.get("entity_id") or "")
        if not record_id:
            return
        entry: dict[str, Any] = {
            "type": record_type,
            "id": record_id,
            "revision_id": str(row.get("revision_id") or ""),
        }
        if row.get("updated_at") is not None:
            entry["updated_at"] = str(row["updated_at"])
        if row.get("current_revision_id") is not None:
            entry["revision_id"] = str(row["current_revision_id"])
        if row.get("content_hash") is not None:
            entry["content_hash"] = str(row["content_hash"])
        read_records[(record_type, record_id)] = entry

    @staticmethod
    def _required_text(value: Any, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise StoryEngineChangeError("invalid_request", f"{field} must be non-empty text")
        return value.strip()

    @classmethod
    def _required_id(cls, value: Any, field: str) -> str:
        clean = cls._required_text(value, field)
        if len(clean) > 200:
            raise StoryEngineChangeError("invalid_request", f"{field} exceeds its ID limit")
        return clean

    @staticmethod
    def _decode_token(token: Any) -> dict[str, Any] | None:
        if not isinstance(token, str) or not token or len(token) > 2_048:
            return None
        try:
            raw = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        if (
            not isinstance(payload, dict)
            or payload.get("version") != 1
            or not isinstance(payload.get("digest"), str)
            or not isinstance(payload.get("expires_at"), int)
            or isinstance(payload.get("expires_at"), bool)
        ):
            return None
        return payload
