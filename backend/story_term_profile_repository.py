"""Project-scoped persistence for structured term profiles."""

from __future__ import annotations

import json
from typing import Any

from .story_state_base import StoryRevisionError, StoryStateError, _now
from .story_term_profile_rules import normalize_term_profile


def _term(connection: Any, store: Any, entity_id: str) -> Any:
    row = connection.execute(
        "SELECT id, kind, revision_id FROM entities WHERE id = ? AND project_id = ?",
        (entity_id, store.project_id),
    ).fetchone()
    if row is None:
        raise StoryStateError("entity not found")
    if row["kind"] != "term":
        raise StoryStateError("term profile is only available for term entities")
    return row


def _record(connection: Any, store: Any, entity_id: str) -> dict[str, Any]:
    term = _term(connection, store, entity_id)
    row = connection.execute(
        "SELECT * FROM story_term_profiles WHERE project_id = ? AND entity_id = ?",
        (store.project_id, entity_id),
    ).fetchone()
    profile: dict[str, Any] = {}
    if row is not None:
        try:
            aliases = json.loads(str(row["aliases_json"] or "[]"))
        except (TypeError, json.JSONDecodeError) as exc:
            raise StoryStateError("term profile aliases are invalid") from exc
        if not isinstance(aliases, list) or any(not isinstance(alias, str) for alias in aliases):
            raise StoryStateError("term profile aliases are invalid")
        if aliases:
            profile["aliases"] = aliases
        for field in ("domain", "usage_note"):
            if row[field] is not None and str(row[field]).strip():
                profile[field] = str(row[field]).strip()
    return {"entity_id": str(term["id"]), "profile": profile, "revision_id": str(term["revision_id"])}


def get_term_profile(store: Any, entity_id: str) -> dict[str, Any]:
    with store._connect() as connection:
        return _record(connection, store, entity_id)


def update_term_profile(
    store: Any, entity_id: str, profile: Any, *, expected_revision_id: str | None
) -> dict[str, Any]:
    normalized = normalize_term_profile(profile)
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
    with store.transaction(immediate=True) as connection:
        current = _record(connection, store, entity_id)
        if current["revision_id"] != expected_revision_id:
            raise StoryRevisionError("revision_conflict", "revision conflict: the term version is stale", status=409)
        if current["profile"] == normalized:
            return current
        revision_id = store._new_id("rev")
        updated_at = _now()
        cursor = connection.execute(
            "UPDATE entities SET revision_id = ?, updated_at = ? "
            "WHERE id = ? AND project_id = ? AND kind = 'term' AND revision_id = ?",
            (revision_id, updated_at, entity_id, store.project_id, expected_revision_id),
        )
        if cursor.rowcount != 1:
            raise StoryRevisionError("revision_conflict", "revision conflict: term changed before profile was saved", status=409)
        if not normalized:
            connection.execute(
                "DELETE FROM story_term_profiles WHERE project_id = ? AND entity_id = ?",
                (store.project_id, entity_id),
            )
        else:
            connection.execute(
                """INSERT INTO story_term_profiles
                    (project_id, entity_id, aliases_json, domain, usage_note, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(project_id, entity_id) DO UPDATE SET
                    aliases_json = excluded.aliases_json,
                    domain = excluded.domain,
                    usage_note = excluded.usage_note,
                    updated_at = excluded.updated_at""",
                (
                    store.project_id,
                    entity_id,
                    json.dumps(normalized.get("aliases", []), ensure_ascii=False, separators=(",", ":")),
                    normalized.get("domain"),
                    normalized.get("usage_note"),
                    updated_at,
                ),
            )
        return _record(connection, store, entity_id)
