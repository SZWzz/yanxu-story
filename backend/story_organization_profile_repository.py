"""Project-scoped persistence for structured organization profiles."""

from __future__ import annotations

from typing import Any

from .story_state_base import StoryRevisionError, StoryStateError, _now
from .story_organization_profile_rules import ORGANIZATION_PROFILE_LIMITS, normalize_organization_profile


def _organization(connection: Any, store: Any, entity_id: str) -> Any:
    row = connection.execute(
        "SELECT id, kind, revision_id FROM entities WHERE id = ? AND project_id = ?",
        (entity_id, store.project_id),
    ).fetchone()
    if row is None:
        raise StoryStateError("entity not found")
    if row["kind"] != "organization":
        raise StoryStateError("organization profile is only available for organization entities")
    return row


def _record(connection: Any, store: Any, entity_id: str) -> dict[str, Any]:
    organization = _organization(connection, store, entity_id)
    row = connection.execute(
        "SELECT * FROM story_organization_profiles WHERE project_id = ? AND entity_id = ?",
        (store.project_id, entity_id),
    ).fetchone()
    profile = {
        field: str(row[field]).strip()
        for field in ORGANIZATION_PROFILE_LIMITS
        if row is not None and row[field] is not None and str(row[field]).strip()
    }
    return {
        "entity_id": str(organization["id"]),
        "profile": profile,
        "revision_id": str(organization["revision_id"]),
    }


def get_organization_profile(store: Any, entity_id: str) -> dict[str, Any]:
    with store._connect() as connection:
        return _record(connection, store, entity_id)


def update_organization_profile(
    store: Any,
    entity_id: str,
    profile: Any,
    *,
    expected_revision_id: str | None,
) -> dict[str, Any]:
    normalized = normalize_organization_profile(profile)
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")

    with store.transaction(immediate=True) as connection:
        current = _record(connection, store, entity_id)
        if current["revision_id"] != expected_revision_id:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the organization version is stale", status=409
            )
        if current["profile"] == normalized:
            return current

        revision_id = store._new_id("rev")
        updated_at = _now()
        cursor = connection.execute(
            "UPDATE entities SET revision_id = ?, updated_at = ? "
            "WHERE id = ? AND project_id = ? AND kind = 'organization' AND revision_id = ?",
            (revision_id, updated_at, entity_id, store.project_id, expected_revision_id),
        )
        if cursor.rowcount != 1:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: organization changed before profile was saved", status=409
            )

        if not normalized:
            connection.execute(
                "DELETE FROM story_organization_profiles WHERE project_id = ? AND entity_id = ?",
                (store.project_id, entity_id),
            )
        else:
            columns = tuple(ORGANIZATION_PROFILE_LIMITS)
            values = [normalized.get(field) for field in columns]
            names = ", ".join(columns)
            placeholders = ", ".join("?" for _ in columns)
            assignments = ", ".join(f"{field} = excluded.{field}" for field in columns)
            connection.execute(
                f"""INSERT INTO story_organization_profiles
                    (project_id, entity_id, {names}, updated_at)
                    VALUES (?, ?, {placeholders}, ?)
                    ON CONFLICT(project_id, entity_id) DO UPDATE SET
                    {assignments}, updated_at = excluded.updated_at""",
                (store.project_id, entity_id, *values, updated_at),
            )
        return _record(connection, store, entity_id)
