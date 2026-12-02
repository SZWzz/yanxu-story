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


@api_router.get("/story/projects/{project_id}/onboarding", tags=["Story"])
async def story_project_onboarding(project_id: str):
    from ...project_onboarding import project_readiness

    try:
        return project_readiness(current_runtime(), project_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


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


@api_router.get("/story/projects/{project_id}/creation-guide", tags=["Story"])
async def story_creation_guide(project_id: str, session_id: str | None = None):
    from ...project_context import existing_context_for_runtime
    from ...story_creation_guidance import read_creation_guide

    try:
        context = existing_context_for_runtime(current_runtime(), project_id)
        return read_creation_guide(context.story_store, context.notes_root, session_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/projects/{project_id}/creation-guide/actions", tags=["Story"])
async def story_creation_guide_action(project_id: str, data: dict):
    from ...project_context import existing_context_for_runtime
    from ...story_creation_guidance import creation_guide_action

    try:
        context = existing_context_for_runtime(current_runtime(), project_id)
        return creation_guide_action(context.story_store, context.notes_root, data)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/projects/{project_id}/creation-guide/operations/{operation_id}", tags=["Story"])
async def story_creation_guide_operation(project_id: str, operation_id: str, session_id: str):
    from ...project_context import existing_context_for_runtime
    from ...story_creation_guidance import creation_guide_operation

    try:
        context = existing_context_for_runtime(current_runtime(), project_id)
        return creation_guide_operation(context.story_store, session_id, operation_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc
