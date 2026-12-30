"""Scope-aware chapter continuity settlement Agent tools.

Two focused tools:
* ``read_chapter_settlement`` — read-only inspection of effective & latest settlement
* ``run_chapter_settlement`` — generate an append-only observation row from prose
  (never mutates canon entities, facts, threads, prose, or adopted blueprints).
"""

from __future__ import annotations

import asyncio
from typing import Any, Mapping

from .agent_tool_contracts import AgentToolContext
from .agent_tool_outcomes import ToolArgsInvalid, ToolRejected
from .agent_tool_scope import _chapter_verdict, tool_scope as _tool_scope
from .story_continuity_service import ChapterSettlementService, SettlementError
from .story_seam_review import SeamReviewError, run_seam_review
from .story_state import StoryStateError


def _bound_chapter_id(ctx: AgentToolContext) -> str | None:
    bound = str((ctx.context_snapshot or {}).get("chapter_id") or "").strip()
    return bound or None


def _resolve_chapter_id(ctx: AgentToolContext, requested: str | None) -> tuple[str, dict[str, Any]]:
    active = _tool_scope(ctx)
    bound = _bound_chapter_id(ctx)
    target = str(requested or "").strip() or (bound or "")
    if not target:
        raise ToolArgsInvalid("chapter_id_required: 请指定 chapter_id 或在章节绑定会话中调用。")
    if bound and target != bound:
        raise ToolRejected(
            "settlement_scope_mismatch: 这个任务绑定的是另一章，不能读写别的章节结算。"
        )
    chapter = ctx.store.get_chapter(target)
    if chapter is None:
        raise StoryStateError("chapter not found")
    blocked = _chapter_verdict(ctx, active, target)
    if blocked is not None:
        raise ToolRejected(
            f"settlement_scope_withheld: {blocked.get('reason') or '当前视角无权访问该章节结算。'}"
        )
    return target, active


async def _read_chapter_settlement(ctx: AgentToolContext, args: Any) -> dict[str, Any]:
    chapter_id, active = _resolve_chapter_id(ctx, getattr(args, "chapter_id", None))
    service = ChapterSettlementService(ctx.store, notes_root=ctx.notes_root)
    return {
        "project_id": ctx.project_id,
        "chapter_id": chapter_id,
        "effective_settlement": service.get_effective_settlement(chapter_id),
        "latest_settlement": service.get_latest_settlement(chapter_id),
        "scope": active,
    }


async def _run_chapter_settlement(ctx: AgentToolContext, args: Any) -> dict[str, Any]:
    chapter_id, active = _resolve_chapter_id(ctx, getattr(args, "chapter_id", None))
    service = ChapterSettlementService(ctx.store, notes_root=ctx.notes_root)
    try:
        settlement = await asyncio.to_thread(service.run_chapter_settlement, chapter_id)
    except SettlementError as exc:
        return {
            "project_id": ctx.project_id,
            "chapter_id": chapter_id,
            "status": "failed",
            "error_code": exc.code,
            "error_message": exc.message,
            "settlement": exc.record,
            "scope": active,
        }
    return {
        "project_id": ctx.project_id,
        "chapter_id": chapter_id,
        "status": settlement.get("status") or "settled",
        "settlement": settlement,
        "scope": active,
    }


async def _run_chapter_seam_review(ctx: AgentToolContext, args: Any) -> dict[str, Any]:
    chapter_id, active = _resolve_chapter_id(ctx, getattr(args, "chapter_id", None))
    prev_chapter_id = getattr(args, "prev_chapter_id", None)
    if prev_chapter_id:
        prev_chapter_id = str(prev_chapter_id).strip() or None
    try:
        seam_review = await asyncio.to_thread(
            run_seam_review,
            ctx.store,
            ctx.notes_root,
            chapter_id=chapter_id,
            prev_chapter_id=prev_chapter_id,
        )
    except SeamReviewError as exc:
        return {
            "project_id": ctx.project_id,
            "chapter_id": chapter_id,
            "status": "failed",
            "error_code": exc.code,
            "error_message": exc.message,
            "scope": active,
        }
    return {
        "project_id": ctx.project_id,
        "chapter_id": chapter_id,
        "status": "completed",
        "seam_review": seam_review,
        "scope": active,
    }
