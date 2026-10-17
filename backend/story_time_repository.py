"""Project story-time rules and position-anchored entity state history."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Mapping

from .story_state_base import StoryStateError, _now


_STATE_FIELD_KINDS = {"core", "profile", "extension"}


def _json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise StoryStateError("story state value must be JSON-compatible") from exc


def _decode(value: Any) -> Any:
    try:
        return json.loads(str(value))
    except (TypeError, ValueError) as exc:
        raise StoryStateError("stored story state value is invalid JSON") from exc


def get_time_settings(store: Any) -> dict[str, Any]:
    with store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM story_time_settings WHERE project_id = ?", (store.project_id,)
        ).fetchone()
    if row is None:
        settings = {
            "project_id": store.project_id,
            "calendar_name": "",
            "era_name": "",
            "smallest_unit": "",
            "conventions": {},
            "revision_id": "0",
            "updated_at": None,
        }
    else:
        settings = {
            "project_id": str(row["project_id"]),
            "calendar_name": str(row["calendar_name"]),
            "era_name": str(row["era_name"]),
            "smallest_unit": str(row["smallest_unit"]),
            "conventions": _decode(row["conventions_json"]),
            "revision_id": str(row["revision_id"]),
            "updated_at": str(row["updated_at"]),
        }
    return settings


def get_time_model(store: Any) -> dict[str, Any]:
    return {
        "settings": get_time_settings(store),
        # `list_positions` caps explicit pagination limits at 200. The time
        # model is an aggregate snapshot, so read the full ordered set instead
        # of passing a limit that the repository contract rejects.
        "positions": store.list_positions(),
        "position_edges": store._all_position_edges(),
    }


def write_time_model(
    store: Any,
    *,
    calendar_name: str = "",
    era_name: str = "",
    smallest_unit: str = "",
    conventions: Mapping[str, Any] | None = None,
    expected_revision_id: str | None = None,
) -> dict[str, Any]:
    values = {
        "calendar_name": str(calendar_name or "").strip(),
        "era_name": str(era_name or "").strip(),
        "smallest_unit": str(smallest_unit or "").strip(),
    }
    if any(len(value) > 160 for value in values.values()):
        raise StoryStateError("story_time_setting_too_long")
    if conventions is not None and not isinstance(conventions, Mapping):
        raise StoryStateError("story_time_conventions_must_be_an_object")
    convention_json = _json(dict(conventions or {}))
    if len(convention_json) > 20_000:
        raise StoryStateError("story_time_conventions_too_large")
    with store._connect() as connection:
        current = connection.execute(
            "SELECT revision_id FROM story_time_settings WHERE project_id = ?",
            (store.project_id,),
        ).fetchone()
        revision = str(current["revision_id"]) if current else "0"
        if expected_revision_id is not None and str(expected_revision_id) != revision:
            raise StoryStateError("story_time_model_revision_moved")
        next_revision = str(int(revision) + 1)
        connection.execute(
            """
            INSERT INTO story_time_settings (
                project_id, calendar_name, era_name, smallest_unit,
                conventions_json, revision_id, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(project_id) DO UPDATE SET
                calendar_name = excluded.calendar_name,
                era_name = excluded.era_name,
                smallest_unit = excluded.smallest_unit,
                conventions_json = excluded.conventions_json,
                revision_id = excluded.revision_id,
                updated_at = excluded.updated_at
            """,
            (
                store.project_id,
                values["calendar_name"],
                values["era_name"],
                values["smallest_unit"],
                convention_json,
                next_revision,
                _now(),
            ),
        )
    return get_time_model(store)["settings"]


def _state_change_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "project_id": str(row["project_id"]),
        "entity_id": str(row["entity_id"]),
        "field_kind": str(row["field_kind"]),
        "field_id": str(row["field_id"]),
        "effective_position_id": str(row["effective_position_id"]),
        "before": _decode(row["before_json"]),
        "after": _decode(row["after_json"]),
        "evidence": _decode(row["evidence_json"]),
        "source": str(row["source"]),
        "created_at": str(row["created_at"]),
    }


def list_state_changes(store: Any, entity_id: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM story_state_changes WHERE project_id = ?"
    params: list[Any] = [store.project_id]
    if entity_id:
        sql += " AND entity_id = ?"
        params.append(store._required_text(entity_id, "entity_id"))
    sql += " ORDER BY created_at, id"
    with store._connect() as connection:
        rows = connection.execute(sql, params).fetchall()
    return [_state_change_row(row) for row in rows]


def record_state_changes(
    store: Any,
    *,
    entity_id: str,
    effective_position_id: str,
    changes: list[Mapping[str, Any]],
    source: str = "author",
) -> list[dict[str, Any]]:
    entity = store.get_entity(entity_id)
    if entity is None:
        raise StoryStateError("story state change entity not found")
    position = store.get_position(effective_position_id)
    if position is None:
        raise StoryStateError("story state change position not found in this project")
    if not changes or len(changes) > 64:
        raise StoryStateError("story state change requires between 1 and 64 fields")
    persisted: list[dict[str, Any]] = []
    with store.transaction(immediate=True):
        for item in changes:
            field_kind = str(item.get("field_kind") or "")
            field_id = store._required_text(item.get("field_id"), "field_id")
            if field_kind not in _STATE_FIELD_KINDS:
                raise StoryStateError("unsupported story state field kind")
            if len(field_id) > 200:
                raise StoryStateError("story state field id is too long")
            before_json = _json(item.get("before"))
            after_json = _json(item.get("after"))
            evidence = item.get("evidence") or []
            if not isinstance(evidence, list):
                raise StoryStateError("story state evidence must be a list")
            evidence_json = _json(evidence)
            if len(before_json) + len(after_json) + len(evidence_json) > 40_000:
                raise StoryStateError("story state change exceeds the field budget")
            row_id = store._new_id("state")
            created_at = _now()
            store._connect().execute(
                """
                INSERT INTO story_state_changes (
                    id, project_id, entity_id, field_kind, field_id,
                    effective_position_id, before_json, after_json, evidence_json,
                    source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row_id,
                    store.project_id,
                    entity_id,
                    field_kind,
                    field_id,
                    effective_position_id,
                    before_json,
                    after_json,
                    evidence_json,
                    str(source or "author")[:80],
                    created_at,
                ),
            )
            persisted.append(
                {
                    "id": row_id,
                    "project_id": store.project_id,
                    "entity_id": entity_id,
                    "field_kind": field_kind,
                    "field_id": field_id,
                    "effective_position_id": effective_position_id,
                    "before": item.get("before"),
                    "after": item.get("after"),
                    "evidence": evidence,
                    "source": str(source or "author")[:80],
                    "created_at": created_at,
                }
            )
    return persisted


def _current_field_values(store: Any, entity: Mapping[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    result: dict[tuple[str, str], dict[str, Any]] = {
        ("core", "name"): {"label": "名称", "value": entity.get("name")},
        ("core", "summary"): {"label": "简介", "value": entity.get("summary")},
    }
    kind = str(entity.get("kind") or "")
    from .story_material_profile_schema import PROFILE_FIELDS, material_profile_values

    values = material_profile_values(store, str(entity["id"]), kind)
    for field, label, _value_type in PROFILE_FIELDS.get(kind, ()):
        result[("profile", f"builtin:{field}")] = {"label": label, "value": values.get(field)}
    try:
        from .story_material_field_service import MaterialFieldService

        extension = MaterialFieldService(store).read_values(str(entity["id"]))
        extension_values = extension.get("values") or {}
        for definition in extension.get("definitions") or []:
            field_id = str(definition.get("id") or "")
            if field_id:
                result[("extension", field_id)] = {
                    "label": str(definition.get("label") or field_id),
                    "value": extension_values.get(field_id),
                }
    except Exception as exc:
        # Material kinds without the extension schema still have a useful core/profile view.
        if getattr(exc, "code", "") not in {"not_found", "unsupported_type"}:
            raise
    return result


def state_at_position(store: Any, entity_id: str, position_id: str) -> dict[str, Any]:
    entity = store.get_entity(entity_id)
    if entity is None:
        raise StoryStateError("entity not found")
    position = store.get_position(position_id)
    if position is None:
        raise StoryStateError("story position not found")
    current = _current_field_values(store, entity)
    history = list_state_changes(store, entity_id)
    position_ids = {position_id}
    position_ids.update(str(row["effective_position_id"]) for row in history)
    with store.connection_scope() as connection:
        order = {
            item: {
                "before": store._connected(
                    connection, kind="precedence", start=item, direction="in"
                ),
                "after": store._connected(
                    connection, kind="precedence", start=item, direction="out"
                ),
            }
            for item in position_ids
        }
    before = order[position_id]["before"]
    after = order[position_id]["after"]
    preceding_positions = set(before) | {position_id}
    future_positions = set(after)
    by_field: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in history:
        key = (str(row["field_kind"]), str(row["field_id"]))
        by_field.setdefault(key, []).append(row)

    def value_key(value: Any) -> str:
        return _json(value)

    fields: list[dict[str, Any]] = []
    keys = set(current) | set(by_field)
    for key in sorted(keys, key=lambda item: (item[0], item[1])):
        changes = by_field.get(key, [])
        earlier = [row for row in changes if row["effective_position_id"] in preceding_positions]
        later = [row for row in changes if row["effective_position_id"] in future_positions]
        unordered = [
            row for row in changes
            if row["effective_position_id"] not in preceding_positions | future_positions
        ]

        def extreme_positions(
            rows: list[dict[str, Any]], *, earliest: bool
        ) -> list[tuple[str, list[dict[str, Any]]]]:
            unique = {str(row["effective_position_id"]) for row in rows}
            selected: set[str] = set()
            for candidate in unique:
                related = order[candidate]["after"]
                incoming = order[candidate]["before"]
                if earliest:
                    if not any(other in incoming for other in unique if other != candidate):
                        selected.add(candidate)
                elif not any(other in related for other in unique if other != candidate):
                    selected.add(candidate)
            grouped: list[tuple[str, list[dict[str, Any]]]] = []
            for candidate in sorted(selected):
                same_position = sorted(
                    (row for row in rows if str(row["effective_position_id"]) == candidate),
                    key=lambda row: (str(row.get("created_at") or ""), str(row.get("id") or "")),
                )
                grouped.append((candidate, same_position))
            return grouped

        chosen = extreme_positions(earlier, earliest=False) if earlier else []
        status = "unknown"
        value = None
        evidence_rows: list[dict[str, Any]] = []
        if chosen:
            representatives = [rows[-1] for _position, rows in chosen]
            resolved = {value_key(row["after"]) for row in representatives}
            if len(resolved) == 1:
                status = "known"
                value = representatives[0]["after"]
                evidence_rows = [row for _position, rows in chosen for row in rows]
            else:
                status = "conflict"
                evidence_rows = [row for _position, rows in chosen for row in rows]
        elif later:
            earliest = extreme_positions(later, earliest=True)
            representatives = [rows[0] for _position, rows in earliest]
            prior_values = {value_key(row["before"]) for row in representatives}
            if len(prior_values) == 1:
                status = "known"
                value = representatives[0]["before"]
                evidence_rows = [row for _position, rows in earliest for row in rows]
            else:
                status = "conflict"
                evidence_rows = [row for _position, rows in earliest for row in rows]
        if unordered:
            # An incomparable change may have happened before or after this point.
            # Never present another branch's current value as settled history.
            if status != "conflict":
                status = "unknown"
                value = None
            evidence_rows = [*evidence_rows, *unordered]
        current_field = current.get(key)
        fields.append(
            {
                "field_kind": key[0],
                "field_id": key[1],
                "label": (current_field or {}).get("label", key[1]),
                "status": status if status != "unknown" else ("unanchored" if current_field else status),
                "value": value,
                "current_value": (current_field or {}).get("value"),
                "changes": evidence_rows,
            }
        )
    return {"entity_id": entity_id, "position": position, "fields": fields}
