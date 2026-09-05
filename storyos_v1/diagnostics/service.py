"""Persisted findings and scoped waivers; waivers never mutate source text."""

from __future__ import annotations

import hashlib
import json
import uuid

from ..storage.db import ProjectSession, json_dumps


class DiagnosticError(RuntimeError):
    pass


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
    report = json.loads(row[2]); revision = str(report.get("chapter_revision_id", "unknown")); fingerprint = hashlib.sha256(json_dumps({"finding_id": finding_id, "message": row[1], "input_revision": revision}).encode()).hexdigest()
    waiver_id = f"waiver-{uuid.uuid4()}"
    with session.transaction() as connection:
        connection.execute("INSERT INTO waivers (id, project_id, finding_fingerprint, scope, reason, input_revision) VALUES (?, ?, ?, ?, ?, ?)", (waiver_id, session.project_id, fingerprint, scope, reason, revision))
    return {"id": waiver_id, "finding_id": finding_id, "finding_fingerprint": fingerprint, "scope": scope, "reason": reason, "input_revision": revision}
