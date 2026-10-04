"""Pure Markdown field mapping for structured world profiles."""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from typing import Any


WORLD_PROFILE_MARKDOWN_FIELDS = (
    ("era_context", "时代背景", ("era_context", "时代")),
    ("geography", "地理格局", ("geography", "地理")),
    ("society", "文明与社会", ("society", "社会")),
)
_FIELD_KEYS = {
    unicodedata.normalize("NFKC", alias).strip().casefold(): field
    for field, label, aliases in WORLD_PROFILE_MARKDOWN_FIELDS
    for alias in (label, field, *aliases)
}


def parse_world_profile(fields: Mapping[str, Any]) -> dict[str, str]:
    """Map localized or English Markdown keys into world profile field IDs."""

    profile: dict[str, str] = {}
    for key, raw_value in fields.items():
        field = _FIELD_KEYS.get(unicodedata.normalize("NFKC", str(key)).strip().casefold())
        if field is None or not isinstance(raw_value, str):
            continue
        value = raw_value.strip()
        if value:
            profile[field] = value
    return profile


def has_world_profile_fields(fields: Mapping[str, Any]) -> bool:
    return any(is_world_profile_field(key) for key in fields)


def is_world_profile_field(name: Any) -> bool:
    return unicodedata.normalize("NFKC", str(name)).strip().casefold() in _FIELD_KEYS


def format_world_profile_lines(profile: Mapping[str, Any]) -> list[str]:
    """Render populated world profile fields in stable author-facing order."""

    lines: list[str] = []
    for field, label, _aliases in WORLD_PROFILE_MARKDOWN_FIELDS:
        value = profile.get(field)
        if isinstance(value, str) and value.strip():
            normalized = " ".join(value.replace("<!--", "").replace("-->", "").split())
            lines.append(f"- {label}：{normalized}")
    return lines
