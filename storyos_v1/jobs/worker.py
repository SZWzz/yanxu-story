"""One-shot worker loop; callers decide whether to keep it alive."""

from __future__ import annotations

from ..ai.provider import ModelRequest, Provider, ProviderUnavailable
from ..ai.settings import provider_for
from ..storage.db import ProjectSession
from .service import claim_job, finish_job


def run_once(session: ProjectSession, *, worker_id: str, provider: Provider) -> bool:
    claimed = claim_job(session, worker_id=worker_id)
    if claimed is None:
        return False
    job, lease_token = claimed
    try:
        request = ModelRequest(**job.input)
        result = provider.generate(request)
    except ProviderUnavailable as exc:
        finish_job(session, job.id, lease_token=lease_token, error={"code": "provider_unavailable", "message": str(exc)}, status="failed")
    except Exception as exc:  # worker records a typed failure and never fakes success
        finish_job(session, job.id, lease_token=lease_token, error={"code": "job_failed", "message": str(exc)}, status="failed")
    else:
        finish_job(session, job.id, lease_token=lease_token, result={"text": result.text, "output": result.output, "provider": result.provider, "model": result.model, "usage": result.usage})
    return True


def run_once_configured(session: ProjectSession, *, worker_id: str) -> bool:
    """Run one queued model job using the process-local project settings."""

    return run_once(session, worker_id=worker_id, provider=provider_for(session.project_id))
