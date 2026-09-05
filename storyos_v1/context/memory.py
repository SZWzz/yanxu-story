"""Persistent, revision-bound memory projections for whole-book retrieval."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any
import uuid

from ..storage.db import ProjectSession, json_dumps


class MemoryError(RuntimeError):
    """Raised when a memory projection cannot be created safely."""


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _fingerprint(value: object) -> str:
    return hashlib.sha256(json_dumps(value).encode("utf-8")).hexdigest()


def _lexical_terms(value: str) -> str:
    return " ".join(sorted(set(re.findall(r"[\w-]+", value.lower(), flags=re.UNICODE))))


def _chapter(session: ProjectSession, chapter_id: str, revision_id: str | None = None) -> Any:
    connection = session.connect()
    try:
        if revision_id:
            row = connection.execute(
                """SELECT c.id, c.title, c.pov, c.display_order, r.id, r.body
                   FROM chapters c JOIN chapter_revisions r ON r.chapter_id = c.id
                   WHERE c.project_id = ? AND c.id = ? AND r.id = ?""",
                (session.project_id, chapter_id, revision_id),
            ).fetchone()
        else:
            row = connection.execute(
                """SELECT c.id, c.title, c.pov, c.display_order, r.id, r.body
                   FROM chapters c JOIN chapter_revisions r ON r.id = c.current_revision_id
                   WHERE c.project_id = ? AND c.id = ?""",
                (session.project_id, chapter_id),
            ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise MemoryError("chapter_revision_not_found" if revision_id else "chapter_not_found")
    return row


def update_chapter_memory(session: ProjectSession, *, chapter_revision_id: str, summary: dict, source_refs: list[dict]) -> dict:
    if not isinstance(summary, dict) or not isinstance(source_refs, list):
        raise MemoryError("summary and source_refs are required")
    connection = session.connect()
    try:
        row = connection.execute(
            """SELECT c.id, c.title, c.pov, c.display_order, r.id, r.body
               FROM chapter_revisions r JOIN chapters c ON c.id = r.chapter_id
               WHERE r.id = ? AND r.project_id = ?""",
            (chapter_revision_id, session.project_id),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise MemoryError("chapter_revision_not_found")
    payload = {
        "chapter_id": row[0],
        "title": row[1],
        "pov": row[2],
        "display_order": row[3],
        "summary": summary,
        "source_refs": source_refs,
    }
    memory_id = f"memory-chapter-{uuid.uuid4()}"
    fingerprint = _fingerprint({"source_revision_id": chapter_revision_id, "payload": payload})
    text = normalize_text(str(summary.get("text", summary.get("summary", ""))))
    if not text:
        text = normalize_text(row[5])
    with session.transaction() as tx:
        tx.execute(
            "UPDATE story_memories SET status = 'superseded' WHERE project_id = ? AND level = 'chapter' AND source_revision_id = ? AND status = 'ready'",
            (session.project_id, chapter_revision_id),
        )
        tx.execute(
            "INSERT INTO story_memories (id, project_id, level, source_revision_id, payload_json, fingerprint) VALUES (?, ?, 'chapter', ?, ?, ?)",
            (memory_id, session.project_id, chapter_revision_id, json_dumps(payload), fingerprint),
        )
        tx.execute(
            """INSERT INTO memory_chunks (id, project_id, memory_id, source_ref_json, normalized_text, lexical_terms)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                f"chunk-{uuid.uuid4()}",
                session.project_id,
                memory_id,
                json_dumps({"chapter_id": row[0], "revision_id": chapter_revision_id, "display_order": row[3], "pov": row[2]}),
                text,
                _lexical_terms(text),
            ),
        )
    return {"id": memory_id, "level": "chapter", "source_revision_id": chapter_revision_id, "payload": payload, "fingerprint": fingerprint, "status": "ready"}


def build_book_memory(session: ProjectSession, *, chapter_id: str, source_revision_id: str) -> dict:
    target = _chapter(session, chapter_id, source_revision_id)
    connection = session.connect()
    try:
        chapters = connection.execute(
            """SELECT c.id, c.title, c.pov, c.display_order, c.current_revision_id, r.body
               FROM chapters c JOIN chapter_revisions r ON r.id = c.current_revision_id
               WHERE c.project_id = ? ORDER BY c.display_order""",
            (session.project_id,),
        ).fetchall()
        threads = connection.execute(
            "SELECT id, payload_json, status FROM plot_threads WHERE project_id = ? ORDER BY rowid",
            (session.project_id,),
        ).fetchall()
        facts = connection.execute(
            "SELECT id, subject, predicate, object, valid_from, valid_to, source_json FROM facts WHERE project_id = ? AND status = 'canon' ORDER BY rowid",
            (session.project_id,),
        ).fetchall()
        entities = connection.execute(
            "SELECT id, entity_type, name, definition, aliases_json FROM entities WHERE project_id = ? ORDER BY rowid",
            (session.project_id,),
        ).fetchall()
    finally:
        connection.close()
    payload: dict[str, Any] = {
        "target": {"chapter_id": target[0], "revision_id": target[4], "display_order": target[3]},
        "chapters": [
            {"chapter_id": row[0], "title": row[1], "pov": row[2], "display_order": row[3], "revision_id": row[4], "summary": normalize_text(row[5])[:600]}
            for row in chapters
        ],
        "threads": [{"id": row[0], "payload": json.loads(row[1]), "status": row[2]} for row in threads],
        "facts": [dict(row) for row in facts],
        "entities": [{"id": row[0], "type": row[1], "name": row[2], "definition": row[3], "aliases": json.loads(row[4] or "[]")} for row in entities],
    }
    fingerprint = _fingerprint({"source_revision_id": source_revision_id, "payload": payload})
    memory_id = f"memory-book-{uuid.uuid4()}"
    with session.transaction() as tx:
        tx.execute("UPDATE story_memories SET status = 'superseded' WHERE project_id = ? AND level = 'book' AND status = 'ready'", (session.project_id,))
        tx.execute(
            "INSERT INTO story_memories (id, project_id, level, source_revision_id, payload_json, fingerprint) VALUES (?, ?, 'book', ?, ?, ?)",
            (memory_id, session.project_id, source_revision_id, json_dumps(payload), fingerprint),
        )
        for row in chapters:
            text = normalize_text(f"{row[1]} {row[5]}")
            tx.execute(
                """INSERT INTO memory_chunks (id, project_id, memory_id, source_ref_json, normalized_text, lexical_terms)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    f"chunk-{uuid.uuid4()}",
                    session.project_id,
                    memory_id,
                    json_dumps({"chapter_id": row[0], "revision_id": row[4], "display_order": row[3], "pov": row[2]}),
                    text,
                    _lexical_terms(text),
                ),
            )
    return {"id": memory_id, "level": "book", "source_revision_id": source_revision_id, "payload": payload, "fingerprint": fingerprint, "status": "ready"}
