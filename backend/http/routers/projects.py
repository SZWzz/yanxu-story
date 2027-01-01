"""Project catalog and lifecycle HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from ...bootstrap.runtime import current_runtime
from ...project_backup_service import (
    BackupError,
    import_project_backup as _import_project_backup,
    resolve_backup_download_path as _resolve_backup_download_path,
)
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
    from ...story_creation_guidance import book_settings_available, latest_creation_suggestion, read_creation_guide

    try:
        context = existing_context_for_runtime(current_runtime(), project_id)
        guide = read_creation_guide(context.story_store, context.notes_root, session_id)
        guide["book_settings_available"] = book_settings_available(context.story_store.project_id)
        if session_id and (suggestion := latest_creation_suggestion(context.story_store, session_id, guide)):
            guide["suggestion"] = suggestion
        return guide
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


@api_router.get("/projects/backups/download", tags=["Story Control"])
async def download_project_backup(filename: str, project_id: str | None = None):
    try:
        path = _resolve_backup_download_path(current_runtime(), project_id, filename)
    except (StoryStateError, BackupError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="backup file not found")
    return FileResponse(path, media_type="application/zip", filename=path.name)


@api_router.post("/projects/backups/import", tags=["Story Control"])
async def import_project_backup_route(
    file: UploadFile = File(...),
    target_name: str = Form(""),
    project_id: str | None = None,
):
    try:
        data = await file.read()
        return _import_project_backup(
            current_runtime(),
            project_id,
            file.filename,
            data,
            target_name or None,
        )
    except (StoryStateError, BackupError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@api_router.get("/story/projects/{project_id}/creation-guide/operations/{operation_id}", tags=["Story"])
async def story_creation_guide_operation(project_id: str, operation_id: str, session_id: str):
    from ...project_context import existing_context_for_runtime
    from ...story_creation_guidance import creation_guide_operation

    try:
        context = existing_context_for_runtime(current_runtime(), project_id)
        return creation_guide_operation(context.story_store, session_id, operation_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc
