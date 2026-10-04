"""Validation rules for author-authored place profiles."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .story_state_base import StoryStateError


PLACE_PROFILE_LIMITS = {
    "place_type": 2000,
    "environment": 2000,
    "notable_features": 2000,
    "access_limits": 2000,
}


def normalize_place_profile(profile: Any) -> dict[str, str]:
    if not isinstance(profile, Mapping):
        raise StoryStateError("place profile must be an object")
    unknown = set(profile) - set(PLACE_PROFILE_LIMITS)
    if unknown:
        raise StoryStateError(
            "unsupported place profile field: "
            + ", ".join(sorted(str(key) for key in unknown))
        )
    normalized: dict[str, str] = {}
    for field, limit in PLACE_PROFILE_LIMITS.items():
        if field not in profile:
            continue
        value = profile[field]
        if not isinstance(value, str):
            raise StoryStateError(f"place profile {field} must be text")
        text = " ".join(value.split())
        if len(text) > limit:
            raise StoryStateError(f"place profile {field} must be at most {limit} characters")
        if text:
            normalized[field] = text
    return normalized
