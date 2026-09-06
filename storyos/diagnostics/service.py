"""Persisted findings and scoped waivers; waivers never mutate source text."""

from __future__ import annotations

import hashlib
import json
import uuid

from typing import Any

from ..storage.db import ProjectSession, json_dumps


class DiagnosticError(RuntimeError):
    pass


RULE_VERSION = "deterministic-v1"


def finding_fingerprint(*, finding_id: str, message: str, input_revision: str) -> str:
    """Return the stable waiver key for one finding at one input revision."""

    return hashlib.sha256(
        json_dumps({"finding_id": finding_id, "message": message, "input_revision": input_revision}).encode("utf-8")
    ).hexdigest()


def _proposal_context(connection, session: ProjectSession, selected_proposal_ids: list[str] | tuple[str, ...]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for proposal_id in sorted(set(selected_proposal_ids)):
        row = connection.execute(
            "SELECT id, proposal_type, payload_json, input_revision, source_json, status FROM proposals WHERE id = ? AND project_id = ?",
            (proposal_id, session.project_id),
        ).fetchone()
        if row is None:
            raise DiagnosticError(f"proposal_not_found: {proposal_id}")
        if row[5] != "pending":
            raise DiagnosticError(f"proposal_stale: {proposal_id}")
        result.append(
            {
                "id": row[0],
                "proposal_type": row[1],
                "payload": json.loads(row[2]),
                "input_revision": row[3],
                "source": json.loads(row[4] or "{}"),
            }
        )
    return result


def review_context_from_connection(
    connection,
    session: ProjectSession,
    *,
    chapter_id: str,
    chapter_revision_id: str,
    selected_proposal_ids: list[str] | tuple[str, ...],
) -> dict[str, Any]:
    """Build the server-owned input context used to bind a review."""

    row = connection.execute(
        """SELECT c.id, c.current_revision_id, c.current_contract_revision_id,
                  r.body_sha256, cr.contract_sha256, p.head_commit_id
           FROM chapters c
           JOIN chapter_revisions r ON r.id = c.current_revision_id
           LEFT JOIN contract_revisions cr ON cr.id = c.current_contract_revision_id
           JOIN project_meta p ON p.project_id = c.project_id
           WHERE c.id = ? AND c.project_id = ? AND r.id = ?""",
        (chapter_id, session.project_id, chapter_revision_id),
    ).fetchone()
    if row is None:
        raise DiagnosticError("revision_not_found")
    if row[1] != chapter_revision_id:
        raise DiagnosticError("revision_not_current")
    proposals = _proposal_context(connection, session, selected_proposal_ids)
    context = {
        "project_id": session.project_id,
        "chapter_id": chapter_id,
        "chapter_revision_id": chapter_revision_id,
        "body_sha256": row[3],
        "contract_revision_id": row[2],
        "contract_sha256": row[4],
        "canon_head": row[5],
        "proposals": proposals,
        "rule_version": RULE_VERSION,
    }
    context["fingerprint"] = hashlib.sha256(json_dumps(context).encode("utf-8")).hexdigest()
    return context


def _deterministic_findings(connection, session: ProjectSession, context: dict[str, Any]) -> list[dict[str, Any]]:
    """Run only checks whose inputs are explicit and locally verifiable."""

    findings: list[dict[str, Any]] = []
    chapter = connection.execute(
        """SELECT r.body, cr.contract_json
           FROM chapters c
           JOIN chapter_revisions r ON r.id = c.current_revision_id
           LEFT JOIN contract_revisions cr ON cr.id = c.current_contract_revision_id
           WHERE c.id = ? AND c.project_id = ?""",
        (context["chapter_id"], session.project_id),
    ).fetchone()
    body = str(chapter[0] if chapter else "")
    contract = json.loads(chapter[1]) if chapter and chapter[1] else {}
    forbidden = contract.get("forbidden") if isinstance(contract, dict) else None
    if isinstance(forbidden, str) and forbidden.strip() and forbidden.strip() in body:
        findings.append(
            {
                "rule_id": "contract.forbidden",
                "rule_version": RULE_VERSION,
                "severity": "error",
                "message": "正文包含章节契约禁止的内容",
                "source": {"chapter_revision_id": context["chapter_revision_id"], "field": "forbidden"},
            }
        )

    # A source reference is valid only when it points into this project and to
    # an existing revision/entity. Unknown references remain review findings;
    # they are never silently treated as model success.
    for proposal in context["proposals"]:
        source = proposal.get("source") or {}
        source_revision = source.get("chapter_revision_id")
        if source_revision:
            exists = connection.execute(
                "SELECT 1 FROM chapter_revisions WHERE id = ? AND project_id = ?",
                (str(source_revision), session.project_id),
            ).fetchone()
            if exists is None:
                findings.append(
                    {
                        "rule_id": "source.reference",
                        "rule_version": RULE_VERSION,
                        "severity": "error",
                        "message": "提案来源引用不存在的本项目版本",
                        "source": {"proposal_id": proposal["id"], "chapter_revision_id": source_revision},
                    }
                )
    return findings


def run_chapter_review(
    session: ProjectSession,
    *,
    chapter_revision_id: str,
    selected_proposal_ids: list[str] | tuple[str, ...] = (),
) -> dict:
    """Run the required deterministic review and persist an authoritative report."""

    audit_id = f"audit-{uuid.uuid4()}"
    with session.transaction() as connection:
        chapter = connection.execute(
            "SELECT id FROM chapters WHERE current_revision_id = ? AND project_id = ?",
            (chapter_revision_id, session.project_id),
        ).fetchone()
        if chapter is None:
            raise DiagnosticError("revision_not_current")
        context = review_context_from_connection(
            connection,
            session,
            chapter_id=chapter[0],
            chapter_revision_id=chapter_revision_id,
            selected_proposal_ids=selected_proposal_ids,
        )
        findings = _deterministic_findings(connection, session, context)
        report = {
            "chapter_id": chapter[0],
            "chapter_revision_id": chapter_revision_id,
            "selected_proposal_ids": sorted(set(selected_proposal_ids)),
            "mode": "server_rules",
            "status": "completed",
            "rule_version": RULE_VERSION,
            "llm": {"status": "not_executed", "reason": "optional"},
            "context": context,
            "context_fingerprint": context["fingerprint"],
            "findings": findings,
        }
        connection.execute(
            "INSERT INTO audit_reports (id, project_id, input_fingerprint, report_json, status) VALUES (?, ?, ?, ?, 'complete')",
            (audit_id, session.project_id, context["fingerprint"], json_dumps(report)),
        )
        persisted_findings = []
        for index, item in enumerate(findings):
            finding_id = "finding-" + hashlib.sha256(
                json_dumps({"audit": context["fingerprint"], "index": index, "finding": item}).encode("utf-8")
            ).hexdigest()[:32]
            connection.execute(
                "INSERT INTO findings (id, audit_id, rule_id, rule_version, severity, message, source_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (finding_id, audit_id, item["rule_id"], item["rule_version"], item["severity"], item["message"], json_dumps(item.get("source", {}))),
            )
            persisted_findings.append({"id": finding_id, "audit_id": audit_id, **item, "status": "active"})
        report["findings"] = persisted_findings
        connection.execute("UPDATE audit_reports SET report_json = ? WHERE id = ?", (json_dumps(report), audit_id))
    return {"id": audit_id, "input_fingerprint": context["fingerprint"], **report}


def create_finding(session: ProjectSession, *, audit_id: str, rule_id: str, rule_version: str, severity: str, message: str, source: dict | None = None) -> dict:
    finding_id = f"finding-{uuid.uuid4()}"
    with session.transaction() as connection:
        exists = connection.execute("SELECT 1 FROM audit_reports WHERE id = ? AND project_id = ?", (audit_id, session.project_id)).fetchone()
        if exists is None:
            raise DiagnosticError("audit_not_found")
        connection.execute("INSERT INTO findings (id, audit_id, rule_id, rule_version, severity, message, source_json) VALUES (?, ?, ?, ?, ?, ?, ?)", (finding_id, audit_id, rule_id, rule_version, severity, message, json_dumps(source or {})))
    return {"id": finding_id, "audit_id": audit_id, "rule_id": rule_id, "rule_version": rule_version, "severity": severity, "message": message, "source": source or {}, "status": "active"}


def add_waiver(session: ProjectSession, *, finding_id: str, scope: str, reason: str) -> dict:
    if not reason.strip():
        raise DiagnosticError("reason is required")
    connection = session.connect()
    try:
        row = connection.execute("SELECT f.id, f.message, a.report_json FROM findings f JOIN audit_reports a ON a.id = f.audit_id WHERE f.id = ? AND a.project_id = ?", (finding_id, session.project_id)).fetchone()
    finally:
        connection.close()
    if row is None:
        raise DiagnosticError("finding_not_found")
    report = json.loads(row[2]); revision = str(report.get("chapter_revision_id", "unknown"))
    chapter_id = report.get("chapter_id")
    if chapter_id:
        current = session.connect()
        try:
            current_row = current.execute("SELECT current_revision_id FROM chapters WHERE id = ? AND project_id = ?", (chapter_id, session.project_id)).fetchone()
        finally:
            current.close()
        if current_row is None or current_row[0] != revision:
            raise DiagnosticError("waiver_stale")
    fingerprint = finding_fingerprint(finding_id=finding_id, message=row[1], input_revision=revision)
    waiver_id = f"waiver-{uuid.uuid4()}"
    with session.transaction() as connection:
        connection.execute("INSERT INTO waivers (id, project_id, finding_fingerprint, scope, reason, input_revision) VALUES (?, ?, ?, ?, ?, ?)", (waiver_id, session.project_id, fingerprint, scope, reason, revision))
    return {"id": waiver_id, "finding_id": finding_id, "finding_fingerprint": fingerprint, "scope": scope, "reason": reason, "input_revision": revision}
