"""SQL for author-material preferences (AM04).

Only row access lives here.  Rules (bounds, normalization, CAS semantics) live in
``story_material_preferences``; every statement is project-scoped.
"""

from __future__ import annotations

import json
from typing import Any, Iterable, Sequence

#: 「没有偏好行」在服务层与传输层都用空串表示（而不是凭空造一条空行）。
NO_PREFERENCES_REVISION = ""


def read_preference(connection: Any, store: Any, entity_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM story_material_preferences WHERE project_id = ? AND entity_id = ?",
        (store.project_id, entity_id),
    ).fetchone()
    return dict(row) if row is not None else None


def upsert_preference(
    connection: Any,
    store: Any,
    entity_id: str,
    *,
    highlight_order: int | None,
    display_fields: Sequence[str],
    revision_id: str,
    updated_at: str,
) -> None:
    connection.execute(
        """
        INSERT INTO story_material_preferences
        (project_id, entity_id, highlight_order, display_fields_json, revision_id, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(project_id, entity_id) DO UPDATE SET
            highlight_order = excluded.highlight_order,
            display_fields_json = excluded.display_fields_json,
            revision_id = excluded.revision_id,
            updated_at = excluded.updated_at
        """,
        (
            store.project_id,
            entity_id,
            highlight_order,
            json.dumps(list(display_fields), ensure_ascii=False),
            revision_id,
            updated_at,
        ),
    )


def replace_tags(
    connection: Any,
    store: Any,
    entity_id: str,
    tags: Iterable[tuple[str, str]],
    *,
    created_at: str,
) -> None:
    """``tags`` 是 ``(normalized_label, label)`` 序列；整份替换，保持作者给的顺序。"""

    connection.execute(
        "DELETE FROM story_material_tags WHERE project_id = ? AND entity_id = ?",
        (store.project_id, entity_id),
    )
    for normalized, label in tags:
        connection.execute(
            """
            INSERT INTO story_material_tags
            (project_id, entity_id, normalized_label, label, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (store.project_id, entity_id, normalized, label, created_at),
        )


def read_tags(connection: Any, store: Any, entity_id: str) -> list[str]:
    rows = connection.execute(
        """
        SELECT label FROM story_material_tags
        WHERE project_id = ? AND entity_id = ?
        ORDER BY rowid
        """,
        (store.project_id, entity_id),
    ).fetchall()
    return [str(row[0]) for row in rows]


def read_order_row(connection: Any, store: Any) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM story_material_preference_order WHERE project_id = ?",
        (store.project_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def upsert_order_row(connection: Any, store: Any, *, revision_id: str, updated_at: str) -> None:
    connection.execute(
        """
        INSERT INTO story_material_preference_order (project_id, revision_id, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(project_id) DO UPDATE SET
            revision_id = excluded.revision_id,
            updated_at = excluded.updated_at
        """,
        (store.project_id, revision_id, updated_at),
    )


def highlighted_entity_ids(connection: Any, store: Any, *, limit: int | None = None) -> list[str]:
    """重点卡片的顺序：``highlight_order`` 升序、同序按 id 稳定；已删掉的实体不再出现。"""

    sql = """
        SELECT p.entity_id
        FROM story_material_preferences p
        JOIN entities e ON e.id = p.entity_id AND e.project_id = p.project_id
        WHERE p.project_id = ? AND p.highlight_order IS NOT NULL
        ORDER BY p.highlight_order ASC, p.entity_id ASC
    """
    params: tuple[Any, ...] = (store.project_id,)
    if limit is not None:
        sql += " LIMIT ?"
        params = (store.project_id, int(limit))
    rows = connection.execute(sql, params).fetchall()
    return [str(row[0]) for row in rows]


def count_highlighted(connection: Any, store: Any) -> int:
    row = connection.execute(
        """
        SELECT COUNT(*) FROM story_material_preferences p
        JOIN entities e ON e.id = p.entity_id AND e.project_id = p.project_id
        WHERE p.project_id = ? AND p.highlight_order IS NOT NULL
        """,
        (store.project_id,),
    ).fetchone()
    return int(row[0]) if row is not None else 0


def set_highlight_orders(connection: Any, store: Any, entity_ids: Sequence[str]) -> None:
    for index, entity_id in enumerate(entity_ids):
        connection.execute(
            """
            UPDATE story_material_preferences SET highlight_order = ?
            WHERE project_id = ? AND entity_id = ?
            """,
            (index, store.project_id, entity_id),
        )


def delete_preference(connection: Any, store: Any, entity_id: str) -> None:
    """实体删除时级联也会带走它们；这条给“显式清除某个实体的偏好”用。"""

    connection.execute(
        "DELETE FROM story_material_preferences WHERE project_id = ? AND entity_id = ?",
        (store.project_id, entity_id),
    )
    connection.execute(
        "DELETE FROM story_material_tags WHERE project_id = ? AND entity_id = ?",
        (store.project_id, entity_id),
    )


def all_rows(connection: Any, store: Any, table: str) -> list[dict[str, Any]]:
    allowed = (
        "story_material_preferences",
        "story_material_preference_order",
        "story_material_tags",
    )
    if table not in allowed:
        raise ValueError(f"unsupported material preferences table: {table}")
    rows = connection.execute(
        f"SELECT * FROM {table} WHERE project_id = ?",  # noqa: S608 - 表名来自固定白名单
        (store.project_id,),
    ).fetchall()
    return [dict(row) for row in rows]
