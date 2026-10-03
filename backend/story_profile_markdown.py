"""Markdown field-name mapping for the optional character profile section."""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from typing import Any


PROFILE_MARKDOWN_FIELDS = (
    ("gender", "性别", ("gender",)),
    ("appearance", "外貌", ("appearance",)),
    ("personality", "性格", ("personality",)),
    ("preferences", "偏好", ("preferences", "喜好")),
    ("goals", "目标", ("goals",)),
    ("background", "经历", ("background", "背景")),
)
_FIELD_KEYS = {
    unicodedata.normalize("NFKC", alias).strip().casefold(): field
    for field, _label, aliases in PROFILE_MARKDOWN_FIELDS
    for alias in (_label, field, *aliases)
}


def parse_character_profile(fields: Mapping[str, Any]) -> dict[str, str]:
    """Map localized or English Markdown keys into profile field IDs."""

    profile: dict[str, str] = {}
    for key, raw_value in fields.items():
        field = _FIELD_KEYS.get(unicodedata.normalize("NFKC", str(key)).strip().casefold())
        if field is None or not isinstance(raw_value, str):
            continue
        value = raw_value.strip()
        if value:
            profile[field] = value
    return profile


def has_character_profile_fields(fields: Mapping[str, Any]) -> bool:
    return any(
        unicodedata.normalize("NFKC", str(key)).strip().casefold() in _FIELD_KEYS
        for key in fields
    )


def format_character_profile_lines(profile: Mapping[str, Any]) -> list[str]:
    """Render populated profile fields in stable author-facing order."""

    lines: list[str] = []
    for field, label, _aliases in PROFILE_MARKDOWN_FIELDS:
        value = profile.get(field)
        if isinstance(value, str) and value.strip():
            normalized = " ".join(value.replace("<!--", "").replace("-->", "").split())
            lines.append(f"- {label}：{normalized}")
    return lines
