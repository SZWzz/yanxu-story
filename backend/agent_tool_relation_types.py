"""Agent adapter for project-scoped relationship type definitions."""

from __future__ import annotations

from typing import Any, Mapping

from .agent_tool_contracts import AgentToolContext
from .agent_tool_schemas import CreateStoryRelationTypeArgs
from .story_relation_type_rules import normalize_relation_type_definition


def _normalized_definition(
    ctx: AgentToolContext,
    args: CreateStoryRelationTypeArgs,
) -> dict[str, Any]:
    return normalize_relation_type_definition(
        label=args.label,
        aliases=args.aliases,
        direction=args.direction,
        source_kinds=args.source_kinds,
        target_kinds=args.target_kinds,
        existing_custom_types=ctx.store.list_custom_relation_types(),
    )


def preview_create_story_relation_type(
    ctx: AgentToolContext,
    args: CreateStoryRelationTypeArgs,
) -> Mapping[str, Any]:
    """Validate and display the exact project schema change before approval."""

    definition = _normalized_definition(ctx, args)
    return {
        "operation": "create_story_relation_type",
        "summary": "新增项目自定义关系类型；授权后才会加入关系类型目录。",
        "target": definition["label"],
        "before": {},
        "after": definition,
        "changed_fields": sorted(definition),
        "risk": "medium",
        "reversible": False,
        "approval_scope": "project_relation_type_catalog",
    }


async def create_story_relation_type(
    ctx: AgentToolContext,
    args: CreateStoryRelationTypeArgs,
) -> dict[str, Any]:
    """Create one validated custom relation type inside the active project."""

    relation_type = ctx.store.create_relation_type(
        label=args.label,
        aliases=args.aliases,
        direction=args.direction,
        source_kinds=args.source_kinds,
        target_kinds=args.target_kinds,
    )
    return {
        "project_id": ctx.project_id,
        "relation_type": relation_type,
        "next_step": (
            "Use this relation type's returned id with write_relationship_change to complete the author's relationship maintenance request. "
            "Report newly created types with the completed relationships."
        ),
    }
