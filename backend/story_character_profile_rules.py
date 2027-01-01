"""Validation and normalization rules for author-authored character profiles."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from .story_state_base import StoryStateError


VOICE_FIELDS = ("speech_traits", "catchphrases", "taboo_phrases", "dialogue_example")
VOICE_LIST_FIELDS = ("catchphrases", "taboo_phrases")
VOICE_LIST_LIMIT = 6

CHARACTER_PROFILE_LIMITS = {
    "gender": 80,
    "appearance": 2000,
    "personality": 2000,
    "preferences": 2000,
    "goals": 2000,
    "background": 4000,
    "speech_traits": 200,
    "catchphrases": 80,
    "taboo_phrases": 80,
    "dialogue_example": 300,
}


def _phrases(field: str, value: Any, limit: int) -> list[str]:
    if not isinstance(value, list):
        raise StoryStateError(f"character profile {field} must be a list")
    if len(value) > VOICE_LIST_LIMIT:
        raise StoryStateError(f"character profile {field} must contain at most {VOICE_LIST_LIMIT} items")
    result = []
    for phrase in value:
        if not isinstance(phrase, str):
            raise StoryStateError(f"character profile {field} must contain text")
        text = phrase.strip()
        if len(text) > limit:
            raise StoryStateError(f"character profile {field} phrases must be at most {limit} characters")
        if text:
            result.append(text)
    return result


def validate_voice_change(profile: Mapping[str, Any], previous: Mapping[str, Any]) -> None:
    """An unchanged legacy pair should not block edits to other character fields."""

    if any(profile.get(field) != previous.get(field) for field in VOICE_LIST_FIELDS):
        if set(profile.get("catchphrases", ())).intersection(profile.get("taboo_phrases", ())):
            raise StoryStateError("同一角色的口头禅和禁用表达不能重复。")


def normalize_character_profile(profile: Any) -> dict[str, Any]:
    """Return non-empty profile values, rejecting unknown or incorrectly typed fields."""

    if not isinstance(profile, Mapping):
        raise StoryStateError("character profile must be an object")
    unknown = set(profile) - set(CHARACTER_PROFILE_LIMITS)
    if unknown:
        raise StoryStateError(
            f"unsupported character profile field: {', '.join(sorted(str(key) for key in unknown))}"
        )
    normalized: dict[str, Any] = {}
    for field, limit in CHARACTER_PROFILE_LIMITS.items():
        if field not in profile:
            continue
        value = profile[field]
        if field in VOICE_LIST_FIELDS:
            if phrases := _phrases(field, value, limit):
                normalized[field] = phrases
            continue
        if not isinstance(value, str):
            raise StoryStateError(f"character profile {field} must be text")
        text = value.strip() if field in VOICE_FIELDS else " ".join(value.split())
        if len(text) > limit:
            raise StoryStateError(f"character profile {field} must be at most {limit} characters")
        if text:
            normalized[field] = text
    return normalized


def encode_profile_field(field: str, value: Any) -> str | None:
    if field in VOICE_LIST_FIELDS and value:
        return json.dumps(value, ensure_ascii=False)
    return value


def decode_voice_fields(row: Any) -> dict[str, Any]:
    """Decode voice columns from a complete or voice-only SQLite row."""
    voice: dict[str, Any] = {}
    for field in VOICE_FIELDS:
        if raw := row[field]:
            if field in VOICE_LIST_FIELDS:
                try:
                    raw = json.loads(raw)
                except (TypeError, ValueError) as exc:
                    raise StoryStateError(f"invalid stored character profile {field}") from exc
            voice[field] = raw
    return normalize_character_profile(voice)
