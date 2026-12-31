"""Author-only chapter graph commands. No endpoint accepts generated authority."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from ...agent_host import get_story_agent_service
from ... import agent_plot_audit
from ...agent_plot_flow import dispatch_plot, require_generation, try_reconcile_turn
from ...agent_store import AgentConflict
from ...story_plot_rules import PlotError
from ...bootstrap.runtime import current_runtime
from ...project_context import existing_context_for_runtime
from ..story_json_budget import PLOT_JSON_BYTES, StoryRecordBudgetRoute


class PlotRoute(StoryRecordBudgetRoute):
    max_request_bytes = PLOT_JSON_BYTES
    max_response_bytes = PLOT_JSON_BYTES

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def run(request):
            try:
                return await handle(request)
            except PlotError as exc:
                raise HTTPException(exc.status_code, {"code": exc.code, "message": exc.message}) from exc
            except AgentConflict as exc:
                raise HTTPException(409, {"code": "plot_conflict", "message": str(exc)}) from exc

        return run


api_router = APIRouter(prefix="/story/plot-graphs", route_class=PlotRoute, tags=["Plot"])
Mode = Literal["new", "continue", "rewrite"]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation_id: str


class BlueprintSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    content_hash: str
    adopted_revision_id: str | None
    book_revision_id: str | None
    draft_revision: int | None


class Create(Command):
    chapter_id: str
    title: str = ""
    session_id: str = ""
    mode: Mode = "continue"
    blueprint_draft_id: str = ""
    expected_blueprint: BlueprintSelection | None = None
    content: dict[str, Any] | None = None


class Change(Command):
    expected_revision: int


class Save(Change):
    content: dict[str, Any]
    rebind: bool = False
    blueprint_draft_id: str = ""
    expected_blueprint: BlueprintSelection | None = None


class AuditRequest(Change):
    session_id: str
    retry_audit_id: str = ""


class CancelAudit(Change):
    session_id: str
    audit_id: str


class Resolve(Change):
    accept: bool
    node_ids: list[str] | None = None


class Confirm(Change):
    session_id: str
    route_id: str
    mode: Mode


class ForkRange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    graph_id: str
    revision: int
    route_id: str
    node_ids: list[str]


class Alternatives(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    chapter_id: str
    sandbox_id: str
    branch_ids: list[str]
    session_id: str = ""
    graph_ref: ForkRange | None = None
    keep_ids: list[str] | None = None


class ImportAlternatives(Alternatives, Command):
    preview_hash: str


class ChapterProjection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    chapter_id: str
    expected_revision: int
    route_id: str
    mode: Literal["append", "replace"]


class ChapterDraft(ChapterProjection, Command):
    preview_hash: str


def _service(project_id: str):
    from ...story_plot import PlotService

    if not project_id.strip():
        raise PlotError("missing_project", "请选择项目。", 422)
    ctx = existing_context_for_runtime(current_runtime(), project_id)
    return PlotService(ctx.story_store, ctx.notes_root)


def _require_session(project_id, session_id):
    host = get_story_agent_service()
    session = host._store(project_id).get_session(session_id)
    if not session or session.get("archived"):
        raise PlotError("missing_session", "请选择当前项目中有效的会话。", 409)
    return host


@api_router.get("")
def list_graphs(project_id: str, chapter_id: str):
    return {"items": _service(project_id).list_graphs(chapter_id)}


@api_router.post("")
async def create_graph(project_id: str, body: Create):
    service = _service(project_id)
    if body.session_id:
        _require_session(project_id, body.session_id)
    return _edit(project_id, service, body.session_id, service.create, **body.model_dump())


@api_router.get("/operations/{operation_id}")
def check_operation(project_id: str, operation_id: str):
    return _service(project_id).operation(operation_id)


@api_router.post("/alternatives/preview")
def preview_alternatives(project_id: str, body: Alternatives):
    if body.session_id:
        _require_session(project_id, body.session_id)
    return _service(project_id).preview_alternatives(**body.model_dump())


@api_router.post("/alternatives")
def import_alternatives(project_id: str, body: ImportAlternatives):
    if body.session_id:
        _require_session(project_id, body.session_id)
    return _service(project_id).import_alternatives(**body.model_dump())


@api_router.post("/{graph_id}/chapter-preview")
def preview_chapter(project_id: str, graph_id: str, body: ChapterProjection):
    return _service(project_id).preview_chapter(graph_id=graph_id, **body.model_dump())


@api_router.post("/{graph_id}/chapter-draft")
def return_chapter(project_id: str, graph_id: str, body: ChapterDraft):
    return _service(project_id).return_chapter(graph_id=graph_id, **body.model_dump())


@api_router.get("/session/{session_id}")
def session_graphs(project_id: str, session_id: str):
    return {"items": _service(project_id).list_session(session_id)}


@api_router.get("/{graph_id}")
def graph(project_id: str, graph_id: str):
    service = _service(project_id)
    row = service.get(graph_id)
    if row["status"] in ("confirmed_pending", "drafting"):
        host = get_story_agent_service()
        try_reconcile_turn(host, project_id, host._store(project_id), graph=row)
        return service.get(graph_id)
    return row


def _edit(project_id, service, sid, mutation, **kwargs):
    from ...agent_plot_flow import generation_paused

    host = None
    if sid and not generation_paused():
        host = get_story_agent_service()
        session = host._store(project_id).get_session(sid)
        if session and not session.get("archived"):
            service.audit_mode = session.get("authorization_mode") or "ask"
    graph = mutation(**kwargs)
    if host and graph.get("audit_status") == "queued":
        agent_plot_audit.schedule(host, project_id, graph["audit_id"], debounce=True)
    return graph


@api_router.patch("/{graph_id}")
async def update_graph(project_id: str, graph_id: str, body: Save):
    service = _service(project_id)
    sid = service.get(graph_id)["session_id"]
    return _edit(project_id, service, sid, service.save, graph_id=graph_id, **body.model_dump())


@api_router.get("/{graph_id}/continuity")
def graph_continuity(project_id: str, graph_id: str, session_id: str = ""):
    return _service(project_id).continuity(graph_id, session_id=session_id)


@api_router.get("/{graph_id}/audit")
def audit(project_id: str, graph_id: str):
    return _service(project_id).audits.report(graph_id)


@api_router.post("/{graph_id}/audit")
async def request_audit(project_id: str, graph_id: str, body: AuditRequest):
    require_generation()
    host = _require_session(project_id, body.session_id)
    report = _service(project_id).audits.request(graph_id, **body.model_dump())
    if report["status"] == "queued":
        agent_plot_audit.schedule(host, project_id, report["id"])
    return report


@api_router.post("/{graph_id}/audit/cancel")
async def cancel_audit(project_id: str, graph_id: str, body: CancelAudit):
    host = _require_session(project_id, body.session_id)
    service = _service(project_id)
    report = service.audits.cancel(graph_id, body.audit_id, body.expected_revision, body.session_id)
    row = service.audits.get(body.audit_id)
    await agent_plot_audit.cancel_reviewers(host, project_id, body.session_id, row["parent_turn_id"], body.audit_id)
    return report


@api_router.get("/{graph_id}/revisions")
def revisions(project_id: str, graph_id: str):
    return {"items": _service(project_id).history(graph_id)}


@api_router.get("/{graph_id}/revisions/{revision}")
def revision(project_id: str, graph_id: str, revision: int):
    return _service(project_id).revision(graph_id, revision)


@api_router.get("/{graph_id}/changes")
def changes(project_id: str, graph_id: str, since: int):
    return _service(project_id).changes(graph_id, since)


@api_router.post("/{graph_id}/proposals/{proposal_id}/resolve")
async def resolve_proposal(project_id: str, graph_id: str, proposal_id: str, body: Resolve):
    service = _service(project_id)
    sid = service.get(graph_id)["session_id"]
    return _edit(project_id, service, sid, service.resolve, graph_id=graph_id, proposal_id=proposal_id, **body.model_dump())


@api_router.post("/{graph_id}/workflows/{workflow_id}/confirm")
async def confirm(project_id: str, graph_id: str, workflow_id: str, body: Confirm):
    if graph_id != workflow_id:
        raise PlotError("wrong_workflow", "剧情任务与图不匹配。", 409)
    service = _service(project_id)
    host = _require_session(project_id, body.session_id)
    require_generation()
    row = service.confirm(graph_id, **body.model_dump())
    if row["status"] not in ("confirmed_pending", "drafting"):
        return row
    try:
        result = await dispatch_plot(host, project_id, row)
    except (PlotError, AgentConflict):
        raise
    except (ValueError, KeyError, RuntimeError) as exc:
        # The confirmation is durable. Reconcile by the same operation on retry.
        raise HTTPException(
            503, {"code": "plot_dispatch_pending", "message": "已收到确认，请核对起草状态或重试原请求。"}
        ) from exc
    if result.get("outcome") == "outcome_unknown":
        raise HTTPException(
            409, {"code": "plot_dispatch_unknown", "message": "起草结果未知，请先核对会话与成果。系统不会自动重试。"}
        )
    if result["status"] == "review":
        raise HTTPException(
            409, {"code": "plot_dispatch_failed", "message": "起草失败或已取消。请核对剧情图后重新确认。"}
        )
    return result


@api_router.post("/{graph_id}/workflows/{workflow_id}/cancel")
def cancel(project_id: str, graph_id: str, workflow_id: str, body: Change):
    if graph_id != workflow_id:
        raise PlotError("wrong_workflow", "剧情任务与图不匹配。", 409)
    return _service(project_id).cancel(graph_id, **body.model_dump())
