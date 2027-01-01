"""Markdown field-name mapping for the optional character profile section."""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Mapping
from typing import Any

from .story_character_profile_rules import VOICE_FIELDS, VOICE_LIST_FIELDS


PROFILE_MARKDOWN_FIELDS = (
    ("gender", "性别", ("gender",)),
    ("appearance", "外貌", ("appearance",)),
    ("personality", "性格", ("personality",)),
    ("preferences", "偏好", ("preferences", "喜好")),
    ("goals", "目标", ("goals",)),
    ("background", "经历", ("background", "背景")),
    ("speech_traits", "说话习惯", ("说话方式",)),
    ("catchphrases", "口头禅", ()),
    ("taboo_phrases", "禁用表达", ("不会说的词",)),
    ("dialogue_example", "典型对白", ()),
)
_FIELD_KEYS = {
    unicodedata.normalize("NFKC", alias).strip().casefold(): field
    for field, _label, aliases in PROFILE_MARKDOWN_FIELDS
    for alias in (_label, field, *aliases)
}


def parse_character_profile(fields: Mapping[str, Any]) -> dict[str, Any]:
    """Map localized or English Markdown keys into profile field IDs."""

    profile: dict[str, Any] = {}
    for key, raw_value in fields.items():
        field = _FIELD_KEYS.get(unicodedata.normalize("NFKC", str(key)).strip().casefold())
        if field is None or not isinstance(raw_value, str):
            continue
        value = raw_value.strip()
        if value and field in VOICE_LIST_FIELDS:
            # A manually entered sentence is one phrase, even if it contains punctuation.
            try:
                profile[field] = json.loads(value) if value.startswith("[") else [value]
            except ValueError:
                profile[field] = [value]
        elif value and field in VOICE_FIELDS and value.startswith('"') and "\\" in value:
            try:
                profile[field] = json.loads(value)
            except ValueError:
                profile[field] = value
        elif value:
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
        if field in VOICE_FIELDS and isinstance(value, (str, list)) and value:
            # Keep ordinary text readable. Lists and multi-line dialogue need a
            # lossless single Markdown line that cannot create a block marker.
            if isinstance(value, list) or any(token in value for token in ("\n", "\r", "\\", "<!--", "-->")):
                value = json.dumps(value, ensure_ascii=False).replace("<", r"\u003c").replace(">", r"\u003e")
            lines.append(f"- {label}：{value}")
            continue
        if isinstance(value, str) and value.strip():
            normalized = " ".join(value.replace("<!--", "").replace("-->", "").split())
            lines.append(f"- {label}：{normalized}")
    return lines
