"""Pure Markdown mapping for faction profile fields."""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from typing import Any


FACTION_PROFILE_MARKDOWN_FIELDS = (
    ("stance", "立场与主张", ("stance", "立场")),
    ("goals", "目标", ("goals", "目标")),
    ("influence", "影响范围", ("influence", "势力范围")),
    ("methods", "行动方式", ("methods", "手段")),
)
_FIELD_KEYS = {
    unicodedata.normalize("NFKC", alias).strip().casefold(): field
    for field, label, aliases in FACTION_PROFILE_MARKDOWN_FIELDS
    for alias in (label, field, *aliases)
}


def parse_faction_profile(fields: Mapping[str, Any]) -> dict[str, str]:
    profile: dict[str, str] = {}
    for key, raw_value in fields.items():
        field = _FIELD_KEYS.get(unicodedata.normalize("NFKC", str(key)).strip().casefold())
        if field is not None and isinstance(raw_value, str) and raw_value.strip():
            profile[field] = raw_value.strip()
    return profile


def has_faction_profile_fields(fields: Mapping[str, Any]) -> bool:
    return any(is_faction_profile_field(key) for key in fields)


def is_faction_profile_field(name: Any) -> bool:
    return unicodedata.normalize("NFKC", str(name)).strip().casefold() in _FIELD_KEYS


def format_faction_profile_lines(profile: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    for field, label, _aliases in FACTION_PROFILE_MARKDOWN_FIELDS:
        value = profile.get(field)
        if isinstance(value, str) and value.strip():
            normalized = " ".join(value.replace("<!--", "").replace("-->", "").split())
            lines.append(f"- {label}：{normalized}")
    return lines
