"""Durable, project-scoped history search and session continuity helpers."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any, Iterable, Mapping

from .agent_history_search import (
    fts_history_expression,
    history_index_terms,
    history_query_parts,
    history_text_matches,
)
from .agent_store_util import _now


HISTORY_SEARCH_CANDIDATE_CAP = 2_000
HISTORY_SEARCH_RESULT_CAP = 50
HISTORY_OPEN_CHAR_CAP = 8_000
SESSION_SUMMARY_CHAR_CAP = 8_000


def _sha256(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _history_search_mode(connection: sqlite3.Connection, project_id: str) -> str:
    try:
        connection.execute("SELECT 1 FROM agent_v2_history_search_fts LIMIT 0")
        preferred = "fts5"
    except sqlite3.OperationalError:
        preferred = "sqlite_bigrams"
    row = connection.execute(
        "SELECT mode, needs_rebuild FROM agent_v2_history_index_state WHERE project_id = ?",
        (project_id,),
    ).fetchone()
    if row is None:
        connection.execute(
            """INSERT INTO agent_v2_history_index_state(project_id, mode, needs_rebuild, updated_at)
            VALUES (?, ?, 1, ?)""",
            (project_id, preferred, _now()),
        )
    elif str(row["mode"]) != preferred:
        connection.execute(
            """UPDATE agent_v2_history_index_state
            SET mode = ?, needs_rebuild = 1, updated_at = ? WHERE project_id = ?""",
            (preferred, _now(), project_id),
        )
    return preferred


def _set_history_index_state(
    connection: sqlite3.Connection,
    project_id: str,
    *,
    mode: str,
    needs_rebuild: bool | None = None,
) -> None:
    row = connection.execute(
        "SELECT needs_rebuild FROM agent_v2_history_index_state WHERE project_id = ?",
        (project_id,),
    ).fetchone()
    next_needs_rebuild = int(needs_rebuild) if needs_rebuild is not None else (
        int(row["needs_rebuild"]) if row is not None else 0
    )
    connection.execute(
        """INSERT INTO agent_v2_history_index_state(project_id, mode, needs_rebuild, updated_at)
        VALUES (?, ?, ?, ?) ON CONFLICT(project_id) DO UPDATE SET
          mode = excluded.mode, needs_rebuild = excluded.needs_rebuild,
          updated_at = excluded.updated_at""",
        (project_id, mode, next_needs_rebuild, _now()),
    )


def _replace_turn_history_connection(
    connection: sqlite3.Connection,
    *,
    project_id: str,
    session_id: str,
    turn_id: str,
    prompt: str,
    assistant_text: str,
    created_at: str,
) -> None:
    mode = _history_search_mode(connection, project_id)
    connection.execute(
        """DELETE FROM agent_v2_history_messages
        WHERE project_id = ? AND session_id = ? AND turn_id = ?""",
        (project_id, session_id, turn_id),
    )
    connection.execute(
        """DELETE FROM agent_v2_history_terms
        WHERE project_id = ? AND session_id = ? AND turn_id = ?""",
        (project_id, session_id, turn_id),
    )
    if mode == "fts5":
        try:
            connection.execute(
                """DELETE FROM agent_v2_history_search_fts
                WHERE project_id = ? AND session_id = ? AND turn_id = ?""",
                (project_id, session_id, turn_id),
            )
        except sqlite3.OperationalError:
            mode = "sqlite_bigrams"
            _set_history_index_state(connection, project_id, mode=mode, needs_rebuild=True)

    for speaker, content in (("user", str(prompt or "")), ("assistant", str(assistant_text or ""))):
        if not content.strip():
            continue
        terms = history_index_terms(content)
        content_hash = _sha256(content)
        connection.execute(
            """INSERT INTO agent_v2_history_messages(
                project_id, session_id, turn_id, speaker, content, content_sha256, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (project_id, session_id, turn_id, speaker, content, content_hash, created_at),
        )
        if mode == "fts5":
            expression = " ".join(terms)
            connection.execute(
                """INSERT INTO agent_v2_history_search_fts(
                    project_id, session_id, turn_id, speaker, terms
                ) VALUES (?, ?, ?, ?, ?)""",
                (project_id, session_id, turn_id, speaker, expression),
            )
        else:
            connection.executemany(
                """INSERT INTO agent_v2_history_terms(
                    project_id, session_id, turn_id, speaker, term
                ) VALUES (?, ?, ?, ?, ?)""",
                ((project_id, session_id, turn_id, speaker, term) for term in terms),
            )
    _set_history_index_state(connection, project_id, mode=mode)


def upsert_session_summary_connection(
    connection: sqlite3.Connection,
    *,
    project_id: str,
    session_id: str,
    source_turn_id: str,
    scope_fingerprint: str,
    summary_text: str,
    updated_at: str | None = None,
) -> dict[str, Any]:
    summary = str(summary_text or "").strip()[:SESSION_SUMMARY_CHAR_CAP]
    if not summary:
        return {}
    now = str(updated_at or _now())
    digest = _sha256(summary)
    existing = connection.execute(
        """SELECT * FROM agent_v2_session_summaries
        WHERE project_id = ? AND session_id = ?""",
        (project_id, session_id),
    ).fetchone()
    if existing is not None and (
        str(existing["source_turn_id"]) == source_turn_id
        and str(existing["scope_fingerprint"]) == scope_fingerprint
        and str(existing["summary_sha256"]) == digest
    ):
        row = existing
    else:
        connection.execute(
            """INSERT INTO agent_v2_session_summaries(
                project_id, session_id, source_turn_id, scope_fingerprint,
                summary_text, summary_sha256, version, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            ON CONFLICT(project_id, session_id) DO UPDATE SET
                source_turn_id = excluded.source_turn_id,
                scope_fingerprint = excluded.scope_fingerprint,
                summary_text = excluded.summary_text,
                summary_sha256 = excluded.summary_sha256,
                version = agent_v2_session_summaries.version + 1,
                updated_at = excluded.updated_at
            WHERE excluded.updated_at >= agent_v2_session_summaries.updated_at""",
            (
                project_id,
                session_id,
                source_turn_id,
                scope_fingerprint,
                summary,
                digest,
                now,
            ),
        )
        row = connection.execute(
            """SELECT * FROM agent_v2_session_summaries
            WHERE project_id = ? AND session_id = ?""",
            (project_id, session_id),
        ).fetchone()
    if row is None:
        return {}
    result = dict(row)
    result["summary"] = result.pop("summary_text")
    return result


def deterministic_session_summary(prompt: str, assistant_text: str) -> str:
    user_excerpt = " ".join(str(prompt or "").split())[:480]
    answer_excerpt = " ".join(str(assistant_text or "").split())
    if len(answer_excerpt) > 2_800:
        answer_excerpt = answer_excerpt[:2_600].rstrip() + "…" + answer_excerpt[-199:]
    blocks = []
    if user_excerpt:
        blocks.append(f"最近用户请求：{user_excerpt}")
    if answer_excerpt:
        blocks.append(f"最近回答线索：{answer_excerpt}")
    return "\n".join(blocks)[:SESSION_SUMMARY_CHAR_CAP]


def _excerpt(content: str, fragments: Iterable[str], *, radius: int = 100) -> str:
    lowered = content.casefold()
    start = next((lowered.find(fragment) for fragment in fragments if fragment and lowered.find(fragment) >= 0), 0)
    if start is None:
        start = 0
    left = max(0, start - radius)
    right = min(len(content), start + radius * 2)
    excerpt = content[left:right]
    if left:
        excerpt = "…" + excerpt
    if right < len(content):
        excerpt += "…"
    return excerpt[:320]


def _ensure_history_search_index(store: Any) -> str:
    with store._lock, store._connect() as connection:
        mode = _history_search_mode(connection, store.project_id)
        state = connection.execute(
            "SELECT needs_rebuild FROM agent_v2_history_index_state WHERE project_id = ?",
            (store.project_id,),
        ).fetchone()
        needs_rebuild = state is None or bool(state["needs_rebuild"])
    if needs_rebuild:
        rebuild_history_search_index(store)
        with store._connect() as connection:
            mode = _history_search_mode(connection, store.project_id)
    return mode


def rebuild_history_search_index(store: Any) -> dict[str, Any]:
    with store._lock, store._connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            mode = _history_search_mode(connection, store.project_id)
            connection.execute(
                "DELETE FROM agent_v2_history_messages WHERE project_id = ?",
                (store.project_id,),
            )
            connection.execute(
                "DELETE FROM agent_v2_history_terms WHERE project_id = ?",
                (store.project_id,),
            )
            if mode == "fts5":
                connection.execute(
                    "DELETE FROM agent_v2_history_search_fts WHERE project_id = ?",
                    (store.project_id,),
                )
            turns = connection.execute(
                """SELECT id, session_id, prompt, assistant_text, created_at
                FROM agent_v2_turns
                WHERE project_id = ? AND status = 'succeeded'
                ORDER BY created_at, id""",
                (store.project_id,),
            ).fetchall()
            indexed = 0
            for turn in turns:
                if not str(turn["prompt"] or "").strip() and not str(turn["assistant_text"] or "").strip():
                    continue
                _replace_turn_history_connection(
                    connection,
                    project_id=store.project_id,
                    session_id=str(turn["session_id"]),
                    turn_id=str(turn["id"]),
                    prompt=str(turn["prompt"] or ""),
                    assistant_text=str(turn["assistant_text"] or ""),
                    created_at=str(turn["created_at"] or _now()),
                )
                indexed += 1
            _set_history_index_state(
                connection,
                store.project_id,
                mode=mode,
                needs_rebuild=False,
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    return {"project_id": store.project_id, "indexed_turns": indexed, "mode": mode}


def search_history(
    store: Any,
    query: str,
    *,
    session_id: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    try:
        terms, fragments, short_query = history_query_parts(query)
    except ValueError as exc:
        return {"status": "invalid_query", "results": [], "detail": str(exc)}
    if not terms:
        return {"status": "query_too_short" if short_query else "empty_query", "results": []}
    if session_id is not None and store.get_session(str(session_id)) is None:
        return {"status": "not_found", "results": []}
    mode = _ensure_history_search_index(store)
    bounded_limit = max(1, min(int(limit), HISTORY_SEARCH_RESULT_CAP))
    candidate_cap = min(HISTORY_SEARCH_CANDIDATE_CAP, max(100, bounded_limit * 20))
    where_session = " AND message.session_id = ?" if session_id else ""
    session_values: tuple[str, ...] = (str(session_id),) if session_id else ()
    with store._connect() as connection:
        if mode == "fts5":
            expression = fts_history_expression(terms)
            rows = connection.execute(
                """SELECT message.project_id, message.session_id, message.turn_id,
                          message.speaker, message.content, message.created_at
                FROM agent_v2_history_search_fts AS search
                JOIN agent_v2_history_messages AS message
                  ON message.project_id = search.project_id
                 AND message.session_id = search.session_id
                 AND message.turn_id = search.turn_id
                 AND message.speaker = search.speaker
                WHERE search.terms MATCH ? AND search.project_id = ?"""
                + where_session
                + " ORDER BY message.created_at DESC, message.turn_id DESC LIMIT ?",
                (expression, store.project_id, *session_values, candidate_cap),
            ).fetchall()
        else:
            placeholders = ", ".join("?" for _ in terms)
            rows = connection.execute(
                """SELECT message.project_id, message.session_id, message.turn_id,
                          message.speaker, message.content, message.created_at
                FROM agent_v2_history_messages AS message
                JOIN agent_v2_history_terms AS term
                  ON term.project_id = message.project_id
                 AND term.session_id = message.session_id
                 AND term.turn_id = message.turn_id
                 AND term.speaker = message.speaker
                WHERE term.project_id = ? AND term.term IN ("""
                + placeholders
                + ")"
                + where_session
                + " GROUP BY message.project_id, message.session_id, message.turn_id, message.speaker "
                + "HAVING COUNT(DISTINCT term.term) = ? "
                + "ORDER BY message.created_at DESC, message.turn_id DESC LIMIT ?",
                (store.project_id, *terms, *session_values, len(terms), candidate_cap),
            ).fetchall()
    matches = [row for row in rows if history_text_matches(str(row["content"]), fragments)]
    matches.sort(key=lambda row: (str(row["created_at"]), str(row["turn_id"]), str(row["speaker"])), reverse=True)
    results = [
        {
            "project_id": str(row["project_id"]),
            "session_id": str(row["session_id"]),
            "turn_id": str(row["turn_id"]),
            "speaker": str(row["speaker"]),
            "excerpt": _excerpt(str(row["content"]), fragments),
            "content_length": len(str(row["content"])),
            "created_at": str(row["created_at"]),
            "retrieval_channel": "lexical_history",
            "exact_match": True,
        }
        for row in matches[:bounded_limit]
    ]
    return {"status": "ok", "results": results}


def open_history(
    store: Any,
    session_id: str,
    turn_id: str,
    *,
    speaker: str | None = None,
    max_chars: int = 4_000,
) -> dict[str, Any]:
    session_id = str(session_id or "").strip()
    turn_id = str(turn_id or "").strip()
    if not session_id or not turn_id or store.get_session(session_id) is None:
        return {"status": "not_found"}
    if speaker is not None and speaker not in {"user", "assistant"}:
        return {"status": "invalid_speaker"}
    cap = max(1, min(int(max_chars), HISTORY_OPEN_CHAR_CAP))
    with store._connect() as connection:
        values: tuple[Any, ...] = (store.project_id, session_id, turn_id)
        speaker_clause = " AND speaker = ?" if speaker else ""
        if speaker:
            values += (speaker,)
        rows = connection.execute(
            """SELECT project_id, session_id, turn_id, speaker, content, created_at
            FROM agent_v2_history_messages
            WHERE project_id = ? AND session_id = ? AND turn_id = ?"""
            + speaker_clause
            + " ORDER BY CASE speaker WHEN 'user' THEN 0 ELSE 1 END",
            values,
        ).fetchall()
    if not rows:
        return {"status": "not_found"}
    if speaker and len(rows) == 1:
        row = rows[0]
        content = str(row["content"])
        selected = content[:cap]
        return {
            "status": "ok",
            "project_id": str(row["project_id"]),
            "session_id": str(row["session_id"]),
            "turn_id": str(row["turn_id"]),
            "speaker": str(row["speaker"]),
            "content": selected,
            "content_length": len(content),
            "created_at": str(row["created_at"]),
            "truncated": len(selected) < len(content),
        }
    messages = []
    budget = cap
    for row in rows:
        content = str(row["content"])
        selected = content[:budget]
        messages.append(
            {
                "project_id": str(row["project_id"]),
                "session_id": str(row["session_id"]),
                "turn_id": str(row["turn_id"]),
                "speaker": str(row["speaker"]),
                "content": selected,
                "content_length": len(content),
                "created_at": str(row["created_at"]),
                "truncated": len(selected) < len(content),
            }
        )
        budget -= len(selected)
        if budget <= 0:
            break
    return {"status": "ok", "messages": messages, "truncated": any(item["truncated"] for item in messages)}
