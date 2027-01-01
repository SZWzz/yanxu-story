"""Stable model-facing schema for built-in Story material profiles.

Only the preset profile fields are exposed here. Author-defined type schemas,
extension definitions, and extension values stay on the author side.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any, Callable

from .story_character_profile_rules import (
    CHARACTER_PROFILE_LIMITS,
    VOICE_LIST_LIMIT,
    normalize_character_profile,
    validate_voice_change,
)
from .story_faction_profile_rules import FACTION_PROFILE_LIMITS, normalize_faction_profile
from .story_object_profile_rules import OBJECT_PROFILE_LIMITS, normalize_object_profile
from .story_organization_profile_rules import ORGANIZATION_PROFILE_LIMITS, normalize_organization_profile
from .story_place_profile_rules import PLACE_PROFILE_LIMITS, normalize_place_profile
from .story_term_profile_rules import normalize_term_profile
from .story_world_profile_rules import WORLD_PROFILE_LIMITS, normalize_world_profile
from .story_world_rule_profile_rules import WORLD_RULE_PROFILE_LIMITS, normalize_world_rule_profile
from .story_state_base import StoryStateError


PROFILE_FIELDS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "character": (
        ("gender", "性别", "text"),
        ("appearance", "外貌", "text"),
        ("personality", "性格", "text"),
        ("preferences", "偏好", "text"),
        ("goals", "目标", "text"),
        ("background", "经历", "text"),
        ("speech_traits", "说话习惯", "text"),
        ("catchphrases", "口头禅", "string_list"),
        ("taboo_phrases", "禁用表达", "string_list"),
        ("dialogue_example", "典型对白", "text"),
    ),
    "place": (
        ("place_type", "地点类别", "text"),
        ("environment", "环境", "text"),
        ("notable_features", "显著特征", "text"),
        ("access_limits", "进入限制", "text"),
    ),
    "location": (
        ("place_type", "地点类别", "text"),
        ("environment", "环境", "text"),
        ("notable_features", "显著特征", "text"),
        ("access_limits", "进入限制", "text"),
    ),
    "organization": (
        ("purpose", "宗旨", "text"),
        ("structure", "组织结构", "text"),
        ("operations", "运作方式", "text"),
    ),
    "faction": (
        ("stance", "立场与主张", "text"),
        ("goals", "目标", "text"),
        ("influence", "影响范围", "text"),
        ("methods", "行动方式", "text"),
    ),
    "world": (
        ("era_context", "时代背景", "text"),
        ("geography", "地理格局", "text"),
        ("society", "文明与社会", "text"),
    ),
    "world_rule": (
        ("scope", "适用范围", "text"),
        ("conditions", "生效条件", "text"),
        ("effect", "规则效果", "text"),
        ("limits_exceptions", "限制与例外", "text"),
    ),
    "object": (
        ("category", "物件类别", "text"),
        ("appearance_material", "外观与材质", "text"),
        ("function", "作用", "text"),
        ("limits_cost", "限制与代价", "text"),
    ),
    "item": (
        ("category", "物件类别", "text"),
        ("appearance_material", "外观与材质", "text"),
        ("function", "作用", "text"),
        ("limits_cost", "限制与代价", "text"),
    ),
    "term": (
        ("aliases", "术语别名", "string_list"),
        ("domain", "所属领域", "text"),
        ("usage_note", "用法说明", "text"),
    ),
}

_NORMALIZERS: dict[str, Callable[[Any], dict[str, Any]]] = {
    "character": normalize_character_profile,
    "place": normalize_place_profile,
    "location": normalize_place_profile,
    "organization": normalize_organization_profile,
    "faction": normalize_faction_profile,
    "world": normalize_world_profile,
    "world_rule": normalize_world_rule_profile,
    "object": normalize_object_profile,
    "item": normalize_object_profile,
    "term": normalize_term_profile,
}

_LIMITS: dict[str, Mapping[str, int]] = {
    "character": CHARACTER_PROFILE_LIMITS,
    "place": PLACE_PROFILE_LIMITS,
    "location": PLACE_PROFILE_LIMITS,
    "organization": ORGANIZATION_PROFILE_LIMITS,
    "faction": FACTION_PROFILE_LIMITS,
    "world": WORLD_PROFILE_LIMITS,
    "world_rule": WORLD_RULE_PROFILE_LIMITS,
    "object": OBJECT_PROFILE_LIMITS,
    "item": OBJECT_PROFILE_LIMITS,
    "term": {"domain": 2000, "usage_note": 2000},
}


def profile_reader(store: Any, kind: str) -> Callable[[str], dict[str, Any]] | None:
    return {
        "character": store.get_character_profile,
        "place": store.get_place_profile,
        "location": store.get_place_profile,
        "organization": store.get_organization_profile,
        "faction": store.get_faction_profile,
        "world": store.get_world_profile,
        "world_rule": store.get_world_rule_profile,
        "object": store.get_object_profile,
        "item": store.get_object_profile,
        "term": store.get_term_profile,
    }.get(str(kind or "").strip().lower())


def profile_writer(store: Any, kind: str) -> Callable[..., dict[str, Any]] | None:
    return {
        "character": store.update_character_profile,
        "place": store.update_place_profile,
        "location": store.update_place_profile,
        "organization": store.update_organization_profile,
        "faction": store.update_faction_profile,
        "world": store.update_world_profile,
        "world_rule": store.update_world_rule_profile,
        "object": store.update_object_profile,
        "item": store.update_object_profile,
        "term": store.update_term_profile,
    }.get(str(kind or "").strip().lower())


def schema_revision(kind: str) -> str:
    """Fingerprint this type's allowed built-in profile field identities."""

    fields = PROFILE_FIELDS.get(str(kind or "").strip().lower(), ())
    payload = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def material_profile_schema(kind: str) -> dict[str, Any]:
    clean_kind = str(kind or "").strip().lower()
    fields = PROFILE_FIELDS.get(clean_kind, ())
    limits = _LIMITS.get(clean_kind, {})
    return {
        "kind": clean_kind,
        "revision_id": schema_revision(clean_kind),
        "fields": [
            {
                "id": f"builtin:{field}",
                "label": label,
                "value_type": value_type,
                "max_length": limits.get(field),
                **({"max_items": VOICE_LIST_LIMIT} if clean_kind == "character" and value_type == "string_list" else {}),
                "read_only": False,
                "proposal_allowed": True,
                "options": [],
            }
            for field, label, value_type in fields
        ],
    }


def normalize_profile_patch(kind: str, raw: Any) -> dict[str, Any]:
    """Validate stable ``builtin:<field>`` candidate IDs against the entity kind."""

    clean_kind = str(kind or "").strip().lower()
    if not isinstance(raw, Mapping):
        raise StoryStateError("material profile changes must be an object")
    fields = {f"builtin:{field}": field for field, _label, _type in PROFILE_FIELDS.get(clean_kind, ())}
    unknown = sorted(str(path) for path in raw if str(path) not in fields)
    if unknown:
        raise StoryStateError(f"material_change_unsupported_profile_field: {unknown[0]}")
    normalizer = _NORMALIZERS.get(clean_kind)
    if normalizer is None:
        raise StoryStateError("material_profile_not_supported_for_entity_kind")
    normalized: dict[str, Any] = {}
    for path, value in raw.items():
        field = fields[str(path)]
        try:
            result = normalizer({field: value})
        except StoryStateError as error:
            raise StoryStateError(f"{path}: {error}") from error
        if field not in result:
            raise StoryStateError(f"material_change_empty_profile_field: {path}")
        normalized[str(path)] = result[field]
    if clean_kind == "character":
        validate_voice_change(merge_profile_values({}, normalized), {})
    return normalized


def material_profile_values(store: Any, entity_id: str, kind: str) -> dict[str, Any]:
    reader = profile_reader(store, kind)
    if reader is None:
        return {}
    profile = reader(entity_id).get("profile") or {}
    return {
        f"builtin:{field}": profile[field]
        for field, _label, _type in PROFILE_FIELDS.get(str(kind or "").strip().lower(), ())
        if field in profile
    }


def merge_profile_values(current: Mapping[str, Any], patch: Mapping[str, Any]) -> dict[str, Any]:
    """Translate stable candidate IDs and merge them into the existing stored profile."""

    merged = dict(current)
    for stable_id, value in patch.items():
        field = str(stable_id).removeprefix("builtin:")
        merged[field] = value
    return merged
