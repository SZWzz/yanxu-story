"""Pure Markdown mapping for place profile fields."""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from typing import Any


PLACE_PROFILE_MARKDOWN_FIELDS = (
    ("place_type", "地点类别", ("place_type", "地点类型", "类别")),
    ("environment", "环境", ("environment", "环境")),
    ("notable_features", "显著特征", ("notable_features", "显著特征", "特色")),
    ("access_limits", "进入限制", ("access_limits", "进入限制", "出入限制")),
)
_FIELD_KEYS = {
    unicodedata.normalize("NFKC", alias).strip().casefold(): field
    for field, label, aliases in PLACE_PROFILE_MARKDOWN_FIELDS
    for alias in (label, field, *aliases)
}


def parse_place_profile(fields: Mapping[str, Any]) -> dict[str, str]:
    profile: dict[str, str] = {}
    for key, raw_value in fields.items():
        field = _FIELD_KEYS.get(unicodedata.normalize("NFKC", str(key)).strip().casefold())
        if field is not None and isinstance(raw_value, str) and raw_value.strip():
            profile[field] = raw_value.strip()
    return profile


def has_place_profile_fields(fields: Mapping[str, Any]) -> bool:
    return any(is_place_profile_field(key) for key in fields)


def is_place_profile_field(name: Any) -> bool:
    return unicodedata.normalize("NFKC", str(name)).strip().casefold() in _FIELD_KEYS


def format_place_profile_lines(profile: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    for field, label, _aliases in PLACE_PROFILE_MARKDOWN_FIELDS:
        value = profile.get(field)
        if isinstance(value, str) and value.strip():
            normalized = " ".join(value.replace("<!--", "").replace("-->", "").split())
            lines.append(f"- {label}：{normalized}")
    return lines
