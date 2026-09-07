"""One-shot worker loop; callers decide whether to keep it alive."""

from __future__ import annotations

import time
import uuid

from ..ai.narrative import NarrativeError, save_audit_report, save_draft_run, save_direction_options
from ..ai.narrative_tasks import (
    build_audit_request,
    build_direction_request,
    build_draft_request,
    build_outline_request,
    validate_audit_output,
    validate_direction_output,
    validate_draft_output,
    validate_outline_output,
)
from ..ai.provider import InvalidModelOutput, ModelRequest, ModelResult, ModelServiceError, Provider, ProviderUnavailable
from ..ai.settings import provider_for
from ..context.embeddings import EmbeddingServiceError, EmbeddingUnavailable
from ..context.rag import IndexRebuildCanceled, rebuild_embedding_index
from ..context.settings import provider_for as rag_provider_for
from ..canon.validation import mark_story_analysis_failed, persist_story_analysis_result
from ..storage.db import ProjectSession
from .service import JobError, claim_job, finish_job, get_job, heartbeat, record_event


NARRATIVE_TASKS = {
    "chapter.direction.generate",
    "chapter.outline.generate",
    "chapter.draft.generate",
    "chapter.continuity.audit",
}
RAG_TASKS = {"rag.index.rebuild"}
STORY_ANALYSIS_TASKS = {"story.settings.analyze"}


def _narrative_request(task: str, payload: dict) -> ModelRequest:
    if task == "chapter.direction.generate":
        return build_direction_request(payload["context"], payload["cards"], option_count=int(payload.get("option_count", 3)))
    if task == "chapter.outline.generate":
        return build_outline_request(payload["context"], payload["decision"])
    if task == "chapter.draft.generate":
        return build_draft_request(payload["context"], payload["outline"])
    if task == "chapter.continuity.audit":
        return build_audit_request(payload["context"], str(payload["draft"]))
    raise ValueError("unsupported narrative task")


def _request_for_job(task: str, payload: dict) -> ModelRequest:
    if task in STORY_ANALYSIS_TASKS:
        return ModelRequest(
            prompt=str(payload["prompt"]),
            output_mode="json",
            model=str(payload.get("model", "story-settings")),
            max_tokens=payload.get("max_tokens"),
            metadata={"analysis_id": str(payload.get("analysis_id", "")), "input_fingerprint": str(payload.get("input_fingerprint", ""))},
        )
    return _narrative_request(task, payload) if task in NARRATIVE_TASKS else ModelRequest(**payload)


def _input_fingerprint(task: str, payload: dict, request: ModelRequest) -> str:
    import hashlib

    from ..storage.db import json_dumps

    explicit = payload.get("input_fingerprint")
    if isinstance(explicit, str) and explicit.strip():
        return explicit
    return hashlib.sha256(json_dumps({"task": task, "request": request.__dict__, "generation_id": payload.get("generation_id")}).encode("utf-8")).hexdigest()


def _start_model_call(session: ProjectSession, job_id: str, request: ModelRequest, provider: Provider) -> str:
    call_id = f"model-call-{uuid.uuid4()}"
    model = getattr(provider, "model", None) or request.model
    with session.transaction() as connection:
        connection.execute(
            "INSERT INTO model_calls (id, project_id, job_id, provider, model, status, usage_json) VALUES (?, ?, ?, ?, ?, 'running', '{}')",
            (call_id, session.project_id, job_id, getattr(provider, "name", "unknown"), model),
        )
    return call_id


def _finish_model_call(session: ProjectSession, call_id: str, *, status: str, usage: dict | None, duration_ms: int) -> None:
    with session.transaction() as connection:
        from ..storage.db import json_dumps

        connection.execute(
            "UPDATE model_calls SET status = ?, usage_json = ?, duration_ms = ? WHERE id = ? AND project_id = ?",
            (status, json_dumps(usage or {}), max(0, int(duration_ms)), call_id, session.project_id),
        )


def _persist_narrative_result(session: ProjectSession, task: str, payload: dict, request: ModelRequest, result: ModelResult, model_call_id: str) -> dict:
    if task in STORY_ANALYSIS_TASKS:
        return {"analysis": persist_story_analysis_result(session, str(payload.get("analysis_id", "")), result.output)}
    generation_id = str(payload.get("generation_id", ""))
    if not generation_id:
        raise ValueError("generation_id is required")
    fingerprint = _input_fingerprint(task, payload, request)
    if task == "chapter.direction.generate":
        output = validate_direction_output(result.output)
        return {"directions": save_direction_options(session, generation_id, output=output, model_call_id=model_call_id)}
    if task == "chapter.outline.generate":
        output = validate_outline_output(result.output)
        return {"draft": save_draft_run(session, generation_id, kind="outline", input_fingerprint=fingerprint, result=output, model_call_id=model_call_id)}
    if task == "chapter.draft.generate":
        draft = validate_draft_output(result)
        return {"draft": save_draft_run(session, generation_id, kind="draft", input_fingerprint=fingerprint, result=draft, model_call_id=model_call_id)}
    if task == "chapter.continuity.audit":
        report = validate_audit_output(result.output)
        return {"audit": save_audit_report(session, generation_id, input_fingerprint=fingerprint, report=report, model_call_id=model_call_id)}
    raise ValueError("unsupported narrative task")


def _finish_job_if_active(session: ProjectSession, job_id: str, lease_token: str, **kwargs) -> None:
    try:
        finish_job(session, job_id, lease_token=lease_token, **kwargs)
    except JobError as exc:
        current = get_job(session, job_id)
        if current is None or current.status != "canceled":
            raise exc


def _run_rag_index_job(session: ProjectSession, job, lease_token: str) -> bool:
    """Build a new index generation while keeping progress/cancel state durable."""

    def canceled() -> bool:
        current = get_job(session, job.id)
        return current is None or current.status == "canceled"

    def progress(completed: int, total: int) -> None:
        if canceled():
            raise IndexRebuildCanceled("index rebuild canceled")
        record_event(session, job.id, "progress", {"phase": "embedding", "completed": completed, "total": total})
        heartbeat(session, job.id, lease_token=lease_token)

    try:
        result = rebuild_embedding_index(
            session,
            provider=rag_provider_for(session.project_id, session=session),
            model_revision=str(job.input.get("model_revision", "")),
            chunker_version=str(job.input.get("chunker_version", "v1")),
            index_generation=job.input.get("index_generation"),
            progress=progress,
            is_canceled=canceled,
            batch_size=int(job.input.get("batch_size", 32)),
        )
    except IndexRebuildCanceled:
        return True
    except EmbeddingUnavailable as exc:
        _finish_job_if_active(session, job.id, lease_token, error={"code": "embedding_unavailable", "message": str(exc)}, status="failed")
        return True
    except EmbeddingServiceError as exc:
        _finish_job_if_active(session, job.id, lease_token, error={"code": "embedding_error", "message": str(exc)}, status="failed")
        return True
    except (KeyError, TypeError, ValueError) as exc:
        _finish_job_if_active(session, job.id, lease_token, error={"code": "invalid_task_input", "message": str(exc)}, status="failed")
        return True
    except Exception as exc:
        # Provider interruption/unknown outcome is intentionally manual, just
        # like an AI job. The previous active index remains intact.
        _finish_job_if_active(session, job.id, lease_token, error={"code": "outcome_unknown", "message": str(exc)}, status="outcome_unknown")
        return True
    _finish_job_if_active(session, job.id, lease_token, result={"task": job.task, "index": result})
    return True


def run_once(session: ProjectSession, *, worker_id: str, provider: Provider) -> bool:
    claimed = claim_job(session, worker_id=worker_id)
    if claimed is None:
        return False
    job, lease_token = claimed
    current = get_job(session, job.id)
    if current is None or current.status == "canceled":
        return True
    if job.task in RAG_TASKS:
        return _run_rag_index_job(session, job, lease_token)
    try:
        request = _request_for_job(job.task, job.input)
    except (KeyError, TypeError, ValueError) as exc:
        if job.task in STORY_ANALYSIS_TASKS:
            mark_story_analysis_failed(session, str(job.input.get("analysis_id", "")), code="invalid_task_input", message=str(exc))
        _finish_job_if_active(session, job.id, lease_token, error={"code": "invalid_task_input", "message": str(exc)}, status="failed")
        return True
    model_call_id = _start_model_call(session, job.id, request, provider)
    started = time.perf_counter()
    try:
        result = provider.generate(request)
        if not isinstance(result, ModelResult):
            raise InvalidModelOutput("provider result is invalid")
    except ProviderUnavailable as exc:
        _finish_model_call(session, model_call_id, status="failed", usage=None, duration_ms=int((time.perf_counter() - started) * 1000))
        if job.task in STORY_ANALYSIS_TASKS:
            mark_story_analysis_failed(session, str(job.input.get("analysis_id", "")), code="provider_unavailable", message=str(exc))
        _finish_job_if_active(session, job.id, lease_token, error={"code": "provider_unavailable", "message": str(exc)}, status="failed")
    except TimeoutError as exc:
        _finish_model_call(session, model_call_id, status="failed", usage=None, duration_ms=int((time.perf_counter() - started) * 1000))
        if job.task in STORY_ANALYSIS_TASKS:
            mark_story_analysis_failed(session, str(job.input.get("analysis_id", "")), code="provider_timeout", message=str(exc) or "provider timed out")
        _finish_job_if_active(session, job.id, lease_token, error={"code": "provider_timeout", "message": str(exc) or "provider timed out"}, status="failed")
    except (InvalidModelOutput, ModelServiceError) as exc:
        _finish_model_call(session, model_call_id, status="failed", usage=None, duration_ms=int((time.perf_counter() - started) * 1000))
        if job.task in STORY_ANALYSIS_TASKS:
            mark_story_analysis_failed(session, str(job.input.get("analysis_id", "")), code="invalid_model_output" if isinstance(exc, InvalidModelOutput) else "provider_error", message=str(exc))
        _finish_job_if_active(session, job.id, lease_token, error={"code": "invalid_model_output" if isinstance(exc, InvalidModelOutput) else "provider_error", "message": str(exc)}, status="failed")
    except Exception as exc:  # An interrupted/unknown provider call is never auto-retried.
        _finish_model_call(session, model_call_id, status="outcome_unknown", usage=None, duration_ms=int((time.perf_counter() - started) * 1000))
        if job.task in STORY_ANALYSIS_TASKS:
            mark_story_analysis_failed(session, str(job.input.get("analysis_id", "")), code="outcome_unknown", message=str(exc), status="outcome_unknown")
        _finish_job_if_active(session, job.id, lease_token, error={"code": "outcome_unknown", "message": str(exc)}, status="outcome_unknown")
    else:
        duration_ms = int((time.perf_counter() - started) * 1000)
        current = get_job(session, job.id)
        if current is not None and current.status == "canceled":
            _finish_model_call(session, model_call_id, status="canceled", usage=result.usage, duration_ms=duration_ms)
            if job.task in STORY_ANALYSIS_TASKS:
                mark_story_analysis_failed(session, str(job.input.get("analysis_id", "")), code="canceled", message="分析任务已取消", status="canceled")
            return True
        try:
            artifact = _persist_narrative_result(session, job.task, job.input, request, result, model_call_id) if job.task in NARRATIVE_TASKS | STORY_ANALYSIS_TASKS else None
        except NarrativeError as exc:
            _finish_model_call(session, model_call_id, status="failed", usage=result.usage, duration_ms=duration_ms)
            code = "generation_stale" if str(exc) == "generation_stale" else "narrative_task_invalid"
            _finish_job_if_active(session, job.id, lease_token, error={"code": code, "message": str(exc)}, status="failed")
        except (InvalidModelOutput, KeyError, TypeError, ValueError) as exc:
            _finish_model_call(session, model_call_id, status="failed", usage=result.usage, duration_ms=duration_ms)
            if job.task in STORY_ANALYSIS_TASKS:
                mark_story_analysis_failed(session, str(job.input.get("analysis_id", "")), code="invalid_model_output" if isinstance(exc, InvalidModelOutput) else "invalid_task_input", message=str(exc))
            _finish_job_if_active(session, job.id, lease_token, error={"code": "invalid_model_output" if isinstance(exc, InvalidModelOutput) else "invalid_task_input", "message": str(exc)}, status="failed")
        except Exception as exc:
            _finish_model_call(session, model_call_id, status="outcome_unknown", usage=result.usage, duration_ms=duration_ms)
            if job.task in STORY_ANALYSIS_TASKS:
                mark_story_analysis_failed(session, str(job.input.get("analysis_id", "")), code="outcome_unknown", message=str(exc), status="outcome_unknown")
            _finish_job_if_active(session, job.id, lease_token, error={"code": "outcome_unknown", "message": str(exc)}, status="outcome_unknown")
        else:
            _finish_model_call(session, model_call_id, status="succeeded", usage=result.usage, duration_ms=duration_ms)
            job_result = {"task": job.task, "text": result.text, "output": result.output, "provider": result.provider, "model": result.model, "usage": result.usage, "model_call_id": model_call_id}
            if artifact is not None:
                job_result["artifact"] = artifact
            _finish_job_if_active(session, job.id, lease_token, result=job_result)
    return True


def run_once_configured(session: ProjectSession, *, worker_id: str) -> bool:
    """Run one queued model job using the session's project settings."""

    return run_once(session, worker_id=worker_id, provider=provider_for(session.project_id, session=session))
