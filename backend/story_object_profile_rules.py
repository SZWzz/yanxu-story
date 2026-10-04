"""Validation rules for author-authored object profiles."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .story_state_base import StoryStateError


OBJECT_PROFILE_LIMITS = {
    "category": 2000,
    "appearance_material": 2000,
    "function": 2000,
    "limits_cost": 2000,
}


def normalize_object_profile(profile: Any) -> dict[str, str]:
    if not isinstance(profile, Mapping):
        raise StoryStateError("object profile must be an object")
    unknown = set(profile) - set(OBJECT_PROFILE_LIMITS)
    if unknown:
        raise StoryStateError(
            "unsupported object profile field: "
            + ", ".join(sorted(str(key) for key in unknown))
        )
    normalized: dict[str, str] = {}
    for field, limit in OBJECT_PROFILE_LIMITS.items():
        if field not in profile:
            continue
        value = profile[field]
        if not isinstance(value, str):
            raise StoryStateError(f"object profile {field} must be text")
        text = " ".join(value.split())
        if len(text) > limit:
            raise StoryStateError(f"object profile {field} must be at most {limit} characters")
        if text:
            normalized[field] = text
    return normalized
