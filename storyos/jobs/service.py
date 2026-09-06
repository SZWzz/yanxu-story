"""Persistent, replayable job records used by AI and indexing tasks."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import uuid

from ..storage.db import ProjectSession, json_dumps


class JobError(RuntimeError):
    pass


@dataclass(frozen=True)
class Job:
    id: str
    task: str
    status: str
    input: dict
    attempt: int
    result: dict | None
    error: dict | None


def _job(row) -> Job:
    return Job(row["id"], row["task"], row["status"], json.loads(row["input_json"]), int(row["attempt"]), json.loads(row["result_json"]) if row["result_json"] else None, json.loads(row["error_json"]) if row["error_json"] else None)


def _append_event(connection, job_id: str, event_type: str, payload: dict) -> None:
    seq = int(connection.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM job_events WHERE job_id = ?", (job_id,)).fetchone()[0])
    connection.execute("INSERT INTO job_events (job_id, seq, event_type, payload_json) VALUES (?, ?, ?, ?)", (job_id, seq, event_type, json_dumps(payload)))


def create_job(session: ProjectSession, *, task: str, input: dict, idempotency_key: str) -> Job:
    if not task.strip() or not idempotency_key.strip():
        raise JobError("task and idempotency_key are required")
    payload = {"task": task, "input": input}
    import hashlib
    payload_hash = hashlib.sha256(json_dumps(payload).encode("utf-8")).hexdigest()
    with session.transaction() as connection:
        previous = connection.execute("SELECT payload_sha256, result_id FROM idempotency_records WHERE project_id = ? AND idempotency_key = ?", (session.project_id, idempotency_key)).fetchone()
        if previous:
            if previous[0] != payload_hash:
                raise JobError("idempotency_conflict")
            row = connection.execute("SELECT * FROM jobs WHERE id = ? AND project_id = ?", (previous[1], session.project_id)).fetchone()
            if row is not None:
                return _job(row)
        job_id = f"job-{uuid.uuid4()}"
        connection.execute("INSERT INTO jobs (id, project_id, task, status, input_json, attempt) VALUES (?, ?, ?, 'queued', ?, 1)", (job_id, session.project_id, task, json_dumps(input)))
        _append_event(connection, job_id, "queued", {"attempt": 1})
        connection.execute("INSERT OR REPLACE INTO idempotency_records (project_id, idempotency_key, payload_sha256, result_id) VALUES (?, ?, ?, ?)", (session.project_id, idempotency_key, payload_hash, job_id))
    connection = session.connect()
    try:
        return _job(connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
    finally:
        connection.close()


def get_job(session: ProjectSession, job_id: str) -> Job | None:
    connection = session.connect()
    try:
        row = connection.execute("SELECT * FROM jobs WHERE id = ? AND project_id = ?", (job_id, session.project_id)).fetchone()
    finally:
        connection.close()
    return _job(row) if row else None


def list_events(session: ProjectSession, job_id: str, *, after: int = 0) -> list[dict]:
    connection = session.connect()
    try:
        rows = connection.execute("SELECT seq, event_type, payload_json, created_at FROM job_events WHERE job_id = ? AND seq > ? ORDER BY seq", (job_id, after)).fetchall()
    finally:
        connection.close()
    return [{"seq": int(row[0]), "event_type": row[1], "payload": json.loads(row[2]), "created_at": row[3]} for row in rows]


def record_event(session: ProjectSession, job_id: str, event_type: str, payload: dict | None = None) -> None:
    """Append a replayable event for a known project job."""

    if not str(event_type).strip():
        raise JobError("event_type is required")
    with session.transaction() as connection:
        row = connection.execute("SELECT id FROM jobs WHERE id = ? AND project_id = ?", (job_id, session.project_id)).fetchone()
        if row is None:
            raise JobError("job_not_found")
        _append_event(connection, job_id, event_type, dict(payload or {}))


def cancel_job(session: ProjectSession, job_id: str) -> Job:
    with session.transaction() as connection:
        row = connection.execute("SELECT * FROM jobs WHERE id = ? AND project_id = ?", (job_id, session.project_id)).fetchone()
        if row is None:
            raise JobError("job_not_found")
        if row["status"] in {"queued", "running"}:
            connection.execute("UPDATE jobs SET status = 'canceled', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (job_id,))
            _append_event(connection, job_id, "canceled", {})
        row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _job(row)


def retry_job(session: ProjectSession, job_id: str, *, idempotency_key: str) -> Job:
    with session.transaction() as connection:
        row = connection.execute("SELECT * FROM jobs WHERE id = ? AND project_id = ?", (job_id, session.project_id)).fetchone()
        if row is None:
            raise JobError("job_not_found")
        if row["status"] == "outcome_unknown":
            raise JobError("outcome_unknown_requires_manual_review")
        if row["status"] not in {"failed", "canceled"}:
            raise JobError("job_not_retryable")
        new_id = f"job-{uuid.uuid4()}"; attempt = int(row["attempt"]) + 1
        connection.execute("INSERT INTO jobs (id, project_id, task, status, input_json, attempt) VALUES (?, ?, ?, 'queued', ?, ?)", (new_id, session.project_id, row["task"], row["input_json"], attempt))
        _append_event(connection, new_id, "queued", {"attempt": attempt, "retry_of": job_id})
        import hashlib
        payload_hash = hashlib.sha256(json_dumps({"retry_of": job_id, "attempt": attempt}).encode("utf-8")).hexdigest()
        connection.execute("INSERT INTO idempotency_records (project_id, idempotency_key, payload_sha256, result_id) VALUES (?, ?, ?, ?)", (session.project_id, idempotency_key, payload_hash, new_id))
        row = connection.execute("SELECT * FROM jobs WHERE id = ?", (new_id,)).fetchone()
    return _job(row)


def claim_job(session: ProjectSession, *, worker_id: str, lease_seconds: int = 60) -> tuple[Job, str] | None:
    if not worker_id.strip():
        raise JobError("worker_id is required")
    with session.transaction() as connection:
        expired = connection.execute(
            "SELECT id, attempt FROM jobs WHERE project_id = ? AND status = 'running' AND lease_expires_at IS NOT NULL AND lease_expires_at <= CURRENT_TIMESTAMP",
            (session.project_id,),
        ).fetchall()
        for expired_job in expired:
            connection.execute(
                "UPDATE jobs SET status = 'outcome_unknown', worker_id = NULL, lease_token = NULL, lease_expires_at = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ? AND status = 'running'",
                (expired_job[0], session.project_id),
            )
            connection.execute(
                "UPDATE model_calls SET status = 'outcome_unknown' WHERE job_id = ? AND project_id = ? AND status = 'running'",
                (expired_job[0], session.project_id),
            )
            _append_event(connection, expired_job[0], "outcome_unknown", {"reason": "lease_expired", "attempt": expired_job[1]})
        row = connection.execute("SELECT * FROM jobs WHERE project_id = ? AND status = 'queued' ORDER BY created_at, rowid LIMIT 1", (session.project_id,)).fetchone()
        if row is None:
            return None
        token = str(uuid.uuid4())
        connection.execute("UPDATE jobs SET status = 'running', worker_id = ?, lease_token = ?, lease_expires_at = datetime('now', ?) , updated_at = CURRENT_TIMESTAMP WHERE id = ?", (worker_id, token, f"+{max(1, lease_seconds)} seconds", row["id"]))
        _append_event(connection, row["id"], "running", {"worker_id": worker_id, "attempt": row["attempt"]})
        fresh = connection.execute("SELECT * FROM jobs WHERE id = ?", (row["id"],)).fetchone()
    return _job(fresh), token


def heartbeat(session: ProjectSession, job_id: str, *, lease_token: str, lease_seconds: int = 60) -> bool:
    with session.transaction() as connection:
        result = connection.execute("UPDATE jobs SET lease_expires_at = datetime('now', ?), updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ? AND status = 'running' AND lease_token = ?", (f"+{max(1, lease_seconds)} seconds", job_id, session.project_id, lease_token))
    return result.rowcount == 1


def finish_job(session: ProjectSession, job_id: str, *, lease_token: str, result: dict | None = None, error: dict | None = None, status: str | None = None) -> Job:
    final_status = status or ("failed" if error else "succeeded")
    if final_status not in {"succeeded", "failed", "outcome_unknown"}:
        raise JobError("invalid final status")
    with session.transaction() as connection:
        row = connection.execute("SELECT * FROM jobs WHERE id = ? AND project_id = ? AND status = 'running' AND lease_token = ?", (job_id, session.project_id, lease_token)).fetchone()
        if row is None:
            raise JobError("lease_invalid")
        connection.execute("UPDATE jobs SET status = ?, result_json = ?, error_json = ?, lease_token = NULL, lease_expires_at = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (final_status, json_dumps(result) if result is not None else None, json_dumps(error) if error is not None else None, job_id))
        _append_event(connection, job_id, final_status, {"result": result, "error": error})
        fresh = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _job(fresh)
