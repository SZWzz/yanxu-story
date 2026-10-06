"""AM17（前半）：单选字段的选项与 choice 值。

单选是**定义侧的列表 + 值侧引用 option_id**：
* 选项改名保 `option_id`（值指向的是 ID，不是名字）；
* 已经被值用过的选项只能**停用**，不能删；
* choice 值必须是该字段**当前启用**的选项之一（停用的选项不接新值，但旧值仍读得出来）。
"""

from __future__ import annotations

import unicodedata
from typing import Any

from .story_material_field_repository import (
    delete_value,
    get_field,
    insert_binding,
    list_options,
    list_fields as list_field_rows,
    values_for_entity,
)
from .story_material_field_rules import MaterialError

MATERIAL_OPTION_MAX_PER_FIELD = 50
MATERIAL_OPTION_LABEL_MAX_CHARS = 80


def normalize_option_label(label: str) -> str:
    return unicodedata.normalize("NFKC", str(label or "")).strip().casefold()


def clean_option_label(label: Any) -> str:
    clean = str(label or "").strip()
    if not clean:
        raise MaterialError("invalid", "option label must not be empty", status=400)
    if len(clean) > MATERIAL_OPTION_LABEL_MAX_CHARS:
        raise MaterialError(
            "invalid",
            f"option label must be at most {MATERIAL_OPTION_LABEL_MAX_CHARS} characters",
            status=400,
        )
    return clean


def _option_rows(connection: Any, store: Any, field_id: str) -> list[dict[str, Any]]:
    """选项行的对外形状：`active` 一律给布尔（SQLite 里存的是 0/1）。"""

    rows = list_options(connection, store, field_id)
    for row in rows:
        row["active"] = bool(row["active"])
    return rows


def create_option(
    service: Any,
    connection: Any,
    store: Any,
    field_id: str,
    label: str,
    expected_revision_id: str,
) -> dict[str, Any]:
    """给一个 choice 字段加选项：CAS 走**字段定义**的 revision。"""

    clean_label = clean_option_label(label)
    row = get_field(connection, store, field_id)
    if row is None:
        raise MaterialError("not_found", f"unknown material field: {field_id}", status=404)
    if str(row["value_type"]) != "choice":
        raise MaterialError("invalid", "options only apply to choice fields", status=400)
    if str(row["revision_id"]) != str(expected_revision_id or ""):
        from .story_state_base import StoryRevisionError

        raise StoryRevisionError(
            "revision_conflict", "revision conflict: material field changed", status=409
        )
    existing = _option_rows(connection, store, field_id)
    normalized = normalize_option_label(clean_label)
    if any(str(option["normalized_label"]) == normalized for option in existing):
        raise MaterialError("option_name_taken", f"option label is taken: {clean_label}", status=409)
    if len(existing) >= MATERIAL_OPTION_MAX_PER_FIELD:
        raise MaterialError(
            "invalid",
            f"a choice field can hold at most {MATERIAL_OPTION_MAX_PER_FIELD} options",
            status=400,
        )
    option_id = store._new_id("mopt")
    connection.execute(
        """
        INSERT INTO story_material_options
        (project_id, field_id, id, label, normalized_label, active, sort_order, created_at)
        VALUES (?, ?, ?, ?, ?, 1, ?, ?)
        """,
        (
            store.project_id, field_id, option_id, clean_label, normalized,
            len(existing) + 1, _now(),
        ),
    )
    # 选项集合变了：字段定义也推进一个 revision，别人的 CAS 才知道目录动过。
    from .story_material_field_repository import update_field

    update_field(
        connection, store, field_id, fields={}, revision_id=store._new_id("mfrev"), now=_now()
    )
    fresh = get_field(connection, store, field_id)
    return {
        "option": next(
            option for option in _option_rows(connection, store, field_id) if option["id"] == option_id
        ),
        "field_revision_id": str(fresh["revision_id"]) if fresh is not None else "",
    }


def patch_option(
    service: Any,
    connection: Any,
    store: Any,
    field_id: str,
    option_id: str,
    patch: dict[str, Any],
    expected_revision_id: str,
) -> dict[str, Any]:
    from .story_state_base import StoryRevisionError

    row = get_field(connection, store, field_id)
    if row is None:
        raise MaterialError("not_found", f"unknown material field: {field_id}", status=404)
    if str(row["revision_id"]) != str(expected_revision_id or ""):
        raise StoryRevisionError(
            "revision_conflict", "revision conflict: material field changed", status=409
        )
    options = _option_rows(connection, store, field_id)
    option = next((item for item in options if str(item["id"]) == option_id), None)
    if option is None:
        raise MaterialError("not_found", f"unknown material option: {option_id}", status=404)
    unknown = sorted(set(patch) - {"label", "active", "sort_order"})
    if unknown:
        raise MaterialError("invalid", f"unsupported field: {unknown[0]}", status=400)

    fields: dict[str, Any] = {}
    if "label" in patch:
        clean_label = clean_option_label(patch["label"])
        normalized = normalize_option_label(clean_label)
        if any(
            str(item["normalized_label"]) == normalized and str(item["id"]) != option_id
            for item in options
        ):
            raise MaterialError(
                "option_name_taken", f"option label is taken: {clean_label}", status=409
            )
        fields["label"] = clean_label
        fields["normalized_label"] = normalized
    if "active" in patch:
        if not isinstance(patch["active"], bool):
            raise MaterialError("invalid", "active must be a boolean", status=400)
        fields["active"] = 1 if patch["active"] else 0
    if "sort_order" in patch:
        if isinstance(patch["sort_order"], bool) or not isinstance(patch["sort_order"], int):
            raise MaterialError("invalid", "sort_order must be an integer", status=400)
        fields["sort_order"] = int(patch["sort_order"])
    if fields:
        assignments = ", ".join(f"{key} = ?" for key in fields)
        connection.execute(
            f"UPDATE story_material_options SET {assignments}"  # noqa: S608 - 白名单列名
            " WHERE project_id = ? AND field_id = ? AND id = ?",
            (*fields.values(), store.project_id, field_id, option_id),
        )
        from .story_material_field_repository import update_field

        update_field(
            connection, store, field_id, fields={}, revision_id=store._new_id("mfrev"), now=_now()
        )
    fresh_field = get_field(connection, store, field_id)
    fresh = next(
        item for item in _option_rows(connection, store, field_id) if str(item["id"]) == option_id
    )
    return {
        "option": fresh,
        "field_revision_id": str(fresh_field["revision_id"]) if fresh_field is not None else "",
    }


def choice_value_allowed(connection: Any, store: Any, field_id: str, raw: Any) -> str:
    """choice 值：必须是这个字段**当前启用**的选项 ID。"""

    option_id = str(raw or "").strip()
    if not option_id:
        raise MaterialError("invalid", "choice value must be an option id", status=400)
    options = _option_rows(connection, store, field_id)
    option = next((item for item in options if str(item["id"]) == option_id), None)
    if option is None:
        raise MaterialError("invalid", f"unknown option for this field: {option_id}", status=400)
    if not int(option["active"]):
        raise MaterialError(
            "option_inactive", f"option is inactive: {option['label']}", status=409
        )
    return option_id


def _now() -> str:
    from .story_state_base import _now as now

    return now()
