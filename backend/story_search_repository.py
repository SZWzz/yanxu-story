"""Story-state search write-side repository (step 6b).

The store owns the connection/transaction; these functions receive it as
``store`` (duck-typed) and perform the domain reads/writes. ``story_state.py``
keeps same-signature facades, so no caller changes.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable, Iterator, Mapping, Sequence

from .story_state_base import (
    CHAPTER_STATUSES,
    COGNITION_BEARING_RECORD_TYPES,
    COGNITION_STANCES,
    COGNITION_STANCE_ALIASES,
    COGNITION_STANCE_EPISTEMICS,
    ENTITY_KINDS,
    ENTITY_STATUSES,
    FACT_STATUSES,
    PROJECT_ID_RE,
    PROPOSAL_STATUSES,
    RELATION_CONFIDENCES,
    RELATION_SOURCES,
    RELATION_STATUSES,
    RELATION_TYPES,
    RELATION_TYPE_ALIASES,
    RELATION_VISIBILITIES,
    SCOPE_RECORD_TYPES,
    SCHEMA_NAME,
    SCHEMA_VERSION,
    STORY_ENTITY_NAME_MAX_CHARS,
    STORY_ENTITY_SUMMARY_MAX_CHARS,
    STORY_QUERY_MAX_CHARS,
    THREAD_STATUSES,
    VISIBILITY_CARRIER_TABLES,
    StoryRevisionError,
    StoryStateError,
    _json_value,
    _now,
    _pagination_window,
    canonical_relation_type,
)
from .story_timeline_rules import (
    EPISODE_OCCURRENCES,
    EPISODE_ORIGINS,
    POSITION_EDGE_KINDS,
    THREAD_NODE_STAGES,
    THREAD_NODE_STAGE_ALIASES,
    THREAD_NODE_STAGE_LABELS,
    StoryTimelineRuleError,
    interval_for_episode,
    intervals_conflict,
    resolve_thread_node_stage,
)
from . import story_commit_protocol


def search_story(store: Any, query: str, *, limit: int=50, offset: int=0) -> list[dict[str, Any]]:
        """四张表按各自的顺序拼成一列命中。

        `offset` 是给"先判范围再截断"那条链往下走的：命中列是**确定顺序**（实体、章节、事实、伏线，
        各按各表的排序键），同一趟里翻页不重不漏。视角档被挡下的那条不许占掉可给那条的名额。
        """
        needle = str(query or "").strip().casefold()
        if not needle:
            return []
        if not isinstance(limit, int) or not 1 <= limit <= 200:
            raise StoryStateError("limit must be between 1 and 200")
        if not isinstance(offset, int) or offset < 0:
            raise StoryStateError("offset must be a non-negative integer")
        results: list[dict[str, Any]] = []
        for entity in store.list_entities(status=None):
            haystack = " ".join([entity["name"], entity["summary"], *entity["aliases"]]).casefold()
            if needle in haystack:
                results.append({
                    "id": entity["id"], "type": "entity", "kind": entity["kind"],
                    "label": entity["name"], "summary": entity["summary"],
                })
        for chapter in store.list_chapters():
            if needle in " ".join([chapter["title"], chapter["note_path"]]).casefold():
                results.append({
                    "id": chapter["id"], "type": "chapter", "label": chapter["title"],
                    "note_path": chapter["note_path"],
                })
        for fact in store.list_facts():
            haystack = " ".join([fact["predicate"], fact["object_value"] or "", fact["notes"]]).casefold()
            if needle in haystack:
                results.append({
                    "id": fact["id"], "type": "fact", "label": fact["predicate"],
                    "subject_entity_id": fact["subject_entity_id"],
                    "object_entity_id": fact["object_entity_id"],
                })
        for thread in store.list_threads():
            if needle in " ".join([thread["title"], thread["summary"]]).casefold():
                results.append({
                    "id": thread["id"], "type": "thread", "label": thread["title"],
                    "summary": thread["summary"],
                })
        return results[offset : offset + limit]
