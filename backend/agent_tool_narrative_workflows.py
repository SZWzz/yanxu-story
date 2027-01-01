"""Author-staged narrative workflow tool adapters."""

from __future__ import annotations

import logging
from typing import Any, Callable, Mapping

from .agent_links import blueprint_link, delivery_link
from .agent_limits import bounded_value as _bounded, serialized_size
from .agent_tool_context import _context_bundle_async, run_in_story_executor
from .agent_tool_contracts import AgentToolContext, _agent_idempotency_key
from .agent_tool_outcomes import ToolDeferred, ToolRejected
from .agent_tool_schemas import (
    AskStoryDirectionArgs,
    CreateAuditArgs,
    CreateCardSetArgs,
    CreateDeliveryArgs,
    CreateNarrativeRunArgs,
    CreateSettingRunArgs,
    DiscardCardSetArgs,
    ReplaceStoryCardArgs,
    RunNarrativeArgs,
    StageDraftCandidateArgs,
    StageSettingCandidatesArgs,
    SelectStoryCardArgs,
    UpdateStoryCardArgs,
)
from .agent_tool_scope import _chapter_verdict, tool_scope as _tool_scope
from .agent_tool_story_reads import _narrative_store
from .story_job_worker import StoryJobWorker
from .story_jobs import DurableJobService, JobError
from .story_narrative import NarrativeError, NarrativeStore
from .story_review import ReviewError, ReviewService
from .story_state import StoryStateError
from .story_workflow_sources import (
    WorkflowSourceError,
    freeze_workflow_source,
    validate_author_workflow_source,
)


def _preview_run_story_narrative(ctx: AgentToolContext, args: RunNarrativeArgs) -> Mapping[str, Any]:
    run = _narrative_store(ctx).get_run(args.run_id, sync_job=False)
    job = run.get("job") if isinstance(run, Mapping) else None
    return {
        "operation": "run_story_narrative",
        "summary": "执行已排队的叙事任务并同步持久化状态",
        "target": args.run_id,
        "run_status": run.get("status") if isinstance(run, Mapping) else None,
        "job_id": job.get("id") if isinstance(job, Mapping) else None,
        "approval_baseline": {"job_id": job.get("id") if isinstance(job, Mapping) else None},
        "job_status": job.get("status") if isinstance(job, Mapping) else None,
        "risk": "high",
        "reversible": False,
        "side_effect": "调用已配置的模型提供方；结果只进入任务记录，不直接修改正典。",
        "project_id": ctx.project_id,
    }


def narrative_execution_status(result: Any, *, project_id: str, run_id: str, job_id: str) -> str:
    """Only a terminal, matching run and worker job can close a paid execution."""
    if not isinstance(result, Mapping) or result.get("project_id") != project_id:
        return "outcome_unknown"
    run, job = result.get("run"), result.get("job")
    if not isinstance(run, Mapping) or not isinstance(job, Mapping):
        return "outcome_unknown"
    if (not job_id or not run_id or run.get("id") != run_id or run.get("project_id") != project_id
            or run.get("job_id") != job_id or job.get("id") != job_id
            or result.get("provider_execution") not in ("executed", "not_needed")):
        # A claim miss can mean a different worker owns the lease.
        return "outcome_unknown"
    nested = run.get("job", job)
    if (not isinstance(nested, Mapping) or nested.get("id") != job_id
            or nested.get("status") != job.get("status")):
        return "outcome_unknown"
    if run.get("status") == "stale" and job.get("status") == "failed":
        return "stale"
    if run.get("status") == job.get("status") and job.get("status") in ("succeeded", "failed", "canceled"):
        return job["status"]
    return "outcome_unknown"


def narrative_journal_result(result: Any) -> Any:
    """Keep both identities and statuses ahead of potentially large model text."""
    if not isinstance(result, Mapping) or serialized_size(result) <= 12_000:
        return result
    run = result.get("run")
    if isinstance(run, Mapping):
        # Avoid truncating midway through the duplicate worker row. Its
        # authoritative status and ID are preserved separately below.
        run = {key: value for key, value in run.items() if key != "job"}
    return {
        "project_id": result.get("project_id"),
        "provider_execution": result.get("provider_execution"),
        "run": _bounded(run, 7_000),
        "job": _bounded(result.get("job"), 4_000),
        **({"reason": result["reason"]} if "reason" in result else {}),
    }


SCOPE_AUDIT_KEY = "scope_audit"


def _narrative_draft_text(run: Mapping[str, Any]) -> str:
    result = run.get("result") or {}
    if isinstance(result, Mapping):
        output = result.get("output")
        if isinstance(output, str) and output.strip():
            return output
        if isinstance(result.get("text"), str) and result["text"].strip():
            return str(result["text"])
        if isinstance(output, Mapping):
            for key in ("content", "draft", "text", "markdown"):
                if isinstance(output.get(key), str) and output[key].strip():
                    return str(output[key])
    return ""


def _agent_visible_job(job: Any) -> Any:
    if not isinstance(job, Mapping):
        return job
    return {
        key: job[key]
        for key in (
            "id", "task", "status", "attempt", "input_fingerprint",
            "created_at", "updated_at", "error", "result",
        )
        if key in job
    }


def _attach_job_provenance(ctx: AgentToolContext, run: Any) -> None:
    """把「这个 job 是哪一跑要求做的」记在 job 上（HA05 第 3 层，业务游标与 run 游标的一项对照）。

    记不上不算失败：job 已经入队、作者要看到的是它；出处缺失会被 `progress()` 如实报成
    `provenance_missing`，而不是让整个工具调用失败。记不上却撒谎（随便填一个 turn）才是更坏的结果。
    """

    job_id = str((run or {}).get("job_id") or "") if isinstance(run, Mapping) else ""
    if not job_id:
        return
    try:
        DurableJobService(ctx.store).attach_agent_provenance(
            job_id, turn_id=ctx.turn_id, attempt_id=ctx.attempt_id
        )
    except (JobError, StoryStateError) as exc:  # noqa: BLE001 - 出处记不上不影响 job 本身
        logger = logging.getLogger("storyide.agent")
        logger.warning(
            "agent job provenance unavailable job=%s exception_type=%s",
            job_id,
            type(exc).__name__,
        )


def _agent_visible_run(run: Any) -> Any:
    if not isinstance(run, Mapping):
        return run
    safe_run = {
        key: run[key]
        for key in (
            "id", "project_id", "chapter_id", "kind", "job_id", "status",
            "context_fingerprint", "input_fingerprint", "created_at", "updated_at",
            "result", "error",
        )
        if key in run
    }
    if isinstance(run.get("job"), Mapping):
        safe_run["job"] = _agent_visible_job(run["job"])
    return safe_run


async def _create_story_card_set(ctx: AgentToolContext, args: CreateCardSetArgs) -> dict[str, Any]:
    narrative = NarrativeStore(ctx.store, notes_root=ctx.notes_root)
    context = await _context_bundle_async(ctx, args)
    card_set = narrative.create_card_set(
        chapter_id=args.chapter_id,
        expected_revision_id=args.expected_revision_id,
        count=args.count,
        seed=args.seed,
        context_manifest=context,
        idempotency_key=_agent_idempotency_key(ctx, "card-set"),
    )
    return {"project_id": ctx.project_id, **_bounded(card_set, 24_000)}


async def _update_story_card(ctx: AgentToolContext, args: UpdateStoryCardArgs) -> dict[str, Any]:
    card = NarrativeStore(ctx.store, notes_root=ctx.notes_root).update_card(
        args.card_set_id,
        args.card_id,
        locked=args.locked,
        author_notes=args.author_notes,
    )
    return {"project_id": ctx.project_id, "card": _bounded(card, 12_000)}


async def _replace_story_card(ctx: AgentToolContext, args: ReplaceStoryCardArgs) -> dict[str, Any]:
    card = NarrativeStore(ctx.store, notes_root=ctx.notes_root).replace_card(
        args.card_set_id,
        args.card_id,
        seed=args.seed,
    )
    return {"project_id": ctx.project_id, "card": _bounded(card, 12_000)}


async def _select_story_card(ctx: AgentToolContext, args: SelectStoryCardArgs) -> dict[str, Any]:
    card_set = NarrativeStore(ctx.store, notes_root=ctx.notes_root).select_card(args.card_set_id, args.card_id)
    return {"project_id": ctx.project_id, **_bounded(card_set, 24_000)}


async def _discard_story_card_set(ctx: AgentToolContext, args: DiscardCardSetArgs) -> dict[str, Any]:
    card_set = NarrativeStore(ctx.store, notes_root=ctx.notes_root).discard_card_set(args.card_set_id)
    return {"project_id": ctx.project_id, **_bounded(card_set, 24_000)}


def _frozen_author_source(ctx: AgentToolContext, chapter_id: str | None) -> dict[str, Any] | None:
    """把上下文里的作者来源引用读成服务端冻结快照；无引用则 None（走既有自动选择）。

    三类失败都在这里变成明确的工具拒绝，而不是静默降级：形状/预算不合法（含多带的
    provider/工具/权限字段）、引用的章不是这次要写的章、来源已被改或已被替换（stale）——
    绝不回退到「最新成功」。
    """

    snapshot = ctx.context_snapshot if isinstance(ctx.context_snapshot, Mapping) else {}
    raw = snapshot.get("author_workflow_source")
    if raw in (None, {}, ""):
        return None
    try:
        validated = validate_author_workflow_source(raw)
        if chapter_id and str(validated.get("chapter_id") or "") != str(chapter_id):
            raise ToolRejected(
                "workflow_source_mismatch: 选定的来源属于另一章；请回到那一章重新选择来源。"
            )
        return freeze_workflow_source(ctx.store, ctx.notes_root, validated)
    except WorkflowSourceError as exc:
        raise ToolRejected(f"{exc.code}: {exc.message}") from exc


async def _create_story_narrative_run(ctx: AgentToolContext, args: CreateNarrativeRunArgs) -> dict[str, Any]:
    narrative = NarrativeStore(ctx.store, notes_root=ctx.notes_root)
    context = await _context_bundle_async(
        ctx,
        args,
        include_context_options=True,
        include_agent_working_memory_candidates=False,
    )
    run = narrative.create_run(
        chapter_id=args.chapter_id,
        kind=args.kind,
        card_set_id=args.card_set_id,
        selected_card_id=args.selected_card_id,
        author_instruction=args.author_instruction,
        context_manifest=context,
        idempotency_key=_agent_idempotency_key(ctx, "narrative-run"),
        max_tokens=args.max_tokens,
        workflow_source=_frozen_author_source(ctx, args.chapter_id),
    )
    _attach_job_provenance(ctx, run)
    return {
        "project_id": ctx.project_id,
        "provider_execution": "queued_for_author_or_worker",
        "run": _bounded(_agent_visible_run(run), 24_000),
    }


async def _run_story_narrative(
    ctx: AgentToolContext,
    args: RunNarrativeArgs,
    *,
    worker_factory: Callable[..., Any] = StoryJobWorker,
) -> dict[str, Any]:
    """Execute one queued run through the durable worker boundary.

    The Agent never calls a provider directly.  The worker owns leasing,
    provider error states, and durable result recording; this tool only closes
    the queue-to-status loop for an author-approved run.
    """

    narrative = _narrative_store(ctx)
    run = narrative.get_run(args.run_id)
    job = run.get("job") if isinstance(run, Mapping) else None
    if not isinstance(job, Mapping):
        raise NarrativeError("narrative run job not found")
    if (ctx.context_snapshot.get("_intent_policy_version") == 1
            and (not job.get("id") or job["id"] != ctx.approval_baseline.get("job_id"))):
        raise ToolRejected("approval_stale: 叙事任务已更换执行作业，请重新核对。")
    job_status = str(job.get("status") or "queued")
    if job_status != "queued":
        synced = narrative.sync_run(args.run_id, job=job)
        visible_run = _agent_visible_run(synced)
        return {
            "project_id": ctx.project_id,
            "provider_execution": "not_needed",
            "reason": f"job is already {job_status}",
            "run": _bounded(visible_run, 24_000),
            "job": _bounded(_agent_visible_job(job), 16_000),
        }
    worker = worker_factory(
        ctx.store,
        worker_id=f"agent-{ctx.session_id}-{ctx.turn_id}"[:120],
        lease_seconds=120,
        notes_root=ctx.notes_root,
    )
    result = await run_in_story_executor(
        ctx.store,
        worker.run_once,
        str(job["id"]),
        parent_attempt_id=ctx.attempt_id,
        parent_lease_token=ctx.lease_token,
    )
    synced = narrative.sync_run(args.run_id)
    visible_run = _agent_visible_run(synced)
    if result is None:
        return {
            "project_id": ctx.project_id,
            "provider_execution": "not_started",
            "reason": "queued job could not be claimed; another worker may own the lease",
            "run": _bounded(visible_run, 24_000),
            "job": _bounded(visible_run.get("job") if isinstance(visible_run, Mapping) else job, 16_000),
        }
    return {
        "project_id": ctx.project_id,
        "provider_execution": "executed",
        "run": _bounded(visible_run, 24_000),
        "job": _bounded(_agent_visible_job(result or visible_run.get("job")), 16_000),
    }


async def _create_story_setting_run(ctx: AgentToolContext, args: CreateSettingRunArgs) -> dict[str, Any]:
    narrative = NarrativeStore(ctx.store, notes_root=ctx.notes_root)
    context = await _context_bundle_async(
        ctx,
        args,
        include_context_options=True,
        include_agent_working_memory_candidates=False,
    )
    run = narrative.create_run(
        chapter_id=None,
        kind="setting",
        author_instruction=args.author_instruction,
        context_manifest=context,
        idempotency_key=_agent_idempotency_key(ctx, "setting-run"),
        max_tokens=args.max_tokens,
    )
    return {
        "project_id": ctx.project_id,
        "provider_execution": "queued_for_author_or_worker",
        "run": _bounded(_agent_visible_run(run), 24_000),
    }


async def _stage_story_draft_candidate(ctx: AgentToolContext, args: StageDraftCandidateArgs) -> dict[str, Any]:
    narrative = NarrativeStore(ctx.store, notes_root=ctx.notes_root)
    run = narrative.get_run(args.run_id)
    content = args.content or _narrative_draft_text(run)
    if not content.strip():
        raise NarrativeError("narrative run has no draft output")
    candidate = narrative.stage_draft_candidate(
        args.run_id,
        title=args.title,
        content=content,
        risks=args.risks,
    )
    return {"project_id": ctx.project_id, "candidate": _bounded(candidate, 24_000)}


async def _stage_story_setting_candidates(ctx: AgentToolContext, args: StageSettingCandidatesArgs) -> dict[str, Any]:
    candidates = NarrativeStore(ctx.store, notes_root=ctx.notes_root).stage_setting_candidates(args.run_id)
    return {"project_id": ctx.project_id, **_bounded(candidates, 24_000)}


async def _create_story_audit(ctx: AgentToolContext, args: CreateAuditArgs) -> dict[str, Any]:
    chapter = ctx.store.get_chapter(args.chapter_id)
    if chapter is None:
        raise ReviewError("chapter_not_found")
    # 审计读的是那一章的正文，还会把结果落成一份长期存在的记录 —— 挡下时**不真的产出**
    active = _tool_scope(ctx, chapter_id=args.chapter_id)
    blocked = _chapter_verdict(ctx, active, args.chapter_id)
    if blocked is not None:
        return {
            "project_id": ctx.project_id,
            "chapter_id": args.chapter_id,
            "scope": active,
            "withheld": [blocked],
        }
    revision_id = args.chapter_revision_id or str(chapter.get("current_revision_id") or "")
    audit = ReviewService(ctx.store, notes_root=ctx.notes_root).create_audit(
        chapter_id=args.chapter_id,
        chapter_revision_id=revision_id,
        run_rules=args.run_rules,
    )
    response = {
        "project_id": ctx.project_id,
        "audit": _bounded(audit, 28_000),
        "scope": active,
        "withheld": [],
    }
    link = blueprint_link(f"chapter:{args.chapter_id}", tab="workflow")
    if link is not None:
        response["link"] = link
    return response


async def _create_story_delivery(ctx: AgentToolContext, args: CreateDeliveryArgs) -> dict[str, Any]:
    artifact = NarrativeStore(ctx.store, notes_root=ctx.notes_root).create_delivery(
        format=args.format,
        title=args.title,
        source_story_commit_id=args.source_story_commit_id,
    )
    return {
        "project_id": ctx.project_id,
        "delivery": _bounded(artifact, 24_000),
        "link": delivery_link(),
    }


async def _ask_story_direction(ctx: AgentToolContext, args: AskStoryDirectionArgs) -> None:
    """Pause with Agent-generated story directions, without creating a static card set."""

    chapter_id = str(args.chapter_id or ctx.context_snapshot.get("chapter_id") or "").strip()
    if not chapter_id:
        raise StoryStateError("ask_story_direction requires a current chapter")
    # DEC-003④：被挡与不存在必须是同一个外部状态、同一句通用文案 —— 两者差出来的一格事实
    # 就是"书里有这么一章"，而那一章读者还没翻到。措辞不说"不存在"，也不说"被挡"（§4.3 未知不等于已知不存在）。
    active = _tool_scope(ctx, chapter_id=chapter_id, allow_missing_pov=True)
    if (
        active.get("missing_viewer")
        or ctx.store.get_chapter(chapter_id) is None
        or _chapter_verdict(ctx, active, chapter_id) is not None
    ):
        raise StoryStateError("ask_story_direction chapter unavailable")
    raise ToolDeferred(
        metadata={
            "kind": "story_direction",
            "chapter_id": chapter_id,
            "question": args.question.strip(),
            "options": list(args.options),
        }
    )


# Keep direct Python integrations and old persisted tool events readable while
# moving the public Agent vocabulary away from the retired card-deck metaphor.
_draw_cards = _ask_story_direction
