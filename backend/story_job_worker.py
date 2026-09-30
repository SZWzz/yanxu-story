"""One-shot Story job execution boundary for the current app runtime."""

from __future__ import annotations

import json
from typing import Any

from .ai import (
    ModelRequest,
    InvalidModelOutput,
    ProviderError,
    StoryTaskContract,
    provider_for,
    validate_story_output,
)
from .story_jobs import DurableJobService, JobError


class StoryJobWorker:
    """Claim and execute at most one durable job.

    The worker deliberately has no side effect other than the job record. A
    caller must take the staged result through the review/author-commit path
    before it can change a chapter or the canon.
    """

    def __init__(self, store: Any, *, worker_id: str = "storyide-worker", lease_seconds: int = 120) -> None:
        self.store = store
        self.jobs = DurableJobService(store)
        self.worker_id = str(worker_id or "storyide-worker").strip()
        self.lease_seconds = max(1, int(lease_seconds))
        if not self.worker_id:
            raise JobError("worker_id is required")

    @staticmethod
    def _task_name(task: str) -> str:
        normalized = str(task or "").strip()
        return normalized[6:] if normalized.startswith("story.") else normalized

    def _request(self, job: dict[str, Any]) -> tuple[ModelRequest, str, str]:
        input_data = job.get("input") or {}
        if not isinstance(input_data, dict):
            raise JobError("job input must be an object")
        task = self._task_name(job.get("task", ""))
        output_mode = str(input_data.get("output_mode") or ("text" if task == "draft" else "json"))
        prompt = str(input_data.get("prompt") or json.dumps(input_data, ensure_ascii=False, sort_keys=True))
        request = ModelRequest(
            task=task,
            prompt=prompt,
            output_mode=output_mode,
            model=str(input_data.get("model") or ""),
            project_id=self.store.project_id,
            input_fingerprint=str(job.get("input_fingerprint") or ""),
            chapter_id=job.get("chapter_id"),
            chapter_revision_id=job.get("chapter_revision_id"),
            story_commit_id=job.get("story_commit_id"),
            max_tokens=input_data.get("max_tokens"),
            metadata=input_data.get("metadata") or {},
        )
        return request, task, output_mode

    def run_once(
        self,
        job_id: str | None = None,
        *,
        parent_attempt_id: str | None = None,
        parent_lease_token: str | None = None,
    ) -> dict[str, Any] | None:
        claimed = self.jobs.claim(
            worker_id=self.worker_id,
            lease_seconds=self.lease_seconds,
            job_id=job_id,
            parent_attempt_id=parent_attempt_id,
            parent_lease_token=parent_lease_token,
        )
        if claimed is None:
            return None
        job, lease_token = claimed
        try:
            request, task, output_mode = self._request(job)
            model_result = provider_for(self.store).generate(request)
            output = model_result.output
            if task in {"setting", "direction", "outline", "review"}:
                output = validate_story_output(
                    StoryTaskContract(
                        task=task,
                        project_id=self.store.project_id,
                        input_fingerprint=request.input_fingerprint,
                        prompt=request.prompt,
                        chapter_id=request.chapter_id,
                        chapter_revision_id=request.chapter_revision_id,
                        story_commit_id=request.story_commit_id,
                    ),
                    output,
                )
                if task == "setting" and (
                    not isinstance(output.get("candidates"), list)
                    or not output["candidates"]
                ):
                    raise InvalidModelOutput("setting output candidates must be a non-empty array")
            elif task == "draft" and output_mode == "text":
                output = model_result.text
            finished = self.jobs.finish(
                job["id"],
                lease_token,
                result={
                    "task": task,
                    "provider": model_result.provider,
                    "model": model_result.model,
                    "output": output,
                    "text": model_result.text,
                    "input_fingerprint": request.input_fingerprint,
                    "usage": model_result.usage,
                },
            )
        except ProviderError as exc:
            finished = self.jobs.finish(
                job["id"],
                lease_token,
                error={"code": exc.code, "message": str(exc)},
            )
        except (JobError, ValueError, TypeError) as exc:
            finished = self.jobs.finish(
                job["id"],
                lease_token,
                error={"code": "invalid_job", "message": str(exc)},
            )
        except Exception:
            # An adapter crash is not evidence that the provider request did
            # not happen. Close the lease with an explicit unknown outcome so
            # the durable queue cannot present a permanently running job or
            # silently retry an operation whose external side effect is
            # uncertain.
            finished = self.jobs.finish(
                job["id"],
                lease_token,
                status="outcome_unknown",
                error={
                    "code": "outcome_unknown",
                    "message": "worker failed unexpectedly; manual reconciliation is required",
                },
            )
        return finished
