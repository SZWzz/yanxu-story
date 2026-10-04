"""Validation rules for author-authored organization profiles."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .story_state_base import StoryStateError


ORGANIZATION_PROFILE_LIMITS = {
    "purpose": 2000,
    "structure": 2000,
    "operations": 2000,
}


def normalize_organization_profile(profile: Any) -> dict[str, str]:
    """Return normalized organization text, rejecting fields owned by relationships."""

    if not isinstance(profile, Mapping):
        raise StoryStateError("organization profile must be an object")
    unknown = set(profile) - set(ORGANIZATION_PROFILE_LIMITS)
    if unknown:
        raise StoryStateError(
            "unsupported organization profile field: "
            + ", ".join(sorted(str(key) for key in unknown))
        )

    normalized: dict[str, str] = {}
    for field, limit in ORGANIZATION_PROFILE_LIMITS.items():
        if field not in profile:
            continue
        value = profile[field]
        if not isinstance(value, str):
            raise StoryStateError(f"organization profile {field} must be text")
        text = " ".join(value.split())
        if len(text) > limit:
            raise StoryStateError(f"organization profile {field} must be at most {limit} characters")
        if text:
            normalized[field] = text
    return normalized
