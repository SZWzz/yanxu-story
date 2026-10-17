"""Durable project-scoped jobs for the current FastAPI process.

Jobs are stored in the existing Story SQLite database.  The service supplies
the queue/lease/event contract; an app lifespan worker may claim and execute a
job, while a restart can safely recover expired leases as outcome_unknown.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import uuid
from typing import Any, Mapping

from .execution_admission import (
    ensure_payload_within_limit,
    ensure_queue_capacity,
    execution_admission_lock,
    has_execution_slot,
)


JOB_STATUSES = {
    "queued",
    "running",
    "succeeded",
    "failed",
    "canceled",
    "outcome_unknown",
    "stale",
}

# 匿名 claim 的候选扫描有显式上限，避免异常竞争形状带来无界更新循环。
_CLAIM_SCAN_LIMIT = 200


#: 不由 agent 回合发起、而是作者/控制台直接触发的长任务。它们没有 agent 出处是**设计如此**。
NON_AGENT_JOB_TASKS = frozenset({"story.rag_index.refresh"})


class JobError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def job_payload_hash(
    *, task: str, input: Mapping[str, Any], input_fingerprint: str = "",
    chapter_id: str | None = None, chapter_revision_id: str | None = None,
    story_commit_id: str | None = None,
) -> str:
    """The exact fingerprint an idempotency key is bound to.

    Exposed so a caller that has to decide *before* enqueueing whether a key is being
    replayed with a different payload compares apples to apples instead of copying the
    formula (a second copy is how "same request, different body" stops being a conflict).
    """

    return hashlib.sha256(
        _json({
            "task": task,
            "input": dict(input),
            "input_fingerprint": input_fingerprint,
            "chapter_id": chapter_id,
            "chapter_revision_id": chapter_revision_id,
            "story_commit_id": story_commit_id,
        }).encode("utf-8")
    ).hexdigest()


def _parse(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return default
    return parsed


class DurableJobService:
    def __init__(self, store: Any) -> None:
        self.store = store

    @staticmethod
    def _row(row: Any) -> dict[str, Any]:
        if row is None:
            return {}
        item = dict(row)
        item["input"] = _parse(item.pop("input_json", None), {})
        item["result"] = _parse(item.pop("result_json", None), None)
        item["error"] = _parse(item.pop("error_json", None), None)
        return item

    def _append_event(self, connection: Any, job_id: str, event_type: str, payload: Mapping[str, Any] | None = None) -> None:
        if not str(event_type).strip():
            raise JobError("event_type is required")
        seq = int(
            connection.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 FROM story_job_events WHERE job_id = ? AND project_id = ?",
                (job_id, self.store.project_id),
            ).fetchone()[0]
        )
        connection.execute(
            """
            INSERT INTO story_job_events
            (job_id, seq, project_id, event_type, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (job_id, seq, self.store.project_id, event_type, _json(dict(payload or {})), _now()),
        )

    def _enqueue_connection(
        self,
        connection: Any,
        *,
        agent_connection: Any | None = None,
        task: str,
        input: Mapping[str, Any],
        idempotency_key: str,
        input_fingerprint: str,
        chapter_id: str | None,
        chapter_revision_id: str | None,
        story_commit_id: str | None,
        attempt: int,
    ) -> dict[str, Any]:
        """Insert or replay one job using the caller's already-open transaction."""
        task = str(task or "").strip()
        idempotency_key = str(idempotency_key or "").strip()
        if not task or not idempotency_key:
            raise JobError("task and idempotency_key are required")
        if not isinstance(input, Mapping):
            raise JobError("input must be an object")
        if not isinstance(attempt, int) or attempt < 1:
            raise JobError("attempt must be a positive integer")

        input_dict = dict(input)
        if not input_fingerprint:
            input_fingerprint = hashlib.sha256(_json(input_dict).encode("utf-8")).hexdigest()
        payload_hash = job_payload_hash(
            task=task,
            input=input_dict,
            input_fingerprint=input_fingerprint,
            chapter_id=chapter_id,
            chapter_revision_id=chapter_revision_id,
            story_commit_id=story_commit_id,
        )
        previous = connection.execute(
            "SELECT payload_sha256, job_id FROM story_job_idempotency WHERE project_id = ? AND idempotency_key = ?",
            (self.store.project_id, idempotency_key),
        ).fetchone()
        if previous:
            if previous["payload_sha256"] != payload_hash:
                raise JobError("idempotency_conflict")
            row = connection.execute(
                "SELECT * FROM story_jobs WHERE id = ? AND project_id = ?",
                (previous["job_id"], self.store.project_id),
            ).fetchone()
            if row is not None:
                return self._row(row)

        ensure_payload_within_limit(input_dict)
        ensure_queue_capacity(
            connection,
            project_id=self.store.project_id,
            agent_connection=agent_connection,
            story_connection=connection,
        )

        now = _now()
        job_id = f"job_{uuid.uuid4().hex}"
        connection.execute(
            """
            INSERT INTO story_jobs
            (id, project_id, task, status, input_json, input_fingerprint, chapter_id,
             chapter_revision_id, story_commit_id, attempt, created_at, updated_at)
            VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                self.store.project_id,
                task,
                _json(input_dict),
                input_fingerprint,
                chapter_id,
                chapter_revision_id,
                story_commit_id,
                attempt,
                now,
                now,
            ),
        )
        self._append_event(connection, job_id, "queued", {"attempt": attempt})
        connection.execute(
            """
            INSERT INTO story_job_idempotency
            (project_id, idempotency_key, payload_sha256, job_id, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (self.store.project_id, idempotency_key, payload_hash, job_id, now),
        )
        row = connection.execute("SELECT * FROM story_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row(row)

    def enqueue(
        self,
        *,
        task: str,
        input: Mapping[str, Any],
        idempotency_key: str,
        input_fingerprint: str = "",
        chapter_id: str | None = None,
        chapter_revision_id: str | None = None,
        story_commit_id: str | None = None,
        attempt: int = 1,
    ) -> dict[str, Any]:
        with execution_admission_lock(self.store.state_dir), self.store._agent_connect() as agent_connection:
            with self.store.transaction(immediate=True) as connection:
                return self._enqueue_connection(
                    connection,
                    agent_connection=agent_connection,
                    task=task,
                    input=input,
                    idempotency_key=idempotency_key,
                    input_fingerprint=input_fingerprint,
                    chapter_id=chapter_id,
                    chapter_revision_id=chapter_revision_id,
                    story_commit_id=story_commit_id,
                    attempt=attempt,
                )

    def enqueue_in_transaction(
        self,
        connection: Any,
        *,
        task: str,
        input: Mapping[str, Any],
        idempotency_key: str,
        input_fingerprint: str = "",
        chapter_id: str | None = None,
        chapter_revision_id: str | None = None,
        story_commit_id: str | None = None,
        attempt: int = 1,
    ) -> dict[str, Any]:
        """Enqueue inside a caller-owned transaction that also commits its owner row."""
        with execution_admission_lock(self.store.state_dir), self.store._agent_connect() as agent_connection:
            return self._enqueue_connection(
                connection,
                agent_connection=agent_connection,
                task=task,
                input=input,
                idempotency_key=idempotency_key,
                input_fingerprint=input_fingerprint,
                chapter_id=chapter_id,
                chapter_revision_id=chapter_revision_id,
                story_commit_id=story_commit_id,
                attempt=attempt,
            )

    def attach_agent_provenance(
        self, job_id: str, *, turn_id: str, attempt_id: str
    ) -> dict[str, Any]:
        """记下「这一跑要求做的这个 job」（HA05 第 3 层）。

        只写一次：同一件工作从两个回合请求仍然是同一个 job（幂等键管这件事），出处保留**第一次**
        那一跑；换一跑来认领同一个 job 会被明确拒绝，而不是悄悄改写出处 —— 那会让业务步与 run 步对不上。
        """

        turn_id = str(turn_id or "")
        attempt_id = str(attempt_id or "")
        if not turn_id:
            raise JobError("agent provenance requires a turn id")
        with self.store.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT agent_turn_id, agent_attempt_id FROM story_jobs "
                "WHERE id = ? AND project_id = ?",
                (str(job_id), self.store.project_id),
            ).fetchone()
            if row is None:
                raise JobError("job not found")
            current_turn = str(row["agent_turn_id"] or "")
            current_attempt = str(row["agent_attempt_id"] or "")
            if current_turn:
                if current_turn != turn_id or current_attempt != attempt_id:
                    raise JobError("job already has a different agent provenance")
                return {"job_id": str(job_id), "attached": False, "agent_turn_id": current_turn}
            connection.execute(
                "UPDATE story_jobs SET agent_turn_id = ?, agent_attempt_id = ?, updated_at = ? "
                "WHERE id = ? AND project_id = ?",
                (turn_id, attempt_id, _now(), str(job_id), self.store.project_id),
            )
        return {"job_id": str(job_id), "attached": True, "agent_turn_id": turn_id}

    def progress(self, job_id: str) -> dict[str, Any]:
        """一个长任务的**唯一**进度视图：业务游标（job 的 attempt/状态）加上它的出处。

        它不推进任何状态。`provenance_missing` 是如实报告：迁移前创建的 job 没有出处，
        那就不假装它来自某一跑。
        """

        job = self.get(job_id)
        if job is None:
            raise JobError("job not found")
        events = self.events(job_id, after=0)
        turn_id = str(job.get("agent_turn_id") or "")
        attempt_id = str(job.get("agent_attempt_id") or "")
        # 出处的三种情况要分开：这一版有些 job 本来就**不是**某一跑要的（作者从控制台发起的
        # 索引刷新），把它们报成「缺出处」和把真正的缺口藏起来一样糟。
        task = str(job.get("task") or "")
        if turn_id:
            origin = "agent"
        elif task in NON_AGENT_JOB_TASKS:
            origin = "other"
        else:
            origin = "unknown"
        return {
            "job_id": str(job["id"]),
            "task": str(job.get("task") or ""),
            "status": str(job.get("status") or ""),
            # 业务游标：job 的 attempt 是**唯一**的重试计数，页面上不要再造第二个。
            "attempt": int(job.get("attempt") or 1),
            "agent_turn_id": turn_id,
            "agent_attempt_id": attempt_id,
            #: `agent` = 由某一跑要的；`other` = 这个任务本来就不是 agent 发起的；
            #: `unknown` = 本该有出处却没有（真正的缺口，要比 `other` 更显眼）。
            "origin": origin,
            "provenance_missing": origin == "unknown",
            "chapter_id": job.get("chapter_id"),
            "story_commit_id": job.get("story_commit_id"),
            "last_event_seq": int(events[-1]["seq"]) if events else 0,
            "error_code": str((job.get("error") or {}).get("code") or "") if isinstance(job.get("error"), Mapping) else "",
            "updated_at": str(job.get("updated_at") or ""),
        }

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_jobs WHERE id = ? AND project_id = ?",
                (job_id, self.store.project_id),
            ).fetchone()
        return self._row(row) if row else None

    def list(self, *, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if not isinstance(limit, int) or not 1 <= limit <= 200:
            raise JobError("limit must be between 1 and 200")
        clauses = ["project_id = ?"]
        params: list[Any] = [self.store.project_id]
        if status:
            if status not in JOB_STATUSES:
                raise JobError(f"unsupported job status: {status}")
            clauses.append("status = ?")
            params.append(status)
        params.append(limit)
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM story_jobs WHERE {' AND '.join(clauses)} ORDER BY created_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._row(row) for row in rows]

    def events(self, job_id: str, *, after: int = 0) -> list[dict[str, Any]]:
        if self.get(job_id) is None:
            raise JobError("job_not_found")
        with self.store._connect() as connection:
            rows = connection.execute(
                """
                SELECT seq, event_type, payload_json, created_at
                FROM story_job_events
                WHERE job_id = ? AND project_id = ? AND seq > ?
                ORDER BY seq
                """,
                (job_id, self.store.project_id, after),
            ).fetchall()
        return [
            {
                "seq": int(row["seq"]),
                "event_type": row["event_type"],
                "payload": _parse(row["payload_json"], {}),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def _recover_expired(self, connection: Any, now: str) -> list[str]:
        rows = connection.execute(
            """
            SELECT id, attempt FROM story_jobs
            WHERE project_id = ? AND status = 'running'
              AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
            """,
            (self.store.project_id, now),
        ).fetchall()
        recovered: list[str] = []
        for row in rows:
            error = {"code": "outcome_unknown", "reason": "lease_expired", "attempt": row["attempt"]}
            connection.execute(
                """
                UPDATE story_jobs
                SET status = 'outcome_unknown', worker_id = NULL, lease_token = NULL,
                    lease_expires_at = NULL, error_json = ?, updated_at = ?
                WHERE id = ? AND project_id = ? AND status = 'running'
                """,
                (_json(error), now, row["id"], self.store.project_id),
            )
            self._append_event(connection, row["id"], "outcome_unknown", error)
            recovered.append(row["id"])
        return recovered

    def recover_expired(self, *, now: str | None = None) -> list[str]:
        with self.store._connect() as connection:
            return self._recover_expired(connection, now or _now())

    def claim(
        self,
        *,
        worker_id: str,
        lease_seconds: int = 60,
        job_id: str | None = None,
        parent_attempt_id: str | None = None,
        parent_lease_token: str | None = None,
    ) -> tuple[dict[str, Any], str] | None:
        """Claim one durable job under the shared global/project running caps.

        ``BEGIN IMMEDIATE`` serializes capacity checks and state changes across
        the Agent and Story Job owners. A named request for a row already running
        reports ``already_claimed``; anonymous demand returns ``None`` while any
        owner holds the global slot.
        """

        worker_id = str(worker_id or "").strip()
        if not worker_id:
            raise JobError("worker_id is required")
        lease_seconds = max(1, int(lease_seconds))
        now = datetime.now(timezone.utc)
        now_text = now.isoformat(timespec="microseconds")
        expires = (now + timedelta(seconds=lease_seconds)).isoformat(timespec="microseconds")
        with execution_admission_lock(self.store.state_dir), self.store._agent_connect() as agent_connection, self.store._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._recover_expired(connection, now_text)
            if not has_execution_slot(
                connection,
                project_id=self.store.project_id,
                parent_attempt_id=parent_attempt_id,
                parent_lease_token=parent_lease_token,
                agent_connection=agent_connection,
                story_connection=connection,
            ):
                if job_id:
                    requested = connection.execute(
                        "SELECT status FROM story_jobs WHERE id = ? AND project_id = ?",
                        (job_id, self.store.project_id),
                    ).fetchone()
                    if requested is not None and requested["status"] == "running":
                        raise JobError("already_claimed")
                return None
            tried: list[str] = []
            while True:
                row = self._claim_candidate(connection, job_id=job_id, tried=tried)
                if row is None:
                    return None
                token = uuid.uuid4().hex
                if not self._write_claim(connection, row, worker_id=worker_id, token=token, expires=expires, now_text=now_text):
                    if job_id:
                        # 同一条 guarded-UPDATE 的道理：看过"还在排队"与落笔之间被人抢走了，
                        # 这次领取必须拒，而不是发一把注定失效的租约再让 worker 去跑一整段模型请求。
                        raise JobError("already_claimed")
                    tried.append(str(row["id"]))
                    if len(tried) >= _CLAIM_SCAN_LIMIT:
                        # 输到上限就收手：这一趟不做无界循环，worker 的泵循环下一轮再来
                        return None
                    continue
                self._append_event(connection, row["id"], "running", {"worker_id": worker_id, "attempt": row["attempt"]})
                fresh = connection.execute("SELECT * FROM story_jobs WHERE id = ?", (row["id"],)).fetchone()
                return self._row(fresh), token

    def _claim_candidate(
        self, connection: Any, *, job_id: str | None, tried: list[str]
    ) -> Any | None:
        """这一趟要试着领的那条 job；`tried` 是这一趟已经输给他人的那些，不再回头看。"""

        if job_id:
            return connection.execute(
                """
                SELECT * FROM story_jobs
                WHERE project_id = ? AND id = ? AND status = 'queued'
                """,
                (self.store.project_id, job_id),
            ).fetchone()
        placeholders = ",".join("?" for _ in tried)
        exclusion = f" AND id NOT IN ({placeholders})" if tried else ""
        return connection.execute(
            "SELECT * FROM story_jobs"
            f" WHERE project_id = ? AND status = 'queued'{exclusion}"
            " ORDER BY created_at, id LIMIT 1",
            (self.store.project_id, *tried),
        ).fetchone()

    def _write_claim(
        self, connection: Any, row: Any, *, worker_id: str, token: str, expires: str, now_text: str
    ) -> bool:
        """落笔领那条 job：`rowcount` 为 0 就是被人抢先，这一次什么都没改。"""

        claimed = connection.execute(
            """
            UPDATE story_jobs
            SET status = 'running', worker_id = ?, lease_token = ?,
                lease_expires_at = ?, updated_at = ?
            WHERE id = ? AND project_id = ? AND status = 'queued'
            """,
            (worker_id, token, expires, now_text, row["id"], self.store.project_id),
        )
        return int(claimed.rowcount or 0) == 1

    def heartbeat(self, job_id: str, lease_token: str, *, lease_seconds: int = 60) -> bool:
        now = _now()
        expires = (datetime.now(timezone.utc) + timedelta(seconds=max(1, int(lease_seconds)))).isoformat(timespec="microseconds")
        with self.store._connect() as connection:
            result = connection.execute(
                """
                UPDATE story_jobs SET lease_expires_at = ?, updated_at = ?
                WHERE id = ? AND project_id = ? AND status = 'running' AND lease_token = ?
                  AND lease_expires_at > ?
                """,
                (expires, now, job_id, self.store.project_id, lease_token, now),
            )
        return result.rowcount == 1

    def finish(
        self,
        job_id: str,
        lease_token: str,
        *,
        result: Mapping[str, Any] | None = None,
        error: Mapping[str, Any] | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        final_status = status or ("failed" if error else "succeeded")
        if final_status not in {"succeeded", "failed", "outcome_unknown"}:
            raise JobError("invalid final status")
        now = _now()
        with self.store._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM story_jobs
                WHERE id = ? AND project_id = ? AND status = 'running' AND lease_token = ?
                  AND lease_expires_at > ?
                """,
                (job_id, self.store.project_id, lease_token, now),
            ).fetchone()
            if row is None:
                raise JobError("lease_invalid")
            # 落笔要重复它自己刚检查过的那两个条件：中间任何一次状态变更（作者取消、
            # 租约到期被回收、另一个 worker 接手）都必须让这次结算作废，
            # 否则迟到的结果会把已经成立的那一次变更盖掉（实测留下
            # `queued → running → canceled → succeeded` 这种自相矛盾的账）。
            settled_at = _now()
            settled = connection.execute(
                """
                UPDATE story_jobs
                SET status = ?, result_json = ?, error_json = ?, lease_token = NULL,
                    lease_expires_at = NULL, worker_id = NULL, updated_at = ?
                WHERE id = ? AND project_id = ? AND status = 'running' AND lease_token = ?
                  AND lease_expires_at > ?
                """,
                (
                    final_status,
                    _json(dict(result)) if result is not None else None,
                    _json(dict(error)) if error is not None else None,
                    settled_at,
                    job_id,
                    self.store.project_id,
                    lease_token,
                    settled_at,
                ),
            )
            if int(settled.rowcount or 0) == 0:
                raise JobError("lease_invalid")
            self._append_event(connection, job_id, final_status, {"result": result, "error": error})
            fresh = connection.execute("SELECT * FROM story_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row(fresh)

    def cancel(self, job_id: str) -> dict[str, Any]:
        now = _now()
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_jobs WHERE id = ? AND project_id = ?",
                (job_id, self.store.project_id),
            ).fetchone()
            if row is None:
                raise JobError("job_not_found")
            if row["status"] in {"queued", "running"}:
                canceled = connection.execute(
                    """
                    UPDATE story_jobs
                    SET status = 'canceled', lease_token = NULL, lease_expires_at = NULL,
                        worker_id = NULL, updated_at = ?
                    WHERE id = ? AND project_id = ? AND status IN ('queued', 'running')
                    """,
                    (now, job_id, self.store.project_id),
                )
                # 取消也是读-改-写：期间那条 job 可能刚被结算掉，这时不许把
                # `succeeded` 改写成 `canceled`（账要往前长，不能回头改终态）。
                if int(canceled.rowcount or 0) == 0:
                    fresh = connection.execute("SELECT * FROM story_jobs WHERE id = ?", (job_id,)).fetchone()
                    return self._row(fresh)
                self._append_event(connection, job_id, "canceled", {})
            fresh = connection.execute("SELECT * FROM story_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row(fresh)

    def retry(self, job_id: str, *, idempotency_key: str) -> dict[str, Any]:
        idempotency_key = str(idempotency_key or "").strip()
        if not idempotency_key:
            raise JobError("idempotency_key is required")
        with self.store.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT * FROM story_jobs WHERE id = ? AND project_id = ?",
                (job_id, self.store.project_id),
            ).fetchone()
            if row is None:
                raise JobError("job_not_found")
            if row["status"] == "outcome_unknown":
                raise JobError("outcome_unknown_requires_manual_review")
            if row["status"] not in {"failed", "canceled"}:
                raise JobError("job_not_retryable")

            retry_input = _parse(row["input_json"], {})
            retry_task = row["task"]
            retry_fingerprint = row["input_fingerprint"]
            retry_bindings = {
                "chapter_id": row["chapter_id"],
                "chapter_revision_id": row["chapter_revision_id"],
                "story_commit_id": row["story_commit_id"],
            }

            # A repeated HTTP request with the same key returns its original job,
            # even while that retry is still queued or running.
            if not isinstance(retry_input, Mapping):
                raise JobError("input must be an object")
            normalized_input = dict(retry_input)
            normalized_fingerprint = str(retry_fingerprint or "")
            if not normalized_fingerprint:
                normalized_fingerprint = hashlib.sha256(_json(normalized_input).encode("utf-8")).hexdigest()
            payload_hash = hashlib.sha256(
                _json(
                    {
                        "task": str(retry_task or "").strip(),
                        "input": normalized_input,
                        "input_fingerprint": normalized_fingerprint,
                        **retry_bindings,
                    }
                ).encode("utf-8")
            ).hexdigest()
            previous = connection.execute(
                "SELECT payload_sha256, job_id FROM story_job_idempotency WHERE project_id = ? AND idempotency_key = ?",
                (self.store.project_id, idempotency_key),
            ).fetchone()
            if previous:
                if previous["payload_sha256"] != payload_hash:
                    raise JobError("idempotency_conflict")
                previous_row = connection.execute(
                    "SELECT * FROM story_jobs WHERE id = ? AND project_id = ?",
                    (previous["job_id"], self.store.project_id),
                ).fetchone()
                if previous_row is not None:
                    return self._row(previous_row)

            # `story_job_events` already participates in Story Commit and ZIP
            # workflow snapshots, so it can carry retry lineage without another
            # table/column migration. Walk the whole chain: retrying an old parent
            # must not create a sibling with the same attempt number as a newer
            # descendant.
            pending = [str(job_id)]
            visited = {str(job_id)}
            latest_attempt = int(row["attempt"])
            active_descendant = False
            unknown_descendant = False
            while pending:
                parent_id = pending.pop()
                retry_events = connection.execute(
                    """
                    SELECT payload_json FROM story_job_events
                    WHERE project_id = ? AND job_id = ? AND event_type = 'retry_created'
                    ORDER BY seq
                    """,
                    (self.store.project_id, parent_id),
                ).fetchall()
                for retry_event in retry_events:
                    payload = _parse(retry_event["payload_json"], {})
                    child_id = str(payload.get("retry_job_id") or "") if isinstance(payload, Mapping) else ""
                    if not child_id or child_id in visited:
                        continue
                    visited.add(child_id)
                    child = connection.execute(
                        "SELECT id, status, attempt FROM story_jobs WHERE id = ? AND project_id = ?",
                        (child_id, self.store.project_id),
                    ).fetchone()
                    if child is None:
                        continue
                    latest_attempt = max(latest_attempt, int(child["attempt"]))
                    active_descendant = active_descendant or child["status"] in {"queued", "running"}
                    unknown_descendant = unknown_descendant or child["status"] == "outcome_unknown"
                    pending.append(child_id)

            if unknown_descendant:
                raise JobError("outcome_unknown_requires_manual_review")
            if active_descendant:
                raise JobError("retry_already_in_progress")

            retry_job = self._enqueue_connection(
                connection,
                task=retry_task,
                input=retry_input,
                idempotency_key=idempotency_key,
                input_fingerprint=retry_fingerprint,
                chapter_id=retry_bindings["chapter_id"],
                chapter_revision_id=retry_bindings["chapter_revision_id"],
                story_commit_id=retry_bindings["story_commit_id"],
                attempt=latest_attempt + 1,
            )
            self._append_event(
                connection,
                str(job_id),
                "retry_created",
                {
                    "retry_job_id": retry_job["id"],
                    "attempt": retry_job["attempt"],
                },
            )
            return retry_job
