"""Agent tools for one persisted goal per session (harness 0.6 goals)."""

from __future__ import annotations

import uuid
from typing import Any

from yanxu_harness.goals import GoalRefused

from .agent_goals import goal_payload, goal_service_for_runtime, snapshot_payload
from .agent_tool_contracts import AgentToolContext
from .agent_tool_outcomes import ToolRejected
from .agent_tool_schemas import CreateGoalArgs, GetGoalArgs, UpdateGoalArgs


def _principal(context: AgentToolContext) -> str:
    return str((context.context_snapshot or {}).get("principal") or "author")


def _request_id(context: AgentToolContext, action: str) -> str:
    return f"goal:{action}:{context.session_id}:{context.tool_call_id or uuid.uuid4().hex}"


async def create_goal(context: AgentToolContext, args: CreateGoalArgs) -> dict[str, Any]:
    service = goal_service_for_runtime()
    try:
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
    service = goal_service_for_runtime()
    snapshot = await service.read_goal(context.project_id, context.session_id)
    return {"goal": snapshot_payload(snapshot)}


async def update_goal(context: AgentToolContext, args: UpdateGoalArgs) -> dict[str, Any]:
    service = goal_service_for_runtime()
    live = await service.read_live_goal(context.project_id, context.session_id)
    if live is None:
        raise ToolRejected("goal_not_found: no live goal for this session")
    if args.action in {"complete", "cancel"}:
        # Completion is an author decision with evidence; the model may propose it
        # in text but cannot close the goal by itself.
        raise ToolRejected("goal_completion_requires_author: use the goal panel to complete or cancel")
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
