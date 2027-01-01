"""Blueprint HTTP routes — 明确项目上下文、白名单请求体、稳定错误映射。

Design notes that matter for the contract:

* **Every request carries ``project_id`` explicitly.** Nothing is inferred from a
  cookie or a "current project", so a late response can never be applied to a
  project the caller did not name.
* **Request bodies are ``extra="forbid"`` models.** There is no field through which
  a caller could ask for a provider, a tool or a permission — those are server
  decisions, and silently ignoring such a field is how a client starts believing it
  influences them.
* **Budgets reuse the one owner** (``story_json_budget.StoryRecordBudgetRoute``):
  blueprint details/writes run at 320 KiB and the chapter directory at 64 KiB, both
  as subclasses of the same route class. The shared 512 KiB backstop is unchanged,
  so a blueprint write whose receipt blows past the cap still answers
  ``outcome_unknown`` instead of a fake success.
* No business SQL here: this module only validates shape, resolves the project
  store and maps errors.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from ...bootstrap.runtime import current_runtime
from ...http.errors import blueprint_http_error
from ...http.story_json_budget import (
    BLUEPRINT_DIRECTORY_BYTES,
    BLUEPRINT_JSON_BYTES,
    StoryRecordBudgetRoute,
)
from ...project_context import (
    context_for_runtime,
    existing_context_for_runtime,
    notes_dir_for_runtime,
)
from ...story_blueprint_rules import REFERENCE_COUNT_MAX, BlueprintCursorStale, BlueprintValidationError
from ...story_blueprint_service import (
    BlueprintConflict,
    BlueprintNotFound,
    BlueprintService,
)
from ...story_state import StoryRevisionError, StoryStateError


class BlueprintDetailRoute(StoryRecordBudgetRoute):
    """320 KiB both ways: a blueprint detail or write receipt, never a manuscript."""

    max_request_bytes = BLUEPRINT_JSON_BYTES
    max_response_bytes = BLUEPRINT_JSON_BYTES


class BlueprintDirectoryRoute(StoryRecordBudgetRoute):
    """The chapter directory is a projection, so its response cap is 64 KiB."""

    max_request_bytes = BLUEPRINT_JSON_BYTES
    max_response_bytes = BLUEPRINT_DIRECTORY_BYTES


api_router = APIRouter(prefix="/story/blueprints", route_class=BlueprintDetailRoute, tags=["Blueprint"])


def get_project_context(project_id: str | None = None):
    """Resolve a project context through the active app runtime."""

    return existing_context_for_runtime(current_runtime(), project_id)


def get_blueprint_service(project_id: str | None = None) -> BlueprintService:
    return get_project_context(project_id).story_store.blueprint_service()


class _Body(BaseModel):
    """Refuse unknown fields outright instead of quietly dropping them."""

    model_config = ConfigDict(extra="forbid")


class SaveDraftBody(_Body):
    scope_key: str
    content: dict[str, Any]
    base_content_hash: str | None = None
    base_adopted_revision_id: str | None = None
    base_book_revision_id: str | None = None
    operation_id: str
    draft_id: str | None = None
    expected_draft_revision: int | None = None


class EditDraftBody(_Body):
    content: dict[str, Any]
    expected_draft_revision: int
    operation_id: str


class RejectDraftBody(_Body):
    expected_draft_revision: int
    operation_id: str


class AdoptBody(_Body):
    draft_id: str
    expected_draft_revision: int
    expected_current_hash: str
    expected_adopted_revision_id: str | None = None
    operation_id: str


class RestoreBody(_Body):
    revision_id: str
    expected_current_hash: str
    expected_adopted_revision_id: str | None = None
    operation_id: str


class ProposalFromSourceBody(_Body):
    target_ref: dict[str, Any]
    source_kind: str
    source_id: str
    source_hash: str
    operation_id: str


class StylePreviewBody(_Body):
    style_profile: dict[str, Any] | None = None
    style_requirements: str = ""
    scene_type: str = "general"
    viewer_name: str = ""
    temporary_override: str = ""
    forbidden_proper_nouns: list[str] = []
    onstage_entity_ids: list[str] = Field(default_factory=list, max_length=REFERENCE_COUNT_MAX + 1)


class ImportAnalysisBody(_Body):
    source_path: str = ""
    markdown_text: str = ""


class BranchGraphRef(_Body):
    graph_id: str
    revision: int
    route_id: str
    node_ids: list[str]


class BranchKeepBody(_Body):
    branch_id: str
    keep: bool = True


class BranchSandboxBody(_Body):
    graph_ref: BranchGraphRef | None = None
    prompt_hint: str = ""
    custom_scenarios: list[str] | None = None
    mode: Literal["auto", "model", "template"] = "auto"


class BranchAdoptBody(_Body):
    branch_id: str
    operation_id: str
    beats_mode: Literal["append", "replace"] = "append"


@api_router.get("/character-voices")
async def character_voices(
    project_id: str | None = None, query: str = Query("", max_length=200),
    limit: int = Query(20, ge=1, le=30), offset: int = Query(0, ge=0),
):
    try:
        return get_blueprint_service(project_id).character_voices(query=query, limit=limit, offset=offset)
    except (StoryStateError, StoryRevisionError) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.get("/current")
async def blueprint_current(scope_key: str = Query(...), project_id: str | None = None):
    try:
        current = get_blueprint_service(project_id).current(scope_key)
        if current["scope"]["kind"] == "book":
            from ...story_creation_guidance import book_settings_available
            current["book_settings_available"] = book_settings_available(current["project_id"])
        return current
    except (
        BlueprintValidationError,
        BlueprintConflict,
        BlueprintNotFound,
        BlueprintCursorStale,
        StoryStateError,
        StoryRevisionError,
    ) as exc:
        raise blueprint_http_error(exc) from exc


async def blueprint_chapters(
    limit: int = Query(20, ge=1, le=50),
    cursor: str | None = None,
    project_id: str | None = None,
):
    try:
        return get_blueprint_service(project_id).chapters(limit=limit, cursor=cursor)
    except (
        BlueprintValidationError,
        BlueprintCursorStale,
        BlueprintConflict,
        StoryStateError,
    ) as exc:
        raise blueprint_http_error(exc) from exc


# 目录投影是 64 KiB 的投影，不是详情：同一个预算 owner，只换参数。装饰器形式不支持
# `route_class_override`，所以这里显式注册。
api_router.add_api_route(
    "/chapters",
    blueprint_chapters,
    methods=["GET"],
    route_class_override=BlueprintDirectoryRoute,
    name="blueprint_chapters",
)


@api_router.get("/outline")
async def blueprint_outline(
    limit: int = Query(20, ge=1, le=50),
    cursor: str | None = None,
    project_id: str | None = None,
):
    """Read-only book outline aggregated from the existing chapter blueprints."""

    try:
        return get_blueprint_service(project_id).outline(limit=limit, cursor=cursor)
    except (
        BlueprintValidationError,
        BlueprintCursorStale,
        BlueprintConflict,
        StoryStateError,
    ) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.get("/drafts")
async def blueprint_drafts(
    scope_key: str = Query(...),
    limit: int = Query(20, ge=1, le=50),
    cursor: str | None = None,
    project_id: str | None = None,
):
    try:
        return get_blueprint_service(project_id).drafts(scope_key, limit=limit, cursor=cursor)
    except (
        BlueprintValidationError,
        BlueprintCursorStale,
        BlueprintConflict,
        StoryStateError,
    ) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.get("/proposals")
async def blueprint_pending_proposals(
    limit: int = Query(50, ge=1, le=100),
    project_id: str | None = None,
    scope_key: str | None = None,
    draft_id: str | None = None,
):
    """版本页的提案收件箱，也可按全书、本章或指定提案定位。"""

    try:
        return get_blueprint_service(project_id).pending_proposals(
            limit=limit, scope_key=scope_key, draft_id=draft_id,
        )
    except (
        BlueprintValidationError,
        BlueprintCursorStale,
        BlueprintConflict,
        StoryStateError,
    ) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.post("/proposals/from-source")
async def blueprint_proposal_from_source(
    body: ProposalFromSourceBody,
    project_id: str | None = None,
):
    """Convert a selected server-side result into a pending blueprint proposal."""

    try:
        return get_blueprint_service(project_id).proposal_from_source(
            target_ref=body.target_ref,
            source_kind=body.source_kind,
            source_id=body.source_id,
            source_hash=body.source_hash,
            operation_id=body.operation_id,
        )
    except (
        BlueprintValidationError,
        BlueprintConflict,
        BlueprintNotFound,
        StoryStateError,
        StoryRevisionError,
    ) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.get("/drafts/{draft_id}")
async def blueprint_draft(draft_id: str, project_id: str | None = None):
    try:
        return get_blueprint_service(project_id).draft(draft_id)
    except (BlueprintValidationError, BlueprintNotFound, StoryStateError) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.post("/drafts")
async def blueprint_save_draft(body: SaveDraftBody, project_id: str | None = None):
    try:
        return get_blueprint_service(project_id).save_draft(
            scope_key=body.scope_key,
            content=body.content,
            base_content_hash=body.base_content_hash,
            base_adopted_revision_id=body.base_adopted_revision_id,
            base_book_revision_id=body.base_book_revision_id,
            operation_id=body.operation_id,
            draft_id=body.draft_id,
            expected_draft_revision=body.expected_draft_revision,
        )
    except (
        BlueprintValidationError,
        BlueprintConflict,
        BlueprintNotFound,
        StoryStateError,
        StoryRevisionError,
    ) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.patch("/drafts/{draft_id}")
async def blueprint_edit_draft(draft_id: str, body: EditDraftBody, project_id: str | None = None):
    """编辑只允许改手工工作副本的正文；作用域由草稿本身决定，不由请求方重绑。"""

    try:
        service = get_blueprint_service(project_id)
        existing = service.draft(draft_id)
        return service.save_draft(
            scope_key=str(existing["scope_key"]),
            content=body.content,
            base_content_hash=str(existing.get("base_content_hash") or ""),
            base_adopted_revision_id=existing.get("base_adopted_revision_id"),
            base_book_revision_id=existing.get("base_book_revision_id"),
            operation_id=body.operation_id,
            draft_id=draft_id,
            expected_draft_revision=body.expected_draft_revision,
        )
    except (
        BlueprintValidationError,
        BlueprintConflict,
        BlueprintNotFound,
        StoryStateError,
        StoryRevisionError,
    ) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.post("/drafts/{draft_id}/reject")
async def blueprint_reject_draft(draft_id: str, body: RejectDraftBody, project_id: str | None = None):
    try:
        return get_blueprint_service(project_id).reject(
            draft_id=draft_id,
            expected_draft_revision=body.expected_draft_revision,
            operation_id=body.operation_id,
        )
    except (
        BlueprintValidationError,
        BlueprintConflict,
        BlueprintNotFound,
        StoryStateError,
    ) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.post("/adopt")
async def blueprint_adopt(body: AdoptBody, project_id: str | None = None):
    try:
        return get_blueprint_service(project_id).adopt(
            draft_id=body.draft_id,
            expected_draft_revision=body.expected_draft_revision,
            expected_current_hash=body.expected_current_hash,
            expected_adopted_revision_id=body.expected_adopted_revision_id,
            operation_id=body.operation_id,
        )
    except (
        BlueprintValidationError,
        BlueprintConflict,
        BlueprintNotFound,
        StoryStateError,
        StoryRevisionError,
    ) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.get("/history")
async def blueprint_history(
    scope_key: str = Query(...),
    limit: int = Query(20, ge=1, le=50),
    cursor: str | None = None,
    project_id: str | None = None,
):
    try:
        return get_blueprint_service(project_id).history(scope_key, limit=limit, cursor=cursor)
    except (
        BlueprintValidationError,
        BlueprintCursorStale,
        BlueprintConflict,
        StoryStateError,
    ) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.get("/history/{revision_id}")
async def blueprint_revision(revision_id: str, project_id: str | None = None):
    try:
        return get_blueprint_service(project_id).revision(revision_id)
    except (BlueprintValidationError, BlueprintNotFound, StoryStateError) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.post("/restore")
async def blueprint_restore(body: RestoreBody, project_id: str | None = None):
    try:
        return get_blueprint_service(project_id).restore(
            revision_id=body.revision_id,
            expected_current_hash=body.expected_current_hash,
            expected_adopted_revision_id=body.expected_adopted_revision_id,
            operation_id=body.operation_id,
        )
    except (
        BlueprintValidationError,
        BlueprintConflict,
        BlueprintNotFound,
        StoryStateError,
        StoryRevisionError,
    ) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.get("/cognition-gaps")
async def blueprint_cognition_gaps(
    chapter_id: str | None = None,
    entity_ids: str = "",
    position_id: str | None = None,
    project_id: str | None = None,
):
    """Compute read-only onstage character cognition asymmetry hints for blueprint/pre-write views."""

    try:
        store = get_project_context(project_id).story_store
        from ...story_cognition_hints import compute_onstage_cognition_gaps

        parsed_ids = [item.strip() for item in entity_ids.split(",") if item.strip()] if entity_ids else []
        return compute_onstage_cognition_gaps(
            store,
            chapter_id=chapter_id,
            onstage_entity_ids=parsed_ids,
            position_id=position_id,
        )
    except StoryStateError as exc:
        raise blueprint_http_error(exc) from exc


@api_router.post("/style-preview")
async def blueprint_style_preview(body: StylePreviewBody, project_id: str | None = None):
    """Compile scene-scoped style instructions deterministically for blueprint/chat preview."""

    try:
        store = get_project_context(project_id).story_store
        from ...story_blueprint_rules import normalize_style_profile
        from ...story_style_compiler import compile_style_rules, resolve_character_voices

        normalized_profile = (
            normalize_style_profile(body.style_profile)
            if body.style_profile is not None
            else None
        )
        book_payload: dict[str, Any] = {"style_requirements": body.style_requirements}
        if normalized_profile is not None:
            book_payload["style_profile"] = normalized_profile
        names, cards = resolve_character_voices(store, {"scope": "author"}, body.onstage_entity_ids)
        return compile_style_rules(
            book_payload,
            scene_type=body.scene_type,
            viewer_name=body.viewer_name,
            temporary_override=body.temporary_override,
            forbidden_proper_nouns=body.forbidden_proper_nouns,
            onstage_entity_ids=names,
            voice_cards=cards,
            entity_names=names,
        )
    except (BlueprintValidationError, StoryStateError) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.post("/import-analysis")
async def blueprint_import_analysis(body: ImportAnalysisBody, project_id: str | None = None):
    """Extract structural pacing skeleton and isolated proper nouns from an analysis note."""

    try:
        from pathlib import Path
        from ...story_analysis_import import extract_analysis_template

        context = get_project_context(project_id)
        notes_root = Path(context.notes_root).resolve()
        source_path = str(body.source_path or "").strip()
        markdown_text = str(body.markdown_text or "")
        if source_path:
            candidate = (notes_root / source_path).resolve()
            if not candidate.is_relative_to(notes_root) or candidate.is_dir():
                raise BlueprintValidationError("invalid_analysis_path", "拆书文件路径不合法或超出项目目录。")
            if not candidate.exists():
                raise BlueprintNotFound("analysis_not_found", f"未找到拆书文件：{source_path}")
            markdown_text = candidate.read_text(encoding="utf-8")
        elif not markdown_text.strip():
            raise BlueprintValidationError("analysis_empty", "请提供项目内拆书路径或拆书 Markdown 内容。")
        return extract_analysis_template(markdown_text, source_analysis_path=source_path)
    except (BlueprintValidationError, BlueprintNotFound, StoryStateError, OSError, UnicodeError) as exc:
        if isinstance(exc, (OSError, UnicodeError)):
            raise blueprint_http_error(BlueprintValidationError("analysis_read_failed", "无法读取拆书文件。")) from exc
        raise blueprint_http_error(exc) from exc


@api_router.get("/chapters/{chapter_id}/context-manifest")
async def blueprint_chapter_context_manifest(
    chapter_id: str,
    prompt_hint: str = "",
    project_id: str | None = None,
):
    """Assemble the pre-write read-only context manifest for a chapter."""

    try:
        from ...story_branch_sandbox import build_branch_context_manifest

        store = get_project_context(project_id).story_store
        return build_branch_context_manifest(store, chapter_id=chapter_id, prompt_hint=prompt_hint)
    except (BlueprintValidationError, BlueprintNotFound, StoryStateError) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.post("/chapters/{chapter_id}/branch-sandbox")
async def blueprint_branch_sandbox(
    chapter_id: str,
    body: BranchSandboxBody,
    project_id: str | None = None,
):
    """Generate 2-3 comparative What-If branches strictly in a read-only sandbox."""

    try:
        import asyncio
        from ...story_branch_sandbox import generate_read_only_branches
        from ...story_model_call import ModelCallError

        store = get_project_context(project_id).story_store
        notes_dir = notes_dir_for_runtime(current_runtime(), project_id, create=False)
        return await asyncio.to_thread(
            generate_read_only_branches,
            store,
            chapter_id=chapter_id,
            prompt_hint=body.prompt_hint,
            custom_scenarios=body.custom_scenarios,
            graph_ref=body.graph_ref.model_dump() if body.graph_ref else None,
            mode=body.mode,
            notes_root=notes_dir,
        )
    except ModelCallError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except (BlueprintValidationError, BlueprintNotFound, StoryStateError) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.get("/chapters/{chapter_id}/branch-sandbox/latest")
async def blueprint_branch_sandbox_latest(
    chapter_id: str,
    project_id: str | None = None,
):
    """Return the latest persisted read-only branch sandbox for a chapter."""

    try:
        from ...story_branch_sandbox import get_latest_branch_sandbox

        store = get_project_context(project_id).story_store
        notes_dir = notes_dir_for_runtime(current_runtime(), project_id, create=False)
        return {"sandbox": get_latest_branch_sandbox(store, chapter_id=chapter_id, notes_root=notes_dir)}
    except (BlueprintValidationError, BlueprintNotFound, StoryStateError) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.get("/chapters/{chapter_id}/branch-sandbox")
def blueprint_branch_history(chapter_id: str, project_id: str | None = None, cursor: str | None = None, limit: int = Query(10, ge=1, le=30)):
    from ...story_branch_sandbox import list_branch_sandboxes

    try:
        return list_branch_sandboxes(get_project_context(project_id).story_store, chapter_id=chapter_id, cursor=cursor, limit=limit)
    except (BlueprintNotFound, StoryStateError) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.get("/chapters/{chapter_id}/branch-sandbox/{sandbox_id}")
def blueprint_branch_round(chapter_id: str, sandbox_id: str, project_id: str | None = None):
    from ...story_branch_sandbox import get_branch_sandbox

    try:
        notes = notes_dir_for_runtime(current_runtime(), project_id, create=False)
        return get_branch_sandbox(get_project_context(project_id).story_store, chapter_id=chapter_id,
                                  sandbox_id=sandbox_id, notes_root=notes)
    except (BlueprintNotFound, StoryStateError) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.post("/chapters/{chapter_id}/branch-sandbox/{sandbox_id}/keep")
def blueprint_branch_keep(chapter_id: str, sandbox_id: str, body: BranchKeepBody, project_id: str | None = None):
    from ...story_branch_sandbox import keep_branch_option

    try:
        notes = notes_dir_for_runtime(current_runtime(), project_id, create=False)
        return keep_branch_option(get_project_context(project_id).story_store, chapter_id=chapter_id,
                                  sandbox_id=sandbox_id, branch_id=body.branch_id, keep=body.keep, notes_root=notes)
    except (BlueprintNotFound, StoryStateError) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.post("/chapters/{chapter_id}/branch-sandbox/{sandbox_id}/adopt")
async def blueprint_branch_sandbox_adopt(
    chapter_id: str,
    sandbox_id: str,
    body: BranchAdoptBody,
    project_id: str | None = None,
):
    """Convert one selected sandbox branch into a pending Blueprint Proposal."""

    try:
        from ...story_branch_sandbox import adopt_sandbox_branch

        store = get_project_context(project_id).story_store
        notes_dir = notes_dir_for_runtime(current_runtime(), project_id, create=False)
        return adopt_sandbox_branch(
            store,
            chapter_id=chapter_id,
            sandbox_id=sandbox_id,
            branch_id=body.branch_id,
            operation_id=body.operation_id,
            beats_mode=body.beats_mode,
            notes_root=notes_dir,
        )
    except (BlueprintValidationError, BlueprintConflict, BlueprintNotFound, StoryStateError) as exc:
        raise blueprint_http_error(exc) from exc


@api_router.get("/operations/{operation_id}")
async def blueprint_operation(operation_id: str, project_id: str | None = None):
    try:
        return get_blueprint_service(project_id).operation(operation_id)
    except (BlueprintValidationError, BlueprintNotFound, StoryStateError) as exc:
        raise blueprint_http_error(exc) from exc


__all__ = ["api_router", "BlueprintDetailRoute", "BlueprintDirectoryRoute"]
