"""Explicit index refresh as a durable job (SV06).

This module does not own a queue, a thread or a model loop: it reuses
``DurableJobService`` and the existing ``/story/jobs`` surface.  What it adds is

* a bounded, text-free job input (identities, budgets — never author prose or vectors);
* one active refresh per project (a second request returns the existing job identity);
* staging through :class:`~backend.story_rag_index_service.RagIndexService` with a
  heartbeat before every bounded pass;
* a compensating finish across the separate story and knowledge databases: keep the
  previous generation until the durable job settles, then remove it; if settlement
  fails, restore the previous pointer with a revision-checked compensation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .story_canonical import canonical_hash, canonical_size
from .story_jobs import DurableJobService, JobError, job_payload_hash
from .story_rag_index_repository import RagIndexConflict, RagIndexRepository
from .story_rag_index_service import (
    EMBED_BATCH_SIZE,
    INLINE_MAX_CHARS,
    INLINE_MAX_CHUNKS,
    INLINE_MAX_FILES,
)
from .story_state import StoryStateStore

RAG_INDEX_REFRESH_TASK = "story.rag_index.refresh"
MAX_REFRESH_REQUEST_BYTES = 4096
REFRESH_MODES = ("changed", "full")
ACTIVE_JOB_STATUSES = ("queued", "running")


class RagIndexOutcomeUnknown(RuntimeError):
    """The embedding request may have been delivered but its outcome is unconfirmed.

    Kept separate from a plain failure on purpose: an unknown outcome must be
    reconciled, never retried automatically by the interface.
    """


def refresh_job_input(
    *, project_id: str, root_key: str, config: str, mode: str,
    build_job_id: str | None = None,
) -> dict[str, Any]:
    """The complete job input: identities and budgets only, never author content.

    The head revision is deliberately *not* part of the request identity: it advances
    with every publish, and a replay of the same author action (same request_id) must
    stay idempotent instead of turning into a conflict.  The revision is read and
    verified at staging/publish time instead.
    """

    payload = {
        "kind": "rag-index-refresh",
        "project_id": str(project_id),
        "root_key": str(root_key),
        "config_id": str(config),
        "mode": str(mode),
        "build_job_id": build_job_id,
        "budget": {
            "files": INLINE_MAX_FILES,
            "chunks": INLINE_MAX_CHUNKS,
            "chars": INLINE_MAX_CHARS,
            "embed_batch": EMBED_BATCH_SIZE,
        },
    }
    if canonical_size(payload) > MAX_REFRESH_REQUEST_BYTES:
        raise ValueError("index refresh input exceeds the 4 KiB budget")
    return payload


def classify_refresh_failure(error: Exception) -> dict[str, str]:
    """Map a staging failure onto an explicit, non-secret job error code."""

    if isinstance(error, RagIndexOutcomeUnknown):
        return {"code": "rag_index_outcome_unknown",
                "message": str(error) or "the embedding outcome could not be confirmed"}
    text = str(error).lower()
    if "invalid vector" in text or "dimensions" in text or "all zeros" in text or "non-finite" in text:
        return {"code": "rag_index_invalid_output",
                "message": "the embedding provider returned output the index cannot verify"}
    if "unavailable" in text or "timed out" in text or "timeout" in text:
        return {"code": "rag_index_provider_unavailable",
                "message": "the embedding provider was unavailable"}
    if isinstance(error, (RagIndexConflict, JobError)):
        return {"code": "rag_index_stale",
                "message": "the index head changed while the refresh was running"}
    return {"code": "rag_index_failed", "message": "the index refresh failed"}


def active_refresh_job(store: StoryStateStore) -> dict[str, Any] | None:
    """The one queued/running refresh for this project, if any."""

    jobs = DurableJobService(store)
    for job in jobs.list(limit=50):
        if str(job.get("task") or "") != RAG_INDEX_REFRESH_TASK:
            continue
        if str(job.get("status") or "") in ACTIVE_JOB_STATUSES:
            return job
    return None


def enqueue_index_refresh(
    store: StoryStateStore, *, root_key: str, config: str, mode: str,
    request_id: str, build_job_id: str | None = None,
) -> dict[str, Any]:
    """Idempotent enqueue; a project never runs two refreshes at once."""

    chosen = str(mode or "changed").strip()
    if chosen not in REFRESH_MODES:
        raise ValueError(f"unsupported refresh mode: {chosen!r}")
    key = str(request_id or "").strip()
    if not key:
        raise ValueError("request_id is required")

    payload = refresh_job_input(
        project_id=store.project_id, root_key=root_key, config=config,
        mode=chosen, build_job_id=build_job_id,
    )
    fingerprint = canonical_hash(payload)
    expected_hash = job_payload_hash(
        task=RAG_INDEX_REFRESH_TASK, input=payload, input_fingerprint=fingerprint,
    )
    # 同一个 request_id 换了输入要在**复用活动任务之前**就报冲突，否则项目里那个活动刷新会
    # 把一次真的幂等冲突吞掉。
    with store.transaction(immediate=True) as connection:
        previous = connection.execute(
            "SELECT payload_sha256 FROM story_job_idempotency "
            "WHERE project_id = ? AND idempotency_key = ?",
            (store.project_id, key),
        ).fetchone()
    if previous is not None and str(previous["payload_sha256"]) != expected_hash:
        raise JobError("idempotency_conflict")
    replayed = previous is not None

    existing = active_refresh_job(store)
    if existing is not None:
        return {
            "project_id": store.project_id,
            "job_id": str(existing["id"]),
            "status": str(existing["status"]),
            "reused": True,
        }
    if replayed:
        # 2026-11-28 审计 A1：同一个 `request_id` 重放时，原 job 可能**已经跑完**
        # （刷新现在是同步执行的），于是 `active_refresh_job` 找不到它。
        # 以前这里会新建一个 job —— 同一个作者动作变成两次刷新。
        # 幂等账本说「这个 key 见过」，就该把原 job 还回去。
        with store.transaction() as connection:
            row = connection.execute(
                "SELECT job_id FROM story_job_idempotency "
                "WHERE project_id = ? AND idempotency_key = ?",
                (store.project_id, key),
            ).fetchone()
        previous_job = (
            DurableJobService(store).get(str(row["job_id"])) if row is not None else None
        )
        if previous_job is not None:
            return {
                "project_id": store.project_id,
                "job_id": str(previous_job["id"]),
                "status": str(previous_job["status"]),
                "reused": True,
            }

    job = DurableJobService(store).enqueue(
        task=RAG_INDEX_REFRESH_TASK,
        input=payload,
        idempotency_key=key,
        input_fingerprint=fingerprint,
    )
    return {
        "project_id": store.project_id,
        "job_id": str(job["id"]),
        "status": str(job["status"]),
        "reused": replayed,
    }


def _project_exists(store: StoryStateStore) -> bool:
    try:
        with store._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM projects WHERE id = ?", (store.project_id,)
            ).fetchone()
    except Exception:
        return False
    return row is not None


def run_index_refresh(worker: Any, job: dict[str, Any], lease_token: str) -> dict[str, Any]:
    """Stage, verify and publish one explicit refresh; settle the job atomically."""

    from .story_rag import rag_index_service  # lazy: keeps this module free of a cycle

    store = worker.store
    jobs = worker.jobs
    payload = job.get("input") if isinstance(job.get("input"), dict) else {}
    mode = str(payload.get("mode") or "changed")
    root_key = str(payload.get("root_key") or "")
    config = str(payload.get("config_id") or "")
    notes_root = Path(worker.notes_root)

    def heartbeat() -> bool:
        return bool(jobs.heartbeat(job["id"], lease_token, lease_seconds=worker.lease_seconds))

    if not _project_exists(store):
        # 项目已经不在目录里：连 staging 都不做，更不能凭空重建索引头。
        return jobs.finish(job["id"], lease_token, error={
            "code": "rag_index_stale",
            "message": "the project no longer exists",
        })

    repo = RagIndexRepository(store)
    try:
        previous_head = repo.read_status(root_key, config)
        staged = rag_index_service(store).refresh_batch(
            notes_root, job_id=str(job["id"]), lease_token=lease_token, heartbeat=heartbeat,
        )
    except (RagIndexOutcomeUnknown, ValueError, OSError, TypeError, RagIndexConflict, JobError) as exc:
        failure = classify_refresh_failure(exc)
        if failure["code"] == "rag_index_outcome_unknown":
            return jobs.finish(
                job["id"], lease_token, status="outcome_unknown", error=failure,
            )
        return jobs.finish(job["id"], lease_token, error=failure)

    if staged.get("status") != "staged":
        return jobs.finish(job["id"], lease_token, error={
            "code": "rag_index_stale",
            "message": f"the index refresh did not stage a publishable generation ({staged.get('status')})",
        })

    published_summary: dict[str, Any] | None = None
    finished: dict[str, Any] | None = None
    try:
        with store.transaction(immediate=True):
            status = repo.read_status(root_key, config)
            if (
                not _project_exists(store)
                or int(status["revision"]) != int(staged["expected_revision"])
                or not status["root_matches"]
                or not status["config_matches"]
            ):
                return jobs.finish(job["id"], lease_token, error={
                    "code": "rag_index_stale",
                    "message": "sources, project or configuration changed while the refresh was running",
                })
            if status["building_generation"] == staged["generation_id"]:
                published_summary = repo.publish_generation(
                    generation_id=str(staged["generation_id"]),
                    expected_revision=int(staged["expected_revision"]),
                    expected_config_id=config,
                    manifest_hash=str(staged["manifest_hash"]),
                    cleanup_superseded=False,
                )
                summary = published_summary
            elif status["active_generation"] == staged["generation_id"]:
                summary = {
                    "project_id": store.project_id,
                    "generation_id": staged["generation_id"],
                    "active_generation": staged["generation_id"],
                    "revision": int(status["revision"]),
                    "manifest_hash": staged["manifest_hash"],
                }
            else:
                return jobs.finish(job["id"], lease_token, error={
                    "code": "rag_index_stale",
                    "message": "the staged generation is no longer the one being built",
                })
            finished = jobs.finish(job["id"], lease_token, result={
                **summary,
                "mode": mode,
                "chunk_count": int(staged.get("chunk_count") or 0),
                "updated_chunks": int(staged.get("updated_chunks") or 0),
                "passes": int(staged.get("passes") or 0),
                "budget": {
                    "files": INLINE_MAX_FILES,
                    "chunks": INLINE_MAX_CHUNKS,
                    "chars": INLINE_MAX_CHARS,
                    "embed_batch": EMBED_BATCH_SIZE,
                },
            })
    except Exception:
        if published_summary is not None:
            repo.rollback_published_generation(
                generation_id=str(published_summary["generation_id"]),
                expected_published_revision=int(published_summary["revision"]),
                previous_head=previous_head,
            )
        raise

    if published_summary is not None:
        repo.cleanup_superseded_generations(active_generation=str(published_summary["generation_id"]))
    return finished or jobs.get(str(job["id"])) or {}
