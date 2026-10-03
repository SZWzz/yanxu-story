"""Story-state visibility write-side repository (step 6b).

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


def add_visibility_grant(store: Any, *, record_type: str, record_id: str, entity_id: str) -> dict[str, Any]:
        """把一条 `pov-limited` 资料点名给某个人物 —— DEC-007 里那份"显式名单"的一项。

        只有**断言类**记录能进名单：`entity` / `chapter` 是载体，给它们点名等于要求作者
        为每个名词各写一份"谁能看见他存在"（与 `COGNITION_BEARING_RECORD_TYPES` 同一句理由）。
        重复点名同一个人不产生第二行 —— 许可的身份是 (记录, 人物)，不是"第几次点"。
        """

        clean_entity = store._required_text(entity_id, "entity_id")
        now = _now()
        with store._connect() as connection:
            resolved_type, resolved_id = store._resolve_scope_reference(connection, record_type, record_id)
            if resolved_type not in COGNITION_BEARING_RECORD_TYPES:
                raise StoryStateError(
                    f"{resolved_type} is not a judgement-bearing record, so a POV grant list has nothing to gate"
                )
            if connection.execute(
                "SELECT 1 FROM entities WHERE id = ? AND project_id = ?", (clean_entity, store.project_id)
            ).fetchone() is None:
                raise StoryStateError(f"POV grant entity is not in this project: {clean_entity}")
            existing = connection.execute(
                "SELECT * FROM story_visibility_grants WHERE project_id = ? AND record_type = ?"
                " AND record_id = ? AND entity_id = ?",
                (store.project_id, resolved_type, resolved_id, clean_entity),
            ).fetchone()
            if existing is not None:
                return store._visibility_grant_row(existing)
            grant_id = store._new_id("grant")
            connection.execute(
                """
                INSERT INTO story_visibility_grants (
                    id, project_id, record_type, record_id, entity_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (grant_id, store.project_id, resolved_type, resolved_id, clean_entity, now, now),
            )
            row = connection.execute(
                "SELECT * FROM story_visibility_grants WHERE id = ?", (grant_id,)
            ).fetchone()
        return store._visibility_grant_row(row)


def list_visibility_grants(store: Any, *, record_type: str | None=None, record_id: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        clean_type = str(record_type or "").strip() or None
        clean_id = str(record_id or "").strip() or None
        window, window_params = _pagination_window(limit, offset)
        with store._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM story_visibility_grants WHERE project_id = ?
                  AND (? IS NULL OR record_type = ?) AND (? IS NULL OR record_id = ?)
                ORDER BY created_at, id
                """ + window,
                (store.project_id, clean_type, clean_type, clean_id, clean_id, *window_params),
            ).fetchall()
        return [store._visibility_grant_row(row) for row in rows]


def remove_visibility_grant(store: Any, grant_id: str) -> dict[str, Any] | None:
        """撤回一次点名；没这一条就回 None —— 撤回一个不存在的许可不是数据事故。"""

        clean = store._required_text(grant_id, "grant_id")
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_visibility_grants WHERE id = ? AND project_id = ?",
                (clean, store.project_id),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                "DELETE FROM story_visibility_grants WHERE id = ? AND project_id = ?",
                (clean, store.project_id),
            )
        return store._visibility_grant_row(row)
