"""Story-state thread write-side repository (step 6b).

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
    THREAD_KINDS,
    THREAD_PAYOFF_PRIORITIES,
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


def _validate_payoff_fields(
    *,
    payoff_min_chapter: Any,
    payoff_max_chapter: Any,
    payoff_priority: Any,
    thread_kind: Any,
) -> tuple[int | None, int | None, str, str]:
    """Validate optional foreshadowing payoff window and thread classification."""

    def _chapter_bound(value: Any, field: str) -> int | None:
        if value in (None, ""):
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise StoryStateError(f"{field} must be a positive integer chapter index")
        return value

    min_ch = _chapter_bound(payoff_min_chapter, "payoff_min_chapter")
    max_ch = _chapter_bound(payoff_max_chapter, "payoff_max_chapter")
    if min_ch is not None and max_ch is not None and min_ch > max_ch:
        raise StoryStateError("payoff_min_chapter cannot exceed payoff_max_chapter")
    priority = str(payoff_priority or "normal").strip().lower()
    if priority not in THREAD_PAYOFF_PRIORITIES:
        raise StoryStateError(f"unsupported payoff_priority: {priority}")
    kind = str(thread_kind or "plot").strip().lower()
    if kind not in THREAD_KINDS:
        raise StoryStateError(f"unsupported thread_kind: {kind}")
    return min_ch, max_ch, priority, kind


def _validate_thread_metadata(metadata: Mapping[str, Any] | None) -> dict[str, Any]:
    """WP-03: 可选布尔键 ``red_herring`` / ``significance_delayed``，只做类型校验。"""

    normalized = dict(metadata or {})
    for key in ("red_herring", "significance_delayed"):
        if key in normalized and not isinstance(normalized.get(key), bool):
            raise StoryStateError(f"{key} must be a boolean")
    return normalized


def create_thread(store: Any, *, title: str, summary: str='', status: str='open', entity_ids: Iterable[str] | None=None, chapter_ids: Iterable[str] | None=None, payoff_min_chapter: int | None=None, payoff_max_chapter: int | None=None, payoff_priority: str='normal', thread_kind: str='plot', revision_id: str | None=None, source_stamp: str | None=None, metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        if revision_id is not None:
            raise StoryRevisionError(
                "revision_id_is_server_managed", "revision_id is assigned by the server"
            )
        title = store._required_text(title, "title")
        if status not in THREAD_STATUSES:
            raise StoryStateError(f"unsupported thread status: {status}")
        min_ch, max_ch, priority, kind = _validate_payoff_fields(
            payoff_min_chapter=payoff_min_chapter,
            payoff_max_chapter=payoff_max_chapter,
            payoff_priority=payoff_priority,
            thread_kind=thread_kind,
        )
        normalized_metadata = _validate_thread_metadata(metadata)
        entity_ids = store._normalize_entity_ids(entity_ids, "entity_id")
        chapter_ids = store._normalize_entity_ids(chapter_ids, "chapter_id")
        store._validate_chapter_ids(chapter_ids)
        for entity_id in entity_ids:
            store._validate_entity_reference(entity_id, "entity_id")
        revision_id = store._new_id("rev")
        thread_id = store._new_id("thread")
        now = _now()
        with store._connect() as connection:
            connection.execute(
                """
                INSERT INTO threads
                (id, project_id, title, summary, status, entity_ids_json,
                 chapter_ids_json, payoff_min_chapter, payoff_max_chapter,
                 payoff_priority, thread_kind, revision_id, source_stamp, metadata_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    thread_id, store.project_id, title, str(summary or "").strip(), status,
                    json.dumps(entity_ids, ensure_ascii=False),
                    json.dumps(chapter_ids, ensure_ascii=False),
                    min_ch, max_ch, priority, kind,
                    revision_id, source_stamp,
                    json.dumps(normalized_metadata, ensure_ascii=False), now, now,
                ),
            )
        return store.get_thread(thread_id)  # type: ignore[return-value]


def get_thread(store: Any, thread_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM threads WHERE id = ? AND project_id = ?",
                (thread_id, store.project_id),
            ).fetchone()
        return store._thread(row) if row else None


def list_threads(store: Any, *, status: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [store.project_id]
        if status:
            if status not in THREAD_STATUSES:
                raise StoryStateError(f"unsupported thread status: {status}")
            clauses.append("status = ?")
            params.append(status)
        window, window_params = _pagination_window(limit, offset)
        with store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM threads WHERE {' AND '.join(clauses)} ORDER BY updated_at, id{window}",
                (*params, *window_params),
            ).fetchall()
        return [store._thread(row) for row in rows]


def update_thread(store: Any, thread_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        """Update a story line with a required opaque revision compare-and-swap."""

        if "revision_id" in changes:
            raise StoryRevisionError(
                "revision_id_is_server_managed", "revision_id is assigned by the server"
            )
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        if not changes:
            raise StoryRevisionError("empty_patch", "PATCH must contain at least one change")

        allowed = {
            "title",
            "summary",
            "status",
            "entity_ids",
            "chapter_ids",
            "payoff_min_chapter",
            "payoff_max_chapter",
            "payoff_priority",
            "thread_kind",
            "source_stamp",
            "metadata",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported thread fields: {', '.join(sorted(unknown))}")
        current = store.get_thread(thread_id)
        if current is None:
            raise StoryStateError("thread not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the thread version is stale", status=409
            )
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the relationship row is stale", status=409
            )

        merged = {
            "title": current["title"],
            "summary": current["summary"],
            "status": current["status"],
            "entity_ids": current["entity_ids"],
            "chapter_ids": current["chapter_ids"],
            "payoff_min_chapter": current.get("payoff_min_chapter"),
            "payoff_max_chapter": current.get("payoff_max_chapter"),
            "payoff_priority": current.get("payoff_priority", "normal"),
            "thread_kind": current.get("thread_kind", "plot"),
            "source_stamp": current["source_stamp"],
            "metadata": current["metadata"],
        }
        merged.update(changes)
        title = store._required_text(merged["title"], "title")
        summary = str(merged["summary"] or "").strip()
        status = merged["status"]
        if status not in THREAD_STATUSES:
            raise StoryStateError(f"unsupported thread status: {status}")
        min_ch, max_ch, priority, kind = _validate_payoff_fields(
            payoff_min_chapter=merged["payoff_min_chapter"],
            payoff_max_chapter=merged["payoff_max_chapter"],
            payoff_priority=merged["payoff_priority"],
            thread_kind=merged["thread_kind"],
        )
        merged["metadata"] = _validate_thread_metadata(merged.get("metadata"))
        entity_ids = store._normalize_entity_ids(merged["entity_ids"], "entity_id")
        chapter_ids = store._normalize_entity_ids(merged["chapter_ids"], "chapter_id")
        store._validate_chapter_ids(chapter_ids)
        for entity_id in entity_ids:
            store._validate_entity_reference(entity_id, "entity_id")
        revision_id = store._new_id("rev")

        with store._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE threads SET title = ?, summary = ?, status = ?,
                    entity_ids_json = ?, chapter_ids_json = ?,
                    payoff_min_chapter = ?, payoff_max_chapter = ?,
                    payoff_priority = ?, thread_kind = ?,
                    revision_id = ?, source_stamp = ?,
                    metadata_json = ?,
                    updated_at = ?
                WHERE id = ? AND project_id = ?
                  AND revision_id = ?
                  AND (? IS NULL OR updated_at = ?)
                """,
                (
                    title,
                    summary,
                    status,
                    json.dumps(entity_ids, ensure_ascii=False),
                    json.dumps(chapter_ids, ensure_ascii=False),
                    min_ch,
                    max_ch,
                    priority,
                    kind,
                    revision_id,
                    merged["source_stamp"],
                    json.dumps(dict(merged.get("metadata") or {}), ensure_ascii=False),
                    _now(),
                    thread_id,
                    store.project_id,
                    expected_revision_id,
                    expected_updated_at,
                    expected_updated_at,
                ),
            )
            if cursor.rowcount != 1:
                # 读后预检挡不住"预检之后、写入之前"这一段的并发写，守卫在 SQL 这一层，
                # 没命中就是冲突 —— 不能把没写进去当成成功返回。
                raise StoryRevisionError(
                    "revision_conflict", "revision conflict: story line changed before it was saved", status=409
                )
        return store.get_thread(thread_id)  # type: ignore[return-value]


def delete_thread(store: Any, thread_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None) -> dict[str, Any]:
        """Delete one story line after a required opaque revision compare-and-swap."""
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        current = store.get_thread(thread_id)
        if current is None:
            raise StoryStateError("thread not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError("revision_conflict", "revision conflict: the thread version is stale", status=409)
        with store._connect() as connection:
            cursor = connection.execute(
                """
                DELETE FROM threads
                WHERE id = ? AND project_id = ?
                  AND revision_id = ?
                  AND (? IS NULL OR updated_at = ?)
                """,
                (
                    thread_id,
                    store.project_id,
                    expected_revision_id,
                    expected_updated_at,
                    expected_updated_at,
                ),
            )
        if cursor.rowcount != 1:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: story line changed before it was deleted", status=409
            )
        return current


def detach_entity(store: Any, entity_id: str) -> int:
    """把某实体从所有线程成员里摘掉；返回动过几条线程。

    `entity_ids` 是整列覆写：不带守卫时，作者刚加进来的成员会跟着被删的那个一起消失。
    守卫用服务端签发的 `revision_id`，并附带 `updated_at` 作第二道检查。撞车时按**新读到的
    成员表**重算，幂等且不抹人。

    可恢复删除（tombstone）与显式删除两条路共用这一份；摘掉的成员关系会被 tombstone 记下来，
    粘回时按原位置放回去（`backend/story_entry_tombstones.py#revive_tombstone`）。
    """

    detached = 0
    for thread in store.list_threads():
        if entity_id not in (thread.get("entity_ids") or []):
            continue
        row = thread
        for attempt in (1, 2):
            remaining = [item for item in row.get("entity_ids") or [] if item != entity_id]
            try:
                store.update_thread(
                    thread["id"],
                    expected_revision_id=row.get("revision_id"),
                    expected_updated_at=row.get("updated_at"),
                    entity_ids=remaining,
                )
                break
            except StoryStateError as exc:
                if "revision conflict" not in str(exc) or attempt == 2:
                    raise
                row = store.get_thread(thread["id"]) or {}
                if entity_id not in (row.get("entity_ids") or []):
                    break  # 别人已经把它摘掉了，不必再写一次
        detached += 1
    return detached


def evaluate_thread_payoff_windows(
    store: Any,
    *,
    chapter_id: str | None = None,
    current_chapter_order: int | None = None,
) -> dict[str, Any]:
    """Compute urgency windows for project threads without mutating story state."""

    sequence = store.chapter_sequence()
    order_by_id = {str(ch["id"]): idx + 1 for idx, ch in enumerate(sequence)}
    if current_chapter_order is not None:
        if isinstance(current_chapter_order, bool) or not isinstance(current_chapter_order, int) or current_chapter_order < 0:
            raise StoryStateError("current_chapter_order must be a non-negative integer")
        resolved_order = current_chapter_order
    elif chapter_id:
        if chapter_id not in order_by_id:
            if store.get_chapter(chapter_id) is None:
                raise StoryStateError("chapter not found")
            resolved_order = len(sequence)
        else:
            resolved_order = order_by_id[chapter_id]
    else:
        resolved_order = len(sequence)

    items: list[dict[str, Any]] = []
    counts = {
        "overdue": 0,
        "approaching": 0,
        "on_track": 0,
        "settled": 0,
        "unscheduled": 0,
    }
    for thread in store.list_threads():
        nodes = store.list_thread_nodes(thread["id"])
        occurred_payoff = sum(
            1 for node in nodes if node.get("stage") == "payoff" and node.get("occurrence") == "occurred"
        )
        planned_payoff = sum(
            1 for node in nodes if node.get("stage") == "payoff" and node.get("occurrence") != "occurred"
        )
        min_ch = thread.get("payoff_min_chapter")
        max_ch = thread.get("payoff_max_chapter")
        status = str(thread.get("status") or "open")
        metadata = thread.get("metadata")
        metadata = metadata if isinstance(metadata, Mapping) else {}
        is_red_herring = metadata.get("red_herring") is True
        bound_max = max_ch if max_ch is not None else min_ch
        overdue_by = 0
        if status in {"resolved", "archived"} or occurred_payoff > 0:
            urgency = "settled"
        elif is_red_herring:
            # WP-03：红鲱鱼即使超过 payoff_max_chapter 也不计入 overdue。
            urgency = "on_track"
        elif bound_max is None:
            urgency = "unscheduled"
        elif resolved_order > 0 and resolved_order > bound_max:
            urgency = "overdue"
            overdue_by = resolved_order - bound_max
        elif resolved_order > 0 and (
            (min_ch is not None and resolved_order >= min_ch)
            or (bound_max - resolved_order <= 2)
        ):
            urgency = "approaching"
        else:
            urgency = "on_track"
        counts[urgency] += 1
        items.append({
            "thread_id": thread["id"],
            "title": thread["title"],
            "status": status,
            "thread_kind": thread.get("thread_kind", "plot"),
            "payoff_priority": thread.get("payoff_priority", "normal"),
            "payoff_min_chapter": min_ch,
            "payoff_max_chapter": max_ch,
            "urgency_status": urgency,
            "overdue_by": overdue_by,
            "payoff_nodes_occurred": occurred_payoff,
            "payoff_nodes_planned": planned_payoff,
            "node_count": len(nodes),
            "red_herring": is_red_herring,
        })

    return {
        "project_id": store.project_id,
        "chapter_id": chapter_id,
        "current_chapter_order": resolved_order,
        "overdue_count": counts["overdue"],
        "approaching_count": counts["approaching"],
        "on_track_count": counts["on_track"],
        "settled_count": counts["settled"],
        "unscheduled_count": counts["unscheduled"],
        "items": items,
    }


def evaluate_thread_chronology_anomalies(store: Any) -> list[dict[str, Any]]:
    """WP-03: 取每条 thread 带有效 position_id 的 plant/payoff 最小位次。

    兑现位次早于最早埋设位次时产出 ``thread.payoff_before_plant`` finding（error）。
    """

    positions: dict[str, float] = {}
    for position in store.list_positions():
        try:
            raw = position.get("ordinal")
            if raw is None:
                continue
            positions[str(position.get("id") or "")] = float(raw)
        except (TypeError, ValueError):
            continue
    findings: list[dict[str, Any]] = []
    for thread in store.list_threads():
        nodes = store.list_thread_nodes(thread["id"])
        plant_ordinals = [
            positions[str(node.get("position_id") or "")]
            for node in nodes
            if node.get("stage") == "plant" and str(node.get("position_id") or "") in positions
        ]
        payoff_ordinals = [
            positions[str(node.get("position_id") or "")]
            for node in nodes
            if node.get("stage") == "payoff" and str(node.get("position_id") or "") in positions
        ]
        if not plant_ordinals or not payoff_ordinals:
            continue
        min_plant = min(plant_ordinals)
        min_payoff = min(payoff_ordinals)
        if min_payoff < min_plant:
            findings.append(
                {
                    "rule_id": "thread.payoff_before_plant",
                    "severity": "error",
                    "message": (
                        f"伏笔/线索【{thread.get('title')}】的兑现位次早于最早埋设位次，"
                        "请检查节点时间顺序。"
                    ),
                    "source": {
                        "thread_id": thread["id"],
                        "min_plant_ordinal": min_plant,
                        "min_payoff_ordinal": min_payoff,
                    },
                }
            )
    return findings
