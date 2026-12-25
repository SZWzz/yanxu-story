"""Stable HTTP error adapters shared by the domain routers."""

from __future__ import annotations

import logging

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from ..bootstrap.runtime import current_runtime
from ..story_narrative import NarrativeError
from ..story_state import StoryRevisionError, StoryStateError

logger = logging.getLogger("uvicorn.error")


def safe_error_message(error: Exception, user_message: str = "An error occurred") -> str:
    """Log details locally and expose them only when this app has debug enabled."""

    error_details = f"{type(error).__name__}: {error}"
    logger.error(error_details)
    if current_runtime().config.get("server", {}).get("debug", False):
        return error_details
    return user_message


async def http_exception_handler(request: Request, exc: HTTPException):
    """Keep API 401s JSON and redirect protected browser pages to login."""

    if exc.status_code == 401:
        if request.url.path.startswith("/api/"):
            return JSONResponse(status_code=401, content={"detail": exc.detail}, headers=exc.headers)
        return RedirectResponse(url="/login", status_code=303, headers=exc.headers)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers)


def story_http_error(error: StoryStateError) -> HTTPException:
    """Map Story state validation failures to the established HTTP shape."""

    if isinstance(error, StoryRevisionError):
        return HTTPException(
            status_code=error.status,
            detail={"code": error.code, "message": str(error)},
        )
    message = str(error)
    if "project not found" in message.lower():
        return HTTPException(status_code=404, detail={"code": "project_not_found", "message": message})
    return HTTPException(status_code=400, detail=message)


def narrative_http_error(error: Exception) -> HTTPException:
    """Return the established code/message shape for narrative director errors."""

    code = getattr(error, "code", None) or "invalid_payload"
    message = str(error)
    status_code = 404 if code in {
        "narrative_run_not_found",
        # P0-2：交付产物"记录在、文件没了"与"记录不存在"都是 404 —— 以前前者落到
        # `invalid_payload` 400，界面分不出"文件没了"和"请求写错了"。
        "delivery_artifact_not_found",
        "delivery_file_missing",
    } else 413 if code == "request_too_large" else 409 if code in {
        "card_stale",
        "stale_result",
        "revision_conflict",
        "narrative_idempotency_conflict",
        "outcome_unknown",
        "context_preview_stale",
        "context_required_budget",
    } else 400
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def workflow_http_error(error: Exception) -> HTTPException:
    """Map provider/job validation to a stable, non-secret API detail."""

    if isinstance(error, NarrativeError):
        return narrative_http_error(error)
    if isinstance(error, StoryStateError):
        return story_http_error(error)
    detail = getattr(error, "code", None) or str(error)
    status_code = getattr(error, "status", None)
    if not isinstance(status_code, int) or status_code < 400:
        status_code = 400
    return HTTPException(status_code=status_code, detail=detail)


_BLUEPRINT_STATUS = {
    "blueprint_not_found": 404,
    "chapter_not_found": 404,
    "blueprint_conflict": 409,
    "blueprint_stale": 409,
    "draft_conflict": 409,
    "operation_conflict": 409,
    "blueprint_cursor_stale": 409,
    "content_too_large": 413,
    "proposal_too_large": 413,
    "request_too_large": 413,
}


def blueprint_http_error(error: Exception) -> HTTPException:
    """蓝图错误映射：作用域/字段 400、不存在 404、冲突与陈旧 409、预算 413。

    错误正文只带稳定 code 与作者可读说明；不把隐藏目标的名称或引用内容回传给无权读取的调用方。
    """

    code = getattr(error, "code", None) or "blueprint_invalid"
    message = getattr(error, "message", None) or str(error)
    status_code = getattr(error, "status", None)
    if not isinstance(status_code, int) or status_code < 400:
        status_code = _BLUEPRINT_STATUS.get(code, 400)
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})
