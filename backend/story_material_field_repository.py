"""SQL for material field definitions, bindings and values (AM11).

Only row access.  Bounds, normalization and CAS live in ``story_material_field_service``.
Every statement is project-scoped; a value row cannot exist without its binding (composite FK).
"""

from __future__ import annotations

import json
from typing import Any, Sequence

FIELD_COLUMNS = (
    "project_id", "id", "type_key", "owner_entity_id", "label", "value_type",
    "config_json", "active", "sort_order", "revision_id", "created_at", "updated_at",
)


def list_fields(
    connection: Any,
    store: Any,
    *,
    type_key: str | None = None,
    owner_entity_id: str | None = None,
    include_inactive: bool = False,
) -> list[dict[str, Any]]:
    sql = "SELECT * FROM story_material_fields WHERE project_id = ?"
    params: list[Any] = [store.project_id]
    if type_key is not None:
        sql += " AND type_key = ?"
        params.append(type_key)
    if owner_entity_id is not None:
        sql += " AND owner_entity_id = ?"
        params.append(owner_entity_id)
    if not include_inactive:
        sql += " AND active = 1"
    sql += " ORDER BY sort_order ASC, id ASC"
    return [dict(row) for row in connection.execute(sql, params).fetchall()]


def get_field(connection: Any, store: Any, field_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM story_material_fields WHERE project_id = ? AND id = ?",
        (store.project_id, field_id),
    ).fetchone()
    return dict(row) if row is not None else None


def count_fields(connection: Any, store: Any) -> int:
    row = connection.execute(
        "SELECT COUNT(*) FROM story_material_fields WHERE project_id = ?", (store.project_id,)
    ).fetchone()
    return int(row[0]) if row is not None else 0


def insert_field(
    connection: Any,
    store: Any,
    *,
    field_id: str,
    type_key: str,
    owner_entity_id: str | None,
    label: str,
    value_type: str,
    config: dict[str, Any],
    revision_id: str,
    sort_order: int,
    now: str,
) -> None:
    connection.execute(
        """
        INSERT INTO story_material_fields
        (project_id, id, type_key, owner_entity_id, label, value_type, config_json,
         active, sort_order, revision_id, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
        """,
        (
            store.project_id, field_id, type_key, owner_entity_id, label, value_type,
            json.dumps(config, ensure_ascii=False), sort_order, revision_id, now, now,
        ),
    )


def update_field(
    connection: Any,
    store: Any,
    field_id: str,
    *,
    fields: dict[str, Any],
    revision_id: str,
    now: str,
) -> None:
    allowed = ("type_key", "owner_entity_id", "label", "value_type", "config_json", "active", "sort_order")
    assignments = [f"{column} = ?" for column in allowed if column in fields]
    params: list[Any] = [fields[column] for column in allowed if column in fields]
    assignments.extend(["revision_id = ?", "updated_at = ?"])
    params.extend([revision_id, now, store.project_id, field_id])
    connection.execute(
        f"UPDATE story_material_fields SET {', '.join(assignments)}"  # noqa: S608 - 白名单列名
        " WHERE project_id = ? AND id = ?",
        params,
    )


def delete_field(connection: Any, store: Any, field_id: str) -> None:
    connection.execute(
        "DELETE FROM story_material_fields WHERE project_id = ? AND id = ?",
        (store.project_id, field_id),
    )


def bound_field_ids(connection: Any, store: Any, entity_id: str) -> list[str]:
    rows = connection.execute(
        """
        SELECT field_id FROM story_material_field_bindings
        WHERE project_id = ? AND entity_id = ?
        ORDER BY field_id
        """,
        (store.project_id, entity_id),
    ).fetchall()
    return [str(row[0]) for row in rows]


def binding_exists(connection: Any, store: Any, entity_id: str, field_id: str) -> bool:
    return connection.execute(
        """
        SELECT 1 FROM story_material_field_bindings
        WHERE project_id = ? AND entity_id = ? AND field_id = ?
        """,
        (store.project_id, entity_id, field_id),
    ).fetchone() is not None


def insert_binding(connection: Any, store: Any, entity_id: str, field_id: str, *, now: str) -> None:
    connection.execute(
        """
        INSERT OR IGNORE INTO story_material_field_bindings
        (project_id, entity_id, field_id, created_at) VALUES (?, ?, ?, ?)
        """,
        (store.project_id, entity_id, field_id, now),
    )


def remove_binding(connection: Any, store: Any, entity_id: str, field_id: str) -> None:
    connection.execute(
        """
        DELETE FROM story_material_field_bindings
        WHERE project_id = ? AND entity_id = ? AND field_id = ?
        """,
        (store.project_id, entity_id, field_id),
    )


def count_bindings_for_field(connection: Any, store: Any, field_id: str) -> int:
    row = connection.execute(
        """
        SELECT COUNT(*) FROM story_material_field_bindings
        WHERE project_id = ? AND field_id = ?
        """,
        (store.project_id, field_id),
    ).fetchone()
    return int(row[0]) if row is not None else 0


def count_values_for_field(connection: Any, store: Any, field_id: str) -> int:
    row = connection.execute(
        "SELECT COUNT(*) FROM story_material_values WHERE project_id = ? AND field_id = ?",
        (store.project_id, field_id),
    ).fetchone()
    return int(row[0]) if row is not None else 0


def values_for_entity(connection: Any, store: Any, entity_id: str) -> list[dict[str, Any]]:
    return [
        dict(row)
        for row in connection.execute(
            """
            SELECT * FROM story_material_values WHERE project_id = ? AND entity_id = ?
            ORDER BY field_id
            """,
            (store.project_id, entity_id),
        ).fetchall()
    ]


def upsert_value(
    connection: Any,
    store: Any,
    entity_id: str,
    field_id: str,
    *,
    value_json: str | None,
    target_entity_id: str | None,
    now: str,
) -> None:
    connection.execute(
        """
        INSERT INTO story_material_values
        (project_id, entity_id, field_id, value_json, target_entity_id, reference_status, updated_at)
        VALUES (?, ?, ?, ?, ?, 'active', ?)
        ON CONFLICT(project_id, entity_id, field_id) DO UPDATE SET
            value_json = excluded.value_json,
            target_entity_id = excluded.target_entity_id,
            reference_status = 'active',
            updated_at = excluded.updated_at
        """,
        (store.project_id, entity_id, field_id, value_json, target_entity_id, now),
    )


def delete_value(connection: Any, store: Any, entity_id: str, field_id: str) -> None:
    connection.execute(
        """
        DELETE FROM story_material_values
        WHERE project_id = ? AND entity_id = ? AND field_id = ?
        """,
        (store.project_id, entity_id, field_id),
    )


def list_options(connection: Any, store: Any, field_id: str) -> list[dict[str, Any]]:
    return [
        dict(row)
        for row in connection.execute(
            """
            SELECT * FROM story_material_options WHERE project_id = ? AND field_id = ?
            ORDER BY sort_order ASC, id ASC
            """,
            (store.project_id, field_id),
        ).fetchall()
    ]


def all_rows(connection: Any, store: Any, table: str) -> list[dict[str, Any]]:
    allowed = (
        "story_material_fields", "story_material_options",
        "story_material_field_bindings", "story_material_values",
    )
    if table not in allowed:
        raise ValueError(f"unsupported material field table: {table}")
    return [
        dict(row)
        for row in connection.execute(
            f"SELECT * FROM {table} WHERE project_id = ?",  # noqa: S608 - 白名单表名
            (store.project_id,),
        ).fetchall()
    ]


def rows_for_entity(connection: Any, store: Any, table: str, entity_id: str) -> list[dict[str, Any]]:
    if table not in {"story_material_field_bindings", "story_material_values"}:
        raise ValueError(f"unsupported material field table: {table}")
    return [
        dict(row)
        for row in connection.execute(
            f"SELECT * FROM {table} WHERE project_id = ? AND entity_id = ?",  # noqa: S608
            (store.project_id, entity_id),
        ).fetchall()
    ]


def options_for_owner(connection: Any, store: Any, entity_id: str) -> list[dict[str, Any]]:
    """只属于这条资料（私有）的字段的选项：粘回这条资料时它们得一起回来。"""

    return [
        dict(row)
        for row in connection.execute(
            """
            SELECT o.* FROM story_material_options o
            JOIN story_material_fields f
              ON f.project_id = o.project_id AND f.id = o.field_id
            WHERE o.project_id = ? AND f.owner_entity_id = ?
            ORDER BY o.field_id, o.sort_order, o.id
            """,
            (store.project_id, entity_id),
        ).fetchall()
    ]


def references_to(connection: Any, store: Any, target_entity_id: str) -> list[dict[str, Any]]:
    """所有把某个实体当作目标值的扩展属性（作者显式删除前要列出它们）。"""

    return [
        dict(row)
        for row in connection.execute(
            """
            SELECT v.entity_id, v.field_id, f.label AS field_label, f.type_key
            FROM story_material_values v
            JOIN story_material_fields f
              ON f.project_id = v.project_id AND f.id = v.field_id
            WHERE v.project_id = ? AND v.target_entity_id = ?
            ORDER BY v.entity_id, v.field_id
            """,
            (store.project_id, target_entity_id),
        ).fetchall()
    ]


def reference_targets(connection: Any, store: Any, entity_id: str) -> dict[str, str]:
    """这条资料里 field_id → 目标实体 ID（用于派生“目标暂不可用”）。"""

    return {
        str(row["field_id"]): str(row["target_entity_id"])
        for row in connection.execute(
            """
            SELECT field_id, target_entity_id FROM story_material_values
            WHERE project_id = ? AND entity_id = ? AND target_entity_id IS NOT NULL
            """,
            (store.project_id, entity_id),
        ).fetchall()
    }
