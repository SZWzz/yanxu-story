"""Validation rules for author-authored faction profiles."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .story_state_base import StoryStateError


FACTION_PROFILE_LIMITS = {"stance": 2000, "goals": 2000, "influence": 2000, "methods": 2000}


def normalize_faction_profile(profile: Any) -> dict[str, str]:
    if not isinstance(profile, Mapping):
        raise StoryStateError("faction profile must be an object")
    unknown = set(profile) - set(FACTION_PROFILE_LIMITS)
    if unknown:
        raise StoryStateError(
            "unsupported faction profile field: "
            + ", ".join(sorted(str(key) for key in unknown))
        )
    normalized: dict[str, str] = {}
    for field, limit in FACTION_PROFILE_LIMITS.items():
        if field not in profile:
            continue
        value = profile[field]
        if not isinstance(value, str):
            raise StoryStateError(f"faction profile {field} must be text")
        text = " ".join(value.split())
        if len(text) > limit:
            raise StoryStateError(f"faction profile {field} must be at most {limit} characters")
        if text:
            normalized[field] = text
    return normalized
