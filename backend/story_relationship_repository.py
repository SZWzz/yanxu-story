"""Story-state relationship write-side repository (step 6b).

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
)
from . import story_entity_reference_repository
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


def validate_relationship_input(store: Any, **values: Any) -> None:
        """Validate a relationship payload without opening a write transaction."""
        store._validate_relationship_values(**values)


def create_relationship(store: Any, *, source_entity_id: str, target_entity_id: str, relation_type: str, direction: str | None=None, evidence: Iterable[Mapping[str, Any]] | None=None, status: str='active', valid_from: str | None=None, valid_to: str | None=None, visibility: str='public', source: str='author', confidence: str='confirmed', revision_id: str | None=None, source_stamp: str | None=None, notes: str='', metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        if revision_id is not None:
            raise StoryRevisionError(
                "revision_id_is_server_managed", "revision_id is assigned by the server"
            )
        revision_id = store._new_id("rev")
        (
            relation_type,
            direction,
            evidence_list,
            status,
            valid_from,
            valid_to,
            visibility,
            source,
            confidence,
            revision_id,
            notes,
        ) = store._validate_relationship_values(
            source_entity_id=source_entity_id,
            target_entity_id=target_entity_id,
            relation_type=relation_type,
            direction=direction,
            evidence=evidence,
            status=status,
            valid_from=valid_from,
            valid_to=valid_to,
            visibility=visibility,
            source=source,
            confidence=confidence,
            revision_id=revision_id,
            notes=notes,
        )
        with store._connect() as connection:
            relationship_id = store._new_id("rel")
            now = _now()
            try:
                connection.execute(
                    """
                    INSERT INTO relationships
                    (id, project_id, source_entity_id, target_entity_id, relation_type,
                     direction, status, evidence_json, valid_from, valid_to, visibility,
                     source, confidence, revision_id, source_stamp, notes, metadata_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        relationship_id,
                        store.project_id,
                        source_entity_id,
                        target_entity_id,
                        relation_type,
                        direction,
                        status,
                        json.dumps(evidence_list, ensure_ascii=False),
                        valid_from,
                        valid_to,
                        visibility,
                        source,
                        confidence,
                        revision_id,
                        source_stamp,
                        str(notes).strip(),
                        json.dumps(dict(metadata or {}), ensure_ascii=False),
                        now,
                        now,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM relationships WHERE id = ?", (relationship_id,)
                ).fetchone()
                # 新建的关系同样带一段无时点的基线阶段：有阶段可问不等于作者必须写阶段。
                store._insert_legacy_relationship_episode(connection, relationship_id, status)
            except sqlite3.IntegrityError as exc:
                raise StoryStateError("relationship already exists") from exc
        return store._relationship(row)


def get_relationship(store: Any, relationship_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM relationships WHERE id = ? AND project_id = ?",
                (relationship_id, store.project_id),
            ).fetchone()
        return store._relationship(row) if row else None


def update_relationship(store: Any, relationship_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        """Update one relationship with a required opaque revision compare-and-swap."""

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
            "source_entity_id",
            "target_entity_id",
            "relation_type",
            "direction",
            "evidence",
            "status",
            "valid_from",
            "valid_to",
            "visibility",
            "source",
            "confidence",
            "source_stamp",
            "notes",
            "metadata",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported relationship fields: {', '.join(sorted(unknown))}")
        current = store.get_relationship(relationship_id)
        if current is None:
            raise StoryStateError("relationship not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the relationship version is stale", status=409
            )
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryStateError(
                f"revision conflict: expected {expected_updated_at}, current {current['updated_at']}"
            )
        merged = {
            "source_entity_id": current["source_entity_id"],
            "target_entity_id": current["target_entity_id"],
            "relation_type": current["relation_type"],
            "direction": current["direction"],
            "evidence": current["evidence"],
            "status": current["status"],
            "valid_from": current["valid_from"],
            "valid_to": current["valid_to"],
            "visibility": current["visibility"],
            "source": current["source"],
            "confidence": current["confidence"],
            "revision_id": current["revision_id"],
            "source_stamp": current["source_stamp"],
            "notes": current["notes"],
            "metadata": current["metadata"],
        }
        merged.update(changes)
        (
            relation_type,
            direction,
            evidence_list,
            status,
            valid_from,
            valid_to,
            visibility,
            source,
            confidence,
            revision_id,
            notes,
        ) = store._validate_relationship_values(
            **merged,
            allow_inactive_relation_type=(
                merged["relation_type"] == current["relation_type"]
            ),
        )
        revision_id = store._new_id("rev")
        with store._connect() as connection:
            try:
                cursor = connection.execute(
                    """
                    UPDATE relationships SET
                        source_entity_id = ?, target_entity_id = ?, relation_type = ?,
                        direction = ?, status = ?, evidence_json = ?, valid_from = ?,
                        valid_to = ?, visibility = ?, source = ?, confidence = ?,
                        revision_id = ?, source_stamp = ?, notes = ?, metadata_json = ?, updated_at = ?
                    WHERE id = ? AND project_id = ?
                      AND revision_id = ?
                      AND (? IS NULL OR updated_at = ?)
                    """,
                    (
                        merged["source_entity_id"],
                        merged["target_entity_id"],
                        relation_type,
                        direction,
                        status,
                        json.dumps(evidence_list, ensure_ascii=False),
                        valid_from,
                        valid_to,
                        visibility,
                        source,
                        confidence,
                        revision_id,
                        merged["source_stamp"],
                        notes,
                        json.dumps(dict(merged.get("metadata") or {}), ensure_ascii=False),
                        _now(),
                        relationship_id,
                        store.project_id,
                        expected_revision_id,
                        expected_updated_at,
                        expected_updated_at,
                    ),
                )
                if cursor.rowcount != 1:
                    raise StoryRevisionError(
                        "revision_conflict", "revision conflict: relationship changed before it was saved", status=409
                    )
            except sqlite3.IntegrityError as exc:
                raise StoryStateError("relationship update would create a duplicate") from exc
        return store.get_relationship(relationship_id)  # type: ignore[return-value]


def delete_relationship(store: Any, relationship_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None) -> dict[str, Any]:
        """Delete one relationship after a required opaque revision compare-and-swap."""
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        current = store.get_relationship(relationship_id)
        if current is None:
            raise StoryStateError("relationship not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError("revision_conflict", "revision conflict: the relationship version is stale", status=409)
        with store.transaction(immediate=True) as connection:
            story_entity_reference_repository.delete_record_references(
                connection, store, "relationship", relationship_id
            )
            cursor = connection.execute(
                """
                DELETE FROM relationships
                WHERE id = ? AND project_id = ?
                  AND revision_id = ?
                  AND (? IS NULL OR updated_at = ?)
                """,
                (
                    relationship_id,
                    store.project_id,
                    expected_revision_id,
                    expected_updated_at,
                    expected_updated_at,
                ),
            )
            if cursor.rowcount != 1:
                raise StoryRevisionError(
                    "revision_conflict", "revision conflict: relationship changed before it was deleted", status=409
                )
        return current


def list_relationships(store: Any, *, entity_id: str | None=None, source_entity_id: str | None=None, target_entity_id: str | None=None, relation_type: str | None=None, status: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [store.project_id]
        if entity_id:
            clauses.append("(source_entity_id = ? OR target_entity_id = ?)")
            params.extend([entity_id, entity_id])
        if source_entity_id:
            clauses.append("source_entity_id = ?")
            params.append(source_entity_id)
        if target_entity_id:
            clauses.append("target_entity_id = ?")
            params.append(target_entity_id)
        if relation_type:
            clauses.append("relation_type = ?")
            params.append(store.resolve_relation_type(relation_type)[0])
        if status:
            if status not in RELATION_STATUSES:
                raise StoryStateError(f"unsupported relationship status: {status}")
            clauses.append("status = ?")
            params.append(status)
        window, window_params = _pagination_window(limit, offset)
        with store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM relationships WHERE {' AND '.join(clauses)} ORDER BY created_at, id{window}",
                (*params, *window_params),
            ).fetchall()
        return [store._relationship(row) for row in rows]


def add_relationship_episode(store: Any, relationship_id: str, *, status: str, start_position_id: str | None=None, end_position_id: str | None=None, occurrence: str='occurred', notes: str='', evidence: Iterable[Mapping[str, Any]] | None=None, metadata: Mapping[str, Any] | None=None, allow_overlap: bool=False) -> dict[str, Any]:
        """给一条关系挂一段故事阶段（结盟→决裂→再结盟就是三段）。

        区间是**左闭右开** `[start, end)`：第一段到"决裂"那一幕为止，那一幕本身归第二段，
        两段不会在边界上互相指认。同一条关系上区间重叠而状态不同的阶段，要么拒，
        要么由作者显式 `allow_overlap` 承认它是争议 —— 不能悄悄并存让读取端随便挑一答。
        """
        clean_relationship = store._required_text(relationship_id, "relationship_id")
        if status not in RELATION_STATUSES:
            raise StoryStateError(f"unsupported episode status: {status}")
        if occurrence not in EPISODE_OCCURRENCES:
            raise StoryStateError(f"unsupported episode occurrence: {occurrence}")
        start = str(start_position_id).strip() if start_position_id else None
        end = str(end_position_id).strip() if end_position_id else None
        episode_id = store._new_id("ep")
        now = _now()
        payload = dict(metadata or {})
        if allow_overlap:
            payload["overlap_accepted"] = True
        with store._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM relationships WHERE id = ? AND project_id = ?",
                (clean_relationship, store.project_id),
            ).fetchone()
            if row is None:
                raise StoryStateError("relationship not found")
            for value in (start, end):
                if value is not None and store._position(connection, value) is None:
                    raise StoryStateError(f"episode position reference is not in this project: {value}")

            existing = store._episode_rows(connection, clean_relationship)
            ordinals = store._ordinals(
                connection,
                [
                    start,
                    end,
                    *(item["start_position_id"] for item in existing),
                    *(item["end_position_id"] for item in existing),
                ],
            )
            new_interval = store._interval(start, end, ordinals)
            if new_interval is not None:
                lower, upper = new_interval
                if upper is not None and upper <= lower:
                    raise StoryStateError(
                        "episode interval is inverted: its end position is not after its start position"
                    )
                if not allow_overlap:
                    for item in existing:
                        other = store._interval(
                            item["start_position_id"], item["end_position_id"], ordinals
                        )
                        if other is None or item["status"] == status:
                            continue
                        if store._intervals_conflict(new_interval, other):
                            raise StoryStateError(
                                f"episode overlap refused: it contradicts existing episode {item['id']} "
                                f"({item['status']}) over the same story range; "
                                "pass allow_overlap to record it as disputed"
                            )
            connection.execute(
                """
                INSERT INTO relationship_episodes (
                    id, project_id, relationship_id, start_position_id, end_position_id,
                    status, occurrence, origin, overlap_accepted, notes, evidence_json,
                    metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'authored', ?, ?, ?, ?, '1', ?, ?)
                """,
                (
                    episode_id,
                    store.project_id,
                    clean_relationship,
                    start,
                    end,
                    status,
                    occurrence,
                    1 if allow_overlap else 0,
                    str(notes or "").strip(),
                    json.dumps(list(evidence or []), ensure_ascii=False),
                    json.dumps(payload, ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return store.get_relationship_episode(episode_id)  # type: ignore[return-value]


def get_relationship_episode(store: Any, episode_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            return store._episode(connection, episode_id)


def list_relationship_episodes(store: Any, relationship_id: str, *, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        with store._connect() as connection:
            return store._episode_rows(
                connection,
                store._required_text(relationship_id, "relationship_id"),
                limit=limit,
                offset=offset,
            )


def remove_relationship_episode(store: Any, episode_id: str) -> dict[str, Any]:
        clean = store._required_text(episode_id, "episode_id")
        with store._connect() as connection:
            current = store._episode(connection, clean)
            if current is None:
                raise StoryStateError("relationship episode not found")
            connection.execute(
                "DELETE FROM relationship_episodes WHERE id = ? AND project_id = ?",
                (clean, store.project_id),
            )
        return current


def relationship_episode_at(store: Any, relationship_id: str, *, at_position_id: str, only_occurred: bool=False) -> dict[str, Any]:
        """按故事位置问"这一刻这条关系是什么状态"。

        没有时点的阶段（包括迁移出来的 legacy 基线）**不参与**这一答：拿"最早那段"或
        "最后一段"顶替未知就是编造。作者显式承认的争议带着全部候选返回，交给 K04 的
        范围判定和界面核查，这里不替作者挑一答。
        """
        clean_relationship = store._required_text(relationship_id, "relationship_id")
        clean_position = store._required_text(at_position_id, "at_position_id")
        with store._connect() as connection:
            target = store._position(connection, clean_position)
            if target is None:
                raise StoryStateError("story position not found")
            episodes = store._episode_rows(connection, clean_relationship)
            ordinals = store._ordinals(
                connection,
                [
                    clean_position,
                    *(item["start_position_id"] for item in episodes),
                    *(item["end_position_id"] for item in episodes),
                ],
            )

        def unknown(reason: str) -> dict[str, Any]:
            return {
                "relationship_id": clean_relationship,
                "at_position_id": clean_position,
                "status": "unknown",
                "episode": None,
                "candidates": [],
                "occurrence": None,
                "reason": reason,
            }

        if target["ordinal"] is None:
            return unknown("position has no story order")
        rank = float(target["ordinal"])
        candidates: list[dict[str, Any]] = []
        for item in episodes:
            if only_occurred and item["occurrence"] != "occurred":
                continue
            interval = store._interval(item["start_position_id"], item["end_position_id"], ordinals)
            if interval is None:
                continue
            lower, upper = interval
            if lower <= rank and (upper is None or rank < upper):
                candidates.append(item)
        if not candidates:
            return unknown("no episode covers this position")
        statuses = {item["status"] for item in candidates}
        if len(statuses) > 1 or "disputed" in statuses:
            return {
                "relationship_id": clean_relationship,
                "at_position_id": clean_position,
                "status": "disputed",
                "episode": None,
                "candidates": candidates,
                "occurrence": None,
                "reason": "several episodes cover this position with different statuses",
            }
        head = candidates[0]
        return {
            "relationship_id": clean_relationship,
            "at_position_id": clean_position,
            "status": head["status"],
            "episode": head,
            "candidates": candidates,
            "occurrence": head["occurrence"],
            "reason": "",
        }
