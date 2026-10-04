"""Pure Markdown mapping for term profile fields."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Any


TERM_PROFILE_MARKDOWN_FIELDS = (
    ("aliases", "术语别名", ("术语别名", "term_aliases")),
    ("domain", "所属领域", ("所属领域", "术语领域", "domain")),
    ("usage_note", "用法说明", ("用法说明", "易混淆概念", "usage_note")),
)
_FIELD_KEYS = {
    unicodedata.normalize("NFKC", alias).strip().casefold(): field
    for field, label, aliases in TERM_PROFILE_MARKDOWN_FIELDS
    for alias in (label, field, *aliases)
}
_ALIAS_SEPARATOR_RE = re.compile(r"[、，,;；|\n]+")


def parse_term_profile(fields: Mapping[str, Any]) -> dict[str, Any]:
    profile: dict[str, Any] = {}
    for key, raw_value in fields.items():
        field = _FIELD_KEYS.get(unicodedata.normalize("NFKC", str(key)).strip().casefold())
        if field == "aliases" and isinstance(raw_value, str):
            aliases = [alias.strip() for alias in _ALIAS_SEPARATOR_RE.split(raw_value) if alias.strip()]
            if aliases:
                profile["aliases"] = aliases
        elif field == "aliases" and isinstance(raw_value, (list, tuple)):
            aliases = [alias.strip() for alias in raw_value if isinstance(alias, str) and alias.strip()]
            if aliases:
                profile["aliases"] = aliases
        elif field is not None and field != "aliases" and isinstance(raw_value, str) and raw_value.strip():
            profile[field] = raw_value.strip()
    return profile


def has_term_profile_fields(fields: Mapping[str, Any]) -> bool:
    return any(is_term_profile_field(key) for key in fields)


def is_term_profile_field(name: Any) -> bool:
    return unicodedata.normalize("NFKC", str(name)).strip().casefold() in _FIELD_KEYS


def format_term_profile_lines(profile: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    aliases = profile.get("aliases")
    if isinstance(aliases, (list, tuple)):
        cleaned = [" ".join(str(alias).replace("<!--", "").replace("-->", "").split()) for alias in aliases]
        values = [alias for alias in cleaned if alias]
        if values:
            lines.append(f"- 术语别名：{'、'.join(values)}")
    for field, label, _aliases in TERM_PROFILE_MARKDOWN_FIELDS[1:]:
        value = profile.get(field)
        if isinstance(value, str) and value.strip():
            normalized = " ".join(value.replace("<!--", "").replace("-->", "").split())
            lines.append(f"- {label}：{normalized}")
    return lines
