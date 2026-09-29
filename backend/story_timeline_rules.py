"""Pure normalization and interval rules for Story timeline records.

This module has no database, filesystem, HTTP, or runtime dependencies. The
StoryStateStore facade keeps the established public names and error type while
delegating timeline interpretation to these functions.
"""

from __future__ import annotations

from typing import Any, Mapping


EPISODE_OCCURRENCES = {"occurred", "planned"}
EPISODE_ORIGINS = {"authored", "legacy"}
# Precedence and causality are independent graphs and each gets its own cycle check.
POSITION_EDGE_KINDS = {"precedence", "cause"}
THREAD_NODE_STAGES = ("plant", "progress", "payoff")
THREAD_NODE_STAGE_ALIASES = {
    "埋设": "plant",
    "埋伏": "plant",
    "推进": "progress",
    "发展": "progress",
    "兑现": "payoff",
    "回收": "payoff",
}
THREAD_NODE_STAGE_LABELS = {"plant": "埋设", "progress": "推进", "payoff": "兑现"}


class StoryTimelineRuleError(ValueError):
    """A value cannot be interpreted as a supported timeline rule."""


def interval_for_episode(
    start_position_id: Any,
    end_position_id: Any,
    ordinals: Mapping[str, float],
) -> tuple[float, float | None] | None:
    """Map an episode to a half-open ``[start, end)`` ordinal interval.

    Missing or unordered positions stay unclassified; unknown is never coerced
    to ordinal zero or used to answer an as-of query.
    """

    if not start_position_id or start_position_id not in ordinals:
        return None
    end: float | None = None
    if end_position_id:
        if end_position_id not in ordinals:
            return None
        end = ordinals[end_position_id]
    return (ordinals[start_position_id], end)


def intervals_conflict(
    left: tuple[float, float | None], right: tuple[float, float | None]
) -> bool:
    """Whether two half-open story intervals overlap."""

    a_start, a_end = left
    b_start, b_end = right
    if a_end is not None and not (b_start < a_end):
        return False
    if b_end is not None and not (a_start < b_end):
        return False
    return True


def resolve_thread_node_stage(value: Any) -> str:
    """Normalize a supported English or Chinese storyline stage label."""

    raw = str(value or "").strip()
    if raw in THREAD_NODE_STAGES:
        return raw
    mapped = THREAD_NODE_STAGE_ALIASES.get(raw) or THREAD_NODE_STAGE_ALIASES.get(raw.lower())
    if mapped:
        return mapped
    raise StoryTimelineRuleError(
        f"unsupported storyline node stage: {value} "
        f"(expected one of {', '.join(THREAD_NODE_STAGES)} or their Chinese labels)"
    )
