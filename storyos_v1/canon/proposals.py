"""Author-visible proposal records; AI cannot mark them accepted."""

from __future__ import annotations

import json
import uuid

from ..storage.db import ProjectSession, json_dumps


class ProposalError(RuntimeError):
    pass


def create_proposal(session: ProjectSession, *, proposal_type: str, payload: dict, input_revision: str | None = None, source: dict | None = None) -> dict:
    if not proposal_type.strip() or not isinstance(payload, dict):
        raise ProposalError("proposal_type and payload are required")
    proposal_id = f"proposal-{uuid.uuid4()}"
    with session.transaction() as connection:
        connection.execute("INSERT INTO proposals (id, project_id, proposal_type, payload_json, input_revision, source_json, status) VALUES (?, ?, ?, ?, ?, ?, 'pending')", (proposal_id, session.project_id, proposal_type, json_dumps(payload), input_revision, json_dumps(source or {})))
    return {"id": proposal_id, "proposal_type": proposal_type, "payload": payload, "input_revision": input_revision, "source": source or {}, "status": "pending"}


def list_proposals(session: ProjectSession, *, status: str | None = None) -> list[dict]:
    connection = session.connect()
    try:
        query = "SELECT id, proposal_type, payload_json, input_revision, source_json, status FROM proposals WHERE project_id = ?"
        args: list[str] = [session.project_id]
        if status:
            query += " AND status = ?"; args.append(status)
        query += " ORDER BY rowid"
        rows = connection.execute(query, args).fetchall()
    finally:
        connection.close()
    return [{"id": row[0], "proposal_type": row[1], "payload": json.loads(row[2]), "input_revision": row[3], "source": json.loads(row[4]), "status": row[5]} for row in rows]


def reject_proposal(session: ProjectSession, proposal_id: str, reason: str = "") -> dict:
    with session.transaction() as connection:
        row = connection.execute("SELECT id, status FROM proposals WHERE id = ? AND project_id = ?", (proposal_id, session.project_id)).fetchone()
        if row is None:
            raise ProposalError("proposal_not_found")
        if row[1] != "pending":
            raise ProposalError("proposal_stale")
        connection.execute("UPDATE proposals SET status = 'rejected' WHERE id = ?", (proposal_id,))
    return {"id": proposal_id, "status": "rejected", "reason": reason}
