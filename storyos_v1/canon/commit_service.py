"""Version-bound author confirmation and canonical commit service."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import uuid

from ..storage.db import ProjectSession, json_dumps


class CommitError(RuntimeError):
    """Base class for commit validation failures."""


class AuditStaleError(CommitError):
    """The audit was produced for a different input fingerprint."""


@dataclass(frozen=True)
class CommitRequest:
    chapter_id: str
    chapter_revision_id: str
    audit_id: str
    selected_proposal_ids: tuple[str, ...]
    expected_workspace_revision: int
    idempotency_key: str


def _fingerprint(chapter_revision_id: str, selected_proposal_ids: list[str] | tuple[str, ...]) -> str:
    payload = {"chapter_revision_id": chapter_revision_id, "selected_proposal_ids": sorted(selected_proposal_ids)}
    return hashlib.sha256(json_dumps(payload).encode("utf-8")).hexdigest()


def record_audit(
    session: ProjectSession,
    chapter_revision_id: str,
    *,
    selected_proposal_ids: list[str] | tuple[str, ...],
    report: dict | None = None,
) -> dict:
    """Record a minimal version-bound report for the commit workflow."""

    audit_id = f"audit-{uuid.uuid4()}"
    fingerprint = _fingerprint(chapter_revision_id, selected_proposal_ids)
    payload = {"chapter_revision_id": chapter_revision_id, "selected_proposal_ids": sorted(selected_proposal_ids), "report": report or {"findings": []}}
    with session.transaction() as connection:
        exists = connection.execute(
            "SELECT 1 FROM chapter_revisions WHERE id = ? AND project_id = ?",
            (chapter_revision_id, session.project_id),
        ).fetchone()
        if exists is None:
            raise CommitError(f"revision not found: {chapter_revision_id}")
        connection.execute(
            "INSERT INTO audit_reports (id, project_id, input_fingerprint, report_json) VALUES (?, ?, ?, ?)",
            (audit_id, session.project_id, fingerprint, json_dumps(payload)),
        )
    return {"id": audit_id, "input_fingerprint": fingerprint, **payload}


def _check_idempotency(connection, session: ProjectSession, request: CommitRequest, payload_hash: str):
    row = connection.execute(
        "SELECT payload_sha256, result_id FROM idempotency_records WHERE project_id = ? AND idempotency_key = ?",
        (session.project_id, request.idempotency_key),
    ).fetchone()
    if row is None:
        return None
    if row[0] != payload_hash:
        raise CommitError("revision_conflict: idempotency key reused with different payload")
    return row[1]


def _apply_proposal(connection, session: ProjectSession, proposal_id: str, payload_json: str) -> None:
    payload = json.loads(payload_json)
    connection.execute(
        "INSERT INTO facts (id, project_id, subject, predicate, object, status, source_json) VALUES (?, ?, ?, ?, ?, 'canon', ?)",
        (f"fact-{uuid.uuid4()}", session.project_id, str(payload.get("subject", "")), str(payload.get("predicate", "")), str(payload.get("object", "")), json_dumps({"proposal_id": proposal_id})),
    )


def commit_chapter(session: ProjectSession, request: CommitRequest, *, fail_after_commit_insert: bool = False) -> dict:
    """Confirm selected proposals and create one immutable canonical commit."""

    payload_hash = hashlib.sha256(json_dumps({
        "chapter_id": request.chapter_id,
        "chapter_revision_id": request.chapter_revision_id,
        "audit_id": request.audit_id,
        "selected_proposal_ids": sorted(request.selected_proposal_ids),
    }).encode("utf-8")).hexdigest()
    commit_id = f"commit-{uuid.uuid4()}"
    with session.transaction() as connection:
        existing = _check_idempotency(connection, session, request, payload_hash)
        if existing:
            row = connection.execute("SELECT commit_json FROM canon_commits WHERE id = ?", (existing,)).fetchone()
            if row is None:
                raise CommitError("idempotency result is missing")
            return json.loads(row[0])

        meta = connection.execute(
            "SELECT workspace_revision, head_commit_id FROM project_meta WHERE project_id = ?",
            (session.project_id,),
        ).fetchone()
        if int(meta[0]) != request.expected_workspace_revision:
            raise CommitError(f"revision_conflict: expected workspace {request.expected_workspace_revision}, current {meta[0]}")
        chapter = connection.execute(
            "SELECT current_revision_id FROM chapters WHERE id = ? AND project_id = ?",
            (request.chapter_id, session.project_id),
        ).fetchone()
        if chapter is None or chapter[0] != request.chapter_revision_id:
            raise AuditStaleError("audit_stale: chapter revision changed")
        audit = connection.execute(
            "SELECT input_fingerprint FROM audit_reports WHERE id = ? AND project_id = ?",
            (request.audit_id, session.project_id),
        ).fetchone()
        expected = _fingerprint(request.chapter_revision_id, request.selected_proposal_ids)
        if audit is None or audit[0] != expected:
            raise AuditStaleError("audit_stale: report fingerprint does not match commit input")

        proposals = []
        for proposal_id in request.selected_proposal_ids:
            row = connection.execute(
                "SELECT proposal_type, payload_json, status, input_revision FROM proposals WHERE id = ? AND project_id = ?",
                (proposal_id, session.project_id),
            ).fetchone()
            if row is None or row[2] != "pending" or (row[3] is not None and row[3] != request.chapter_revision_id):
                raise CommitError(f"proposal_stale: {proposal_id}")
            proposals.append((proposal_id, row[0], row[1]))

        commit_payload = {
            "id": commit_id,
            "chapter_id": request.chapter_id,
            "chapter_revision_id": request.chapter_revision_id,
            "audit_id": request.audit_id,
            "selected_proposal_ids": list(request.selected_proposal_ids),
            "parent_commit_id": meta[1],
        }
        connection.execute(
            "INSERT INTO canon_commits (id, project_id, parent_commit_id, commit_json) VALUES (?, ?, ?, ?)",
            (commit_id, session.project_id, meta[1], json_dumps(commit_payload)),
        )
        if fail_after_commit_insert:
            raise RuntimeError("injected commit failure")
        for proposal_id, proposal_type, proposal_json in proposals:
            if proposal_type == "fact":
                _apply_proposal(connection, session, proposal_id, proposal_json)
            connection.execute("UPDATE proposals SET status = 'accepted' WHERE id = ?", (proposal_id,))
        connection.execute("UPDATE project_meta SET head_commit_id = ? WHERE project_id = ?", (commit_id, session.project_id))
        session.bump_revision(connection)
        connection.execute(
            "INSERT INTO idempotency_records (project_id, idempotency_key, payload_sha256, result_id) VALUES (?, ?, ?, ?)",
            (session.project_id, request.idempotency_key, payload_hash, commit_id),
        )
        return commit_payload
