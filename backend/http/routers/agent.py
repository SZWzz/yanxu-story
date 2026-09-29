"""Agent memory, session, artifact and event-stream HTTP routes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import ValidationError

from ...agent_contracts import (
    AgentArtifactApplyRequest,
    AgentArtifactReviseRequest,
    AgentAuthorizationRequest,
    AgentInteractionRequest,
    AgentLongTermMemoryRequest,
    AgentMemoryRevisionRequest,
    AgentMessageRequest,
    AgentOperationReconcileRequest,
    AgentSessionRequest,
    AgentSessionUpdateRequest,
    AgentShortTermMemoryRequest,
    public_artifact,
)
from ...agent_host import get_story_agent_service
from ...agent_memory import AgentMemoryConflict, AgentMemoryStore
from ...agent_service import AgentContextPreviewConflict
from ...agent_store import AgentConflict, AgentExpired
from ...bootstrap.runtime import current_runtime
from ...http.errors import story_http_error
from ...project_context import story_store_for_runtime
from ...story_state import StoryStateError

api_router = APIRouter()


class ServerSentEventResponse(StreamingResponse):
    """Document the same event-stream media type emitted by the route."""

    media_type = "text/event-stream"


def get_story_store(project_id: str | None = None):
    """Resolve story data within the active app runtime."""

    return story_store_for_runtime(current_runtime(), project_id)


def _runtime_project_id() -> str:
    return current_runtime().project_id


def _agent_project_id(project_id: str | None) -> str:
    """Resolve the URL-scoped project; request JSON can never override it."""

    return str(project_id or _runtime_project_id()).strip() or _runtime_project_id()


def _agent_http_error(error: Exception) -> HTTPException:
    if isinstance(error, AgentExpired):
        return HTTPException(status_code=410, detail="agent interaction expired")
    if isinstance(error, AgentMemoryConflict):
        return HTTPException(status_code=409, detail=str(error) or "agent memory state conflict")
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


@api_router.get("/agent/memory", tags=["Agent"])
async def get_agent_memory(
    project_id: str | None = None,
    query: str = "",
    limit: int = 20,
):
    try:
        resolved_project_id = _agent_project_id(project_id)
        memory = AgentMemoryStore(get_story_store(resolved_project_id))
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
            ("status", request_model.status),
        )
        if value is not None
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
    if request_model.workflow:
        # The task the author picked travels with the turn: it shapes the artifact the run
        # produces, and the timeline can still say which task a past turn was.
        context["workflow"] = request_model.workflow
    try:
        submission = await get_story_agent_service().submit_message(
            _agent_project_id(project_id),
            session_id,
            request_id=request_model.request_id,
            content=request_model.content,
            chapter_id=request_model.chapter_id,
            context=context,
        )
        return JSONResponse(
            status_code=202 if submission.created else 200,
            content={"created": submission.created, "session": submission.session, "turn": submission.turn},
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/context-preview", tags=["Agent"])
async def preview_agent_context(session_id: str, data: dict, project_id: str | None = None):
    """Build the Agent's context preview with the same server budget used by its turn."""
    try:
        return get_story_agent_service().preview_context(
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
):
    resolved_project_id = _agent_project_id(project_id)
    service = get_story_agent_service()
    try:
        service.timeline(resolved_project_id, session_id, after=after)
    except Exception as exc:
        raise _agent_http_error(exc) from exc

    async def iterator():
        async for event in service.events_stream(resolved_project_id, session_id, after=after):
            if await request.is_disconnected():
                break
            payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
            yield f"id: {event['sequence']}\nevent: {event['type']}\ndata: {payload}\n\n"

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
