"""Validation and normalization rules for author-authored character profiles."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .story_state_base import StoryStateError


CHARACTER_PROFILE_LIMITS = {
    "gender": 80,
    "appearance": 2000,
    "personality": 2000,
    "preferences": 2000,
    "goals": 2000,
    "background": 4000,
}


def normalize_character_profile(profile: Any) -> dict[str, str]:
    """Return non-empty profile text, rejecting unknown or non-text fields."""

    if not isinstance(profile, Mapping):
        raise StoryStateError("character profile must be an object")
    unknown = set(profile) - set(CHARACTER_PROFILE_LIMITS)
    if unknown:
        raise StoryStateError(
            f"unsupported character profile field: {', '.join(sorted(str(key) for key in unknown))}"
        )
    normalized: dict[str, str] = {}
    for field, limit in CHARACTER_PROFILE_LIMITS.items():
        if field not in profile:
            continue
        value = profile[field]
        if not isinstance(value, str):
            raise StoryStateError(f"character profile {field} must be text")
        text = " ".join(value.split())
        if len(text) > limit:
            raise StoryStateError(f"character profile {field} must be at most {limit} characters")
        if text:
            normalized[field] = text
    return normalized
