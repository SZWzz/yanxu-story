"""Author-controlled chapter queues. Confirmation always goes through /plot-graphs."""

from __future__ import annotations

from typing import Literal
from fastapi import APIRouter

from ...story_plot_batch import PlotBatchService
from .plot_graphs import Change, Command, PlotRoute, _require_session, _service

api_router = APIRouter(prefix="/story/plot-batches", route_class=PlotRoute, tags=["Plot"])


class CreateBatch(Command):
    session_id: str
    chapter_ids: list[str]
    mode: Literal["step", "continuous"] = "step"


@api_router.post("")
def create_batch(project_id: str, body: CreateBatch):
    service = PlotBatchService(_service(project_id))
    _require_session(project_id, body.session_id)
    return service.create(**body.model_dump())


@api_router.get("")
def list_batches(project_id: str, session_id: str):
    return {"items": PlotBatchService(_service(project_id)).list_session(session_id)}


@api_router.get("/{batch_id}")
def get_batch(project_id: str, batch_id: str):
    return PlotBatchService(_service(project_id)).get(batch_id)


@api_router.post("/{batch_id}/{action}")
def command_batch(project_id: str, batch_id: str, action: Literal["pause", "resume", "cancel"], body: Change):
    return PlotBatchService(_service(project_id)).command(batch_id, action, **body.model_dump())
