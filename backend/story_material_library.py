"""有界的作者资料库投影（AM05）。

一次查询给出三样互相一致的东西：当前页、**全量筛选下的**总数与类型计数、以及是否还有后续。
投影只带列表要用的字段（名字/简介/别名/类型/标签/重点/显示字段 ID），**不带**整份档案、
事实或认知；档案值由详情面按需另取。
"""

from __future__ import annotations

from typing import Any, Sequence

from .story_entity_kind_catalog import get_story_entity_kind_definition
from .story_material_library_repository import (
    DEFAULT_HIGHLIGHT_LIMIT,
    bindings_for_entities,
    count_by_type,
    display_field_labels,
    display_values_for_page,
    type_exists,
    DEFAULT_LIMIT,
    MATERIAL_SORTS,
    MATERIAL_STATUSES,
    MAX_LIMIT,
    build_filter,
    count_by_kind,
    count_highlights,
    count_items,
    list_highlights,
    list_items,
    order_revision,
    tags_for_entities,
)
from .story_state_base import StoryStateError

#: 预设类型键的前缀：`builtin:place` 这样的键由 kind 目录投影出来，不另立一份种子。
#: 预设类型投影与别名归组只有一个 owner（AM10 的 rules 模块）；这里只是转出旧名字，
#: 免得 AM05 的调用方与测试同时存在两份别名表。
from .story_material_type_rules import (  # noqa: E402
    BUILTIN_TYPE_PREFIX,
    builtin_type_for_kind,
    is_custom_type_id,
    kinds_for_type_key,
)


class MaterialLibraryService:
    """列表投影的唯一入口；`store` 是项目限定的 StoryStateStore。"""

    def __init__(self, store: Any) -> None:
        self._store = store

    def query(
        self,
        q: str = "",
        type_key: str | None = None,
        status: str = "unarchived",
        sort: str = "name",
        limit: int = DEFAULT_LIMIT,
        offset: int = 0,
    ) -> dict[str, Any]:
        self.validate(status=status, sort=sort)
        where, params, kinds, bound_type_id = self._filters(
            q=q, type_key=type_key, status=status
        )
        limit, offset = self._window(limit, offset)
        with self._store._connect() as connection:
            items = list_items(
                connection, where=where, params=params, sort=sort, limit=limit, offset=offset
            )
            total = count_items(connection, where=where, params=params)
            counts = count_by_type(connection, where=where, params=params)
            bindings = bindings_for_entities(
                connection, self._store, [item["id"] for item in items]
            )
            tags = tags_for_entities(connection, self._store, [item["id"] for item in items])
            display_values = display_values_for_page(connection, self._store, items)
            display_labels = display_field_labels(
                connection,
                self._store,
                [
                    field_id
                    for item in items
                    for field_id in (item.get("display_fields") or [])
                ],
            )
            revision = order_revision(connection, self._store)
        return self._envelope(
            items, total, counts, tags, limit, offset, revision, kinds=kinds,
            display_values=display_values,
            display_field_labels=display_labels,
            bindings=bindings,
        )

    def highlights(
        self,
        q: str = "",
        type_key: str | None = None,
        status: str = "unarchived",
        limit: int = DEFAULT_HIGHLIGHT_LIMIT,
        offset: int = 0,
    ) -> dict[str, Any]:
        self.validate(status=status, sort="name")
        where, params, kinds, bound_type_id = self._filters(
            q=q, type_key=type_key, status=status
        )
        limit, offset = self._window(limit, offset)
        with self._store._connect() as connection:
            items = list_highlights(
                connection, where=where, params=params, limit=limit, offset=offset
            )
            total = count_highlights(connection, where=where, params=params)
            counts = count_by_type(connection, where=where, params=params)
            bindings = bindings_for_entities(
                connection, self._store, [item["id"] for item in items]
            )
            tags = tags_for_entities(connection, self._store, [item["id"] for item in items])
            display_values = display_values_for_page(connection, self._store, items)
            display_labels = display_field_labels(
                connection,
                self._store,
                [
                    field_id
                    for item in items
                    for field_id in (item.get("display_fields") or [])
                ],
            )
            revision = order_revision(connection, self._store)
        return self._envelope(
            items, total, counts, tags, limit, offset, revision, kinds=kinds,
            display_values=display_values,
            display_field_labels=display_labels,
            bindings=bindings,
        )

    # ------------------------------------------------------------------

    def _filters(
        self, *, q: str, type_key: str | None, status: str
    ) -> tuple[str, list[Any], Sequence[str] | None, str | None]:
        clean_status = str(status or "").strip().lower()
        if clean_status not in MATERIAL_STATUSES:
            raise StoryStateError(f"unsupported material status: {status}")
        clean_key = str(type_key or "").strip()
        kinds: Sequence[str] | None = None
        bound_type_id: str | None = None
        if clean_key:
            if is_custom_type_id(clean_key):
                # 自定义类型必须属于**这个项目**：跨项目/不存在的 id 显式拒绝，
                # 不静默退化成“全部”或“空”。
                with self._store._connect() as connection:
                    if not type_exists(connection, self._store, clean_key):
                        raise StoryStateError(f"unknown material type: {clean_key}")
                bound_type_id = clean_key
            else:
                kinds = kinds_for_type_key(clean_key)
        where, params = build_filter(
            self._store, kinds=kinds, q=q, status=clean_status, type_id=bound_type_id
        )
        return where, params, kinds, bound_type_id

    def _window(self, limit: int, offset: int) -> tuple[int, int]:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise StoryStateError("limit must be an integer")
        if limit < 1 or limit > MAX_LIMIT:
            raise StoryStateError(f"limit must be between 1 and {MAX_LIMIT}")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise StoryStateError("offset must be a non-negative integer")
        return limit, offset

    def _envelope(
        self,
        items: list[dict[str, Any]],
        total: int,
        counts: dict[str, int],
        tags: dict[str, list[str]],
        limit: int,
        offset: int,
        revision: str,
        *,
        kinds: Sequence[str] | None = None,
        display_values: dict[str, dict[str, Any]] | None = None,
        display_field_labels: dict[str, str] | None = None,
        bindings: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        bound = bindings or {}
        type_counts: dict[str, int] = {}
        for kind, bound_type_id, count in counts:
            # 绑定了作者类型的条目算到作者类型头上；没绑定的照旧投 builtin。
            type_id = str(bound_type_id or "") or builtin_type_for_kind(kind)["type_id"]
            type_counts[type_id] = type_counts.get(type_id, 0) + count
        decorated: list[dict[str, Any]] = []
        for item in items:
            # 预设条目也把 icon/color_token 显式置空：形状一致，界面不用猜键在不在。
            projection = bound.get(item["id"]) or {
                **builtin_type_for_kind(item["kind"]),
                "icon": None,
                "color_token": None,
            }
            decorated.append(
                {
                    **item,
                    "type_id": projection["type_id"],
                    "type_label": projection["type_label"],
                    "base_kind": projection["base_kind"],
                    # 图标/颜色是**类型**的属性：绑定了就跟着走，预设条目是 null。
                    "icon": projection.get("icon"),
                    "color_token": projection.get("color_token"),
                    "tags": list(tags.get(item["id"], [])),
                    # 只带**勾选的那两个字段**的值（有界读，一整页一条查询）。
                    "display_values": (display_values or {}).get(item["id"], {}),
                }
            )
        # 总数与计数都来自完整筛选，不是当前页长度。
        return {
            "items": decorated,
            "total": int(total),
            "type_counts": type_counts,
            "has_more": offset + len(decorated) < int(total),
            "limit": limit,
            "offset": offset,
            "collection_revision_id": revision,
            # 整页共用一份字段标签（字段定义，不是值）；界面用它把 id 变成作者看得懂的名字。
            "display_field_labels": dict(display_field_labels or {}),
        }

    def validate(self, *, status: str, sort: str) -> None:
        if str(sort or "").strip().lower() not in MATERIAL_SORTS:
            raise StoryStateError(f"unsupported material sort: {sort}")
        if str(status or "").strip().lower() not in MATERIAL_STATUSES:
            raise StoryStateError(f"unsupported material status: {status}")
