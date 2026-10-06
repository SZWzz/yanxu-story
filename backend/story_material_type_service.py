"""作者资料类型目录、绑定与原子创建（AM10）。

一条纪律贯穿全部：**类型身份（`type_id`）与能力（`base_kind`）分开**，创建走一个事务。
名字只是显示名：改名不换 ID，重名（NFKC 后）在项目内拒绝，预设与专用入口的名字被占住。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from .story_material_type_repository import (
    all_rows,
    binding_for_entity,
    count_bindings,
    count_types,
    delete_type as delete_type_row,
    get_type,
    insert_binding,
    insert_type,
    label_taken,
    list_bindings,
    list_types as list_type_rows,
    update_type as update_type_row,
)
from .story_material_type_rules import (
    CUSTOM_TYPE_PREFIX,
    MATERIAL_BASE_KINDS,
    MATERIAL_MODEL_POLICY,
    MATERIAL_TYPE_MAX_PER_PROJECT,
    MATERIAL_TYPE_ICON_MAX_CHARS,
    MATERIAL_TYPE_COLOR_MAX_CHARS,
    MaterialError,
    builtin_type_for_kind,
    clean_base_kind,
    clean_optional_text,
    clean_sort_order,
    clean_type_label,
    ensure_patch_keys,
    is_builtin_type_id,
    is_custom_type_id,
    kinds_for_type_key,
    list_builtin_types,
    normalize_type_label,
    reserved_type_labels,
)
from .story_entity_kind_catalog import can_create_story_entity
from .story_state_base import StoryRevisionError, _now


def _preset_creation_kind(kind: str) -> bool:
    """这个预设 kind 能不能被当作资料类型直接创建（`generic` 与专用入口都不能）。"""

    return bool(can_create_story_entity(kind))


def _project_custom_type(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "label": str(row["label"]),
        "base_kind": str(row["base_kind"]),
        "active": bool(row["active"]),
        "revision_id": str(row["revision_id"]),
        "sort_order": int(row["sort_order"]),
        "icon": row["icon"],
        "color_token": row["color_token"],
        "is_builtin": False,
    }


class MaterialTypeService:
    """作者类型目录与条目创建；`store` 是项目限定的 StoryStateStore。"""

    def __init__(self, store: Any, notes_root: str | Path | None = None) -> None:
        self._store = store
        self._notes_root = Path(notes_root) if notes_root is not None else None

    # ------------------------------------------------------------------ 读

    def list_types(self, include_inactive: bool = False) -> list[dict[str, Any]]:
        with self._store._connect() as connection:
            custom = list_type_rows(connection, self._store, include_inactive=include_inactive)
        return [*list_builtin_types(), *[_project_custom_type(row) for row in custom]]

    def type_for_entity(self, entity_id: str) -> dict[str, Any]:
        """这条资料的作者类型：有绑定就按绑定（含已停用的），否则按 kind 投到预设。"""

        store = self._store
        clean_id = store._required_text(entity_id, "entity_id")
        entity = store.get_entity(clean_id)
        if entity is None:
            raise MaterialError("not_found", f"material entity not found: {clean_id}", status=404)
        with store._connect() as connection:
            binding = binding_for_entity(connection, store, clean_id)
            if binding is not None:
                row = get_type(connection, store, str(binding["type_id"]))
                if row is not None:
                    projection = _project_custom_type(row)
                    projection["model_policy"] = str(binding["model_policy"])
                    return projection
        projection = builtin_type_for_kind(str(entity["kind"]))
        return {
            "id": projection["type_id"],
            "label": projection["type_label"],
            "base_kind": projection["base_kind"],
            "active": True,
            "revision_id": "",
            "sort_order": 0,
            "icon": None,
            "color_token": None,
            "is_builtin": True,
            "model_policy": "canon",
        }

    # ------------------------------------------------------------------ 写

    def create_type(self, label: str, base_kind: str = "generic") -> dict[str, Any]:
        store = self._store
        clean_label = clean_type_label(label)
        normalized = normalize_type_label(clean_label)
        if normalized in reserved_type_labels():
            raise MaterialError("invalid", f"type label is reserved: {clean_label}", status=400)
        clean_kind = clean_base_kind(base_kind, default="generic")

        with store.transaction(immediate=True) as connection:
            if count_types(connection, store) >= MATERIAL_TYPE_MAX_PER_PROJECT:
                raise MaterialError(
                    "invalid",
                    f"a project can hold at most {MATERIAL_TYPE_MAX_PER_PROJECT} material types",
                    status=400,
                )
            if label_taken(connection, store, normalized):
                raise MaterialError("type_name_taken", f"type label is taken: {clean_label}", status=409)
            type_id = store._new_id("mtype")
            revision_id = store._new_id("mtreev")
            insert_type(
                connection,
                store,
                type_id=type_id,
                normalized_label=normalized,
                label=clean_label,
                base_kind=clean_kind,
                revision_id=revision_id,
                sort_order=count_types(connection, store) + 1,
                icon=None,
                color_token=None,
                now=_now(),
            )
            row = get_type(connection, store, type_id)

        if row is None:  # pragma: no cover - 刚刚写进去的行不该消失
            raise MaterialError("failed", "material type was not written", status=500)
        if not type_id.startswith(CUSTOM_TYPE_PREFIX):  # pragma: no cover - 前缀由服务端生成
            raise MaterialError("failed", "material type id has an unexpected shape", status=500)
        return _project_custom_type(row)

    def patch_type(self, type_id: str, patch: Mapping[str, Any], expected_revision_id: str) -> dict[str, Any]:
        store = self._store
        clean_id = store._required_text(type_id, "type_id")
        if is_builtin_type_id(clean_id):
            raise MaterialError("invalid", "builtin material types cannot be modified", status=400)
        if not isinstance(patch, Mapping):
            raise MaterialError("invalid", "type patch must be an object", status=400)
        if "base_kind" in patch:
            raise MaterialError(
                "invalid", "base_kind cannot be changed after creation", status=400
            )
        ensure_patch_keys(patch, ("label", "active", "sort_order", "icon", "color_token"))
        expected = str(expected_revision_id or "")

        with store.transaction(immediate=True) as connection:
            row = get_type(connection, store, clean_id)
            if row is None:
                raise MaterialError("not_found", f"unknown material type: {clean_id}", status=404)
            if str(row["revision_id"]) != expected:
                raise StoryRevisionError(
                    "revision_conflict", "revision conflict: material type changed", status=409
                )
            fields: dict[str, Any] = {}
            if "label" in patch:
                clean_label = clean_type_label(patch["label"])
                normalized = normalize_type_label(clean_label)
                if normalized in reserved_type_labels():
                    raise MaterialError(
                        "invalid", f"type label is reserved: {clean_label}", status=400
                    )
                if label_taken(connection, store, normalized, exclude_id=clean_id):
                    raise MaterialError(
                        "type_name_taken", f"type label is taken: {clean_label}", status=409
                    )
                fields["label"] = clean_label
                fields["normalized_label"] = normalized
            if "active" in patch:
                if not isinstance(patch["active"], bool):
                    raise MaterialError("invalid", "active must be a boolean", status=400)
                fields["active"] = 1 if patch["active"] else 0
            if "sort_order" in patch:
                fields["sort_order"] = clean_sort_order(patch["sort_order"])
            if "icon" in patch:
                fields["icon"] = clean_optional_text(
                    patch["icon"], field="icon", limit=MATERIAL_TYPE_ICON_MAX_CHARS
                )
            if "color_token" in patch:
                fields["color_token"] = clean_optional_text(
                    patch["color_token"], field="color_token", limit=MATERIAL_TYPE_COLOR_MAX_CHARS
                )
            update_type_row(
                connection,
                store,
                clean_id,
                fields=fields,
                revision_id=store._new_id("mtreev"),
                now=_now(),
            )
            fresh = get_type(connection, store, clean_id)

        if fresh is None:  # pragma: no cover
            raise MaterialError("failed", "material type disappeared after update", status=500)
        return _project_custom_type(fresh)

    def delete_type(self, type_id: str, expected_revision_id: str) -> None:
        store = self._store
        clean_id = store._required_text(type_id, "type_id")
        if is_builtin_type_id(clean_id):
            raise MaterialError("invalid", "builtin material types cannot be deleted", status=400)

        with store.transaction(immediate=True) as connection:
            row = get_type(connection, store, clean_id)
            if row is None:
                raise MaterialError("not_found", f"unknown material type: {clean_id}", status=404)
            if str(row["revision_id"]) != str(expected_revision_id or ""):
                raise StoryRevisionError(
                    "revision_conflict", "revision conflict: material type changed", status=409
                )
            if count_bindings(connection, store, clean_id) > 0:
                raise MaterialError(
                    "type_in_use",
                    f"material type still has entries: {row['label']}",
                    status=409,
                )
            delete_type_row(connection, store, clean_id)

    def create_material(self, type_id: str, name: str, summary: str = "") -> dict[str, Any]:
        """按作者类型创建条目：实体与绑定在**一个事务**里，失败不留孤实体。"""

        store = self._store
        clean_id = store._required_text(type_id, "type_id")
        clean_name = store._required_text(name, "name")
        clean_summary = str(summary or "").strip()

        if is_builtin_type_id(clean_id):
            kinds = kinds_for_type_key(clean_id)
            # 预设创建只认“能作为资料创建的预设类”：`generic` 与专用入口（事件/故事线/事实）
            # 都不是资料类型 —— 否则自定义类型目录就有了绕过它自己的后门。
            if not kinds or not _preset_creation_kind(kinds[0]):
                raise MaterialError("not_found", f"unknown material type: {clean_id}", status=404)
            base_kind = builtin_type_for_kind(kinds[0])["base_kind"]
            with store.transaction(immediate=True) as connection:
                entity = store.create_entity(kind=base_kind, name=clean_name, summary=clean_summary)
            return {
                **entity,
                "type_id": clean_id,
                "base_kind": base_kind,
                "model_policy": "canon",
            }

        if not is_custom_type_id(clean_id):
            raise MaterialError("not_found", f"unknown material type: {clean_id}", status=404)

        with store.transaction(immediate=True) as connection:
            row = get_type(connection, store, clean_id)
            if row is None:
                raise MaterialError("not_found", f"unknown material type: {clean_id}", status=404)
            if not int(row["active"]):
                raise MaterialError(
                    "type_inactive",
                    f"material type is inactive: {row['label']} (existing entries stay editable)",
                    status=409,
                )
            base_kind = str(row["base_kind"])
            if base_kind not in MATERIAL_BASE_KINDS:  # pragma: no cover - 建类型时已校验
                raise MaterialError("invalid", f"unsupported material base kind: {base_kind}", status=400)
            entity = store.create_entity(kind=base_kind, name=clean_name, summary=clean_summary)
            insert_binding(
                connection,
                store,
                entity_id=str(entity["id"]),
                type_id=clean_id,
                model_policy=MATERIAL_MODEL_POLICY,
                now=_now(),
            )

        return {
            **entity,
            "type_id": clean_id,
            "base_kind": base_kind,
            "model_policy": MATERIAL_MODEL_POLICY,
        }

    # ------------------------------------------------------------------ 给后续任务用

    def snapshot_rows(self) -> dict[str, list[dict[str, Any]]]:
        with self._store._connect() as connection:
            return {
                "material_types": all_rows(connection, self._store, "story_material_types"),
                "material_bindings": list_bindings(connection, self._store),
            }
