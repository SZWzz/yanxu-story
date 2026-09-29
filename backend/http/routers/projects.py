"""Project catalog and lifecycle HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter

from ...bootstrap.runtime import current_runtime
from ...project_context import notes_dir_for_runtime
from ...project_service import (
    claim_project as _claim_project,
    create_project as _create_project,
    delete_project as _delete_project,
    list_projects as _list_projects,
)
from ...story_state import StoryStateError
from ..errors import story_http_error

api_router = APIRouter()


def ensure_story_project_document_structure(project_id: str) -> str:
    """Provision the author-visible document root for a newly known project."""

    return notes_dir_for_runtime(current_runtime(), project_id, create=True)


@api_router.get("/story/projects", tags=["Story"])
async def list_story_projects():
    try:
        return _list_projects(current_runtime())
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/projects", tags=["Story"])
async def create_story_project(data: dict):
    try:
        return _create_project(current_runtime(), data)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/projects/{project_id}", tags=["Story"])
async def delete_story_project(project_id: str, data: dict | None = None):
    """Delete an explicit project after an author-confirmed request."""

    runtime = current_runtime()
    try:
        return _delete_project(runtime, project_id, data)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/projects/{project_id}/claim", tags=["Story"])
async def claim_story_project(project_id: str, data: dict):
    try:
        return _claim_project(current_runtime(), project_id, data)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc
