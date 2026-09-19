"""HTTP and public DTO contracts for Agent v2.

These models deliberately separate browser input from server-owned provider,
model, tool, and execution authority.  The public mappers are allowlists so a
new internal Store column cannot accidentally become a browser API field.
"""

from __future__ import annotations

from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field

from .agent_limits import bounded_value


class AgentRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentSessionRequest(AgentRequestModel):
    chapter_id: str | None = Field(default=None, max_length=200)
    context: dict[str, Any] = Field(default_factory=dict)
    title: str = Field(default="", max_length=160)
    authorization_mode: Literal["ask", "auto", "full"] = "ask"


class AgentAuthorizationRequest(AgentRequestModel):
    authorization_mode: Literal["ask", "auto", "full"]


class AgentMessageRequest(AgentRequestModel):
    request_id: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=1, max_length=20_000)
    chapter_id: str | None = Field(default=None, max_length=200)
    context: dict[str, Any] = Field(default_factory=dict)


class AgentInteractionRequest(AgentRequestModel):
    interaction_id: str | None = Field(default=None, max_length=200)
    tool_call_id: str | None = Field(default=None, max_length=200)
    version: int | None = Field(default=None, ge=1, le=1_000_000)
    approved: bool | None = None
    decision: Literal["approve", "reject"] | None = None
    answer: str | None = Field(default=None, max_length=8_000)
    reason: str = Field(default="", max_length=1_000)


class AgentOperationReconcileRequest(AgentRequestModel):
    decision: Literal["applied", "not_applied"]


class AgentShortTermMemoryRequest(AgentRequestModel):
    content: str = Field(min_length=1, max_length=200_000)
    expected_revision: int | None = Field(default=None, ge=0, le=1_000_000)


class AgentLongTermMemoryRequest(AgentRequestModel):
    kind: Literal["preference", "workflow", "lesson", "episode", "constraint", "summary"]
    content: str = Field(min_length=1, max_length=20_000)
    title: str = Field(default="", max_length=240)
    summary: str = Field(default="", max_length=2_000)
    confidence: float = Field(default=0.5, ge=0, le=1)


class AgentMemoryRevisionRequest(AgentRequestModel):
    expected_revision: int = Field(ge=1, le=1_000_000)


def public_pending(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, Mapping):
        return None
    result: dict[str, Any] = {}
    for key in ("id", "batch_id", "kind", "version", "expires_at", "items"):
        if key in value:
            result[key] = value[key]
    items = []
    for item in value.get("items") or []:
        if not isinstance(item, Mapping):
            continue
        projected = {
            key: item[key]
            for key in ("interaction_id", "tool_call_id", "tool_name", "kind", "status", "args", "preview", "metadata", "version", "expires_at")
            if key in item
        }
        items.append(bounded_value(projected, 12_000))
    result["items"] = items
    return bounded_value(result, 24_000)


def public_session(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    allowed = (
        "id", "project_id", "agent_id", "chapter_id", "title", "context", "authorization_mode",
        "created_at", "updated_at"
    )
    return bounded_value({key: value[key] for key in allowed if key in value}, 32_000)


def public_turn(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    allowed = (
        "id", "session_id", "project_id", "request_id", "prompt", "chapter_id", "context",
        "status", "assistant_text", "pending_interaction", "error_code", "error_message",
        "attempt_count", "created_at", "updated_at", "version",
    )
    projected = {key: value[key] for key in allowed if key in value}
    if "pending_interaction" in projected:
        projected["pending_interaction"] = public_pending(projected["pending_interaction"])
    return bounded_value(projected, 64_000)


def public_event(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    allowed = ("id", "session_id", "project_id", "turn_id", "sequence", "type", "status", "payload", "created_at")
    projected = {key: value[key] for key in allowed if key in value}
    if "payload" in projected:
        projected["payload"] = bounded_value(projected["payload"], 12_000)
    return bounded_value(projected, 16_000)


def public_operation(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    allowed = (
        "operation_id", "turn_id", "tool_call_id", "tool_name", "status",
        "result", "error", "created_at", "updated_at",
    )
    projected = {key: value[key] for key in allowed if key in value}
    preview = value.get("preview")
    if isinstance(preview, Mapping):
        projected["preview"] = bounded_value(
            {
                key: preview[key]
                for key in (
                    "operation", "summary", "target", "risk", "reversible",
                    "before_hash", "after_hash", "diff", "cwd", "timeout_seconds",
                )
                if key in preview
            },
            16_000,
        )
    return bounded_value(projected, 24_000)
