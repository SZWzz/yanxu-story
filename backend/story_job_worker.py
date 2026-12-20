"""One-shot Story job execution boundary for the current app runtime."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .ai import (
    ModelRequest,
    InvalidModelOutput,
    ProviderError,
    assert_story_model_settings_snapshot_current,
    StoryTaskContract,
    provider_for,
    story_task_output_protocol,
    validate_story_output,
)
from .story_jobs import DurableJobService, JobError
from .story_rag_index_jobs import RAG_INDEX_REFRESH_TASK, run_index_refresh
from .story_review import CHAPTER_GOAL_REPORT_BYTES, ReviewError, ReviewService


class StoryJobWorker:
    """Claim and execute at most one durable job.

    The worker deliberately has no side effect other than the job record. A
    caller must take the staged result through the review/author-commit path
    before it can change a chapter or the canon.

    One explicit exception is ``story.rag_index.refresh``: it is dispatched to its
    own handler before any ModelRequest is built, and it only updates the
    **rebuildable derived index** (staging plus active-pointer publication).
    Author prose and canon still move only through the author-commit path.
    """

    def __init__(
        self,
        store: Any,
        *,
        worker_id: str = "storyide-worker",
        lease_seconds: int = 120,
        notes_root: str | Path | None = None,
    ) -> None:
        self.store = store
        self.notes_root = Path(notes_root or store.vault_root)
        self.jobs = DurableJobService(store)
        self.worker_id = str(worker_id or "storyide-worker").strip()
        self.lease_seconds = max(1, int(lease_seconds))
        if not self.worker_id:
            raise JobError("worker_id is required")

    def _narrative_context_error(self, job: dict[str, Any]) -> dict[str, str] | None:
        input_data = job.get("input") or {}
        metadata = input_data.get("metadata") if isinstance(input_data, Mapping) else None
        if not isinstance(metadata, Mapping) or metadata.get("narrative_run") is not True:
            return None

        def stale(message: str) -> dict[str, str]:
            return {"code": "context_preview_stale", "message": message}

        prompt = input_data.get("prompt")
        try:
            payload = json.loads(str(prompt or ""))
        except (TypeError, ValueError):
            return stale("narrative context cannot be verified; rebuild the context before sending")
        if not isinstance(payload, Mapping):
            return stale("narrative context cannot be verified; rebuild the context before sending")

        # Replay data stays in the project-scoped narrative row. It is not copied
        # into the provider prompt, where private author source filters could leak.
        try:
            with self.store._connect() as connection:
                row = connection.execute(
                "SELECT context_manifest_json, input_json FROM narrative_runs WHERE project_id = ? AND job_id = ?",
                    (self.store.project_id, str(job.get("id") or "")),
                ).fetchone()
            manifest = json.loads(str(row["context_manifest_json"] or "{}")) if row else None
            run_input = json.loads(str(row["input_json"] or "{}")) if row else None
        except Exception:
            return stale("narrative context record could not be loaded; rebuild it before sending")
        if not isinstance(manifest, Mapping):
            return stale("narrative context record is missing; rebuild it before sending")
        prompt_manifest = payload.get("context_manifest")
        if not isinstance(prompt_manifest, Mapping):
            return stale("narrative provider context cannot be verified; rebuild it before sending")
        # 作者选定的来源（B10）：派发前再核一次。派发后变了只影响历史结果，
        # 但这一格是「还没发出去」——来源已经不成立就不能拿它当输入。
        workflow_source = run_input.get("workflow_source") if isinstance(run_input, Mapping) else None
        if isinstance(workflow_source, Mapping) and workflow_source:
            from .story_workflow_sources import WorkflowSourceError, assert_workflow_source_current

            try:
                assert_workflow_source_current(self.store, self.notes_root, workflow_source)
            except WorkflowSourceError as exc:
                return {"code": exc.code, "message": exc.message}
        for key in ("fingerprint", "model_input_fingerprint"):
            if str(prompt_manifest.get(key) or "") != str(manifest.get(key) or ""):
                return stale("narrative provider context differs from its stored source bundle")
        if str(payload.get("context_input") or "") != str(manifest.get("model_input") or ""):
            return stale("narrative provider input differs from its stored source bundle")
        options = manifest.get("context_options")
        if not isinstance(options, Mapping):
            return stale("narrative context has no replayable source selection; rebuild it before sending")

        try:
            from .context_builder import build_context

            current = build_context(str(self.notes_root), self.store, **dict(options))
        except Exception:
            return stale("narrative context could not be revalidated; rebuild it before sending")
        if (
            str(current.get("fingerprint") or "") != str(manifest.get("fingerprint") or "")
            or str(current.get("model_input_fingerprint") or "")
            != str(manifest.get("model_input_fingerprint") or "")
            or str(current.get("model_input") or "") != str(manifest.get("model_input") or "")
        ):
            return stale("narrative context changed after it was queued; rebuild it before sending")
        if any(
            isinstance(gap, Mapping) and str(gap.get("kind") or "").startswith("required_")
            for gap in current.get("coverage_gaps", [])
        ):
            return {
                "code": "context_required_budget",
                "message": "required context exceeds the current budget; adjust it before sending",
            }
        if self._task_name(job.get("task")) == "review":
            try:
                self._narrative_review_source(job)
            except (ReviewError, OSError, UnicodeError, ValueError, TypeError, KeyError):
                return stale("chapter goals or body changed after review was queued; rebuild the review")
        if metadata.get("chapter_review_revision") is True:
            revision_error = self._narrative_review_revision_error(job)
            if revision_error:
                return revision_error
        return None

    def _narrative_review_source(self, job: dict[str, Any]) -> tuple[ReviewService, dict[str, Any], str]:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT input_json FROM narrative_runs WHERE project_id = ? AND job_id = ?",
                (self.store.project_id, str(job.get("id") or "")),
            ).fetchone()
        try:
            run_input = json.loads(str(row["input_json"] or "{}")) if row else None
        except (TypeError, ValueError, KeyError) as exc:
            raise ReviewError("narrative review snapshot is malformed") from exc
        snapshot = run_input.get("chapter_goal_snapshot") if isinstance(run_input, Mapping) else None
        if not isinstance(snapshot, Mapping):
            raise ReviewError("narrative review goal snapshot is missing")
        service = ReviewService(self.store, notes_root=self.notes_root)
        review_source = run_input.get("review_source") if isinstance(run_input, Mapping) else None
        if isinstance(review_source, Mapping) and review_source.get("source_kind"):
            # B11：送审的是指定候选。正文取候选（并先复核候选仍成立）；验证用**副本**，
            # 把 body_hash 换成候选 hash，而 chapter_revision_id 仍是它基于的已保存版本 ——
            # 原 chapter_goal_snapshot 不被改写。
            body = service.review_source_body(review_source)
            verification = {
                **dict(snapshot),
                "body_hash": str(review_source.get("source_hash") or ""),
                "source_kind": str(review_source.get("source_kind") or ""),
                "source_id": str(review_source.get("source_id") or ""),
                "source_hash": str(review_source.get("source_hash") or ""),
                "base_body_hash": str(review_source.get("base_body_hash") or ""),
            }
            return service, verification, body
        body = service.current_chapter_goal_body(snapshot)
        return service, dict(snapshot), body

    def _narrative_review_revision_error(self, job: dict[str, Any]) -> dict[str, str] | None:
        """Verify the job prompt still matches its confirmed report/source snapshot."""
        try:
            from .story_narrative import NarrativeStore

            with self.store._connect() as connection:
                row = connection.execute(
                    "SELECT id, input_json, input_fingerprint FROM narrative_runs WHERE project_id = ? AND job_id = ?",
                    (self.store.project_id, str(job.get("id") or "")),
                ).fetchone()
            if row is None:
                raise ReviewError("confirmed revision run is missing")
            run_input = json.loads(str(row["input_json"] or "{}"))
            snapshot = run_input.get("chapter_review_snapshot") if isinstance(run_input, Mapping) else None
            if not isinstance(snapshot, Mapping):
                raise ReviewError("confirmed revision snapshot is missing")
            job_input = job.get("input") if isinstance(job.get("input"), Mapping) else {}
            metadata = job_input.get("metadata") if isinstance(job_input.get("metadata"), Mapping) else {}
            if (
                metadata.get("chapter_review_revision") is not True
                or str(metadata.get("input_fingerprint") or "") != str(row["input_fingerprint"] or "")
            ):
                raise ReviewError("confirmed revision job binding changed")
            payload = json.loads(str(job_input.get("prompt") or ""))
            prompt_snapshot = payload.get("chapter_review_revision") if isinstance(payload, Mapping) else None
            prompt_fields = (
                "version", "report_run_id", "report_fingerprint", "chapter_id", "chapter_revision_id",
                "body_hash", "goals_fingerprint", "source_body", "selected_items", "author_instruction",
            )
            expected_prompt_snapshot = {key: snapshot.get(key) for key in prompt_fields}
            if json.dumps(prompt_snapshot, ensure_ascii=False, sort_keys=True) != json.dumps(
                expected_prompt_snapshot, ensure_ascii=False, sort_keys=True
            ):
                raise ReviewError("provider prompt does not match the confirmed revision snapshot")
            chapter_payload = payload.get("chapter") if isinstance(payload, Mapping) else None
            if not isinstance(chapter_payload, Mapping) or (
                str(chapter_payload.get("id") or "") != str(snapshot.get("chapter_id") or "")
                or str(chapter_payload.get("revision_id") or "") != str(snapshot.get("chapter_revision_id") or "")
            ):
                raise ReviewError("provider prompt chapter binding changed")
            NarrativeStore(self.store, notes_root=self.notes_root).assert_chapter_review_revision_current(snapshot)
            return None
        except Exception:
            return {
                "code": "context_preview_stale",
                "message": "confirmed review report or chapter source changed; create a new review revision",
            }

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
        metadata = input_data.get("metadata")
        if isinstance(metadata, Mapping) and metadata.get("narrative_run") is True:
            protocol = story_task_output_protocol(task)
            expected_output_mode = "text" if protocol["format"] == "markdown_text" else "json"
            try:
                payload = json.loads(prompt)
            except (TypeError, ValueError) as exc:
                raise JobError("narrative prompt is not valid JSON") from exc
            if (
                metadata.get("kind") != task
                or metadata.get("output_protocol_version") != protocol["version"]
                or output_mode != expected_output_mode
                or not isinstance(payload, Mapping)
                or payload.get("task") != task
                or payload.get("output_protocol") != protocol
            ):
                raise JobError("narrative output protocol changed; create a new run")
        request_metadata = dict(metadata) if isinstance(metadata, Mapping) else {}
        if not str(request_metadata.get("provider_session_id") or "").strip():
            # Legacy/direct jobs predate the explicit conversation metadata. A
            # retry copies input_fingerprint unchanged, whereas the job row id
            # changes; seed the fallback from the former so retrying one model
            # request stays in the same conversation.
            seed = (
                job.get("input_fingerprint")
                or job.get("id")
                or f"{self.store.project_id}:{task}"
            )
            digest = hashlib.sha256(str(seed).encode("utf-8")).hexdigest()[:32]
            request_metadata["provider_session_id"] = f"story-job-{digest}"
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
            metadata=request_metadata,
        )
        return request, task, output_mode

    def _narrative_provider_settings_error(self, job: dict[str, Any]) -> dict[str, str] | None:
        input_data = job.get("input") or {}
        metadata = input_data.get("metadata") if isinstance(input_data, Mapping) else None
        if not isinstance(metadata, Mapping) or metadata.get("narrative_run") is not True:
            return None
        snapshot = metadata.get("provider_settings_snapshot")
        if not isinstance(snapshot, Mapping):
            return {
                "code": "provider_config_snapshot_missing",
                "message": "narrative job has no saved provider configuration snapshot",
            }
        try:
            assert_story_model_settings_snapshot_current(self.store, snapshot)
        except (TypeError, ValueError, AttributeError):
            return {
                "code": "provider_config_snapshot_invalid",
                "message": "narrative provider configuration snapshot could not be verified",
            }
        except ProviderError as exc:
            return {"code": exc.code, "message": str(exc)}
        return None

    def _finish_claimed_job(self, job_id: str, lease_token: str, **result: Any) -> dict[str, Any]:
        """Keep a late worker result from overwriting or crashing on a newer job state."""
        try:
            return self.jobs.finish(job_id, lease_token, **result)
        except JobError as exc:
            if str(exc) != "lease_invalid":
                raise
            current = self.jobs.get(job_id)
            if current is not None:
                return current
            raise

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
            # 显式索引刷新有自己的专责任务处理：在创建 ModelRequest / 调 provider.generate
            # 之前分发，不进入主模型输出协议，也不复制 jobs 的 claim/finish/取消逻辑。
            if str(job.get("task") or "").strip() == RAG_INDEX_REFRESH_TASK:
                return run_index_refresh(self, job, lease_token)
            context_error = self._narrative_context_error(job)
            if context_error:
                return self._finish_claimed_job(
                    job["id"], lease_token, error=context_error
                )
            settings_error = self._narrative_provider_settings_error(job)
            if settings_error:
                return self._finish_claimed_job(
                    job["id"], lease_token, error=settings_error
                )
            request, task, output_mode = self._request(job)
            input_data = job.get("input") or {}
            metadata = input_data.get("metadata") if isinstance(input_data, Mapping) else None
            settings_snapshot = (
                metadata.get("provider_settings_snapshot")
                if isinstance(metadata, Mapping) and metadata.get("narrative_run") is True
                else None
            )
            provider = (
                provider_for(self.store, settings_snapshot=settings_snapshot)
                if isinstance(settings_snapshot, Mapping)
                else provider_for(self.store)
            )
            model_result = provider.generate(request)
            if (
                task == "review"
                and isinstance(metadata, Mapping)
                and metadata.get("narrative_run") is True
                and isinstance(model_result.text, str)
            ):
                try:
                    raw_response_bytes = model_result.text.encode("utf-8")
                except UnicodeEncodeError as exc:
                    raise InvalidModelOutput("review response is not valid UTF-8 text") from exc
                if len(raw_response_bytes) > CHAPTER_GOAL_REPORT_BYTES:
                    raise InvalidModelOutput("review response exceeds the 512 KiB response limit")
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
                if (
                    task == "review"
                    and isinstance(metadata, Mapping)
                    and metadata.get("narrative_run") is True
                ):
                    try:
                        review_service, goal_snapshot, review_body = self._narrative_review_source(job)
                    except (ReviewError, OSError, UnicodeError, ValueError, TypeError, KeyError):
                        return self._finish_claimed_job(
                            job["id"],
                            lease_token,
                            error={
                                "code": "context_preview_stale",
                                "message": "chapter goals or body changed while the review was running",
                            },
                        )
                    try:
                        output["goal_report"] = review_service.validate_chapter_goal_results(
                            goal_snapshot,
                            output.pop("goal_results", None),
                            body=review_body,
                        )
                    except ReviewError as exc:
                        raise InvalidModelOutput(str(exc)) from exc
                    if len(
                        json.dumps(output, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
                    ) > CHAPTER_GOAL_REPORT_BYTES:
                        raise InvalidModelOutput("complete review report exceeds the 512 KiB response limit")
                if task == "setting" and (
                    not isinstance(output.get("candidates"), list)
                    or not output["candidates"]
                ):
                    raise InvalidModelOutput("setting output candidates must be a non-empty array")
            elif task == "draft" and output_mode == "text":
                if not isinstance(model_result.text, str) or not model_result.text.strip():
                    raise InvalidModelOutput("draft output must be non-empty text")
                output = model_result.text
            metadata = input_data.get("metadata") if isinstance(input_data, Mapping) else None
            if task == "draft" and isinstance(metadata, Mapping) and metadata.get("chapter_review_revision") is True:
                revision_error = self._narrative_review_revision_error(job)
                if revision_error:
                    return self._finish_claimed_job(job["id"], lease_token, error=revision_error)
            finished = self._finish_claimed_job(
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
            finished = self._finish_claimed_job(
                job["id"],
                lease_token,
                error={"code": exc.code, "message": str(exc)},
            )
        except (JobError, ValueError, TypeError) as exc:
            finished = self._finish_claimed_job(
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
            finished = self._finish_claimed_job(
                job["id"],
                lease_token,
                status="outcome_unknown",
                error={
                    "code": "outcome_unknown",
                    "message": "worker failed unexpectedly; manual reconciliation is required",
                },
            )
        return finished
