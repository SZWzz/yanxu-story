"""SQL for the bounded author-material library projection (AM05).

One predicate builder feeds items, counts and highlights, so the numbers and the
page can never disagree.  Tags for a page are read in **one** statement for the
whole page (no per-entity query).
"""

from __future__ import annotations

import json
from typing import Any, Iterable, Mapping, Sequence

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
DEFAULT_HIGHLIGHT_LIMIT = 4

MATERIAL_STATUSES: tuple[str, ...] = ("unarchived", "archived", "all")
MATERIAL_SORTS: tuple[str, ...] = ("name", "updated")

_ITEM_COLUMNS = """
    e.id, e.kind, e.name, e.summary, e.aliases_json, e.status, e.revision_id, e.updated_at,
    p.highlight_order, p.display_fields_json, p.revision_id AS preference_revision_id
"""


def escape_like(value: str) -> str:
    """LIKE 的通配符按文字处理：作者搜 “%” 不该变成“任意”。"""

    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def build_filter(
    store: Any,
    *,
    kinds: Sequence[str] | None,
    q: str,
    status: str,
    type_id: str | None = None,
) -> tuple[str, list[Any]]:
    clauses = ["e.project_id = ?"]
    params: list[Any] = [store.project_id]
    clean_type = str(type_id or "").strip()
    if clean_type:
        # 作者自定义类型：只认**绑定**，不认 base_kind（两个自定义类型可以共用同一个 base_kind）。
        clauses.append(
            "EXISTS (SELECT 1 FROM story_material_bindings b"
            " WHERE b.project_id = e.project_id AND b.entity_id = e.id AND b.type_id = ?)"
        )
        params.append(clean_type)
    if status == "unarchived":
        clauses.append("e.status IN ('active', 'stale')")
    elif status == "archived":
        clauses.append("e.status = 'archived'")
    if kinds is not None:
        if not kinds:
            # 一个都不匹配的类型：给一个恒假谓词，别退化成“全都要”。
            clauses.append("1 = 0")
        else:
            clauses.append(f"e.kind IN ({', '.join('?' for _ in kinds)})")
            params.extend(kinds)
    needle = str(q or "").strip()
    if needle:
        pattern = f"%{escape_like(needle)}%"
        clauses.append(
            "("
            "e.name LIKE ? ESCAPE '\\' OR e.summary LIKE ? ESCAPE '\\'"
            " OR e.aliases_json LIKE ? ESCAPE '\\'"
            " OR EXISTS ("
            "  SELECT 1 FROM story_material_tags t"
            "  WHERE t.project_id = e.project_id AND t.entity_id = e.id"
            "    AND t.normalized_label LIKE ? ESCAPE '\\'"
            ")"
            ")"
        )
        params.extend([pattern, pattern, pattern, pattern.lower()])
    return " AND ".join(clauses), params


def order_clause(sort: str) -> str:
    if sort == "updated":
        return "e.updated_at DESC, e.id ASC"
    return "lower(e.name) ASC, e.id ASC"


def _rows_to_items(connection: Any, rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for row in rows:
        aliases = json.loads(row["aliases_json"] or "[]")
        display_fields = json.loads(row["display_fields_json"] or "[]") if row["display_fields_json"] else []
        items.append(
            {
                "id": str(row["id"]),
                "kind": str(row["kind"]),
                "name": str(row["name"]),
                "summary": str(row["summary"] or ""),
                "aliases": [str(alias) for alias in aliases] if isinstance(aliases, list) else [],
                "status": str(row["status"]),
                "revision_id": str(row["revision_id"]),
                "updated_at": str(row["updated_at"]),
                "highlight_order": int(row["highlight_order"]) if row["highlight_order"] is not None else None,
                "display_fields": [str(item) for item in display_fields] if isinstance(display_fields, list) else [],
                "preference_revision_id": str(row["preference_revision_id"]) if row["preference_revision_id"] else "",
            }
        )
    return items


def list_items(
    connection: Any,
    *,
    where: str,
    params: Sequence[Any],
    sort: str,
    limit: int,
    offset: int,
) -> list[dict[str, Any]]:
    rows = connection.execute(
        f"""
        SELECT {_ITEM_COLUMNS}
        FROM entities e
        LEFT JOIN story_material_preferences p
          ON p.project_id = e.project_id AND p.entity_id = e.id
        WHERE {where}
        ORDER BY {order_clause(sort)}
        LIMIT ? OFFSET ?
        """,  # noqa: S608 - where/order 都由本模块的参数化片段拼出
        (*params, int(limit), int(offset)),
    ).fetchall()
    return _rows_to_items(connection, rows)


def list_highlights(
    connection: Any,
    *,
    where: str,
    params: Sequence[Any],
    limit: int,
    offset: int,
) -> list[dict[str, Any]]:
    rows = connection.execute(
        f"""
        SELECT {_ITEM_COLUMNS}
        FROM entities e
        JOIN story_material_preferences p
          ON p.project_id = e.project_id AND p.entity_id = e.id
        WHERE {where} AND p.highlight_order IS NOT NULL
        ORDER BY p.highlight_order ASC, e.id ASC
        LIMIT ? OFFSET ?
        """,  # noqa: S608
        (*params, int(limit), int(offset)),
    ).fetchall()
    return _rows_to_items(connection, rows)


def count_items(connection: Any, *, where: str, params: Sequence[Any]) -> int:
    row = connection.execute(
        f"SELECT COUNT(*) FROM entities e WHERE {where}",  # noqa: S608
        tuple(params),
    ).fetchone()
    return int(row[0]) if row is not None else 0


def count_highlights(connection: Any, *, where: str, params: Sequence[Any]) -> int:
    row = connection.execute(
        f"""
        SELECT COUNT(*)
        FROM entities e
        JOIN story_material_preferences p
          ON p.project_id = e.project_id AND p.entity_id = e.id
        WHERE {where} AND p.highlight_order IS NOT NULL
        """,  # noqa: S608
        tuple(params),
    ).fetchone()
    return int(row[0]) if row is not None else 0


def count_by_kind(connection: Any, *, where: str, params: Sequence[Any]) -> dict[str, int]:
    rows = connection.execute(
        f"SELECT e.kind, COUNT(*) FROM entities e WHERE {where} GROUP BY e.kind",  # noqa: S608
        tuple(params),
    ).fetchall()
    return {str(row[0]): int(row[1]) for row in rows}


def bindings_for_entities(
    connection: Any,
    store: Any,
    entity_ids: Sequence[str],
) -> dict[str, dict[str, Any]]:
    """整页一次查完“绑到作者自定义类型”的条目；没绑定的不出现在返回值里。

    返回的形状与 `builtin_type_for_kind()` 一致（`type_id` / `type_label` / `base_kind`），
    调用方可以直接 `binding or builtin 投影`。
    """

    wanted = sorted({str(entity_id) for entity_id in entity_ids if str(entity_id)})
    if not wanted or not _table_exists(connection, "story_material_types"):
        return {}
    placeholders = ", ".join("?" for _ in wanted)
    rows = connection.execute(
        f"""
        SELECT b.entity_id AS entity_id, t.id AS type_id, t.label AS type_label,
               t.base_kind AS base_kind, t.icon AS icon, t.color_token AS color_token
        FROM story_material_bindings b
        JOIN story_material_types t
          ON t.project_id = b.project_id AND t.id = b.type_id
        WHERE b.project_id = ? AND b.entity_id IN ({placeholders})
        """,  # noqa: S608 - 常量表名 + 占位符
        (store.project_id, *wanted),
    ).fetchall()
    return {
        str(row["entity_id"]): {
            "type_id": str(row["type_id"]),
            "type_label": str(row["type_label"]),
            "base_kind": str(row["base_kind"]),
            # 作者给类型挑的图标/颜色：跟着绑定条目走，列表行才画得出来。
            "icon": str(row["icon"]) if row["icon"] else None,
            "color_token": str(row["color_token"]) if row["color_token"] else None,
        }
        for row in rows
    }


def type_exists(connection: Any, store: Any, type_id: str) -> bool:
    """这个类型在当前项目里存在吗（停用的也算存在，作者要能翻旧条目）。"""

    if not _table_exists(connection, "story_material_types"):
        return False
    row = connection.execute(
        "SELECT 1 FROM story_material_types WHERE project_id = ? AND id = ?",
        (store.project_id, str(type_id)),
    ).fetchone()
    return row is not None


def _table_exists(connection: Any, table: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()
    return row is not None


def entries_for_type(
    connection: Any,
    store: Any,
    *,
    kinds: Sequence[str] | None,
    type_id: str | None,
    exclude_entity_id: str | None = None,
    sample_limit: int = 5,
) -> dict[str, Any]:
    """某个作者类型下还有哪些条目：有界计数 + 至多 `sample_limit` 个名字。

    与列表投影共用同一套可见性（`unarchived`），所以“影响 N 条”与作者在列表里
    看到的是同一件事。
    """

    where, params = build_filter(store, kinds=kinds, q="", status="unarchived", type_id=type_id)
    clean_exclude = str(exclude_entity_id or "").strip()
    if clean_exclude:
        # 发起提升的那一条本来就有这个字段：影响面算的是**别的**条目。
        where = f"{where} AND e.id <> ?"
        params = [*params, clean_exclude]
    total = count_items(connection, where=where, params=params)
    names = [
        str(row[0])
        for row in connection.execute(
            f"SELECT e.name FROM entities e WHERE {where} ORDER BY e.name, e.id LIMIT ?",  # noqa: S608
            (*params, max(0, int(sample_limit))),
        ).fetchall()
    ]
    return {"count": total, "sample": names}


def count_by_type(
    connection: Any, *, where: str, params: Sequence[Any]
) -> list[tuple[str, str | None, int]]:
    """按「kind + 绑定到的类型」计数：绑定了就用作者类型，没绑定交给调用方投 builtin。"""

    rows = connection.execute(
        f"""
        SELECT e.kind AS kind, b.type_id AS bound_type_id, COUNT(*) AS total
        FROM entities e
        LEFT JOIN story_material_bindings b
          ON b.project_id = e.project_id AND b.entity_id = e.id
        WHERE {where}
        GROUP BY e.kind, b.type_id
        """,  # noqa: S608 - where 由本模块的参数化片段拼出
        tuple(params),
    ).fetchall()
    return [(str(row["kind"]), row["bound_type_id"], int(row["total"])) for row in rows]


def tags_for_entities(
    connection: Any, store: Any, entity_ids: Sequence[str]
) -> dict[str, list[str]]:
    """整页一次查完标签；没有标签的实体不出现在返回值里。"""

    if not entity_ids:
        return {}
    placeholders = ", ".join("?" for _ in entity_ids)
    rows = connection.execute(
        f"""
        SELECT entity_id, label FROM story_material_tags
        WHERE project_id = ? AND entity_id IN ({placeholders})
        ORDER BY rowid
        """,  # noqa: S608
        (store.project_id, *entity_ids),
    ).fetchall()
    found: dict[str, list[str]] = {}
    for row in rows:
        found.setdefault(str(row[0]), []).append(str(row[1]))
    return found


def order_revision(connection: Any, store: Any) -> str:
    row = connection.execute(
        "SELECT revision_id FROM story_material_preference_order WHERE project_id = ?",
        (store.project_id,),
    ).fetchone()
    return str(row[0]) if row is not None else ""


def display_values_for_page(
    connection: Any,
    store: Any,
    items: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """当前页的显示字段值：**一条查询**读完整页（不是每条资料一问）。

    作者在列表里勾的那两个字段只在这里取值；没有值的条目不进返回值（调用方给 `{}`）。
    """

    wanted: dict[str, set[str]] = {}
    for item in items:
        field_ids = {str(value) for value in item.get("display_fields", []) if str(value)}
        if field_ids:
            wanted[str(item["id"])] = field_ids
    if not wanted:
        return {}
    entity_placeholders = ", ".join("?" for _ in wanted)
    field_ids = sorted({field_id for ids in wanted.values() for field_id in ids})
    field_placeholders = ", ".join("?" for _ in field_ids)
    rows = connection.execute(
        f"""
        SELECT entity_id, field_id, value_json FROM story_material_values
        WHERE project_id = ? AND entity_id IN ({entity_placeholders})
          AND field_id IN ({field_placeholders})
        """,  # noqa: S608 - 占位符由上面的长度生成
        (store.project_id, *wanted.keys(), *field_ids),
    ).fetchall()
    values: dict[str, dict[str, Any]] = {}
    for row in rows:
        entity_id = str(row["entity_id"])
        if entity_id not in wanted:
            continue
        parsed = json.loads(str(row["value_json"])) if row["value_json"] else None
        values.setdefault(entity_id, {})[str(row["field_id"])] = parsed
    return values


def display_field_labels(
    connection: Any,
    store: Any,
    field_ids: Iterable[str],
) -> dict[str, str]:
    """勾成列表显示字段的那些字段的标签：**一条查询**读完整页要用到的那几个。

    标签是字段定义（不是值），所以整页共用一份；页面里没有值也照样给标签，
    界面才能显示“已勾选但这条没填”的诚实状态。
    """

    wanted = sorted({str(field_id) for field_id in field_ids if str(field_id)})
    if not wanted:
        return {}
    placeholders = ", ".join("?" for _ in wanted)
    rows = connection.execute(
        f"SELECT id, label FROM story_material_fields"  # noqa: S608 - 常量表名 + 占位符
        f" WHERE project_id = ? AND id IN ({placeholders})",
        (store.project_id, *wanted),
    ).fetchall()
    return {str(row["id"]): str(row["label"]) for row in rows}
