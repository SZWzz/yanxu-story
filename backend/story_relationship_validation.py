"""Validate relationship values at the story-domain boundary."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable, Mapping

from . import story_relation_type_rules
from .story_state_base import (
    RELATION_CONFIDENCES,
    RELATION_SOURCES,
    RELATION_STATUSES,
    RELATION_VISIBILITIES,
    StoryStateError,
)


def validate_relationship_values(
    store: Any,
    *,
    source_entity_id: str,
    target_entity_id: str,
    relation_type: str,
    direction: str | None,
    evidence: Iterable[Mapping[str, Any]] | None,
    status: str,
    valid_from: str | None,
    valid_to: str | None,
    visibility: str,
    source: str,
    confidence: str,
    revision_id: str | None = None,
    notes: str,
    source_stamp: str | None = None,
    metadata: Mapping[str, Any] | None = None,
    allow_inactive_relation_type: bool = False,
) -> tuple[str, str, list[dict[str, Any]], str, str | None, str | None, str, str, str, str, str]:
    """Apply relationship invariants and project-scoped endpoint checks."""

    source_entity_id = store._validate_entity_reference(
        store._required_text(source_entity_id, "source_entity_id"),
        "source_entity_id",
    )
    target_entity_id = store._validate_entity_reference(
        store._required_text(target_entity_id, "target_entity_id"),
        "target_entity_id",
    )
    relation_type, relation_spec = store.resolve_relation_type(relation_type)
    if not allow_inactive_relation_type and not relation_spec.get("active", True):
        raise StoryStateError("relation type is inactive")
    direction = direction or relation_spec["direction"]
    if direction not in {"directed", "symmetric"}:
        raise StoryStateError(f"unsupported relationship direction: {direction}")
    if direction != relation_spec["direction"]:
        raise StoryStateError(
            f"relation type {relation_type} requires {relation_spec['direction']} direction"
        )
    if status not in RELATION_STATUSES:
        raise StoryStateError(f"unsupported relationship status: {status}")
    if visibility not in RELATION_VISIBILITIES:
        raise StoryStateError(f"unsupported relationship visibility: {visibility}")
    if source not in RELATION_SOURCES:
        raise StoryStateError(f"unsupported relationship source: {source}")
    if confidence not in RELATION_CONFIDENCES:
        raise StoryStateError(f"unsupported relationship confidence: {confidence}")
    for field, value in (("valid_from", valid_from), ("valid_to", valid_to)):
        if value is not None:
            try:
                datetime.fromisoformat(value)
            except (TypeError, ValueError) as exc:
                raise StoryStateError(f"{field} must be an ISO date/time") from exc
    if valid_from and valid_to and datetime.fromisoformat(valid_from) > datetime.fromisoformat(valid_to):
        raise StoryStateError("valid_from cannot be after valid_to")
    if source_entity_id == target_entity_id:
        raise StoryStateError("relationship endpoints must be different")
    evidence_list = store._normalize_evidence(evidence)
    revision_id = store._required_text(revision_id or "validation", "revision_id")
    notes = str(notes).strip()
    with store._connect() as connection:
        endpoint_rows = connection.execute(
            """
            SELECT id, kind FROM entities
            WHERE project_id = ? AND id IN (?, ?)
            """,
            (store.project_id, source_entity_id, target_entity_id),
        ).fetchall()
    if len(endpoint_rows) != 2:
        raise StoryStateError("relationship endpoints must belong to this project")
    endpoint_kinds = {row["id"]: row["kind"] for row in endpoint_rows}
    source_kind = endpoint_kinds[source_entity_id]
    target_kind = endpoint_kinds[target_entity_id]
    if not story_relation_type_rules.endpoints_are_compatible(
        relation_spec, source_kind, target_kind
    ):
        raise StoryStateError(
            f"relationship {relation_type} has incompatible endpoint kinds: "
            f"{source_kind} -> {target_kind}"
        )
    return (
        relation_type,
        direction,
        evidence_list,
        status,
        valid_from,
        valid_to,
        visibility,
        source,
        confidence,
        revision_id,
        notes,
    )
