"""Chapter and semantic refactor HTTP routes."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException

from ...bootstrap.runtime import current_runtime
from ...http.errors import blueprint_http_error, story_http_error, workflow_http_error
from ...http.story_json_budget import StoryRecordBudgetRoute
from ...project_context import context_for_runtime, existing_context_for_runtime, notes_dir_for_runtime
from ...story_documents import ChapterDocumentAdapter
from ...story_semantics import (
    analyze_story_document,
    apply_refactor,
    find_story_references,
    preview_refactor,
)
from ...story_state import StoryStateError
from ...story_blueprint_rules import BlueprintCursorStale, BlueprintValidationError
from ...story_chapter_workflow import BUDGET_BYTES, ChapterWorkflowService, ChapterWorkflowNotFound
from ...story_continuity_service import ChapterSettlementService, SettlementError
from ...story_seam_review import SeamReviewError, get_latest_seam_review, run_seam_review
from ...story_blind_reader import BlindReaderError, get_latest_blind_reader, run_blind_reader_review
from ...utils import get_note_content
from ...author_chapter_status import change_author_chapter_status
from ...story_material_operations import get_operation
from ...story_model_call import ModelCallError, call_configured_model_text

logger = logging.getLogger(__name__)

CHAPTER_SUMMARY_MAX_CHARS = 500

api_router = APIRouter()


class ChapterWorkflowRoute(StoryRecordBudgetRoute):
    """章成果投影是投影，不是详情：64 KiB 响应上限，写入预算沿用同一 owner。"""

    max_response_bytes = BUDGET_BYTES


def get_project_context(project_id: str | None = None):
    """Resolve a project context through the active app runtime."""

    return existing_context_for_runtime(current_runtime(), project_id)


def get_project_notes_dir(project_id: str | None = None, *, create: bool = False) -> str:
    """Resolve notes only for a known project in the active runtime."""

    return notes_dir_for_runtime(current_runtime(), project_id, create=create)


def get_chapter_adapter(project_id: str | None = None) -> ChapterDocumentAdapter:
    """Bind chapter metadata to the active project's current notes root."""

    context = get_project_context(project_id)
    notes_dir = get_project_notes_dir(project_id, create=True)
    return ChapterDocumentAdapter(notes_dir, context.story_store)


async def get_story_chapter_workflow(
    chapter_id: str,
    limit: int = 20,
    cursor: str | None = None,
    project_id: str | None = None,
):
    """本章有界成果投影（B08）：只读，别的 owner 的正文一概不抓。"""

    try:
        store = get_project_context(project_id).story_store
        return ChapterWorkflowService(store).page(chapter_id, limit=limit, cursor=cursor)
    except ChapterWorkflowNotFound as exc:
        raise blueprint_http_error(exc) from exc
    except (BlueprintValidationError, BlueprintCursorStale, StoryStateError) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.get("/story/chapters", tags=["Story"])
async def list_story_chapters(
    status: str | None = None,
    project_id: str | None = None,
    activity_days: int | None = None,
    timezone_offset_minutes: int = 0,
    order: Literal['updated', 'manuscript'] = 'updated',
):
    try:
        if activity_days is not None and not 1 <= activity_days <= 371:
            raise HTTPException(status_code=422, detail="activity_days must be between 1 and 371")
        if not -720 <= timezone_offset_minutes <= 840:
            raise HTTPException(status_code=422, detail="timezone_offset_minutes is outside the supported range")
        adapter = get_chapter_adapter(project_id)
        chapters = adapter.store.chapter_sequence(status=status) if order == "manuscript" else adapter.list(status=status)
        result = {"chapters": chapters}
        if activity_days is not None:
            result["activity"] = get_project_context(project_id).story_store.chapter_activity(
                days=activity_days,
                timezone_offset_minutes=timezone_offset_minutes,
            )
        return result
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/drafts/promote", tags=["Story"])
async def promote_story_draft(data: dict, project_id: str | None = None):
    """Promote an existing Markdown draft without copying its document."""
    try:
        note_path = str(data.get("note_path") or "").strip()
        if not note_path:
            raise StoryStateError("note_path is required")
        adapter = get_chapter_adapter(project_id)
        existing = next((item for item in adapter.list() if item.get("note_path") == note_path), None)
        if existing is not None:
            return adapter.get(existing["id"], include_content=True)
        notes_root = get_project_notes_dir(project_id, create=True)
        content = data.get("content")
        if content is None:
            content = get_note_content(notes_root, note_path) or ""
        return adapter.create(
            note_path=note_path,
            title=str(data.get("title") or Path(note_path).stem),
            content=str(content),
            status=str(data.get("status") or "drafting"),
            operation_id=data.get("operation_id"),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/chapters", tags=["Story"])
async def create_story_chapter(data: dict, project_id: str | None = None):
    try:
        return get_chapter_adapter(project_id).create(
            note_path=data.get("note_path", data.get("path", "")),
            title=data.get("title"),
            content=data.get("content"),
            status=data.get("status", "planned"),
            pov_entity_id=data.get("pov_entity_id"),
            participant_entity_ids=data.get("participant_entity_ids", []),
            contract=data.get("contract", {}),
            author=data.get("author", "author"),
            operation_id=data.get("operation_id"),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/chapters/{chapter_id}", tags=["Story"])
async def get_story_chapter(chapter_id: str, project_id: str | None = None):
    try:
        chapter = get_chapter_adapter(project_id).get(chapter_id)
        if chapter is None:
            raise HTTPException(status_code=404, detail="chapter not found")
        return chapter
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/chapters/{chapter_id}/revisions", tags=["Story"])
async def list_story_chapter_revisions(chapter_id: str, project_id: str | None = None):
    try:
        return {
            "revisions": get_project_context(project_id).story_store.list_chapter_revisions(
                chapter_id
            )
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/chapters/{chapter_id}/revisions/{revision_id}", tags=["Story"])
async def get_story_chapter_revision(
    chapter_id: str,
    revision_id: str,
    project_id: str | None = None,
):
    try:
        return {
            "revision": get_project_context(project_id).story_store.get_chapter_revision(
                chapter_id, revision_id
            )
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/chapters/{chapter_id}/word-target", tags=["Story"])
async def get_chapter_word_target(chapter_id: str, project_id: str | None = None):
    try:
        store = get_project_context(project_id).story_store
        if store.get_chapter(chapter_id) is None:
            raise StoryStateError("chapter not found")
        return {"chapter_id": chapter_id, "target": store.get_chapter_word_target(chapter_id)}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.put("/story/chapters/{chapter_id}/word-target", tags=["Story"])
async def put_chapter_word_target(chapter_id: str, data: dict, project_id: str | None = None):
    try:
        store = get_project_context(project_id).story_store
        if store.get_chapter(chapter_id) is None:
            raise StoryStateError("chapter not found")
        raw = data.get("words")
        if raw is not None and (isinstance(raw, bool) or not isinstance(raw, int)):
            raise StoryStateError("words must be an integer or null")
        target = store.set_chapter_word_target(chapter_id, words=raw)
        return {"chapter_id": chapter_id, "target": target}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@api_router.post("/story/chapters/{chapter_id}/author-status", tags=["Story"])
async def set_author_chapter_status(chapter_id: str, data: dict, project_id: str | None = None):
    try:
        return change_author_chapter_status(get_chapter_adapter(project_id), chapter_id, data)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/chapters/{chapter_id}/author-status/{operation_id}", tags=["Story"])
async def read_author_chapter_status_operation(chapter_id: str, operation_id: str, project_id: str | None = None):
    try:
        receipt = get_operation(get_project_context(project_id).story_store, operation_id)
        if not receipt or receipt["kind"] != "author_chapter_status" or receipt["result"].get("chapter_id") != chapter_id:
            raise HTTPException(status_code=404, detail="chapter status operation not found")
        return {"status": receipt["status"], "result": receipt["result"]}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/chapters/{chapter_id}", tags=["Story"])
async def update_story_chapter(
    chapter_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        if "content" in data and not data.get("expected_revision_id") and not data.get(
            "expected_updated_at"
        ):
            # A chapter write without a version is how a stale editor silently
            # replaces someone else's text. The Agent tool already requires this;
            # the HTTP entry was the weaker of the two.
            raise HTTPException(
                status_code=400,
                detail={
                    'code': 'revision_precondition_required',
                    'message': 'expected_revision_id is required when writing chapter content',
                },
            )
        changes = {
            field: data[field]
            for field in (
                "title",
                "status",
                "pov_entity_id",
                "participant_entity_ids",
                "contract",
            )
            if field in data
        }
        if "contract" in changes and isinstance(changes["contract"], dict) and "summary" in changes["contract"]:
            raw_summary = changes["contract"]["summary"]
            if raw_summary is not None:
                if not isinstance(raw_summary, str):
                    raise HTTPException(
                        status_code=422,
                        detail={"code": "summary_invalid", "message": "章节摘要必须是字符串。"},
                    )
                trimmed = raw_summary.strip()
                if len(trimmed) > CHAPTER_SUMMARY_MAX_CHARS:
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "code": "summary_too_long",
                            "message": f"章节摘要不能超过 {CHAPTER_SUMMARY_MAX_CHARS} 字（当前 {len(trimmed)} 字）。",
                        },
                    )
                changes["contract"] = {**changes["contract"], "summary": trimmed}
        chapter = get_chapter_adapter(project_id).update(
            chapter_id,
            expected_revision_id=data.get("expected_revision_id"),
            expected_updated_at=data.get("expected_updated_at"),
            content=data.get("content"),
            content_supplied="content" in data,
            author=data.get("author", "author"),
            operation_id=data.get("operation_id"),
            **changes,
        )
        if chapter is None:
            raise HTTPException(status_code=404, detail="chapter not found")
        if "content" in data and str(data.get("content") or "").strip():
            try:
                context = get_project_context(project_id)
                notes_dir = get_project_notes_dir(project_id, create=False)
                ChapterSettlementService(context.story_store, notes_root=notes_dir).record_pending_settlement(
                    chapter_id,
                    chapter_revision_id=str(chapter.get("current_revision_id") or ""),
                )
            except Exception:
                # Best-effort marker only: never block or fail a committed chapter write.
                logger.warning("Chapter updated via HTTP but pending settlement marking failed", exc_info=True)
        return chapter
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


def _build_chapter_summary_prompt(context, chapter: dict, chapter_id: str) -> tuple[str, str]:
    body = str(chapter.get("content") or "").strip()
    contract = chapter.get("contract") if isinstance(chapter.get("contract"), dict) else {}
    goals_text = "；".join(
        str(g.get("text") or "").strip()
        for g in (contract.get("goals") or [])
        if isinstance(g, dict) and str(g.get("text") or "").strip()
    )
    pov_id = chapter.get("pov_entity_id")
    pov_name = ""
    if pov_id:
        entity = context.story_store.get_entity(str(pov_id))
        pov_name = str(entity.get("name") or pov_id) if entity else str(pov_id)
    events = [
        str(ev.get("title") or "").strip()
        for ev in context.story_store.list_events()
        if str(ev.get("chapter_id") or "") == chapter_id and str(ev.get("title") or "").strip()
    ][:12]
    user_prompt = (
        f"章节标题：{chapter.get('title') or chapter_id}\n"
        + (f"视角人物：{pov_name}\n" if pov_name else "")
        + (f"章节目标：{goals_text}\n" if goals_text else "")
        + (f"关联事件：{'、'.join(events)}\n" if events else "")
        + f"\n正文内容：\n{body[:12000]}"
    )
    system_prompt = (
        "你是小说编辑助手。请根据提供的章节正文，用简洁客观的第三人称中文写出 150-320 字的事实摘要，"
        "涵盖：本章发生了什么、主要人物状态或关系变化、推进或遗留的伏笔。"
        "只输出摘要正文，不要添加标题、引号或多余说明，也不要编造原文未出现的剧情。"
    )
    return system_prompt, user_prompt


@api_router.post("/story/chapters/summary/propose-batch", tags=["Story"])
async def propose_story_chapter_summaries_batch(
    data: dict | None = None,
    project_id: str | None = None,
):
    """Generate staged, read-only summary drafts for multiple chapters (default: missing only)."""
    try:
        payload = data if isinstance(data, dict) else {}
        only_missing = bool(payload.get("only_missing", True))
        raw_limit = payload.get("limit", 6)
        try:
            limit = max(1, min(12, int(raw_limit)))
        except (TypeError, ValueError):
            limit = 6
        requested_ids = payload.get("chapter_ids")
        target_id_set = (
            {str(cid).strip() for cid in requested_ids if str(cid).strip()}
            if isinstance(requested_ids, list) and requested_ids
            else None
        )

        context = get_project_context(project_id)
        adapter = get_chapter_adapter(project_id)
        rows = adapter.list() if hasattr(adapter, "list") else []
        all_chapters = []
        for row in rows:
            cid = str(row.get("id") or "")
            if not cid:
                continue
            if target_id_set is not None and cid not in target_id_set:
                continue
            full = adapter.get(cid, include_content=True)
            if full is not None:
                all_chapters.append(full)

        items: list[dict] = []
        proposed_count = 0
        skipped_count = 0
        failed_count = 0
        generated_so_far = 0
        provider_blocked = False

        for chapter in all_chapters:
            chapter_id = str(chapter.get("id") or "")
            if not chapter_id:
                continue
            if target_id_set is not None and chapter_id not in target_id_set:
                continue
            title = str(chapter.get("title") or chapter_id)
            contract = chapter.get("contract") if isinstance(chapter.get("contract"), dict) else {}
            existing_summary = str(contract.get("summary") or "").strip()
            if only_missing and existing_summary:
                skipped_count += 1
                items.append({
                    "chapter_id": chapter_id,
                    "title": title,
                    "revision_id": chapter.get("current_revision_id"),
                    "status": "skipped",
                    "reason": "already_has_summary",
                })
                continue
            body = str(chapter.get("content") or "").strip()
            if not body:
                skipped_count += 1
                items.append({
                    "chapter_id": chapter_id,
                    "title": title,
                    "revision_id": chapter.get("current_revision_id"),
                    "status": "skipped",
                    "reason": "chapter_content_empty",
                })
                continue
            if generated_so_far >= limit:
                skipped_count += 1
                items.append({
                    "chapter_id": chapter_id,
                    "title": title,
                    "revision_id": chapter.get("current_revision_id"),
                    "status": "skipped",
                    "reason": "batch_limit_reached",
                })
                continue
            if provider_blocked:
                failed_count += 1
                items.append({
                    "chapter_id": chapter_id,
                    "title": title,
                    "revision_id": chapter.get("current_revision_id"),
                    "status": "failed",
                    "code": "provider_unavailable",
                    "message": "模型服务不可用，已停止本批后续章节。",
                })
                continue

            generated_so_far += 1
            body_truncated = len(body) > 12000
            system_prompt, user_prompt = _build_chapter_summary_prompt(context, chapter, chapter_id)
            try:
                result = await asyncio.to_thread(
                    call_configured_model_text,
                    context.story_store,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=0.2,
                    max_tokens=600,
                )
                draft = result["text"].strip()
                proposed_count += 1
                items.append({
                    "chapter_id": chapter_id,
                    "title": title,
                    "revision_id": chapter.get("current_revision_id"),
                    "contract": contract,
                    "status": "proposed",
                    "summary_draft": draft,
                    "model": result["model"],
                    "provider": result["provider"],
                    "char_count": len(draft),
                    "body_truncated": body_truncated,
                })
            except ModelCallError as exc:
                failed_count += 1
                if exc.code == "provider_unavailable":
                    provider_blocked = True
                items.append({
                    "chapter_id": chapter_id,
                    "title": title,
                    "revision_id": chapter.get("current_revision_id"),
                    "status": "failed",
                    "code": exc.code,
                    "message": exc.message,
                })

        return {
            "items": items,
            "total_proposed": proposed_count,
            "total_skipped": skipped_count,
            "total_failed": failed_count,
            "limit": limit,
            "staged": True,
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/chapters/{chapter_id}/summary/propose", tags=["Story"])
async def propose_story_chapter_summary(
    chapter_id: str,
    data: dict | None = None,
    project_id: str | None = None,
):
    """Generate a staged, read-only chapter summary draft via the configured model."""
    try:
        context = get_project_context(project_id)
        chapter = get_chapter_adapter(project_id).get(chapter_id, include_content=True)
        if chapter is None:
            raise HTTPException(status_code=404, detail="chapter not found")
        body = str(chapter.get("content") or "").strip()
        if not body:
            raise HTTPException(
                status_code=400,
                detail={"code": "chapter_content_empty", "message": "本章正文为空，无法起草摘要。"},
            )
        system_prompt, user_prompt = _build_chapter_summary_prompt(context, chapter, chapter_id)
        result = await asyncio.to_thread(
            call_configured_model_text,
            context.story_store,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.2,
            max_tokens=600,
        )
        draft = result["text"].strip()
        return {
            "chapter_id": chapter_id,
            "revision_id": chapter.get("current_revision_id"),
            "summary_draft": draft,
            "model": result["model"],
            "provider": result["provider"],
            "char_count": len(draft),
            "staged": True,
        }
    except ModelCallError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/chapters/{chapter_id}/semantic", tags=["Story"])
async def analyze_story_chapter_semantics(
    chapter_id: str,
    project_id: str | None = None,
):
    try:
        context = get_project_context(project_id)
        chapter = get_chapter_adapter(project_id).get(chapter_id)
        if chapter is None:
            raise HTTPException(status_code=404, detail="chapter not found")
        latest_commit = context.story_store.list_commits(limit=1)
        return analyze_story_document(
            context.story_store,
            chapter_id,
            chapter.get("content", ""),
            document_revision=chapter.get("current_revision_id"),
            canon_commit_id=latest_commit[0]["id"] if latest_commit else "",
        )
    except HTTPException:
        raise
    except StoryStateError as exc:
        if str(exc).startswith("project not found:"):
            raise HTTPException(status_code=404, detail="project not found") from exc
        raise story_http_error(exc) from exc
    except ValueError as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/semantic/refactor/preview", tags=["Story"])
async def preview_story_semantic_refactor(data: dict, project_id: str | None = None):
    try:
        context = get_project_context(project_id)
        chapter_id = str(data.get("chapter_id") or "").strip()
        chapter = get_chapter_adapter(project_id).get(chapter_id)
        if chapter is None:
            raise HTTPException(status_code=404, detail="chapter not found")
        return preview_refactor(
            context.story_store,
            chapter_id,
            data.get("text", chapter.get("content", "")),
            entity_id=data.get("entity_id", ""),
            replacement=data.get("replacement", ""),
        )
    except HTTPException:
        raise
    except StoryStateError as exc:
        if str(exc).startswith("project not found:"):
            raise HTTPException(status_code=404, detail="project not found") from exc
        raise story_http_error(exc) from exc
    except ValueError as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/semantic/refactor/apply", tags=["Story Control"])
async def apply_story_semantic_refactor(data: dict, project_id: str | None = None):
    try:
        context = get_project_context(project_id)
        chapter_id = str(data.get("chapter_id") or "").strip()
        return apply_refactor(
            context.story_store,
            get_chapter_adapter(project_id),
            chapter_id,
            entity_id=data.get("entity_id", ""),
            replacement=data.get("replacement", ""),
            expected_revision_id=data.get("expected_revision_id"),
            expected_input_fingerprint=data.get("input_fingerprint", ""),
        )
    except HTTPException:
        raise
    except StoryStateError as exc:
        if str(exc).startswith("project not found:") or str(exc) == "chapter not found":
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        raise story_http_error(exc) from exc
    except ValueError as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/semantic/references", tags=["Story"])
async def find_story_semantic_references(
    entity_id: str = "",
    limit: int = 200,
    project_id: str | None = None,
):
    try:
        return {
            "references": find_story_references(
                get_project_context(project_id).story_store,
                entity_id,
                limit=limit,
                notes_root=get_project_notes_dir(project_id, create=True),
            )
        }
    except StoryStateError as exc:
        if str(exc).startswith("project not found:"):
            raise HTTPException(status_code=404, detail="project not found") from exc
        raise workflow_http_error(exc) from exc
    except ValueError as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/chapters/settlements/batch", tags=["Story"])
async def run_story_chapter_settlements_batch(
    data: dict | None = None,
    project_id: str | None = None,
):
    """Run chapter continuity settlements across chapters sequentially (default: missing/stale only)."""
    try:
        payload = data if isinstance(data, dict) else {}
        only_missing = bool(payload.get("only_missing", True))
        raw_limit = payload.get("limit", 6)
        raw_ids = payload.get("chapter_ids")
        chapter_ids = (
            [str(cid).strip() for cid in raw_ids if str(cid).strip()]
            if isinstance(raw_ids, list) and raw_ids
            else None
        )
        context = get_project_context(project_id)
        notes_dir = get_project_notes_dir(project_id, create=True)
        service = ChapterSettlementService(context.story_store, notes_root=notes_dir)
        return await asyncio.to_thread(
            service.run_settlements_batch,
            chapter_ids=chapter_ids,
            only_missing=only_missing,
            limit=raw_limit,
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/chapters/{chapter_id}/settlement", tags=["Story"])
async def get_story_chapter_settlement(
    chapter_id: str,
    limit: int = 20,
    project_id: str | None = None,
):
    try:
        context = get_project_context(project_id)
        if context.story_store.get_chapter(chapter_id) is None:
            raise HTTPException(status_code=404, detail="chapter not found")
        notes_dir = get_project_notes_dir(project_id, create=False)
        service = ChapterSettlementService(context.story_store, notes_root=notes_dir)
        effective = service.get_effective_settlement(chapter_id)
        if effective and (proposal := service.canon_proposal_status(effective)):
            effective["canon_proposal"] = proposal
        return {
            "project_id": context.story_store.project_id,
            "chapter_id": chapter_id,
            "effective_settlement": effective,
            "latest_settlement": service.get_latest_settlement(chapter_id),
            "history": service.list_settlements(chapter_id, limit=limit),
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/chapters/{chapter_id}/settlement/run", tags=["Story"])
async def run_story_chapter_settlement(
    chapter_id: str,
    project_id: str | None = None,
):
    try:
        context = get_project_context(project_id)
        notes_dir = get_project_notes_dir(project_id, create=True)
        service = ChapterSettlementService(context.story_store, notes_root=notes_dir)
        settlement = await asyncio.to_thread(service.run_chapter_settlement, chapter_id)
        return {
            "project_id": context.story_store.project_id,
            "chapter_id": chapter_id,
            "settlement": settlement,
        }
    except SettlementError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message, "settlement": exc.record},
        ) from exc
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.put("/story/chapters/{chapter_id}/settlement", tags=["Story"])
async def save_story_chapter_author_settlement(
    chapter_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        context = get_project_context(project_id)
        notes_dir = get_project_notes_dir(project_id, create=False)
        service = ChapterSettlementService(context.story_store, notes_root=notes_dir)
        settlement = service.save_author_settlement(chapter_id, data)
        return {
            "project_id": context.story_store.project_id,
            "chapter_id": chapter_id,
            "settlement": settlement,
        }
    except SettlementError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message, "settlement": exc.record},
        ) from exc
    except BlueprintValidationError as exc:
        raise blueprint_http_error(exc) from exc
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/chapters/{chapter_id}/settlement/propose-canon", tags=["Story"])
async def propose_story_chapter_settlement_canon(
    chapter_id: str,
    data: dict | None = None,
    project_id: str | None = None,
):
    """Stage a reviewable canon proposal from a fresh settlement; never commits canon."""
    try:
        payload = data if isinstance(data, dict) else {}
        raw_settlement_id = payload.get("settlement_id")
        settlement_id = (
            str(raw_settlement_id).strip() if isinstance(raw_settlement_id, str) and raw_settlement_id.strip() else None
        )
        context = get_project_context(project_id)
        notes_dir = get_project_notes_dir(project_id, create=False)
        service = ChapterSettlementService(context.story_store, notes_root=notes_dir)
        result = await asyncio.to_thread(
            service.propose_canon_updates_from_settlement,
            chapter_id,
            settlement_id=settlement_id,
        )
        proposal = result.get("proposal")
        proposal_id = proposal.get("proposal_id") if isinstance(proposal, dict) else None
        link = (
            f"yanxu://version/proposals?proposal={proposal_id}"
            if proposal_id
            else None
        )
        return {
            "project_id": context.story_store.project_id,
            "chapter_id": chapter_id,
            **result,
            **({"link": link} if link else {}),
        }
    except SettlementError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message, "settlement": exc.record},
        ) from exc
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/chapters/{chapter_id}/seam-review", tags=["Story"])
async def run_story_chapter_seam_review(
    chapter_id: str,
    data: dict | None = None,
    project_id: str | None = None,
):
    """Run an LLM chapter seam review against the predecessor chapter boundary."""
    try:
        payload = data if isinstance(data, dict) else {}
        raw_prev = payload.get("prev_chapter_id")
        prev_chapter_id = str(raw_prev).strip() if isinstance(raw_prev, str) and raw_prev.strip() else None
        context = get_project_context(project_id)
        notes_dir = get_project_notes_dir(project_id, create=True)
        result = await asyncio.to_thread(
            run_seam_review,
            context.story_store,
            notes_dir,
            chapter_id=chapter_id,
            prev_chapter_id=prev_chapter_id,
        )
        return {"project_id": context.story_store.project_id, **result}
    except SeamReviewError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/chapters/{chapter_id}/blind-reader", tags=["Story"])
async def run_story_chapter_blind_reader(
    chapter_id: str,
    data: dict | None = None,
    project_id: str | None = None,
):
    """Run a 5-channel blind-reader review over strictly reader-scoped prose."""
    try:
        payload = data if isinstance(data, dict) else {}
        persona = payload.get("persona", "general_first_reader")
        custom_note = payload.get("custom_persona_note")
        window_chapters = payload.get("window_chapters", 3)
        context = get_project_context(project_id)
        notes_dir = get_project_notes_dir(project_id, create=False)
        result = await asyncio.to_thread(
            run_blind_reader_review,
            context.story_store,
            notes_dir,
            chapter_id=chapter_id,
            persona=persona,
            custom_persona_note=custom_note,
            window_chapters=window_chapters,
        )
        return {"project_id": context.story_store.project_id, **result}
    except BlindReaderError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/chapters/{chapter_id}/blind-reader/latest", tags=["Story"])
async def get_latest_story_chapter_blind_reader(
    chapter_id: str,
    project_id: str | None = None,
):
    """Return the latest persisted blind-reader audit for a chapter (null if never run)."""
    try:
        context = get_project_context(project_id)
        if context.story_store.get_chapter(chapter_id) is None:
            raise HTTPException(status_code=404, detail="chapter not found")
        notes_dir = get_project_notes_dir(project_id, create=False)
        blind_reader = await asyncio.to_thread(
            get_latest_blind_reader,
            context.story_store,
            notes_dir,
            chapter_id=chapter_id,
        )
        return {
            "project_id": context.story_store.project_id,
            "chapter_id": chapter_id,
            "blind_reader": blind_reader,
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/chapters/{chapter_id}/seam-review/latest", tags=["Story"])
async def get_latest_story_chapter_seam_review(
    chapter_id: str,
    project_id: str | None = None,
    prev_chapter_id: str | None = None,
):
    """Return the latest check for a chapter or the requested chapter pair."""
    try:
        context = get_project_context(project_id)
        if context.story_store.get_chapter(chapter_id) is None:
            raise HTTPException(status_code=404, detail="chapter not found")
        notes_dir = get_project_notes_dir(project_id, create=False)
        seam_review = get_latest_seam_review(
            context.story_store,
            notes_dir,
            chapter_id=chapter_id,
            prev_chapter_id=prev_chapter_id,
        )
        return {
            "project_id": context.story_store.project_id,
            "chapter_id": chapter_id,
            "seam_review": seam_review,
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


# 投影用 64 KiB 上限：共享同一个预算 owner，只换参数。注册放在文件末尾，
# 让路由顺序与阅读顺序一致（结构性守卫逐条列出这个列表）。
api_router.add_api_route(
    "/story/chapters/{chapter_id}/workflow",
    get_story_chapter_workflow,
    methods=["GET"],
    route_class_override=ChapterWorkflowRoute,
    name="get_story_chapter_workflow",
    tags=["Story"],
)
