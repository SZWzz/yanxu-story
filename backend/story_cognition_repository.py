"""Story-state cognition write-side repository (step 6b).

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


def record_cognition(store: Any, knower_entity_id: str, *, record_type: str, record_id: str, stance: str, content: str='', from_position_id: str | None=None, until_position_id: str | None=None, evidence: Iterable[Mapping[str, Any]] | None=None, metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        """记下"某个人物在此刻相信什么"。

        信念不改写正典：`content` 只住在这张表里，误解与真相可以并存。
        两端位置都可为空 —— 空表示作者没写过他什么时候开始/结束这样想，
        读取时按"无时区的认知"处理，不拿创建时间冒充故事时间。
        """
        knower = store._required_text(knower_entity_id, "knower_entity_id")
        resolved_stance = store._resolve_cognition_stance(stance)
        start = str(from_position_id).strip() if from_position_id else None
        stop = str(until_position_id).strip() if until_position_id else None
        cognition_id = store._new_id("cog")
        now = _now()
        with store._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM entities WHERE id = ? AND project_id = ?", (knower, store.project_id)
            ).fetchone()
            if row is None:
                raise StoryStateError(f"knower entity reference is not in this project: {knower}")
            resolved_type, resolved_id = store._resolve_scope_reference(connection, record_type, record_id)
            for value in (start, stop):
                if value is not None and store._position(connection, value) is None:
                    raise StoryStateError(f"cognition position reference is not in this project: {value}")
            connection.execute(
                """
                INSERT INTO story_cognitions (
                    id, project_id, knower_entity_id, record_type, record_id, stance, content,
                    from_position_id, until_position_id, evidence_json, metadata_json,
                    revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '1', ?, ?)
                """,
                (
                    cognition_id,
                    store.project_id,
                    knower,
                    resolved_type,
                    resolved_id,
                    resolved_stance,
                    str(content or "").strip(),
                    start,
                    stop,
                    json.dumps(store._normalize_evidence(evidence), ensure_ascii=False),
                    json.dumps(dict(metadata or {}), ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return store.get_cognition(cognition_id)  # type: ignore[return-value]


def get_cognition(store: Any, cognition_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_cognitions WHERE id = ? AND project_id = ?",
                (cognition_id, store.project_id),
            ).fetchone()
        return store._cognition_row(row) if row is not None else None


def list_cognitions(store: Any, *, knower_entity_id: str | None=None, record_type: str | None=None, record_id: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        if limit is not None and (not isinstance(limit, int) or not 1 <= limit <= 200):
            raise StoryStateError("limit must be between 1 and 200")
        if not isinstance(offset, int) or offset < 0:
            raise StoryStateError("offset must be a non-negative integer")
        with store._connect() as connection:
            cognitions = [
                store._cognition_row(row)
                for row in store._cognition_rows(
                    connection,
                    knower_entity_id=knower_entity_id,
                    record_type=record_type,
                    record_id=record_id,
                    limit=limit,
                    offset=offset,
                )
            ]
            if not cognitions:
                return cognitions
            knower_ids = sorted({row["knower_entity_id"] for row in cognitions})
            placeholders = ", ".join("?" for _ in knower_ids)
            names = connection.execute(
                f"SELECT id, name FROM entities WHERE project_id = ? AND id IN ({placeholders})",
                [store.project_id, *knower_ids],
            ).fetchall()
            names_by_id = {row["id"]: row["name"] for row in names}
            for cognition in cognitions:
                cognition["knower_name"] = names_by_id.get(cognition["knower_entity_id"], "")
            return cognitions


def remove_cognition(store: Any, cognition_id: str) -> dict[str, Any]:
        clean = store._required_text(cognition_id, "cognition_id")
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_cognitions WHERE id = ? AND project_id = ?", (clean, store.project_id)
            ).fetchone()
            if row is None:
                raise StoryStateError("cognition record not found")
            removed = store._cognition_row(row)
            connection.execute(
                "DELETE FROM story_cognitions WHERE id = ? AND project_id = ?", (clean, store.project_id)
            )
        return removed


def update_cognition(store: Any, cognition_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        """Edit an author-recorded belief without changing the referenced canon row."""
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
            "knower_entity_id", "record_type", "record_id", "stance", "content",
            "from_position_id", "until_position_id", "evidence", "metadata",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported cognition fields: {', '.join(sorted(unknown))}")

        current = store.get_cognition(cognition_id)
        if current is None:
            raise StoryStateError("cognition record not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the cognition version is stale", status=409
            )
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the cognition row is stale", status=409
            )

        merged = {
            "knower_entity_id": current["knower_entity_id"],
            "record_type": current["record_type"],
            "record_id": current["record_id"],
            "stance": current["stance"],
            "content": current["content"],
            "from_position_id": current["from_position_id"],
            "until_position_id": current["until_position_id"],
            "evidence": current["evidence"],
            "metadata": current["metadata"],
        }
        merged.update(changes)
        knower = store._required_text(merged["knower_entity_id"], "knower_entity_id")
        stance = store._resolve_cognition_stance(merged["stance"])
        start = str(merged["from_position_id"]).strip() if merged["from_position_id"] else None
        stop = str(merged["until_position_id"]).strip() if merged["until_position_id"] else None
        new_revision_id = store._new_id("rev")
        now = _now()
        with store._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM entities WHERE id = ? AND project_id = ?", (knower, store.project_id)
            ).fetchone() is None:
                raise StoryStateError(f"knower entity reference is not in this project: {knower}")
            record_type, record_id = store._resolve_scope_reference(
                connection, merged["record_type"], merged["record_id"]
            )
            for position_id in (start, stop):
                if position_id is not None and store._position(connection, position_id) is None:
                    raise StoryStateError(f"cognition position reference is not in this project: {position_id}")
            cursor = connection.execute(
                """
                UPDATE story_cognitions SET
                    knower_entity_id = ?, record_type = ?, record_id = ?, stance = ?, content = ?,
                    from_position_id = ?, until_position_id = ?, evidence_json = ?, metadata_json = ?,
                    revision_id = ?, updated_at = ?
                WHERE id = ? AND project_id = ? AND revision_id = ?
                  AND (? IS NULL OR updated_at = ?)
                """,
                (
                    knower, record_type, record_id, stance, str(merged["content"] or "").strip(),
                    start, stop,
                    json.dumps(store._normalize_evidence(merged["evidence"]), ensure_ascii=False),
                    json.dumps(dict(merged["metadata"] or {}), ensure_ascii=False),
                    new_revision_id, now, cognition_id, store.project_id, expected_revision_id,
                    expected_updated_at, expected_updated_at,
                ),
            )
            if cursor.rowcount != 1:
                raise StoryRevisionError(
                    "revision_conflict", "revision conflict: cognition changed before it was saved", status=409
                )
        return store.get_cognition(cognition_id)  # type: ignore[return-value]


def record_disclosure(store: Any, *, record_type: str, record_id: str, audience: str='reader', position_id: str | None=None, evidence: Iterable[Mapping[str, Any]] | None=None, metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        """读者（或某个人物）在第几幕被告知这条资料。

        这一格与"事情发生在第几幕"**各存各的**：插叙就是靠这两列分开才成立。
        """
        clean_audience = str(audience or "").strip() or "reader"
        position = str(position_id).strip() if position_id else None
        disclosure_id = store._new_id("disc")
        now = _now()
        with store._connect() as connection:
            resolved_type, resolved_id = store._resolve_scope_reference(connection, record_type, record_id)
            if clean_audience != "reader":
                if connection.execute(
                    "SELECT 1 FROM entities WHERE id = ? AND project_id = ?", (clean_audience, store.project_id)
                ).fetchone() is None:
                    raise StoryStateError(
                        f"disclosure audience must be 'reader' or an entity in this project: {clean_audience}"
                    )
            if position is not None and store._position(connection, position) is None:
                raise StoryStateError(f"disclosure position reference is not in this project: {position}")
            connection.execute(
                """
                INSERT INTO story_disclosures (
                    id, project_id, record_type, record_id, audience, position_id,
                    evidence_json, metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '1', ?, ?)
                """,
                (
                    disclosure_id,
                    store.project_id,
                    resolved_type,
                    resolved_id,
                    clean_audience,
                    position,
                    json.dumps(store._normalize_evidence(evidence), ensure_ascii=False),
                    json.dumps(dict(metadata or {}), ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return store.get_disclosure(disclosure_id)  # type: ignore[return-value]


def get_disclosure(store: Any, disclosure_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_disclosures WHERE id = ? AND project_id = ?",
                (disclosure_id, store.project_id),
            ).fetchone()
        return store._disclosure_row(row) if row is not None else None


def list_disclosures(store: Any, *, record_type: str | None=None, record_id: str | None=None, audience: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [store.project_id]
        if record_type:
            clauses.append("record_type = ?")
            params.append(record_type)
        if record_id:
            clauses.append("record_id = ?")
            params.append(record_id)
        if audience:
            clauses.append("audience = ?")
            params.append(audience)
        window, window_params = _pagination_window(limit, offset)
        with store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM story_disclosures WHERE {' AND '.join(clauses)} ORDER BY created_at, id{window}",
                (*params, *window_params),
            ).fetchall()
        return [store._disclosure_row(row) for row in rows]


def remove_disclosure(store: Any, disclosure_id: str) -> dict[str, Any]:
        clean = store._required_text(disclosure_id, "disclosure_id")
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_disclosures WHERE id = ? AND project_id = ?", (clean, store.project_id)
            ).fetchone()
            if row is None:
                raise StoryStateError("disclosure record not found")
            removed = store._disclosure_row(row)
            connection.execute(
                "DELETE FROM story_disclosures WHERE id = ? AND project_id = ?", (clean, store.project_id)
            )
        return removed


def update_disclosure(store: Any, disclosure_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        """Edit the author-visible disclosure point with revision compare-and-swap."""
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
        allowed = {"record_type", "record_id", "audience", "position_id", "evidence", "metadata"}
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported disclosure fields: {', '.join(sorted(unknown))}")

        current = store.get_disclosure(disclosure_id)
        if current is None:
            raise StoryStateError("disclosure record not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the disclosure version is stale", status=409
            )
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the disclosure row is stale", status=409
            )

        merged = {
            "record_type": current["record_type"],
            "record_id": current["record_id"],
            "audience": current["audience"],
            "position_id": current["position_id"],
            "evidence": current["evidence"],
            "metadata": current["metadata"],
        }
        merged.update(changes)
        audience = str(merged["audience"] or "reader").strip() or "reader"
        position = str(merged["position_id"]).strip() if merged["position_id"] else None
        new_revision_id = store._new_id("rev")
        now = _now()
        with store._connect() as connection:
            record_type, record_id = store._resolve_scope_reference(
                connection, merged["record_type"], merged["record_id"]
            )
            if audience != "reader" and connection.execute(
                "SELECT 1 FROM entities WHERE id = ? AND project_id = ?", (audience, store.project_id)
            ).fetchone() is None:
                raise StoryStateError(
                    f"disclosure audience must be 'reader' or an entity in this project: {audience}"
                )
            if position is not None and store._position(connection, position) is None:
                raise StoryStateError(f"disclosure position reference is not in this project: {position}")
            cursor = connection.execute(
                """
                UPDATE story_disclosures SET
                    record_type = ?, record_id = ?, audience = ?, position_id = ?,
                    evidence_json = ?, metadata_json = ?, revision_id = ?, updated_at = ?
                WHERE id = ? AND project_id = ? AND revision_id = ?
                  AND (? IS NULL OR updated_at = ?)
                """,
                (
                    record_type, record_id, audience, position,
                    json.dumps(store._normalize_evidence(merged["evidence"]), ensure_ascii=False),
                    json.dumps(dict(merged["metadata"] or {}), ensure_ascii=False),
                    new_revision_id, now, disclosure_id, store.project_id, expected_revision_id,
                    expected_updated_at, expected_updated_at,
                ),
            )
            if cursor.rowcount != 1:
                raise StoryRevisionError(
                    "revision_conflict", "revision conflict: disclosure changed before it was saved", status=409
                )
        return store.get_disclosure(disclosure_id)  # type: ignore[return-value]
