"""Story-state chapter write-side repository (step 6b).

The store owns the connection/transaction; these functions receive it as
``store`` (duck-typed) and perform the domain reads/writes. ``story_state.py``
keeps same-signature facades, so no caller changes.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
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


def create_chapter(store: Any, *, note_path: str, title: str, content_hash: str='', content_length: int=0, content: str='', status: str='planned', pov_entity_id: str | None=None, participant_entity_ids: Iterable[str] | None=None, contract: Mapping[str, Any] | None=None, author: str='author') -> dict[str, Any]:
        note_path = store._required_text(note_path, "note_path").replace("\\", "/")
        title = store._required_text(title, "title")
        if status not in CHAPTER_STATUSES:
            raise StoryStateError(f"unsupported chapter status: {status}")
        if not isinstance(content_length, int) or content_length < 0:
            raise StoryStateError("content_length must be a non-negative integer")
        participant_ids = store._validate_chapter_entity_ids(
            pov_entity_id=pov_entity_id,
            participant_entity_ids=participant_entity_ids,
        )
        normalized_pov = (
            store._required_text(pov_entity_id, "pov_entity_id")
            if pov_entity_id is not None
            else None
        )
        normalized_contract = dict(contract or {})
        normalized_author = store._required_text(author, "author")
        chapter_id = store._new_id("chapter")
        revision_id = store._new_id("chapter_rev")
        now = _now()
        try:
            with store._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO chapters
                    (id, project_id, note_path, title, status, pov_entity_id,
                     participant_entity_ids_json, contract_json, current_revision_id,
                     content_hash, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chapter_id,
                        store.project_id,
                        note_path,
                        title,
                        status,
                        normalized_pov,
                        json.dumps(participant_ids, ensure_ascii=False),
                        json.dumps(normalized_contract, ensure_ascii=False),
                        revision_id,
                        str(content_hash or ""),
                        now,
                        now,
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO chapter_revisions
                    (id, chapter_id, project_id, base_revision_id, content_hash,
                     content_length, content, author, created_at)
                    VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?)
                    """,
                    (
                        revision_id,
                        chapter_id,
                        store.project_id,
                        str(content_hash or ""),
                        content_length,
                        str(content or ""),
                        normalized_author,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise StoryStateError("chapter already exists for this note path") from exc
        return store.get_chapter(chapter_id)  # type: ignore[return-value]


def get_chapter(store: Any, chapter_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM chapters WHERE id = ? AND project_id = ?",
                (chapter_id, store.project_id),
            ).fetchone()
        return store._chapter(row) if row else None


def find_chapter_by_note_path(store: Any, note_path: str) -> dict[str, Any] | None:
        """The chapter whose body lives at this path, if any owns it.

        `UNIQUE(project_id, note_path)` makes this an indexed point lookup, which is
        what lets the write layer ask "am I about to edit a chapter?" on every save.
        """
        normalized = str(note_path or "").strip().replace("\\", "/")
        if not normalized:
            return None
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM chapters WHERE project_id = ? AND note_path = ?",
                (store.project_id, normalized),
            ).fetchone()
        return store._chapter(row) if row else None


def list_chapters(store: Any, *, status: str | None=None) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [store.project_id]
        if status:
            if status not in CHAPTER_STATUSES:
                raise StoryStateError(f"unsupported chapter status: {status}")
            clauses.append("status = ?")
            params.append(status)
        with store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM chapters WHERE {' AND '.join(clauses)} "
                "ORDER BY updated_at, id",
                params,
            ).fetchall()
        return [store._chapter(row) for row in rows]


def chapter_sequence(store: Any, *, status: str | None=None) -> list[dict[str, Any]]:
        """章节的**稿件顺序**（`note_path` 的自然序），与"最后动过哪一篇"无关。

        `list_chapters()` 排的是 `updated_at, id` —— 那是"最近改动"这一问的答案。
        两问共用一个读法会出事：打包层原先拿列表位置当"这一章之前的正文"，
        于是作者重排（改名 + `update_chapter_note_path`）之后，"前文"会随最后编辑的那一篇漂，
        实测能把前文漂成空集（DEV-20260926-019）。
        """

        return sorted(
            store.list_chapters(status=status),
            key=lambda item: store._note_path_key(str(item.get("note_path") or item["id"])),
        )


def chapter_id_by_note_path(store: Any) -> dict[str, str]:
        """笔记路径 → 章节 id。正文有两条入口（按章读、按文件读），身份只能在这一处认。

        检索与打包回来的笔记块只带 `path`，没有记录身份；不给它补上"这是哪一章"，
        同一份正文就会绕开按章那道闸 —— DEV-20260926-027 在工具面和打包层各实测到一处。
        """

        with store._connect() as connection:
            rows = connection.execute(
                "SELECT id, note_path FROM chapters WHERE project_id = ?", (store.project_id,)
            ).fetchall()
        index: dict[str, str] = {}
        for row in rows:
            note_path = str(row["note_path"] or "").strip().replace("\\", "/")
            if note_path:
                index[note_path] = str(row["id"])
        return index


def list_chapter_revisions(store: Any, chapter_id: str) -> list[dict[str, Any]]:
        if store.get_chapter(chapter_id) is None:
            raise StoryStateError("chapter not found")
        with store._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, chapter_id, project_id, base_revision_id, content_hash,
                       content_length, author, created_at
                FROM chapter_revisions
                WHERE chapter_id = ? AND project_id = ?
                ORDER BY created_at, id
                """,
                (chapter_id, store.project_id),
            ).fetchall()
        return [store._chapter_revision(row) for row in rows]


def get_chapter_revision(store: Any, *, chapter_id: str, revision_id: str) -> dict[str, Any]:
    """One revision with its body. Cross-project reads are refused."""

    if store.get_chapter(chapter_id) is None:
        raise StoryStateError("chapter not found")
    with store._connect() as connection:
        row = connection.execute(
            """
            SELECT id, chapter_id, project_id, base_revision_id, content_hash,
                   content_length, content, author, created_at
            FROM chapter_revisions
            WHERE id = ? AND chapter_id = ? AND project_id = ?
            """,
            (str(revision_id or "").strip(), chapter_id, store.project_id),
        ).fetchone()
    if row is None:
        raise StoryStateError("chapter revision not found")
    return store._chapter_revision(row)


def chapter_activity(
    store: Any,
    *,
    days: int = 371,
    timezone_offset_minutes: int = 0,
) -> dict[str, Any]:
        if not isinstance(days, int) or not 1 <= days <= 371:
            raise StoryStateError("activity days must be between 1 and 371")
        if not isinstance(timezone_offset_minutes, int) or not -720 <= timezone_offset_minutes <= 840:
            raise StoryStateError("activity timezone offset is outside the supported range")

        modifier = f"{timezone_offset_minutes:+d} minutes"
        local_today = (datetime.now(timezone.utc) + timedelta(minutes=timezone_offset_minutes)).date()
        since = (local_today - timedelta(days=days - 1)).isoformat()
        has_body = "(content_length > 0 OR base_revision_id IS NOT NULL)"

        with store._connect() as connection:
            total = connection.execute(
                f"""
                SELECT COUNT(*) AS revision_count, COUNT(DISTINCT chapter_id) AS chapter_count
                FROM chapter_revisions
                WHERE project_id = ? AND {has_body}
                """,
                (store.project_id,),
            ).fetchone()
            rows = connection.execute(
                f"""
                SELECT date(created_at, ?) AS activity_date,
                       COUNT(*) AS revision_count,
                       COUNT(DISTINCT chapter_id) AS chapter_count
                FROM chapter_revisions
                WHERE project_id = ?
                  AND {has_body}
                  AND date(created_at, ?) >= ?
                GROUP BY activity_date
                ORDER BY activity_date
                """,
                (modifier, store.project_id, modifier, since),
            ).fetchall()
            first_activity_rows = connection.execute(
                f"""
                SELECT first_activity_date AS activity_date, COUNT(*) AS chapter_count
                FROM (
                    SELECT chapter_id, MIN(date(created_at, ?)) AS first_activity_date
                    FROM chapter_revisions
                    WHERE project_id = ? AND {has_body}
                    GROUP BY chapter_id
                )
                WHERE first_activity_date >= ? AND first_activity_date <= ?
                GROUP BY first_activity_date
                """,
                (modifier, store.project_id, since, local_today.isoformat()),
            ).fetchall()

        first_activity_by_date = {
            str(row["activity_date"]): int(row["chapter_count"])
            for row in first_activity_rows
            if row["activity_date"] is not None
        }

        return {
            "days": [
                {
                    "date": str(row["activity_date"]),
                    "revision_count": int(row["revision_count"]),
                    "chapter_count": int(row["chapter_count"]),
                    "first_activity_chapter_count": first_activity_by_date.get(str(row["activity_date"]), 0),
                }
                for row in rows
                if row["activity_date"] is not None
            ],
            "total": {
                "revision_count": int(total["revision_count"]),
                "chapter_count": int(total["chapter_count"]),
            },
        }


def update_chapter_note_path(store: Any, chapter_id: str, new_note_path: str) -> dict[str, Any] | None:
        """Re-point a chapter at its file after an application-initiated move/rename.

        `chapters.note_path` is what the chapter adapter opens, and the table has
        `UNIQUE(project_id, note_path)`. Nothing used to update it, so moving a
        chapter file left the chapter reading a path that no longer existed
        (audit F04: `content_available` flipped to false). This changes only the
        location; the chapter id, its revisions and its content hash are untouched.
        """
        normalized = str(new_note_path or "").strip().replace("\\", "/")
        if not normalized:
            raise StoryStateError("note_path is required")
        with store.transaction() as connection:
            existing = connection.execute(
                "SELECT id FROM chapters WHERE project_id = ? AND note_path = ?",
                (store.project_id, normalized),
            ).fetchone()
            if existing is not None and existing["id"] != chapter_id:
                raise StoryStateError(f"chapter already owns note_path: {normalized}")
            cursor = connection.execute(
                "UPDATE chapters SET note_path = ?, updated_at = ? "
                "WHERE project_id = ? AND id = ?",
                (normalized, _now(), store.project_id, chapter_id),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute(
                "SELECT * FROM chapters WHERE project_id = ? AND id = ?",
                (store.project_id, chapter_id),
            ).fetchone()
        return dict(row) if row else None


def update_chapter(store: Any, chapter_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, content_hash: str | None=None, content_length: int | None=None, author: str='author', **changes: Any) -> dict[str, Any]:
        allowed = {
            "title",
            "status",
            "pov_entity_id",
            "participant_entity_ids",
            "contract",
        }
        # 2026-11-28：`content` 是**修订正文**，不是章节字段 —— 它只进
        # `chapter_revisions.content`，不进 `chapters` 表。所以从 `changes` 里
        # 摘出来单独用，不参与 `allowed` 校验。
        revision_content = str(changes.pop("content", "") or "")
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported chapter fields: {', '.join(sorted(unknown))}")
        current = store.get_chapter(chapter_id)
        if current is None:
            raise StoryStateError("chapter not found")
        if expected_revision_id is not None and expected_revision_id != current["current_revision_id"]:
            raise StoryStateError(
                f"revision conflict: expected {expected_revision_id}, current {current['current_revision_id']}"
            )
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the fact row is stale", status=409
            )

        merged = {
            "title": current["title"],
            "status": current["status"],
            "pov_entity_id": current["pov_entity_id"],
            "participant_entity_ids": current["participant_entity_ids"],
            "contract": current["contract"],
        }
        merged.update(changes)
        merged["title"] = store._required_text(merged["title"], "title")
        if merged["status"] not in CHAPTER_STATUSES:
            raise StoryStateError(f"unsupported chapter status: {merged['status']}")
        participants = store._validate_chapter_entity_ids(
            pov_entity_id=merged["pov_entity_id"],
            participant_entity_ids=merged["participant_entity_ids"],
        )
        normalized_pov = (
            store._required_text(merged["pov_entity_id"], "pov_entity_id")
            if merged["pov_entity_id"] is not None
            else None
        )
        normalized_contract = dict(merged["contract"] or {})
        updated_at = _now()
        assignments = [
            "title = ?",
            "status = ?",
            "pov_entity_id = ?",
            "participant_entity_ids_json = ?",
            "contract_json = ?",
            "updated_at = ?",
        ]
        values: list[Any] = [
            merged["title"],
            merged["status"],
            normalized_pov,
            json.dumps(participants, ensure_ascii=False),
            json.dumps(normalized_contract, ensure_ascii=False),
            updated_at,
        ]
        new_revision_id: str | None = None
        if content_hash is not None:
            if content_length is None:
                raise StoryStateError("content_length is required with content_hash")
            if not isinstance(content_length, int) or content_length < 0:
                raise StoryStateError("content_length must be a non-negative integer")
            normalized_author = store._required_text(author, "author")
            new_revision_id = store._new_id("chapter_rev")
            assignments[0:0] = [
                "current_revision_id = ?",
                "content_hash = ?",
            ]
            values[0:0] = [new_revision_id, str(content_hash)]

        where = "id = ? AND project_id = ?"
        where_values: list[Any] = [chapter_id, store.project_id]
        if expected_revision_id is not None:
            where += " AND current_revision_id = ?"
            where_values.append(expected_revision_id)
        if expected_updated_at is not None:
            where += " AND updated_at = ?"
            where_values.append(expected_updated_at)

        with store._connect() as connection:
            if new_revision_id is not None:
                connection.execute(
                    """
                    INSERT INTO chapter_revisions
                    (id, chapter_id, project_id, base_revision_id, content_hash,
                     content_length, content, author, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_revision_id,
                        chapter_id,
                        store.project_id,
                        current["current_revision_id"],
                        str(content_hash),
                        content_length,
                        revision_content,
                        normalized_author,
                        updated_at,
                    ),
                )
            cursor = connection.execute(
                f"UPDATE chapters SET {', '.join(assignments)} WHERE {where}",
                (*values, *where_values),
            )
            if cursor.rowcount != 1:
                raise StoryStateError("revision conflict: chapter changed before it was saved")
        return store.get_chapter(chapter_id)  # type: ignore[return-value]
