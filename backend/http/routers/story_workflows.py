"""Story review, backup and durable-job HTTP routes."""

from __future__ import annotations

from typing import Any, Mapping

from fastapi import APIRouter, HTTPException, Request

from ...ai import ProviderError
from ...bootstrap.runtime import current_runtime
from ...http.errors import workflow_http_error
from ...http.story_json_budget import (
    check_story_json_response,
    check_story_json_write_response,
    require_story_json_write_budget,
)
from ...project_context import context_for_runtime, existing_context_for_runtime, notes_dir_for_runtime
from ...project_backup_service import (
    BackupError,
    create_project_backup,
    list_project_backups,
    restore_project_backup,
)
from ...story_job_worker import StoryJobWorker
from ...story_jobs import DurableJobService, JobError
from ...story_review import ReviewError, ReviewService
from ...story_material_workflows import StoryMaterialWorkflowError, StoryMaterialWorkflowService
from ...story_state import StoryStateError
from ...story_continuity_service import ChapterSettlementService, SettlementError

api_router = APIRouter()


def get_project_context(project_id: str | None = None):
    """Resolve a project context through the active app runtime."""

    return existing_context_for_runtime(current_runtime(), project_id)


def get_project_notes_dir(project_id: str | None = None, *, create: bool = False) -> str:
    """Resolve notes only for a known project in the active runtime."""

    return notes_dir_for_runtime(current_runtime(), project_id, create=create)


def get_story_review(project_id: str | None = None) -> ReviewService:
    context = get_project_context(project_id)
    return ReviewService(
        context.story_store,
        notes_root=get_project_notes_dir(project_id, create=True),
    )


def get_story_jobs(project_id: str | None = None) -> DurableJobService:
    return DurableJobService(get_project_context(project_id).story_store)


def get_story_material_workflows(project_id: str | None = None) -> StoryMaterialWorkflowService:
    return StoryMaterialWorkflowService(
        get_project_context(project_id).story_store,
        notes_root=get_project_notes_dir(project_id, create=False),
    )


@api_router.get("/story/material-maintenance-workflows", tags=["Story"])
async def list_story_material_workflows(limit: int = 20, project_id: str | None = None):
    try:
        return check_story_json_response({"workflows": get_story_material_workflows(project_id).list(limit=limit)})
    except (StoryMaterialWorkflowError, StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/material-maintenance-workflows", tags=["Story"])
async def create_story_material_workflow(data: dict, request: Request, project_id: str | None = None):
    try:
        await require_story_json_write_budget(request)
        workflow = get_story_material_workflows(project_id).create(
            str(data.get("kind") or ""),
            chapter_id=str(data.get("chapter_id") or ""),
            position_id=str(data.get("effective_position_id") or ""),
        )
        return check_story_json_write_response(workflow)
    except (StoryMaterialWorkflowError, StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/material-maintenance-workflows/{run_id}", tags=["Story"])
async def get_story_material_workflow(run_id: str, project_id: str | None = None):
    try:
        workflow = get_story_material_workflows(project_id).get(run_id)
        if workflow is None:
            raise HTTPException(status_code=404, detail="workflow_not_found")
        return check_story_json_response(workflow)
    except HTTPException:
        raise
    except (StoryMaterialWorkflowError, StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/material-maintenance-workflows/{run_id}/batches/{batch_id}", tags=["Story"])
async def get_story_material_workflow_batch(run_id: str, batch_id: str, project_id: str | None = None):
    try:
        batch = get_story_material_workflows(project_id).get_batch(run_id, batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="workflow_batch_not_found")
        return check_story_json_response(batch)
    except HTTPException:
        raise
    except (StoryMaterialWorkflowError, StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.patch("/story/material-maintenance-workflows/{run_id}/batches/{batch_id}", tags=["Story"])
async def update_story_material_workflow_batch(
    run_id: str, batch_id: str, data: dict, request: Request, project_id: str | None = None,
):
    try:
        await require_story_json_write_budget(request)
        workflow = get_story_material_workflows(project_id).update_batch(
            run_id,
            batch_id,
            expected_revision=data.get("expected_revision"),
            status=str(data.get("status") or ""),
            note=str(data.get("note") or ""),
            author_confirmed_no_changes=data.get("author_confirmed_no_changes", False),
        )
        return check_story_json_write_response(workflow)
    except (StoryMaterialWorkflowError, StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/audits", tags=["Story"])
async def create_story_audit(data: dict, request: Request, project_id: str | None = None):
    try:
        await require_story_json_write_budget(request)
        review = get_story_review(project_id)
        run_rules = bool(data.get("run_rules", True))
        audit = review.create_audit(
            chapter_id=data.get("chapter_id", ""),
            chapter_revision_id=data.get("chapter_revision_id", ""),
            run_rules=run_rules,
            report=data.get("report"),
        )
        finding_count = len(audit.get("findings", []))
        if run_rules:
            try:
                from ...plugin_host import dispatch_chapter_audit_for_review
                from ...plugin_chapter_audit import append_plugin_findings_to_audit

                plugin_findings = dispatch_chapter_audit_for_review(
                    project_id, str(audit["chapter_id"])
                )
                if plugin_findings:
                    persisted = append_plugin_findings_to_audit(
                        review, audit["id"], plugin_findings
                    )
                    finding_count += len(persisted)
            except Exception:  # noqa: BLE001 - plugin audit must never block the core audit/save path
                import logging

                logging.getLogger("uvicorn.error").exception("plugin chapter audit failed; core audit kept")
        # The full immutable report remains available through GET. Creation only
        # returns the bounded receipt needed to open that report later.
        return {
            "id": audit["id"],
            "chapter_id": audit["chapter_id"],
            "chapter_revision_id": audit["chapter_revision_id"],
            "status": audit["status"],
            "created_at": audit["created_at"],
            "updated_at": audit["updated_at"],
            "finding_count": finding_count,
        }
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/audits", tags=["Story"])
async def list_story_audits(
    chapter_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
    project_id: str | None = None,
):
    try:
        review = get_story_review(project_id)
        loaded = review.list_audits(chapter_id=chapter_id, limit=limit, offset=offset)
        payload = {
            "audits": loaded,
            "has_more": len(loaded) == limit and bool(
                review.list_audits(chapter_id=chapter_id, limit=1, offset=offset + len(loaded))
            ),
            "page": {"limit": limit, "offset": offset},
        }
        return check_story_json_response(payload)
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/audits/{audit_id}", tags=["Story"])
async def get_story_audit(audit_id: str, project_id: str | None = None):
    try:
        audit = get_story_review(project_id).get_audit(audit_id)
        if audit is None:
            raise HTTPException(status_code=404, detail="audit not found")
        audit["findings"] = get_story_review(project_id).list_findings(audit_id=audit_id)
        return check_story_json_response(audit)
    except HTTPException:
        raise
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/audits/{audit_id}/findings", tags=["Story"])
async def add_story_finding(audit_id: str, data: dict, request: Request, project_id: str | None = None):
    try:
        await require_story_json_write_budget(request)
        finding = get_story_review(project_id).add_finding(
            audit_id=audit_id,
            rule_id=data.get("rule_id", ""),
            rule_version=data.get("rule_version", "deterministic-v1"),
            severity=data.get("severity", "error"),
            message=data.get("message", ""),
            source=data.get("source", {}),
        )
        return check_story_json_response(finding)
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/findings/{finding_id}/waive", tags=["Story"])
async def waive_story_finding(finding_id: str, data: dict, request: Request, project_id: str | None = None):
    try:
        await require_story_json_write_budget(request)
        waiver = get_story_review(project_id).waive_finding(
            finding_id,
            reason=data.get("reason", ""),
            scope=data.get("scope", "chapter"),
        )
        return check_story_json_response(waiver)
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


def _build_observation_digest(project_id: str | None = None) -> dict[str, Any]:
    """Read-only aggregated observation checklist for one project (WP-10).

    Counts only recent observations relevant to un-settled chapters and maps
    them into pending categories. Never mutates canon, prose or proposals.
    """
    from ...document_store import trashed_document_paths

    context = get_project_context(project_id)
    store = context.story_store
    notes_dir = get_project_notes_dir(project_id, create=False)
    review = ReviewService(store, notes_root=notes_dir)
    settlement_service = ChapterSettlementService(store, notes_root=notes_dir)

    trashed = trashed_document_paths(store)
    chapters = store.chapter_sequence()
    pending_settlement_chapters: list[str] = []
    for chapter in chapters:
        chapter_id = str(chapter.get("id") or "")
        if not chapter_id:
            continue
        if chapter.get("note_path") in trashed:
            continue
        body = settlement_service._read_body(chapter)
        if body is not None and not body.strip():
            continue
        effective = settlement_service.get_effective_settlement(chapter_id)
        if effective is None or effective.get("freshness", {}).get("state") != "fresh":
            pending_settlement_chapters.append(chapter_id)

    # Unwaived observations from the latest audit per chapter (seam/style/blind_reader).
    unwaived_counts = {"seam": 0, "style": 0, "blind_reader": 0}
    with store._connect() as connection:
        waived_rows = connection.execute(
            """
            SELECT DISTINCT w.finding_id
            FROM story_waivers w
            JOIN story_findings f ON f.id = w.finding_id AND f.project_id = w.project_id
            JOIN story_audits a ON a.id = w.audit_id AND a.project_id = w.project_id
            WHERE w.project_id = ? AND w.input_fingerprint = a.input_fingerprint
            """,
            (store.project_id,),
        ).fetchall()
    waived_ids = {str(row["finding_id"]) for row in waived_rows}

    observations = []
    for audit in review.latest_observation_audits():
        chapter_id = str(audit.get("chapter_id") or "")
        if not chapter_id and not audit.get("report"):
            continue
        manual = (audit.get("report") or {}).get("manual_report") or {}
        kind = str(manual.get("kind") or "") if isinstance(manual, dict) else ""
        freshness = audit.get("freshness") or {}
        if freshness.get("state") != "fresh":
            continue
        for finding in review.list_findings(audit_id=str(audit.get("id") or ""), status="active"):
            if str(finding.get("id") or "") in waived_ids:
                continue
            source = finding.get("source") if isinstance(finding.get("source"), Mapping) else {}
            source_kind = str(source.get("kind") or "")
            rule_id = str(finding.get("rule_id") or "")
            if kind == "blind_reader" or source_kind == "blind_reader" or rule_id.startswith("reader."):
                category = "blind_reader"
            elif kind == "seam_review" or source_kind == "seam_review" or rule_id.startswith("seam."):
                category = "seam"
            elif rule_id.startswith("style."):
                category = "style"
            else:
                continue
            unwaived_counts[category] += 1
            observations.append({
                "kind": category,
                "chapter_id": chapter_id or None,
                "audit_id": audit["id"],
                "finding_id": finding["id"],
                "message": str(finding.get("message") or "")[:240],
            })

    pending_proposals = [p for p in store.list_proposals(status="pending")]
    pending_canon = [
        p
        for p in pending_proposals
        if isinstance(p.get("payload"), Mapping) and (
            str(p.get("kind") or "") in {"story_changeset"} or p.get("payload", {}).get("intent_category") == "candidate"
        )
    ]
    targets = set(pending_settlement_chapters) | {row["chapter_id"] for row in observations}
    project = store.get_project(create_if_missing=False)
    cadence_mode = str(project.get("drafting_cadence_mode") or "single_polish")
    return {
        "project_id": store.project_id,
        "drafting_cadence_mode": cadence_mode,
        "pending_settlement_chapter_count": len(pending_settlement_chapters),
        "pending_settlement_chapter_ids": pending_settlement_chapters,
        "chapter_titles": {
            row["id"]: row["title"] for row in chapters
            if row["id"] in targets and row.get("note_path") not in trashed
        },
        "observations": observations,
        "pending_canon_proposal_ids": [proposal["id"] for proposal in pending_canon],
        "unwaived_observation_count": sum(unwaived_counts.values()),
        "unwaived_observation_counts": unwaived_counts,
        "pending_canon_proposal_count": len(pending_canon),
        "blocking_review_prompt": cadence_mode != "continuous_draft",
        "actions": ["run_settlements_batch"],
        "generated_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc
        ).isoformat(timespec="microseconds"),
    }


@api_router.get("/story/workflows/observation-digest", tags=["Story"])
async def get_story_observation_digest(project_id: str | None = None):
    """Aggregate pending settlement / unwaived observation / pending proposal counts."""
    import asyncio

    try:
        return check_story_json_response(await asyncio.to_thread(_build_observation_digest, project_id))
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/workflows/observation-digest/run-settlements", tags=["Story"])
async def run_story_observation_digest_settlements(
    data: dict | None = None,
    project_id: str | None = None,
    *,
    request: Request,
):
    """One-click batch settlement trigger for the observation digest checklist."""
    try:
        await require_story_json_write_budget(request)
        payload = data if isinstance(data, dict) else {}
        raw_ids = payload.get("chapter_ids")
        chapter_ids = (
            [str(cid).strip() for cid in raw_ids if str(cid).strip()]
            if isinstance(raw_ids, list) and raw_ids
            else None
        )
        context = get_project_context(project_id)
        notes_dir = get_project_notes_dir(project_id, create=True)
        service = ChapterSettlementService(context.story_store, notes_root=notes_dir)
        return await __import__("asyncio").to_thread(
            service.run_settlements_batch,
            chapter_ids=chapter_ids,
            only_missing=bool(payload.get("only_missing", True)),
            limit=payload.get("limit", 6),
        )
    except SettlementError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message, "settlement": exc.record},
        ) from exc
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/review/commit", tags=["Story Control"])
async def create_reviewed_story_commit(
    data: dict,
    request: Request,
    project_id: str | None = None,
):
    await require_story_json_write_budget(request)
    try:
        result = get_story_review(project_id).commit(
            audit_id=data.get("audit_id", ""),
            message=data.get("message", ""),
            idempotency_key=data.get("idempotency_key", ""),
            selected_proposal_ids=data.get("selected_proposal_ids", []),
            author=data.get("author", "author"),
        )
        return check_story_json_write_response(result)
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/backups", tags=["Story Control"])
async def list_story_backups_route(project_id: str | None = None):
    try:
        return list_project_backups(current_runtime(), project_id)
    except (StoryStateError, BackupError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/backups", tags=["Story Control"])
async def create_story_backup_route(data: dict, project_id: str | None = None):
    try:
        return create_project_backup(current_runtime(), project_id, data.get("path"))
    except (StoryStateError, BackupError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/backups/restore", tags=["Story Control"])
async def restore_story_backup_route(data: dict, project_id: str | None = None):
    try:
        return restore_project_backup(
            current_runtime(),
            project_id,
            data.get("path"),
            data.get("target_name"),
        )
    except (StoryStateError, BackupError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs", tags=["Story"])
async def enqueue_story_job(data: dict, project_id: str | None = None):
    try:
        return get_story_jobs(project_id).enqueue(
            task=data.get("task", ""),
            input=data.get("input", {}),
            idempotency_key=data.get("idempotency_key", ""),
            input_fingerprint=data.get("input_fingerprint", ""),
            chapter_id=data.get("chapter_id"),
            chapter_revision_id=data.get("chapter_revision_id"),
            story_commit_id=data.get("story_commit_id"),
        )
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/jobs", tags=["Story"])
async def list_story_jobs(
    status: str | None = None,
    limit: int = 50,
    project_id: str | None = None,
):
    try:
        return {"jobs": get_story_jobs(project_id).list(status=status, limit=limit)}
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs/{job_id}/run", tags=["Story"])
async def run_story_job_once(job_id: str, data: dict, project_id: str | None = None):
    """Execute one queued job through the current app's worker boundary."""
    try:
        context = get_project_context(project_id)
        jobs = DurableJobService(context.story_store)
        current = jobs.get(job_id)
        if current is None:
            raise HTTPException(status_code=404, detail="job not found")
        if current["status"] not in {"queued"}:
            return current
        result = StoryJobWorker(
            context.story_store,
            worker_id=data.get("worker_id", "storyide-api-worker"),
            lease_seconds=data.get("lease_seconds", 120),
            notes_root=get_project_notes_dir(project_id, create=False),
        ).run_once(job_id)
        return result or jobs.get(job_id)
    except HTTPException:
        raise
    except (StoryStateError, JobError, ProviderError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/jobs/{job_id}", tags=["Story"])
async def get_story_job(job_id: str, project_id: str | None = None):
    try:
        job = get_story_jobs(project_id).get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return job
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/jobs/{job_id}/events", tags=["Story"])
async def list_story_job_events(
    job_id: str,
    after: int = 0,
    project_id: str | None = None,
):
    try:
        return {"events": get_story_jobs(project_id).events(job_id, after=after)}
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs/{job_id}/claim", tags=["Story"])
async def claim_story_job(job_id: str, data: dict, project_id: str | None = None):
    try:
        claimed = get_story_jobs(project_id).claim(
            worker_id=data.get("worker_id", ""),
            lease_seconds=data.get("lease_seconds", 60),
            job_id=job_id,
        )
        if claimed is None:
            return {"job": None, "lease_token": None}
        job, lease_token = claimed
        return {"job": job, "lease_token": lease_token}
    except HTTPException:
        raise
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs/{job_id}/heartbeat", tags=["Story"])
async def heartbeat_story_job(job_id: str, data: dict, project_id: str | None = None):
    try:
        return {
            "ok": get_story_jobs(project_id).heartbeat(
                job_id,
                data.get("lease_token", ""),
                lease_seconds=data.get("lease_seconds", 60),
            )
        }
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs/{job_id}/finish", tags=["Story"])
async def finish_story_job(job_id: str, data: dict, project_id: str | None = None):
    try:
        return get_story_jobs(project_id).finish(
            job_id,
            data.get("lease_token", ""),
            result=data.get("result"),
            error=data.get("error"),
            status=data.get("status"),
        )
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs/{job_id}/cancel", tags=["Story"])
async def cancel_story_job(job_id: str, project_id: str | None = None):
    try:
        return get_story_jobs(project_id).cancel(job_id)
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs/{job_id}/retry", tags=["Story"])
async def retry_story_job(job_id: str, data: dict, project_id: str | None = None):
    try:
        return get_story_jobs(project_id).retry(
            job_id,
            idempotency_key=data.get("idempotency_key", ""),
        )
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc
