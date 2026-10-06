"""SQL for the author material type catalog and bindings (AM10).

Only row access: bounds, normalization and CAS live in ``story_material_type_service``.
Every statement is project-scoped, and the type id is never a name.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

TYPE_COLUMNS = (
    "project_id", "id", "normalized_label", "label", "base_kind", "active",
    "revision_id", "sort_order", "icon", "color_token", "created_at", "updated_at",
)


def list_types(connection: Any, store: Any, *, include_inactive: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM story_material_types WHERE project_id = ?"
    params: list[Any] = [store.project_id]
    if not include_inactive:
        sql += " AND active = 1"
    sql += " ORDER BY sort_order ASC, id ASC"
    return [dict(row) for row in connection.execute(sql, params).fetchall()]


def get_type(connection: Any, store: Any, type_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM story_material_types WHERE project_id = ? AND id = ?",
        (store.project_id, type_id),
    ).fetchone()
    return dict(row) if row is not None else None


def count_types(connection: Any, store: Any) -> int:
    row = connection.execute(
        "SELECT COUNT(*) FROM story_material_types WHERE project_id = ?", (store.project_id,)
    ).fetchone()
    return int(row[0]) if row is not None else 0


def label_taken(
    connection: Any, store: Any, normalized_label: str, *, exclude_id: str | None = None
) -> bool:
    sql = "SELECT 1 FROM story_material_types WHERE project_id = ? AND normalized_label = ?"
    params: list[Any] = [store.project_id, normalized_label]
    if exclude_id is not None:
        sql += " AND id <> ?"
        params.append(exclude_id)
    return connection.execute(sql, params).fetchone() is not None


def insert_type(
    connection: Any,
    store: Any,
    *,
    type_id: str,
    normalized_label: str,
    label: str,
    base_kind: str,
    revision_id: str,
    sort_order: int,
    icon: str | None,
    color_token: str | None,
    now: str,
) -> None:
    connection.execute(
        """
        INSERT INTO story_material_types
        (project_id, id, normalized_label, label, base_kind, active, revision_id,
         sort_order, icon, color_token, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)
        """,
        (
            store.project_id, type_id, normalized_label, label, base_kind,
            revision_id, sort_order, icon, color_token, now, now,
        ),
    )


def update_type(
    connection: Any,
    store: Any,
    type_id: str,
    *,
    fields: Mapping[str, Any],
    revision_id: str,
    now: str,
) -> None:
    allowed = ("normalized_label", "label", "active", "sort_order", "icon", "color_token")
    assignments = [f"{column} = ?" for column in allowed if column in fields]
    params: list[Any] = [fields[column] for column in allowed if column in fields]
    assignments.extend(["revision_id = ?", "updated_at = ?"])
    params.extend([revision_id, now, store.project_id, type_id])
    connection.execute(
        f"UPDATE story_material_types SET {', '.join(assignments)}"  # noqa: S608 - 列名来自白名单
        " WHERE project_id = ? AND id = ?",
        params,
    )


def delete_type(connection: Any, store: Any, type_id: str) -> None:
    connection.execute(
        "DELETE FROM story_material_types WHERE project_id = ? AND id = ?",
        (store.project_id, type_id),
    )


def binding_for_entity(connection: Any, store: Any, entity_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM story_material_bindings WHERE project_id = ? AND entity_id = ?",
        (store.project_id, entity_id),
    ).fetchone()
    return dict(row) if row is not None else None


def insert_binding(
    connection: Any,
    store: Any,
    *,
    entity_id: str,
    type_id: str,
    model_policy: str,
    now: str,
) -> None:
    connection.execute(
        """
        INSERT INTO story_material_bindings
        (project_id, entity_id, type_id, model_policy, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (store.project_id, entity_id, type_id, model_policy, now),
    )


def count_bindings(connection: Any, store: Any, type_id: str) -> int:
    row = connection.execute(
        "SELECT COUNT(*) FROM story_material_bindings WHERE project_id = ? AND type_id = ?",
        (store.project_id, type_id),
    ).fetchone()
    return int(row[0]) if row is not None else 0


def list_bindings(connection: Any, store: Any) -> list[dict[str, Any]]:
    return [
        dict(row)
        for row in connection.execute(
            "SELECT * FROM story_material_bindings WHERE project_id = ? ORDER BY entity_id",
            (store.project_id,),
        ).fetchall()
    ]


def all_rows(connection: Any, store: Any, table: str) -> list[dict[str, Any]]:
    allowed = ("story_material_types", "story_material_bindings")
    if table not in allowed:
        raise ValueError(f"unsupported material type table: {table}")
    return [
        dict(row)
        for row in connection.execute(
            f"SELECT * FROM {table} WHERE project_id = ?",  # noqa: S608 - 白名单表名
            (store.project_id,),
        ).fetchall()
    ]


def tables_present(connection: Any, names: Sequence[str]) -> frozenset[str]:
    return frozenset(
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        if str(row[0]) in set(names)
    )
