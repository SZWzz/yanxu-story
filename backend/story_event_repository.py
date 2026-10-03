"""Story-state event write-side repository (step 6b).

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


def create_event(store: Any, *, title: str, summary: str='', position_id: str | None=None, occurrence: str='occurred', evidence: Iterable[Mapping[str, Any]] | None=None, metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        """一条事件记录。多条故事线可以各挂一个节点指回**同一条**事件，而不是各抄一份。

        `position_id` 允许为空：事件已经写下但还没定发生在哪一幕是常态，空就是空。
        """
        text = store._required_text(title, "title")
        position: str | None = None
        if position_id is not None and str(position_id).strip():
            position = store._required_text(position_id, "position_id")
        if occurrence not in EPISODE_OCCURRENCES:
            raise StoryStateError(f"unsupported event occurrence: {occurrence}")
        event_id = store._new_id("evt")
        now = _now()
        with store._connect() as connection:
            if position is not None and store._position(connection, position) is None:
                raise StoryStateError(f"event position reference is not in this project: {position}")
            connection.execute(
                """
                INSERT INTO story_events (
                    id, project_id, title, summary, position_id, occurrence,
                    evidence_json, metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '1', ?, ?)
                """,
                (
                    event_id,
                    store.project_id,
                    text,
                    str(summary or "").strip(),
                    position,
                    occurrence,
                    json.dumps(list(evidence or []), ensure_ascii=False),
                    json.dumps(dict(metadata or {}), ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return store.get_event(event_id)  # type: ignore[return-value]


def update_event(store: Any, event_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        """Author-edit one event with a required revision CAS.

        Nodes that point at this event inherit its occurred/planned state. Changing the
        event must rotate those node revisions in the same transaction so a planned
        event cannot remain presented as an occurred payoff (or the reverse).
        """
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
        allowed = {"title", "summary", "position_id", "occurrence", "evidence", "metadata"}
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported event fields: {', '.join(sorted(unknown))}")
        if not changes:
            raise StoryRevisionError("empty_patch", "PATCH must contain at least one change")

        clean_id = store._required_text(event_id, "event_id")
        with store.transaction(immediate=True):
            current = store.get_event(clean_id)
            if current is None:
                raise StoryStateError("story event not found")
            if expected_revision_id != current["revision_id"]:
                raise StoryRevisionError("revision_conflict", "revision conflict: event version is stale", status=409)
            if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
                raise StoryRevisionError("revision_conflict", "revision conflict: event row is stale", status=409)

            merged = {
                "title": current["title"],
                "summary": current["summary"],
                "position_id": current["position_id"],
                "occurrence": current["occurrence"],
                "evidence": current["evidence"],
                "metadata": current["metadata"],
            }
            merged.update(changes)
            title = store._required_text(merged["title"], "title")
            summary = str(merged["summary"] or "").strip()
            position_id = store._required_text(merged["position_id"], "position_id") if merged["position_id"] else None
            occurrence = str(merged["occurrence"] or "")
            if occurrence not in EPISODE_OCCURRENCES:
                raise StoryStateError(f"unsupported event occurrence: {occurrence}")
            evidence = list(merged["evidence"] or [])
            metadata = dict(merged["metadata"] or {})

            now = _now()
            revision_id = store._new_id("rev")
            with store._connect() as connection:
                if position_id is not None and store._position(connection, position_id) is None:
                    raise StoryStateError(f"event position reference is not in this project: {position_id}")
                cursor = connection.execute(
                    """
                    UPDATE story_events SET title = ?, summary = ?, position_id = ?, occurrence = ?,
                        evidence_json = ?, metadata_json = ?, revision_id = ?, updated_at = ?
                    WHERE id = ? AND project_id = ? AND revision_id = ?
                      AND (? IS NULL OR updated_at = ?)
                    """,
                    (
                        title, summary, position_id, occurrence,
                        json.dumps(evidence, ensure_ascii=False),
                        json.dumps(metadata, ensure_ascii=False), revision_id, now,
                        clean_id, store.project_id, expected_revision_id,
                        expected_updated_at, expected_updated_at,
                    ),
                )
                if cursor.rowcount != 1:
                    raise StoryRevisionError("revision_conflict", "revision conflict: event changed before it was saved", status=409)
                if occurrence != current["occurrence"]:
                    linked = connection.execute(
                        "SELECT id, revision_id FROM story_thread_nodes WHERE project_id = ? AND event_id = ?",
                        (store.project_id, clean_id),
                    ).fetchall()
                    for node in linked:
                        node_update = connection.execute(
                            """
                            UPDATE story_thread_nodes
                            SET occurrence = ?, revision_id = ?, updated_at = ?
                            WHERE id = ? AND project_id = ? AND revision_id = ?
                            """,
                            (occurrence, store._new_id("rev"), now, node["id"], store.project_id, node["revision_id"]),
                        )
                        if node_update.rowcount != 1:
                            raise StoryRevisionError(
                                "revision_conflict",
                                "revision conflict: linked storyline node changed before event update",
                                status=409,
                            )
        return store.get_event(clean_id)  # type: ignore[return-value]


def delete_event(store: Any, event_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None) -> dict[str, Any]:
        """Remove one event after a required revision CAS; linked nodes detach with new CAS tokens."""
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
        clean_id = store._required_text(event_id, "event_id")
        with store.transaction(immediate=True):
            current = store.get_event(clean_id)
            if current is None:
                raise StoryStateError("story event not found")
            if expected_revision_id != current["revision_id"]:
                raise StoryRevisionError("revision_conflict", "revision conflict: event version is stale", status=409)
            if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
                raise StoryRevisionError("revision_conflict", "revision conflict: event row is stale", status=409)
            with store._connect() as connection:
                linked_nodes = connection.execute(
                    "SELECT id, revision_id FROM story_thread_nodes WHERE project_id = ? AND event_id = ?",
                    (store.project_id, clean_id),
                ).fetchall()
                now = _now()
                for node in linked_nodes:
                    detached = connection.execute(
                        """
                        UPDATE story_thread_nodes
                        SET event_id = NULL, revision_id = ?, updated_at = ?
                        WHERE id = ? AND project_id = ? AND event_id = ? AND revision_id = ?
                        """,
                        (
                            store._new_id("rev"), now, node["id"], store.project_id,
                            clean_id, node["revision_id"],
                        ),
                    )
                    if detached.rowcount != 1:
                        raise StoryRevisionError(
                            "revision_conflict", "revision conflict: linked storyline node changed before event removal", status=409
                        )
                cursor = connection.execute(
                    """
                    DELETE FROM story_events
                    WHERE id = ? AND project_id = ? AND revision_id = ?
                      AND (? IS NULL OR updated_at = ?)
                    """,
                    (
                        clean_id, store.project_id, expected_revision_id,
                        expected_updated_at, expected_updated_at,
                    ),
                )
                if cursor.rowcount != 1:
                    raise StoryRevisionError("revision_conflict", "revision conflict: event changed before it was removed", status=409)
        return current


def get_event(store: Any, event_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            return store._event(connection, event_id)


def list_events(store: Any, *, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        window, window_params = _pagination_window(limit, offset)
        with store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM story_events WHERE project_id = ? ORDER BY created_at, id" + window,
                (store.project_id, *window_params),
            ).fetchall()
        return [store._event_row(row) for row in rows]
