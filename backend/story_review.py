"""Author-controlled review, findings, proposals and commit gate.

This is deliberately a narrow facade over the existing StoryStateStore.  It
does not create another database or another publishing path: all rows live in
the same ``.storyide/story.sqlite3`` file, and every successful commit remains
an ordinary Story Commit history node.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any, Mapping, Sequence

from .story_documents import content_fingerprint
from .story_state import StoryStateError, StoryStateStore
from .utils import get_note_content


RULE_VERSION = "deterministic-v1"
FINDING_SEVERITIES = {"error", "warning", "info"}


class ReviewError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _decode(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        result = json.loads(value)
    except json.JSONDecodeError:
        return default
    return result


class ReviewService:
    def __init__(self, store: StoryStateStore, *, notes_root: str | Path | None = None) -> None:
        self.store = store
        self.notes_root = Path(notes_root).expanduser().resolve() if notes_root else None
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        with self.store._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS story_audits (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    chapter_id TEXT NOT NULL,
                    chapter_revision_id TEXT NOT NULL,
                    input_fingerprint TEXT NOT NULL,
                    rule_version TEXT NOT NULL,
                    status TEXT NOT NULL,
                    report_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS story_findings (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    audit_id TEXT NOT NULL,
                    rule_id TEXT NOT NULL,
                    rule_version TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    message TEXT NOT NULL,
                    source_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS story_waivers (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    finding_id TEXT NOT NULL,
                    audit_id TEXT NOT NULL,
                    input_fingerprint TEXT NOT NULL,
                    scope TEXT NOT NULL DEFAULT 'chapter',
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS story_proposal_meta (
                    proposal_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    task TEXT NOT NULL DEFAULT 'canon-proposal',
                    input_fingerprint TEXT NOT NULL DEFAULT '',
                    chapter_revision_id TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS story_review_idempotency (
                    project_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    commit_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(project_id, idempotency_key)
                );
                CREATE INDEX IF NOT EXISTS idx_story_findings_audit_status
                    ON story_findings(project_id, audit_id, status, severity);
                CREATE INDEX IF NOT EXISTS idx_story_waivers_finding
                    ON story_waivers(project_id, finding_id, input_fingerprint);
                """
            )

    @staticmethod
    def _latest_commit_id(connection: Any, project_id: str) -> str | None:
        row = connection.execute(
            "SELECT id FROM story_commits WHERE project_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        return row[0] if row else None

    def _context(self, chapter_id: str, chapter_revision_id: str) -> dict[str, Any]:
        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            raise ReviewError("chapter_not_found")
        if chapter["current_revision_id"] != chapter_revision_id:
            raise ReviewError("revision_not_current")
        content = ""
        if self.notes_root is not None:
            content = get_note_content(str(self.notes_root), chapter["note_path"]) or ""
        context = {
            "project_id": self.store.project_id,
            "chapter_id": chapter_id,
            "chapter_revision_id": chapter_revision_id,
            "content_fingerprint": content_fingerprint(content),
            "content_hash": chapter.get("content_hash", ""),
            "contract": chapter.get("contract", {}),
            "pov_entity_id": chapter.get("pov_entity_id"),
            "participant_entity_ids": chapter.get("participant_entity_ids", []),
            "entities": self.store.list_entities(status=None),
            "facts": self.store.list_facts(),
            "relationships": self.store.list_relationships(),
            "threads": self.store.list_threads(),
            "canon_head": None,
            "rule_version": RULE_VERSION,
        }
        with self.store._connect() as connection:
            context["canon_head"] = self._latest_commit_id(connection, self.store.project_id)
        context["fingerprint"] = hashlib.sha256(_json(context).encode("utf-8")).hexdigest()
        return context

    def _finding(self, row: Any) -> dict[str, Any]:
        item = dict(row)
        item["source"] = _decode(item.pop("source_json", None), {})
        return item

    def _audit(self, row: Any) -> dict[str, Any]:
        item = dict(row)
        item["report"] = _decode(item.pop("report_json", None), {})
        return item

    def _deterministic_findings(self, context: Mapping[str, Any]) -> list[dict[str, Any]]:
        findings: list[dict[str, Any]] = []
        contract = context.get("contract")
        forbidden = contract.get("forbidden") if isinstance(contract, Mapping) else None
        if forbidden and self.notes_root is not None:
            chapter = self.store.get_chapter(str(context["chapter_id"]))
            body = get_note_content(str(self.notes_root), chapter["note_path"]) if chapter else ""
            if str(forbidden) in str(body or ""):
                findings.append(
                    {
                        "rule_id": "contract.forbidden",
                        "severity": "error",
                        "message": "正文包含章节契约禁止的内容",
                        "source": {"field": "forbidden", "chapter_revision_id": context["chapter_revision_id"]},
                    }
                )
        for diagnostic in self.store.list_diagnostics():
            if diagnostic.get("severity") == "error":
                findings.append(
                    {
                        "rule_id": str(diagnostic.get("code", "story.diagnostic")),
                        "severity": "error",
                        "message": str(diagnostic.get("message") or diagnostic.get("code") or "故事检查失败"),
                        "source": dict(diagnostic),
                    }
                )
        return findings

    def create_audit(
        self,
        *,
        chapter_id: str,
        chapter_revision_id: str,
        run_rules: bool = True,
        report: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        context = self._context(chapter_id, chapter_revision_id)
        audit_id = f"audit_{uuid.uuid4().hex}"
        findings = self._deterministic_findings(context) if run_rules else []
        status = "verified" if run_rules else "unverified"
        audit_report = {
            "mode": "server_rules" if run_rules else "manual_record",
            "status": status,
            "rule_version": RULE_VERSION,
            "context": context,
            "context_fingerprint": context["fingerprint"],
            "findings": findings,
            "manual_report": dict(report or {}),
        }
        now = _now()
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO story_audits
                (id, project_id, chapter_id, chapter_revision_id, input_fingerprint,
                 rule_version, status, report_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    self.store.project_id,
                    chapter_id,
                    chapter_revision_id,
                    context["fingerprint"],
                    RULE_VERSION,
                    status,
                    _json(audit_report),
                    now,
                    now,
                ),
            )
            persisted: list[dict[str, Any]] = []
            for index, finding in enumerate(findings):
                finding_id = "finding_" + hashlib.sha256(
                    _json({"audit": audit_id, "index": index, "finding": finding}).encode("utf-8")
                ).hexdigest()[:32]
                connection.execute(
                    """
                    INSERT INTO story_findings
                    (id, project_id, audit_id, rule_id, rule_version, severity,
                     message, source_json, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
                    """,
                    (
                        finding_id,
                        self.store.project_id,
                        audit_id,
                        finding["rule_id"],
                        RULE_VERSION,
                        finding["severity"],
                        finding["message"],
                        _json(finding.get("source", {})),
                        now,
                        now,
                    ),
                )
                persisted.append({"id": finding_id, "audit_id": audit_id, **finding, "status": "active"})
            audit_report["findings"] = persisted
            connection.execute(
                "UPDATE story_audits SET report_json = ? WHERE id = ? AND project_id = ?",
                (_json(audit_report), audit_id, self.store.project_id),
            )
        return {
            "id": audit_id,
            "project_id": self.store.project_id,
            "chapter_id": chapter_id,
            "chapter_revision_id": chapter_revision_id,
            "input_fingerprint": context["fingerprint"],
            "rule_version": RULE_VERSION,
            "status": status,
            "report": audit_report,
            "findings": persisted,
        }

    def get_audit(self, audit_id: str) -> dict[str, Any] | None:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_audits WHERE id = ? AND project_id = ?",
                (audit_id, self.store.project_id),
            ).fetchone()
        return self._audit(row) if row else None

    def list_audits(
        self,
        *,
        chapter_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        if not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ReviewError("limit must be between 1 and 200")
        clauses = ["project_id = ?"]
        params: list[Any] = [self.store.project_id]
        if chapter_id:
            clauses.append("chapter_id = ?")
            params.append(str(chapter_id))
        params.append(limit)
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM story_audits WHERE {' AND '.join(clauses)} "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._audit(row) for row in rows]

    def list_findings(self, *, audit_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.store.project_id]
        if audit_id:
            clauses.append("audit_id = ?")
            params.append(audit_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM story_findings WHERE {' AND '.join(clauses)} ORDER BY created_at, id",
                params,
            ).fetchall()
        return [self._finding(row) for row in rows]

    def add_finding(
        self,
        *,
        audit_id: str,
        rule_id: str,
        severity: str,
        message: str,
        source: Mapping[str, Any] | None = None,
        rule_version: str = RULE_VERSION,
    ) -> dict[str, Any]:
        if severity not in FINDING_SEVERITIES:
            raise ReviewError("unsupported finding severity")
        if not str(rule_id).strip() or not str(message).strip():
            raise ReviewError("rule_id and message are required")
        audit = self.get_audit(audit_id)
        if audit is None:
            raise ReviewError("audit_not_found")
        now = _now()
        finding_id = f"finding_{uuid.uuid4().hex}"
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO story_findings
                (id, project_id, audit_id, rule_id, rule_version, severity,
                 message, source_json, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
                """,
                (
                    finding_id,
                    self.store.project_id,
                    audit_id,
                    str(rule_id).strip(),
                    rule_version,
                    severity,
                    str(message).strip(),
                    _json(dict(source or {})),
                    now,
                    now,
                ),
            )
        return self._finding(
            {
                "id": finding_id,
                "project_id": self.store.project_id,
                "audit_id": audit_id,
                "rule_id": str(rule_id).strip(),
                "rule_version": rule_version,
                "severity": severity,
                "message": str(message).strip(),
                "source_json": _json(dict(source or {})),
                "status": "active",
                "created_at": now,
                "updated_at": now,
            }
        )

    def waive_finding(self, finding_id: str, *, reason: str, scope: str = "chapter") -> dict[str, Any]:
        reason = str(reason or "").strip()
        if not reason:
            raise ReviewError("reason is required")
        with self.store._connect() as connection:
            row = connection.execute(
                """
                SELECT f.*, a.chapter_id, a.chapter_revision_id, a.input_fingerprint
                FROM story_findings f JOIN story_audits a ON a.id = f.audit_id
                WHERE f.id = ? AND f.project_id = ? AND a.project_id = ?
                """,
                (finding_id, self.store.project_id, self.store.project_id),
            ).fetchone()
        if row is None:
            raise ReviewError("finding_not_found")
        current = self.store.get_chapter(row["chapter_id"])
        if current is None or current["current_revision_id"] != row["chapter_revision_id"]:
            raise ReviewError("waiver_stale")
        waiver_id = f"waiver_{uuid.uuid4().hex}"
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO story_waivers
                (id, project_id, finding_id, audit_id, input_fingerprint, scope, reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    waiver_id,
                    self.store.project_id,
                    finding_id,
                    row["audit_id"],
                    row["input_fingerprint"],
                    scope,
                    reason,
                    _now(),
                ),
            )
        return {
            "id": waiver_id,
            "finding_id": finding_id,
            "audit_id": row["audit_id"],
            "input_fingerprint": row["input_fingerprint"],
            "scope": scope,
            "reason": reason,
        }

    def create_proposal(
        self,
        *,
        kind: str,
        payload: Mapping[str, Any],
        source_revision: str | None = None,
        task: str = "canon-proposal",
        input_fingerprint: str = "",
    ) -> dict[str, Any]:
        if not str(kind).strip() or not isinstance(payload, Mapping):
            raise ReviewError("proposal kind and payload are required")
        proposal = self.store.create_proposal(
            kind=str(kind).strip(),
            payload=dict(payload),
            source_revision=source_revision,
        )
        now = _now()
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO story_proposal_meta
                (proposal_id, project_id, task, input_fingerprint, chapter_revision_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    proposal["id"],
                    self.store.project_id,
                    str(task).strip() or "canon-proposal",
                    str(input_fingerprint or ""),
                    source_revision,
                    now,
                ),
            )
        proposal["task"] = str(task).strip() or "canon-proposal"
        proposal["input_fingerprint"] = str(input_fingerprint or "")
        return proposal

    def _proposal_rows(self, selected: Sequence[str], current_revision: str | None) -> list[dict[str, Any]]:
        proposals = {item["id"]: item for item in self.store.list_proposals()}
        result: list[dict[str, Any]] = []
        for proposal_id in sorted(set(selected)):
            proposal = proposals.get(proposal_id)
            if proposal is None or proposal.get("status") != "pending":
                raise ReviewError(f"proposal_stale: {proposal_id}")
            source_revision = proposal.get("source_revision")
            if source_revision and source_revision != current_revision:
                raise ReviewError(f"proposal_stale: {proposal_id}")
            result.append(proposal)
        return result

    def _preflight_proposals(self, proposals: Sequence[Mapping[str, Any]]) -> None:
        """Validate every canonical proposal before the first one is applied.

        Proposal rows are intentionally staged as JSON, so validation has to be
        repeated at the review boundary.  Keeping this pass side-effect free
        prevents a later invalid proposal from leaving an earlier proposal
        committed while the author-facing operation reports failure.
        """
        existing_relationships = {
            (
                str(item["source_entity_id"]),
                str(item["target_entity_id"]),
                str(item["relation_type"]).strip().lower(),
            )
            for item in self.store.list_relationships()
        }
        selected_relationships: set[tuple[str, str, str]] = set()
        for proposal in proposals:
            kind = str(proposal.get("kind") or "").strip().lower()
            if kind not in {"fact", "relationship", "relation"}:
                continue
            payload = proposal.get("payload")
            if not isinstance(payload, Mapping):
                raise ReviewError(f"proposal validation failed: {kind} payload must be an object")
            try:
                if kind == "fact":
                    self.store.validate_fact_input(
                        subject_entity_id=payload.get("subject_entity_id", ""),
                        predicate=payload.get("predicate", ""),
                        object_entity_id=payload.get("object_entity_id"),
                        object_value=payload.get("object_value"),
                        status=payload.get("status", "active"),
                        evidence=payload.get("evidence", []),
                        valid_from=payload.get("valid_from"),
                        valid_to=payload.get("valid_to"),
                        source="author",
                        confidence=payload.get("confidence", "confirmed"),
                        revision_id=payload.get("revision_id", "proposal"),
                        notes=payload.get("notes", ""),
                    )
                    continue

                source_entity_id = payload.get("source_entity_id", payload.get("from_entity_id", ""))
                target_entity_id = payload.get("target_entity_id", payload.get("to_entity_id", ""))
                relation_type = str(payload.get("relation_type", payload.get("type", ""))).strip().lower()
                self.store.validate_relationship_input(
                    source_entity_id=source_entity_id,
                    target_entity_id=target_entity_id,
                    relation_type=relation_type,
                    direction=payload.get("direction"),
                    evidence=payload.get("evidence", []),
                    status=payload.get("status", "active"),
                    valid_from=payload.get("valid_from"),
                    valid_to=payload.get("valid_to"),
                    visibility=payload.get("visibility", "public"),
                    source="author",
                    confidence=payload.get("confidence", "confirmed"),
                    revision_id=payload.get("revision_id", "proposal"),
                    notes=payload.get("notes", ""),
                )
                relationship_key = (str(source_entity_id).strip(), str(target_entity_id).strip(), relation_type)
                if relationship_key in existing_relationships or relationship_key in selected_relationships:
                    raise StoryStateError("relationship already exists")
                selected_relationships.add(relationship_key)
            except (StoryStateError, ValueError, TypeError) as exc:
                raise ReviewError(f"proposal validation failed: {exc}") from exc

    def _apply_proposal(self, proposal: Mapping[str, Any]) -> None:
        kind = str(proposal.get("kind") or "").lower()
        payload = proposal.get("payload") or {}
        if kind == "fact":
            if not isinstance(payload, Mapping):
                raise ReviewError("fact proposal payload must be an object")
            self.store.create_fact(
                subject_entity_id=payload.get("subject_entity_id", ""),
                predicate=payload.get("predicate", ""),
                object_entity_id=payload.get("object_entity_id"),
                object_value=payload.get("object_value"),
                status=payload.get("status", "active"),
                evidence=payload.get("evidence", []),
                valid_from=payload.get("valid_from"),
                valid_to=payload.get("valid_to"),
                source="author",
                confidence=payload.get("confidence", "confirmed"),
                revision_id=payload.get("revision_id", "proposal"),
                notes=payload.get("notes", ""),
            )
        elif kind in {"relationship", "relation"}:
            if not isinstance(payload, Mapping):
                raise ReviewError("relationship proposal payload must be an object")
            self.store.create_relationship(
                source_entity_id=payload.get("source_entity_id", payload.get("from_entity_id", "")),
                target_entity_id=payload.get("target_entity_id", payload.get("to_entity_id", "")),
                relation_type=payload.get("relation_type", payload.get("type", "")),
                direction=payload.get("direction"),
                evidence=payload.get("evidence", []),
                status=payload.get("status", "active"),
                valid_from=payload.get("valid_from"),
                valid_to=payload.get("valid_to"),
                visibility=payload.get("visibility", "public"),
                source="author",
                confidence=payload.get("confidence", "confirmed"),
                revision_id=payload.get("revision_id", "proposal"),
                notes=payload.get("notes", ""),
            )
        # draft/direction/outline/review proposals are intentionally staged
        # records. Only explicit canonical fact/relationship proposals mutate
        # Story state at the commit gate.

    def commit(
        self,
        *,
        audit_id: str,
        message: str,
        idempotency_key: str,
        selected_proposal_ids: Sequence[str] = (),
        author: str = "author",
    ) -> dict[str, Any]:
        message = str(message or "").strip()
        idempotency_key = str(idempotency_key or "").strip()
        if not message or not idempotency_key:
            raise ReviewError("message and idempotency_key are required")
        payload_hash = hashlib.sha256(
            _json({"audit_id": audit_id, "message": message, "selected": sorted(set(selected_proposal_ids))}).encode("utf-8")
        ).hexdigest()
        with self.store._connect() as connection:
            previous = connection.execute(
                "SELECT payload_sha256, commit_id FROM story_review_idempotency WHERE project_id = ? AND idempotency_key = ?",
                (self.store.project_id, idempotency_key),
            ).fetchone()
        if previous:
            if previous["payload_sha256"] != payload_hash:
                raise ReviewError("idempotency_conflict")
            commit = self.store.get_commit(previous["commit_id"])
            if commit is None:
                raise ReviewError("commit_not_found")
            return {"commit": commit, "replayed": True}

        audit = self.get_audit(audit_id)
        if audit is None:
            raise ReviewError("audit_not_found")
        if audit["status"] != "verified":
            raise ReviewError("audit_unverified")
        current_chapter = self.store.get_chapter(audit["chapter_id"])
        if current_chapter is None or current_chapter["current_revision_id"] != audit["chapter_revision_id"]:
            raise ReviewError("audit_stale")
        current_context = self._context(audit["chapter_id"], audit["chapter_revision_id"])
        if current_context["fingerprint"] != audit["input_fingerprint"]:
            raise ReviewError("audit_stale")

        findings = self.list_findings(audit_id=audit_id, status="active")
        with self.store._connect() as connection:
            waived = {
                row["finding_id"]
                for row in connection.execute(
                    "SELECT finding_id FROM story_waivers WHERE project_id = ? AND audit_id = ? AND input_fingerprint = ?",
                    (self.store.project_id, audit_id, audit["input_fingerprint"]),
                ).fetchall()
            }
        blocked = [finding for finding in findings if finding["severity"] == "error" and finding["id"] not in waived]
        if blocked:
            raise ReviewError(f"audit_blocked: {blocked[0]['id']}")
        proposals = self._proposal_rows(selected_proposal_ids, audit["chapter_revision_id"])
        self._preflight_proposals(proposals)
        for proposal in proposals:
            self._apply_proposal(proposal)
        for proposal in proposals:
            self.store.set_proposal_status(proposal["id"], "accepted")
        commit = self.store.create_commit(message=message, author=author)
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO story_review_idempotency
                (project_id, idempotency_key, payload_sha256, commit_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (self.store.project_id, idempotency_key, payload_hash, commit["id"], _now()),
            )
        return {"commit": self.store.get_commit(commit["id"]) or commit, "replayed": False}
