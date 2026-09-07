"""Persist and materialize the Lite story skeleton in the V1 project store."""

from __future__ import annotations

from copy import deepcopy
import json
import uuid
from typing import Any

from storyos_legacy.templates import has_template, list_templates

from ..storage.db import ProjectSession, json_dumps


SETUP_STATUSES = ("not_started", "in_progress", "completed", "skipped")
SETUP_STEPS = 4


def _empty_setup() -> dict[str, Any]:
    return {
        "status": "not_started",
        "template_id": "light-novel",
        "current_step": 1,
        "draft": {
            "story_profile": {"genre": "", "tone": "", "pov": "", "premise": ""},
            "characters": [],
            "world_anchor": {"time_place": "", "rules": "", "factions": "", "taboos_costs": ""},
            "relations": [],
            "first_chapter": {"title": "", "pov": "", "objective": "", "conflict": "", "forbidden": "", "exit_state": ""},
        },
    }


def normalize_setup(raw: Any) -> dict[str, Any]:
    """Return a complete, JSON-safe setup payload without dropping user fields."""

    setup = _empty_setup()
    if isinstance(raw, dict):
        for key in ("status", "template_id", "current_step"):
            if key in raw:
                setup[key] = raw[key]
        if isinstance(raw.get("draft"), dict):
            setup["draft"] = deepcopy(raw["draft"])
    if setup["status"] not in SETUP_STATUSES:
        raise ValueError(f"unsupported setup status: {setup['status']}")
    try:
        setup["current_step"] = max(1, min(SETUP_STEPS, int(setup["current_step"])))
    except (TypeError, ValueError) as exc:
        raise ValueError("current_step must be an integer from 1 to 4") from exc
    template_id = str(setup.get("template_id") or "light-novel").strip()
    if not has_template(template_id):
        raise ValueError(f"unknown template: {template_id}")
    setup["template_id"] = template_id

    defaults = _empty_setup()["draft"]
    draft = setup["draft"]
    for key, default in defaults.items():
        value = draft.get(key)
        if isinstance(default, dict):
            if not isinstance(value, dict):
                value = {}
            merged = dict(default)
            merged.update(value)
            draft[key] = merged
        elif key == "characters" or key == "relations":
            draft[key] = value if isinstance(value, list) else []
    return setup


def _definition(character: dict[str, Any]) -> str:
    labels = (
        ("role", "role"),
        ("core_drive", "want"),
        ("inner_gap", "need"),
        ("belief", "belief"),
        ("public_profile", "public_profile"),
        ("secret", "secret"),
        ("voice", "voice"),
    )
    return "\n".join(f"{label}: {str(character.get(key) or '').strip()}" for label, key in labels if str(character.get(key) or '').strip())


def _materialize_characters(connection, session: ProjectSession, draft: dict[str, Any]) -> tuple[dict[str, str], int]:
    """Upsert setup characters and write their stable IDs back to the draft."""

    created_characters = 0
    entity_ids: dict[str, str] = {}
    for character in draft.get("characters", []):
        if not isinstance(character, dict):
            continue
        name = str(character.get("name") or "").strip()
        entity_id = str(character.get("entity_id") or "").strip()
        if entity_id:
            row = connection.execute(
                "SELECT id, name, definition FROM entities WHERE project_id = ? AND id = ? AND entity_type = 'character'",
                (session.project_id, entity_id),
            ).fetchone()
            if row is None:
                raise ValueError("setup_entity_not_found")
            if not name:
                name = row[1]
            duplicate = connection.execute(
                "SELECT 1 FROM entities WHERE project_id = ? AND entity_type = 'character' AND name = ? AND id <> ?",
                (session.project_id, name, entity_id),
            ).fetchone()
            if duplicate is not None:
                raise ValueError("setup_entity_name_conflict")
            if name != row[1]:
                connection.execute("UPDATE entities SET name = ? WHERE id = ? AND project_id = ?", (name, entity_id, session.project_id))
        else:
            if not name:
                continue
            row = connection.execute(
                "SELECT id, name, definition FROM entities WHERE project_id = ? AND entity_type = 'character' AND name = ?",
                (session.project_id, name),
            ).fetchone()
        definition = _definition(character)
        if row is None:
            entity_id = f"entity-{uuid.uuid4()}"
            connection.execute(
                "INSERT INTO entities (id, project_id, entity_type, name, definition, aliases_json) VALUES (?, ?, 'character', ?, ?, '[]')",
                (entity_id, session.project_id, name, definition),
            )
            created_characters += 1
        else:
            entity_id = row[0] if not entity_id else entity_id
            if definition and not row[2]:
                connection.execute("UPDATE entities SET definition = ? WHERE id = ? AND project_id = ?", (definition, entity_id, session.project_id))
        character["entity_id"] = entity_id
        entity_ids[name] = entity_id
    return entity_ids, created_characters


def _resolve_setup_character(connection, session: ProjectSession, entity_ids: dict[str, str], entity_id: Any, name: Any):
    stable_id = str(entity_id or "").strip()
    label = str(name or "").strip()
    if not stable_id and label:
        stable_id = entity_ids.get(label, "")
    if stable_id:
        row = connection.execute(
            "SELECT id, name, entity_type FROM entities WHERE project_id = ? AND id = ?",
            (session.project_id, stable_id),
        ).fetchone()
        if row is None:
            raise ValueError("setup_entity_not_found")
        if row[2] != "character":
            raise ValueError("setup_entity_invalid_type")
        return row[0], row[1]
    if not label:
        return None, ""
    row = connection.execute(
        "SELECT id, name, entity_type FROM entities WHERE project_id = ? AND entity_type = 'character' AND name = ?",
        (session.project_id, label),
    ).fetchone()
    return (row[0], row[1]) if row else (None, label)


def _materialize(connection, session: ProjectSession, draft: dict[str, Any]) -> dict[str, int]:
    """Upsert setup associations and persist stable IDs in the draft."""

    entity_ids, created_characters = _materialize_characters(connection, session, draft)
    first_chapter = draft.get("first_chapter")
    if isinstance(first_chapter, dict):
        pov_id, pov_name = _resolve_setup_character(
            connection,
            session,
            entity_ids,
            first_chapter.get("pov_entity_id"),
            first_chapter.get("pov"),
        )
        if pov_id:
            first_chapter["pov_entity_id"] = pov_id
            first_chapter["pov"] = pov_name

    saved_relations = 0
    for relation in draft.get("relations", []):
        if not isinstance(relation, dict):
            continue
        from_id, from_name = _resolve_setup_character(connection, session, entity_ids, relation.get("from_entity_id"), relation.get("from"))
        to_id, to_name = _resolve_setup_character(connection, session, entity_ids, relation.get("to_entity_id"), relation.get("to"))
        relation_type = str(relation.get("type") or "相关").strip()
        if not from_id or not to_id or from_id == to_id:
            continue
        relation["from_entity_id"] = from_id
        relation["to_entity_id"] = to_id
        relation["from"] = from_name
        relation["to"] = to_name
        exists = connection.execute(
            "SELECT 1 FROM relations WHERE project_id = ? AND from_entity_id = ? AND to_entity_id = ? AND relation_type = ?",
            (session.project_id, from_id, to_id, relation_type),
        ).fetchone()
        if exists:
            continue
        connection.execute(
            "INSERT INTO relations (id, project_id, from_entity_id, to_entity_id, relation_type, valid_from, status, source_json) VALUES (?, ?, ?, ?, ?, 1, 'proposed', ?)",
            (f"relation-{uuid.uuid4()}", session.project_id, from_id, to_id, relation_type, json_dumps({"kind": "setup", "source": "story_skeleton"})),
        )
        saved_relations += 1
    return {"characters": created_characters, "relations": saved_relations}


def get_setup(session: ProjectSession) -> dict[str, Any]:
    connection = session.connect()
    try:
        row = connection.execute("SELECT title, setup_json FROM project_meta WHERE project_id = ?", (session.project_id,)).fetchone()
        chapters = connection.execute("SELECT 1 FROM chapters WHERE project_id = ? LIMIT 1", (session.project_id,)).fetchone()
        entities = connection.execute("SELECT 1 FROM entities WHERE project_id = ? LIMIT 1", (session.project_id,)).fetchone()
    finally:
        connection.close()
    if row is None:
        raise ValueError("project metadata missing")
    try:
        raw = json.loads(row[1] or "{}")
    except json.JSONDecodeError:
        raw = {}
    setup = normalize_setup(raw)
    setup["needs_onboarding"] = not (chapters or entities) and setup["status"] not in {"completed", "skipped"}
    setup["has_existing_content"] = bool(chapters or entities)
    return {"project": {"id": session.project_id, "project_id": session.project_id, "title": row[0]}, "setup": setup, "templates": list_templates()}


def save_setup(
    session: ProjectSession,
    *,
    draft: dict[str, Any],
    status: str = "in_progress",
    template_id: str = "light-novel",
    current_step: int = 1,
    title: str | None = None,
) -> dict[str, Any]:
    if not isinstance(draft, dict):
        raise ValueError("draft must be an object")
    setup = normalize_setup({"status": status, "template_id": template_id, "current_step": current_step, "draft": draft})
    with session.transaction() as connection:
        row = connection.execute("SELECT title, setup_json FROM project_meta WHERE project_id = ?", (session.project_id,)).fetchone()
        if row is None:
            raise ValueError("project metadata missing")
        old_title = row[0]
        next_title = str(title).strip() if title is not None and str(title).strip() else old_title
        materialized = _materialize(connection, session, setup["draft"]) if setup["status"] in {"in_progress", "completed"} else {"characters": 0, "relations": 0}
        connection.execute("UPDATE project_meta SET title = ?, setup_json = ? WHERE project_id = ?", (next_title, json_dumps(setup), session.project_id))
        has_existing_content = (
            connection.execute("SELECT 1 FROM chapters WHERE project_id = ? LIMIT 1", (session.project_id,)).fetchone() is not None
            or connection.execute("SELECT 1 FROM entities WHERE project_id = ? LIMIT 1", (session.project_id,)).fetchone() is not None
        )
        workspace_revision = session.bump_revision(connection)
    setup["needs_onboarding"] = setup["status"] not in {"completed", "skipped"}
    setup["has_existing_content"] = has_existing_content
    return {"project": {"id": session.project_id, "project_id": session.project_id, "title": next_title, "workspace_revision": workspace_revision}, "setup": setup, "materialized": materialized}
