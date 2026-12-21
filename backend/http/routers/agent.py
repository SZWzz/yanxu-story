"""Agent memory, session, artifact and event-stream HTTP routes."""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any, Mapping

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import ValidationError

from ...agent_contracts import (
    AgentAnswerFeedbackRequest,
    AgentArtifactApplyRequest,
    AgentArtifactReviseRequest,
    AgentAuthorizationRequest,
    AgentContextCompressionCancelRequest,
    AgentContextCompressionConfirmRequest,
    AgentContextCompressionCreateRequest,
    AgentInteractionRequest,
    AgentLayeredMemoryDeleteRequest,
    AgentLayeredMemoryRequest,
    AgentLayeredMemoryUpdateRequest,
    AgentLongTermMemoryRequest,
    AgentMemoryRevisionRequest,
    AgentMessageRequest,
    AgentSkillCatalogRequest,
    AgentOperationReconcileRequest,
    AgentSessionRequest,
    AgentSessionDeleteRequest,
    AgentSessionUpdateRequest,
    AgentSkillArchiveAttachmentRequest,
    AgentShortTermMemoryRequest,
    AgentTaskCreateRequest,
    AgentTaskActionRequest,
    AgentTaskBatchCreateRequest,
    AgentTaskBatchPauseRequest,
    AgentTaskBatchResumeRequest,
    AgentTaskDecisionEditRequest,
    AgentTaskSummaryCreateRequest,
    AgentTaskSummaryEditRequest,
    AgentTaskSessionLinkRequest,
    public_artifact,
)
from ...agent_diagnostics import AgentDiagnosticsService
from ...agent_runtime.harness_runtime import HarnessRuntimeMismatch
from ...agent_host import get_story_agent_service
from ...agent_memory import AgentMemoryConflict, AgentMemoryStore
from ...agent_memory_layers import (
    LayeredMemoryConflict,
    LayeredMemoryError,
    LayeredMemoryOverCapacity,
    account_memory_store,
    project_memory_store,
)
from ...agent_task_service import AgentTaskService
from ...agent_service import AgentContextPreviewConflict
from ...agent_skills import MAX_SKILL_ARCHIVE_BYTES, skill_archive_upload_path
from ...document_service import DocumentService
from ...agent_store import (
    AGENT_EVENT_RECOVERY_PROTOCOL_VERSION,
    AgentConflict,
    AgentEventCursorExpired,
    AgentExpired,
    AgentPayloadTooLarge,
)
from ...execution_admission import AdmissionError
from ...bootstrap.runtime import current_runtime
from ...http.errors import story_http_error
from ...project_context import context_for_runtime, story_store_for_runtime
from ...story_state import StoryStateError

api_router = APIRouter()


class ServerSentEventResponse(StreamingResponse):
    """Document the same event-stream media type emitted by the route."""

    media_type = "text/event-stream"


def get_story_store(project_id: str | None = None):
    """Resolve story data within the active app runtime."""

    return story_store_for_runtime(current_runtime(), project_id)


_CONTEXT_SUGGESTION_KINDS = frozenset(
    {"document", "chapter", "character", "world", "world_rule", "place", "entity", "blueprint"}
)
_CONTEXT_ENTITY_GROUPS = {
    "character": ("character",),
    "world": ("world",),
    "world_rule": ("world_rule",),
    "place": ("place", "location"),
    "entity": ("organization", "faction", "term", "object", "item", "event", "thread", "fact"),
}
_CONTEXT_ENTITY_LABELS = {
    "character": "角色",
    "world": "世界",
    "world_rule": "世界规则",
    "place": "地点",
    "location": "地点",
    "organization": "组织",
    "faction": "阵营",
    "term": "术语",
    "object": "物件",
    "item": "物品",
    "event": "事件实体",
    "thread": "故事线实体",
    "fact": "事实实体",
}
_BLUEPRINT_ALIGNMENT_LABELS = {
    "empty": "尚无蓝图",
    "adopted": "已采用",
    "legacy": "旧版内容，需确认",
    "external-change": "外部变更，需确认",
}


def _suggestion_matches(query: str, *values: object) -> bool:
    needle = query.casefold()
    return not needle or any(needle in str(value or "").casefold() for value in values)


def _blueprint_suggestion(store, scope_key: str, *, label: str, source_id: str) -> dict[str, Any]:
    current = store.blueprint_service().current(scope_key)
    alignment = str(current.get("alignment") or "empty")
    return {
        "source_id": source_id,
        "kind": "blueprint",
        "label": label,
        "detail": _BLUEPRINT_ALIGNMENT_LABELS.get(alignment, alignment),
        "alignment": alignment,
        "selectable": alignment != "empty",
        "requires_confirmation": alignment in {"legacy", "external-change"},
    }


@api_router.get("/agent/context-suggestions", tags=["Agent"])
def get_agent_context_suggestions(
    project_id: str | None = None,
    q: str = "",
    limit: int = 20,
    kinds: str | None = None,
):
    """Search current project references without returning their content."""
    try:
        query = q.strip()
        if len(query) > 120:
            raise ValueError("context suggestion query must be at most 120 characters")
        if isinstance(limit, bool) or not 1 <= limit <= 50:
            raise ValueError("context suggestion limit must be between 1 and 50")
        requested = (
            {item.strip() for item in kinds.split(",") if item.strip()}
            if kinds is not None
            else set(_CONTEXT_SUGGESTION_KINDS)
        )
        if not requested or not requested <= _CONTEXT_SUGGESTION_KINDS:
            raise ValueError("unsupported context suggestion kind")

        effective_project_id = _agent_project_id(project_id)
        store = get_story_store(effective_project_id)
        project_context = context_for_runtime(current_runtime(), effective_project_id)
        grouped: list[list[dict[str, Any]]] = []

        if "document" in requested:
            documents = DocumentService(
                store=store, notes_root=project_context.notes_root
            ).search_documents(query, limit=limit + 1)
            rows = []
            for document in documents:
                path = str(document.get("path") or "")
                if not path:
                    continue
                needs_reassociation = bool(document.get("needs_reassociation"))
                rows.append({
                    "source_id": f"document:{document['document_id']}",
                    "kind": "document",
                    "label": Path(path).stem,
                    "detail": path + (" · 等待重新关联" if needs_reassociation else ""),
                    "selectable": not needs_reassociation,
                })
                if len(rows) > limit:
                    break
            grouped.append(rows)

        if "chapter" in requested:
            rows = []
            for chapter in store.chapter_sequence():
                title = str(chapter.get("title") or chapter.get("id") or "")
                note_path = str(chapter.get("note_path") or "")
                if not _suggestion_matches(query, title, note_path):
                    continue
                rows.append({
                    "source_id": f"chapter:{chapter['id']}",
                    "kind": "chapter",
                    "label": title,
                    "detail": note_path,
                    "selectable": True,
                })
                if len(rows) > limit:
                    break
            grouped.append(rows)

        for suggestion_kind in ("character", "world", "world_rule", "place", "entity"):
            if suggestion_kind not in requested:
                continue
            rows = []
            for entity_kind in _CONTEXT_ENTITY_GROUPS[suggestion_kind]:
                entities = store.list_entities(
                    kind=entity_kind,
                    query=query or None,
                    status="active",
                    limit=limit + 1,
                )
                for entity in entities:
                    rows.append({
                        "source_id": f"entity:{entity['id']}",
                        "kind": suggestion_kind,
                        "label": str(entity.get("name") or entity["id"]),
                        "detail": _CONTEXT_ENTITY_LABELS.get(entity_kind, entity_kind),
                        "selectable": True,
                    })
                    if len(rows) > limit:
                        break
                if len(rows) > limit:
                    break
            grouped.append(rows)

        if "blueprint" in requested:
            rows = []
            book_label = "本书蓝图"
            if _suggestion_matches(query, book_label):
                rows.append(_blueprint_suggestion(
                    store, "book", label=book_label, source_id="blueprint:book"
                ))
            chapters = store.chapter_sequence()
            for index, chapter in enumerate(chapters, start=1):
                chapter_id = str(chapter.get("id") or "")
                if not chapter_id:
                    continue
                title = str(chapter.get("title") or chapter_id)
                label = f"第{index}章蓝图 · {title}"
                if not _suggestion_matches(query, label, title):
                    continue
                rows.append(_blueprint_suggestion(
                    store,
                    f"chapter:{chapter_id}",
                    label=label,
                    source_id=f"blueprint:chapter:{chapter_id}",
                ))
                if len(rows) > limit:
                    break
            grouped.append(rows)

        # Round-robin the category groups so one large directory cannot crowd out
        # every other type. `limit` is a strict response cap, not a per-kind cap.
        items: list[dict[str, Any]] = []
        offsets = [0] * len(grouped)
        while len(items) < limit:
            advanced = False
            for index, rows in enumerate(grouped):
                if offsets[index] < len(rows) and len(items) < limit:
                    items.append(rows[offsets[index]])
                    offsets[index] += 1
                    advanced = True
            if not advanced:
                break
        return {
            "project_id": effective_project_id,
            "query": query,
            "items": items,
            "has_more": any(offset < len(rows) for offset, rows in zip(offsets, grouped)),
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


def get_story_agent_task_service() -> AgentTaskService:
    """Construct task use cases over the active app's project Store provider."""

    return AgentTaskService(get_story_store)


def _runtime_project_id() -> str:
    return current_runtime().project_id


def _agent_project_id(project_id: str | None) -> str:
    """Resolve the URL-scoped project; request JSON can never override it."""

    return str(project_id or _runtime_project_id()).strip() or _runtime_project_id()


def _agent_http_error(error: Exception) -> HTTPException:
    if isinstance(error, AgentEventCursorExpired):
        return HTTPException(
            status_code=409,
            detail={
                "code": "event_cursor_expired",
                "message": str(error),
                "recovery": error.recovery,
            },
        )
    if isinstance(error, AdmissionError):
        return HTTPException(
            status_code=error.status,
            detail={"code": error.code, "message": str(error)},
        )
    if isinstance(error, AgentPayloadTooLarge):
        return HTTPException(
            status_code=413,
            detail={"code": "payload_too_large", "message": str(error)},
        )
    if isinstance(error, AgentExpired):
        return HTTPException(status_code=410, detail="agent interaction expired")
    if isinstance(error, AgentMemoryConflict):
        return HTTPException(status_code=409, detail=str(error) or "agent memory state conflict")
    if isinstance(error, LayeredMemoryOverCapacity):
        # 写满就拒绝，并把手上的条目与占用率一起还回去 —— 面板要能直接显示"先合并"。
        return HTTPException(status_code=409, detail=error.detail)
    if isinstance(error, LayeredMemoryConflict):
        return HTTPException(
            status_code=409,
            detail={"code": "revision_conflict", "message": str(error)},
        )
    if isinstance(error, LayeredMemoryError):
        return HTTPException(
            status_code=400,
            detail={"code": "memory_rejected", "message": str(error)},
        )
    if isinstance(error, AgentContextPreviewConflict):
        return HTTPException(
            status_code=409,
            detail={"code": error.code, "message": str(error)},
        )
    if isinstance(error, AgentConflict):
        return HTTPException(status_code=409, detail=str(error) or "agent state conflict")
    if isinstance(error, KeyError):
        return HTTPException(status_code=404, detail=str(error).strip("'") or "agent resource not found")
    if isinstance(error, ValueError):
        return HTTPException(status_code=400, detail=str(error))
    if isinstance(error, StoryStateError):
        return story_http_error(error)
    if isinstance(error, HarnessRuntimeMismatch):
        # 2026-11-24 harness 连接层审计 P1：这是**部署错误**，不是运行时故障。
        # 503（服务不可用）而不是 500（服务内部错误），并且把完整诊断传出去 ——
        # 它写了装了什么、要求什么、缺哪项、怎么修，吞掉等于没写。
        return HTTPException(
            status_code=503,
            detail={"code": "harness_runtime_mismatch", "message": str(error)},
        )
    return HTTPException(status_code=500, detail="Agent service failed")


def _agent_request_model(model, payload: object, *, error_code: str | None = None):
    """Validate Agent JSON with a stable 400 contract instead of FastAPI's 422.

    `error_code` asks for the machine-readable form (a dict detail with a `code`) that the
    newer artifact routes answer with; the older routes keep the plain string.
    """

    try:
        return model.model_validate(payload if isinstance(payload, dict) else {})
    except ValidationError as exc:
        # Do not echo arbitrary request values into the response.  The field
        # locations and Pydantic error text are implementation details.
        if error_code is None:
            raise HTTPException(status_code=400, detail="invalid Agent request") from exc
        raise HTTPException(
            status_code=400,
            detail={"code": error_code, "message": "the request was not accepted"},
        ) from exc


def _public_agent_memory_payload(value: Mapping[str, Any], memory: AgentMemoryStore) -> dict[str, Any]:
    """Expose memory metadata without leaking the host's absolute filesystem path."""

    result = dict(value)
    vault_root = memory.story_store.vault_root.resolve()
    for key in ("path", "memory_root", "short_term_path"):
        raw = result.get(key)
        if not raw:
            continue
        try:
            result[key] = Path(str(raw)).resolve().relative_to(vault_root).as_posix()
        except (OSError, ValueError):
            result[key] = ""
    return result


def _layered_memory_payload(store: Any) -> dict[str, Any]:
    """A browser-safe view of one always-on layer (never an absolute host path)."""

    usage = store.usage()
    return {
        "layer": usage["label"],
        "revision": usage["revision"],
        "used_chars": usage["used_chars"],
        "max_chars": usage["max_chars"],
        "entries": usage["entries"],
        "audit": store.audit(),
    }


def _layered_store_for(project_id: str, layer: str):
    store = get_story_store(project_id)
    if layer == "author":
        return account_memory_store(store.vault_root)
    if layer == "project":
        return project_memory_store(store)
    raise ValueError(f"unsupported memory layer: {layer}")


@api_router.post("/agent/tasks", tags=["Agent"])
async def create_agent_task(
    data: dict,
    response: Response,
    project_id: str | None = None,
):
    """Create an ordered, project-scoped plan without starting a model run."""

    request_model = _agent_request_model(AgentTaskCreateRequest, data)
    resolved_project_id = _agent_project_id(project_id)
    try:
        task, created = get_story_agent_task_service().create_task(
            resolved_project_id,
            request_id=request_model.request_id,
            title=request_model.title,
            items=[item.model_dump() for item in request_model.items],
        )
        response.status_code = 201 if created else 200
        return {"task": task}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/tasks", tags=["Agent"])
async def list_agent_tasks(
    project_id: str | None = None,
    limit: int = 50,
):
    try:
        resolved_project_id = _agent_project_id(project_id)
        return {
            "project_id": resolved_project_id,
            "tasks": get_story_agent_task_service().list_tasks(resolved_project_id, limit=limit),
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/tasks/{task_id}", tags=["Agent"])
async def get_agent_task(task_id: str, project_id: str | None = None):
    try:
        task = get_story_agent_task_service().get_task(_agent_project_id(project_id), task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="agent task not found")
        return {"task": task}
    except HTTPException:
        raise
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/tasks/{task_id}/items/{item_id}", tags=["Agent"])
async def get_agent_task_item(
    task_id: str,
    item_id: str,
    project_id: str | None = None,
):
    try:
        item = get_story_agent_task_service().get_task_item(
            _agent_project_id(project_id),
            task_id,
            item_id,
        )
        if item is None:
            raise HTTPException(status_code=404, detail="agent task not found")
        return {"item": item}
    except HTTPException:
        raise
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/tasks/{task_id}/batches", tags=["Agent"])
async def create_agent_task_batch(
    task_id: str,
    data: dict,
    response: Response,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentTaskBatchCreateRequest, data)
    try:
        batch, created = get_story_agent_task_service().create_task_batch(
            _agent_project_id(project_id),
            task_id,
            request_id=request_model.request_id,
            item_ids=request_model.item_ids,
        )
        response.status_code = 201 if created else 200
        return {"batch": batch}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/tasks/{task_id}/batches", tags=["Agent"])
async def list_agent_task_batches(
    task_id: str,
    project_id: str | None = None,
    limit: int = 50,
):
    try:
        task_service = get_story_agent_task_service()
        resolved_project_id = _agent_project_id(project_id)
        if task_service.get_task(resolved_project_id, task_id) is None:
            raise HTTPException(status_code=404, detail="agent task not found")
        return {
            "project_id": resolved_project_id,
            "task_id": task_id,
            "batches": task_service.list_task_batches(
                resolved_project_id, task_id, limit=limit
            ),
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/tasks/{task_id}/batches/{batch_id}", tags=["Agent"])
async def get_agent_task_batch(
    task_id: str,
    batch_id: str,
    project_id: str | None = None,
):
    try:
        batch = get_story_agent_task_service().get_task_batch(
            _agent_project_id(project_id), task_id, batch_id
        )
        if batch is None:
            raise HTTPException(status_code=404, detail="agent task batch not found")
        return {"batch": batch}
    except HTTPException:
        raise
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/tasks/{task_id}/batches/{batch_id}/pause", tags=["Agent"])
async def pause_agent_task_batch(
    task_id: str,
    batch_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentTaskBatchPauseRequest, data)
    try:
        batch, _created = get_story_agent_task_service().request_task_batch_pause(
            _agent_project_id(project_id),
            task_id,
            batch_id,
            request_id=request_model.request_id,
            expected_control_version=request_model.expected_control_version,
        )
        return {"batch": batch}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/tasks/{task_id}/batches/{batch_id}/resume", tags=["Agent"])
async def resume_agent_task_batch(
    task_id: str,
    batch_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentTaskBatchResumeRequest, data)
    try:
        batch = get_story_agent_service().resume_task_batch(
            _agent_project_id(project_id),
            task_id,
            batch_id,
            request_id=request_model.request_id,
            expected_control_version=request_model.expected_control_version,
        )
        return {"batch": batch}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/tasks/{task_id}/sessions", tags=["Agent"])
async def link_agent_task_session(
    task_id: str,
    data: dict,
    response: Response,
    project_id: str | None = None,
):
    """Link a same-project session while keeping its transcript and authorization local."""

    request_model = _agent_request_model(AgentTaskSessionLinkRequest, data)
    try:
        link, created = get_story_agent_task_service().link_task_session(
            _agent_project_id(project_id),
            task_id,
            request_id=request_model.request_id,
            session_id=request_model.session_id,
            item_id=request_model.item_id,
            relation=request_model.relation,
        )
        response.status_code = 201 if created else 200
        return {"link": link}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/tasks/{task_id}/summaries", tags=["Agent"])
async def list_agent_task_summaries(
    task_id: str,
    project_id: str | None = None,
    limit: int = 50,
):
    try:
        resolved_project_id = _agent_project_id(project_id)
        summaries = get_story_agent_task_service().list_task_summaries(
            resolved_project_id, task_id, limit=limit
        )
        return {"project_id": resolved_project_id, "task_id": task_id, "summaries": summaries}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/tasks/{task_id}/summaries", tags=["Agent"])
async def create_agent_task_summary(
    task_id: str,
    data: dict,
    response: Response,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentTaskSummaryCreateRequest, data)
    try:
        summary, created = get_story_agent_task_service().create_task_summary(
            _agent_project_id(project_id), task_id, **request_model.model_dump()
        )
        response.status_code = 201 if created else 200
        return {"summary": summary}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.patch("/agent/tasks/{task_id}/summaries/{summary_id}", tags=["Agent"])
async def revise_agent_task_summary(
    task_id: str,
    summary_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentTaskSummaryEditRequest, data)
    try:
        summary, _created = get_story_agent_task_service().revise_task_summary(
            _agent_project_id(project_id),
            task_id,
            summary_id,
            **request_model.model_dump(),
        )
        return {"summary": summary}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/tasks/{task_id}/summaries/{summary_id}/accept", tags=["Agent"])
async def accept_agent_task_summary(
    task_id: str,
    summary_id: str,
    data: dict,
    response: Response,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentTaskActionRequest, data)
    try:
        summary, decision, created = get_story_agent_task_service().accept_task_summary(
            _agent_project_id(project_id),
            task_id,
            summary_id,
            **request_model.model_dump(),
        )
        response.status_code = 201 if created else 200
        return {"summary": summary, "decision": decision}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/tasks/{task_id}/decisions", tags=["Agent"])
async def list_agent_task_decisions(
    task_id: str,
    project_id: str | None = None,
    limit: int = 50,
):
    try:
        resolved_project_id = _agent_project_id(project_id)
        decisions = get_story_agent_task_service().list_task_decisions(
            resolved_project_id, task_id, limit=limit
        )
        return {"project_id": resolved_project_id, "task_id": task_id, "decisions": decisions}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.patch("/agent/tasks/{task_id}/decisions/{decision_id}", tags=["Agent"])
async def revise_agent_task_decision(
    task_id: str,
    decision_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentTaskDecisionEditRequest, data)
    try:
        decision, _created = get_story_agent_task_service().revise_task_decision(
            _agent_project_id(project_id),
            task_id,
            decision_id,
            **request_model.model_dump(),
        )
        return {"decision": decision}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/tasks/{task_id}/decisions/{decision_id}/accept", tags=["Agent"])
async def accept_agent_task_decision(
    task_id: str,
    decision_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentTaskActionRequest, data)
    try:
        decision, _created = get_story_agent_task_service().accept_task_decision(
            _agent_project_id(project_id),
            task_id,
            decision_id,
            **request_model.model_dump(),
        )
        return {"decision": decision}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/memory", tags=["Agent"])
async def get_agent_memory(
    project_id: str | None = None,
    query: str = "",
    limit: int = 20,
):
    try:
        resolved_project_id = _agent_project_id(project_id)
        story_store = get_story_store(resolved_project_id)
        memory = AgentMemoryStore(story_store)
        bounded_limit = max(1, min(int(limit), 50))
        return {
            "project_id": resolved_project_id,
            "agent": _public_agent_memory_payload(memory.profile(), memory),
            "short_term": _public_agent_memory_payload(memory.read_short_term(), memory),
            "memories": [
                _public_agent_memory_payload(item, memory)
                for item in memory.search(query, limit=bounded_limit)
            ],
            "candidates": [
                _public_agent_memory_payload(item, memory)
                for item in memory.list_long_term(status="candidate", limit=bounded_limit)
            ],
            # 账户层与项目层：有界、每轮在场、不经过检索。面板要能分别编辑它们。
            "layers": {
                "author": _layered_memory_payload(
                    account_memory_store(story_store.vault_root)
                ),
                "project": _layered_memory_payload(project_memory_store(story_store)),
            },
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/memory/layers/{layer}", status_code=201, tags=["Agent"])
async def add_agent_layered_memory(
    layer: str,
    data: dict,
    project_id: str | None = None,
):
    """Append one entry to the account or project layer.

    These layers are always-on and author-editable, so a write takes effect on the next
    turn.  Over capacity is a 409 with the current list, never a silent truncation.
    """

    request_model = _agent_request_model(AgentLayeredMemoryRequest, data)
    try:
        store = _layered_store_for(_agent_project_id(project_id), layer)
        written = store.add(
            request_model.text,
            expected_revision=request_model.expected_revision,
        )
        return {
            "project_id": _agent_project_id(project_id),
            "layer": layer,
            "memory": _layered_memory_payload(store),
            "revision": int(written["revision"]),
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.patch("/agent/memory/layers/{layer}/{entry_id}", tags=["Agent"])
async def update_agent_layered_memory(
    layer: str,
    entry_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentLayeredMemoryUpdateRequest, data)
    try:
        store = _layered_store_for(_agent_project_id(project_id), layer)
        written = store.update(
            entry_id,
            request_model.text,
            expected_revision=request_model.expected_revision,
        )
        return {
            "project_id": _agent_project_id(project_id),
            "layer": layer,
            "memory": _layered_memory_payload(store),
            "revision": int(written["revision"]),
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.delete("/agent/memory/layers/{layer}/{entry_id}", tags=["Agent"])
async def remove_agent_layered_memory(
    layer: str,
    entry_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentLayeredMemoryDeleteRequest, data)
    try:
        store = _layered_store_for(_agent_project_id(project_id), layer)
        written = store.remove(
            entry_id,
            expected_revision=request_model.expected_revision,
        )
        return {
            "project_id": _agent_project_id(project_id),
            "layer": layer,
            "memory": _layered_memory_payload(store),
            "revision": int(written["revision"]),
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/memory/short-term", tags=["Agent"])
async def replace_agent_short_term_memory(
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentShortTermMemoryRequest, data)
    try:
        memory = AgentMemoryStore(get_story_store(_agent_project_id(project_id)))
        result = memory.replace_short_term(
            request_model.content,
            expected_revision=request_model.expected_revision,
        )
        return {"project_id": memory.project_id, "memory": _public_agent_memory_payload(result, memory)}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/memory/long-term", status_code=201, tags=["Agent"])
async def propose_agent_long_term_memory(
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentLongTermMemoryRequest, data)
    try:
        memory = AgentMemoryStore(get_story_store(_agent_project_id(project_id)))
        item = memory.propose_long_term(
            kind=request_model.kind,
            content=request_model.content,
            title=request_model.title,
            summary=request_model.summary,
            confidence=request_model.confidence,
        )
        return {
            "project_id": memory.project_id,
            "agent_id": memory.agent_id,
            "memory": _public_agent_memory_payload(item, memory),
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/memory/{memory_id}/activate", tags=["Agent"])
async def activate_agent_long_term_memory(
    memory_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentMemoryRevisionRequest, data)
    try:
        memory = AgentMemoryStore(get_story_store(_agent_project_id(project_id)))
        item = memory.activate_long_term(memory_id, expected_revision=request_model.expected_revision)
        return {
            "project_id": memory.project_id,
            "agent_id": memory.agent_id,
            "memory": _public_agent_memory_payload(item, memory),
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.delete("/agent/memory/{memory_id}", tags=["Agent"])
async def forget_agent_long_term_memory(
    memory_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentMemoryRevisionRequest, data)
    try:
        memory = AgentMemoryStore(get_story_store(_agent_project_id(project_id)))
        item = memory.delete_long_term(memory_id, expected_revision=request_model.expected_revision)
        return {
            "project_id": memory.project_id,
            "agent_id": memory.agent_id,
            "memory": _public_agent_memory_payload(item, memory),
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions", tags=["Agent"])
async def list_agent_sessions(
    project_id: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
    search: str | None = None,
    archive: str = "active",
):
    """A page of sessions, newest first. `sessions` keeps its old shape (C-SR-05)."""
    try:
        resolved_project_id = _agent_project_id(project_id)
        page = get_story_agent_service().list_sessions(
            resolved_project_id, limit=limit, cursor=cursor, search=search, archive=archive
        )
        return {"project_id": resolved_project_id, **page}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.patch("/agent/sessions/{session_id}", tags=["Agent"])
async def update_agent_session(session_id: str, data: dict, project_id: str | None = None):
    """Rename or archive a session under a version precondition.

    Archiving never cancels anything: a session with a live turn is refused with
    `session_running` so the author has to cancel explicitly.
    """
    request_model = _agent_request_model(AgentSessionUpdateRequest, data)
    if request_model.expected_updated_at is None or not request_model.expected_updated_at.strip():
        raise HTTPException(
            status_code=400,
            detail={"code": "precondition_required", "message": "expected_updated_at is required"},
        )
    if request_model.title is None and request_model.archived is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "empty_patch", "message": "title or archived is required"},
        )
    try:
        return get_story_agent_service().update_session(
            _agent_project_id(project_id),
            session_id,
            title=request_model.title,
            archived=request_model.archived,
            expected_updated_at=request_model.expected_updated_at,
        )
    except AgentConflict as exc:
        message = str(exc)
        code = "session_running" if "running" in message else "precondition_failed"
        raise HTTPException(status_code=409, detail={"code": code, "message": message}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_patch", "message": str(exc)}) from exc
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/auto-title", tags=["Agent"])
async def auto_title_agent_session(session_id: str, project_id: str | None = None):
    """Generate a short session label from its first message when the author has not renamed it."""
    try:
        return await get_story_agent_service().auto_title_session(
            _agent_project_id(project_id), session_id
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.delete("/agent/sessions/{session_id}", tags=["Agent"])
async def delete_agent_session(session_id: str, data: dict, project_id: str | None = None):
    """Permanently remove an archived session at the version shown to the author."""
    request_model = _agent_request_model(AgentSessionDeleteRequest, data)
    if request_model.expected_updated_at is None or not request_model.expected_updated_at.strip():
        raise HTTPException(
            status_code=400,
            detail={"code": "precondition_required", "message": "expected_updated_at is required"},
        )
    try:
        get_story_agent_service().delete_session(
            _agent_project_id(project_id),
            session_id,
            expected_updated_at=request_model.expected_updated_at,
        )
        return Response(status_code=204)
    except AgentConflict as exc:
        message = str(exc)
        if "running" in message:
            code = "session_running"
        elif "archived" in message:
            code = "session_not_archived"
        else:
            code = "precondition_failed"
        raise HTTPException(status_code=409, detail={"code": code, "message": message}) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "not_found", "message": "agent session not found"},
        ) from exc
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/artifacts", tags=["Agent"])
async def list_agent_artifacts(
    session_id: str,
    project_id: str | None = None,
    limit: int = 20,
    cursor: str | None = None,
    kind: str | None = None,
    status: str | None = None,
):
    """Summaries of what the Agent produced for review — no bodies, in the order produced.

    The body is deliberately absent here: a client that wants to show a candidate has to
    ask for that one artifact, so a list of a hundred answers cannot move a hundred texts.
    """
    try:
        resolved_project_id = _agent_project_id(project_id)
        page = get_story_agent_service().list_artifacts(
            resolved_project_id, session_id, limit=limit, cursor=cursor, kind=kind, status=status
        )
        return {
            "project_id": resolved_project_id,
            "session_id": session_id,
            "artifacts": [public_artifact(row) for row in page["artifacts"]],
            "next_cursor": page["next_cursor"],
            "has_more": page["has_more"],
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/artifacts", tags=["Agent"])
async def list_project_agent_artifacts(
    project_id: str | None = None,
    limit: int = 100,
    cursor: str | None = None,
):
    try:
        resolved_project_id = _agent_project_id(project_id)
        page = get_story_agent_service().list_project_artifacts(
            resolved_project_id, limit=limit, cursor=cursor
        )
        return {
            **page,
            "artifacts": [public_artifact(row) for row in page["artifacts"]],
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/artifacts/{artifact_id}", tags=["Agent"])
async def get_project_agent_artifact(artifact_id: str, project_id: str | None = None):
    try:
        artifact = get_story_agent_service().get_project_artifact(
            _agent_project_id(project_id), artifact_id
        )
        if artifact is None:
            raise HTTPException(status_code=404, detail="agent artifact not found")
        return public_artifact(artifact, include_content=True)
    except HTTPException:
        raise
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/artifacts/{artifact_id}", tags=["Agent"])
async def get_agent_artifact(session_id: str, artifact_id: str, project_id: str | None = None):
    try:
        resolved_project_id = _agent_project_id(project_id)
        artifact = get_story_agent_service().get_artifact(resolved_project_id, session_id, artifact_id)
        if artifact is None:
            raise HTTPException(status_code=404, detail="agent artifact not found")
        return public_artifact(artifact, include_content=True)
    except HTTPException:
        raise
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/artifacts/{artifact_id}/apply-preview", tags=["Agent"])
async def preview_agent_artifact_apply(
    session_id: str,
    artifact_id: str,
    project_id: str | None = None,
    artifact_version: int | None = None,
    target_version: str | None = None,
):
    """What an apply would write, computed by the same code that writes it (C-AR-11).

    Read-only by construction: no request id, no body, no state change. The author reviews
    the resulting text in the target, not the artifact's text beside an unrelated file.
    """
    if artifact_version is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "precondition_required", "message": "artifact_version is required"},
        )
    try:
        outcome = get_story_agent_service().preview_artifact_apply(
            _agent_project_id(project_id),
            session_id,
            artifact_id,
            artifact_version=artifact_version,
            target_version=target_version,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'")) from exc
    artifact = outcome.pop("artifact", None)
    if artifact is not None:
        outcome["artifact"] = public_artifact(artifact, include_content=False)
    return JSONResponse(status_code=200, content=outcome)


@api_router.patch("/agent/sessions/{session_id}/artifacts/{artifact_id}", tags=["Agent"])
async def revise_agent_artifact(
    session_id: str, artifact_id: str, data: dict, project_id: str | None = None
):
    """Revise a staged artifact under its own version precondition (C-AR-10).

    Editing the text or the target binding is what retires the approval that covered the
    earlier bytes; the version number is how a second editor's change is noticed instead
    of overwritten.
    """
    request_model = _agent_request_model(AgentArtifactReviseRequest, data, error_code="invalid_patch")
    if request_model.expected_artifact_version is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "precondition_required", "message": "expected_artifact_version is required"},
        )
    patch = {
        key: value
        for key, value in (
            ("title", request_model.title),
            ("content", request_model.content),
            ("kind", request_model.kind),
            ("target_document_id", request_model.target_document_id),
            ("target_chapter_id", request_model.target_chapter_id),
            ("base_fingerprint", request_model.base_fingerprint),
            ("parent_artifact_id", request_model.parent_artifact_id),
            ("status", request_model.status),
        )
        if value is not None
        or (key == "parent_artifact_id" and key in request_model.model_fields_set)
    }
    if not patch:
        raise HTTPException(
            status_code=400,
            detail={"code": "empty_patch", "message": "no artifact field to change"},
        )
    try:
        revised = get_story_agent_service().revise_artifact(
            _agent_project_id(project_id),
            session_id,
            artifact_id,
            expected_artifact_version=request_model.expected_artifact_version,
            patch=patch,
        )
    except AgentConflict as exc:
        message = str(exc)
        code = "artifact_not_editable" if "no longer editable" in message else "precondition_failed"
        raise HTTPException(status_code=409, detail={"code": code, "message": message}) from exc
    except ValueError as exc:
        message = str(exc)
        code = "nothing_to_change" if "nothing to change" in message else "invalid_patch"
        raise HTTPException(status_code=400, detail={"code": code, "message": message}) from exc
    except Exception as exc:
        raise _agent_http_error(exc) from exc
    return public_artifact(revised, include_content=True)


@api_router.post(
    "/agent/sessions/{session_id}/artifacts/{artifact_id}/continue",
    tags=["Agent"],
)
async def continue_agent_recovery_candidate(
    session_id: str, artifact_id: str, project_id: str | None = None
):
    """Queue one idempotent, source-checked follow-up from a read-only recovery candidate."""
    try:
        service = get_story_agent_service()
        resolved_project_id = _agent_project_id(project_id)
        submission = await service.continue_recovery_candidate(
            resolved_project_id, session_id, artifact_id
        )
        candidate = service.get_artifact(resolved_project_id, session_id, artifact_id)
    except Exception as exc:
        raise _agent_http_error(exc) from exc
    return JSONResponse(
        status_code=202 if submission.created else 200,
        content={
            "created": submission.created,
            "session": submission.session,
            "turn": submission.turn,
            # `turn` 可以是 `null`（提交还在 `waiting_predecessor` / `preparing` /
            # `compacting`）。没有这一格，调用方只能盲取 `["turn"]["id"]` 然后
            # 拿到 `TypeError: 'NoneType' object is not subscriptable` ——
            # 错误信息指不到「还在准备中」这个事实。
            "submission": submission.preparation,
            "artifact": public_artifact(candidate, include_content=False)
            if candidate is not None
            else None,
        },
    )


@api_router.post("/agent/sessions/{session_id}/artifacts/{artifact_id}/apply", tags=["Agent"])
async def apply_agent_artifact(session_id: str, artifact_id: str, data: dict, project_id: str | None = None):
    """Write a reviewed artifact to its own bound target (C-AR-11).

    The body carries an operation id and the versions the caller has seen — never the
    text. Outcomes are the controlled set: `applied`, `stale`, `stale_version`,
    `awaiting_target`, `incomplete`, `integrity`, `already_applied`, `outcome_unknown`.
    """
    request_model = _agent_request_model(AgentArtifactApplyRequest, data, error_code="invalid_patch")
    if request_model.request_id is None or not request_model.request_id.strip():
        raise HTTPException(
            status_code=400,
            detail={"code": "precondition_required", "message": "request_id is required"},
        )
    if request_model.artifact_version is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "precondition_required", "message": "artifact_version is required"},
        )
    try:
        outcome = get_story_agent_service().apply_artifact(
            _agent_project_id(project_id),
            session_id,
            artifact_id,
            artifact_version=request_model.artifact_version,
            request_id=request_model.request_id.strip(),
            target_version=request_model.target_version,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'")) from exc
    artifact = outcome.get("artifact")
    payload = {
        key: value
        for key, value in outcome.items()
        if key not in {"artifact"}
    }
    if artifact is not None:
        payload["artifact"] = public_artifact(artifact, include_content=False)
    status_code = 200 if outcome["status"] == "applied" else 409
    return JSONResponse(status_code=status_code, content=payload)


@api_router.post("/agent/sessions", tags=["Agent"])
async def create_agent_session(data: dict | None = None, project_id: str | None = None):
    request_model = _agent_request_model(AgentSessionRequest, data or {})
    resolved_project_id = _agent_project_id(project_id)
    try:
        return get_story_agent_service().create_session(
            resolved_project_id,
            chapter_id=request_model.chapter_id,
            context=request_model.context,
            title=request_model.title,
            authorization_mode=request_model.authorization_mode,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.patch("/agent/sessions/{session_id}/authorization", tags=["Agent"])
async def update_agent_authorization(
    session_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentAuthorizationRequest, data)
    try:
        return get_story_agent_service().update_authorization_mode(
            _agent_project_id(project_id),
            session_id,
            request_model.authorization_mode,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}", tags=["Agent"])
async def get_agent_timeline(
    session_id: str,
    project_id: str | None = None,
    after: int = 0,
    limit: int = 200,
):
    try:
        return get_story_agent_service().timeline(
            _agent_project_id(project_id), session_id, after=after, limit=limit
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/messages", tags=["Agent"])
async def send_agent_message(
    session_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentMessageRequest, data)
    context = dict(request_model.context)
    # Output destination is separate from reference context and is re-resolved
    # by the service against the active project before the turn is queued.
    context.pop("target_selection", None)
    if request_model.workflow:
        # Keep the selected workflow with the turn so the harness can enforce its task
        # shape and the timeline can identify the choice later.
        context["workflow"] = request_model.workflow
    skill_archives = [item.model_dump() for item in request_model.skill_archives]
    service = None
    resolved_project_id = ""
    try:
        resolved_project_id = _agent_project_id(project_id)
        service = get_story_agent_service()
        is_idempotent_retry = bool(
            skill_archives
            and service.has_message_request(
                resolved_project_id,
                session_id,
                request_model.request_id,
            )
        )
        if skill_archives and not is_idempotent_retry:
            workspace_root = context_for_runtime(current_runtime(), resolved_project_id).notes_root
            for attachment in skill_archives:
                archive_path = skill_archive_upload_path(
                    workspace_root,
                    session_id,
                    attachment["archive_id"],
                )
                if not archive_path.is_file():
                    raise AgentConflict("Skill 压缩包已失效，请重新添加")
                with archive_path.open("rb") as handle:
                    archive_bytes = handle.read(MAX_SKILL_ARCHIVE_BYTES + 1)
                if (
                    len(archive_bytes) > MAX_SKILL_ARCHIVE_BYTES
                    or hashlib.sha256(archive_bytes).hexdigest() != attachment["sha256"]
                ):
                    raise AgentConflict("Skill 压缩包已变化，请重新添加")
        submission = await service.start_message_submission(
            resolved_project_id,
            session_id,
            request_id=request_model.request_id,
            content=request_model.content,
            chapter_id=request_model.chapter_id,
            target_selection=(request_model.target_selection.model_dump() if request_model.target_selection else None),
            context=context,
            reasoning_effort=request_model.reasoning_effort,
            skills=[skill.model_dump() for skill in request_model.skills],
            skill_archives=skill_archives,
            task_id=request_model.task_id,
            batch_id=request_model.batch_id,
            item_id=request_model.item_id,
        )
        preparation_status = str((submission.preparation or {}).get("status") or "")
        is_preparing = preparation_status in {"waiting_predecessor", "preparing", "compacting"}
        return JSONResponse(
            status_code=202 if submission.created or is_preparing else 200,
            content={
                "created": submission.created,
                "session": submission.session,
                "turn": submission.turn,
                "submission": submission.preparation,
            },
        )
    except Exception as exc:
        if service is not None and resolved_project_id:
            service.fail_message_submission(
                resolved_project_id, session_id, request_model.request_id, exc
            )
        raise _agent_http_error(exc) from exc


@api_router.get(
    "/agent/sessions/{session_id}/submissions/{request_id}", tags=["Agent"]
)
async def get_agent_message_submission(
    session_id: str,
    request_id: str,
    project_id: str | None = None,
):
    try:
        return get_story_agent_service().get_message_submission(
            _agent_project_id(project_id), session_id, request_id
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post(
    "/agent/sessions/{session_id}/submissions/{request_id}/cancel", tags=["Agent"]
)
async def cancel_agent_message_submission(
    session_id: str,
    request_id: str,
    project_id: str | None = None,
):
    try:
        return await get_story_agent_service().cancel_message_submission(
            _agent_project_id(project_id), session_id, request_id
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post(
    "/agent/sessions/{session_id}/submissions/{request_id}/retry", tags=["Agent"]
)
async def retry_agent_message_submission(
    session_id: str,
    request_id: str,
    project_id: str | None = None,
):
    try:
        submission = await get_story_agent_service().retry_message_submission(
            _agent_project_id(project_id), session_id, request_id
        )
        preparation_status = str((submission.preparation or {}).get("status") or "")
        is_preparing = preparation_status in {"waiting_predecessor", "preparing", "compacting"}
        return JSONResponse(
            status_code=202 if submission.created or is_preparing else 200,
            content={
                "created": submission.created,
                "session": submission.session,
                "turn": submission.turn,
                "submission": submission.preparation,
            },
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/skills", tags=["Agent"])
async def list_project_agent_skills(data: dict, project_id: str | None = None, q: str = ""):
    request_model = _agent_request_model(AgentSkillCatalogRequest, data)
    try:
        return get_story_agent_service().list_project_skills(
            _agent_project_id(project_id),
            None,
            context=request_model.context,
            query=q,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/skills", tags=["Agent"])
async def list_agent_skills(session_id: str, data: dict, project_id: str | None = None, q: str = ""):
    request_model = _agent_request_model(AgentSkillCatalogRequest, data)
    try:
        return get_story_agent_service().list_project_skills(
            _agent_project_id(project_id),
            session_id,
            context=request_model.context,
            query=q,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/skills", tags=["Agent"])
async def list_settings_agent_skills(project_id: str | None = None):
    try:
        return get_story_agent_service().list_skills_for_settings(
            _agent_project_id(project_id)
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/skills/{name}/view", tags=["Agent"])
async def view_settings_agent_skill(
    name: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        path = data.get("path") if isinstance(data, dict) else None
        return get_story_agent_service().view_skill_for_settings(
            _agent_project_id(project_id),
            name,
            str(path) if path else None,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/skills/manage/preview", tags=["Agent"])
async def preview_settings_agent_skill_manage(
    data: dict,
    project_id: str | None = None,
):
    try:
        return get_story_agent_service().preview_manage_skill_for_settings(
            _agent_project_id(project_id),
            data,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/skills/manage/apply", tags=["Agent"])
async def apply_settings_agent_skill_manage(
    data: dict,
    project_id: str | None = None,
):
    try:
        return get_story_agent_service().apply_manage_skill_for_settings(
            _agent_project_id(project_id),
            data,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/skills/install/archive", tags=["Agent"])
async def upload_settings_agent_skill_archive(
    file: UploadFile = File(...),
    project_id: str | None = None,
):
    """Upload one bounded Skill ZIP for installation from Settings.

    Settings has no conversation, so this uses the same private per-project
    upload store under a dedicated ``settings`` session key. No path in the
    project vault is executed; the archive is bounded by the shared parser.
    """

    try:
        archive_bytes = await file.read(MAX_SKILL_ARCHIVE_BYTES + 1)
        return get_story_agent_service().upload_skill_archive_for_settings(
            _agent_project_id(project_id),
            filename=str(file.filename or ""),
            archive_bytes=archive_bytes,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise _agent_http_error(exc) from exc
    finally:
        await file.close()


@api_router.post("/agent/skills/install/preview", tags=["Agent"])
async def preview_settings_agent_skill_install(
    data: dict,
    project_id: str | None = None,
):
    try:
        return get_story_agent_service().preview_install_skill_for_settings(
            _agent_project_id(project_id),
            data,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/skills/install/apply", tags=["Agent"])
async def apply_settings_agent_skill_install(
    data: dict,
    project_id: str | None = None,
):
    try:
        return get_story_agent_service().install_skill_for_settings(
            _agent_project_id(project_id),
            data,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/skills/install/adapt", tags=["Agent"])
async def adapt_settings_agent_skill_install(
    data: dict,
    project_id: str | None = None,
):
    """Ask the configured model for routing/tool metadata of an uploaded Skill.

    Returns an advisory suggestion only; writing requires the normal install
    preview and apply routes.
    """

    try:
        return get_story_agent_service().adapt_skill_install_for_settings(
            _agent_project_id(project_id),
            data,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/skills/store/search", tags=["Agent"])
async def settings_skill_store_search(data: dict, project_id: str | None = None):
    """Search the configured SkillHub store from Settings; nothing is staged."""

    from ...agent_skill_store import SkillStoreError, search_skillhub

    try:
        _agent_project_id(project_id)
        keyword = str(data.get("keyword") or "")
        limit = int(data.get("limit") or 10)
        page = int(data.get("page") or 1)
        return {"project_id": _agent_project_id(project_id), **search_skillhub(keyword, limit=limit, page=page)}
    except SkillStoreError as exc:
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": exc.message}) from exc
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/skills/store/inspect", tags=["Agent"])
async def settings_skill_store_inspect(data: dict, project_id: str | None = None):
    """Download one SkillHub package into the Settings private upload area.

    The result has the same shape as the upload route so the existing preview,
    apply and AI adaptation flows can use its archive_id/sha256. Nothing is
    installed by this route.
    """

    from ...agent_skill_store import SkillStoreError, stage_skillhub_package

    try:
        resolved = _agent_project_id(project_id)
        service = get_story_agent_service()
        runtime = service._settings_skill_runtime(resolved)
        staged = stage_skillhub_package(
            runtime.workspace_root,
            session_id="settings",
            namespace=str(data.get("namespace") or ""),
            slug=str(data.get("slug") or ""),
            version=(str(data.get("version")).strip() or None) if data.get("version") is not None else None,
        )
        try:
            inspection = runtime.inspect_uploaded_archive(
                archive_id=staged["archive_id"], session_id="settings", expected_hash=staged["sha256"],
            )
        except Exception:
            from ...agent_skills import SkillError, skill_archive_upload_path

            try:
                skill_archive_upload_path(
                    runtime.workspace_root, "settings", staged["archive_id"]
                ).unlink(missing_ok=True)
            except (OSError, SkillError):
                pass
            raise
        return {"project_id": resolved, **staged, **inspection, "status": "staged_not_installed"}
    except SkillStoreError as exc:
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": exc.message}) from exc
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/skill-archives", tags=["Agent"])
async def upload_agent_skill_archive(
    session_id: str,
    file: UploadFile = File(...),
    project_id: str | None = None,
):
    """Keep one bounded Skill ZIP private to its project and conversation."""

    filename = str(file.filename or "")
    if (
        len(filename) < 5
        or len(filename) > 240
        or not filename.lower().endswith(".zip")
        or "/" in filename
        or "\\" in filename
        or any(ord(character) < 32 or ord(character) == 127 for character in filename)
    ):
        raise HTTPException(status_code=400, detail="请选择 ZIP 格式的 Skill 压缩包")
    try:
        resolved_project_id = _agent_project_id(project_id)
        # Reuse the catalog's project/session check before creating a private upload.
        get_story_agent_service().list_project_skills(resolved_project_id, session_id, context={})
        archive_bytes = await file.read(MAX_SKILL_ARCHIVE_BYTES + 1)
        if not archive_bytes:
            raise HTTPException(status_code=400, detail="Skill 压缩包是空的")
        if len(archive_bytes) > MAX_SKILL_ARCHIVE_BYTES:
            raise HTTPException(status_code=413, detail="Skill 压缩包不能超过 10 MB")

        workspace_root = context_for_runtime(current_runtime(), resolved_project_id).notes_root
        from ...agent_skills import cleanup_stale_skill_uploads

        cleanup_stale_skill_uploads(workspace_root)
        archive_id = uuid.uuid4().hex
        archive_path = skill_archive_upload_path(workspace_root, session_id, archive_id)
        archive_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Resolve again after mkdir to reject a replaced or redirected private folder.
        archive_path = skill_archive_upload_path(workspace_root, session_id, archive_id)
        with archive_path.open("xb") as handle:
            handle.write(archive_bytes)
            handle.flush()
        attachment = AgentSkillArchiveAttachmentRequest(
            archive_id=archive_id,
            filename=filename,
            sha256=hashlib.sha256(archive_bytes).hexdigest(),
        )
        return {
            "project_id": resolved_project_id,
            "session_id": session_id,
            **attachment.model_dump(),
            "size_bytes": len(archive_bytes),
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise _agent_http_error(exc) from exc
    finally:
        await file.close()


@api_router.post("/agent/sessions/{session_id}/context-compressions", tags=["Agent"])
async def create_agent_context_compression(
    session_id: str, data: dict, project_id: str | None = None
):
    request_model = _agent_request_model(AgentContextCompressionCreateRequest, data)
    try:
        return await get_story_agent_service().create_context_compression(
            _agent_project_id(project_id),
            session_id,
            operation_id=request_model.operation_id,
            retry_of_operation_id=request_model.retry_of_operation_id,
            context=request_model.context,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get(
    "/agent/sessions/{session_id}/context-compressions/latest", tags=["Agent"]
)
async def get_latest_agent_context_compression(session_id: str, project_id: str | None = None):
    try:
        return get_story_agent_service().get_latest_context_compression(
            _agent_project_id(project_id), session_id
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get(
    "/agent/sessions/{session_id}/context-compressions/{operation_id}", tags=["Agent"]
)
async def get_agent_context_compression(
    session_id: str, operation_id: str, project_id: str | None = None
):
    try:
        return get_story_agent_service().get_context_compression(
            _agent_project_id(project_id), session_id, operation_id
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post(
    "/agent/sessions/{session_id}/context-compressions/{operation_id}/confirm", tags=["Agent"]
)
async def confirm_agent_context_compression(
    session_id: str, operation_id: str, data: dict, project_id: str | None = None
):
    request_model = _agent_request_model(AgentContextCompressionConfirmRequest, data)
    try:
        return get_story_agent_service().confirm_context_compression(
            _agent_project_id(project_id),
            session_id,
            operation_id,
            expected_checkpoint_version=request_model.expected_checkpoint_version,
            context=request_model.context,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post(
    "/agent/sessions/{session_id}/context-compressions/{operation_id}/cancel", tags=["Agent"]
)
async def cancel_agent_context_compression(
    session_id: str, operation_id: str, data: dict, project_id: str | None = None
):
    _agent_request_model(AgentContextCompressionCancelRequest, data)
    try:
        return get_story_agent_service().cancel_context_compression(
            _agent_project_id(project_id), session_id, operation_id
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/context-preview", tags=["Agent"])
async def preview_agent_context(session_id: str, data: dict, project_id: str | None = None):
    """Build the Agent's context preview with the same server budget used by its turn."""
    try:
        return await asyncio.to_thread(
            get_story_agent_service().preview_context,
            _agent_project_id(project_id),
            session_id,
            context=data.get("context") if isinstance(data.get("context"), dict) else {},
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/events", tags=["Agent"])
async def list_agent_events(
    session_id: str,
    project_id: str | None = None,
    after: int = 0,
    limit: int = 200,
):
    try:
        timeline = get_story_agent_service().timeline(
            _agent_project_id(project_id), session_id, after=after, limit=limit
        )
        return {
            "session_id": session_id,
            "events": timeline["events"],
            "last_sequence": timeline["last_sequence"],
            "has_more": timeline.get("has_more", False),
            "next_cursor": timeline.get("next_cursor", timeline["last_sequence"]),
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/events/recovery", tags=["Agent"])
async def get_agent_event_recovery(session_id: str, project_id: str | None = None):
    try:
        recovery = get_story_agent_service().event_recovery_snapshot(
            _agent_project_id(project_id), session_id
        )
        return {
            "project_id": recovery["project_id"],
            "session_id": recovery["session_id"],
            "protocol_version": recovery["protocol_version"],
            "epoch": recovery["epoch"],
            "watermark": recovery["watermark"],
            "earliest_replayable_sequence": recovery["earliest_replayable_sequence"],
            "snapshot_watermark": recovery["snapshot_watermark"],
            "compatibility_gate_satisfied": recovery["compatibility_gate_satisfied"],
            "cursor": recovery["cursor"],
            "automatic_cleanup_enabled": recovery["automatic_cleanup_enabled"],
            "timeline": recovery["timeline"],
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/events/retention-preview", tags=["Agent"])
async def preview_agent_event_retention(
    session_id: str,
    project_id: str | None = None,
    through_sequence: int | None = None,
):
    """Report candidate rows and SQLite space measurements without deleting."""

    try:
        return get_story_agent_service().preview_event_retention(
            _agent_project_id(project_id), session_id, through_sequence=through_sequence
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/diagnostics", tags=["Agent"])
async def get_agent_session_diagnostics(
    session_id: str,
    project_id: str | None = None,
):
    """Return bounded runtime diagnostics without reading manuscript content."""
    try:
        project_story_store = get_story_store(_agent_project_id(project_id))
        return AgentDiagnosticsService(project_story_store).session_report(session_id)
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get(
    "/agent/sessions/{session_id}/events/stream",
    tags=["Agent"],
    response_class=ServerSentEventResponse,
)
async def stream_agent_events(
    session_id: str,
    request: Request,
    project_id: str | None = None,
    after: int = 0,
    cursor: str | None = None,
):
    resolved_project_id = _agent_project_id(project_id)
    service = get_story_agent_service()
    if cursor is not None and request.headers.get("x-agent-event-protocol") != str(
        AGENT_EVENT_RECOVERY_PROTOCOL_VERSION
    ):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "event_recovery_protocol_required",
                "message": "event cursor recovery protocol header is required",
            },
        )
    try:
        stream_context = service.resolve_event_stream_context(
            resolved_project_id, session_id, after=after, cursor=cursor
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc

    async def iterator():
        try:
            async for event in service.events_stream(
                resolved_project_id,
                session_id,
                after=stream_context["resume_after"],
                cursor=cursor,
            ):
                if await request.is_disconnected():
                    break
                # 唤醒帧**没有 sequence**：它不是一个事件位置，只是「去重读」的信号。
                # 以前这里直接 `int(event["sequence"])`，唤醒帧会让整个流抛 TypeError 断掉
                # （`plan-authoring.spec.ts` 的「已暂停」永远等不到，因为流已经死了）。
                sequence = event.get("sequence")
                if sequence is None:
                    payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
                    yield f"event: {event['type']}\ndata: {payload}\n\n"
                    continue
                cursor_id = service.encode_event_cursor(
                    resolved_project_id,
                    session_id,
                    stream_context["epoch"],
                    int(sequence),
                )
                payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
                yield f"id: {cursor_id}\nevent: {event['type']}\ndata: {payload}\n\n"
        except AgentEventCursorExpired as exc:
            payload = json.dumps(
                {
                    "sequence": int(exc.recovery["watermark"]),
                    "type": "recovery_required",
                    "recovery": exc.recovery,
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )
            yield f"event: recovery_required\ndata: {payload}\n\n"

    return StreamingResponse(
        iterator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@api_router.post("/agent/sessions/{session_id}/turns/{turn_id}/interaction", tags=["Agent"])
async def resolve_agent_interaction(
    session_id: str,
    turn_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentInteractionRequest, data)
    approved = request_model.approved
    if request_model.decision is not None:
        approved = request_model.decision == "approve"
    try:
        return await get_story_agent_service().resolve_interaction(
            _agent_project_id(project_id),
            session_id,
            turn_id,
            approved=approved,
            answer=request_model.answer,
            reason=request_model.reason,
            interaction_id=request_model.interaction_id,
            tool_call_id=request_model.tool_call_id,
            version=request_model.version,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/turns/{turn_id}/cancel", tags=["Agent"])
async def cancel_agent_turn(
    session_id: str,
    turn_id: str,
    project_id: str | None = None,
):
    try:
        return await get_story_agent_service().cancel(_agent_project_id(project_id), session_id, turn_id)
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/turns/{turn_id}/child-runs/cancel", tags=["Agent"])
async def cancel_agent_turn_child_runs(
    session_id: str,
    turn_id: str,
    project_id: str | None = None,
):
    """作者取消这一回合的只读子任务：孩子停、预留还回去，父任务带着「已取消」继续。"""

    try:
        return await get_story_agent_service().cancel_child_runs(
            _agent_project_id(project_id), session_id, turn_id
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/turns/{turn_id}/child-runs/{child_run_id}/cancel", tags=["Agent"])
async def cancel_agent_child_run(
    session_id: str,
    turn_id: str,
    child_run_id: str,
    project_id: str | None = None,
):
    """取消**单个**只读子任务：兄弟与父任务不受影响；重复调用幂等。"""

    try:
        return await get_story_agent_service().cancel_child_run(
            _agent_project_id(project_id), session_id, turn_id, child_run_id
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/turns/{turn_id}/child-runs/{child_run_id}/result", tags=["Agent"])
async def read_agent_child_result(
    session_id: str,
    turn_id: str,
    child_run_id: str,
    project_id: str | None = None,
    offset: int = 0,
    limit: int = 20000,
):
    """分片读回长结论（行里只有有界预览）；摘要与归属都在服务端核对。"""

    try:
        return await get_story_agent_service().read_child_result(
            _agent_project_id(project_id), session_id, turn_id, child_run_id, offset=offset, limit=limit
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/turns/{turn_id}/retry", tags=["Agent"])
async def retry_agent_turn(
    session_id: str,
    turn_id: str,
    project_id: str | None = None,
):
    try:
        return await get_story_agent_service().retry(
            _agent_project_id(project_id),
            session_id,
            turn_id,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/turns/{turn_id}/regenerate", tags=["Agent"])
async def regenerate_agent_turn(
    session_id: str,
    turn_id: str,
    project_id: str | None = None,
):
    try:
        return await get_story_agent_service().regenerate(
            _agent_project_id(project_id),
            session_id,
            turn_id,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.put(
    "/agent/sessions/{session_id}/turns/{turn_id}/attempts/{attempt_id}/feedback",
    tags=["Agent"],
)
async def set_agent_answer_feedback(
    session_id: str,
    turn_id: str,
    attempt_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentAnswerFeedbackRequest, data)
    try:
        return get_story_agent_service().set_answer_feedback(
            _agent_project_id(project_id),
            session_id,
            turn_id,
            attempt_id,
            request_model.rating,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/turns/{turn_id}/operations", tags=["Agent"])
async def list_agent_operations(
    session_id: str,
    turn_id: str,
    project_id: str | None = None,
):
    try:
        return {
            "operations": get_story_agent_service().list_operations(
                _agent_project_id(project_id), session_id, turn_id
            )
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/turns/{turn_id}/operations/{operation_id}/reconcile", tags=["Agent"])
async def reconcile_agent_operation(
    session_id: str,
    turn_id: str,
    operation_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentOperationReconcileRequest, data)
    try:
        return await get_story_agent_service().reconcile_operation(
            _agent_project_id(project_id),
            session_id,
            turn_id,
            operation_id,
            decision=request_model.decision,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/goal", tags=["Agent"])
async def get_agent_goal(session_id: str, project_id: str | None = None):
    from ...agent_goals import goal_service_for_runtime, snapshot_payload

    try:
        from ...agent_goals import goal_evidence_for_runtime

        resolved = _agent_project_id(project_id)
        snapshot = await goal_service_for_runtime().read_goal(resolved, session_id)
        payload = snapshot_payload(snapshot)
        if payload is not None:
            payload["evidence"] = goal_evidence_for_runtime().list(
                resolved, session_id, payload["goal"]["id"]
            )
        return {"goal": payload}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/goal", tags=["Agent"])
async def create_agent_goal(session_id: str, data: dict, project_id: str | None = None):
    from yanxu_harness.goals import GoalRefused

    from ...agent_goals import goal_payload, goal_service_for_runtime

    objective = str(data.get("objective") or "").strip()
    if not objective:
        raise HTTPException(status_code=422, detail={"code": "invalid_goal", "message": "objective is required"})
    max_rounds = data.get("max_rounds")
    try:
        record = await goal_service_for_runtime().create_goal(
            namespace=_agent_project_id(project_id),
            session_id=session_id,
            objective=objective,
            principal="author",
            request_id=f"http:create:{session_id}:{uuid.uuid4().hex}",
            max_rounds=max_rounds,
            origin="host",
        )
        return {"goal": goal_payload(record)}
    except GoalRefused as exc:
        status = 409 if exc.reason_code == "goal_conflict" else 400
        raise HTTPException(status_code=status, detail={"code": exc.reason_code, "message": str(exc)}) from exc


@api_router.post("/agent/sessions/{session_id}/goal/action", tags=["Agent"])
async def update_agent_goal(session_id: str, data: dict, project_id: str | None = None):
    from yanxu_harness.goals import GoalRefused

    from ...agent_goals import goal_payload, goal_service_for_runtime

    action = str(data.get("action") or "").strip()
    if action not in {"edit", "pause", "resume", "complete", "blocked", "cancel"}:
        raise HTTPException(status_code=422, detail={"code": "invalid_goal", "message": "unknown action"})
    from ...agent_goals import goal_evidence_for_runtime

    resolved = _agent_project_id(project_id)
    service = goal_service_for_runtime()
    live = await service.read_live_goal(resolved, session_id)
    if live is None:
        raise HTTPException(status_code=404, detail={"code": "goal_not_found", "message": "no live goal"})
    evidence = goal_evidence_for_runtime()
    if action == "complete" and not data.get("confirm") and not evidence.list(resolved, session_id, live.goal_id):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "goal_evidence_required",
                "message": "完成目标前需要至少一条证据，或在目标面板由作者确认。",
            },
        )
    if action == "complete" and data.get("confirm"):
        evidence.add(
            resolved, session_id, live.goal_id,
            kind="author_confirmation", summary=str(data.get("summary") or "作者确认完成"),
        )
    try:
        record = await service.update_goal(
            resolved,
            session_id,
            action=action,
            expected_version=int(data.get("expected_version") or live.control_version),
            principal="author",
            request_id=f"http:{action}:{session_id}:{uuid.uuid4().hex}",
            objective=data.get("objective"),
            summary=data.get("summary"),
            blocked_reason=data.get("blocked_reason"),
            origin="host",
        )
        return {"goal": goal_payload(record)}
    except GoalRefused as exc:
        status = 409 if exc.reason_code in {"version_conflict", "goal_terminal", "goal_conflict"} else 400
        raise HTTPException(status_code=status, detail={"code": exc.reason_code, "message": str(exc)}) from exc


@api_router.post("/agent/sessions/{session_id}/goal/drive", tags=["Agent"])
async def drive_agent_goal(session_id: str, data: dict, project_id: str | None = None):
    """Explicitly advance the active goal by a bounded number of rounds."""
    from yanxu_harness.goals import GoalDriver, GoalRefused

    from ...agent_goal_launcher import AgentServiceRoundLauncher
    from ...agent_goals import goal_payload, goal_service_for_runtime

    resolved = _agent_project_id(project_id)
    service = goal_service_for_runtime()
    launcher = AgentServiceRoundLauncher(get_story_agent_service(), resolved, session_id)
    driver = GoalDriver(service, launcher)
    try:
        report = await driver.drive(
            namespace=resolved,
            session_id=session_id,
            principal="author",
            max_rounds=max(1, min(int(data.get("max_rounds") or 1), 8)),
        )
    except GoalRefused as exc:
        raise HTTPException(status_code=409, detail={"code": exc.reason_code, "message": str(exc)}) from exc
    return {
        "stop": report.stop.value,
        "detail": report.detail,
        "rounds_started": report.rounds_started,
        "goal": goal_payload(report.goal) if report.goal is not None else None,
    }


@api_router.post("/agent/sessions/{session_id}/goal/evidence", tags=["Agent"])
async def add_agent_goal_evidence(session_id: str, data: dict, project_id: str | None = None):
    from ...agent_goals import goal_evidence_for_runtime, goal_service_for_runtime

    resolved = _agent_project_id(project_id)
    live = await goal_service_for_runtime().read_live_goal(resolved, session_id)
    if live is None:
        raise HTTPException(status_code=404, detail={"code": "goal_not_found", "message": "no live goal"})
    try:
        row = goal_evidence_for_runtime().add(
            resolved, session_id, live.goal_id,
            kind=str(data.get("kind") or "note"),
            summary=str(data.get("summary") or ""),
            command=str(data.get("command") or ""),
        )
    except Exception as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_evidence", "message": str(exc)}) from exc
    return {"evidence": row}
