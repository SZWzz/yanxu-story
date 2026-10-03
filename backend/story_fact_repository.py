"""Story-state fact write-side repository (step 6b).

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


def validate_fact_input(store: Any, **values: Any) -> None:
        """Validate a fact payload without opening a write transaction."""
        store._validate_fact_values(**values)


def create_fact(store: Any, *, subject_entity_id: str, predicate: str, object_entity_id: str | None=None, object_value: str | None=None, status: str='active', evidence: Iterable[Mapping[str, Any]] | None=None, valid_from: str | None=None, valid_to: str | None=None, source: str='author', confidence: str='confirmed', revision_id: str | None=None, source_stamp: str | None=None, notes: str='', metadata: Mapping[str, Any] | None=None) -> dict[str, Any]:
        if revision_id is not None:
            raise StoryRevisionError(
                "revision_id_is_server_managed", "revision_id is assigned by the server"
            )
        revision_id = store._new_id("rev")
        (
            subject_entity_id,
            predicate,
            object_entity_id,
            object_value,
            status,
            evidence_list,
            valid_from,
            valid_to,
            source,
            confidence,
            revision_id,
            notes,
        ) = store._validate_fact_values(
            subject_entity_id=subject_entity_id,
            predicate=predicate,
            object_entity_id=object_entity_id,
            object_value=object_value,
            status=status,
            evidence=evidence,
            valid_from=valid_from,
            valid_to=valid_to,
            source=source,
            confidence=confidence,
            revision_id=revision_id,
            notes=notes,
        )
        fact_id = store._new_id("fact")
        now = _now()
        try:
            with store._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO facts
                    (id, project_id, subject_entity_id, predicate, object_entity_id,
                     object_value, status, evidence_json, valid_from, valid_to,
                     source, confidence, revision_id, source_stamp, notes, metadata_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fact_id,
                        store.project_id,
                        subject_entity_id,
                        predicate,
                        object_entity_id,
                        object_value,
                        status,
                        json.dumps(evidence_list, ensure_ascii=False),
                        valid_from,
                        valid_to,
                        source,
                        confidence,
                        revision_id,
                        source_stamp,
                        notes,
                        json.dumps(dict(metadata or {}), ensure_ascii=False),
                        now,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise StoryStateError("fact could not be stored") from exc
        return store.get_fact(fact_id)  # type: ignore[return-value]


def get_fact(store: Any, fact_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM facts WHERE id = ? AND project_id = ?",
                (fact_id, store.project_id),
            ).fetchone()
        return store._fact(row) if row else None


def list_facts(store: Any, *, entity_id: str | None=None, predicate: str | None=None, status: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [store.project_id]
        if entity_id:
            clauses.append("(subject_entity_id = ? OR object_entity_id = ?)")
            params.extend([entity_id, entity_id])
        if predicate:
            clauses.append("predicate = ?")
            params.append(predicate.lower())
        if status:
            if status not in FACT_STATUSES:
                raise StoryStateError(f"unsupported fact status: {status}")
            clauses.append("status = ?")
            params.append(status)
        window, window_params = _pagination_window(limit, offset)
        with store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM facts WHERE {' AND '.join(clauses)} ORDER BY created_at, id{window}",
                (*params, *window_params),
            ).fetchall()
        return [store._fact(row) for row in rows]


def update_fact(store: Any, fact_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        """Update one fact with a required server-issued revision CAS.

        ``expected_updated_at`` is an optional secondary guard for callers that
        also track timestamps. The opaque ``revision_id`` is rotated by the
        server in the same conditional UPDATE that persists the change.
        """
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
            "subject_entity_id",
            "predicate",
            "object_entity_id",
            "object_value",
            "status",
            "evidence",
            "valid_from",
            "valid_to",
            "source",
            "confidence",
            "source_stamp",
            "notes",
            "metadata",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported fact fields: {', '.join(sorted(unknown))}")
        current = store.get_fact(fact_id)
        if current is None:
            raise StoryStateError("fact not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the fact version is stale", status=409
            )
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the thread row is stale", status=409
            )
        merged = {
            "subject_entity_id": current["subject_entity_id"],
            "predicate": current["predicate"],
            "object_entity_id": current["object_entity_id"],
            "object_value": current["object_value"],
            "status": current["status"],
            "evidence": current["evidence"],
            "valid_from": current["valid_from"],
            "valid_to": current["valid_to"],
            "source": current["source"],
            "confidence": current["confidence"],
            "revision_id": current["revision_id"],
            "source_stamp": current["source_stamp"],
            "notes": current["notes"],
            "metadata": current["metadata"],
        }
        merged.update(changes)
        return store._replace_fact(fact_id, current, merged, expected_revision_id, expected_updated_at)


def delete_fact(store: Any, fact_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None) -> dict[str, Any]:
        """Delete one fact after a required opaque revision compare-and-swap."""
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        current = store.get_fact(fact_id)
        if current is None:
            raise StoryStateError("fact not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError("revision_conflict", "revision conflict: the fact version is stale", status=409)
        with store.transaction(immediate=True) as connection:
            story_entity_reference_repository.delete_record_references(
                connection, store, "fact", fact_id
            )
            cursor = connection.execute(
                """
                DELETE FROM facts
                WHERE id = ? AND project_id = ?
                  AND revision_id = ?
                  AND (? IS NULL OR updated_at = ?)
                """,
                (
                    fact_id,
                    store.project_id,
                    expected_revision_id,
                    expected_updated_at,
                    expected_updated_at,
                ),
            )
            if cursor.rowcount != 1:
                raise StoryRevisionError(
                    "revision_conflict", "revision conflict: fact changed before it was deleted", status=409
                )
        return current
