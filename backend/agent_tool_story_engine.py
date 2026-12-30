"""Thin Agent adapters for the shared Story Engine services."""

from __future__ import annotations

from typing import Any

from .agent_links import proposal_link
from .agent_tool_contracts import AgentToolContext
from .agent_tool_scope import tool_scope
from .agent_tool_schemas import (
    AnalyzeStoryChangeArgs,
    QueryStoryStateArgs,
    StageStoryChangesetArgs,
    TraceStoryEvidenceArgs,
    ValidateStoryChangesetArgs,
)
from .story_engine_changes import SCHEMA_VERSION, StoryEngineChangeService
from .story_engine_evidence import StoryEngineEvidenceService
from .story_engine_impact import StoryEngineImpactService
from .story_engine_queries import StoryEngineQueryService, StoryQueryScope


def _scope(ctx: AgentToolContext) -> StoryQueryScope:
    active = tool_scope(ctx)
    return StoryQueryScope(
        project_id=ctx.project_id,
        viewer_entity_id=str(active.get("viewer_entity_id") or "") or None,
        story_position_id=str(active.get("story_position_id") or "") or None,
        reader_position_id=str(active.get("reader_position_id") or "") or None,
        filtered=bool(active.get("filtered")),
        session_id=ctx.session_id,
        mode=str(active.get("scope") or "pov"),
    )


async def query_story_state(
    ctx: AgentToolContext, args: QueryStoryStateArgs
) -> dict[str, Any]:
    """Query one bounded state projection using only server-resolved scope."""

    return StoryEngineQueryService(ctx.store).query_state(
        args.entity_id,
        position_id=args.position_id,
        scope=_scope(ctx),
        limit=args.limit,
        cursor=args.cursor,
    )


async def trace_story_evidence(
    ctx: AgentToolContext, args: TraceStoryEvidenceArgs
) -> dict[str, Any]:
    """Recheck a supplied evidence reference against the current scoped source."""

    if ctx.notes_root is None:
        return {"schema_version": SCHEMA_VERSION, "status": "unverifiable"}
    return StoryEngineEvidenceService(ctx.store, ctx.notes_root).verify_reference(
        args.reference, scope=_scope(ctx)
    )


async def analyze_story_change(
    ctx: AgentToolContext, args: AnalyzeStoryChangeArgs
) -> dict[str, Any]:
    """Trace bounded, explicit story dependencies without inferring required edits."""

    return StoryEngineImpactService(ctx.store, str(ctx.notes_root)).analyze(
        args.record_type,
        args.record_id,
        scope=_scope(ctx),
        depth=args.depth,
        node_limit=args.node_limit,
        edge_limit=args.edge_limit,
    )


def _attach_proposal_link(result: dict[str, Any]) -> dict[str, Any]:
    proposal_id = result.get("proposal_id")
    if not proposal_id and isinstance(result.get("proposal"), dict):
        proposal_id = result["proposal"].get("id")
    link = proposal_link(str(proposal_id)) if proposal_id else None
    if link is not None:
        result["link"] = link
    return result


async def stage_story_changeset(
    ctx: AgentToolContext, args: StageStoryChangesetArgs
) -> dict[str, Any]:
    """Persist one candidate proposal; intent is fixed to candidate by the server."""

    operation_key = f"{ctx.session_id}:{ctx.turn_id}:{ctx.tool_call_id or 'stage_story_changeset'}"
    if args.workflow_run_id is not None and args.workflow_batch_id is not None:
        from .story_material_workflows import StoryMaterialWorkflowService

        staged = StoryMaterialWorkflowService(
            ctx.store, notes_root=str(ctx.notes_root) if ctx.notes_root is not None else None
        ).stage_changeset(
            args.workflow_run_id,
            args.workflow_batch_id,
            {"schema_version": SCHEMA_VERSION, "actions": args.actions},
            actor=f"agent:{ctx.session_id}",
            session_id=ctx.session_id,
            scope=_scope(ctx),
            operation_id=operation_key,
        )
        return _attach_proposal_link({
            **staged,
            "project_id": ctx.project_id,
            "message": "已将带本章来源和证据的变化暂存为章节同步候选；正典未修改，等待作者决定。",
        })
    staged = StoryEngineChangeService(ctx.store, str(ctx.notes_root)).stage(
        {"schema_version": SCHEMA_VERSION, "actions": args.actions},
        idempotency_key=operation_key,
        operation_id=operation_key,
        scope=_scope(ctx),
        intent_category="candidate",
        actor=f"agent:{ctx.session_id}",
    )
    return _attach_proposal_link({
        **staged,
        "project_id": ctx.project_id,
        "message": "已暂存为一份故事变更候选；正典未修改。作者明确采用后才会写入并记录一个 Story Commit。",
    })


async def validate_story_changeset(
    ctx: AgentToolContext, args: ValidateStoryChangesetArgs
) -> dict[str, Any]:
    """Recompute a current-session candidate against its frozen server scope."""

    proposal = ctx.store.get_proposal(args.proposal_id)
    if proposal is None:
        return {"schema_version": SCHEMA_VERSION, "proposal_id": args.proposal_id, "status": "proposal_not_found"}
    if not str(proposal.get("operation_id") or "").startswith(f"{ctx.session_id}:"):
        return {"schema_version": SCHEMA_VERSION, "proposal_id": args.proposal_id, "status": "proposal_outside_current_conversation"}
    if proposal.get("kind") != "story_changeset" or proposal.get("status") != "pending":
        return {"schema_version": SCHEMA_VERSION, "proposal_id": args.proposal_id, "status": "proposal_stale"}

    payload = proposal.get("payload")
    scope = _scope(ctx)
    bound_scope = {
        "project_id": scope.project_id,
        "viewer_entity_id": scope.viewer_entity_id,
        "story_position_id": scope.story_position_id,
        "reader_position_id": scope.reader_position_id,
        "filtered": scope.filtered,
        "session_id": scope.session_id,
        "mode": scope.mode,
    }
    if not isinstance(payload, dict) or payload.get("scope") != bound_scope:
        return {"schema_version": SCHEMA_VERSION, "proposal_id": args.proposal_id, "status": "scope_denied"}

    from .story_engine_apply import StoryEngineApplyError, validate_story_changeset_payload

    try:
        preview = validate_story_changeset_payload(
            ctx.store,
            payload,
            notes_root=ctx.notes_root,
            # This operation only revalidates; file-backed application remains
            # owned by the recovery coordinator used by ReviewService.
            allow_file_backed=True,
        )
    except StoryEngineApplyError as exc:
        return {
            "schema_version": SCHEMA_VERSION,
            "proposal_id": args.proposal_id,
            "status": exc.code,
            "diagnostics": [{"code": exc.code, "message": str(exc)}],
        }
    return {**preview, "proposal_id": args.proposal_id}


__all__ = [
    "analyze_story_change",
    "query_story_state",
    "stage_story_changeset",
    "trace_story_evidence",
    "validate_story_changeset",
]
