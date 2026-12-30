"""Persistence helpers and payload normalization for chapter settlements.

Rows in ``story_chapter_settlements`` are strictly append-only and isolated by
``project_id``. Historical rows are never updated in place.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Mapping

from .story_blueprint_rules import (
    CONTINUITY_FIELD_MAX,
    CONTINUITY_ITEM_MAX,
    CONTINUITY_LIST_MAX,
    BlueprintValidationError,
)
from .story_state import _now

SETTLEMENT_ORIGINS = ("auto", "author")
SETTLEMENT_STATUSES = ("pending", "settled", "author_edited", "failed")
EFFECTIVE_STATUSES = ("author_edited", "settled")

DEVIATIONS_MAX = CONTINUITY_LIST_MAX
NEW_FACTS_MAX = 24
RESOLVED_THREADS_MAX = CONTINUITY_LIST_MAX


def _clean_text(raw: Any, field: str, *, limit: int = CONTINUITY_FIELD_MAX) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise BlueprintValidationError("settlement_invalid", f"{field} 必须是文本。")
    if "\x00" in raw:
        raise BlueprintValidationError("settlement_invalid", f"{field} 含非法字符。")
    cleaned = raw.strip()
    if len(cleaned) > limit:
        raise BlueprintValidationError("field_too_long", f"{field} 超出长度预算（≤{limit}）。")
    return cleaned


def _clean_list(raw: Any, field: str, *, max_items: int) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BlueprintValidationError("settlement_invalid", f"{field} 必须是数组。")
    if len(raw) > max_items:
        raise BlueprintValidationError("field_too_long", f"{field} 最多 {max_items} 项。")
    items: list[str] = []
    for index, item in enumerate(raw):
        if not isinstance(item, str):
            raise BlueprintValidationError("settlement_invalid", f"{field}[{index}] 必须是字符串。")
        if "\x00" in item:
            raise BlueprintValidationError("settlement_invalid", f"{field}[{index}] 含非法字符。")
        cleaned = item.strip()
        if not cleaned:
            continue
        if len(cleaned) > CONTINUITY_ITEM_MAX:
            raise BlueprintValidationError(
                "field_too_long",
                f"{field}[{index}] 超出长度预算（≤{CONTINUITY_ITEM_MAX}）。",
            )
        items.append(cleaned)
    return items


def normalize_settlement_payload(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalize a chapter settlement payload."""

    if not isinstance(raw, Mapping):
        raise BlueprintValidationError("settlement_invalid", "章节结算内容必须是对象。")

    raw_exit = raw.get("actual_exit_state")
    if raw_exit is None:
        exit_map: Mapping[str, Any] = {}
    elif isinstance(raw_exit, Mapping):
        exit_map = raw_exit
    else:
        raise BlueprintValidationError("settlement_invalid", "actual_exit_state 必须是对象。")

    actual_exit_state = {
        "time_anchor": _clean_text(exit_map.get("time_anchor"), "actual_exit_state.time_anchor"),
        "location": _clean_text(exit_map.get("location"), "actual_exit_state.location"),
        "pov_knowledge": _clean_list(
            exit_map.get("pov_knowledge"),
            "actual_exit_state.pov_knowledge",
            max_items=CONTINUITY_LIST_MAX,
        ),
        "open_threads": _clean_list(
            exit_map.get("open_threads"),
            "actual_exit_state.open_threads",
            max_items=CONTINUITY_LIST_MAX,
        ),
        "emotional_state": _clean_text(
            exit_map.get("emotional_state"), "actual_exit_state.emotional_state"
        ),
        "hook": _clean_text(exit_map.get("hook"), "actual_exit_state.hook"),
    }

    return {
        "actual_exit_state": actual_exit_state,
        "deviations": _clean_list(raw.get("deviations"), "deviations", max_items=DEVIATIONS_MAX),
        "new_facts": _clean_list(raw.get("new_facts"), "new_facts", max_items=NEW_FACTS_MAX),
        "resolved_threads": _clean_list(
            raw.get("resolved_threads"), "resolved_threads", max_items=RESOLVED_THREADS_MAX
        ),
    }


def _decode_row(row: Any) -> dict[str, Any]:
    data = dict(row)
    raw_payload = data.pop("payload_json", "{}")
    try:
        parsed = json.loads(raw_payload) if raw_payload else {}
    except (TypeError, json.JSONDecodeError):
        parsed = {}
    data["payload"] = parsed if isinstance(parsed, dict) else {}
    return data


def _table_exists(store: Any, connection: Any) -> bool:
    if hasattr(store, "_table_exists"):
        return bool(store._table_exists(connection, "story_chapter_settlements"))
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='story_chapter_settlements'"
    ).fetchone()
    return row is not None


def insert_settlement(
    store: Any,
    *,
    chapter_id: str,
    chapter_revision_id: str = "",
    based_on_content_hash: str = "",
    origin: str = "auto",
    status: str = "pending",
    payload: Mapping[str, Any] | None = None,
    error_code: str = "",
    error_message: str = "",
    model: str = "",
    provider: str = "",
    settlement_id: str | None = None,
) -> dict[str, Any]:
    """Append a new settlement observation row scoped to ``store.project_id``."""

    if origin not in SETTLEMENT_ORIGINS:
        raise ValueError(f"unsupported settlement origin: {origin}")
    if status not in SETTLEMENT_STATUSES:
        raise ValueError(f"unsupported settlement status: {status}")
    row_id = settlement_id or f"settle-{uuid.uuid4().hex}"
    now = _now()
    payload_dict = dict(payload) if isinstance(payload, Mapping) else {}
    payload_json = json.dumps(payload_dict, ensure_ascii=False)
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO story_chapter_settlements (
                id, project_id, chapter_id, chapter_revision_id, based_on_content_hash,
                origin, status, payload_json, error_code, error_message,
                model, provider, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row_id,
                store.project_id,
                str(chapter_id),
                str(chapter_revision_id or ""),
                str(based_on_content_hash or ""),
                origin,
                status,
                payload_json,
                str(error_code or ""),
                str(error_message or ""),
                str(model or ""),
                str(provider or ""),
                now,
                now,
            ),
        )
    return {
        "id": row_id,
        "project_id": store.project_id,
        "chapter_id": str(chapter_id),
        "chapter_revision_id": str(chapter_revision_id or ""),
        "based_on_content_hash": str(based_on_content_hash or ""),
        "origin": origin,
        "status": status,
        "payload": payload_dict,
        "error_code": str(error_code or ""),
        "error_message": str(error_message or ""),
        "model": str(model or ""),
        "provider": str(provider or ""),
        "created_at": now,
        "updated_at": now,
    }


def list_settlements(
    store: Any,
    chapter_id: str,
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Return newest-first settlements for a chapter within ``store.project_id``."""

    safe_limit = max(1, min(200, int(limit)))
    with store._connect() as connection:
        if not _table_exists(store, connection):
            return []
        rows = connection.execute(
            """
            SELECT * FROM story_chapter_settlements
            WHERE project_id = ? AND chapter_id = ?
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            (store.project_id, str(chapter_id), safe_limit),
        ).fetchall()
    return [_decode_row(row) for row in rows]


def get_latest_settlement(store: Any, chapter_id: str) -> dict[str, Any] | None:
    rows = list_settlements(store, chapter_id, limit=1)
    return rows[0] if rows else None


def list_effective_candidates(
    store: Any,
    chapter_id: str,
    *,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Return newest-first rows eligible to serve as an active handoff settlement."""

    safe_limit = max(1, min(200, int(limit)))
    with store._connect() as connection:
        if not _table_exists(store, connection):
            return []
        rows = connection.execute(
            """
            SELECT * FROM story_chapter_settlements
            WHERE project_id = ? AND chapter_id = ? AND status IN ('author_edited', 'settled')
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            (store.project_id, str(chapter_id), safe_limit),
        ).fetchall()
    return [_decode_row(row) for row in rows]
