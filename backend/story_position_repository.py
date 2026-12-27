"""Story-state position write-side repository (step 6b).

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


def create_position(store: Any, *, label: str, chapter_id: str | None=None, ordinal: float | None=None, calendar_label: str='', metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        """登记一个故事位置。`ordinal` 允许为空：不知道排在第几是合法答案，
        不拿章节序号或虚构日历顶上去（三条轴各归各）。"""
        text = store._required_text(label, "label")
        chapter: str | None = None
        if chapter_id is not None and str(chapter_id).strip():
            chapter = store._required_text(chapter_id, "chapter_id")
        rank: float | None = None
        if ordinal is not None:
            try:
                rank = float(ordinal)
            except (TypeError, ValueError) as exc:
                raise StoryStateError("ordinal must be a number or None") from exc
        position_id = store._new_id("pos")
        now = _now()
        with store._connect() as connection:
            if chapter is not None and connection.execute(
                "SELECT 1 FROM chapters WHERE id = ? AND project_id = ?", (chapter, store.project_id)
            ).fetchone() is None:
                raise StoryStateError(f"story position chapter reference is not in this project: {chapter}")
            connection.execute(
                """
                INSERT INTO story_positions (
                    id, project_id, label, chapter_id, ordinal, calendar_label,
                    revision_id, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, '1', ?, ?, ?)
                """,
                (
                    position_id,
                    store.project_id,
                    text,
                    chapter,
                    rank,
                    str(calendar_label or "").strip(),
                    json.dumps(dict(metadata or {}), ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return store.get_position(position_id)  # type: ignore[return-value]


def get_position(store: Any, position_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            return store._position(connection, position_id)


def update_position(
    store: Any,
    position_id: str,
    *,
    label: str | None = None,
    chapter_id: Any = ...,
    ordinal: Any = ...,
    calendar_label: str | None = None,
) -> dict[str, Any]:
        """Update a story position's label, chapter binding, explicit ordinal, or calendar label."""
        clean_id = store._required_text(position_id, "position_id")
        now = _now()
        with store._connect() as connection:
            current = store._position(connection, clean_id)
            if current is None:
                raise StoryStateError("story position not found")
            next_label = store._required_text(label, "label") if label is not None else current["label"]
            if chapter_id is ...:
                next_chapter = current["chapter_id"]
            elif chapter_id is None or str(chapter_id).strip() == "":
                next_chapter = None
            else:
                next_chapter = store._required_text(chapter_id, "chapter_id")
                if connection.execute(
                    "SELECT 1 FROM chapters WHERE id = ? AND project_id = ?",
                    (next_chapter, store.project_id),
                ).fetchone() is None:
                    raise StoryStateError(f"story position chapter reference is not in this project: {next_chapter}")
            if ordinal is ...:
                next_ordinal = current["ordinal"]
            elif ordinal is None or ordinal == "":
                next_ordinal = None
            else:
                try:
                    next_ordinal = float(ordinal)
                except (TypeError, ValueError) as exc:
                    raise StoryStateError("ordinal must be a number or None") from exc
            next_calendar = (
                str(calendar_label).strip()
                if calendar_label is not None
                else current["calendar_label"]
            )
            try:
                next_rev = str(int(current["revision_id"]) + 1)
            except (TypeError, ValueError):
                next_rev = "2"
            connection.execute(
                """
                UPDATE story_positions
                   SET label = ?, chapter_id = ?, ordinal = ?, calendar_label = ?,
                       revision_id = ?, updated_at = ?
                 WHERE id = ? AND project_id = ?
                """,
                (next_label, next_chapter, next_ordinal, next_calendar, next_rev, now, clean_id, store.project_id),
            )
        return store.get_position(clean_id)  # type: ignore[return-value]


def list_positions(store: Any, *, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        window, window_params = _pagination_window(limit, offset)
        with store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_positions WHERE project_id = ?"
                " ORDER BY (ordinal IS NULL), ordinal, id" + window,
                (store.project_id, *window_params),
            ).fetchall()
        return [store._position_row(row) for row in rows]


def add_position_precedence(store: Any, *, before_position_id: str, after_position_id: str, note: str='') -> dict[str, Any]:
        """"A 早于 B"：先后边是显式约束，成环要拒（§4.2）。"""
        return store._add_position_edge(
            kind="precedence",
            from_position_id=before_position_id,
            to_position_id=after_position_id,
            note=note,
        )


def add_position_cause(store: Any, *, source_position_id: str, target_position_id: str, note: str='') -> dict[str, Any]:
        """"A 导致 B"：与先后边分开存、各自查环 —— 早于不等于导致。"""
        return store._add_position_edge(
            kind="cause",
            from_position_id=source_position_id,
            to_position_id=target_position_id,
            note=note,
        )


def position_order(store: Any, position_id: str) -> dict[str, Any]:
        """一个位置的显式故事顺序，返回**传递闭包**而不是直接邻居：
        作者问"这件事之前发生过什么"，要的是一条链上的全部。"""
        clean = store._required_text(position_id, "position_id")
        with store._connect() as connection:
            current = store._position(connection, clean)
            if current is None:
                raise StoryStateError("story position not found")
            return {
                "position": current,
                "before": store._load_positions(
                    connection,
                    store._connected(connection, kind="precedence", start=clean, direction="in"),
                ),
                "after": store._load_positions(
                    connection,
                    store._connected(connection, kind="precedence", start=clean, direction="out"),
                ),
                "causes": store._load_positions(
                    connection,
                    store._connected(connection, kind="cause", start=clean, direction="out"),
                ),
            }
