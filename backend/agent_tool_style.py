"""Standalone scope-aware Style Engine Agent tools.

Exposes four focused tools without forcing the Agent to shuttle full book synopses:
* ``compile_scene_style`` — compile scene-scoped rules & contrast pairs on demand
* ``check_prose_style`` — deterministic clichés, reference leak, signal & metric check
* ``analyze_style_sample`` — extract objective cadence/dialogue profile from sample prose
* ``stage_style_profile`` — stage a partial style/isolation proposal for author review
"""

from __future__ import annotations

from typing import Any, Mapping

from .agent_links import blueprint_proposal_link
from .agent_tool_contracts import AgentToolContext, _agent_idempotency_key
from .agent_tool_outcomes import ToolArgsInvalid, ToolRejected
from .agent_tool_schemas import (
    AnalyzeStyleSampleArgs,
    CheckProseStyleArgs,
    CompileSceneStyleArgs,
    StageStyleProfileArgs,
)
from .agent_tool_scope import (
    _chapter_verdict,
    _record_verdict,
    tool_scope as _tool_scope,
)
from .story_blueprint_rules import BlueprintValidationError
from .story_blueprint_service import BlueprintConflict, BlueprintNotFound
from .story_canonical import canonical_hash
from .story_state import StoryStateError
from .story_style_compiler import (
    analyze_style_sample as compute_style_sample_analysis,
    chapter_voice_ids,
    check_prose_style as evaluate_prose_style,
    compile_style_rules,
    infer_scene_type_for_chapter,
    reader_disclosure_allows,
    resolve_character_voices,
)
from .utils import get_note_content


def _resolve_visible_chapter(
    ctx: AgentToolContext,
    active: Mapping[str, Any],
    chapter_id: str | None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if not chapter_id:
        return None, None
    chapter = ctx.store.get_chapter(chapter_id)
    if chapter is None:
        raise StoryStateError("chapter not found")
    blocked = _chapter_verdict(ctx, active, str(chapter_id))
    if blocked is not None:
        return None, blocked
    return chapter, None


def _chapter_blueprint_content(ctx: AgentToolContext, chapter_id: str | None) -> Mapping[str, Any]:
    if not chapter_id:
        return {}
    try:
        current = ctx.store.blueprint_service().current(f"chapter:{chapter_id}")
        content = current.get("content")
        return content if isinstance(content, Mapping) else {}
    except (BlueprintNotFound, BlueprintValidationError, StoryStateError):
        return {}


async def _compile_scene_style(ctx: AgentToolContext, args: CompileSceneStyleArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    chapter, blocked = _resolve_visible_chapter(ctx, active, args.chapter_id)
    if blocked is not None:
        return {"project_id": ctx.project_id, "scope": active, "withheld": [blocked]}

    book_current = ctx.store.blueprint_service().current("book")
    book_content = book_current.get("content") if isinstance(book_current.get("content"), Mapping) else {}
    ch_content = _chapter_blueprint_content(ctx, args.chapter_id)

    withheld: list[dict[str, Any]] = []
    viewer_id = str(active.get("viewer_entity_id") or (chapter or {}).get("pov_entity_id") or "").strip()
    onstage = chapter_voice_ids(ch_content)
    names, cards = resolve_character_voices(ctx.store, active, onstage, viewer_id=viewer_id)
    if viewer_id and viewer_id not in names:
        viewer_verdict = _record_verdict(ctx, active, "entity", viewer_id)
        if viewer_verdict is not None:
            withheld.append(viewer_verdict)

    resolved_scene = args.scene_type
    if resolved_scene == "auto":
        profile = book_content.get("style_profile") if isinstance(book_content.get("style_profile"), Mapping) else {}
        ch_override = ch_content.get("style_override") if isinstance(ch_content.get("style_override"), Mapping) else {}
        default_scene = str(
            ch_override.get("default_scene_type") or profile.get("default_scene_type") or "general"
        ).strip()
        resolved_scene = infer_scene_type_for_chapter(
            "",
            chapter_content=ch_content,
            default_scene="general" if default_scene == "auto" else default_scene,
        )

    compiled = compile_style_rules(
        book_content,
        chapter_content=ch_content,
        scene_type=resolved_scene,
        viewer_name=names.get(viewer_id, ""),
        voice_cards=cards,
        entity_names=names,
        temporary_override=args.temporary_override,
    )
    return {
        "project_id": ctx.project_id,
        "chapter_id": args.chapter_id,
        **compiled,
        "scope": active,
        "withheld": withheld,
    }


async def _check_prose_style(ctx: AgentToolContext, args: CheckProseStyleArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    chapter, blocked = _resolve_visible_chapter(ctx, active, args.chapter_id)
    if blocked is not None:
        return {"project_id": ctx.project_id, "scope": active, "withheld": [blocked]}

    body = args.content
    if body is None and chapter is not None:
        body = get_note_content(str(ctx.notes_root), str(chapter.get("note_path") or "")) or ""
    body_text = str(body or "")

    book_current = ctx.store.blueprint_service().current("book")
    book_content = book_current.get("content") if isinstance(book_current.get("content"), Mapping) else {}
    ch_content = _chapter_blueprint_content(ctx, args.chapter_id)

    withheld: list[dict[str, Any]] = []
    protected = list(args.protected_terms or ())
    if chapter is not None:
        candidate_ids = [
            *(chapter.get("participant_entity_ids") or ()),
            *([chapter.get("pov_entity_id")] if chapter.get("pov_entity_id") else []),
        ]
        for entity_id in candidate_ids:
            clean_id = str(entity_id or "").strip()
            if not clean_id:
                continue
            verdict = _record_verdict(ctx, active, "entity", clean_id)
            if verdict is not None:
                withheld.append(verdict)
                continue
            row = ctx.store.get_entity(clean_id)
            if (row and row.get("status") == "active" and row.get("name")
                    and reader_disclosure_allows(ctx.store, active, "entity", clean_id)):
                protected.append(str(row["name"]))

    report = evaluate_prose_style(
        body_text,
        book_content=book_content,
        chapter_content=ch_content,
        scene_type=args.scene_type,
        protected_terms=protected,
    )
    return {
        "project_id": ctx.project_id,
        "chapter_id": args.chapter_id,
        **report,
        "scope": active,
        "withheld": withheld,
    }


async def _analyze_style_sample(ctx: AgentToolContext, args: AnalyzeStyleSampleArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    chapter, blocked = _resolve_visible_chapter(ctx, active, args.chapter_id)
    if blocked is not None:
        return {"project_id": ctx.project_id, "scope": active, "withheld": [blocked]}

    text = args.sample_text
    if text is None and chapter is not None:
        text = get_note_content(str(ctx.notes_root), str(chapter.get("note_path") or "")) or ""
    analysis = compute_style_sample_analysis(str(text or ""))
    return {
        "project_id": ctx.project_id,
        "chapter_id": args.chapter_id,
        **analysis,
        "scope": active,
        "withheld": [],
    }


def _merge_mapping_patch(base: Mapping[str, Any] | None, patch: Mapping[str, Any]) -> dict[str, Any]:
    merged = dict(base or {})
    for key, value in patch.items():
        merged[key] = value
    return merged


async def _stage_style_profile(ctx: AgentToolContext, args: StageStyleProfileArgs) -> dict[str, Any]:
    if "_book_settings" in ctx.context_snapshot or "book_selection" in ctx.context_snapshot:
        raise ToolRejected("blueprint_scope_mismatch: 请在本轮全书蓝图提案中一并提交所选的文风改动。")
    service = ctx.store.blueprint_service()
    if args.chapter_style_override is not None:
        bound = str((ctx.context_snapshot or {}).get("chapter_id") or "").strip()
        target_ch = str(args.chapter_id or "").strip()
        if bound and target_ch != bound:
            raise ToolRejected("blueprint_scope_mismatch: 这个任务绑定的是另一章，不能暂存别的章节文风配置。")
        scope_key = f"chapter:{target_ch}"
        try:
            current = service.current(scope_key)
        except BlueprintNotFound as exc:
            raise ToolRejected(f"blueprint_not_found: {exc.message}") from exc
        except BlueprintValidationError as exc:
            raise ToolArgsInvalid(f"blueprint_scope_invalid: {exc.message}") from exc
        content = dict(current["content"])
        content["style_override"] = _merge_mapping_patch(
            content.get("style_override") if isinstance(content.get("style_override"), Mapping) else None,
            args.chapter_style_override,
        )
    else:
        scope_key = "book"
        current = service.current("book")
        content = dict(current["content"])
        if args.style_profile is not None:
            content["style_profile"] = _merge_mapping_patch(
                content.get("style_profile") if isinstance(content.get("style_profile"), Mapping) else None,
                args.style_profile,
            )
        if args.reference_isolation is not None:
            content["reference_isolation"] = _merge_mapping_patch(
                content.get("reference_isolation")
                if isinstance(content.get("reference_isolation"), Mapping)
                else None,
                args.reference_isolation,
            )
        if args.style_requirements is not None:
            content["style_requirements"] = args.style_requirements

    target_ref = dict(current["target_ref"])
    if args.expected_current_hash and args.expected_current_hash != target_ref["current_content_hash"]:
        raise ToolRejected("blueprint_conflict: 蓝图规划已被修改，请先读取最新状态后再暂存文风提案。")

    source = {
        "kind": "agent_tool_call",
        "id": str(ctx.tool_call_id or _agent_idempotency_key(ctx, "style_profile_proposal")),
        "hash": canonical_hash({"args": dict(getattr(args, "__dict__", {}) or {})}),
        "session_id": ctx.session_id,
    }
    operation_id = _agent_idempotency_key(ctx, "style_profile_proposal")
    try:
        result = service.stage_proposal(
            target_snapshot=target_ref,
            content=content,
            source=source,
            operation_id=operation_id,
        )
    except BlueprintValidationError as exc:
        raise ToolArgsInvalid(f"{exc.code}: {exc.message}") from exc
    except BlueprintConflict as exc:
        raise ToolRejected(f"{exc.code}: {exc.message}") from exc
    except BlueprintNotFound as exc:
        raise ToolRejected(f"blueprint_not_found: {exc.message}") from exc
    response = {"scope_key": scope_key, "proposal": result["proposal"]}
    link = blueprint_proposal_link(str(result["proposal"]["id"]))
    if link is not None:
        response["link"] = link
    return response
