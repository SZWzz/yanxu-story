"""Project-scoped notification inbox HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, Query

from ...bootstrap.runtime import current_runtime
from ...http.errors import story_http_error
from ...notifications import NotificationService
from ...project_context import existing_context_for_runtime
from ...story_state import StoryStateError


api_router = APIRouter(
    prefix="/projects/{project_id}/notifications",
    tags=["notifications"],
)


def _service(project_id: str) -> NotificationService:
    context = existing_context_for_runtime(current_runtime(), project_id)
    return NotificationService(context.story_store)


@api_router.get("")
def list_notifications(
    project_id: str,
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
    unread_only: bool = False,
):
    try:
        return _service(project_id).list(
            limit=limit, cursor=cursor, unread_only=unread_only
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/read-all")
def mark_all_notifications_read(project_id: str):
    try:
        return _service(project_id).mark_all_read()
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/{notification_id}/read")
def mark_notification_read(project_id: str, notification_id: str):
    try:
        return _service(project_id).mark_read(notification_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/{notification_id}")
def dismiss_notification(project_id: str, notification_id: str):
    try:
        return _service(project_id).dismiss(notification_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc
