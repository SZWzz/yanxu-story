"""作者模板（AM18）：只引用字段定义，不复制任何值。

模板是“填写起点”而不是第二份数据：它只决定**给这条资料补上哪些字段绑定**，
从不生成空值、从不覆盖已填的值、也不自动造关系。

`preview` 与 `apply` 用同一个 `preview_hash`（含实体 revision、模板 revision 与**确切的**选择集合）
配对：作者看到的预览与实际执行必须是同一件事，版本一动就拒绝重来。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .story_material_field_repository import (
    bound_field_ids,
    get_field,
    insert_binding,
)
from .story_material_type_rules import MaterialError, is_builtin_type_id, is_custom_type_id, list_builtin_types
from .story_material_type_service import MaterialTypeService
from .story_state_base import StoryRevisionError, _now

MATERIAL_TEMPLATE_MAX_PER_PROJECT = 20
MATERIAL_TEMPLATE_LABEL_MAX_CHARS = 80
MATERIAL_TEMPLATE_FIELD_MAX = 32

_TEMPLATE_PATCH_KEYS = ("label", "type_key", "field_ids", "active")


def _template_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "label": str(row["label"]),
        "type_key": str(row["type_key"]),
        "field_ids": [str(item) for item in json.loads(str(row["field_ids_json"] or "[]"))],
        "active": bool(row["active"]),
        "revision_id": str(row["revision_id"]),
    }


def preview_hash_for(
    entity_id: str,
    entity_revision: str,
    template_id: str,
    template_revision: str,
    selected_field_ids: Sequence[str],
    field_revisions: Mapping[str, str],
) -> str:
    payload = json.dumps(
        {
            "entity_id": entity_id,
            "entity_revision": entity_revision,
            "template_id": template_id,
            "template_revision": template_revision,
            "field_ids": sorted(str(item) for item in selected_field_ids),
            "field_revisions": dict(field_revisions),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


class MaterialTemplateService:
    """模板的定义、预览与应用；`store` 是项目限定的 StoryStateStore。"""

    def __init__(self, store: Any, notes_root: str | Path | None = None) -> None:
        self._store = store
        self._notes_root = Path(notes_root) if notes_root is not None else None

    # ------------------------------------------------------------------ 定义

    def list_templates(
        self, type_key: str | None = None, *, include_inactive: bool = False
    ) -> list[dict[str, Any]]:
        store = self._store
        sql = "SELECT * FROM story_material_templates WHERE project_id = ?"
        params: list[Any] = [store.project_id]
        if type_key:
            sql += " AND type_key = ?"
            params.append(str(type_key))
        if not include_inactive:
            sql += " AND active = 1"
        sql += " ORDER BY label ASC, id ASC"
        with store._connect() as connection:
            return [_template_row(row) for row in connection.execute(sql, params).fetchall()]

    def create_template(self, type_key: str, label: str, field_ids: Iterable[str]) -> dict[str, Any]:
        store = self._store
        clean_key = self._require_type_key(type_key)
        clean_label = self._clean_label(label)
        clean_fields = self._clean_field_ids(field_ids)

        with store.transaction(immediate=True) as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM story_material_templates WHERE project_id = ?",
                (store.project_id,),
            ).fetchone()[0]
            if int(count) >= MATERIAL_TEMPLATE_MAX_PER_PROJECT:
                raise MaterialError(
                    "invalid",
                    f"a project can hold at most {MATERIAL_TEMPLATE_MAX_PER_PROJECT} templates",
                    status=400,
                )
            self._ensure_fields_applicable(connection, store, clean_key, clean_fields)
            template_id = store._new_id("mtpl")
            now = _now()
            connection.execute(
                """
                INSERT INTO story_material_templates
                (project_id, id, label, type_key, field_ids_json, active, revision_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    store.project_id, template_id, clean_label, clean_key,
                    json.dumps(clean_fields, ensure_ascii=False), store._new_id("mtplrev"), now, now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM story_material_templates WHERE project_id = ? AND id = ?",
                (store.project_id, template_id),
            ).fetchone()
        return _template_row(row)

    def patch_template(
        self, template_id: str, patch: Mapping[str, Any], expected_revision_id: str
    ) -> dict[str, Any]:
        store = self._store
        clean_id = store._required_text(template_id, "template_id")
        if not isinstance(patch, Mapping):
            raise MaterialError("invalid", "template patch must be an object", status=400)
        unknown = sorted(set(patch) - set(_TEMPLATE_PATCH_KEYS))
        if unknown:
            raise MaterialError("invalid", f"unsupported field: {unknown[0]}", status=400)

        with store.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT * FROM story_material_templates WHERE project_id = ? AND id = ?",
                (store.project_id, clean_id),
            ).fetchone()
            if row is None:
                raise MaterialError("not_found", f"unknown material template: {clean_id}", status=404)
            if str(row["revision_id"]) != str(expected_revision_id or ""):
                raise StoryRevisionError(
                    "revision_conflict", "revision conflict: material template changed", status=409
                )
            fields: dict[str, Any] = {}
            if "label" in patch:
                fields["label"] = self._clean_label(patch["label"])
            clean_key = str(row["type_key"])
            if "type_key" in patch:
                clean_key = self._require_type_key(patch["type_key"])
                fields["type_key"] = clean_key
            if "field_ids" in patch or "type_key" in patch:
                clean_fields = self._clean_field_ids(patch.get("field_ids", json.loads(row["field_ids_json"])))
                self._ensure_fields_applicable(connection, store, clean_key, clean_fields)
                fields["field_ids_json"] = json.dumps(clean_fields, ensure_ascii=False)
            if "active" in patch:
                if not isinstance(patch["active"], bool):
                    raise MaterialError("invalid", "active must be a boolean", status=400)
                fields["active"] = 1 if patch["active"] else 0
            assignments = [f"{key} = ?" for key in fields]
            params: list[Any] = list(fields.values())
            assignments.extend(["revision_id = ?", "updated_at = ?"])
            params.extend([store._new_id("mtplrev"), _now(), store.project_id, clean_id])
            connection.execute(
                f"UPDATE story_material_templates SET {', '.join(assignments)}"  # noqa: S608 - 白名单列名
                " WHERE project_id = ? AND id = ?",
                params,
            )
            fresh = connection.execute(
                "SELECT * FROM story_material_templates WHERE project_id = ? AND id = ?",
                (store.project_id, clean_id),
            ).fetchone()
        return _template_row(fresh)

    # ------------------------------------------------------------------ 预览与应用

    def preview(
        self,
        entity_id: str,
        template_id: str,
        entity_revision: str,
        template_revision: str,
        selected_field_ids: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        store = self._store
        entity = store.get_entity(store._required_text(entity_id, "entity_id"))
        if entity is None:
            raise MaterialError("not_found", f"material entity not found: {entity_id}", status=404)
        template = self._require_template(template_id)
        if str(template["revision_id"]) != str(template_revision or ""):
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: material template changed", status=409
            )
        if str(entity["revision_id"]) != str(entity_revision or ""):
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: material entry changed", status=409
            )
        entry_type = MaterialTypeService(store, self._notes_root).type_for_entity(str(entity["id"]))
        if entry_type["id"] != template["type_key"]:
            raise MaterialError("invalid", "template does not match this material type", status=400)
        selected = self._selected(template, selected_field_ids)
        with store._connect() as connection:
            revisions = self._ensure_fields_applicable(connection, store, str(template["type_key"]), selected)
            bound = set(bound_field_ids(connection, store, str(entity["id"])))
        add_fields = [field_id for field_id in selected if field_id not in bound]
        existing_fields = [field_id for field_id in selected if field_id in bound]
        return {
            "preview_hash": preview_hash_for(
                str(entity["id"]), str(entity["revision_id"]), str(template["id"]),
                str(template["revision_id"]), selected, revisions,
            ),
            "entity_id": str(entity["id"]),
            "entity_revision": str(entity["revision_id"]),
            "template_id": str(template["id"]),
            "template_revision": str(template["revision_id"]),
            "type_key": str(template["type_key"]),
            "selected_field_ids": selected,
            "add_fields": add_fields,
            "existing_fields": existing_fields,
            "values_written": 0,
        }

    def apply(
        self,
        entity_id: str,
        template_id: str,
        entity_revision: str,
        template_revision: str,
        preview_hash: str,
        selected_field_ids: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        store = self._store
        with store.transaction(immediate=True) as connection:
            fresh = self.preview(
                entity_id, template_id, entity_revision, template_revision, selected_field_ids
            )
            if str(preview_hash or "") != fresh["preview_hash"]:
                raise StoryRevisionError(
                    "preview_stale",
                    "template preview does not match the current entry/template/revision",
                    status=409,
                )
            for field_id in fresh["add_fields"]:
                # 模板只补绑定：不生成空值，也不动已经填过的值。
                insert_binding(connection, store, fresh["entity_id"], field_id, now=_now())
            if fresh["add_fields"]:
                entity = store.get_entity(fresh["entity_id"])
                store.update_entity(
                    fresh["entity_id"],
                    name=str(entity["name"]),
                    expected_revision_id=fresh["entity_revision"],
                )
            latest = store.get_entity(fresh["entity_id"])
        return {
            "entity_id": fresh["entity_id"],
            "template_id": fresh["template_id"],
            "added_field_ids": fresh["add_fields"],
            "existing_field_ids": fresh["existing_fields"],
            "revision_id": str(latest["revision_id"]),
            "values_written": 0,
        }

    # ------------------------------------------------------------------

    def _require_template(self, template_id: str) -> dict[str, Any]:
        store = self._store
        clean_id = store._required_text(template_id, "template_id")
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_material_templates WHERE project_id = ? AND id = ?",
                (store.project_id, clean_id),
            ).fetchone()
        if row is None:
            raise MaterialError("not_found", f"unknown material template: {clean_id}", status=404)
        template = _template_row(row)
        if not template["active"]:
            raise MaterialError(
                "template_inactive", f"material template is inactive: {template['label']}", status=409
            )
        return template

    def _require_type_key(self, type_key: str) -> str:
        store = self._store
        clean = store._required_text(type_key, "type_key")
        if is_builtin_type_id(clean):
            if clean not in {row["id"] for row in list_builtin_types()}:
                raise MaterialError("not_found", f"unknown material type: {clean}", status=404)
            return clean
        if is_custom_type_id(clean):
            with store._connect() as connection:
                row = connection.execute(
                    "SELECT 1 FROM story_material_types WHERE project_id = ? AND id = ?",
                    (store.project_id, clean),
                ).fetchone()
            if row is None:
                raise MaterialError("not_found", f"unknown material type: {clean}", status=404)
            return clean
        raise MaterialError("not_found", f"unknown material type: {clean}", status=404)

    def _clean_label(self, label: Any) -> str:
        clean = str(label or "").strip()
        if not clean:
            raise MaterialError("invalid", "template label must not be empty", status=400)
        if len(clean) > MATERIAL_TEMPLATE_LABEL_MAX_CHARS:
            raise MaterialError(
                "invalid",
                f"template label must be at most {MATERIAL_TEMPLATE_LABEL_MAX_CHARS} characters",
                status=400,
            )
        return clean

    def _clean_field_ids(self, field_ids: Iterable[str]) -> list[str]:
        if isinstance(field_ids, (str, bytes)) or not isinstance(field_ids, Sequence):
            raise MaterialError("invalid", "field_ids must be a list", status=400)
        cleaned: list[str] = []
        for item in field_ids:
            field_id = str(item or "").strip()
            if not field_id:
                raise MaterialError("invalid", "field_ids must not contain empties", status=400)
            if field_id in cleaned:
                continue
            cleaned.append(field_id)
        if len(cleaned) > MATERIAL_TEMPLATE_FIELD_MAX:
            raise MaterialError(
                "invalid",
                f"a template can hold at most {MATERIAL_TEMPLATE_FIELD_MAX} fields",
                status=400,
            )
        return cleaned

    def _ensure_fields_applicable(
        self, connection: Any, store: Any, type_key: str, field_ids: Sequence[str]
    ) -> dict[str, str]:
        revisions: dict[str, str] = {}
        for field_id in field_ids:
            row = get_field(connection, store, field_id)
            if row is None:
                raise MaterialError("not_found", f"unknown material field: {field_id}", status=404)
            if row["owner_entity_id"] is not None:
                raise MaterialError("invalid", "a private field cannot be used in a shared template", status=400)
            if not row["active"]:
                raise MaterialError("field_inactive", "template includes an inactive material field", status=409)
            revisions[field_id] = str(row["revision_id"])
            if str(row["type_key"]) != type_key:
                raise MaterialError(
                    "invalid",
                    f"template field does not belong to this type: {row['label']}",
                    status=400,
                )

        return revisions

    def _selected(
        self, template: Mapping[str, Any], selected_field_ids: Sequence[str] | None
    ) -> list[str]:
        if selected_field_ids is None:
            return [str(item) for item in template["field_ids"]]
        if isinstance(selected_field_ids, (str, bytes)) or not isinstance(selected_field_ids, Sequence):
            raise MaterialError("invalid", "selected_field_ids must be a list", status=400)
        template_fields = {str(item) for item in template["field_ids"]}
        selected: list[str] = []
        for item in selected_field_ids:
            field_id = str(item or "").strip()
            if field_id not in template_fields:
                raise MaterialError(
                    "invalid", f"field is not part of this template: {field_id}", status=400
                )
            if field_id not in selected:
                selected.append(field_id)
        return selected


__all__ = [
    "MATERIAL_TEMPLATE_FIELD_MAX",
    "MATERIAL_TEMPLATE_LABEL_MAX_CHARS",
    "MATERIAL_TEMPLATE_MAX_PER_PROJECT",
    "MaterialTemplateService",
    "preview_hash_for",
]
