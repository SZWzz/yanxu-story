"""Pure Markdown field mapping for world-rule ownership and structured fields."""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from typing import Any


OWNER_WORLD_FIELD = "所属世界"
WORLD_RULE_PROFILE_MARKDOWN_FIELDS = (
    ("scope", "适用范围", ("scope",)),
    ("conditions", "生效条件", ("conditions",)),
    ("effect", "规则效果", ("effect",)),
    ("limits_exceptions", "限制与例外", ("limits_exceptions", "limits and exceptions")),
)
_PROFILE_FIELD_KEYS = {
    unicodedata.normalize("NFKC", alias).strip().casefold(): field
    for field, label, aliases in WORLD_RULE_PROFILE_MARKDOWN_FIELDS
    for alias in (label, field, *aliases)
}


def is_owner_world_field(label: Any) -> bool:
    return str(label or "").strip().casefold() in {OWNER_WORLD_FIELD.casefold(), "owner_world"}


def parse_owner_world_field(value: Any) -> str | None:
    name = str(value or "").strip()
    return name or None


def format_owner_world_field(world_name: Any) -> str | None:
    name = " ".join(str(world_name or "").replace("\r", " ").replace("\n", " ").split())
    if not name:
        return None
    return f"  - {OWNER_WORLD_FIELD}：{name}"


def parse_world_rule_profile(fields: Mapping[str, Any]) -> dict[str, str]:
    """Map localized or English Markdown keys into world-rule profile fields."""

    profile: dict[str, str] = {}
    for key, raw_value in fields.items():
        field = _PROFILE_FIELD_KEYS.get(unicodedata.normalize("NFKC", str(key)).strip().casefold())
        if field is None or not isinstance(raw_value, str):
            continue
        value = raw_value.strip()
        if value:
            profile[field] = value
    return profile


def is_world_rule_profile_field(label: Any) -> bool:
    return unicodedata.normalize("NFKC", str(label or "")).strip().casefold() in _PROFILE_FIELD_KEYS


def has_world_rule_profile_fields(fields: Mapping[str, Any]) -> bool:
    return any(is_world_rule_profile_field(key) for key in fields)


def format_world_rule_profile_lines(profile: Mapping[str, Any]) -> list[str]:
    """Render populated structured fields as nested author-facing Markdown bullets."""

    lines: list[str] = []
    for field, label, _aliases in WORLD_RULE_PROFILE_MARKDOWN_FIELDS:
        value = profile.get(field)
        if isinstance(value, str) and value.strip():
            normalized = " ".join(value.replace("<!--", "").replace("-->", "").split())
            lines.append(f"  - {label}：{normalized}")
    return lines
