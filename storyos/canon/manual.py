"""Explicit author CRUD for entities, relations, and proposed facts."""

from __future__ import annotations

import json
import uuid

from ..storage.db import ProjectSession, json_dumps


class ManualCanonError(RuntimeError):
    pass


ENTITY_TYPES = {"character", "location", "item", "event", "thread"}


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


def create_entity(session: ProjectSession, *, name: str, entity_type: str, definition: str = "", aliases: list[str] | None = None) -> dict:
    name = str(name).strip()
    entity_type = str(entity_type).strip()
    definition = str(definition or "").strip()
    if not name:
        raise ManualCanonError("entity_name_required")
    if entity_type not in ENTITY_TYPES:
        raise ManualCanonError("invalid_entity_type")
    normalized_aliases = [str(alias).strip() for alias in (aliases or []) if str(alias).strip()]
    entity_id = f"entity-{uuid.uuid4()}"
    try:
        with session.transaction() as connection:
            existing = connection.execute(
                "SELECT id FROM entities WHERE project_id = ? AND name = ?",
                (session.project_id, name),
            ).fetchone()
            if existing is not None:
                raise ManualCanonError("entity_exists")
            connection.execute(
                "INSERT INTO entities (id, project_id, entity_type, name, definition, aliases_json) VALUES (?, ?, ?, ?, ?, ?)",
                (entity_id, session.project_id, entity_type, name, definition, json_dumps(normalized_aliases)),
            )
            session.bump_revision(connection)
    except ManualCanonError:
        raise
    return {"id": entity_id, "name": name, "type": entity_type, "definition": definition, "aliases": normalized_aliases, "status": "canon"}


def create_relation(
    session: ProjectSession,
    *,
    from_name: str,
    to_name: str,
    relation_type: str,
    valid_from: int | str | None = None,
    valid_to: int | str | None = None,
    source_ref: str | None = None,
) -> dict:
    from_name = str(from_name).strip()
    to_name = str(to_name).strip()
    relation_type = str(relation_type).strip()
    if not from_name or not to_name or not relation_type:
        raise ManualCanonError("relation_fields_required")
    valid_from = _chapter_value(valid_from)
    valid_to = _chapter_value(valid_to)
    relation_id = f"relation-{uuid.uuid4()}"
    source = _source(source_ref)
    with session.transaction() as connection:
        entities = connection.execute(
            "SELECT id, name FROM entities WHERE project_id = ? AND name IN (?, ?)",
            (session.project_id, from_name, to_name),
        ).fetchall()
        ids = {row[1]: row[0] for row in entities}
        if from_name not in ids or to_name not in ids:
            raise ManualCanonError("entity_not_found")
        existing = connection.execute(
            "SELECT id, from_entity_id, to_entity_id, relation_type, valid_from, valid_to, source_json, status FROM relations WHERE project_id = ? AND from_entity_id = ? AND to_entity_id = ? AND relation_type = ?",
            (session.project_id, ids[from_name], ids[to_name], relation_type),
        ).fetchone()
        if existing is not None:
            return {
                "id": existing[0], "from": from_name, "to": to_name, "type": relation_type,
                "valid_from": existing[4], "valid_to": existing[5], "source": json.loads(existing[6] or "{}"), "status": existing[7],
            }
        connection.execute(
            "INSERT INTO relations (id, project_id, from_entity_id, to_entity_id, relation_type, valid_from, valid_to, status, source_json) VALUES (?, ?, ?, ?, ?, ?, ?, 'canon', ?)",
            (relation_id, session.project_id, ids[from_name], ids[to_name], relation_type, valid_from, valid_to, json_dumps(source)),
        )
        session.bump_revision(connection)
    return {"id": relation_id, "from": from_name, "to": to_name, "type": relation_type, "valid_from": valid_from, "valid_to": valid_to, "source": source, "status": "canon"}


def create_fact(
    session: ProjectSession,
    *,
    subject: str,
    predicate: str,
    object_value: str,
    valid_from: int | str | None = None,
    valid_to: int | str | None = None,
    source_ref: str | None = None,
    status: str = "proposed",
) -> dict:
    subject = str(subject).strip()
    predicate = str(predicate).strip()
    object_value = str(object_value).strip()
    status = str(status or "proposed").strip()
    if not subject or not predicate or not object_value:
        raise ManualCanonError("fact_fields_required")
    if status not in {"proposed", "canon"}:
        raise ManualCanonError("invalid_fact_status")
    valid_from = _chapter_value(valid_from)
    valid_to = _chapter_value(valid_to)
    fact_id = f"fact-{uuid.uuid4()}"
    source = _source(source_ref)
    with session.transaction() as connection:
        connection.execute(
            "INSERT INTO facts (id, project_id, subject, predicate, object, valid_from, valid_to, status, source_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (fact_id, session.project_id, subject, predicate, object_value, valid_from, valid_to, status, json_dumps(source)),
        )
        session.bump_revision(connection)
    return {"id": fact_id, "subject": subject, "predicate": predicate, "object": object_value, "valid_from": valid_from, "valid_to": valid_to, "status": status, "source": source}
