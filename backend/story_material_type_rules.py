"""作者资料类型的规则与预设投影（AM10）。

两件事在这里定死，别处只消费：

* **type_id 与 base_kind 不是一回事**。`type_id` 是身份（预设是 `builtin:<canonical_kind>`，
  自定义是服务端生成的 `mtype_*`）；`base_kind` 是能力（走哪套档案、允许哪些关系端点）。
  类型重命名只换显示名，`type_id` 不动；`base_kind` 建好之后不可改。
* **预设不落种子行**。八类预设由 kind 目录投影出来（`builtin:place` 同时代表 `place` 与历史别名
  `location`），所以作者目录里不会出现一份“和 kind 目录打架”的第二份真相。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Mapping

from .story_entity_kind_catalog import (
    get_story_entity_kind_definition,
    list_story_entity_type_definitions,
)
from .story_state_base import ENTITY_KINDS, StoryRevisionError

MATERIAL_TYPE_MAX_PER_PROJECT = 50
MATERIAL_TYPE_LABEL_MAX_CHARS = 40
MATERIAL_TYPE_ICON_MAX_CHARS = 40
MATERIAL_TYPE_COLOR_MAX_CHARS = 40
MATERIAL_MODEL_POLICY = "author_only"
BUILTIN_TYPE_PREFIX = "builtin:"
CUSTOM_TYPE_PREFIX = "mtype_"

#: 自定义类型的 base_kind 只能从这几档里挑：它们各自有档案能力与关系端点规则。
MATERIAL_BASE_KINDS: tuple[str, ...] = (
    "generic", "world", "character", "organization", "faction", "place",
    "world_rule", "object", "term",
)

#: 单个类型最多挂多少个字段定义（AM11 用；先在这里声明，免得两处各写一份）。
MATERIAL_TYPE_FIELD_MAX = 2000


class MaterialError(StoryRevisionError):
    """作者资料领域的业务错误：带 `code` 与 `status`，transport 直接映射。

    复用 `StoryRevisionError` 的形状（`code: message` + status），但语义是“资料领域”的，
    所以另起一个名字：以后加码不会把“版本冲突”和“类型在用”混成一档。
    """


def normalize_type_label(label: str) -> str:
    """类型名的比对键：NFKC + 去首尾空白 + casefold。显示名仍保留作者写的那一份。"""

    return unicodedata.normalize("NFKC", str(label or "")).strip().casefold()


def is_builtin_type_id(type_id: str) -> bool:
    return str(type_id or "").startswith(BUILTIN_TYPE_PREFIX)


def is_custom_type_id(type_id: str) -> bool:
    return str(type_id or "").startswith(CUSTOM_TYPE_PREFIX)


def builtin_type_for_kind(kind: str) -> dict[str, str]:
    """把一个存储 kind 投到作者的规范类型：`location→builtin:place`、`item→builtin:object`。

    这是**唯一**的预设投影；列表投影与类型目录都从这里取，不再各写一份别名表。
    """

    clean = str(kind or "").strip().lower()
    definition = get_story_entity_kind_definition(clean)
    if definition is None or definition.canonical_kind is None:
        return {
            "type_id": f"{BUILTIN_TYPE_PREFIX}{clean}",
            "type_label": definition.label if definition is not None else clean,
            "base_kind": clean,
        }
    canonical = definition.canonical_kind
    canonical_definition = get_story_entity_kind_definition(canonical)
    return {
        "type_id": f"{BUILTIN_TYPE_PREFIX}{canonical}",
        "type_label": canonical_definition.label if canonical_definition is not None else canonical,
        "base_kind": canonical,
    }


def kinds_for_type_key(type_key: str) -> list[str]:
    """`builtin:place` → `['place', 'location']`；也接受裸 kind 与历史别名。"""

    clean = str(type_key or "").strip()
    if clean.startswith(BUILTIN_TYPE_PREFIX):
        clean = clean[len(BUILTIN_TYPE_PREFIX):]
    canonical_definition = get_story_entity_kind_definition(clean)
    canonical = (
        canonical_definition.canonical_kind
        if canonical_definition is not None and canonical_definition.canonical_kind is not None
        else clean
    )
    kinds: list[str] = []
    for candidate in sorted(ENTITY_KINDS):
        definition = get_story_entity_kind_definition(candidate)
        if definition is None:
            continue
        resolved = definition.canonical_kind or candidate
        if resolved == canonical or candidate == canonical:
            kinds.append(candidate)
    return kinds


def list_builtin_types() -> list[dict[str, Any]]:
    """八类预设的类型行（含 `generic` 这一档特殊：它只承载自定义类型）。"""

    rows: list[dict[str, Any]] = []
    order = 0
    for definition in list_story_entity_type_definitions():
        if definition["creation_mode"] != "entity":
            continue
        order += 1
        rows.append(
            {
                "id": f"{BUILTIN_TYPE_PREFIX}{definition['id']}",
                "label": definition["label"],
                "base_kind": definition["canonical_kind"] or definition["id"],
                "active": True,
                "revision_id": "",
                "sort_order": order,
                "icon": None,
                "color_token": None,
                "is_builtin": True,
            }
        )
    return rows


def reserved_type_labels() -> set[str]:
    """预设、历史别名与专用入口的显示名都占住：自定义类型不能叫这些名字。

    重名会让“按名字看资料”这件事重新变得不可靠 —— 而这正是 type_id 存在的理由。
    """

    reserved: set[str] = set()
    for definition in list_story_entity_type_definitions():
        reserved.add(normalize_type_label(definition["label"]))
        reserved.add(normalize_type_label(definition["id"]))
    # 专用入口（事件/故事线/事实）也占住：它们不是资料类型。
    for name in ("事件", "故事线", "事实", "伏笔"):
        reserved.add(normalize_type_label(name))
    return reserved


def clean_type_label(label: Any) -> str:
    clean = str(label or "").strip()
    if not clean:
        raise MaterialError("invalid", "type label must not be empty", status=400)
    if len(clean) > MATERIAL_TYPE_LABEL_MAX_CHARS:
        raise MaterialError(
            "invalid",
            f"type label must be at most {MATERIAL_TYPE_LABEL_MAX_CHARS} characters",
            status=400,
        )
    return clean


def clean_base_kind(base_kind: Any, *, default: str = "generic") -> str:
    clean = str(base_kind or "").strip().lower() or default
    if clean not in MATERIAL_BASE_KINDS:
        raise MaterialError(
            "invalid",
            f"unsupported material base kind: {clean}",
            status=400,
        )
    return clean


def clean_optional_text(value: Any, *, field: str, limit: int) -> str | None:
    if value is None:
        return None
    clean = str(value).strip()
    if not clean:
        return None
    if len(clean) > limit:
        raise MaterialError("invalid", f"{field} must be at most {limit} characters", status=400)
    return clean


def clean_sort_order(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise MaterialError("invalid", "sort_order must be an integer", status=400)
    if value < 0:
        raise MaterialError("invalid", "sort_order must not be negative", status=400)
    return int(value)


def ensure_patch_keys(patch: Mapping[str, Any], allowed: Iterable[str]) -> None:
    unknown = sorted(set(patch) - set(allowed))
    if unknown:
        raise MaterialError("invalid", f"unsupported field: {unknown[0]}", status=400)
