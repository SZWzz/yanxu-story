"""Chapter revisions with optimistic concurrency."""

from __future__ import annotations

import hashlib
import json
import uuid

from ..storage.db import ProjectSession, json_dumps


class ManuscriptError(RuntimeError):
    """Raised when a chapter revision cannot be saved."""


def list_chapter_participants(session: ProjectSession, chapter_id: str) -> list[dict]:
    connection = session.connect()
    try:
        rows = connection.execute(
            """SELECT p.id, p.entity_id, e.entity_type, e.name, e.aliases_json,
                      p.role, p.status, p.source_json
               FROM chapter_participants p
               JOIN entities e ON e.id = p.entity_id AND e.project_id = p.project_id
               WHERE p.project_id = ? AND p.chapter_id = ? ORDER BY p.created_at, p.id""",
            (session.project_id, chapter_id),
        ).fetchall()
    finally:
        connection.close()
    return [
        {
            "id": row[0],
            "entity_id": row[1],
            "entity": {"id": row[1], "type": row[2], "name": row[3], "aliases": json.loads(row[4] or "[]")},
            "role": row[5],
            "status": row[6],
            "source": json.loads(row[7] or "{}"),
        }
        for row in rows
    ]


def add_chapter_participant(
    session: ProjectSession,
    chapter_id: str,
    *,
    entity_id: str,
    role: str = "participant",
    status: str = "active",
    source_ref: str | None = None,
) -> dict:
    entity_id = str(entity_id or "").strip()
    role = str(role or "participant").strip()
    status = str(status or "active").strip()
    if not entity_id or not role:
        raise ManuscriptError("participant_fields_required")
    if status not in {"active", "planned", "mentioned", "archived"}:
        raise ManuscriptError("invalid_participant_status")
    participant_id = f"participant-{uuid.uuid4()}"
    source = {"ref": str(source_ref).strip()} if str(source_ref or "").strip() else {}
    with session.transaction() as connection:
        chapter = connection.execute("SELECT id FROM chapters WHERE id = ? AND project_id = ?", (chapter_id, session.project_id)).fetchone()
        if chapter is None:
            raise ManuscriptError("chapter_not_found")
        entity = connection.execute("SELECT id, entity_type, name, aliases_json FROM entities WHERE id = ? AND project_id = ?", (entity_id, session.project_id)).fetchone()
        if entity is None:
            raise ManuscriptError("participant_entity_not_found")
        existing = connection.execute(
            "SELECT p.id, p.entity_id, e.entity_type, e.name, e.aliases_json, p.role, p.status, p.source_json FROM chapter_participants p JOIN entities e ON e.id = p.entity_id AND e.project_id = p.project_id WHERE p.project_id = ? AND p.chapter_id = ? AND p.entity_id = ? AND p.role = ?",
            (session.project_id, chapter_id, entity_id, role),
        ).fetchone()
        if existing is not None:
            return {"id": existing[0], "entity_id": existing[1], "entity": {"id": existing[1], "type": existing[2], "name": existing[3], "aliases": json.loads(existing[4] or "[]")}, "role": existing[5], "status": existing[6], "source": json.loads(existing[7] or "{}")}
        connection.execute(
            "INSERT INTO chapter_participants (id, project_id, chapter_id, entity_id, role, status, source_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (participant_id, session.project_id, chapter_id, entity_id, role, status, json_dumps(source)),
        )
        session.bump_revision(connection)
    return {"id": participant_id, "entity_id": entity_id, "entity": {"id": entity_id, "type": entity[1], "name": entity[2], "aliases": json.loads(entity[3] or "[]")}, "role": role, "status": status, "source": source}


def _body_hash(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _chapter_row(session: ProjectSession, chapter_id: str):
    connection = session.connect()
    try:
        row = connection.execute(
            "SELECT id, title, pov, pov_entity_id, status, current_revision_id FROM chapters WHERE id = ? AND project_id = ?",
            (chapter_id, session.project_id),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise ManuscriptError(f"chapter not found: {chapter_id}")
    return row


def create_chapter(session: ProjectSession, *, title: str, pov: str = "", pov_entity_id: str | None = None, body: str = "", contract: dict | None = None) -> dict:
    """Create a chapter and its first immutable revision in one transaction."""

    if contract is not None and not isinstance(contract, dict):
        raise ManuscriptError("contract must be an object")
    chapter_id = f"chapter-{uuid.uuid4()}"
    revision_id = f"revision-{uuid.uuid4()}"
    contract_revision_id = f"contract-{uuid.uuid4()}" if contract is not None else None
    with session.transaction() as connection:
        if pov_entity_id:
            entity = connection.execute("SELECT name, entity_type FROM entities WHERE id = ? AND project_id = ?", (pov_entity_id, session.project_id)).fetchone()
            if entity is None:
                raise ManuscriptError("pov_entity_not_found")
            if entity[1] != "character":
                raise ManuscriptError("pov_entity_invalid_type")
            pov = entity[0]
        order = int(connection.execute(
            "SELECT COALESCE(MAX(display_order), 0) + 1 FROM chapters WHERE project_id = ?",
            (session.project_id,),
        ).fetchone()[0])
        connection.execute(
            "INSERT INTO chapters (id, project_id, display_order, title, pov, pov_entity_id, status, current_revision_id, current_contract_revision_id) VALUES (?, ?, ?, ?, ?, ?, 'draft', ?, ?)",
            (chapter_id, session.project_id, order, title, pov, pov_entity_id, revision_id, contract_revision_id),
        )
        connection.execute(
            "INSERT INTO chapter_revisions (id, project_id, chapter_id, body, body_sha256) VALUES (?, ?, ?, ?, ?)",
            (revision_id, session.project_id, chapter_id, body, _body_hash(body)),
        )
        if contract is not None:
            contract_json = json_dumps(contract)
            connection.execute(
                "INSERT INTO contract_revisions (id, project_id, chapter_id, contract_json, contract_sha256) VALUES (?, ?, ?, ?, ?)",
                (contract_revision_id, session.project_id, chapter_id, contract_json, _body_hash(contract_json)),
            )
        revision = session.bump_revision(connection)
    return {"id": chapter_id, "title": title, "pov": pov, "pov_entity_id": pov_entity_id, "current_revision_id": revision_id, "current_contract_revision_id": contract_revision_id, "workspace_revision": revision}


def save_chapter(
    session: ProjectSession,
    chapter_id: str,
    expected_revision_id: str,
    body: str,
    *,
    title: str | None = None,
    pov: str | None = None,
    pov_entity_id: str | None = None,
    contract: dict | None = None,
    expected_contract_revision_id: str | None = None,
) -> dict:
    """Append a new revision, rejecting stale editors with a conflict."""

    if contract is not None and not isinstance(contract, dict):
        raise ManuscriptError("contract must be an object")
    revision_id = f"revision-{uuid.uuid4()}"
    contract_revision_id = f"contract-{uuid.uuid4()}" if contract is not None else None
    with session.transaction() as connection:
        row = connection.execute(
            "SELECT title, pov, pov_entity_id, current_revision_id, current_contract_revision_id FROM chapters WHERE id = ? AND project_id = ?",
            (chapter_id, session.project_id),
        ).fetchone()
        if row is None:
            raise ManuscriptError(f"chapter not found: {chapter_id}")
        if row[3] != expected_revision_id:
            raise ManuscriptError(f"revision_conflict: expected {expected_revision_id}, current {row[3]}")
        next_pov_entity_id = row[2]
        next_pov = pov if pov is not None else row[1]
        if pov_entity_id is not None:
            if pov_entity_id:
                entity = connection.execute("SELECT name, entity_type FROM entities WHERE id = ? AND project_id = ?", (pov_entity_id, session.project_id)).fetchone()
                if entity is None:
                    raise ManuscriptError("pov_entity_not_found")
                if entity[1] != "character":
                    raise ManuscriptError("pov_entity_invalid_type")
                next_pov = entity[0]
            else:
                next_pov = ""
            next_pov_entity_id = pov_entity_id or None
        connection.execute(
            "INSERT INTO chapter_revisions (id, project_id, chapter_id, body, body_sha256) VALUES (?, ?, ?, ?, ?)",
            (revision_id, session.project_id, chapter_id, body, _body_hash(body)),
        )
        connection.execute(
            "UPDATE chapters SET current_revision_id = ?, title = ?, pov = ? WHERE id = ? AND project_id = ?",
            (revision_id, title if title is not None else row[0], next_pov, chapter_id, session.project_id),
        )
        connection.execute("UPDATE chapters SET pov_entity_id = ? WHERE id = ? AND project_id = ?", (next_pov_entity_id, chapter_id, session.project_id))
        if contract is not None:
            current_contract = row[4] or ""
            if (expected_contract_revision_id or "") != current_contract:
                raise ManuscriptError(f"contract_revision_conflict: expected {expected_contract_revision_id or ''}, current {current_contract}")
            contract_json = json_dumps(contract)
            connection.execute(
                "INSERT INTO contract_revisions (id, project_id, chapter_id, contract_json, contract_sha256) VALUES (?, ?, ?, ?, ?)",
                (contract_revision_id, session.project_id, chapter_id, contract_json, _body_hash(contract_json)),
            )
            connection.execute("UPDATE chapters SET current_contract_revision_id = ? WHERE id = ? AND project_id = ?", (contract_revision_id, chapter_id, session.project_id))
        revision = session.bump_revision(connection)
    return {"id": revision_id, "chapter_id": chapter_id, "body": body, "contract_revision_id": contract_revision_id, "workspace_revision": revision}


def get_contract(session: ProjectSession, chapter_id: str) -> dict | None:
    connection = session.connect()
    try:
        row = connection.execute(
            """SELECT r.id, r.chapter_id, r.contract_json, r.contract_sha256, r.created_at
               FROM chapters c JOIN contract_revisions r ON r.id = c.current_contract_revision_id
               WHERE c.id = ? AND c.project_id = ?""",
            (chapter_id, session.project_id),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        return None
    result = dict(row)
    result["contract"] = json.loads(result.pop("contract_json"))
    return result


def save_contract(session: ProjectSession, chapter_id: str, expected_revision_id: str | None, contract: dict) -> dict:
    """Append an immutable contract revision using the chapter's optimistic lock."""

    if not isinstance(contract, dict):
        raise ManuscriptError("contract must be an object")
    revision_id = f"contract-{uuid.uuid4()}"
    contract_json = json_dumps(contract)
    contract_hash = _body_hash(contract_json)
    with session.transaction() as connection:
        row = connection.execute(
            "SELECT current_contract_revision_id FROM chapters WHERE id = ? AND project_id = ?",
            (chapter_id, session.project_id),
        ).fetchone()
        if row is None:
            raise ManuscriptError(f"chapter not found: {chapter_id}")
        current = row[0] or ""
        if (expected_revision_id or "") != current:
            raise ManuscriptError(f"contract_revision_conflict: expected {expected_revision_id or ''}, current {current}")
        connection.execute(
            "INSERT INTO contract_revisions (id, project_id, chapter_id, contract_json, contract_sha256) VALUES (?, ?, ?, ?, ?)",
            (revision_id, session.project_id, chapter_id, contract_json, contract_hash),
        )
        connection.execute("UPDATE chapters SET current_contract_revision_id = ? WHERE id = ? AND project_id = ?", (revision_id, chapter_id, session.project_id))
        workspace_revision = session.bump_revision(connection)
    return {"id": revision_id, "chapter_id": chapter_id, "contract": contract, "contract_sha256": contract_hash, "workspace_revision": workspace_revision}
