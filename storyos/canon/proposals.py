"""Author-visible proposal records; AI cannot mark them accepted."""

from __future__ import annotations

import json
import uuid

from ..storage.db import ProjectSession, json_dumps


class ProposalError(RuntimeError):
    pass


SUPPORTED_PROPOSAL_TYPES = {"fact", "relation"}


def validate_proposal(proposal_type: str, payload: dict) -> dict:
    """Normalize the only proposal types that the commit service can apply."""

    proposal_type = str(proposal_type).strip()
    if proposal_type not in SUPPORTED_PROPOSAL_TYPES:
        raise ProposalError(f"unsupported_proposal_type: {proposal_type or 'empty'}")
    if not isinstance(payload, dict):
        raise ProposalError("proposal_type and payload are required")
    normalized = dict(payload)
    if proposal_type == "fact":
        required = (("subject", "subject_entity_id"), "predicate", ("object", "object_entity_id"))
    else:
        required = (("from", "from_entity_id"), ("to", "to_entity_id"), "type")
    if any(
        not any(str(normalized.get(option, "")).strip() for option in item) if isinstance(item, tuple) else not str(normalized.get(item, "")).strip()
        for item in required
    ):
        raise ProposalError(f"{proposal_type}_payload_required")
    return normalized


def create_proposal(session: ProjectSession, *, proposal_type: str, payload: dict, input_revision: str | None = None, source: dict | None = None) -> dict:
    payload = validate_proposal(proposal_type, payload)
    connection = session.connect()
    try:
        ids = []
        for key in ("subject_entity_id", "object_entity_id") if proposal_type == "fact" else ("from_entity_id", "to_entity_id"):
            value = str(payload.get(key, "")).strip()
            if value:
                ids.append(value)
        if ids:
            rows = connection.execute(
                "SELECT id, name FROM entities WHERE project_id = ? AND id IN (%s)" % ",".join("?" for _ in ids),
                (session.project_id, *ids),
            ).fetchall()
            names = {row[0]: row[1] for row in rows}
            if len(names) != len(set(ids)):
                raise ProposalError("entity_not_found")
            if proposal_type == "fact":
                payload["subject"] = names.get(str(payload.get("subject_entity_id", "")), payload.get("subject", ""))
                payload["object"] = names.get(str(payload.get("object_entity_id", "")), payload.get("object", ""))
            else:
                payload["from"] = names.get(str(payload.get("from_entity_id", "")), payload.get("from", ""))
                payload["to"] = names.get(str(payload.get("to_entity_id", "")), payload.get("to", ""))
    finally:
        connection.close()
    if input_revision:
        connection = session.connect()
        try:
            exists = connection.execute(
                "SELECT 1 FROM chapter_revisions WHERE id = ? AND project_id = ?",
                (str(input_revision), session.project_id),
            ).fetchone()
        finally:
            connection.close()
        if exists is None:
            raise ProposalError("input_revision_not_found")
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
