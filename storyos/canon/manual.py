"""Explicit author CRUD for entities, relations, and proposed facts."""

from __future__ import annotations

import json
import uuid

from .catalog import ENTITY_TYPES, RELATION_TYPES, relation_definition
from ..storage.db import ProjectSession, json_dumps


class ManualCanonError(RuntimeError):
    pass


def _source(source_ref: str | None) -> dict:
    value = str(source_ref or "").strip()
    if not value:
        return {}
    source = {"ref": value}
    source["chapter_id"] = value.split("#", 1)[0]
    return source


def _chapter_value(value: int | str | None) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ManualCanonError("invalid_chapter_number") from exc


def _profile(value: dict | None) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ManualCanonError("invalid_entity_profile")
    return {str(key): item for key, item in value.items() if str(key).strip()}


def create_entity(
    session: ProjectSession,
    *,
    name: str,
    entity_type: str,
    definition: str = "",
    aliases: list[str] | None = None,
    profile: dict | None = None,
) -> dict:
    name = str(name).strip()
    entity_type = str(entity_type).strip()
    definition = str(definition or "").strip()
    if not name:
        raise ManualCanonError("entity_name_required")
    if entity_type not in ENTITY_TYPES:
        raise ManualCanonError("invalid_entity_type")
    normalized_aliases = list(dict.fromkeys(str(alias).strip() for alias in (aliases or []) if str(alias).strip()))
    normalized_profile = _profile(profile)
    entity_id = f"entity-{uuid.uuid4()}"
    try:
        with session.transaction() as connection:
            existing = connection.execute(
                "SELECT id FROM entities WHERE project_id = ? AND name = ? AND entity_type = ?",
                (session.project_id, name, entity_type),
            ).fetchone()
            if existing is not None:
                raise ManualCanonError("entity_exists")
            connection.execute(
                "INSERT INTO entities (id, project_id, entity_type, name, definition, aliases_json, profile_json, status) VALUES (?, ?, ?, ?, ?, ?, ?, 'active')",
                (entity_id, session.project_id, entity_type, name, definition, json_dumps(normalized_aliases), json_dumps(normalized_profile)),
            )
            session.bump_revision(connection)
    except ManualCanonError:
        raise
    return {"id": entity_id, "project_id": session.project_id, "name": name, "label": name, "type": entity_type, "definition": definition, "aliases": normalized_aliases, "profile": normalized_profile, "status": "active", "visibility": "public", "matched_by": None}


def update_entity(
    session: ProjectSession,
    entity_id: str,
    *,
    name: str | None = None,
    definition: str | None = None,
    aliases: list[str] | None = None,
    profile: dict | None = None,
    status: str | None = None,
) -> dict:
    """Update display metadata without changing the stable entity ID."""

    allowed_statuses = {"active", "archived"}
    if status is not None and status not in allowed_statuses:
        raise ManualCanonError("invalid_entity_status")
    with session.transaction() as connection:
        row = connection.execute(
            "SELECT id, project_id, entity_type, name, definition, aliases_json, profile_json, status FROM entities WHERE id = ? AND project_id = ?",
            (entity_id, session.project_id),
        ).fetchone()
        if row is None:
            raise ManualCanonError("entity_not_found")
        next_name = str(name).strip() if name is not None else row[3]
        next_definition = str(definition).strip() if definition is not None else row[4]
        next_aliases = list(dict.fromkeys(str(alias).strip() for alias in aliases if str(alias).strip())) if aliases is not None else json.loads(row[5] or "[]")
        next_profile = _profile(profile) if profile is not None else json.loads(row[6] or "{}")
        next_status = status or row[7]
        if not next_name:
            raise ManualCanonError("entity_name_required")
        duplicate = connection.execute(
            "SELECT id FROM entities WHERE project_id = ? AND entity_type = ? AND name = ? AND id <> ?",
            (session.project_id, row[2], next_name, entity_id),
        ).fetchone()
        if duplicate is not None:
            raise ManualCanonError("entity_exists")
        connection.execute(
            "UPDATE entities SET name = ?, definition = ?, aliases_json = ?, profile_json = ?, status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ?",
            (next_name, next_definition, json_dumps(next_aliases), json_dumps(next_profile), next_status, entity_id, session.project_id),
        )
        session.bump_revision(connection)
    return {"id": entity_id, "project_id": session.project_id, "name": next_name, "label": next_name, "type": row[2], "definition": next_definition, "aliases": next_aliases, "profile": next_profile, "status": next_status, "visibility": "public", "matched_by": None}


def create_relation(
    session: ProjectSession,
    *,
    from_name: str | None = None,
    to_name: str | None = None,
    from_entity_id: str | None = None,
    to_entity_id: str | None = None,
    relation_type: str,
    valid_from: int | str | None = None,
    valid_to: int | str | None = None,
    source_ref: str | None = None,
    direction: str | None = None,
    status: str = "canon",
    visibility: str = "public",
    source_type: str = "author",
    confidence: str = "confirmed",
) -> dict:
    from_name = str(from_name or "").strip()
    to_name = str(to_name or "").strip()
    relation_type = str(relation_type).strip()
    from_entity_id = str(from_entity_id or "").strip()
    to_entity_id = str(to_entity_id or "").strip()
    if (not from_entity_id and not from_name) or (not to_entity_id and not to_name) or not relation_type:
        raise ManualCanonError("relation_fields_required")
    valid_from = _chapter_value(valid_from)
    valid_to = _chapter_value(valid_to)
    if valid_from is not None and valid_to is not None and valid_from > valid_to:
        raise ManualCanonError("invalid_time_range")
    relation_id = f"relation-{uuid.uuid4()}"
    source = _source(source_ref)
    with session.transaction() as connection:
        if not from_entity_id:
            matches = connection.execute("SELECT id, name FROM entities WHERE project_id = ? AND name = ?", (session.project_id, from_name)).fetchall()
            if len(matches) != 1:
                raise ManualCanonError("ambiguous_entity" if matches else "entity_not_found")
            from_entity_id = matches[0][0]
        if not to_entity_id:
            matches = connection.execute("SELECT id, name FROM entities WHERE project_id = ? AND name = ?", (session.project_id, to_name)).fetchall()
            if len(matches) != 1:
                raise ManualCanonError("ambiguous_entity" if matches else "entity_not_found")
            to_entity_id = matches[0][0]
        if from_entity_id == to_entity_id:
            raise ManualCanonError("relation_self_reference")
        entities = connection.execute(
            "SELECT id, entity_type, name FROM entities WHERE project_id = ? AND id IN (?, ?)",
            (session.project_id, from_entity_id, to_entity_id),
        ).fetchall()
        by_id = {row[0]: row for row in entities}
        if from_entity_id not in by_id or to_entity_id not in by_id:
            raise ManualCanonError("entity_not_found")
        definition = relation_definition(relation_type)
        if definition is None or relation_type not in RELATION_TYPES:
            raise ManualCanonError("invalid_relation_type")
        if direction is None:
            direction = str(definition.get("direction", "directed"))
        if direction not in {"directed", "symmetric"}:
            raise ManualCanonError("invalid_relation_direction")
        if status not in {"active", "ended", "secret", "rumored", "disputed", "unknown", "canon", "pending"}:
            raise ManualCanonError("invalid_relation_status")
        if visibility not in {"public", "private", "pov-limited"}:
            raise ManualCanonError("invalid_relation_visibility")
        if source_type not in {"author", "text-explicit", "text-inferred", "ai-proposal"}:
            raise ManualCanonError("invalid_relation_source")
        if confidence not in {"confirmed", "probable", "uncertain"}:
            raise ManualCanonError("invalid_relation_confidence")
        if by_id[from_entity_id][1] not in definition["from_types"] or by_id[to_entity_id][1] not in definition["to_types"]:
            raise ManualCanonError("relation_endpoint_type_mismatch")
        from_name = by_id[from_entity_id][2]
        to_name = by_id[to_entity_id][2]
        existing = connection.execute(
            "SELECT id, from_entity_id, to_entity_id, relation_type, valid_from, valid_to, source_json, status, direction, visibility, source_type, confidence, revision_id FROM relations WHERE project_id = ? AND from_entity_id = ? AND to_entity_id = ? AND relation_type = ? AND valid_from IS ? AND valid_to IS ?",
            (session.project_id, from_entity_id, to_entity_id, relation_type, valid_from, valid_to),
        ).fetchone()
        if existing is not None:
            return {
                "id": existing[0], "project_id": session.project_id, "from": from_name, "to": to_name,
                "from_entity_id": existing[1], "to_entity_id": existing[2], "type": relation_type,
                "valid_from": existing[4], "valid_to": existing[5], "source": json.loads(existing[6] or "{}"),
                "status": existing[7], "direction": existing[8], "visibility": existing[9], "source_type": existing[10],
                "confidence": existing[11], "revision_id": existing[12],
            }
        connection.execute(
            "INSERT INTO relations (id, project_id, from_entity_id, to_entity_id, relation_type, valid_from, valid_to, status, source_json, direction, visibility, source_type, confidence) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (relation_id, session.project_id, from_entity_id, to_entity_id, relation_type, valid_from, valid_to, status, json_dumps(source), direction, visibility, source_type, confidence),
        )
        revision_id = str(session.bump_revision(connection))
        connection.execute("UPDATE relations SET revision_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (revision_id, relation_id))
    return {"id": relation_id, "project_id": session.project_id, "from": from_name, "to": to_name, "from_entity_id": from_entity_id, "to_entity_id": to_entity_id, "type": relation_type, "valid_from": valid_from, "valid_to": valid_to, "source": source, "status": status, "direction": direction, "visibility": visibility, "source_type": source_type, "confidence": confidence, "revision_id": revision_id}


def create_fact(
    session: ProjectSession,
    *,
    subject: str = "",
    predicate: str,
    object_value: str = "",
    subject_entity_id: str | None = None,
    object_entity_id: str | None = None,
    valid_from: int | str | None = None,
    valid_to: int | str | None = None,
    source_ref: str | None = None,
    status: str = "proposed",
) -> dict:
    subject = str(subject or "").strip()
    predicate = str(predicate).strip()
    object_value = str(object_value or "").strip()
    status = str(status or "proposed").strip()
    if not predicate:
        raise ManualCanonError("fact_fields_required")
    if status not in {"proposed", "canon"}:
        raise ManualCanonError("invalid_fact_status")
    valid_from = _chapter_value(valid_from)
    valid_to = _chapter_value(valid_to)
    fact_id = f"fact-{uuid.uuid4()}"
    source = _source(source_ref)
    with session.transaction() as connection:
        entity_ids = [str(value).strip() for value in (subject_entity_id, object_entity_id) if str(value or "").strip()]
        entity_rows = {}
        if entity_ids:
            rows = connection.execute(
                "SELECT id, entity_type, name FROM entities WHERE project_id = ? AND id IN (%s)" % ",".join("?" for _ in entity_ids),
                (session.project_id, *entity_ids),
            ).fetchall()
            entity_rows = {row[0]: row for row in rows}
            if len(entity_rows) != len(set(entity_ids)):
                raise ManualCanonError("entity_not_found")
            if subject_entity_id:
                subject = entity_rows[str(subject_entity_id)][2]
            if object_entity_id:
                object_value = entity_rows[str(object_entity_id)][2]
        if not subject or not predicate or not object_value:
            raise ManualCanonError("fact_fields_required")
        connection.execute(
            "INSERT INTO facts (id, project_id, subject_entity_id, subject, predicate, object_entity_id, object, valid_from, valid_to, status, source_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (fact_id, session.project_id, subject_entity_id, subject, predicate, object_entity_id, object_value, valid_from, valid_to, status, json_dumps(source)),
        )
        session.bump_revision(connection)
    return {"id": fact_id, "project_id": session.project_id, "subject_entity_id": subject_entity_id, "subject": subject, "predicate": predicate, "object_entity_id": object_entity_id, "object": object_value, "valid_from": valid_from, "valid_to": valid_to, "status": status, "source": source}
