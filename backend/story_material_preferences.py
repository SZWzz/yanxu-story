"""重点、标签与列表显示字段的作者偏好（AM04）。

三条界线写在类型和事务里，不写在注释里：

* **不改正典**：这些行自带 `revision_id`，`entities.revision_id` 一个字节都不动，
  所以“设为重点”不会让模型侧看到一个新版本。
* **集合有独立版本**：哪些资料算重点、以及它们的顺序，归 `story_material_preference_order`
  那一行管；改 `highlight_order` 必须同时校验集合版本并原子推进。
* **不保任意客户端 key**：patch 只认 `highlight_order` / `display_fields` / `tags`；
  显示字段还必须是像字段 ID 的字符串（`builtin:*`、`mfield_*` 或普通标识符）。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Mapping, Sequence

from .story_material_preferences_repository import (
    NO_PREFERENCES_REVISION,
    count_highlighted,
    delete_preference,
    highlighted_entity_ids,
    read_order_row,
    read_preference,
    read_tags,
    replace_tags,
    set_highlight_orders,
    upsert_order_row,
    upsert_preference,
)
from .story_state_base import StoryRevisionError, StoryStateError, _json_value, _now

MATERIAL_PREFERENCE_PATCH_KEYS: tuple[str, ...] = ("highlight_order", "display_fields", "tags")

MATERIAL_TAG_MAX_PER_ENTITY = 20
MATERIAL_TAG_MAX_CHARS = 32
MATERIAL_DISPLAY_FIELD_MAX = 2
MATERIAL_DISPLAY_FIELD_MAX_CHARS = 64
#: `read_order()` 的有界上限：重点卡片是“几本必看”，不是第二份全量列表。
MATERIAL_HIGHLIGHT_READ_MAX = 200

MATERIAL_FIELD_ID_RE = re.compile(r"^(?:builtin:|mfield_)?[A-Za-z0-9_.\-]{1,64}$")


def normalize_tag(label: str) -> str:
    """标签的比对键：NFKC + casefold。显示名仍是作者写的那一份。"""

    return unicodedata.normalize("NFKC", label).casefold()


class MaterialPreferencesService:
    """作者偏好的读写；`store` 是项目限定的 StoryStateStore。"""

    def __init__(self, store: Any) -> None:
        self._store = store

    # ------------------------------------------------------------------
    # 读
    # ------------------------------------------------------------------

    def read(self, entity_id: str) -> dict[str, Any]:
        store = self._store
        clean_id = store._required_text(entity_id, "entity_id")
        self._require_entity(clean_id)
        with store._connect() as connection:
            row = read_preference(connection, store, clean_id)
            tags = read_tags(connection, store, clean_id)
            order = read_order_row(connection, store)
        return self._project(clean_id, row, tags, order)

    def read_order(self) -> dict[str, Any]:
        store = self._store
        with store._connect() as connection:
            order = read_order_row(connection, store)
            entity_ids = highlighted_entity_ids(connection, store, limit=MATERIAL_HIGHLIGHT_READ_MAX)
        return {
            "entity_ids": entity_ids,
            "collection_revision_id": self._collection_revision(order),
        }

    # ------------------------------------------------------------------
    # 写
    # ------------------------------------------------------------------

    def patch(
        self,
        entity_id: str,
        patch: Mapping[str, Any],
        expected_revision_id: str,
        *,
        expected_collection_revision: str | None = None,
    ) -> dict[str, Any]:
        store = self._store
        clean_id = store._required_text(entity_id, "entity_id")
        if not isinstance(patch, Mapping):
            raise StoryStateError("material preference patch must be an object")
        unknown = sorted(set(patch) - set(MATERIAL_PREFERENCE_PATCH_KEYS))
        if unknown:
            raise StoryStateError(f"unsupported material preference field: {unknown[0]}")
        self._require_entity(clean_id)
        expected = str(expected_revision_id or "")

        with store.transaction(immediate=True) as connection:
            row = read_preference(connection, store, clean_id)
            current_revision = str(row["revision_id"]) if row is not None else NO_PREFERENCES_REVISION
            if current_revision != expected:
                raise StoryRevisionError(
                    "revision_conflict",
                    "revision conflict: material preferences changed",
                    status=409,
                )

            highlight_order = row["highlight_order"] if row is not None else None
            display_fields = list(_json_value(row["display_fields_json"], [])) if row is not None else []
            order = read_order_row(connection, store)
            collection_revision = self._collection_revision(order)

            if "display_fields" in patch:
                display_fields = self._clean_display_fields(patch["display_fields"])
            changes_highlights = "highlight_order" in patch
            if changes_highlights:
                if expected_collection_revision is None:
                    raise StoryStateError(
                        "highlight_order requires expected_collection_revision"
                    )
                if str(expected_collection_revision) != collection_revision:
                    raise StoryRevisionError(
                        "revision_conflict",
                        "revision conflict: highlight order changed",
                        status=409,
                    )
                highlight_order = self._clean_highlight_order(patch["highlight_order"])

            now = _now()
            upsert_preference(
                connection,
                store,
                clean_id,
                highlight_order=highlight_order,
                display_fields=display_fields,
                revision_id=store._new_id("mpref"),
                updated_at=now,
            )
            if "tags" in patch:
                replace_tags(
                    connection,
                    store,
                    clean_id,
                    self._clean_tags(patch["tags"]),
                    created_at=now,
                )
            if changes_highlights:
                # 集合版本与本次写入同一个事务：重排丢更新比多写一次更不可接受。
                upsert_order_row(connection, store, revision_id=store._new_id("mpo"), updated_at=now)

            fresh_row = read_preference(connection, store, clean_id)
            fresh_tags = read_tags(connection, store, clean_id)
            fresh_order = read_order_row(connection, store)

        return self._project(clean_id, fresh_row, fresh_tags, fresh_order)

    def reorder(self, entity_ids: Sequence[str], expected_collection_revision: str) -> dict[str, Any]:
        store = self._store
        if isinstance(entity_ids, (str, bytes)) or not isinstance(entity_ids, Sequence):
            raise StoryStateError("material reorder expects a list of entity ids")
        ids = [store._required_text(item, "entity_id") for item in entity_ids]
        if len(set(ids)) != len(ids):
            raise StoryStateError("material reorder must not repeat an entity")
        expected = str(expected_collection_revision or "")

        with store.transaction(immediate=True) as connection:
            order = read_order_row(connection, store)
            collection_revision = self._collection_revision(order)
            if expected != collection_revision:
                raise StoryRevisionError(
                    "revision_conflict",
                    "revision conflict: highlight order changed",
                    status=409,
                )
            current = highlighted_entity_ids(connection, store)
            if set(ids) != set(current):
                raise StoryStateError(
                    "material reorder must be a complete permutation of the current highlights"
                )
            if not ids:
                return {"entity_ids": [], "collection_revision_id": collection_revision}
            set_highlight_orders(connection, store, ids)
            upsert_order_row(connection, store, revision_id=store._new_id("mpo"), updated_at=_now())
            refreshed = read_order_row(connection, store)

        return {"entity_ids": ids, "collection_revision_id": self._collection_revision(refreshed)}

    def forget(self, entity_id: str) -> None:
        """显式清掉某个实体的偏好与标签（实体删除时外键级联也会做同一件事）。"""

        store = self._store
        clean_id = store._required_text(entity_id, "entity_id")
        with store.transaction(immediate=True) as connection:
            delete_preference(connection, store, clean_id)

    # ------------------------------------------------------------------
    # 规则
    # ------------------------------------------------------------------

    def _require_entity(self, entity_id: str) -> None:
        if self._store.get_entity(entity_id) is None:
            raise StoryStateError(f"material entity not found: {entity_id}")

    @staticmethod
    def _collection_revision(order: Mapping[str, Any] | None) -> str:
        return str(order["revision_id"]) if order is not None else NO_PREFERENCES_REVISION

    @staticmethod
    def _project(
        entity_id: str,
        row: Mapping[str, Any] | None,
        tags: Iterable[str],
        order: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        return {
            "entity_id": entity_id,
            "highlight_order": int(row["highlight_order"]) if row is not None and row["highlight_order"] is not None else None,
            "display_fields": [str(item) for item in _json_value(row["display_fields_json"], [])] if row is not None else [],
            "tags": list(tags),
            "revision_id": str(row["revision_id"]) if row is not None else NO_PREFERENCES_REVISION,
            "collection_revision_id": str(order["revision_id"]) if order is not None else NO_PREFERENCES_REVISION,
        }

    @staticmethod
    def _clean_highlight_order(value: Any) -> int | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise StoryStateError("highlight_order must be an integer or null")
        if value < 0:
            raise StoryStateError("highlight_order must not be negative")
        return int(value)

    @staticmethod
    def _clean_display_fields(value: Any) -> list[str]:
        if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
            raise StoryStateError("display_fields must be a list of field ids")
        cleaned: list[str] = []
        for item in value:
            field_id = str(item or "").strip()
            if not field_id:
                raise StoryStateError("display_fields must not contain an empty field id")
            if len(field_id) > MATERIAL_DISPLAY_FIELD_MAX_CHARS or not MATERIAL_FIELD_ID_RE.match(field_id):
                raise StoryStateError(f"unsupported display field id: {field_id}")
            if field_id in cleaned:
                raise StoryStateError(f"duplicate display field id: {field_id}")
            cleaned.append(field_id)
        if len(cleaned) > MATERIAL_DISPLAY_FIELD_MAX:
            raise StoryStateError(
                f"display_fields must hold at most {MATERIAL_DISPLAY_FIELD_MAX} field ids"
            )
        return cleaned

    @staticmethod
    def _clean_tags(value: Any) -> list[tuple[str, str]]:
        if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
            raise StoryStateError("tags must be a list of labels")
        cleaned: list[tuple[str, str]] = []
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise StoryStateError("tags must be a list of labels")
            label = item.strip()
            if not label:
                continue
            if len(label) > MATERIAL_TAG_MAX_CHARS:
                raise StoryStateError(
                    f"tag must be at most {MATERIAL_TAG_MAX_CHARS} characters"
                )
            normalized = normalize_tag(label)
            if normalized in seen:
                continue
            seen.add(normalized)
            cleaned.append((normalized, label))
        if len(cleaned) > MATERIAL_TAG_MAX_PER_ENTITY:
            raise StoryStateError(
                f"an entry can carry at most {MATERIAL_TAG_MAX_PER_ENTITY} tags"
            )
        return cleaned


__all__ = [
    "MATERIAL_DISPLAY_FIELD_MAX",
    "MATERIAL_HIGHLIGHT_READ_MAX",
    "MATERIAL_PREFERENCE_PATCH_KEYS",
    "MATERIAL_TAG_MAX_CHARS",
    "MATERIAL_TAG_MAX_PER_ENTITY",
    "MaterialPreferencesService",
    "count_highlighted",
    "normalize_tag",
]
