"""资料复制（AM20）：预览 + 持久回执 + 只复制作者选中的那几样。

复制一份资料最容易出的两件事：**复制得太多**（把关系/事件/认知/披露/来源/历史/重点/附件
一起拖过来，等于凭空多出一串“作者没说过”的关联）与**重试造出第二份**。这里对两件事都设了门：

* 只复制 `selected_paths` 里明确列出、且确实存在的东西；`reference` 值要显式加
  `reference_fields` 才复制；
* 一次操作一个 `operation_id`，回执是持久的：同一 id 参数一致且已完成 → 回原结果；
  参数变了 → 拒绝；还没终态 → 让调用方先 GET 回执核对，不盲目重放。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from .story_material_field_repository import get_field, list_options
from .story_material_field_service import MaterialFieldService
from .story_material_operations import begin_operation, finish_operation, operation_hash
from .story_material_type_repository import binding_for_entity, get_type
from .story_material_type_rules import MaterialError, builtin_type_for_kind
from .story_material_type_service import MaterialTypeService
from .story_state_base import StoryRevisionError, StoryStateError, _now

#: 允许被选中的复制项。默认都不选：作者必须明确说“这一份要带什么”。
COPIABLE_PATHS: tuple[str, ...] = (
    "summary",
    "profile",
    "fields",
    "reference_fields",
)

#: kind → 它的档案表（只复制表里真实存在的列，不做字段级解释）。
_PROFILE_TABLE_BY_KIND: dict[str, str] = {
    "character": "story_entity_profiles",
    "world": "story_world_profiles",
    "organization": "story_organization_profiles",
    "faction": "story_faction_profiles",
    "place": "story_place_profiles",
    "location": "story_place_profiles",
    "object": "story_object_profiles",
    "item": "story_object_profiles",
    "term": "story_term_profiles",
    "world_rule": "story_world_rule_profiles",
}

#: 复制的默认新名后缀：作者要在预览里确认，不能悄悄生成“某某副本”。
DEFAULT_COPY_SUFFIX = "副本"


def clean_selected_paths(selected_paths: Sequence[str]) -> list[str]:
    if isinstance(selected_paths, (str, bytes)) or not isinstance(selected_paths, Sequence):
        raise StoryStateError("selected_paths must be a list")
    cleaned: list[str] = []
    for item in selected_paths:
        path = str(item or "").strip()
        if not path:
            raise StoryStateError("selected_paths must not contain empties")
        if path not in COPIABLE_PATHS:
            raise StoryStateError(
                f"unsupported copy path: {path} (expected one of {', '.join(COPIABLE_PATHS)})"
            )
        if path not in cleaned:
            cleaned.append(path)
    return cleaned


class MaterialCopyService:
    """复制的预览与执行；`store` 是项目限定的 StoryStateStore。"""

    def __init__(self, store: Any, notes_root: str | Path | None = None) -> None:
        self._store = store
        self._notes_root = Path(notes_root) if notes_root is not None else None

    def preview(
        self,
        source_id: str,
        new_name: str,
        selected_paths: Sequence[str],
        source_revision: str,
    ) -> dict[str, Any]:
        store = self._store
        source = store.get_entity(store._required_text(source_id, "source_id"))
        if source is None:
            raise StoryStateError(f"material entity not found: {source_id}")
        if str(source["revision_id"]) != str(source_revision or ""):
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: source entry changed", status=409
            )
        clean_name = store._required_text(new_name, "new_name")
        paths = clean_selected_paths(selected_paths)
        with store._connect() as connection:
            payload = self._copy_payload(connection, str(source["id"]), paths, clean_name)
            definitions = self._definition_revisions(connection, str(source["id"]), paths)
        return {
            "preview_hash": operation_hash({
                "source_id": str(source["id"]),
                "source_revision": str(source["revision_id"]),
                "source_kind": str(source["kind"]),
                "new_name": clean_name,
                "selected_paths": sorted(paths),
                "definitions": definitions,
            }),
            "source_revision": str(source["revision_id"]),
            "source_kind": str(source["kind"]),
            "selected_paths": paths,
            "copy_payload": payload,
            "definitions": definitions,
        }

    def execute(
        self,
        source_id: str,
        new_name: str,
        selected_paths: Sequence[str],
        source_revision: str,
        preview_hash: str,
        operation_id: str,
    ) -> dict[str, Any]:
        store = self._store
        # Revalidate the exact selection under the same write lock as the copy.
        with store.transaction(immediate=True) as connection:
            fresh = self.preview(source_id, new_name, selected_paths, source_revision)
            if str(preview_hash or "") != fresh["preview_hash"]:
                raise StoryRevisionError(
                    "preview_stale",
                    "copy preview does not match the current source/name/selection",
                    status=409,
                )
            payload_hash = operation_hash({
                "source_id": fresh["copy_payload"]["source_id"],
                "source_revision": fresh["source_revision"],
                "new_name": fresh["copy_payload"]["new_name"],
                "selected_paths": sorted(fresh["selected_paths"]),
            })
            claim = begin_operation(
                store, connection, operation_id=operation_id, kind="material_copy",
                payload_hash=payload_hash,
            )
            if claim["kind"] == "replayed":
                stored = dict(claim["result"] or {})
                # 重放要把**原来的**结果照样交出来（entity_id 等），只多一个 replayed 标记。
                return {"status": "completed", "replayed": True, "operation": stored, **stored}
            if claim["kind"] == "in_flight":
                # 不自动重放：把回执交回去，让作者/调用方核对。
                return {
                    "status": claim["status"],
                    "replayed": False,
                    "operation": claim["result"],
                }

            entity_id = self._create_copy(connection, fresh)
            result = {
                "entity_id": entity_id,
                "source_id": fresh["copy_payload"]["source_id"],
                "new_name": fresh["copy_payload"]["new_name"],
                "selected_paths": fresh["selected_paths"],
            }
            receipt = finish_operation(
                store, connection, operation_id=operation_id, status="completed", result=result
            )
        return {"status": "completed", "replayed": False, "operation": receipt, **result}

    # ------------------------------------------------------------------

    def _copy_payload(
        self, connection: Any, source_id: str, paths: Sequence[str], new_name: str
    ) -> dict[str, Any]:
        store = self._store
        row = connection.execute(
            "SELECT * FROM entities WHERE project_id = ? AND id = ?",
            (store.project_id, source_id),
        ).fetchone()
        if row is None:  # pragma: no cover - 调用方已经查过
            raise StoryStateError(f"material entity not found: {source_id}")
        payload: dict[str, Any] = {
            "source_id": source_id,
            "source_kind": str(row["kind"]),
            # 新名字永远要作者确认：这里只把它算进 payload，不自动生成后缀。
            "new_name": str(new_name),
            "summary": str(row["summary"] or "") if "summary" in paths else "",
            "profile": None,
            "fields": [],
            "reference_fields": [],
        }
        binding = binding_for_entity(connection, store, source_id)
        if binding is not None:
            custom = get_type(connection, store, str(binding["type_id"]))
            if not custom or not custom["active"] or custom["base_kind"] != row["kind"]:
                raise MaterialError("type_inactive", "source material type is unavailable", status=409)
            payload["type_id"] = str(binding["type_id"])
            payload["model_policy"] = str(binding["model_policy"])
        if "profile" in paths:
            table = _PROFILE_TABLE_BY_KIND.get(str(row["kind"]))
            if table is not None:
                profile = connection.execute(
                    f"SELECT * FROM {table} WHERE project_id = ? AND entity_id = ?",  # noqa: S608
                    (store.project_id, source_id),
                ).fetchone()
                payload["profile"] = dict(profile) if profile is not None else None
        if "fields" in paths or "reference_fields" in paths:
            rows = connection.execute(
                """
                SELECT b.field_id, v.value_json, v.target_entity_id, f.value_type, f.owner_entity_id,
                       f.active, f.type_key
                FROM story_material_field_bindings b
                LEFT JOIN story_material_fields f
                  ON f.project_id = b.project_id AND f.id = b.field_id
                LEFT JOIN story_material_values v
                  ON v.project_id = b.project_id AND v.entity_id = b.entity_id AND v.field_id = b.field_id
                WHERE b.project_id = ? AND b.entity_id = ?
                ORDER BY b.field_id
                """,
                (store.project_id, source_id),
            ).fetchall()
            plain: list[dict[str, Any]] = []
            references: list[dict[str, Any]] = []
            type_id = payload.get("type_id") or builtin_type_for_kind(str(row["kind"]))["type_id"]
            for field in rows:
                is_reference = field["value_type"] == "reference" or field["target_entity_id"] is not None
                if ("reference_fields" if is_reference else "fields") not in paths:
                    continue
                if field["owner_entity_id"] not in (None, source_id) or field["type_key"] != type_id:
                    raise MaterialError("invalid", "field does not belong to this material", status=409)
                if not field["active"]:
                    raise MaterialError("field_inactive", "selected material field is inactive", status=409)
                entry = {
                    "field_id": str(field["field_id"]),
                    "value": json.loads(str(field["value_json"])) if field["value_json"] else None,
                }
                if field["target_entity_id"] is not None:
                    entry["target_entity_id"] = str(field["target_entity_id"])
                (references if is_reference else plain).append(entry)
            payload["fields"] = plain if "fields" in paths else []
            payload["reference_fields"] = references
        return payload

    def _definition_revisions(
        self, connection: Any, source_id: str, paths: Sequence[str]
    ) -> dict[str, str]:
        """定义侧的修订：档案行与（若有）字段定义 —— 它们变了，预览就不该还作数。"""

        store = self._store
        revisions: dict[str, str] = {}
        binding = binding_for_entity(connection, store, source_id)
        if binding is not None:
            revisions["type_id"] = str(binding["type_id"])
            revisions["model_policy"] = str(binding["model_policy"])
        if "profile" in paths:
            row = connection.execute(
                "SELECT kind FROM entities WHERE project_id = ? AND id = ?",
                (store.project_id, source_id),
            ).fetchone()
            table = _PROFILE_TABLE_BY_KIND.get(str(row["kind"])) if row is not None else None
            if table is not None:
                profile = connection.execute(
                    f"SELECT updated_at FROM {table} WHERE project_id = ? AND entity_id = ?",  # noqa: S608
                    (store.project_id, source_id),
                ).fetchone()
                if profile is not None:
                    revisions[table] = str(profile["updated_at"])
        if "fields" in paths or "reference_fields" in paths:
            rows = connection.execute(
                """
                SELECT f.id, f.revision_id FROM story_material_fields f
                JOIN story_material_field_bindings b
                  ON b.project_id = f.project_id AND b.field_id = f.id
                WHERE b.project_id = ? AND b.entity_id = ?
                ORDER BY f.id
                """,
                (store.project_id, source_id),
            ).fetchall()
            revisions["fields"] = ",".join(f"{row['id']}@{row['revision_id']}" for row in rows)
        return revisions

    def _copy_field(
        self, connection: Any, source_id: str, target_id: str, entry: Mapping[str, Any]
    ) -> tuple[str, Any]:
        """A private field and its option IDs belong to exactly one entry."""
        field_id = str(entry["field_id"])
        value = entry.get("value")
        definition = get_field(connection, self._store, field_id)
        if definition is None or definition["owner_entity_id"] not in (None, source_id):
            raise MaterialError("invalid", "unable to copy this private field", status=409)
        if definition["owner_entity_id"] is None:
            return field_id, value

        service = MaterialFieldService(self._store, self._notes_root)
        copied = service.create_field(
            str(definition["type_key"]), str(definition["label"]), str(definition["value_type"]),
            owner_entity_id=target_id, config=json.loads(str(definition["config_json"] or "{}")),
        )
        if definition["value_type"] == "choice":
            revision = copied["revision_id"]
            mapped: dict[str, str] = {}
            for option in list_options(connection, self._store, field_id):
                added = service.create_option(copied["id"], str(option["label"]), revision)
                revision = added["field_revision_id"]
                new_id = added["option"]["id"]
                mapped[str(option["id"])] = new_id
                if not option["active"]:
                    revision = service.patch_option(
                        copied["id"], new_id, {"active": False}, revision
                    )["field_revision_id"]
            if value is not None:
                if value not in mapped:
                    raise MaterialError("invalid", "copied choice is no longer available", status=409)
                value = mapped[value]
        return copied["id"], value

    def _create_copy(self, connection: Any, fresh: Mapping[str, Any]) -> str:
        store = self._store
        payload = fresh["copy_payload"]
        name, summary = str(payload["new_name"]), str(payload["summary"] or "")
        if payload.get("type_id"):
            # Custom types carry the author-only policy. Creating a bare entity
            # would silently promote the copy to the built-in canon type.
            created = MaterialTypeService(store, self._notes_root).create_material(payload["type_id"], name, summary)
            if created["model_policy"] != payload["model_policy"]:
                raise MaterialError("invalid", "copy would change the material visibility", status=409)
        else:
            created = store.create_entity(kind=str(payload["source_kind"]), name=name, summary=summary)
        entity_id = str(created["id"])
        profile = payload.get("profile")
        if profile:
            table = _PROFILE_TABLE_BY_KIND.get(str(payload["source_kind"]))
            if table is not None:
                columns = [
                    str(row[1]) for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
                ]
                copyable = [
                    column for column in columns
                    if column not in {"project_id", "entity_id", "updated_at"} and column in profile
                ]
                connection.execute(
                    f'INSERT INTO "{table}" (project_id, entity_id, {", ".join(copyable)}, updated_at)'
                    f" VALUES (?, ?, {', '.join('?' for _ in copyable)}, ?)",  # noqa: S608 - 列名来自 PRAGMA
                    (store.project_id, entity_id, *(profile[column] for column in copyable), _now()),
                )
        for entry in [*payload.get("fields", []), *payload.get("reference_fields", [])]:
            field_id, value = self._copy_field(connection, payload["source_id"], entity_id, entry)
            if value is None and "target_entity_id" not in entry:
                # 只复制有绑定的空字段：绑定照样带过来，值留给作者填。
                connection.execute(
                    """
                    INSERT OR IGNORE INTO story_material_field_bindings
                    (project_id, entity_id, field_id, created_at) VALUES (?, ?, ?, ?)
                    """,
                    (store.project_id, entity_id, field_id, _now()),
                )
                continue
            connection.execute(
                """
                INSERT OR IGNORE INTO story_material_field_bindings
                (project_id, entity_id, field_id, created_at) VALUES (?, ?, ?, ?)
                """,
                (store.project_id, entity_id, field_id, _now()),
            )
            connection.execute(
                """
                INSERT INTO story_material_values
                (project_id, entity_id, field_id, value_json, target_entity_id, reference_status, updated_at)
                VALUES (?, ?, ?, ?, ?, 'active', ?)
                ON CONFLICT(project_id, entity_id, field_id) DO UPDATE SET
                    value_json = excluded.value_json,
                    target_entity_id = excluded.target_entity_id,
                    updated_at = excluded.updated_at
                """,
                (
                    store.project_id, entity_id, field_id,
                    json.dumps(value, ensure_ascii=False) if value is not None else "null",
                    entry.get("target_entity_id"),
                    _now(),
                ),
            )
        return entity_id
