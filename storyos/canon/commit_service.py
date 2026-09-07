"""Version-bound author confirmation and canonical commit service."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import uuid

from ..diagnostics.service import DiagnosticError, finding_fingerprint, review_context_from_connection
from .proposals import ProposalError, validate_proposal
from ..storage.db import ProjectSession, json_dumps
from ..versions.state import capture_state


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
    """Record a client/LLM report as explicitly unverified evidence.

    Only :func:`run_chapter_review` creates a report that can pass the commit
    gate. Keeping this compatibility path is useful for displaying model
    output, but it must never be mistaken for the required server review.
    """

    audit_id = f"audit-{uuid.uuid4()}"
    with session.transaction() as connection:
        chapter = connection.execute(
            "SELECT chapter_id FROM chapter_revisions WHERE id = ? AND project_id = ?",
            (chapter_revision_id, session.project_id),
        ).fetchone()
        if chapter is None:
            raise CommitError(f"revision not found: {chapter_revision_id}")
        try:
            context = review_context_from_connection(
                connection,
                session,
                chapter_id=chapter[0],
                chapter_revision_id=chapter_revision_id,
                selected_proposal_ids=selected_proposal_ids,
            )
        except DiagnosticError as exc:
            raise CommitError(str(exc)) from exc
        client_report = dict(report or {})
        client_report.setdefault("findings", [])
        client_report.update(
            {
                "chapter_id": chapter[0],
                "chapter_revision_id": chapter_revision_id,
                "selected_proposal_ids": sorted(set(selected_proposal_ids)),
                "mode": client_report.get("mode", "manual_record"),
                "status": "unverified",
                "context": context,
                "context_fingerprint": context["fingerprint"],
            }
        )
        payload = {"chapter_revision_id": chapter_revision_id, "selected_proposal_ids": sorted(selected_proposal_ids), "report": client_report}
        connection.execute(
            "INSERT INTO audit_reports (id, project_id, input_fingerprint, report_json, status) VALUES (?, ?, ?, ?, 'unverified')",
            (audit_id, session.project_id, context["fingerprint"], json_dumps(payload)),
        )
    return {"id": audit_id, "input_fingerprint": context["fingerprint"], **payload}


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


def _apply_proposal(connection, session: ProjectSession, proposal_id: str, proposal_type: str, payload_json: str, source_json: str) -> None:
    payload = json.loads(payload_json)
    payload = validate_proposal(proposal_type, payload)
    source = json.loads(source_json or "{}")
    source = {**source, "proposal_id": proposal_id}
    if proposal_type == "fact":
        subject_entity_id = str(payload.get("subject_entity_id", "")).strip() or None
        object_entity_id = str(payload.get("object_entity_id", "")).strip() or None
        if subject_entity_id or object_entity_id:
            entity_ids = [value for value in (subject_entity_id, object_entity_id) if value]
            rows = connection.execute(
                "SELECT id, name FROM entities WHERE project_id = ? AND id IN (%s)" % ",".join("?" for _ in entity_ids),
                (session.project_id, *entity_ids),
            ).fetchall()
            by_id = {row[0]: row[1] for row in rows}
            if len(by_id) != len(set(entity_ids)):
                raise CommitError(f"fact_entity_not_found: {proposal_id}")
            subject = by_id.get(subject_entity_id, str(payload["subject"]).strip())
            object_value = by_id.get(object_entity_id, str(payload["object"]).strip())
        else:
            subject = str(payload["subject"]).strip()
            object_value = str(payload["object"]).strip()
        connection.execute(
            "INSERT INTO facts (id, project_id, subject_entity_id, subject, predicate, object_entity_id, object, status, source_json) VALUES (?, ?, ?, ?, ?, ?, ?, 'canon', ?)",
            (f"fact-{proposal_id}", session.project_id, subject_entity_id, subject, str(payload["predicate"]).strip(), object_entity_id, object_value, json_dumps(source)),
        )
        return
    from_entity_id = str(payload.get("from_entity_id", "")).strip()
    to_entity_id = str(payload.get("to_entity_id", "")).strip()
    if not from_entity_id or not to_entity_id:
        entities = connection.execute(
            "SELECT id, name FROM entities WHERE project_id = ? AND name IN (?, ?)",
            (session.project_id, str(payload["from"]).strip(), str(payload["to"]).strip()),
        ).fetchall()
        by_name = {row[1]: row[0] for row in entities}
        from_entity_id = from_entity_id or by_name.get(str(payload["from"]).strip(), "")
        to_entity_id = to_entity_id or by_name.get(str(payload["to"]).strip(), "")
    if not from_entity_id or not to_entity_id:
        raise CommitError(f"relation_entity_not_found: {proposal_id}")
    valid_entities = connection.execute(
        "SELECT COUNT(*) FROM entities WHERE project_id = ? AND id IN (?, ?)",
        (session.project_id, from_entity_id, to_entity_id),
    ).fetchone()[0]
    if int(valid_entities) != 2:
        raise CommitError(f"relation_entity_not_found: {proposal_id}")
    connection.execute(
        """INSERT INTO relations
           (id, project_id, from_entity_id, to_entity_id, relation_type, valid_from, valid_to, status, source_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'canon', ?)""",
        (
            f"relation-{proposal_id}",
            session.project_id,
            from_entity_id,
            to_entity_id,
            str(payload["type"]).strip(),
            payload.get("valid_from"),
            payload.get("valid_to"),
            json_dumps(source),
        ),
    )


def commit_chapter(session: ProjectSession, request: CommitRequest, *, fail_after_commit_insert: bool = False) -> dict:
    """Confirm selected proposals and create one immutable canonical commit."""

    payload_hash = hashlib.sha256(json_dumps({
        "chapter_id": request.chapter_id,
        "chapter_revision_id": request.chapter_revision_id,
        "audit_id": request.audit_id,
        "selected_proposal_ids": sorted(request.selected_proposal_ids),
    }).encode("utf-8")).hexdigest()
    if len(set(request.selected_proposal_ids)) != len(request.selected_proposal_ids):
        raise CommitError("duplicate_proposal: selected proposal ids must be unique")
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
            "SELECT input_fingerprint, report_json, status FROM audit_reports WHERE id = ? AND project_id = ?",
            (request.audit_id, session.project_id),
        ).fetchone()
        if audit is None:
            raise AuditStaleError("audit_stale: report not found")
        try:
            audit_report = json.loads(audit[1])
        except (TypeError, json.JSONDecodeError) as exc:
            raise CommitError("audit_unverified: malformed report") from exc
        if audit[2] != "complete" or audit_report.get("mode") != "server_rules" or audit_report.get("status") != "completed":
            raise CommitError("audit_unverified: server review has not completed")
        try:
            context = review_context_from_connection(
                connection,
                session,
                chapter_id=request.chapter_id,
                chapter_revision_id=request.chapter_revision_id,
                selected_proposal_ids=request.selected_proposal_ids,
            )
        except DiagnosticError as exc:
            message = str(exc)
            if message.startswith("revision_"):
                raise AuditStaleError(f"audit_stale: {message}") from exc
            raise CommitError(message) from exc
        expected = context["fingerprint"]
        if audit[0] != expected or audit_report.get("context_fingerprint") != expected:
            raise AuditStaleError("audit_stale: report fingerprint does not match commit input")

        for finding in connection.execute(
            "SELECT id, message, severity FROM findings WHERE audit_id = ? AND status = 'active'",
            (request.audit_id,),
        ).fetchall():
            if str(finding[2]).lower() != "error":
                continue
            fingerprint = finding_fingerprint(
                finding_id=finding[0],
                message=finding[1],
                input_revision=request.chapter_revision_id,
            )
            waived = connection.execute(
                """SELECT 1 FROM waivers
                   WHERE project_id = ? AND finding_fingerprint = ?
                     AND input_revision = ? AND scope IN ('chapter', 'project')
                   LIMIT 1""",
                (session.project_id, fingerprint, request.chapter_revision_id),
            ).fetchone()
            if waived is None:
                raise CommitError(f"audit_blocked: unwaived error finding {finding[0]}")

        proposals = []
        for proposal_id in request.selected_proposal_ids:
            row = connection.execute(
                "SELECT proposal_type, payload_json, status, input_revision, source_json FROM proposals WHERE id = ? AND project_id = ?",
                (proposal_id, session.project_id),
            ).fetchone()
            if row is None or row[2] != "pending" or (row[3] is not None and row[3] != request.chapter_revision_id):
                raise CommitError(f"proposal_stale: {proposal_id}")
            try:
                validate_proposal(row[0], json.loads(row[1]))
            except (ProposalError, json.JSONDecodeError) as exc:
                raise CommitError(str(exc)) from exc
            proposals.append((proposal_id, row[0], row[1], row[4]))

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
        for proposal_id, proposal_type, proposal_json, source_json in proposals:
            _apply_proposal(connection, session, proposal_id, proposal_type, proposal_json, source_json)
            connection.execute("UPDATE proposals SET status = 'accepted' WHERE id = ?", (proposal_id,))
        state_snapshot = capture_state(connection, session)
        state_snapshot["tables"]["project_meta"][0]["head_commit_id"] = commit_id
        commit_payload["state_snapshot"] = state_snapshot
        connection.execute("UPDATE canon_commits SET commit_json = ? WHERE id = ?", (json_dumps(commit_payload), commit_id))
        connection.execute("UPDATE project_meta SET head_commit_id = ? WHERE project_id = ?", (commit_id, session.project_id))
        session.bump_revision(connection)
        connection.execute(
            "INSERT INTO idempotency_records (project_id, idempotency_key, payload_sha256, result_id) VALUES (?, ?, ?, ?)",
            (session.project_id, request.idempotency_key, payload_hash, commit_id),
        )
        return commit_payload
