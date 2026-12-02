"""Versioned, project-scoped query facade for the Story Engine.

This module deliberately composes existing StoryStateStore owners.  It does
not own another copy of story chronology or canonical state.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass
from typing import Any, Mapping

from .story_state_base import StoryStateError
from .story_timeline_projection import project_entity_timeline


SCHEMA_VERSION = "story-engine.v1"
MAX_QUERY_REQUEST_BYTES = 65_536
MAX_QUERY_RESULT_BYTES = 65_536
MAX_QUERY_PAGE_SIZE = 100
MAX_QUERY_SOURCE_ROWS = 200
DEFAULT_QUERY_PAGE_SIZE = 50
_CURSOR_KEYS = {
    "timeline.relationships",
    "timeline.unplaced_relationships",
    "timeline.events",
    "timeline.untimed_events",
    "timeline.untimed_facts",
    "timeline.entity_state.fields",
    "cognition",
    "reader_disclosure",
    "pending_proposals",
}


class StoryEngineQueryError(StoryStateError):
    """A stable, machine-readable Story Engine query rejection."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


@dataclass(frozen=True)
class StoryQueryScope:
    """Server-resolved range and POV supplied by an HTTP or Agent adapter."""

    project_id: str
    viewer_entity_id: str | None = None
    story_position_id: str | None = None
    reader_position_id: str | None = None
    filtered: bool = False
    session_id: str | None = None
    mode: str = "author"


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _sha256(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _source_version(record_type: str, row: Mapping[str, Any]) -> dict[str, str]:
    return {
        "record_type": record_type,
        "record_id": str(row.get("id") or ""),
        "revision_id": str(
            row.get("revision_id")
            or row.get("payload_hash")
            or row.get("updated_at")
            or row.get("created_at")
            or ""
        ),
    }


def _encode_cursor(
    query_fingerprint: str,
    source_fingerprint: str,
    offsets: Mapping[str, int],
) -> str:
    payload = {
        "query_fingerprint": query_fingerprint,
        "source_fingerprint": source_fingerprint,
        "offsets": dict(sorted(offsets.items())),
    }
    return base64.urlsafe_b64encode(_canonical_bytes(payload)).decode("ascii").rstrip("=")


def _decode_cursor(value: str | None, query_fingerprint: str) -> tuple[str, dict[str, int]]:
    if value is None:
        return "", {}
    token = str(value).strip()
    if not token or len(token) > 4_096:
        raise StoryEngineQueryError("invalid_request", "cursor is malformed")
    try:
        raw = base64.b64decode(
            token + "=" * (-len(token) % 4), altchars=b"-_", validate=True
        )
        payload = json.loads(raw.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise StoryEngineQueryError("invalid_request", "cursor is malformed") from exc
    if not isinstance(payload, Mapping):
        raise StoryEngineQueryError("invalid_request", "cursor is malformed")
    if str(payload.get("query_fingerprint") or "") != query_fingerprint:
        raise StoryEngineQueryError("source_stale")
    offsets = payload.get("offsets")
    if not isinstance(offsets, Mapping):
        raise StoryEngineQueryError("invalid_request", "cursor offsets are malformed")
    clean: dict[str, int] = {}
    for key, offset in offsets.items():
        if (
            key not in _CURSOR_KEYS
            or not isinstance(offset, int)
            or isinstance(offset, bool)
            or offset < 0
            or offset > MAX_QUERY_SOURCE_ROWS
        ):
            raise StoryEngineQueryError("invalid_request", "cursor offsets are malformed")
        clean[str(key)] = offset
    source_fingerprint = str(payload.get("source_fingerprint") or "")
    if len(source_fingerprint) != 64:
        raise StoryEngineQueryError("invalid_request", "cursor source is malformed")
    return source_fingerprint, clean


class StoryEngineQueryService:
    """Build a bounded state answer from one SQLite transaction snapshot."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def query_state(
        self,
        entity_id: str,
        *,
        position_id: str | None = None,
        scope: StoryQueryScope | None = None,
        limit: int = DEFAULT_QUERY_PAGE_SIZE,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        clean_entity_id = str(entity_id or "").strip()
        clean_position_id = str(position_id or "").strip() or None
        if not clean_entity_id:
            raise StoryEngineQueryError("invalid_request", "entity_id is required")
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_QUERY_PAGE_SIZE:
            raise StoryEngineQueryError("invalid_request", "limit must be between 1 and 100")

        active_scope = scope or StoryQueryScope(project_id=self.store.project_id)
        if active_scope.project_id != self.store.project_id:
            raise StoryEngineQueryError("scope_denied")
        if active_scope.filtered and not active_scope.viewer_entity_id:
            raise StoryEngineQueryError("scope_denied", "the active POV is unavailable")
        if clean_position_id is None:
            clean_position_id = str(active_scope.story_position_id or "").strip() or None

        request = {
            "schema_version": SCHEMA_VERSION,
            "entity_id": clean_entity_id,
            "position_id": clean_position_id,
            "limit": limit,
            "scope": {
                "project_id": active_scope.project_id,
                "viewer_entity_id": active_scope.viewer_entity_id,
                "story_position_id": active_scope.story_position_id,
                "reader_position_id": active_scope.reader_position_id,
                "filtered": active_scope.filtered,
                "session_id": active_scope.session_id,
                "mode": active_scope.mode,
            },
        }
        query_fingerprint = _sha256(request)
        if len(_canonical_bytes({"request": request, "cursor": cursor or ""})) > MAX_QUERY_REQUEST_BYTES:
            raise StoryEngineQueryError("capacity_exceeded")
        cursor_source_fingerprint, offsets = _decode_cursor(cursor, query_fingerprint)

        with self.store.transaction():
            entity = self.store.get_entity(clean_entity_id)
            if entity is None:
                raise StoryEngineQueryError("reference_not_found", "entity not found")
            if clean_position_id:
                position = self.store.get_position(clean_position_id)
                if position is None:
                    raise StoryEngineQueryError("reference_not_found", "story position not found")
            else:
                position = None

            if active_scope.filtered:
                focus = self.store.record_scope(
                    record_type="entity",
                    record_id=clean_entity_id,
                    viewer_entity_id=active_scope.viewer_entity_id,
                    at_position_id=clean_position_id,
                    reader_position_id=active_scope.reader_position_id or clean_position_id,
                )
                if not focus.get("allowed"):
                    raise StoryEngineQueryError("scope_denied")

            from .document_store import DocumentStore

            if DocumentStore(self.store).has_pending_story_engine_batch(
                record_key=f"entity:{clean_entity_id}"
            ):
                raise StoryEngineQueryError("sync_pending", "story documents are being reconciled")

            timeline = (
                project_entity_timeline(self.store, clean_entity_id, clean_position_id)
                if clean_position_id
                else None
            )
            allowed_records: set[tuple[str, str]] | None = None
            if timeline is not None and active_scope.filtered:
                allowed_records = self._scope_timeline_records(timeline, active_scope, clean_position_id)
                timeline = self._filter_timeline(
                    timeline,
                    allowed_records,
                    allow_entity_state=clean_entity_id == active_scope.viewer_entity_id,
                    filtered_scope=True,
                )

            related_records = self._timeline_record_keys(timeline)
            related_records.add(("entity", clean_entity_id))
            cognition, cognition_truncated = self._cognition_projection(
                clean_entity_id,
                active_scope,
                at_position_id=clean_position_id,
                reader_position_id=active_scope.reader_position_id or clean_position_id,
                limit=MAX_QUERY_SOURCE_ROWS,
            )
            disclosures, disclosure_truncated = self._disclosure_projection(
                related_records,
                active_scope,
                reader_position_id=active_scope.reader_position_id or clean_position_id,
                limit=MAX_QUERY_SOURCE_ROWS,
            )
            proposals, proposal_truncated = self._proposal_projection(
                clean_entity_id, active_scope, limit=MAX_QUERY_SOURCE_ROWS
            )

            # File-backed quotes are not evidence until their source revision,
            # path and locator have been checked. Keep the v1 query DB-only and
            # withhold stored excerpts until the evidence owner is available.
            entity = self._without_unverified_evidence(entity)
            position = self._without_unverified_evidence(position)
            timeline = self._without_unverified_evidence(timeline)
            if timeline is not None and not active_scope.filtered:
                # 2026-11-27：**作者档也要挡 `private`**（DEC-007）。
                # 那一类记录连作者档也不进模型输入 —— 它写的是「作者自己知道
                # 但不想让模型拿去当材料」的东西。以前只在 `filtered` 时过滤，
                # 于是 author 档把 `private` 关系的正文整条端了出来
                # （判据 `tests/test_tool_scope_inventory.py#
                # test_a_private_record_never_enters_model_input_in_either_tier` 抓到的）。
                timeline = self._withhold_private_records(timeline)
            cognition = self._without_unverified_evidence(cognition)
            disclosures = self._without_unverified_evidence(disclosures)
            proposals = self._without_unverified_evidence(proposals)

            sources = [_source_version("entity", entity)]
            if position is not None:
                sources.append(_source_version("position", position))
            if timeline is not None:
                sources.extend(self._timeline_versions(timeline))
            sources.extend(_source_version("cognition", row) for row in cognition)
            sources.extend(_source_version("disclosure", row) for row in disclosures)
            sources.extend(_source_version("proposal", row) for row in proposals)
            sources = sorted(
                { (row["record_type"], row["record_id"]): row for row in sources }.values(),
                key=lambda row: (row["record_type"], row["record_id"]),
            )
            source_fingerprint = _sha256(
                {
                    "versions": sources,
                    "timeline": timeline,
                    "cognition": cognition,
                    "reader_disclosure": disclosures,
                    "pending_proposals": proposals,
                }
            )
            if cursor_source_fingerprint and cursor_source_fingerprint != source_fingerprint:
                raise StoryEngineQueryError("source_stale")

            next_offsets: dict[str, int] = {}
            timeline, timeline_page_truncated = self._page_timeline(
                timeline, limit=limit, offsets=offsets, next_offsets=next_offsets
            )
            cognition, cognition_page_truncated = self._page_rows(
                "cognition", cognition, limit=limit, offsets=offsets,
                next_offsets=next_offsets,
            )
            disclosures, disclosure_page_truncated = self._page_rows(
                "reader_disclosure", disclosures, limit=limit, offsets=offsets,
                next_offsets=next_offsets,
            )
            proposals, proposal_page_truncated = self._page_rows(
                "pending_proposals", proposals, limit=limit, offsets=offsets,
                next_offsets=next_offsets,
            )

            page_records = self._timeline_record_keys(timeline)
            page_records.add(("entity", clean_entity_id))
            if clean_position_id:
                page_records.add(("position", clean_position_id))
            page_records.update(
                ("cognition", str(row.get("id") or "")) for row in cognition
            )
            page_records.update(
                ("disclosure", str(row.get("id") or "")) for row in disclosures
            )
            page_records.update(
                ("proposal", str(row.get("id") or "")) for row in proposals
            )
            if timeline and timeline.get("entity_state"):
                page_records.add(("entity_state", clean_entity_id))
            page_sources = [
                source for source in sources
                if (source["record_type"], source["record_id"]) in page_records
            ]
            next_cursor = (
                _encode_cursor(query_fingerprint, source_fingerprint, next_offsets)
                if next_offsets
                else None
            )
            response: dict[str, Any] = {
                "schema_version": SCHEMA_VERSION,
                "query_fingerprint": query_fingerprint,
                "project_id": self.store.project_id,
                "scope": {
                    "mode": active_scope.mode or ("pov" if active_scope.filtered else "author"),
                    "filtered": active_scope.filtered,
                    "viewer_entity_id": active_scope.viewer_entity_id,
                    "story_position_id": clean_position_id,
                    "reader_position_id": active_scope.reader_position_id or clean_position_id,
                },
                "source_versions": page_sources,
                "source_fingerprint": source_fingerprint,
                "domains": {
                    "canonical": {
                        "time_status": "known" if position is not None else "unanchored",
                        "entity": entity,
                        "timeline": timeline,
                    },
                    "cognition": cognition,
                    "reader_disclosure": disclosures,
                    "pending_proposals": proposals,
                },
                "coverage": {
                    "requested": {
                        "entity_id": clean_entity_id,
                        "position_id": clean_position_id,
                        "limit": limit,
                    },
                    "scanned": {
                        "entity": 1,
                        "timeline": bool(timeline),
                        "cognition": len(cognition),
                        "reader_disclosure": len(disclosures),
                        "pending_proposals": len(proposals),
                        "scope_filtered": active_scope.filtered,
                    },
                    "truncated": bool(
                        cognition_truncated
                        or disclosure_truncated
                        or proposal_truncated
                        or (timeline and any((timeline.get("coverage") or {}).get("truncated", {}).values()))
                        or (timeline and (timeline.get("coverage") or {}).get("truncation_unknown"))
                        or timeline_page_truncated
                        or cognition_page_truncated
                        or disclosure_page_truncated
                        or proposal_page_truncated
                    ),
                    "truncation_unknown": bool(
                        timeline and (timeline.get("coverage") or {}).get("truncation_unknown")
                    ),
                    "next_cursor": next_cursor,
                    "unsupported_dimensions": ["file_evidence"]
                    + (["pending_proposals"] if active_scope.filtered else []),
                },
            }
            result_bytes = _canonical_bytes(response)
            if len(result_bytes) > MAX_QUERY_RESULT_BYTES:
                raise StoryEngineQueryError("capacity_exceeded", "query result exceeds the v1 limit")
            return response

    @staticmethod
    def _page_rows(
        key: str,
        rows: list[dict[str, Any]],
        *,
        limit: int,
        offsets: Mapping[str, int],
        next_offsets: dict[str, int],
    ) -> tuple[list[dict[str, Any]], bool]:
        offset = offsets.get(key, 0)
        if offset > len(rows):
            raise StoryEngineQueryError("invalid_request", "cursor offset exceeds its source")
        page = rows[offset : offset + limit]
        end = offset + len(page)
        has_more = end < len(rows)
        if has_more:
            next_offsets[key] = end
        return page, has_more

    @classmethod
    def _without_unverified_evidence(cls, value: Any) -> Any:
        if isinstance(value, Mapping):
            return {
                str(key): cls._without_unverified_evidence(item)
                for key, item in value.items()
                if str(key).lower() not in {"evidence", "evidence_json", "source_evidence"}
            }
        if isinstance(value, list):
            return [cls._without_unverified_evidence(item) for item in value]
        if isinstance(value, tuple):
            return [cls._without_unverified_evidence(item) for item in value]
        return value

    @classmethod
    def _page_timeline(
        cls,
        timeline: dict[str, Any] | None,
        *,
        limit: int,
        offsets: Mapping[str, int],
        next_offsets: dict[str, int],
    ) -> tuple[dict[str, Any] | None, bool]:
        if timeline is None:
            return None, False
        result = dict(timeline)
        truncated = False
        for key, cursor_key in (
            ("relationships", "timeline.relationships"),
            ("unplaced_relationships", "timeline.unplaced_relationships"),
            ("events", "timeline.events"),
            ("untimed_events", "timeline.untimed_events"),
            ("untimed_facts", "timeline.untimed_facts"),
        ):
            rows = list(result.get(key) or [])
            result[key], has_more = cls._page_rows(
                cursor_key, rows, limit=limit, offsets=offsets,
                next_offsets=next_offsets,
            )
            truncated = truncated or has_more
        entity_state = result.get("entity_state")
        if isinstance(entity_state, Mapping):
            state = dict(entity_state)
            fields = list(state.get("fields") or [])
            state["fields"], has_more = cls._page_rows(
                "timeline.entity_state.fields", fields, limit=limit,
                offsets=offsets, next_offsets=next_offsets,
            )
            result["entity_state"] = state
            truncated = truncated or has_more

        coverage = dict(result.get("coverage") or {})
        coverage.update(
            relationship_count=len(result.get("relationships") or []),
            unplaced_relationship_count=len(result.get("unplaced_relationships") or []),
            event_count=len(result.get("events") or []),
            untimed_event_count=len(result.get("untimed_events") or []),
            fact_count=len(result.get("untimed_facts") or []),
        )
        if isinstance(result.get("entity_state"), Mapping):
            coverage["state_field_count"] = len(
                result["entity_state"].get("fields") or []
            )
        truncation = dict(coverage.get("truncated") or {})
        for cursor_key in next_offsets:
            if cursor_key.startswith("timeline."):
                truncation[f"page.{cursor_key.removeprefix('timeline.')}"] = True
        coverage["truncated"] = truncation
        result["coverage"] = coverage
        return result, truncated

    def _scope_timeline_records(
        self,
        timeline: Mapping[str, Any],
        scope: StoryQueryScope,
        position_id: str | None,
    ) -> set[tuple[str, str]]:
        candidates: set[tuple[str, str]] = set()

        def add(record_type: str, row: Any) -> None:
            if isinstance(row, Mapping) and row.get("id"):
                candidates.add((record_type, str(row["id"])))

        for row in timeline.get("relationships", []):
            if isinstance(row, Mapping):
                add("relationship", row.get("relationship"))
                at_position = row.get("at_position")
                if isinstance(at_position, Mapping):
                    add("relationship_episode", at_position.get("episode"))
                for episode in row.get("episodes", []):
                    add("relationship_episode", episode)
        for row in timeline.get("unplaced_relationships", []):
            if isinstance(row, Mapping):
                add("relationship", row.get("relationship"))
                for episode in row.get("episodes", []):
                    add("relationship_episode", episode)
        for row in timeline.get("events", []) + timeline.get("untimed_events", []):
            if isinstance(row, Mapping):
                add("event", row.get("event"))
                for ref in row.get("storyline_refs", []):
                    if isinstance(ref, Mapping):
                        add("thread", {"id": ref.get("thread_id")})
                        add("thread_node", {"id": ref.get("node_id")})
        for row in timeline.get("untimed_facts", []):
            add("fact", row)

        if not candidates:
            return set()
        verdicts = self.store.filter_records_for_scope(
            sorted(candidates),
            viewer_entity_id=scope.viewer_entity_id,
            at_position_id=position_id,
            reader_position_id=scope.reader_position_id or position_id,
        )
        return {
            (str(row.get("record_type") or ""), str(row.get("record_id") or ""))
            for row in verdicts.get("allowed", [])
        }

    @staticmethod
    def _timeline_record_keys(timeline: Mapping[str, Any] | None) -> set[tuple[str, str]]:
        records: set[tuple[str, str]] = set()
        if not isinstance(timeline, Mapping):
            return records

        def add(record_type: str, row: Any) -> None:
            if isinstance(row, Mapping) and row.get("id"):
                records.add((record_type, str(row["id"])))

        for row in timeline.get("relationships", []):
            if isinstance(row, Mapping):
                add("relationship", row.get("relationship"))
                at_position = row.get("at_position")
                if isinstance(at_position, Mapping):
                    add("relationship_episode", at_position.get("episode"))
                for episode in row.get("episodes", []):
                    add("relationship_episode", episode)
        for row in timeline.get("unplaced_relationships", []):
            if isinstance(row, Mapping):
                add("relationship", row.get("relationship"))
                for episode in row.get("episodes", []):
                    add("relationship_episode", episode)
        for row in timeline.get("events", []) + timeline.get("untimed_events", []):
            if isinstance(row, Mapping):
                add("event", row.get("event"))
                for ref in row.get("storyline_refs", []):
                    if isinstance(ref, Mapping):
                        add("thread", {"id": ref.get("thread_id")})
                        add("thread_node", {"id": ref.get("node_id")})
        for row in timeline.get("untimed_facts", []):
            add("fact", row)
        position = timeline.get("position")
        if isinstance(position, Mapping):
            add("chapter", position.get("chapter"))
        return records

    def _cognition_projection(
        self,
        entity_id: str,
        scope: StoryQueryScope,
        *,
        at_position_id: str | None,
        reader_position_id: str | None,
        limit: int,
    ) -> tuple[list[dict[str, Any]], bool]:
        knower_id = scope.viewer_entity_id if scope.filtered else entity_id
        if not knower_id:
            return [], False
        rows = self.store.list_cognitions(
            knower_entity_id=knower_id, limit=min(MAX_QUERY_SOURCE_ROWS, limit)
        )
        position_ids = {str(at_position_id or "")}
        for row in rows:
            position_ids.update(
                str(row.get(key) or "")
                for key in ("from_position_id", "until_position_id")
            )
        with self.store.connection_scope() as connection:
            ordinals = self.store._ordinals(connection, position_ids)
        at_rank = ordinals.get(str(at_position_id or "")) if at_position_id else None

        visible: list[dict[str, Any]] = []
        for row in rows:
            state = self.store._cognition_is_active(row, at_rank, ordinals)
            if state is False:
                continue
            if scope.filtered:
                verdict = self.store.record_scope(
                    record_type=str(row.get("record_type") or ""),
                    record_id=str(row.get("record_id") or ""),
                    viewer_entity_id=scope.viewer_entity_id,
                    at_position_id=at_position_id,
                    reader_position_id=reader_position_id,
                )
                if not verdict.get("allowed"):
                    continue
            if state is None:
                if scope.filtered:
                    continue
                projected = {
                    "id": str(row.get("id") or ""),
                    "record_type": str(row.get("record_type") or ""),
                    "record_id": str(row.get("record_id") or ""),
                    "state": "unknown",
                }
            else:
                projected = dict(row)
                projected["state"] = "known"
            visible.append(projected)
            if len(visible) >= limit:
                break
        return visible, len(visible) >= limit

    def _disclosure_projection(
        self,
        related_records: set[tuple[str, str]],
        scope: StoryQueryScope,
        *,
        reader_position_id: str | None,
        limit: int,
    ) -> tuple[list[dict[str, Any]], bool]:
        visible: list[dict[str, Any]] = []
        ordered_records = sorted(related_records)
        record_scan_truncated = len(ordered_records) > MAX_QUERY_SOURCE_ROWS
        ordered_records = ordered_records[:MAX_QUERY_SOURCE_ROWS]
        scanned_rows = 0
        for record_type, record_id in ordered_records:
            remaining = limit - scanned_rows
            if remaining <= 0:
                return visible, True
            rows = self.store.list_disclosures(
                record_type=record_type,
                record_id=record_id,
                audience="reader",
                limit=min(MAX_QUERY_SOURCE_ROWS, remaining),
            )
            rows = list(rows)[:remaining]
            scanned_rows += len(rows)
            position_ids = {str(reader_position_id or "")}
            position_ids.update(str(row.get("position_id") or "") for row in rows)
            with self.store.connection_scope() as connection:
                ordinals = self.store._ordinals(connection, position_ids)
            reader_rank = ordinals.get(str(reader_position_id or "")) if reader_position_id else None
            for row in rows:
                disclosure_position = str(row.get("position_id") or "")
                disclosure_rank = ordinals.get(disclosure_position) if disclosure_position else None
                if reader_position_id:
                    if disclosure_rank is None or reader_rank is None:
                        if scope.filtered:
                            continue
                        state = "unknown"
                    elif disclosure_rank > reader_rank:
                        continue
                    else:
                        state = "known"
                elif disclosure_position:
                    if scope.filtered:
                        continue
                    state = "unknown"
                else:
                    state = "unanchored"
                if scope.filtered:
                    # Keep the disclosure fact and its position without carrying
                    # author notes or evidence text into the POV result.
                    projected = {
                        key: row[key]
                        for key in (
                            "id", "record_type", "record_id", "audience",
                            "position_id", "revision_id",
                        )
                        if key in row
                    }
                else:
                    projected = dict(row)
                projected["state"] = state
                visible.append(projected)
                if len(visible) >= limit:
                    return visible, True
            if scanned_rows >= limit:
                return visible, True
        return visible, record_scan_truncated

    def _proposal_projection(
        self, entity_id: str, scope: StoryQueryScope, *, limit: int
    ) -> tuple[list[dict[str, Any]], bool]:
        # Proposal payloads can contain text derived from a hidden chapter. The
        # existing Agent proposal reader has its own tree projection; until that
        # owner is shared with this service, do not expose candidate existence
        # through a POV query.
        if scope.filtered:
            return [], False
        rows = self.store.list_proposals(status="pending", limit=min(MAX_QUERY_SOURCE_ROWS, limit))

        def references_entity(value: Any) -> bool:
            reference_keys = {
                "entity_id", "subject_entity_id", "source_entity_id",
                "target_entity_id", "affected_entity_id",
            }
            if isinstance(value, Mapping):
                for key, item in value.items():
                    if key in reference_keys and str(item or "") == entity_id:
                        return True
                    if references_entity(item):
                        return True
            elif isinstance(value, (list, tuple)):
                return any(references_entity(item) for item in value)
            return False

        visible: list[dict[str, Any]] = []
        for row in rows:
            if not references_entity(row.get("affected")) and not references_entity(row.get("payload")):
                continue
            visible.append(dict(row))
            if len(visible) >= limit:
                break
        return visible, len(visible) >= limit or len(rows) >= limit

    @staticmethod
    def _withhold_private_records(timeline: Mapping[str, Any]) -> dict[str, Any]:
        """作者档也要挡 `private`（DEC-007）。

        那一类记录**连作者档也不进模型输入** —— 它写的是「作者自己知道但不想让模型
        拿去当材料」的东西。以前这里只在 `filtered` 时过滤，于是 author 档把
        `private` 关系的正文整条端了出来。

        只挡 `private`：其余照旧（作者本来就该看到全部）。
        """

        def is_private(row: Any) -> bool:
            """`visibility` 躺在**记录本身**里（`row["relationship"]["visibility"]`），
            不在外层包装上 —— 第一版查了外层，于是什么都没挡住。"""

            if not isinstance(row, Mapping):
                return False
            for key in ("relationship", "episode", "event", "fact"):
                inner = row.get(key)
                if isinstance(inner, Mapping) and str(inner.get("visibility") or "") == "private":
                    return True
            return str(row.get("visibility") or "") == "private"

        result = dict(timeline)
        for key in ("relationships", "unplaced_relationships"):
            rows = []
            for original in timeline.get(key) or []:
                if not isinstance(original, Mapping):
                    continue
                if is_private(original):
                    continue
                row = dict(original)
                row["episodes"] = [
                    item for item in original.get("episodes") or [] if not is_private(item)
                ]
                at_position = original.get("at_position")
                if isinstance(at_position, Mapping):
                    at_position = dict(at_position)
                    if is_private(at_position.get("episode")):
                        at_position.pop("episode", None)
                    row["at_position"] = at_position
                rows.append(row)
            result[key] = rows
        return result

    @staticmethod
    def _filter_timeline(
        timeline: Mapping[str, Any],
        allowed: set[tuple[str, str]],
        *,
        allow_entity_state: bool,
        filtered_scope: bool,
    ) -> dict[str, Any]:
        result = dict(timeline)

        def is_allowed(record_type: str, row: Any) -> bool:
            return isinstance(row, Mapping) and (record_type, str(row.get("id") or "")) in allowed

        relationships = []
        for original in timeline.get("relationships", []):
            if not isinstance(original, Mapping) or not is_allowed("relationship", original.get("relationship")):
                continue
            row = dict(original)
            row["episodes"] = [
                item for item in original.get("episodes", [])
                if is_allowed("relationship_episode", item)
            ]
            at_position = original.get("at_position")
            if isinstance(at_position, Mapping):
                at_position = dict(at_position)
                episode = at_position.get("episode")
                if episode and not is_allowed("relationship_episode", episode):
                    at_position["episode"] = None
                    at_position["status"] = "unknown"
                    at_position["reason"] = "position has no visible relationship episode"
                row["at_position"] = at_position
            relationships.append(row)
        result["relationships"] = relationships
        result["unplaced_relationships"] = [
            {
                **row,
                "episodes": [
                    item for item in row.get("episodes", [])
                    if is_allowed("relationship_episode", item)
                ],
            }
            for row in timeline.get("unplaced_relationships", [])
            if isinstance(row, Mapping) and is_allowed("relationship", row.get("relationship"))
        ]

        def visible_event_rows(rows: Any) -> list[dict[str, Any]]:
            visible: list[dict[str, Any]] = []
            for original in rows or []:
                if not isinstance(original, Mapping) or not is_allowed("event", original.get("event")):
                    continue
                row = dict(original)
                row["storyline_refs"] = [
                    ref for ref in original.get("storyline_refs", [])
                    if isinstance(ref, Mapping)
                    and ("thread", str(ref.get("thread_id") or "")) in allowed
                    and ("thread_node", str(ref.get("node_id") or "")) in allowed
                ]
                visible.append(row)
            return visible

        result["events"] = visible_event_rows(timeline.get("events"))
        result["untimed_events"] = visible_event_rows(timeline.get("untimed_events"))
        result["untimed_facts"] = [
            row for row in timeline.get("untimed_facts", []) if is_allowed("fact", row)
        ]
        if not allow_entity_state:
            entity_state = dict(result.get("entity_state") or {})
            entity_state.update(
                state="unknown",
                fields=[],
                reason="entity state is outside the active POV projection",
            )
            result["entity_state"] = entity_state
        coverage = dict(result.get("coverage") or {})
        coverage.update(
            relationship_count=len(result["relationships"]),
            unplaced_relationship_count=len(result["unplaced_relationships"]),
            event_count=len(result["events"]),
            untimed_event_count=len(result["untimed_events"]),
            fact_count=len(result["untimed_facts"]),
        )
        if not allow_entity_state:
            coverage["state_field_count"] = 0
        if filtered_scope:
            # Counts and cap flags from the unfiltered author projection would
            # disclose whether hidden records exist. The scoped projection can
            # report its visible page state, but source truncation is unknown.
            coverage["truncated"] = {}
            coverage["truncation_unknown"] = True
        result["coverage"] = coverage
        return result

    @staticmethod
    def _timeline_versions(timeline: Mapping[str, Any]) -> list[dict[str, str]]:
        versions: list[dict[str, str]] = []

        def add(record_type: str, row: Any) -> None:
            if isinstance(row, Mapping) and row.get("id"):
                versions.append(_source_version(record_type, row))

        for key, record_type in (("entity", "entity"), ("position", "position")):
            add(record_type, timeline.get(key))
        for key in ("relationships", "unplaced_relationships"):
            for row in timeline.get(key, []):
                if isinstance(row, Mapping):
                    add("relationship", row.get("relationship"))
                    at_position = row.get("at_position")
                    if isinstance(at_position, Mapping):
                        add("relationship_episode", at_position.get("episode"))
                    for episode in row.get("episodes", []):
                        add("relationship_episode", episode)
        position = timeline.get("position")
        if isinstance(position, Mapping):
            chapter = position.get("chapter")
            if isinstance(chapter, Mapping) and chapter.get("id"):
                versions.append(
                    {
                        "record_type": "chapter",
                        "record_id": str(chapter["id"]),
                        "revision_id": _sha256(chapter),
                    }
                )
        for row in timeline.get("events", []) + timeline.get("untimed_events", []):
            if isinstance(row, Mapping):
                add("event", row.get("event"))
                for ref in row.get("storyline_refs", []):
                    if not isinstance(ref, Mapping):
                        continue
                    if ref.get("thread_id"):
                        versions.append(
                            {
                                "record_type": "thread",
                                "record_id": str(ref["thread_id"]),
                                "revision_id": _sha256(
                                    {
                                        "id": ref["thread_id"],
                                        "title": ref.get("thread_title"),
                                    }
                                ),
                            }
                        )
                    if ref.get("node_id"):
                        versions.append(
                            {
                                "record_type": "thread_node",
                                "record_id": str(ref["node_id"]),
                                "revision_id": _sha256(ref),
                            }
                        )
        for row in timeline.get("untimed_facts", []):
            add("fact", row)
        entity = timeline.get("entity")
        entity_state = timeline.get("entity_state")
        if isinstance(entity, Mapping) and entity.get("id") and isinstance(entity_state, Mapping):
            versions.append(
                {
                    "record_type": "entity_state",
                    "record_id": str(entity["id"]),
                    "revision_id": _sha256(entity_state),
                }
            )
        return versions


__all__ = [
    "DEFAULT_QUERY_PAGE_SIZE",
    "MAX_QUERY_PAGE_SIZE",
    "SCHEMA_VERSION",
    "StoryEngineQueryError",
    "StoryEngineQueryService",
    "StoryQueryScope",
]
