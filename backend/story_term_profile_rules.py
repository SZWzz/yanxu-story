"""Validation rules for author-authored term profiles."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .story_state_base import StoryStateError


TERM_PROFILE_TEXT_LIMITS = {"domain": 2000, "usage_note": 2000}
TERM_PROFILE_ALIAS_LIMIT = 50
TERM_PROFILE_ALIAS_LENGTH = 160


def normalize_term_profile(profile: Any) -> dict[str, Any]:
    if not isinstance(profile, Mapping):
        raise StoryStateError("term profile must be an object")
    unknown = set(profile) - {"aliases", *TERM_PROFILE_TEXT_LIMITS}
    if unknown:
        raise StoryStateError(
            "unsupported term profile field: "
            + ", ".join(sorted(str(key) for key in unknown))
        )

    normalized: dict[str, Any] = {}
    if "aliases" in profile:
        values = profile["aliases"]
        if not isinstance(values, list):
            raise StoryStateError("term profile aliases must be a list")
        aliases: list[str] = []
        seen: set[str] = set()
        for value in values:
            if not isinstance(value, str):
                raise StoryStateError("term profile alias must be text")
            alias = " ".join(value.split())
            if not alias:
                continue
            if len(alias) > TERM_PROFILE_ALIAS_LENGTH:
                raise StoryStateError(
                    f"term profile alias must be at most {TERM_PROFILE_ALIAS_LENGTH} characters"
                )
            key = alias.casefold()
            if key in seen:
                continue
            seen.add(key)
            aliases.append(alias)
            if len(aliases) > TERM_PROFILE_ALIAS_LIMIT:
                raise StoryStateError(
                    f"term profile aliases must contain at most {TERM_PROFILE_ALIAS_LIMIT} items"
                )
        if aliases:
            normalized["aliases"] = aliases

    for field, limit in TERM_PROFILE_TEXT_LIMITS.items():
        if field not in profile:
            continue
        value = profile[field]
        if not isinstance(value, str):
            raise StoryStateError(f"term profile {field} must be text")
        text = " ".join(value.split())
        if len(text) > limit:
            raise StoryStateError(f"term profile {field} must be at most {limit} characters")
        if text:
            normalized[field] = text
    return normalized
