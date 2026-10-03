"""Story-state asset write-side repository (step 6b).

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


def add_asset(store: Any, *, record_type: str, record_id: str, role: str, media_path: str, label: str='') -> dict[str, Any]:
        """把一个已上传的图片挂到某个槽上；同一个槽重复挂就是换图，不是多一张。"""

        clean_role = store._required_text(role, "role")
        clean_path = store._required_text(media_path, "media_path")
        now = _now()
        with store._connect() as connection:
            resolved_type, resolved_id = store._resolve_scope_reference(connection, record_type, record_id)
            existing = connection.execute(
                "SELECT * FROM story_assets WHERE project_id = ? AND record_type = ? AND record_id = ?"
                " AND role = ?",
                (store.project_id, resolved_type, resolved_id, clean_role),
            ).fetchone()
            if existing is not None:
                asset_id = existing["id"]
                connection.execute(
                    "UPDATE story_assets SET media_path = ?, label = ?, updated_at = ? WHERE id = ?",
                    (clean_path, str(label or ""), now, asset_id),
                )
            else:
                asset_id = store._new_id("asset")
                connection.execute(
                    """
                    INSERT INTO story_assets (
                        id, project_id, record_type, record_id, role, media_path, label,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        asset_id, store.project_id, resolved_type, resolved_id, clean_role,
                        clean_path, str(label or ""), now, now,
                    ),
                )
            row = connection.execute("SELECT * FROM story_assets WHERE id = ?", (asset_id,)).fetchone()
        return store._asset_row(row)


def list_assets(store: Any, *, record_type: str | None=None, record_id: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        clean_type = str(record_type or "").strip() or None
        clean_id = str(record_id or "").strip() or None
        window, window_params = _pagination_window(limit, offset)
        with store._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM story_assets WHERE project_id = ?
                  AND (? IS NULL OR record_type = ?) AND (? IS NULL OR record_id = ?)
                ORDER BY created_at, id
                """ + window,
                (store.project_id, clean_type, clean_type, clean_id, clean_id, *window_params),
            ).fetchall()
        return [store._asset_row(row) for row in rows]


def remove_asset(store: Any, asset_id: str) -> dict[str, Any] | None:
        """摘掉一个槽里的图；没这一条就回 None（没图可摘不是数据事故）。"""

        clean = store._required_text(asset_id, "asset_id")
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_assets WHERE id = ? AND project_id = ?", (clean, store.project_id)
            ).fetchone()
            if row is None:
                return None
            removed = store._asset_row(row)
            connection.execute(
                "DELETE FROM story_assets WHERE id = ? AND project_id = ?", (clean, store.project_id)
            )
        return removed


def asset_count(store: Any, *, record_type: str, record_id: str) -> int:
        """只报数，不报路径：模型那一面拿到的就是这个整数。"""

        with store._connect() as connection:
            resolved_type, resolved_id = store._resolve_scope_reference(connection, record_type, record_id)
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM story_assets WHERE project_id = ? AND record_type = ?"
                " AND record_id = ?",
                (store.project_id, resolved_type, resolved_id),
            ).fetchone()
        return int(row["total"]) if row is not None else 0
