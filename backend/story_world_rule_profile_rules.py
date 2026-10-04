"""Validation rules for author-authored structured world-rule profiles."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .story_state_base import StoryStateError


WORLD_RULE_PROFILE_LIMITS = {
    "scope": 2000,
    "conditions": 2000,
    "effect": 2000,
    "limits_exceptions": 2000,
}


def normalize_world_rule_profile(profile: Any) -> dict[str, str]:
    """Return non-empty world-rule profile text, rejecting unknown or non-text fields."""

    if not isinstance(profile, Mapping):
        raise StoryStateError("world rule profile must be an object")
    unknown = set(profile) - set(WORLD_RULE_PROFILE_LIMITS)
    if unknown:
        raise StoryStateError(
            "unsupported world rule profile field: "
            + ", ".join(sorted(str(key) for key in unknown))
        )

    normalized: dict[str, str] = {}
    for field, limit in WORLD_RULE_PROFILE_LIMITS.items():
        if field not in profile:
            continue
        value = profile[field]
        if not isinstance(value, str):
            raise StoryStateError(f"world rule profile {field} must be text")
        text = " ".join(value.split())
        if len(text) > limit:
            raise StoryStateError(f"world rule profile {field} must be at most {limit} characters")
        if text:
            normalized[field] = text
    return normalized
