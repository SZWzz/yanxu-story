"""Project-scoped ownership for world rules; kept separate from relationships."""

from __future__ import annotations

from typing import Any

from .story_state_base import StoryRevisionError, StoryStateError, _now


def _entity(connection: Any, store: Any, entity_id: str) -> Any:
    return connection.execute(
        "SELECT id, kind, name, revision_id, updated_at FROM entities "
        "WHERE project_id = ? AND id = ?",
        (store.project_id, entity_id),
    ).fetchone()


def _owner_record(connection: Any, store: Any, rule_id: str) -> dict[str, Any]:
    rule = _entity(connection, store, rule_id)
    if rule is None:
        raise StoryStateError("entity not found")
    if rule["kind"] != "world_rule":
        raise StoryStateError("world owner can only be read for a world_rule")
    owner = connection.execute(
        """
        SELECT world.id, world.name
        FROM story_world_rule_owners AS binding
        JOIN entities AS world
          ON world.project_id = binding.project_id AND world.id = binding.owner_world_id
        WHERE binding.project_id = ? AND binding.rule_id = ? AND world.kind = 'world'
        """,
        (store.project_id, rule_id),
    ).fetchone()
    if owner is None:
        dangling = connection.execute(
            "SELECT 1 FROM story_world_rule_owners WHERE project_id = ? AND rule_id = ?",
            (store.project_id, rule_id),
        ).fetchone()
        if dangling is not None:
            raise StoryStateError("world rule owner is missing or has an invalid type")
    return {
        "rule_id": str(rule["id"]),
        "owner_world_id": str(owner["id"]) if owner is not None else None,
        "owner_world": (
            {"id": str(owner["id"]), "kind": "world", "name": str(owner["name"])}
            if owner is not None
            else None
        ),
        "revision_id": str(rule["revision_id"]),
    }


def get_world_rule_owner(store: Any, rule_id: str) -> dict[str, Any]:
    with store._connect() as connection:
        return _owner_record(connection, store, rule_id)


def list_world_rules_for_world(
    store: Any,
    world_id: str,
    *,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    if limit < 1 or limit > 100 or offset < 0:
        raise StoryStateError("world rule page is outside supported bounds")
    with store._connect() as connection:
        world = _entity(connection, store, world_id)
        if world is None:
            raise StoryStateError("world not found")
        if world["kind"] != "world":
            raise StoryStateError("world rule summary requires a world entity")
        rows = connection.execute(
            """
            SELECT rule.id, rule.name, rule.summary
            FROM story_world_rule_owners AS binding
            JOIN entities AS rule
              ON rule.project_id = binding.project_id AND rule.id = binding.rule_id
            WHERE binding.project_id = ? AND binding.owner_world_id = ? AND rule.kind = 'world_rule'
            ORDER BY rule.name COLLATE NOCASE, rule.id
            LIMIT ? OFFSET ?
            """,
            (store.project_id, world_id, limit + 1, offset),
        ).fetchall()
    has_more = len(rows) > limit
    return {
        "world_id": world_id,
        "rules": [
            {"id": str(row["id"]), "name": str(row["name"]), "summary": str(row["summary"])}
            for row in rows[:limit]
        ],
        "has_more": has_more,
    }


def set_world_rule_owner(
    store: Any,
    rule_id: str,
    owner_world_id: str | None,
    *,
    expected_revision_id: str | None,
) -> dict[str, Any]:
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
    normalized_world_id = str(owner_world_id or "").strip() or None
    with store.transaction(immediate=True) as connection:
        rule = _entity(connection, store, rule_id)
        if rule is None:
            raise StoryStateError("entity not found")
        if rule["kind"] != "world_rule":
            raise StoryStateError("owner can only be assigned to a world_rule")
        if str(rule["revision_id"]) != expected_revision_id:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: world rule version is stale", status=409
            )
        if normalized_world_id is not None:
            world = _entity(connection, store, normalized_world_id)
            if world is None:
                raise StoryStateError("owner world must belong to the same project or does not exist")
            if world["kind"] != "world":
                raise StoryStateError("owner must be a world entity")

        current = connection.execute(
            "SELECT owner_world_id FROM story_world_rule_owners WHERE project_id = ? AND rule_id = ?",
            (store.project_id, rule_id),
        ).fetchone()
        current_world_id = str(current["owner_world_id"]) if current is not None else None
        if current_world_id == normalized_world_id:
            return _owner_record(connection, store, rule_id)

        revision_id = store._new_id("rev")
        updated_at = _now()
        cursor = connection.execute(
            "UPDATE entities SET revision_id = ?, updated_at = ? "
            "WHERE project_id = ? AND id = ? AND revision_id = ?",
            (revision_id, updated_at, store.project_id, rule_id, expected_revision_id),
        )
        if cursor.rowcount != 1:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: world rule changed before binding", status=409
            )
        if normalized_world_id is None:
            connection.execute(
                "DELETE FROM story_world_rule_owners WHERE project_id = ? AND rule_id = ?",
                (store.project_id, rule_id),
            )
        else:
            connection.execute(
                """
                INSERT INTO story_world_rule_owners
                    (project_id, rule_id, owner_world_id, revision_id, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(project_id, rule_id) DO UPDATE SET
                    owner_world_id = excluded.owner_world_id,
                    revision_id = excluded.revision_id,
                    updated_at = excluded.updated_at
                """,
                (store.project_id, rule_id, normalized_world_id, revision_id, updated_at),
            )
        return _owner_record(connection, store, rule_id)


def assert_entity_delete_allowed(connection: Any, store: Any, entity: dict[str, Any]) -> None:
    if entity.get("kind") != "world":
        return
    used = connection.execute(
        "SELECT 1 FROM story_world_rule_owners WHERE project_id = ? AND owner_world_id = ? LIMIT 1",
        (store.project_id, entity["id"]),
    ).fetchone()
    if used is not None:
        raise StoryRevisionError(
            "world_has_rules", "world still owns rules; unbind them before deleting it", status=409
        )


def entity_deleted(connection: Any, store: Any, entity: dict[str, Any]) -> None:
    if entity.get("kind") == "world_rule":
        connection.execute(
            "DELETE FROM story_world_rule_owners WHERE project_id = ? AND rule_id = ?",
            (store.project_id, entity["id"]),
        )
