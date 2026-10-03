"""Project-owned custom relationship type catalog persistence."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable, Mapping
from uuid import uuid4

from . import story_relation_type_rules
from .story_state_base import StoryRevisionError, StoryStateError, _now


def _public_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "label": str(row["label"]),
        "aliases": json.loads(row["aliases_json"] or "[]"),
        "direction": str(row["direction"]),
        "source_kinds": json.loads(row["source_kinds_json"] or "[]"),
        "target_kinds": json.loads(row["target_kinds_json"] or "[]"),
        "active": bool(row["active"]),
        "custom": True,
        "revision_id": str(row["revision_id"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def list_custom_relation_types(store: Any) -> list[dict[str, Any]]:
    with store._connect() as connection:
        rows = connection.execute(
            "SELECT * FROM project_relation_types WHERE project_id = ? "
            "ORDER BY label COLLATE NOCASE, id",
            (store.project_id,),
        ).fetchall()
    return [_public_row(row) for row in rows]


def _validate_with_connection(
    connection: Any,
    store: Any,
    *,
    label: Any,
    aliases: Iterable[Any] | None,
    direction: Any,
    source_kinds: Iterable[Any] | None,
    target_kinds: Iterable[Any] | None,
    exclude_id: str | None = None,
) -> dict[str, Any]:
    rows = connection.execute(
        "SELECT * FROM project_relation_types WHERE project_id = ?",
        (store.project_id,),
    ).fetchall()
    existing = [_public_row(row) for row in rows]
    return story_relation_type_rules.normalize_relation_type_definition(
        label=label,
        aliases=aliases,
        direction=direction,
        source_kinds=source_kinds,
        target_kinds=target_kinds,
        existing_custom_types=existing,
        exclude_id=exclude_id,
    )


def create_custom_relation_type(
    store: Any,
    *,
    label: str,
    aliases: Iterable[Any] | None = None,
    direction: str,
    source_kinds: Iterable[Any] | None = None,
    target_kinds: Iterable[Any] | None = None,
) -> dict[str, Any]:
    with store._connect() as connection:
        values = _validate_with_connection(
            connection,
            store,
            label=label,
            aliases=aliases,
            direction=direction,
            source_kinds=source_kinds,
            target_kinds=target_kinds,
        )
        now = _now()
        type_id = f"custom_{uuid4().hex}"
        revision_id = store._new_id("rev")
        try:
            connection.execute(
                """
                INSERT INTO project_relation_types
                    (project_id, id, label, aliases_json, direction,
                     source_kinds_json, target_kinds_json, revision_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    store.project_id,
                    type_id,
                    values["label"],
                    json.dumps(values["aliases"], ensure_ascii=False),
                    values["direction"],
                    json.dumps(values["source_kinds"], ensure_ascii=False),
                    json.dumps(values["target_kinds"], ensure_ascii=False),
                    revision_id,
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise StoryStateError("relation type label already exists") from exc
        row = connection.execute(
            "SELECT * FROM project_relation_types WHERE project_id = ? AND id = ?",
            (store.project_id, type_id),
        ).fetchone()
    return _public_row(row)


def update_custom_relation_type(
    store: Any,
    relation_type_id: str,
    *,
    expected_revision_id: str | None,
    **changes: Any,
) -> dict[str, Any]:
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
    allowed = {"label", "aliases", "direction", "source_kinds", "target_kinds", "active"}
    unknown = set(changes) - allowed
    if unknown:
        raise StoryStateError(f"unsupported relation type fields: {', '.join(sorted(unknown))}")
    if not changes:
        raise StoryRevisionError("empty_patch", "PATCH must contain at least one change")

    with store._connect() as connection:
        current_row = connection.execute(
            "SELECT * FROM project_relation_types WHERE project_id = ? AND id = ?",
            (store.project_id, relation_type_id),
        ).fetchone()
        if current_row is None:
            raise StoryStateError("relation type not found")
        current = _public_row(current_row)
        if current["revision_id"] != expected_revision_id:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: relation type version is stale", status=409
            )
        active = changes.get("active", current["active"])
        if not isinstance(active, bool):
            raise StoryStateError("relation type active must be a boolean")
        merged = {
            field: current[field]
            for field in ("label", "aliases", "direction", "source_kinds", "target_kinds")
        }
        merged.update(changes)
        merged.pop("active", None)
        values = _validate_with_connection(
            connection,
            store,
            **merged,
            exclude_id=relation_type_id,
        )
        updated_at = _now()
        revision_id = store._new_id("rev")
        cursor = connection.execute(
                """
                UPDATE project_relation_types
            SET label = ?, aliases_json = ?, direction = ?, source_kinds_json = ?,
                active = ?,
                target_kinds_json = ?, revision_id = ?, updated_at = ?
            WHERE project_id = ? AND id = ? AND revision_id = ?
            """,
            (
                values["label"],
                json.dumps(values["aliases"], ensure_ascii=False),
                values["direction"],
                json.dumps(values["source_kinds"], ensure_ascii=False),
                1 if active else 0,
                json.dumps(values["target_kinds"], ensure_ascii=False),
                revision_id,
                updated_at,
                store.project_id,
                relation_type_id,
                expected_revision_id,
            ),
        )
        if cursor.rowcount != 1:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: relation type changed before save", status=409
            )
        row = connection.execute(
            "SELECT * FROM project_relation_types WHERE project_id = ? AND id = ?",
            (store.project_id, relation_type_id),
        ).fetchone()
    return _public_row(row)


def delete_custom_relation_type(
    store: Any,
    relation_type_id: str,
    *,
    expected_revision_id: str | None,
) -> None:
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
    with store._connect() as connection:
        row = connection.execute(
            "SELECT revision_id FROM project_relation_types WHERE project_id = ? AND id = ?",
            (store.project_id, relation_type_id),
        ).fetchone()
        if row is None:
            raise StoryStateError("relation type not found")
        if str(row["revision_id"]) != expected_revision_id:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: relation type version is stale", status=409
            )
        used = connection.execute(
            "SELECT 1 FROM relationships WHERE project_id = ? AND relation_type = ? LIMIT 1",
            (store.project_id, relation_type_id),
        ).fetchone()
        if used is not None:
            raise StoryRevisionError(
                "relation_type_in_use",
                "relation type is used by one or more relationships; reassign them before deleting it",
                status=409,
            )
        cursor = connection.execute(
            "DELETE FROM project_relation_types WHERE project_id = ? AND id = ? AND revision_id = ?",
            (store.project_id, relation_type_id, expected_revision_id),
        )
        if cursor.rowcount != 1:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: relation type changed before deletion", status=409
            )
