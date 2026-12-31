"""Scope-aware chapter continuity settlement Agent tools.

Two focused tools:
* ``read_chapter_settlement`` — read-only inspection of effective & latest settlement
* ``run_chapter_settlement`` — generate an append-only observation row from prose
  (never mutates canon entities, facts, threads, prose, or adopted blueprints).
* ``propose_canon_from_settlement`` — turn a fresh settlement's new facts / resolved
  threads into a staged canon proposal (never commits; author decides).
"""

from __future__ import annotations

import asyncio
from typing import Any, Mapping

from .agent_tool_contracts import AgentToolContext
from .agent_tool_outcomes import ToolArgsInvalid, ToolRejected
from .agent_tool_scope import _chapter_verdict, tool_scope as _tool_scope
from .agent_links import proposal_link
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
            "retryable": exc.code in {"provider_failed", "provider_timeout"},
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

    def check_predecessor(previous_id: str) -> None:
        blocked = _chapter_verdict(ctx, active, previous_id)
        if blocked is not None:
            raise ToolRejected(f"seam_review_scope_withheld: {blocked['reason']}")

    try:
        seam_review = await asyncio.to_thread(
            run_seam_review,
            ctx.store,
            ctx.notes_root,
            chapter_id=chapter_id,
            prev_chapter_id=prev_chapter_id,
            check_predecessor=check_predecessor,
        )
    except SeamReviewError as exc:
        return {
            "project_id": ctx.project_id,
            "chapter_id": chapter_id,
            "status": "failed",
            "error_code": exc.code,
            "error_message": exc.message,
            "retryable": exc.code in {"provider_failed", "provider_timeout"},
            "scope": active,
        }
    return {
        "project_id": ctx.project_id,
        "chapter_id": chapter_id,
        "status": "completed",
        "seam_review": seam_review,
        "scope": active,
    }


async def _run_blind_reader_review(ctx: AgentToolContext, args: Any) -> dict[str, Any]:
    chapter_id, active = _resolve_chapter_id(ctx, getattr(args, "chapter_id", None))
    try:
        from .story_blind_reader import run_blind_reader_review

        blind_reader = await asyncio.to_thread(
            run_blind_reader_review,
            ctx.store,
            ctx.notes_root,
            chapter_id=chapter_id,
            persona=getattr(args, "persona", "general_first_reader"),
            custom_persona_note=getattr(args, "custom_persona_note", None),
            window_chapters=getattr(args, "window_chapters", 3),
        )
    except Exception as exc:  # noqa: BLE001 - explicit structured failure
        code = str(getattr(exc, "code", "") or "blind_reader_failed")
        message = str(getattr(exc, "message", "") or str(exc))
        return {
            "project_id": ctx.project_id,
            "chapter_id": chapter_id,
            "status": "failed",
            "error_code": code,
            "error_message": message,
            "retryable": code in {"provider_failed", "provider_timeout"},
            "scope": active,
        }
    return {
        "project_id": ctx.project_id,
        "chapter_id": chapter_id,
        "status": "completed",
        "blind_reader": blind_reader,
        "scope": active,
    }


async def _propose_canon_from_settlement(ctx: AgentToolContext, args: Any) -> dict[str, Any]:
    from .story_engine_queries import StoryQueryScope

    chapter_id, active = _resolve_chapter_id(ctx, getattr(args, "chapter_id", None))
    settlement_id = getattr(args, "settlement_id", None)
    if settlement_id is not None:
        settlement_id = str(settlement_id).strip() or None
    service = ChapterSettlementService(ctx.store, notes_root=ctx.notes_root)
    allowed_entity_ids: set[str] | None = None
    allowed_thread_ids: set[str] | None = None
    query_scope: StoryQueryScope | None = None
    if active.get("filtered"):
        viewer_id = active.get("viewer_entity_id") or None
        story_pos = active.get("story_position_id") or None
        reader_pos = active.get("reader_position_id") or story_pos
        query_scope = StoryQueryScope(
            project_id=ctx.project_id,
            viewer_entity_id=viewer_id,
            story_position_id=story_pos,
            reader_position_id=reader_pos,
            filtered=True,
            session_id=ctx.session_id,
            mode="pov",
        )
        entities = ctx.store.list_entities()
        if entities:
            entity_verdicts = ctx.store.filter_records_for_scope(
                [("entity", str(item["id"])) for item in entities if item.get("id")],
                viewer_entity_id=viewer_id,
                at_position_id=story_pos,
                reader_position_id=reader_pos,
            )
            allowed_entity_ids = {
                str(v["record_id"])
                for v in (entity_verdicts.get("allowed") or ())
                if v.get("record_id")
            }
        else:
            allowed_entity_ids = set()
        threads = ctx.store.list_threads()
        if threads:
            thread_verdicts = ctx.store.filter_records_for_scope(
                [("thread", str(item["id"])) for item in threads if item.get("id")],
                viewer_entity_id=viewer_id,
                at_position_id=story_pos,
                reader_position_id=reader_pos,
            )
            allowed_thread_ids = {
                str(v["record_id"])
                for v in (thread_verdicts.get("allowed") or ())
                if v.get("record_id")
            }
        else:
            allowed_thread_ids = set()
    try:
        result = await asyncio.to_thread(
            service.propose_canon_updates_from_settlement,
            chapter_id,
            settlement_id=settlement_id,
            allowed_entity_ids=allowed_entity_ids,
            allowed_thread_ids=allowed_thread_ids,
            scope=query_scope,
        )
    except SettlementError as exc:
        return {
            "project_id": ctx.project_id,
            "chapter_id": chapter_id,
            "status": "failed",
            "error_code": exc.code,
            "error_message": exc.message,
            "scope": active,
        }
    proposal = result.get("proposal")
    proposal_id = str(proposal.get("proposal_id") or "") if isinstance(proposal, Mapping) else ""
    response: dict[str, Any] = {
        "project_id": ctx.project_id,
        "chapter_id": chapter_id,
        "status": "staged" if proposal_id else "unmatched",
        "scope": active,
        **result,
    }
    if proposal_id:
        link = proposal_link(proposal_id)
        if link:
            response["link"] = link
    return response
