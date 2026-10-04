"""Pure Markdown mapping for organization profile fields."""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from typing import Any


ORGANIZATION_PROFILE_MARKDOWN_FIELDS = (
    ("purpose", "宗旨", ("purpose",)),
    ("structure", "组织结构", ("structure", "架构")),
    ("operations", "运作方式", ("operations", "运作")),
)
_FIELD_KEYS = {
    unicodedata.normalize("NFKC", alias).strip().casefold(): field
    for field, label, aliases in ORGANIZATION_PROFILE_MARKDOWN_FIELDS
    for alias in (label, field, *aliases)
}


def parse_organization_profile(fields: Mapping[str, Any]) -> dict[str, str]:
    profile: dict[str, str] = {}
    for key, raw_value in fields.items():
        field = _FIELD_KEYS.get(unicodedata.normalize("NFKC", str(key)).strip().casefold())
        if field is not None and isinstance(raw_value, str) and raw_value.strip():
            profile[field] = raw_value.strip()
    return profile


def has_organization_profile_fields(fields: Mapping[str, Any]) -> bool:
    return any(is_organization_profile_field(key) for key in fields)


def is_organization_profile_field(name: Any) -> bool:
    return unicodedata.normalize("NFKC", str(name)).strip().casefold() in _FIELD_KEYS


def format_organization_profile_lines(profile: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    for field, label, _aliases in ORGANIZATION_PROFILE_MARKDOWN_FIELDS:
        value = profile.get(field)
        if isinstance(value, str) and value.strip():
            normalized = " ".join(value.replace("<!--", "").replace("-->", "").split())
            lines.append(f"- {label}：{normalized}")
    return lines
