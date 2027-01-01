"""Blueprint persistence — heads, revisions, drafts and operations.

The **store owns the connection and the transaction**; these functions receive it
and only read/write rows. That split is what lets a chapter adoption do
"validate → update the chapter contract → append the revision → mark the draft →
persist the receipt → commit" inside one ``store.transaction(immediate=True)``
without this module ever opening a second SQLite connection or committing twice.

Conventions every query here follows:

* ``project_id`` is always in the ``WHERE`` clause, and a scope/id is filtered
  before any ``LIMIT`` — a cross-project row is not "hidden by pagination", it is
  unreadable.
* Content and metadata are stored as canonical JSON (``story_canonical``), so a
  hash computed at write time can be re-derived byte-for-byte at read time.
* Revisions are append-only: nothing in this module updates one.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from .story_canonical import canonical_json


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json(value: Any, default: Any) -> str:
    if value is None:
        value = default
    if isinstance(value, str):
        return value
    return canonical_json(value)


def _decode(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    if not isinstance(value, str):
        return default
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed is not None else default


def _head(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    item = dict(row)
    return {
        "scope_key": item.get("scope_key"),
        "chapter_id": item.get("chapter_id"),
        "current_revision_id": item.get("current_revision_id"),
        "updated_at": item.get("updated_at") or "",
    }


def _revision(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    item = dict(row)
    item["content"] = _decode(item.pop("content_json", None), {})
    item["source"] = _decode(item.pop("source_json", None), {})
    return item


def _draft(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    item = dict(row)
    item["content"] = _decode(item.pop("content_json", None), {})
    item["source"] = _decode(item.pop("source_json", None), None)
    item["dependency"] = _decode(item.pop("dependency_json", None), {})
    item["freshness"] = _decode(item.pop("freshness_json", None), {})
    item["revision"] = int(item.get("revision") or 0)
    return item


def _operation(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    item = dict(row)
    item["receipt"] = _decode(item.pop("receipt_json", None), {})
    return item


# --- reads ---------------------------------------------------------------------------


def get_head(store: Any, scope_key: str) -> dict[str, Any] | None:
    with store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM story_blueprint_heads WHERE project_id = ? AND scope_key = ?",
            (store.project_id, scope_key),
        ).fetchone()
    return _head(row)


def get_revision(store: Any, revision_id: str) -> dict[str, Any] | None:
    with store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM story_blueprint_revisions WHERE project_id = ? AND id = ?",
            (store.project_id, revision_id),
        ).fetchone()
    return _revision(row)


def get_revisions(store: Any, revision_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Batch lookup so a chapter directory costs one query per chunk, not an N+1 scan."""

    ids = [str(item) for item in revision_ids if item]
    if not ids:
        return {}
    result: dict[str, dict[str, Any]] = {}
    with store._connect() as connection:
        # Chunked so a large directory never builds an unbounded IN (...) list.
        for start in range(0, len(ids), 200):
            chunk = ids[start : start + 200]
            marks = ", ".join("?" for _ in chunk)
            rows = connection.execute(
                f"SELECT * FROM story_blueprint_revisions "
                f"WHERE project_id = ? AND id IN ({marks})",
                (store.project_id, *chunk),
            ).fetchall()
            for row in rows:
                item = _revision(row)
                if item is not None:
                    result[str(item["id"])] = item
    return result


def list_revisions(
    store: Any,
    scope_key: str,
    *,
    limit: int,
    after: tuple[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Newest first. ``after`` is the (adopted_at, id) anchor of the last row shown."""

    query = (
        "SELECT * FROM story_blueprint_revisions "
        "WHERE project_id = ? AND scope_key = ?"
    )
    params: list[Any] = [store.project_id, scope_key]
    if after is not None:
        query += " AND (adopted_at < ? OR (adopted_at = ? AND id < ?))"
        params.extend([after[0], after[0], after[1]])
    query += " ORDER BY adopted_at DESC, id DESC LIMIT ?"
    params.append(int(limit))
    with store._connect() as connection:
        rows = connection.execute(query, tuple(params)).fetchall()
    return [item for item in (_revision(row) for row in rows) if item is not None]


def get_draft(store: Any, draft_id: str) -> dict[str, Any] | None:
    with store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM story_blueprint_drafts WHERE project_id = ? AND id = ?",
            (store.project_id, draft_id),
        ).fetchone()
    return _draft(row)


def list_drafts(
    store: Any,
    scope_key: str,
    *,
    limit: int,
    after: tuple[str, str] | None = None,
    statuses: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    query = "SELECT * FROM story_blueprint_drafts WHERE project_id = ? AND scope_key = ?"
    params: list[Any] = [store.project_id, scope_key]
    if statuses:
        marks = ", ".join("?" for _ in statuses)
        query += f" AND status IN ({marks})"
        params.extend(statuses)
    if after is not None:
        query += " AND (updated_at < ? OR (updated_at = ? AND id < ?))"
        params.extend([after[0], after[0], after[1]])
    query += " ORDER BY updated_at DESC, id DESC LIMIT ?"
    params.append(int(limit))
    with store._connect() as connection:
        rows = connection.execute(query, tuple(params)).fetchall()
    return [item for item in (_draft(row) for row in rows) if item is not None]


def list_pending_drafts(store: Any, *, limit: int) -> list[dict[str, Any]]:
    """跨 scope 的待处理提案，最新的在前。

    版本管理页的收件箱要一次看到全书与各章的提案；按 scope 过滤的 `list_drafts`
    做不到这件事（作者得先把编辑器切到那一章）。
    """

    with store._connect() as connection:
        rows = connection.execute(
            "SELECT * FROM story_blueprint_drafts"
            " WHERE project_id = ? AND status = 'proposed'"
            " ORDER BY updated_at DESC, id DESC LIMIT ?",
            (store.project_id, int(limit)),
        ).fetchall()
    return [item for item in (_draft(row) for row in rows) if item is not None]


def get_operation(store: Any, operation_id: str) -> dict[str, Any] | None:
    with store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM story_blueprint_operations WHERE project_id = ? AND operation_id = ?",
            (store.project_id, operation_id),
        ).fetchone()
    return _operation(row)


def chapter_exists(store: Any, chapter_id: str) -> bool:
    """Same-project validation for a chapter scope — not a single-column FK guess."""

    with store._connect() as connection:
        row = connection.execute(
            "SELECT 1 FROM chapters WHERE project_id = ? AND id = ?",
            (store.project_id, chapter_id),
        ).fetchone()
    return row is not None


def scope_row_counts(store: Any, scope_key: str) -> dict[str, int]:
    """Counts per blueprint table for one scope; used by lifecycle tests and cleanup."""

    counts: dict[str, int] = {}
    with store._connect() as connection:
        for table in ("story_blueprint_drafts", "story_blueprint_revisions"):
            row = connection.execute(
                f"SELECT COUNT(*) FROM {table} WHERE project_id = ? AND scope_key = ?",
                (store.project_id, scope_key),
            ).fetchone()
            counts[table] = int(row[0]) if row else 0
        row = connection.execute(
            "SELECT COUNT(*) FROM story_blueprint_heads WHERE project_id = ? AND scope_key = ?",
            (store.project_id, scope_key),
        ).fetchone()
        counts["story_blueprint_heads"] = int(row[0]) if row else 0
    return counts


# --- writes (the caller owns the transaction) ---------------------------------------


def upsert_head(
    store: Any,
    *,
    scope_key: str,
    chapter_id: str | None,
    current_revision_id: str | None,
    timestamp: str | None = None,
) -> None:
    stamp = timestamp or now()
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO story_blueprint_heads
            (project_id, scope_key, chapter_id, current_revision_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (project_id, scope_key) DO UPDATE SET
                chapter_id = excluded.chapter_id,
                current_revision_id = excluded.current_revision_id,
                updated_at = excluded.updated_at
            """,
            (store.project_id, scope_key, chapter_id, current_revision_id, stamp, stamp),
        )


def insert_revision(
    store: Any,
    *,
    revision_id: str,
    scope_key: str,
    content: Mapping[str, Any],
    content_hash: str,
    parent_revision_id: str | None,
    draft_id: str | None,
    source: Mapping[str, Any] | None,
    adopted_at: str | None = None,
) -> None:
    stamp = adopted_at or now()
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO story_blueprint_revisions
            (id, project_id, scope_key, content_json, content_hash, parent_revision_id,
             draft_id, source_json, adopted_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                revision_id,
                store.project_id,
                scope_key,
                _json(content, {}),
                content_hash,
                parent_revision_id,
                draft_id,
                _json(source, {}),
                stamp,
                stamp,
            ),
        )


def insert_draft(
    store: Any,
    *,
    draft_id: str,
    scope_key: str,
    revision: int,
    origin: str,
    status: str,
    content: Mapping[str, Any],
    content_hash: str,
    base_content_hash: str,
    base_adopted_revision_id: str | None,
    base_book_revision_id: str | None,
    source: Mapping[str, Any] | None = None,
    dependency: Mapping[str, Any] | None = None,
    freshness: Mapping[str, Any] | None = None,
) -> None:
    stamp = now()
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO story_blueprint_drafts
            (id, project_id, scope_key, revision, origin, status, content_json, content_hash,
             base_content_hash, base_adopted_revision_id, base_book_revision_id, source_json,
             dependency_json, freshness_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                draft_id,
                store.project_id,
                scope_key,
                int(revision),
                origin,
                status,
                _json(content, {}),
                content_hash,
                base_content_hash,
                base_adopted_revision_id,
                base_book_revision_id,
                _json(source, None),
                _json(dependency, {}),
                _json(freshness, {"state": "fresh", "reason": ""}),
                stamp,
                stamp,
            ),
        )


def update_draft(
    store: Any,
    draft_id: str,
    *,
    expected_revision: int,
    status: str,
    content: Mapping[str, Any] | None = None,
    content_hash: str | None = None,
    base_content_hash: str | None = None,
    base_adopted_revision_id: str | None = None,
    base_book_revision_id: str | None = None,
    source: Mapping[str, Any] | None = None,
    dependency: Mapping[str, Any] | None = None,
    freshness: Mapping[str, Any] | None = None,
) -> bool:
    """CAS on the draft revision; returns False when the draft moved under the caller."""

    assignments = ["revision = revision + 1", "status = ?", "updated_at = ?"]
    values: list[Any] = [status, now()]
    if content is not None:
        assignments.append("content_json = ?")
        values.append(_json(content, {}))
    if content_hash is not None:
        assignments.append("content_hash = ?")
        values.append(content_hash)
    if base_content_hash is not None:
        assignments.append("base_content_hash = ?")
        values.append(base_content_hash)
    if base_adopted_revision_id is not None:
        assignments.append("base_adopted_revision_id = ?")
        values.append(base_adopted_revision_id)
    if base_book_revision_id is not None:
        assignments.append("base_book_revision_id = ?")
        values.append(base_book_revision_id)
    if source is not None:
        assignments.append("source_json = ?")
        values.append(_json(source, None))
    if dependency is not None:
        assignments.append("dependency_json = ?")
        values.append(_json(dependency, {}))
    if freshness is not None:
        assignments.append("freshness_json = ?")
        values.append(_json(freshness, {"state": "fresh", "reason": ""}))

    with store._connect() as connection:
        cursor = connection.execute(
            f"UPDATE story_blueprint_drafts SET {', '.join(assignments)} "
            "WHERE project_id = ? AND id = ? AND revision = ?",
            (*values, store.project_id, draft_id, int(expected_revision)),
        )
        return cursor.rowcount == 1


def insert_operation(
    store: Any,
    *,
    operation_id: str,
    kind: str,
    input_fingerprint: str,
    status: str,
    receipt: Mapping[str, Any],
) -> None:
    stamp = now()
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO story_blueprint_operations
            (project_id, operation_id, input_fingerprint, kind, status, receipt_json,
             created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                store.project_id,
                operation_id,
                input_fingerprint,
                kind,
                status,
                _json(receipt, {}),
                stamp,
                stamp,
            ),
        )


def delete_scope(store: Any, scope_key: str) -> dict[str, int]:
    """Drop one scope's planning rows (drafts/revisions first, then the head)."""

    counts: dict[str, int] = {}
    with store._connect() as connection:
        for table in ("story_blueprint_drafts", "story_blueprint_revisions"):
            cursor = connection.execute(
                f"DELETE FROM {table} WHERE project_id = ? AND scope_key = ?",
                (store.project_id, scope_key),
            )
            counts[table] = cursor.rowcount
        cursor = connection.execute(
            "DELETE FROM story_blueprint_heads WHERE project_id = ? AND scope_key = ?",
            (store.project_id, scope_key),
        )
        counts["story_blueprint_heads"] = cursor.rowcount
    return counts


def character_voice_pages(store: Any, query: str):
    """Stream only active profile voices. Apply visibility before counting or paging."""
    with store._connect() as connection:
        cursor = connection.execute(
            """
            SELECT p.entity_id, e.name, p.speech_traits, p.catchphrases, p.taboo_phrases, p.dialogue_example
            FROM story_entity_profiles p JOIN entities e ON e.id = p.entity_id AND e.project_id = p.project_id
            WHERE p.project_id = ? AND e.kind = 'character' AND e.status = 'active'
              AND (p.speech_traits IS NOT NULL OR p.catchphrases IS NOT NULL
                   OR p.taboo_phrases IS NOT NULL OR p.dialogue_example IS NOT NULL)
              AND (instr(lower(e.name), lower(?)) OR instr(lower(e.aliases_json), lower(?)))
            ORDER BY lower(e.name), e.id
            """, (store.project_id, query, query),
        )
        while rows := cursor.fetchmany(200):
            yield rows
