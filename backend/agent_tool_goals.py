"""Agent tools for one persisted goal per session (harness 0.6 goals)."""

from __future__ import annotations

import asyncio
import concurrent.futures
import uuid
from typing import Any

from yanxu_harness.goals import GOAL_DEFAULT_MAX_ROUNDS, GoalRefused, GoalService

from .agent_goals import goal_payload, goal_service_for_store, snapshot_payload
from .agent_tool_contracts import AgentToolContext
from .agent_tool_outcomes import ToolRejected
from .agent_tool_schemas import CreateGoalArgs, GetGoalArgs, UpdateGoalArgs


def _principal(context: AgentToolContext) -> str:
    return str((context.context_snapshot or {}).get("principal") or "author")


def _request_id(context: AgentToolContext, action: str) -> str:
    return f"goal:{action}:{context.session_id}:{context.tool_call_id or uuid.uuid4().hex}"


async def create_goal(context: AgentToolContext, args: CreateGoalArgs) -> dict[str, Any]:
    try:
        with goal_service_for_store(getattr(context, "store", None)) as service:
            record = await service.create_goal(
                namespace=context.project_id,
                session_id=context.session_id,
                objective=args.objective,
                principal=_principal(context),
                request_id=_request_id(context, "create"),
                max_rounds=args.max_rounds,
                origin="model",
            )
    except GoalRefused as exc:
        raise ToolRejected(f"goal_{exc.reason_code}: {exc}") from exc
    return {"goal": goal_payload(record)}


async def get_goal(context: AgentToolContext, args: GetGoalArgs) -> dict[str, Any]:
    with goal_service_for_store(getattr(context, "store", None)) as service:
        snapshot = await service.read_goal(context.project_id, context.session_id)
    return {"goal": snapshot_payload(snapshot)}


async def update_goal(context: AgentToolContext, args: UpdateGoalArgs) -> dict[str, Any]:
    with goal_service_for_store(getattr(context, "store", None)) as service:
        return await _update_goal(service, context, args)


async def _update_goal(service: GoalService, context: AgentToolContext, args: UpdateGoalArgs) -> dict[str, Any]:
    live = await service.read_live_goal(context.project_id, context.session_id)
    if live is None:
        raise ToolRejected("goal_not_found: no live goal for this session")
    if args.action in {"complete", "cancel"}:
        # Completion is an author decision with evidence; the model may propose it
        # in text but cannot close the goal by itself.
        raise ToolRejected("goal_completion_requires_author: use the goal panel to complete or cancel")
    baseline_version = (getattr(context, "approval_baseline", None) or {}).get("expected_version")
    if baseline_version is not None:
        frozen_version = int(baseline_version)
        if args.expected_version is not None and int(args.expected_version) != frozen_version:
            raise ToolRejected("goal_version_mismatch: approved baseline version changed")
        version = frozen_version
    else:
        version = args.expected_version if args.expected_version is not None else live.control_version
    try:
        record = await service.update_goal(
            context.project_id,
            context.session_id,
            action=args.action,
            expected_version=version,
            principal=_principal(context),
            request_id=_request_id(context, args.action),
            objective=args.objective,
            summary=args.summary,
            blocked_reason=args.blocked_reason,
            origin="model",
        )
    except GoalRefused as exc:
        raise ToolRejected(f"goal_{exc.reason_code}: {exc}") from exc
    return {"goal": goal_payload(record)}


def preview_create_goal(ctx: AgentToolContext, args: CreateGoalArgs) -> dict[str, Any]:
    """Preview the one persisted session goal; no store write happens here."""

    objective = " ".join(str(args.objective or "").split())
    max_rounds = GOAL_DEFAULT_MAX_ROUNDS if args.max_rounds is None else args.max_rounds
    return {
        "operation": "create_goal",
        "summary": f"创建当前会话的持久目标（最多 {max_rounds} 轮）：{objective}",
        "target": f"会话目标：{ctx.session_id}",
        "risk": "low",
        "reversible": True,
        "changed_fields": ["objective", "max_rounds", "status"],
        "before": None,
        "after": {"objective": objective, "max_rounds": max_rounds, "status": "active"},
        "approval_baseline": {
            "target_id": f"agent.goal:{ctx.project_id}:{ctx.session_id}",
            "objective": objective,
            "max_rounds": max_rounds,
            "action": "create",
        },
    }


def _read_live_goal_sync(service: GoalService, project_id: str, session_id: str) -> Any | None:
    """Read the live goal synchronously for tool preview CAS baselining."""
    coro = service.read_live_goal(project_id, session_id)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result(timeout=5.0)


def preview_update_goal(ctx: AgentToolContext, args: UpdateGoalArgs) -> dict[str, Any]:
    """Preview a goal control change and freeze the expected control version."""

    requested_version = args.expected_version
    if requested_version is not None:
        frozen_version = int(requested_version)
    else:
        with goal_service_for_store(getattr(ctx, "store", None)) as service:
            live = _read_live_goal_sync(service, ctx.project_id, ctx.session_id)
        frozen_version = int(live.control_version) if live is not None else 0
    baseline: dict[str, Any] = {
        "target_id": f"agent.goal:{ctx.project_id}:{ctx.session_id}",
        "action": str(args.action),
        "expected_version": frozen_version,
    }
    return {
        "operation": "update_goal",
        "summary": f"更新当前会话的持久目标（{args.action}）",
        "target": f"会话目标：{ctx.session_id}",
        "risk": "low",
        "reversible": args.action not in {"blocked", "complete", "cancel"},
        "changed_fields": [
            key for key in ("action", "objective", "summary", "blocked_reason")
            if getattr(args, key, None) is not None
        ],
        "before": None,
        "after": {
            "action": str(args.action),
            "objective": args.objective,
            "summary": args.summary,
            "blocked_reason": args.blocked_reason,
        },
        "approval_baseline": baseline,
    }
