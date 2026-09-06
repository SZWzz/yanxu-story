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


def _materialize(connection, session: ProjectSession, draft: dict[str, Any]) -> dict[str, int]:
    """Upsert setup characters and idempotently add their declared relations."""

    created_characters = 0
    saved_relations = 0
    entity_ids: dict[str, str] = {}
    for character in draft.get("characters", []):
        if not isinstance(character, dict):
            continue
        name = str(character.get("name") or "").strip()
        if not name:
            continue
        row = connection.execute(
            "SELECT id, definition FROM entities WHERE project_id = ? AND entity_type = 'character' AND name = ?",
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
            entity_id = row[0]
            if definition and not row[1]:
                connection.execute("UPDATE entities SET definition = ? WHERE id = ? AND project_id = ?", (definition, entity_id, session.project_id))
        entity_ids[name] = entity_id

    for relation in draft.get("relations", []):
        if not isinstance(relation, dict):
            continue
        from_name = str(relation.get("from") or "").strip()
        to_name = str(relation.get("to") or "").strip()
        relation_type = str(relation.get("type") or "相关").strip()
        from_id, to_id = entity_ids.get(from_name), entity_ids.get(to_name)
        if not from_id or not to_id or from_id == to_id:
            continue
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
        connection.execute("UPDATE project_meta SET title = ?, setup_json = ? WHERE project_id = ?", (next_title, json_dumps(setup), session.project_id))
        materialized = _materialize(connection, session, setup["draft"]) if setup["status"] == "completed" else {"characters": 0, "relations": 0}
        has_existing_content = (
            connection.execute("SELECT 1 FROM chapters WHERE project_id = ? LIMIT 1", (session.project_id,)).fetchone() is not None
            or connection.execute("SELECT 1 FROM entities WHERE project_id = ? LIMIT 1", (session.project_id,)).fetchone() is not None
        )
        workspace_revision = session.bump_revision(connection)
    setup["needs_onboarding"] = setup["status"] not in {"completed", "skipped"}
    setup["has_existing_content"] = has_existing_content
    return {"project": {"id": session.project_id, "project_id": session.project_id, "title": next_title, "workspace_revision": workspace_revision}, "setup": setup, "materialized": materialized}
