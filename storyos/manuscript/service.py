"""Chapter revisions with optimistic concurrency."""

from __future__ import annotations

import hashlib
import json
import uuid

from ..storage.db import ProjectSession, json_dumps


class ManuscriptError(RuntimeError):
    """Raised when a chapter revision cannot be saved."""


def _body_hash(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _chapter_row(session: ProjectSession, chapter_id: str):
    connection = session.connect()
    try:
        row = connection.execute(
            "SELECT id, title, pov, status, current_revision_id FROM chapters WHERE id = ? AND project_id = ?",
            (chapter_id, session.project_id),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise ManuscriptError(f"chapter not found: {chapter_id}")
    return row


def create_chapter(session: ProjectSession, *, title: str, pov: str = "", body: str = "", contract: dict | None = None) -> dict:
    """Create a chapter and its first immutable revision in one transaction."""

    if contract is not None and not isinstance(contract, dict):
        raise ManuscriptError("contract must be an object")
    chapter_id = f"chapter-{uuid.uuid4()}"
    revision_id = f"revision-{uuid.uuid4()}"
    contract_revision_id = f"contract-{uuid.uuid4()}" if contract is not None else None
    with session.transaction() as connection:
        order = int(connection.execute(
            "SELECT COALESCE(MAX(display_order), 0) + 1 FROM chapters WHERE project_id = ?",
            (session.project_id,),
        ).fetchone()[0])
        connection.execute(
            "INSERT INTO chapters (id, project_id, display_order, title, pov, status, current_revision_id, current_contract_revision_id) VALUES (?, ?, ?, ?, ?, 'draft', ?, ?)",
            (chapter_id, session.project_id, order, title, pov, revision_id, contract_revision_id),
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
    return {"id": chapter_id, "title": title, "pov": pov, "current_revision_id": revision_id, "current_contract_revision_id": contract_revision_id, "workspace_revision": revision}


def save_chapter(
    session: ProjectSession,
    chapter_id: str,
    expected_revision_id: str,
    body: str,
    *,
    title: str | None = None,
    pov: str | None = None,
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
            "SELECT title, pov, current_revision_id, current_contract_revision_id FROM chapters WHERE id = ? AND project_id = ?",
            (chapter_id, session.project_id),
        ).fetchone()
        if row is None:
            raise ManuscriptError(f"chapter not found: {chapter_id}")
        if row[2] != expected_revision_id:
            raise ManuscriptError(f"revision_conflict: expected {expected_revision_id}, current {row[2]}")
        connection.execute(
            "INSERT INTO chapter_revisions (id, project_id, chapter_id, body, body_sha256) VALUES (?, ?, ?, ?, ?)",
            (revision_id, session.project_id, chapter_id, body, _body_hash(body)),
        )
        connection.execute(
            "UPDATE chapters SET current_revision_id = ?, title = ?, pov = ? WHERE id = ? AND project_id = ?",
            (revision_id, title if title is not None else row[0], pov if pov is not None else row[1], chapter_id, session.project_id),
        )
        if contract is not None:
            current_contract = row[3] or ""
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
