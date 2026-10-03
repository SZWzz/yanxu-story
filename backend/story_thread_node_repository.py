"""Story-state thread_node write-side repository (step 6b).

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


def add_thread_node(store: Any, thread_id: str, *, stage: str, event_id: str | None=None, position_id: str | None=None, occurrence: str | None=None, note: str='', evidence: Iterable[Mapping[str, Any]] | None=None, metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        """给一条故事线挂一个节点（埋设 / 推进 / 兑现）。

        `occurrence` 不给时**跟随所连事件**的存否状态；给了而与事件不一致则拒 ——
        把计划中的事件登记成"已发生的兑现"就是编造，悄悄改成作者没要的那一档也一样。
        """
        clean_thread = store._required_text(thread_id, "thread_id")
        resolved_stage = store._resolve_thread_node_stage(stage)
        event: str | None = None
        if event_id is not None and str(event_id).strip():
            event = store._required_text(event_id, "event_id")
        position: str | None = None
        if position_id is not None and str(position_id).strip():
            position = store._required_text(position_id, "position_id")
        if occurrence is not None and occurrence not in EPISODE_OCCURRENCES:
            raise StoryStateError(f"unsupported storyline node occurrence: {occurrence}")
        node_id = store._new_id("node")
        now = _now()
        with store._connect() as connection:
            if store._thread_row(connection, clean_thread) is None:
                raise StoryStateError("thread not found")
            if position is not None and store._position(connection, position) is None:
                raise StoryStateError(f"storyline node position reference is not in this project: {position}")
            linked_event: dict[str, Any] | None = None
            if event is not None:
                linked_event = store._event(connection, event)
                if linked_event is None:
                    raise StoryStateError(f"storyline node event reference is not in this project: {event}")
            resolved_occurrence = str(occurrence or (linked_event or {}).get("occurrence") or "occurred")
            if linked_event is not None and occurrence is not None and occurrence != linked_event["occurrence"]:
                raise StoryStateError(
                    f"storyline node cannot claim a {linked_event['occurrence']} event as {occurrence}: "
                    "a planned event is not something that already happened"
                )
            connection.execute(
                """
                INSERT INTO story_thread_nodes (
                    id, project_id, thread_id, stage, event_id, position_id, occurrence,
                    note, evidence_json, metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '1', ?, ?)
                """,
                (
                    node_id,
                    store.project_id,
                    clean_thread,
                    resolved_stage,
                    event,
                    position,
                    resolved_occurrence,
                    str(note or "").strip(),
                    json.dumps(list(evidence or []), ensure_ascii=False),
                    json.dumps(dict(metadata or {}), ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return store.get_thread_node(node_id)  # type: ignore[return-value]


def get_thread_node(store: Any, node_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_thread_nodes WHERE id = ? AND project_id = ?", (node_id, store.project_id)
            ).fetchone()
        return store._node_row(row) if row is not None else None


def list_thread_nodes(store: Any, thread_id: str, *, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        with store._connect() as connection:
            return store._node_rows(
                connection,
                store._required_text(thread_id, "thread_id"),
                limit=limit,
                offset=offset,
            )


def update_thread_node(store: Any, node_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        """Author-edit a storyline node with revision CAS and event-state validation."""
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
        if not isinstance(expected_updated_at, str) or not expected_updated_at.strip():
            raise StoryRevisionError("expected_updated_at_required", "expected_updated_at is required")
        allowed = {"stage", "event_id", "position_id", "occurrence", "note", "evidence", "metadata"}
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported storyline node fields: {', '.join(sorted(unknown))}")
        if not changes:
            raise StoryRevisionError("empty_patch", "PATCH must contain at least one change")

        clean_id = store._required_text(node_id, "node_id")
        with store.transaction(immediate=True):
            with store._connect() as connection:
                raw = connection.execute(
                    "SELECT * FROM story_thread_nodes WHERE id = ? AND project_id = ?",
                    (clean_id, store.project_id),
                ).fetchone()
                if raw is None:
                    raise StoryStateError("storyline node not found")
                current = store._node_row(raw)
                if expected_revision_id != current["revision_id"] or expected_updated_at != current["updated_at"]:
                    raise StoryRevisionError("revision_conflict", "revision conflict: storyline node is stale", status=409)

                merged = {
                    "stage": current["stage"],
                    "event_id": current["event_id"],
                    "position_id": current["position_id"],
                    "occurrence": current["occurrence"],
                    "note": current["note"],
                    "evidence": current["evidence"],
                    "metadata": current["metadata"],
                }
                merged.update(changes)
                stage = store._resolve_thread_node_stage(str(merged["stage"] or ""))
                event_id = store._required_text(merged["event_id"], "event_id") if merged["event_id"] else None
                position_id = store._required_text(merged["position_id"], "position_id") if merged["position_id"] else None
                occurrence = str(merged["occurrence"] or "")
                if occurrence not in EPISODE_OCCURRENCES:
                    raise StoryStateError(f"unsupported storyline node occurrence: {occurrence}")
                note = str(merged["note"] or "").strip()
                evidence = list(merged["evidence"] or [])
                metadata = dict(merged["metadata"] or {})

                with store._connect() as connection:
                    if position_id is not None and store._position(connection, position_id) is None:
                        raise StoryStateError(f"storyline node position reference is not in this project: {position_id}")
                    linked_event = store._event(connection, event_id) if event_id is not None else None
                    if event_id is not None and linked_event is None:
                        raise StoryStateError(f"storyline node event reference is not in this project: {event_id}")
                    if linked_event is not None:
                        if "event_id" in changes and "occurrence" not in changes:
                            occurrence = linked_event["occurrence"]
                        if occurrence != linked_event["occurrence"]:
                            raise StoryStateError(
                                f"storyline node cannot claim a {linked_event['occurrence']} event as {occurrence}"
                            )
                    now = _now()
                    revision_id = store._new_id("rev")
                    cursor = connection.execute(
                        """
                        UPDATE story_thread_nodes
                        SET stage = ?, event_id = ?, position_id = ?, occurrence = ?, note = ?,
                            evidence_json = ?, metadata_json = ?, revision_id = ?, updated_at = ?
                        WHERE id = ? AND project_id = ? AND revision_id = ? AND updated_at = ?
                        """,
                        (
                            stage, event_id, position_id, occurrence, note,
                            json.dumps(evidence, ensure_ascii=False), json.dumps(metadata, ensure_ascii=False),
                            revision_id, now, clean_id, store.project_id, expected_revision_id, expected_updated_at,
                        ),
                    )
                    if cursor.rowcount != 1:
                        raise StoryRevisionError(
                            "revision_conflict", "revision conflict: storyline node changed before it was saved", status=409
                        )
        return store.get_thread_node(clean_id)  # type: ignore[return-value]


def remove_thread_node(store: Any, node_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None) -> dict[str, Any]:
        clean = store._required_text(node_id, "node_id")
        if (expected_revision_id is None) != (expected_updated_at is None):
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id and expected_updated_at must be provided together"
            )
        with store.transaction(immediate=True):
            with store._connect() as connection:
                row = connection.execute(
                    "SELECT * FROM story_thread_nodes WHERE id = ? AND project_id = ?", (clean, store.project_id)
                ).fetchone()
                if row is None:
                    raise StoryStateError("storyline node not found")
                removed = store._node_row(row)
                if expected_revision_id is not None and (
                    expected_revision_id != removed["revision_id"] or expected_updated_at != removed["updated_at"]
                ):
                    raise StoryRevisionError("revision_conflict", "revision conflict: storyline node is stale", status=409)
                cursor = connection.execute(
                    """
                    DELETE FROM story_thread_nodes
                    WHERE id = ? AND project_id = ?
                      AND (? IS NULL OR revision_id = ?)
                      AND (? IS NULL OR updated_at = ?)
                    """,
                    (clean, store.project_id, expected_revision_id, expected_revision_id, expected_updated_at, expected_updated_at),
                )
                if cursor.rowcount != 1:
                    raise StoryRevisionError(
                        "revision_conflict", "revision conflict: storyline node changed before it was removed", status=409
                    )
        return removed


def thread_roadmap(store: Any, thread_id: str) -> dict[str, Any]:
        """这条线走到哪一格了：三档各自有哪些节点、还缺哪几档。"""
        clean = store._required_text(thread_id, "thread_id")
        with store._connect() as connection:
            if store._thread_row(connection, clean) is None:
                raise StoryStateError("thread not found")
            nodes = store._node_rows(connection, clean)
        stages: dict[str, list[str]] = {stage: [] for stage in THREAD_NODE_STAGES}
        for node in nodes:
            stages[node["stage"]].append(node["id"])
        return {
            "thread_id": clean,
            "nodes": nodes,
            "stages": stages,
            "missing_stages": sorted(stage for stage, ids in stages.items() if not ids),
            "labels": dict(THREAD_NODE_STAGE_LABELS),
        }


def thread_progress_at(store: Any, thread_id: str, *, at_position_id: str, only_occurred: bool=False) -> dict[str, Any]:
        """问到某个故事位置，这条线已经推进到哪几档。

        没有时点（或时点没排序号）的节点进 `unranked` 单独报，**不顶替**这一答；
        被 `only_occurred` 挡下的计划节点进 `deferred`，让作者看得见"这里有但还没发生"。
        """
        clean_thread = store._required_text(thread_id, "thread_id")
        clean_position = store._required_text(at_position_id, "at_position_id")
        with store._connect() as connection:
            if store._thread_row(connection, clean_thread) is None:
                raise StoryStateError("thread not found")
            target = store._position(connection, clean_position)
            if target is None:
                raise StoryStateError("story position not found")
            nodes = store._node_rows(connection, clean_thread)
            ordinals = store._ordinals(
                connection, [clean_position, *(node["position_id"] for node in nodes)]
            )
        reached: list[dict[str, Any]] = []
        unranked: list[str] = []
        deferred: list[str] = []
        if target["ordinal"] is None:
            return {
                "thread_id": clean_thread,
                "at_position_id": clean_position,
                "status": "unknown",
                "reason": "position has no story order",
                "reached": [],
                "stages_present": [],
                "unranked": [node["id"] for node in nodes],
                "deferred": [],
            }
        rank = float(target["ordinal"])
        for node in nodes:
            node_rank = ordinals.get(str(node["position_id"] or ""))
            if node_rank is None:
                unranked.append(node["id"])
                continue
            if node_rank > rank:
                continue
            if only_occurred and node["occurrence"] != "occurred":
                deferred.append(node["id"])
                continue
            reached.append(node)
        return {
            "thread_id": clean_thread,
            "at_position_id": clean_position,
            "status": "answered" if reached else "unknown",
            "reason": "" if reached else "no occurred node covers this position",
            "reached": reached,
            "stages_present": sorted({node["stage"] for node in reached}),
            "unranked": unranked,
            "deferred": deferred,
        }
