"""Queue narrative jobs and apply staged drafts with optimistic concurrency."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from ..ai.narrative import get_generation_session
from ..jobs.service import Job, JobError, create_job
from ..manuscript.service import _body_hash
from ..storage.db import ProjectSession, json_dumps
from ..writing.cards import get_card_set


class NarrativeApplyError(RuntimeError):
    pass


def _job_payload(job: Job) -> dict[str, Any]:
    return {"id": job.id, "task": job.task, "status": job.status, "input": job.input, "attempt": job.attempt}


def _fresh_generation(session: ProjectSession, generation_id: str) -> dict:
    generation = get_generation_session(session, generation_id)
    if generation is None:
        raise NarrativeApplyError("generation_not_found")
    if generation["status"] == "stale":
        raise NarrativeApplyError("generation_stale")
    connection = session.connect()
    try:
        row = connection.execute(
            "SELECT c.current_revision_id, c.current_contract_revision_id, p.head_commit_id FROM chapters c JOIN project_meta p ON p.project_id = c.project_id WHERE c.id = ? AND c.project_id = ?",
            (generation["chapter_id"], session.project_id),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise NarrativeApplyError("chapter_not_found")
    if tuple(row) != (generation["chapter_revision_id"], generation["contract_revision_id"], generation["head_commit_id"]):
        with session.transaction() as tx:
            tx.execute(
                "UPDATE generation_sessions SET status = 'stale', stale_reason = 'chapter or canon changed', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ?",
                (generation_id, session.project_id),
            )
        raise NarrativeApplyError("generation_stale")
    return generation


def enqueue_direction_job(session: ProjectSession, generation_id: str, *, idempotency_key: str) -> dict:
    generation = _fresh_generation(session, generation_id)
    card_set = get_card_set(session, generation["card_set_id"])
    if card_set is None:
        raise NarrativeApplyError("card_set_not_found")
    try:
        job = create_job(
            session,
            task="chapter.direction.generate",
            input={
                "generation_id": generation_id,
                "context": generation["context"],
                "cards": card_set,
                "option_count": 3,
                "input_fingerprint": generation["input_fingerprint"],
            },
            idempotency_key=idempotency_key,
        )
    except JobError as exc:
        raise NarrativeApplyError(str(exc)) from exc
    return _job_payload(job)


def enqueue_outline_job(session: ProjectSession, generation_id: str, decision_id: str, *, idempotency_key: str) -> dict:
    generation = _fresh_generation(session, generation_id)
    decision = generation.get("decision")
    if decision is None or decision["id"] != decision_id:
        raise NarrativeApplyError("direction_decision_required")
    try:
        job = create_job(
            session,
            task="chapter.outline.generate",
            input={"generation_id": generation_id, "context": generation["context"], "decision": decision},
            idempotency_key=idempotency_key,
        )
    except JobError as exc:
        raise NarrativeApplyError(str(exc)) from exc
    return _job_payload(job)


def _load_draft_input(session: ProjectSession, generation_id: str, draft_run_id: str, *, kind: str) -> tuple[dict, Any]:
    generation = _fresh_generation(session, generation_id)
    connection = session.connect()
    try:
        row = connection.execute(
            "SELECT id, kind, result_json, status FROM draft_runs WHERE id = ? AND generation_id = ? AND project_id = ?",
            (draft_run_id, generation_id, session.project_id),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise NarrativeApplyError("draft_not_found")
    if row[1] != kind:
        raise NarrativeApplyError(f"{kind}_required")
    if row[3] != "ready":
        raise NarrativeApplyError("draft_not_ready")
    return generation, json.loads(row[2])


def enqueue_draft_job(session: ProjectSession, generation_id: str, draft_run_id: str, *, idempotency_key: str) -> dict:
    generation, outline = _load_draft_input(session, generation_id, draft_run_id, kind="outline")
    if not isinstance(outline, dict):
        raise NarrativeApplyError("outline_required")
    try:
        job = create_job(
            session,
            task="chapter.draft.generate",
            input={"generation_id": generation_id, "context": generation["context"], "outline": outline, "source_draft_run_id": draft_run_id},
            idempotency_key=idempotency_key,
        )
    except JobError as exc:
        raise NarrativeApplyError(str(exc)) from exc
    return _job_payload(job)


def enqueue_audit_job(session: ProjectSession, generation_id: str, draft_run_id: str, *, idempotency_key: str) -> dict:
    generation, draft = _load_draft_input(session, generation_id, draft_run_id, kind="draft")
    if not isinstance(draft, str) or not draft.strip():
        raise NarrativeApplyError("draft_required")
    try:
        job = create_job(
            session,
            task="chapter.continuity.audit",
            input={"generation_id": generation_id, "context": generation["context"], "draft": draft, "source_draft_run_id": draft_run_id},
            idempotency_key=idempotency_key,
        )
    except JobError as exc:
        raise NarrativeApplyError(str(exc)) from exc
    return _job_payload(job)


def _apply_payload_hash(draft_run_id: str, expected_revision_id: str) -> str:
    return hashlib.sha256(json_dumps({"draft_run_id": draft_run_id, "expected_revision_id": expected_revision_id}).encode("utf-8")).hexdigest()


def apply_narrative_draft(session: ProjectSession, *, draft_run_id: str, expected_revision_id: str, idempotency_key: str) -> dict:
    if not draft_run_id.strip() or not expected_revision_id.strip() or not idempotency_key.strip():
        raise NarrativeApplyError("draft_run_id, expected_revision_id, and idempotency_key are required")
    payload_hash = _apply_payload_hash(draft_run_id, expected_revision_id)
    replay_revision_id: str | None = None
    with session.transaction() as tx:
        previous = tx.execute(
            "SELECT payload_sha256, result_id FROM idempotency_records WHERE project_id = ? AND idempotency_key = ?",
            (session.project_id, idempotency_key),
        ).fetchone()
        if previous is not None:
            if previous[0] != payload_hash:
                raise NarrativeApplyError("idempotency_conflict")
            replay_revision_id = previous[1]
        else:
            row = tx.execute(
                """SELECT d.id, d.generation_id, d.kind, d.result_json, d.status,
                          g.chapter_id, g.chapter_revision_id, g.contract_revision_id,
                          g.head_commit_id, g.status
                   FROM draft_runs d JOIN generation_sessions g ON g.id = d.generation_id
                   WHERE d.id = ? AND d.project_id = ? AND g.project_id = ?""",
                (draft_run_id, session.project_id, session.project_id),
            ).fetchone()
            if row is None:
                raise NarrativeApplyError("draft_not_found")
            if row[2] != "draft":
                raise NarrativeApplyError("draft_required")
            if row[4] != "ready":
                raise NarrativeApplyError("draft_not_ready")
            if row[9] == "stale":
                raise NarrativeApplyError("generation_stale")
            current = tx.execute(
                "SELECT c.current_revision_id, c.current_contract_revision_id, p.head_commit_id FROM chapters c JOIN project_meta p ON p.project_id = c.project_id WHERE c.id = ? AND c.project_id = ?",
                (row[5], session.project_id),
            ).fetchone()
            if current is None:
                raise NarrativeApplyError("chapter_not_found")
            if tuple(current) != (row[6], row[7], row[8]) or current[0] != expected_revision_id:
                tx.execute(
                    "UPDATE generation_sessions SET status = 'stale', stale_reason = 'chapter or canon changed', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ?",
                    (row[1], session.project_id),
                )
                raise NarrativeApplyError("generation_stale")
            body = json.loads(row[3])
            if not isinstance(body, str) or not body.strip():
                raise NarrativeApplyError("draft_body_required")
            revision_id = f"revision-{uuid.uuid4()}"
            tx.execute(
                "INSERT INTO chapter_revisions (id, project_id, chapter_id, body, body_sha256) VALUES (?, ?, ?, ?, ?)",
                (revision_id, session.project_id, row[5], body, _body_hash(body)),
            )
            tx.execute(
                "UPDATE chapters SET current_revision_id = ? WHERE id = ? AND project_id = ?",
                (revision_id, row[5], session.project_id),
            )
            workspace_revision = session.bump_revision(tx)
            tx.execute("UPDATE draft_runs SET status = 'applied' WHERE id = ? AND project_id = ? AND status = 'ready'", (draft_run_id, session.project_id))
            tx.execute(
                "INSERT INTO idempotency_records (project_id, idempotency_key, payload_sha256, result_id) VALUES (?, ?, ?, ?)",
                (session.project_id, idempotency_key, payload_hash, revision_id),
            )
            replay_revision_id = revision_id
    connection = session.connect()
    try:
        revision_row = connection.execute(
            "SELECT id, chapter_id, body FROM chapter_revisions WHERE id = ? AND project_id = ?",
            (replay_revision_id, session.project_id),
        ).fetchone()
        meta = connection.execute("SELECT workspace_revision FROM project_meta WHERE project_id = ?", (session.project_id,)).fetchone()
    finally:
        connection.close()
    if revision_row is None:
        raise NarrativeApplyError("idempotency_result_missing")
    return {
        "revision": {"id": revision_row[0], "chapter_id": revision_row[1], "body": revision_row[2], "workspace_revision": int(meta[0])},
        "draft_run_id": draft_run_id,
        "proposals": _list_pending_proposals(session),
    }


def _list_pending_proposals(session: ProjectSession) -> list[dict]:
    connection = session.connect()
    try:
        rows = connection.execute(
            "SELECT id, proposal_type, payload_json, input_revision, source_json, status FROM proposals WHERE project_id = ? AND status = 'pending' ORDER BY rowid",
            (session.project_id,),
        ).fetchall()
    finally:
        connection.close()
    return [{"id": row[0], "proposal_type": row[1], "payload": json.loads(row[2]), "input_revision": row[3], "source": json.loads(row[4]), "status": row[5]} for row in rows]
