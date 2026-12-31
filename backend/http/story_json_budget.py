"""Bound JSON payloads for author-facing story APIs."""

from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute

MAX_STORY_JSON_RESPONSE_BYTES = 512 * 1024
# Record write responses echo their normalized source data and add server-owned IDs,
# revisions and timestamps. Reserve 32 KiB for that server-owned envelope.
MAX_STORY_JSON_WRITE_REQUEST_BYTES = MAX_STORY_JSON_RESPONSE_BYTES - 32 * 1024
# 蓝图详情/写入与目录投影各有更小的 Cap（target contract §1.3）：它们是**同一 owner 的
# 参数**，不是第二套预算实现。
BLUEPRINT_JSON_BYTES = 320 * 1024
BLUEPRINT_DIRECTORY_BYTES = 64 * 1024
PLOT_JSON_BYTES = 320 * 1024
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def story_json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _budget_error(status_code: int, code: str, message: str, **metadata: Any) -> JSONResponse:
    detail: dict[str, Any] = {"code": code, "message": message}
    detail.update({key: value for key, value in metadata.items() if value is not None})
    return JSONResponse(status_code=status_code, content={"detail": detail})


def _resource_id(response: Response) -> str | None:
    body = getattr(response, "body", None)
    if not isinstance(body, bytes):
        return None
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        return None
    value = payload.get("id") if isinstance(payload, dict) else None
    return value if isinstance(value, str) and value else None


class StoryRecordBudgetRoute(APIRoute):
    """Reject large record writes before side effects and bound JSON responses.

    The caps are class attributes so a narrower surface can reuse **this** owner
    instead of growing a second budget implementation: the blueprint routes need a
    smaller detail budget (320 KiB) and a 64 KiB directory projection, and they get
    it by subclassing and overriding the two numbers.
    """

    max_request_bytes = MAX_STORY_JSON_WRITE_REQUEST_BYTES
    max_response_bytes = MAX_STORY_JSON_RESPONSE_BYTES

    def get_route_handler(self):
        route_handler = super().get_route_handler()
        max_request_bytes = self.max_request_bytes
        max_response_bytes = self.max_response_bytes

        async def bounded_route_handler(request: Request) -> Response:
            if request.method in _WRITE_METHODS:
                content_length = request.headers.get("content-length")
                if content_length is not None:
                    try:
                        declared_length = int(content_length)
                    except ValueError:
                        declared_length = None
                    if declared_length is not None and declared_length > max_request_bytes:
                        return _budget_error(
                            413,
                            "request_too_large",
                            f"Story record writes are limited to {max_request_bytes} UTF-8 JSON bytes; narrow the change and retry.",
                            limit_bytes=max_request_bytes,
                        )
                request_body = await request.body()
                if len(request_body) > max_request_bytes:
                    return _budget_error(
                        413,
                        "request_too_large",
                        f"Story record writes are limited to {max_request_bytes} UTF-8 JSON bytes; narrow the change and retry.",
                        actual_bytes=len(request_body),
                        limit_bytes=max_request_bytes,
                    )

            response = await route_handler(request)
            content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            body = getattr(response, "body", None)
            if content_type.endswith("json") and isinstance(body, bytes) and len(body) > max_response_bytes:
                if request.method in _WRITE_METHODS and 200 <= response.status_code < 300:
                    return _budget_error(
                        503,
                        "outcome_unknown",
                        "The story write may have completed, but its receipt exceeds the response limit. Refresh the affected record before retrying.",
                        resource_id=_resource_id(response),
                        response_bytes=len(body),
                        limit_bytes=max_response_bytes,
                    )
                return _budget_error(
                    413,
                    "response_too_large",
                    f"This story response exceeds {max_response_bytes} bytes. Narrow the filters or request a smaller page; stored evidence was not truncated.",
                    response_bytes=len(body),
                    limit_bytes=max_response_bytes,
                )
            return response

        return bounded_route_handler


def check_story_json_response(payload: Any) -> Any:
    """Keep non-router JSON owners within the shared story response budget."""
    size = len(story_json_bytes(payload))
    if size > MAX_STORY_JSON_RESPONSE_BYTES:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "response_too_large",
                "message": (
                    "This story response exceeds 512 KiB. Narrow filters or load a smaller page; "
                    "the stored report or candidate was not truncated."
                ),
                "response_bytes": size,
                "limit_bytes": MAX_STORY_JSON_RESPONSE_BYTES,
            },
        )
    return payload


def _payload_resource_id(payload: Any) -> str | None:
    if not isinstance(payload, dict):
        return None
    value = payload.get("id")
    if isinstance(value, str) and value:
        return value
    for key in ("commit", "record", "candidate", "audit", "resource"):
        nested = payload.get(key)
        if isinstance(nested, dict):
            value = nested.get("id")
            if isinstance(value, str) and value:
                return value
    return None


def check_story_json_write_response(payload: Any) -> Any:
    """Return a bounded write receipt or report an unknown post-write outcome."""
    resource_id = _payload_resource_id(payload)
    try:
        size = len(story_json_bytes(payload))
    except (TypeError, ValueError, RecursionError) as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "outcome_unknown",
                "message": (
                    "The story write may have completed, but its receipt could not be serialized. "
                    "Refresh the affected record before retrying."
                ),
                "resource_id": resource_id,
                "limit_bytes": MAX_STORY_JSON_RESPONSE_BYTES,
            },
        ) from exc
    if size > MAX_STORY_JSON_RESPONSE_BYTES:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "outcome_unknown",
                "message": (
                    "The story write may have completed, but its receipt exceeds the 512 KiB response limit. "
                    "Refresh the affected record before retrying."
                ),
                "resource_id": resource_id,
                "response_bytes": size,
                "limit_bytes": MAX_STORY_JSON_RESPONSE_BYTES,
            },
        )
    return payload


async def require_story_json_write_budget(request: Request) -> None:
    """Preflight a non-router story write before its owner performs side effects."""
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            declared_length = int(content_length)
        except ValueError:
            declared_length = None
        if declared_length is not None and declared_length > MAX_STORY_JSON_WRITE_REQUEST_BYTES:
            raise HTTPException(
                status_code=413,
                detail={
                    "code": "request_too_large",
                    "message": (
                        f"Story record writes are limited to {MAX_STORY_JSON_WRITE_REQUEST_BYTES} "
                        "UTF-8 JSON bytes; narrow the change and retry."
                    ),
                    "limit_bytes": MAX_STORY_JSON_WRITE_REQUEST_BYTES,
                },
            )
    body = await request.body()
    if len(body) > MAX_STORY_JSON_WRITE_REQUEST_BYTES:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "request_too_large",
                "message": (
                    f"Story record writes are limited to {MAX_STORY_JSON_WRITE_REQUEST_BYTES} "
                    "UTF-8 JSON bytes; narrow the change and retry."
                ),
                "actual_bytes": len(body),
                "limit_bytes": MAX_STORY_JSON_WRITE_REQUEST_BYTES,
            },
        )
