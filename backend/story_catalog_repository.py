"""Story-state catalog write-side repository (step 6b).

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


def create_catalog(store: Any, *, name: str, parent_id: str | None=None, position: int | None=None, metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        title = store._required_text(name, "name")
        with store._connect() as connection:
            parent: str | None = None
            if parent_id is not None and str(parent_id).strip():
                parent = store._required_text(parent_id, "parent_id")
                if store._catalog(connection, parent) is None:
                    raise StoryStateError("parent catalog not found in this project")
            resolved_position = (
                int(position)
                if position is not None
                else int(
                    connection.execute(
                        "SELECT COALESCE(MAX(position), 0) + 1 FROM story_catalogs"
                        " WHERE project_id = ? AND parent_id IS ?",
                        (store.project_id, parent),
                    ).fetchone()[0]
                )
            )
            catalog_id = store._new_id("cat")
            now = _now()
            connection.execute(
                """
                INSERT INTO story_catalogs (
                    id, project_id, parent_id, name, position, revision_id, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, '1', ?, ?, ?)
                """,
                (
                    catalog_id,
                    store.project_id,
                    parent,
                    title,
                    resolved_position,
                    json.dumps(dict(metadata or {}), ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return store.get_catalog(catalog_id)  # type: ignore[return-value]


def get_catalog(store: Any, catalog_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            return store._catalog(connection, catalog_id)


def list_catalogs(store: Any, *, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        window, window_params = _pagination_window(limit, offset)
        with store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_catalogs WHERE project_id = ? ORDER BY position, id" + window,
                (store.project_id, *window_params),
            ).fetchall()
        return [store._catalog_row(row) for row in rows]


def move_catalog(store: Any, catalog_id: str, *, parent_id: str | None, position: int | None=None, expected_revision_id: str | None=None) -> dict[str, Any]:
        """重新挂父。目录层级**必须无环**（计划 §4.2：目录/层级包含拒绝环）。"""
        with store._connect() as connection:
            current = store._catalog(connection, catalog_id)
            if current is None:
                raise StoryStateError("catalog not found")
            if expected_revision_id is not None and expected_revision_id != current["revision_id"]:
                raise StoryStateError(
                    f"revision conflict: expected {expected_revision_id}, current {current['revision_id']}"
                )
            target_parent: str | None = None
            if parent_id is not None and str(parent_id).strip():
                target_parent = store._required_text(parent_id, "parent_id")
                if store._catalog(connection, target_parent) is None:
                    raise StoryStateError("parent catalog not found in this project")
                # 从新父亲往上走：撞上自己（或自己的子孙）就是成环
                walker: str | None = target_parent
                seen: set[str] = set()
                while walker is not None:
                    if walker == catalog_id:
                        raise StoryStateError("catalog cycle refused: a catalog cannot nest under itself")
                    if walker in seen:
                        raise StoryStateError("catalog cycle refused: the existing parent chain already loops")
                    seen.add(walker)
                    ancestor = store._catalog(connection, walker)
                    if ancestor is None:
                        raise StoryStateError("catalog cycle check stopped at a missing catalog")
                    walker = ancestor["parent_id"]
            cursor = connection.execute(
                """
                UPDATE story_catalogs SET parent_id = ?, position = ?, revision_id = ?, updated_at = ?
                WHERE id = ? AND project_id = ?
                  AND (? IS NULL OR revision_id = ?)
                """,
                (
                    target_parent,
                    int(position) if position is not None else current["position"],
                    store._next_catalog_revision(current["revision_id"]),
                    _now(),
                    catalog_id,
                    store.project_id,
                    expected_revision_id,
                    expected_revision_id,
                ),
            )
            if cursor.rowcount != 1:
                raise StoryStateError("revision conflict: catalog changed before it was moved")
        return store.get_catalog(catalog_id)  # type: ignore[return-value]


def delete_catalog(store: Any, catalog_id: str, *, expected_revision_id: str | None=None) -> dict[str, Any]:
        """删目录就是删导航投影：子目录、成员引用都还在权威侧，绝不级联删记录。"""
        with store._connect() as connection:
            current = store._catalog(connection, catalog_id)
            if current is None:
                raise StoryStateError("catalog not found")
            if expected_revision_id is not None and expected_revision_id != current["revision_id"]:
                raise StoryStateError(
                    f"revision conflict: expected {expected_revision_id}, current {current['revision_id']}"
                )
            children = int(
                connection.execute(
                    "SELECT COUNT(*) FROM story_catalogs WHERE project_id = ? AND parent_id = ?",
                    (store.project_id, catalog_id),
                ).fetchone()[0]
            )
            members = int(
                connection.execute(
                    "SELECT COUNT(*) FROM story_catalog_members WHERE project_id = ? AND catalog_id = ?",
                    (store.project_id, catalog_id),
                ).fetchone()[0]
            )
            if children or members:
                raise StoryStateError(
                    f"catalog still holds {children} sub-catalog(s) and {members} navigation reference(s); "
                    "move them elsewhere before deleting the catalog"
                )
            cursor = connection.execute(
                "DELETE FROM story_catalogs WHERE id = ? AND project_id = ? AND (? IS NULL OR revision_id = ?)",
                (catalog_id, store.project_id, expected_revision_id, expected_revision_id),
            )
            if cursor.rowcount != 1:
                raise StoryStateError("revision conflict: catalog changed before it was deleted")
        return current


def add_catalog_member(store: Any, catalog_id: str, *, record_type: str, record_id: str, position: int | None=None) -> dict[str, Any]:
        """挂一条导航引用。同一 (目录, 类型, 记录) 重复挂不产生第二行（迁移可重跑）。"""
        clean_type = store._required_text(record_type, "record_type").lower()
        with store._connect() as connection:
            catalog = store._catalog(connection, catalog_id)
            if catalog is None:
                raise StoryStateError("catalog not found in this project")
            store._resolve_navigation_reference(connection, clean_type, record_id)
            existing = connection.execute(
                "SELECT * FROM story_catalog_members WHERE catalog_id = ? AND record_type = ? AND record_id = ?",
                (catalog_id, clean_type, record_id.strip()),
            ).fetchone()
            if existing is not None:
                return store._member_row(existing)
            resolved_position = (
                int(position)
                if position is not None
                else int(
                    connection.execute(
                        "SELECT COALESCE(MAX(position), 0) + 1 FROM story_catalog_members WHERE catalog_id = ?",
                        (catalog_id,),
                    ).fetchone()[0]
                )
            )
            member_id = store._new_id("catm")
            now = _now()
            connection.execute(
                """
                INSERT INTO story_catalog_members (
                    id, project_id, catalog_id, record_type, record_id, position, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (member_id, store.project_id, catalog_id, clean_type, record_id.strip(), resolved_position, now, now),
            )
            row = connection.execute(
                "SELECT * FROM story_catalog_members WHERE id = ?", (member_id,)
            ).fetchone()
        return store._member_row(row)  # type: ignore[arg-type]


def list_catalog_members(store: Any, catalog_id: str, *, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        window, window_params = _pagination_window(limit, offset)
        with store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_catalog_members WHERE project_id = ? AND catalog_id = ? ORDER BY position, id" + window,
                (store.project_id, catalog_id, *window_params),
            ).fetchall()
        return [store._member_row(row) for row in rows]


def move_catalog_member(store: Any, member_id: str, *, target_catalog_id: str, position: int | None=None) -> dict[str, Any]:
        """把引用挪到另一个目录下 —— 只动投影，权威行与 relationships 都不碰。"""
        with store._connect() as connection:
            member = connection.execute(
                "SELECT * FROM story_catalog_members WHERE id = ? AND project_id = ?", (member_id, store.project_id)
            ).fetchone()
            if member is None:
                raise StoryStateError("navigation reference not found")
            target = store._catalog(connection, target_catalog_id)
            if target is None:
                raise StoryStateError("target catalog not found in this project")
            clash = connection.execute(
                "SELECT id FROM story_catalog_members WHERE catalog_id = ? AND record_type = ? AND record_id = ?",
                (target_catalog_id, member["record_type"], member["record_id"]),
            ).fetchone()
            if clash is not None and clash["id"] != member_id:
                raise StoryStateError("target catalog already holds this navigation reference")
            cursor = connection.execute(
                """
                UPDATE story_catalog_members SET catalog_id = ?, position = ?, updated_at = ?
                WHERE id = ? AND project_id = ?
                """,
                (
                    target_catalog_id,
                    int(position) if position is not None else int(member["position"]),
                    _now(),
                    member_id,
                    store.project_id,
                ),
            )
            if cursor.rowcount != 1:
                raise StoryStateError("navigation reference changed before it was moved")
            row = connection.execute("SELECT * FROM story_catalog_members WHERE id = ?", (member_id,)).fetchone()
        return store._member_row(row)  # type: ignore[arg-type]


def remove_catalog_member(store: Any, member_id: str) -> dict[str, Any]:
        """删导航引用：权威记录必须原样留着。"""
        with store._connect() as connection:
            member = connection.execute(
                "SELECT * FROM story_catalog_members WHERE id = ? AND project_id = ?", (member_id, store.project_id)
            ).fetchone()
            if member is None:
                raise StoryStateError("navigation reference not found")
            removed = store._member_row(member)
            connection.execute(
                "DELETE FROM story_catalog_members WHERE id = ? AND project_id = ?", (member_id, store.project_id)
            )
        return removed
