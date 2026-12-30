"""扩展字段的定义、条目绑定与值（AM11）。

三条纪律：

* **值写一次，实体 revision 只推进一次**（不是一个字段一次），而且写入前先校验整份字节预算。
* **缺键保留、`null`/空文本清除值但保留绑定**；共享字段的首次非空写入可以在同一事务里补绑定，
  缺键绝不偷偷绑定。
* **字段是定义，不是值**：重命名不改 `field_id`、不动已填的值；改 `value_type` 只允许没有值的字段。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable, Mapping

from .story_material_library_repository import entries_for_type
from .story_material_option_service import choice_value_allowed, create_option, patch_option
from .story_material_field_repository import (
    binding_exists,
    bound_field_ids,
    count_bindings_for_field,
    count_fields,
    count_values_for_field,
    delete_field as delete_field_row,
    delete_value,
    get_field,
    insert_binding,
    insert_field,
    list_fields as list_field_rows,
    list_options,
    options_for_owner,
    remove_binding,
    update_field as update_field_row,
    upsert_value,
    values_for_entity,
)
from .story_material_type_rules import kinds_for_type_key
from .story_material_field_rules import (
    clean_reference_target_id,
    FIELD_PATCH_KEYS,
    MATERIAL_FIELD_BINDING_MAX_PER_ENTITY,
    MATERIAL_FIELD_MAX_PER_PROJECT,
    MaterialError,
    clean_bound_field_ids,
    clean_field_config,
    clean_field_label,
    clean_value_type,
    ensure_within_write_budget,
    normalize_value,
)
from .story_material_type_rules import (
    MaterialError as _MaterialError,  # noqa: F401 - 同一个错误类型，显式转出便于调用方 import
    builtin_type_for_kind,
    is_builtin_type_id,
    is_custom_type_id,
    list_builtin_types,
)
from .story_state_base import StoryRevisionError, _now

_VALUE_FIELDS = ("value_json", "target_entity_id", "reference_status")


def _allowed_target_keys(row: Mapping[str, Any]) -> list[str]:
    """字段 config 里的 `allowed_target_type_keys`（没有就是“不限类型”）。"""

    try:
        config = json.loads(str(row["config_json"] or "{}"))
    except ValueError:  # pragma: no cover - 写进去的都是合法 JSON
        return []
    keys = config.get("allowed_target_type_keys") if isinstance(config, dict) else None
    return [str(item) for item in keys] if isinstance(keys, list) else []


def _project_field(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "type_key": str(row["type_key"]),
        "owner_entity_id": row["owner_entity_id"],
        "label": str(row["label"]),
        "value_type": str(row["value_type"]),
        "config": json.loads(str(row["config_json"] or "{}")),
        "active": bool(row["active"]),
        "sort_order": int(row["sort_order"]),
        "revision_id": str(row["revision_id"]),
        "is_private": row["owner_entity_id"] is not None,
    }


PROMOTION_SAMPLE_LIMIT = 5


def promotion_preview_hash(field_id: str, field_revision_id: str, owner_entity_id: str) -> str:
    """提升预览与执行配对用的指纹：字段、它那一版、以及发起提升的那一条。"""

    return hashlib.sha256(
        json.dumps(
            {
                "field_id": field_id,
                "field_revision_id": field_revision_id,
                "owner_entity_id": owner_entity_id,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _type_scope_filter(type_key: str) -> tuple[list[str] | None, str | None]:
    """字段的 `type_key` → 条目筛选条件（自定义类型走绑定，预设走 kind）。"""

    clean = str(type_key or "").strip()
    if is_custom_type_id(clean):
        return None, clean
    return kinds_for_type_key(clean), None


class MaterialFieldService:
    """定义与值的读写；`store` 是项目限定的 StoryStateStore。"""

    def __init__(self, store: Any, notes_root: str | Path | None = None) -> None:
        self._store = store
        self._notes_root = Path(notes_root) if notes_root is not None else None

    # ------------------------------------------------------------------ 定义

    def list_fields(
        self,
        type_key: str | None = None,
        *,
        owner_entity_id: str | None = None,
        include_inactive: bool = False,
    ) -> list[dict[str, Any]]:
        with self._store._connect() as connection:
            rows = list_field_rows(
                connection,
                self._store,
                type_key=type_key,
                owner_entity_id=owner_entity_id,
                include_inactive=include_inactive,
            )
        return [_project_field(row) for row in rows]

    def list_options(self, field_id: str) -> list[dict[str, Any]]:
        """Read a field's options even when the shared field is not bound yet."""

        clean_id = self._store._required_text(field_id, "field_id")
        with self._store._connect() as connection:
            row = get_field(connection, self._store, clean_id)
            if row is None:
                raise MaterialError("not_found", f"unknown material field: {clean_id}", status=404)
            return [
                {
                    "id": str(option["id"]),
                    "label": str(option["label"]),
                    "active": bool(option["active"]),
                }
                for option in list_options(connection, self._store, clean_id)
            ]

    def create_field(
        self,
        type_key: str,
        label: str,
        value_type: str,
        owner_entity_id: str | None = None,
        config: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        store = self._store
        clean_key = self._require_type_key(type_key)
        clean_label = clean_field_label(label)
        clean_type = clean_value_type(value_type)
        clean_config = clean_field_config(config, value_type=clean_type)
        owner = str(owner_entity_id or "").strip() or None
        if owner is not None:
            entity = store.get_entity(owner)
            if entity is None:
                raise MaterialError("not_found", f"material entity not found: {owner}", status=404)
            # 私有字段必须属于这条资料自己的类型：否则它就成了绕过类型目录的第二条路。
            if not self._entity_matches_type_key(entity, clean_key):
                raise MaterialError(
                    "invalid", "private field must belong to the entry's own material type", status=400
                )

        with store.transaction(immediate=True) as connection:
            if count_fields(connection, store) >= MATERIAL_FIELD_MAX_PER_PROJECT:
                raise MaterialError(
                    "invalid",
                    f"a project can hold at most {MATERIAL_FIELD_MAX_PER_PROJECT} material fields",
                    status=400,
                )
            field_id = store._new_id("mfield")
            insert_field(
                connection,
                store,
                field_id=field_id,
                type_key=clean_key,
                owner_entity_id=owner,
                label=clean_label,
                value_type=clean_type,
                config=clean_config,
                revision_id=store._new_id("mfrev"),
                sort_order=self._next_sort_order(connection, clean_key),
                now=_now(),
            )
            if owner is not None:
                # 私有字段创建与绑定必须原子：否则会出现一条谁也用不上的定义。
                insert_binding(connection, store, owner, field_id, now=_now())
            row = get_field(connection, store, field_id)

        if row is None:  # pragma: no cover
            raise MaterialError("failed", "material field was not written", status=500)
        return _project_field(row)

    def patch_field(
        self, field_id: str, patch: Mapping[str, Any], expected_revision_id: str
    ) -> dict[str, Any]:
        store = self._store
        clean_id = store._required_text(field_id, "field_id")
        if not isinstance(patch, Mapping):
            raise MaterialError("invalid", "field patch must be an object", status=400)
        if "type_key" in patch or "owner_entity_id" in patch:
            raise MaterialError(
                "invalid", "a field's type/ownership changes go through promote, not patch", status=400
            )
        unknown = sorted(set(patch) - set(FIELD_PATCH_KEYS))
        if unknown:
            raise MaterialError("invalid", f"unsupported field: {unknown[0]}", status=400)

        with store.transaction(immediate=True) as connection:
            row = get_field(connection, store, clean_id)
            if row is None:
                raise MaterialError("not_found", f"unknown material field: {clean_id}", status=404)
            if str(row["revision_id"]) != str(expected_revision_id or ""):
                raise StoryRevisionError(
                    "revision_conflict", "revision conflict: material field changed", status=409
                )
            fields: dict[str, Any] = {}
            if "label" in patch:
                fields["label"] = clean_field_label(patch["label"])
            if "config" in patch:
                fields["config_json"] = json.dumps(
                    clean_field_config(patch["config"], value_type=str(row["value_type"])),
                    ensure_ascii=False,
                )
            if "active" in patch:
                if not isinstance(patch["active"], bool):
                    raise MaterialError("invalid", "active must be a boolean", status=400)
                fields["active"] = 1 if patch["active"] else 0
            if "sort_order" in patch:
                if isinstance(patch["sort_order"], bool) or not isinstance(patch["sort_order"], int):
                    raise MaterialError("invalid", "sort_order must be an integer", status=400)
                fields["sort_order"] = int(patch["sort_order"])
            if "value_type" in patch:
                next_type = clean_value_type(patch["value_type"])
                if next_type != str(row["value_type"]) and count_values_for_field(
                    connection, store, clean_id
                ) > 0:
                    raise MaterialError(
                        "field_type_in_use",
                        "a field with values cannot change its value type (no implicit conversion)",
                        status=409,
                    )
                fields["value_type"] = next_type
                fields["config_json"] = json.dumps(
                    clean_field_config(
                        patch.get("config", json.loads(str(row["config_json"] or "{}"))),
                        value_type=next_type,
                    ),
                    ensure_ascii=False,
                )
            update_field_row(
                connection,
                store,
                clean_id,
                fields=fields,
                revision_id=store._new_id("mfrev"),
                now=_now(),
            )
            fresh = get_field(connection, store, clean_id)

        if fresh is None:  # pragma: no cover
            raise MaterialError("failed", "material field disappeared after update", status=500)
        return _project_field(fresh)

    def delete_field(self, field_id: str, expected_revision_id: str) -> None:
        store = self._store
        clean_id = store._required_text(field_id, "field_id")
        with store.transaction(immediate=True) as connection:
            row = get_field(connection, store, clean_id)
            if row is None:
                raise MaterialError("not_found", f"unknown material field: {clean_id}", status=404)
            if str(row["revision_id"]) != str(expected_revision_id or ""):
                raise StoryRevisionError(
                    "revision_conflict", "revision conflict: material field changed", status=409
                )
            if count_values_for_field(connection, store, clean_id) > 0:
                raise MaterialError(
                    "field_in_use",
                    "a field with values cannot be deleted; deactivate it instead",
                    status=409,
                )
            delete_field_row(connection, store, clean_id)

    def preview_promotion(self, field_id: str) -> dict[str, Any]:
        """私有字段 → 本类型共享：**影响预览**（只读）。

        提升保 `field_id`、保本条目已填的值，**不把任何值复制到别的条目**；这份预览就是
        让作者在动手前看见“同类型另外几条会多出这个空字段”。
        """

        store = self._store
        clean_id = store._required_text(field_id, "field_id")
        with store._connect() as connection:
            row = get_field(connection, store, clean_id)
            if row is None:
                raise MaterialError("not_found", f"unknown material field: {clean_id}", status=404)
            type_key = str(row["type_key"])
            shape = {
                "field_id": clean_id,
                "label": str(row["label"]),
                "type_key": type_key,
                "keeps_values": True,
                "copies_values": False,
                "field_revision_id": str(row["revision_id"]),
            }
            owner = str(row["owner_entity_id"]) if row["owner_entity_id"] else None
            if owner is None:
                return {
                    **shape,
                    "status": "already_shared",
                    "owner_entity_id": None,
                    "affected_entry_count": 0,
                    "sample_entry_names": [],
                    "preview_hash": "",
                }
        kinds, bound_type_id = _type_scope_filter(type_key)
        with store._connect() as connection:
            impact = entries_for_type(
                connection,
                store,
                kinds=kinds,
                type_id=bound_type_id,
                exclude_entity_id=owner,
                sample_limit=PROMOTION_SAMPLE_LIMIT,
            )
        return {
            **shape,
            "status": "private",
            "owner_entity_id": owner,
            "affected_entry_count": impact["count"],
            "sample_entry_names": impact["sample"],
            # 预览与执行配对：字段、字段那一版、发起提升的那一条。
            "preview_hash": promotion_preview_hash(
                clean_id, str(row["revision_id"]), owner
            ),
        }

    def promote_field(
        self, field_id: str, expected_revision_id: str, *, preview_hash: str = ""
    ) -> dict[str, Any]:
        """私有字段 → 本条资料类型的共享字段：**保 field_id**，不复制任何原值到别的条目。"""

        store = self._store
        clean_id = store._required_text(field_id, "field_id")
        with store.transaction(immediate=True) as connection:
            row = get_field(connection, store, clean_id)
            if row is None:
                raise MaterialError("not_found", f"unknown material field: {clean_id}", status=404)
            if str(row["revision_id"]) != str(expected_revision_id or ""):
                raise StoryRevisionError(
                    "revision_conflict", "revision conflict: material field changed", status=409
                )
            if row["owner_entity_id"] is None:
                return _project_field(row)  # 已经是共享字段：幂等
            expected_hash = str(preview_hash or "").strip()
            if expected_hash:
                # 作者带的是“哪一版预览”：对不上就拒绝重来，不按当前状态猜。
                current_hash = promotion_preview_hash(
                    clean_id, str(row["revision_id"]), str(row["owner_entity_id"])
                )
                if current_hash != expected_hash:
                    raise MaterialError(
                        "preview_stale",
                        "this promotion preview no longer matches the field; preview again",
                        status=409,
                    )
            update_field_row(
                connection,
                store,
                clean_id,
                fields={"owner_entity_id": None},
                revision_id=store._new_id("mfrev"),
                now=_now(),
            )
            fresh = get_field(connection, store, clean_id)
        if fresh is None:  # pragma: no cover
            raise MaterialError("failed", "material field disappeared after promotion", status=500)
        return _project_field(fresh)

    # ------------------------------------------------------------------ 绑定与值

    def read_values(self, entity_id: str) -> dict[str, Any]:
        store = self._store
        clean_id = store._required_text(entity_id, "entity_id")
        entity = store.get_entity(clean_id)
        if entity is None:
            raise MaterialError("not_found", f"material entity not found: {clean_id}", status=404)
        with store._connect() as connection:
            field_ids = bound_field_ids(connection, store, clean_id)
            definitions = [
                _project_field(get_field(connection, store, field_id))
                for field_id in field_ids
                if get_field(connection, store, field_id) is not None
            ]
            rows = values_for_entity(connection, store, clean_id)
            options = {
                field_id: [
                    {"id": str(option["id"]), "label": str(option["label"]), "active": bool(option["active"])}
                    for option in list_options(connection, store, field_id)
                ]
                for field_id in field_ids
            }
        values: dict[str, Any] = {}
        references: dict[str, Any] = {}
        with store._connect() as connection:
            for row in rows:
                parsed = json.loads(str(row["value_json"])) if row["value_json"] else None
                field_id = str(row["field_id"])
                values[field_id] = parsed
                if row["target_entity_id"] is None:
                    continue
                target_id = str(row["target_entity_id"])
                # 挂起状态是**派生**的：目标还在就是有效，不在了就是“暂不可用”。
                available = connection.execute(
                    "SELECT 1 FROM entities WHERE id = ? AND project_id = ?",
                    (target_id, store.project_id),
                ).fetchone() is not None
                references[field_id] = {
                    "target_entity_id": target_id,
                    "status": "active" if available else "suspended",
                }
        return {
            "entity_id": clean_id,
            "revision_id": str(entity["revision_id"]),
            # 作者类型跟着快照走：详情面板不必依赖“列表投影那一页里有没有这一条”才能取对字段目录。
            "type_key": str(self._type_row_for(entity)["id"]),
            "definitions": definitions,
            "values": values,
            "options": options,
            "references": references,
            "binding_limit": MATERIAL_FIELD_BINDING_MAX_PER_ENTITY,
        }

    def attach_fields(
        self, entity_id: str, field_ids: Iterable[str], expected_revision_id: str
    ) -> dict[str, Any]:
        store = self._store
        clean_id = store._required_text(entity_id, "entity_id")
        requested = clean_bound_field_ids(field_ids)
        entity = store.get_entity(clean_id)
        if entity is None:
            raise MaterialError("not_found", f"material entity not found: {clean_id}", status=404)
        if str(entity["revision_id"]) != str(expected_revision_id or ""):
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: material entry changed", status=409
            )

        with store.transaction(immediate=True) as connection:
            existing = set(bound_field_ids(connection, store, clean_id))
            for field_id in requested:
                row = get_field(connection, store, field_id)
                if row is None:
                    raise MaterialError("not_found", f"unknown material field: {field_id}", status=404)
                if not int(row["active"]):
                    raise MaterialError(
                        "field_inactive", f"material field is inactive: {row['label']}", status=409
                    )
                if row["owner_entity_id"] is not None and str(row["owner_entity_id"]) != clean_id:
                    raise MaterialError(
                        "invalid", "a private field only binds to its own entry", status=400
                    )
                if not self._entity_matches_type_key(entity, str(row["type_key"])):
                    raise MaterialError(
                        "invalid",
                        f"material field does not apply to this entry: {row['label']}",
                        status=400,
                    )
            merged = sorted(existing | set(requested))
            if len(merged) > MATERIAL_FIELD_BINDING_MAX_PER_ENTITY:
                raise MaterialError(
                    "invalid",
                    f"an entry can bind at most {MATERIAL_FIELD_BINDING_MAX_PER_ENTITY} fields",
                    status=400,
                )
            for field_id in requested:
                insert_binding(connection, store, clean_id, field_id, now=_now())

        return self.read_values(clean_id)

    def write_values(
        self, entity_id: str, values: Mapping[str, Any], expected_revision_id: str
    ) -> dict[str, Any]:
        store = self._store
        clean_id = store._required_text(entity_id, "entity_id")
        if not isinstance(values, Mapping):
            raise MaterialError("invalid", "values must be an object", status=400)
        # 先校验整份总量：半写进去比整份拒绝糟得多。
        ensure_within_write_budget({"project_id": store.project_id, "entity_id": clean_id, "values": dict(values)})
        entity = store.get_entity(clean_id)
        if entity is None:
            raise MaterialError("not_found", f"material entity not found: {clean_id}", status=404)
        if str(entity["revision_id"]) != str(expected_revision_id or ""):
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: material entry changed", status=409
            )

        if self._notes_root is not None:
            return self._write_values_through_document(
                clean_id, values, expected_revision_id=entity["revision_id"]
            )

        self._apply_values(clean_id, values, expected_revision_id=entity["revision_id"])
        return self.read_values(clean_id)

    def validate_values(self, entity_id: str, values: Mapping[str, Any]) -> dict[str, Any]:
        """Validate a proposed partial value update without changing project state.

        Agent candidates use this to bind stable field-definition revisions to a
        proposal before the author reviews or adopts the values. The actual write
        still repeats every check inside ``_apply_values``.
        """

        store = self._store
        clean_id = store._required_text(entity_id, "entity_id")
        if not isinstance(values, Mapping):
            raise MaterialError("invalid", "values must be an object", status=400)
        ensure_within_write_budget({"project_id": store.project_id, "entity_id": clean_id, "values": dict(values)})
        entity = store.get_entity(clean_id)
        if entity is None:
            raise MaterialError("not_found", f"material entity not found: {clean_id}", status=404)

        normalized_values: dict[str, Any] = {}
        definitions: dict[str, dict[str, Any]] = {}
        with store._connect() as connection:
            existing = set(bound_field_ids(connection, store, clean_id))
            planned_bindings = set(existing)
            for field_id, raw in values.items():
                clean_field_id = store._required_text(field_id, "field_id")
                row = get_field(connection, store, clean_field_id)
                if row is None:
                    raise MaterialError(
                        "not_found", f"unknown material field: {clean_field_id}", status=404
                    )
                if not int(row["active"]):
                    raise MaterialError(
                        "field_inactive", f"material field is inactive: {row['label']}", status=409
                    )
                if not self._entity_matches_type_key(entity, str(row["type_key"])):
                    raise MaterialError(
                        "invalid",
                        f"material field does not apply to this entry: {row['label']}",
                        status=400,
                    )
                if row["owner_entity_id"] is not None and str(row["owner_entity_id"]) != clean_id:
                    raise MaterialError(
                        "invalid", "a private field only binds to its own entry", status=400
                    )
                normalized = self._normalize_for_field(connection, store, row, raw)
                if normalized is not None:
                    planned_bindings.add(clean_field_id)
                normalized_values[clean_field_id] = normalized
                definitions[clean_field_id] = _project_field(row)

            if len(planned_bindings) > MATERIAL_FIELD_BINDING_MAX_PER_ENTITY:
                raise MaterialError(
                    "invalid",
                    f"an entry can bind at most {MATERIAL_FIELD_BINDING_MAX_PER_ENTITY} fields",
                    status=400,
                )

        type_key = str(self._type_row_for(entity)["id"])
        return {
            "entity_id": clean_id,
            "revision_id": str(entity["revision_id"]),
            "type_key": type_key,
            "values": normalized_values,
            "definitions": definitions,
        }

    def _write_values_through_document(
        self, entity_id: str, values: Mapping[str, Any], *, expected_revision_id: str
    ) -> dict[str, Any]:
        """有 notes_root 时：文档服务是唯一的写入口，DB 步骤作为它的 `before_finalize`。

        这样“文件写了、库里没写”或反过来都不会发生：文档服务只在 DB 步骤成功后才 finalize，
        失败则补偿文件。回执把 `document_sync` 原样带出来，调用方读得到真实状态。
        """

        from .story_material_sync import sync_material_extension

        store = self._store
        entity = store.get_entity(entity_id)
        if entity is None:  # pragma: no cover - 调用方已经查过
            raise MaterialError("not_found", f"material entity not found: {entity_id}", status=404)
        field_values = self._extension_field_values(entity, values)
        type_row = self._type_row_for(entity)

        def apply_to_database(_operation: Mapping[str, Any]) -> None:
            self._apply_values(entity_id, values, expected_revision_id=expected_revision_id)

        receipt = sync_material_extension(
            store,
            self._notes_root,
            entity_id,
            type_id=str(type_row["id"]),
            type_label=str(type_row["label"]),
            field_values=field_values,
            create_if_missing=True,
            before_finalize=apply_to_database,
        )
        result = self.read_values(entity_id)
        result["document_sync"] = {
            "path": receipt["path"],
            "changed": receipt["changed"],
            "operation_id": receipt["operation_id"],
        }
        return result

    def _apply_values(
        self, entity_id: str, values: Mapping[str, Any], *, expected_revision_id: str
    ) -> None:
        """值写入的数据库那一半（直接调用时为事务本体，协调写时作为 before_finalize）。"""

        store = self._store
        with store.transaction(immediate=True) as connection:
            entity_row = store.get_entity(entity_id)
            if entity_row is None:  # pragma: no cover - 调用方已经查过
                raise MaterialError("not_found", f"material entity not found: {entity_id}", status=404)
            existing = set(bound_field_ids(connection, store, entity_id))
            planned: list[tuple[str, str | None]] = []
            for field_id, raw in values.items():
                clean_field_id = store._required_text(field_id, "field_id")
                row = get_field(connection, store, clean_field_id)
                if row is None:
                    raise MaterialError(
                        "not_found", f"unknown material field: {clean_field_id}", status=404
                    )
                if not int(row["active"]):
                    raise MaterialError(
                        "field_inactive", f"material field is inactive: {row['label']}", status=409
                    )
                if not self._entity_matches_type_key(entity_row, str(row["type_key"])):
                    raise MaterialError(
                        "invalid",
                        f"material field does not apply to this entry: {row['label']}",
                        status=400,
                    )
                if row["owner_entity_id"] is not None and str(row["owner_entity_id"]) != entity_id:
                    raise MaterialError(
                        "invalid", "a private field only binds to its own entry", status=400
                    )
                normalized = self._normalize_for_field(connection, store, row, raw)
                if normalized is not None and clean_field_id not in existing:
                    insert_binding(connection, store, entity_id, clean_field_id, now=_now())
                    existing.add(clean_field_id)
                planned.append((clean_field_id, normalized))
            if len(existing) > MATERIAL_FIELD_BINDING_MAX_PER_ENTITY:
                raise MaterialError(
                    "invalid",
                    f"an entry can bind at most {MATERIAL_FIELD_BINDING_MAX_PER_ENTITY} fields",
                    status=400,
                )
            now = _now()
            value_types = {
                field_id: str(get_field(connection, store, field_id)["value_type"])
                for field_id, _normalized in planned
                if get_field(connection, store, field_id) is not None
            }
            for field_id, normalized in planned:
                if normalized is None:
                    delete_value(connection, store, entity_id, field_id)
                    continue
                upsert_value(
                    connection,
                    store,
                    entity_id,
                    field_id,
                    value_json=json.dumps(normalized, ensure_ascii=False),
                    target_entity_id=(normalized if value_types.get(field_id) == "reference" else None),
                    now=now,
                )
            store.update_entity(
                entity_id, name=str(entity_row["name"]), expected_revision_id=str(entity_row["revision_id"])
            )

    def _type_row_for(self, entity: Mapping[str, Any]) -> dict[str, Any]:
        from .story_material_type_repository import binding_for_entity, get_type

        with self._store._connect() as connection:
            binding = binding_for_entity(connection, self._store, str(entity["id"]))
            if binding is not None:
                row = get_type(connection, self._store, str(binding["type_id"]))
                if row is not None:
                    return {"id": str(row["id"]), "label": str(row["label"])}
        projection = builtin_type_for_kind(str(entity["kind"]))
        return {"id": projection["type_id"], "label": projection["type_label"]}

    def _extension_field_values(
        self, entity: Mapping[str, Any], values: Mapping[str, Any]
    ) -> list[dict[str, Any]]:
        """文档里要写的行：属性 ID/名/类型/值，都是这一轮**将要**生效的那一份。"""

        rendered: list[dict[str, Any]] = []
        with self._store._connect() as connection:
            for field_id, raw in values.items():
                row = get_field(connection, self._store, str(field_id))
                if row is None:
                    raise MaterialError(
                        "not_found", f"unknown material field: {field_id}", status=404
                    )
                normalized = self._normalize_for_field(connection, self._store, row, raw)
                if normalized is None:
                    continue
                rendered.append({
                    "field_id": str(row["id"]),
                    "label": str(row["label"]),
                    "value_type": str(row["value_type"]),
                    "value": normalized,
                })
        return rendered

    def _normalize_for_field(
        self, connection: Any, store: Any, row: Mapping[str, Any], raw: Any
    ) -> Any:
        """按字段类型归一：文本/数字走纯规则，单选走选项表；关联值属 AM17 后半。"""

        value_type = str(row["value_type"])
        if value_type == "choice":
            if raw is None:
                return None
            return choice_value_allowed(connection, store, str(row["id"]), raw)
        if value_type == "reference":
            if raw is None:
                return None
            return self._reference_target(connection, store, row, raw)
        normalized = normalize_value(value_type, raw)
        if value_type == "text" and normalized is not None:
            try:
                config = json.loads(str(row["config_json"] or "{}"))
            except ValueError:
                config = {}
            limit = config.get("max_length") if isinstance(config, dict) else None
            if isinstance(limit, int) and len(normalized) > limit:
                raise MaterialError(
                    "invalid", f"text value must be at most {limit} characters", status=400
                )
        return normalized

    def _reference_target(
        self, connection: Any, store: Any, row: Mapping[str, Any], raw: Any
    ) -> str:
        """关联值：目标必须在本项目、还在，且类型在 `allowed_target_type_keys` 里。"""

        target_id = clean_reference_target_id(raw)
        target = connection.execute(
            "SELECT id, kind FROM entities WHERE id = ? AND project_id = ?",
            (target_id, store.project_id),
        ).fetchone()
        if target is None:
            raise MaterialError(
                "reference_inactive",
                f"reference target is not available in this project: {target_id}",
                status=409,
            )
        allowed = _allowed_target_keys(row)
        if allowed:
            target_type = self._author_type_id(connection, store, target_id, str(target["kind"]))
            if target_type not in allowed:
                raise MaterialError(
                    "invalid",
                    f"reference target type is not allowed for this field: {target_type}",
                    status=400,
                )
        return target_id

    def _author_type_id(self, connection: Any, store: Any, entity_id: str, kind: str) -> str:
        from .story_material_type_repository import binding_for_entity

        binding = binding_for_entity(connection, store, entity_id)
        if binding is not None:
            return str(binding["type_id"])
        return builtin_type_for_kind(kind)["type_id"]

    def create_option(self, field_id: str, label: str, expected_revision_id: str) -> dict[str, Any]:
        """给 choice 字段加一个选项（CAS 走字段定义的 revision）。"""

        store = self._store
        clean_id = store._required_text(field_id, "field_id")
        with store.transaction(immediate=True) as connection:
            return create_option(self, connection, store, clean_id, label, expected_revision_id)

    def patch_option(
        self, field_id: str, option_id: str, patch: Mapping[str, Any], expected_revision_id: str
    ) -> dict[str, Any]:
        """改选项显示名/停用/排序：保 `option_id`，值指向的还是同一个 ID。"""

        store = self._store
        clean_field = store._required_text(field_id, "field_id")
        clean_option = store._required_text(option_id, "option_id")
        with store.transaction(immediate=True) as connection:
            return patch_option(
                self, connection, store, clean_field, clean_option, dict(patch), expected_revision_id
            )

    def snapshot_rows(self, entity_id: str) -> dict[str, list[dict[str, Any]]]:
        with self._store._connect() as connection:
            return {
                "material_field_bindings": [
                    row for row in bound_field_ids(connection, self._store, entity_id)
                ],
                "material_options": options_for_owner(connection, self._store, entity_id),
            }

    # ------------------------------------------------------------------

    def _require_type_key(self, type_key: str) -> str:
        store = self._store
        clean = store._required_text(type_key, "type_key")
        if is_builtin_type_id(clean):
            known = {row["id"] for row in list_builtin_types()}
            if clean not in known:
                raise MaterialError("not_found", f"unknown material type: {clean}", status=404)
            return clean
        if is_custom_type_id(clean):
            from .story_material_type_repository import get_type

            with store._connect() as connection:
                if get_type(connection, store, clean) is None:
                    raise MaterialError("not_found", f"unknown material type: {clean}", status=404)
            return clean
        raise MaterialError("not_found", f"unknown material type: {clean}", status=404)

    def _next_sort_order(self, connection: Any, type_key: str) -> int:
        row = connection.execute(
            "SELECT COALESCE(MAX(sort_order), 0) FROM story_material_fields"
            " WHERE project_id = ? AND type_key = ?",
            (self._store.project_id, type_key),
        ).fetchone()
        return int(row[0]) + 1 if row is not None else 1

    def _entity_matches_type_key(self, entity: Mapping[str, Any], type_key: str) -> bool:
        """这条资料的作者类型是不是这个字段挂的那个类型。"""

        from .story_material_type_repository import binding_for_entity

        with self._store._connect() as connection:
            binding = binding_for_entity(connection, self._store, str(entity["id"]))
        if binding is not None:
            return str(binding["type_id"]) == type_key
        return builtin_type_for_kind(str(entity["kind"]))["type_id"] == type_key
