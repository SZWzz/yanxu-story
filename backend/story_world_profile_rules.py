"""Validation rules for author-authored structured world profiles."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .story_state_base import StoryStateError


WORLD_PROFILE_LIMITS = {
    "era_context": 2000,
    "geography": 2000,
    "society": 2000,
}


def normalize_world_profile(profile: Any) -> dict[str, str]:
    """Return non-empty world profile text, rejecting unknown or non-text fields."""

    if not isinstance(profile, Mapping):
        raise StoryStateError("world profile must be an object")
    unknown = set(profile) - set(WORLD_PROFILE_LIMITS)
    if unknown:
        raise StoryStateError(
            "unsupported world profile field: "
            + ", ".join(sorted(str(key) for key in unknown))
        )

    normalized: dict[str, str] = {}
    for field, limit in WORLD_PROFILE_LIMITS.items():
        if field not in profile:
            continue
        value = profile[field]
        if not isinstance(value, str):
            raise StoryStateError(f"world profile {field} must be text")
        text = " ".join(value.split())
        if len(text) > limit:
            raise StoryStateError(f"world profile {field} must be at most {limit} characters")
        if text:
            normalized[field] = text
    return normalized
