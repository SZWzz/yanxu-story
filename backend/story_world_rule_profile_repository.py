"""Project-scoped persistence for structured world-rule profiles."""

from __future__ import annotations

from typing import Any

from .story_state_base import StoryRevisionError, StoryStateError, _now
from .story_world_rule_profile_rules import WORLD_RULE_PROFILE_LIMITS, normalize_world_rule_profile


def _world_rule(connection: Any, store: Any, entity_id: str) -> Any:
    row = connection.execute(
        "SELECT id, kind, revision_id FROM entities WHERE id = ? AND project_id = ?",
        (entity_id, store.project_id),
    ).fetchone()
    if row is None:
        raise StoryStateError("entity not found")
    if row["kind"] != "world_rule":
        raise StoryStateError("world rule profile is only available for world_rule entities")
    return row


def _record(connection: Any, store: Any, entity_id: str) -> dict[str, Any]:
    rule = _world_rule(connection, store, entity_id)
    row = connection.execute(
        "SELECT * FROM story_world_rule_profiles WHERE project_id = ? AND entity_id = ?",
        (store.project_id, entity_id),
    ).fetchone()
    profile: dict[str, str] = {}
    if row is not None:
        profile = {
            field: str(row[field]).strip()
            for field in WORLD_RULE_PROFILE_LIMITS
            if row[field] is not None and str(row[field]).strip()
        }
    return {
        "entity_id": str(rule["id"]),
        "profile": profile,
        "revision_id": str(rule["revision_id"]),
    }


def get_world_rule_profile(store: Any, entity_id: str) -> dict[str, Any]:
    with store._connect() as connection:
        return _record(connection, store, entity_id)


def update_world_rule_profile(
    store: Any,
    entity_id: str,
    profile: Any,
    *,
    expected_revision_id: str | None,
) -> dict[str, Any]:
    normalized = normalize_world_rule_profile(profile)
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")

    with store.transaction(immediate=True) as connection:
        current = _record(connection, store, entity_id)
        if current["revision_id"] != expected_revision_id:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the entity version is stale", status=409
            )
        if current["profile"] == normalized:
            return current

        revision_id = store._new_id("rev")
        updated_at = _now()
        cursor = connection.execute(
            "UPDATE entities SET revision_id = ?, updated_at = ? "
            "WHERE id = ? AND project_id = ? AND kind = 'world_rule' AND revision_id = ?",
            (revision_id, updated_at, entity_id, store.project_id, expected_revision_id),
        )
        if cursor.rowcount != 1:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: world rule changed before profile was saved", status=409
            )

        if not normalized:
            connection.execute(
                "DELETE FROM story_world_rule_profiles WHERE project_id = ? AND entity_id = ?",
                (store.project_id, entity_id),
            )
        else:
            columns = tuple(WORLD_RULE_PROFILE_LIMITS)
            values = [normalized.get(field) for field in columns]
            names = ", ".join(columns)
            placeholders = ", ".join("?" for _ in columns)
            assignments = ", ".join(f"{field} = excluded.{field}" for field in columns)
            connection.execute(
                f"""INSERT INTO story_world_rule_profiles
                    (project_id, entity_id, {names}, updated_at)
                    VALUES (?, ?, {placeholders}, ?)
                    ON CONFLICT(project_id, entity_id) DO UPDATE SET
                    {assignments}, updated_at = excluded.updated_at""",
                (store.project_id, entity_id, *values, updated_at),
            )
        return _record(connection, store, entity_id)
