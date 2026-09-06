"""Candidate batches are immutable suggestions; applying one only writes a draft revision."""

from __future__ import annotations

import hashlib
import json
from typing import Any
import uuid

from ..manuscript.service import ManuscriptError, _body_hash
from ..storage.db import ProjectSession, json_dumps


class CandidateError(RuntimeError):
    pass


def _input_fingerprint(chapter_revision_id: str, contract_revision_id: str | None, head_commit_id: str | None) -> str:
    return hashlib.sha256(json_dumps({"chapter_revision_id": chapter_revision_id, "contract_revision_id": contract_revision_id, "head_commit_id": head_commit_id}).encode()).hexdigest()


def create_candidate_batch(session: ProjectSession, *, chapter_id: str, expected_revision_id: str, candidates: list[dict[str, Any]]) -> dict:
    if not candidates or len(candidates) > 3:
        raise CandidateError("candidate batch must contain one to three candidates")
    connection = session.connect()
    try:
        row = connection.execute("SELECT c.current_revision_id, c.current_contract_revision_id, p.head_commit_id FROM chapters c JOIN project_meta p ON p.project_id = c.project_id WHERE c.id = ? AND c.project_id = ?", (chapter_id, session.project_id)).fetchone()
    finally:
        connection.close()
    if row is None:
        raise CandidateError("chapter_not_found")
    if row[0] != expected_revision_id:
        raise CandidateError("candidate_stale")
    batch_id = f"batch-{uuid.uuid4()}"; fingerprint = _input_fingerprint(row[0], row[1], row[2])
    with session.transaction() as connection:
        connection.execute("INSERT INTO candidate_batches (id, project_id, chapter_id, input_fingerprint, input_json) VALUES (?, ?, ?, ?, ?)", (batch_id, session.project_id, chapter_id, fingerprint, json_dumps({"chapter_revision_id": row[0], "contract_revision_id": row[1], "head_commit_id": row[2]})))
        for candidate in candidates:
            if not isinstance(candidate, dict) or not isinstance(candidate.get("body"), str):
                raise CandidateError("candidate body is required")
            connection.execute("INSERT INTO candidates (id, batch_id, payload_json) VALUES (?, ?, ?)", (f"candidate-{uuid.uuid4()}", batch_id, json_dumps(candidate)))
    return {"id": batch_id, "chapter_id": chapter_id, "input_fingerprint": fingerprint, "candidates": list_candidates(session, batch_id=batch_id)}


def list_candidates(session: ProjectSession, *, batch_id: str | None = None, chapter_id: str | None = None) -> list[dict]:
    connection = session.connect()
    try:
        if batch_id:
            rows = connection.execute("SELECT c.id, c.batch_id, c.payload_json, c.status FROM candidates c JOIN candidate_batches b ON b.id = c.batch_id WHERE c.batch_id = ? AND b.project_id = ?", (batch_id, session.project_id)).fetchall()
        else:
            rows = connection.execute("SELECT c.id, c.batch_id, c.payload_json, c.status FROM candidates c JOIN candidate_batches b ON b.id = c.batch_id WHERE b.chapter_id = ? AND b.project_id = ? ORDER BY c.id", (chapter_id, session.project_id)).fetchall()
    finally:
        connection.close()
    return [{"id": row[0], "batch_id": row[1], "payload": json.loads(row[2]), "status": row[3]} for row in rows]


def reject_candidate(session: ProjectSession, *, candidate_id: str, reason: str = "") -> dict:
    """Reject a candidate while retaining the immutable batch and payload."""

    with session.transaction() as connection:
        row = connection.execute(
            """SELECT c.id, c.status, b.project_id
               FROM candidates c JOIN candidate_batches b ON b.id = c.batch_id
               WHERE c.id = ? AND b.project_id = ?""",
            (candidate_id, session.project_id),
        ).fetchone()
        if row is None:
            raise CandidateError("candidate_not_found")
        if row[1] == "applied":
            raise CandidateError("candidate_already_applied")
        connection.execute("UPDATE candidates SET status = 'rejected' WHERE id = ?", (candidate_id,))
    return {"id": candidate_id, "status": "rejected", "reason": reason}


def apply_candidate(session: ProjectSession, *, candidate_id: str, expected_revision_id: str, selection: dict[str, Any], idempotency_key: str) -> dict:
    if not idempotency_key.strip():
        raise CandidateError("idempotency_key is required")
    payload_hash = hashlib.sha256(json_dumps({"candidate_id": candidate_id, "expected_revision_id": expected_revision_id, "selection": selection}).encode()).hexdigest()
    connection = session.connect()
    try:
        row = connection.execute("SELECT c.id, c.status, c.payload_json, b.chapter_id, b.input_json FROM candidates c JOIN candidate_batches b ON b.id = c.batch_id WHERE c.id = ? AND b.project_id = ?", (candidate_id, session.project_id)).fetchone()
    finally:
        connection.close()
    if row is None:
        raise CandidateError("candidate_not_found")
    connection = session.connect()
    try:
        previous = connection.execute("SELECT payload_sha256, result_id FROM idempotency_records WHERE project_id = ? AND idempotency_key = ?", (session.project_id, idempotency_key)).fetchone()
    finally:
        connection.close()
    if previous:
        if previous[0] != payload_hash:
            raise CandidateError("idempotency_conflict")
        return {"revision_id": previous[1], "candidate_id": candidate_id}
    if row[1] != "candidate":
        raise CandidateError("candidate_already_applied")
    input_data = json.loads(row[4])
    if input_data["chapter_revision_id"] != expected_revision_id:
        raise CandidateError("candidate_stale")
    candidate = json.loads(row[2]); body = selection.get("body", candidate.get("body"))
    if not isinstance(body, str):
        raise CandidateError("selection body is required")
    revision_id = f"revision-{uuid.uuid4()}"
    try:
        with session.transaction() as tx:
            current = tx.execute("SELECT c.current_revision_id, c.current_contract_revision_id, p.head_commit_id FROM chapters c JOIN project_meta p ON p.project_id = c.project_id WHERE c.id = ? AND c.project_id = ?", (row[3], session.project_id)).fetchone()
            if current is None or current[0] != expected_revision_id or current[1] != input_data.get("contract_revision_id") or current[2] != input_data.get("head_commit_id"):
                raise CandidateError("candidate_stale")
            tx.execute("INSERT INTO chapter_revisions (id, project_id, chapter_id, body, body_sha256) VALUES (?, ?, ?, ?, ?)", (revision_id, session.project_id, row[3], body, _body_hash(body)))
            tx.execute("UPDATE chapters SET current_revision_id = ? WHERE id = ? AND project_id = ?", (revision_id, row[3], session.project_id))
            workspace_revision = session.bump_revision(tx)
            tx.execute("UPDATE candidates SET status = 'applied' WHERE id = ? AND status = 'candidate'", (candidate_id,))
            tx.execute("INSERT INTO idempotency_records (project_id, idempotency_key, payload_sha256, result_id) VALUES (?, ?, ?, ?)", (session.project_id, idempotency_key, payload_hash, revision_id))
    except ManuscriptError as exc:
        raise CandidateError(str(exc)) from exc
    revision = {"id": revision_id, "chapter_id": row[3], "body": body, "workspace_revision": workspace_revision}
    return {"revision": revision, "candidate_id": candidate_id}
