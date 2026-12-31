"""Shared Story-state vocabulary and pure helpers (step 6b).

Errors, validated enums, relation aliases and the pure value helpers live here so
per-domain repositories can import them without importing ``backend.story_state``
back.  ``story_state.py`` re-exports every name, so existing importers are
untouched.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from .schema_versions import STORY_SCHEMA_VERSION


PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


ENTITY_KINDS = {
    # AM09：`generic` 是新的**有限后台 kind**，承载项目自定义资料类型；它不由旧
    # `POST /story/entities` 自由新建（见 story_entity_kind_catalog 的 creation_mode）。
    "generic",
    "world",
    "character",
    "organization",
    "faction",
    "place",
    "location",
    "term",
    "world_rule",
    "object",
    "item",
    "event",
    "thread",
    "fact",
}


ENTITY_STATUSES = {"active", "archived", "stale"}


STORY_ENTITY_NAME_MAX_CHARS = 160


STORY_ENTITY_SUMMARY_MAX_CHARS = 20_000


STORY_QUERY_MAX_CHARS = 500


PROPOSAL_STATUSES = {"pending", "accepted", "committed", "rejected", "stale"}


RELATION_STATUSES = {"active", "ended", "rumored", "secret", "disputed", "unknown"}


RELATION_VISIBILITIES = {"public", "private", "pov-limited"}


RELATION_SOURCES = {"author", "text-explicit", "text-inferred", "ai-proposal"}


RELATION_CONFIDENCES = {"confirmed", "probable", "uncertain"}


COGNITION_STANCES = {"knows", "believes", "misbelieves", "doubts", "unaware"}


COGNITION_STANCE_ALIASES = {
    "知道": "knows",
    "相信": "believes",
    "误解": "misbelieves",
    "误会": "misbelieves",
    "怀疑": "doubts",
    "不知道": "unaware",
    "不知情": "unaware",
}


COGNITION_STANCE_EPISTEMICS = {
    "knows": "confirmed",
    "believes": "believed",
    "misbelieves": "misbelieved",
    "doubts": "doubted",
    "unaware": "unaware",
}


SCOPE_RECORD_TYPES = {
    "entity": "entities",
    "fact": "facts",
    "relationship": "relationships",
    "relationship_episode": "relationship_episodes",
    "event": "story_events",
    "thread": "threads",
    "thread_node": "story_thread_nodes",
    "chapter": "chapters",
}


COGNITION_BEARING_RECORD_TYPES = frozenset(
    {"fact", "relationship", "relationship_episode", "event", "thread", "thread_node"}
)


VISIBILITY_CARRIER_TABLES = {"relationship": "relationships"}


CHAPTER_STATUSES = {"planned", "drafting", "review", "completed", "archived"}


FACT_STATUSES = {"active", "superseded", "disputed", "archived"}


THREAD_STATUSES = {"open", "resolved", "dormant", "archived"}

THREAD_PAYOFF_PRIORITIES = ("high", "normal", "low")

THREAD_KINDS = (
    "plot",
    "mystery",
    "character_arc",
    "foreshadowing",
    "clue",
    "promise",
    "question",
)


SCHEMA_NAME = "storyide-story-state"


SCHEMA_VERSION = STORY_SCHEMA_VERSION


RELATION_TYPES = {
    "romantic": {"label": "Romantic", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "spouse": {"label": "Spouse", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "engaged": {"label": "Engaged", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "ex_spouse": {"label": "Ex-spouse", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "parent_child": {"label": "Parent / child", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("character",)},
    "siblings": {"label": "Siblings", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "friend": {"label": "Friend", "direction": "symmetric", "source_kinds": ("character",), "target_kinds": ("character",)},
    "rival": {"label": "Rival", "direction": "directed"},
    "mentor": {"label": "Mentor", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("character",)},
    "member_of": {"label": "Member of", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("organization", "faction")},
    "leader_of": {"label": "Leader of", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("organization", "faction")},
    "allied_with": {"label": "Allied with", "direction": "symmetric", "source_kinds": ("character", "organization", "faction"), "target_kinds": ("character", "organization", "faction")},
    "hostile_to": {"label": "Hostile to", "direction": "directed"},
    "informant_of": {"label": "Informant of", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("character", "organization", "faction")},
    "former_member_of": {"label": "Former member of", "direction": "directed", "source_kinds": ("character",), "target_kinds": ("organization", "faction")},
    # K02 §4.2 的最小词表增量：位置包含与"谁参与了哪件事"。目录归类**不走**这些语义类型
    # （导航在 story_catalogs / story_catalog_members 里），这两组只是故事内的多对多关系。
    "located_in": {
        "label": "Located in",
        "direction": "directed",
        "source_kinds": ("character", "place", "organization", "faction", "object", "event"),
        "target_kinds": ("place", "world"),
    },
    "contains": {
        "label": "Contains",
        "direction": "directed",
        "source_kinds": ("place", "world", "organization", "faction"),
        "target_kinds": ("character", "place", "organization", "faction", "object", "event", "world"),
    },
    "participates_in": {
        "label": "Participates in",
        "direction": "directed",
        "source_kinds": ("character", "organization", "faction", "place"),
        "target_kinds": ("event", "organization", "faction", "world"),
    },
}


RELATION_TYPE_ALIASES_BY_ID = {
    "romantic": ("恋爱", "恋爱关系", "恋人", "情侣"),
    "spouse": ("夫妻", "配偶", "夫妻关系", "夫妇"),
    "engaged": ("订婚", "订婚关系", "未婚夫妻"),
    "ex_spouse": ("前任", "前配偶", "前夫妻"),
    "parent_child": ("亲子", "亲子关系", "父子", "父女", "母子", "母女", "家长与子女"),
    "siblings": ("兄弟姐妹", "兄妹", "姐弟", "姐妹", "兄弟"),
    "friend": ("朋友", "好友", "友人"),
    "rival": ("对手", "竞争", "竞争对手"),
    "mentor": ("导师", "师徒", "师生"),
    "member_of": ("成员", "属于", "隶属", "成员属于"),
    "leader_of": ("领导", "领导者属于", "负责"),
    "allied_with": ("盟友", "同盟", "盟友关系"),
    "hostile_to": ("敌对", "敌人", "敌对关系"),
    "informant_of": ("线人", "线人关系", "情报提供者"),
    "former_member_of": ("曾属于", "前成员", "曾是成员"),
    "located_in": ("位于", "坐落于", "地处"),
    "contains": ("包含", "内含", "下辖"),
    "participates_in": ("参与", "参加", "参与事件"),
}


def _normalized_relation_key(value: Any) -> str:
    return re.sub(r"[\s_\-/]+", "", str(value or "").strip().casefold())


RELATION_TYPE_ALIASES = {
    _normalized_relation_key(alias): relation_id
    for relation_id, aliases in RELATION_TYPE_ALIASES_BY_ID.items()
    for alias in aliases
}


def canonical_relation_type(value: Any) -> str:
    """Return the stored relation ID for an ID, label, or author-facing alias."""

    raw = str(value or "").strip()
    normalized = _normalized_relation_key(raw)
    for relation_id, definition in RELATION_TYPES.items():
        if normalized in {
            _normalized_relation_key(relation_id),
            _normalized_relation_key(definition.get("label")),
        }:
            return relation_id
    mapped = RELATION_TYPE_ALIASES.get(normalized)
    if mapped in RELATION_TYPES:
        return mapped
    raise StoryStateError(f"unregistered relation type: {raw}")


class StoryStateError(ValueError):
    """Raised when a StoryIDE state operation violates a domain boundary."""


class StoryProjectNotFound(StoryStateError):
    """The requested project no longer has a catalog entry."""


class StoryRevisionError(StoryStateError):
    """A stable, typed response for missing, stale, or caller-forged row versions."""

    def __init__(self, code: str, message: str, *, status: int = 400) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.status = status


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json_value(value: Any, default: Any) -> Any:
    if value is None:
        return default
    return json.loads(value)


def _pagination_window(limit: int | None, offset: int) -> tuple[str, tuple[int, ...]]:
    """Validate the bounded story-list window and return its SQL suffix/values."""
    if limit is not None and (not isinstance(limit, int) or not 1 <= limit <= 200):
        raise StoryStateError("limit must be between 1 and 200")
    if not isinstance(offset, int) or offset < 0:
        raise StoryStateError("offset must be a non-negative integer")
    if limit is not None:
        return " LIMIT ? OFFSET ?", (limit, offset)
    if offset:
        return " LIMIT -1 OFFSET ?", (offset,)
    return "", ()
