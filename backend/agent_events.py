"""Stable, privacy-bounded StoryIDE events for the Agent Runtime.

PydanticAI events are an internal execution detail. This module is the only
boundary that turns them into durable product events, so database rows and
SSE clients never depend on PydanticAI's object layout or provider payloads.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re
from typing import Any, Mapping


EVENT_SCHEMA_VERSION = 1
EVENT_TYPES = frozenset(
    {
        "run_queued",
        "run_started",
        "context_ready",
        "model_started",
        "model_progress",
        "reasoning_summary",
        "tool_requested",
        "tool_started",
        "tool_finished",
        "approval_required",
        "approval_resolved",
        "final_message",
        "run_failed",
        "run_canceled",
        "run_outcome_unknown",
    }
)

_PAYLOAD_FIELDS: dict[str, frozenset[str]] = {
    "run_queued": frozenset({"request_id", "attempt_no"}),
    "run_started": frozenset({"attempt_no", "worker_id"}),
    "context_ready": frozenset({"fingerprint", "source_count", "retrieval"}),
    "model_started": frozenset({"provider", "model", "attempt_no"}),
    "model_progress": frozenset({"stage", "elapsed_ms", "request_count"}),
    "reasoning_summary": frozenset({"summary", "summary_key", "provider", "request_count", "tool_call_count"}),
    "tool_requested": frozenset(
        {"tool_name", "tool_call_id", "args_summary", "args_hash", "requires_confirmation"}
    ),
    "tool_started": frozenset({"tool_name", "tool_call_id"}),
    "tool_finished": frozenset(
        {"tool_name", "tool_call_id", "result_summary", "result_count", "truncated", "original_length", "reference"}
    ),
    "approval_required": frozenset({"approval_id", "batch_id", "tool_name", "tool_call_id", "preview", "risk_count"}),
    "approval_resolved": frozenset({"approval_id", "batch_id", "decision", "tool_name", "tool_call_id"}),
    "final_message": frozenset({"message_id", "content_summary", "content_length"}),
    "run_failed": frozenset({"code", "message", "retryable"}),
    "run_canceled": frozenset({"reason"}),
    "run_outcome_unknown": frozenset({"code", "message", "operation_id"}),
}

_SENSITIVE_KEY_PARTS = (
    "api_key",
    "apikey",
    "authorization",
    "secret",
    "password",
    "token",
    "headers",
    "request_body",
    "provider_body",
    "raw_response",
    "chain_of_thought",
    "thinking",
)
_SENSITIVE_TEXT = re.compile(
    r"(?i)(?:bearer\s+|(?:api[_ -]?key|authorization)\s*[=:]\s*(?:bearer\s+)?)[^\s,;]+"
)
_OPENAI_KEY = re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b")
_MAX_STRING_CHARS = 4_000
_MAX_PAYLOAD_CHARS = 20_000


class AgentEventError(ValueError):
    """Raised when a runtime event cannot be represented safely."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _sensitive_key(key: str) -> bool:
    normalized = key.strip().lower().replace("-", "_")
    return any(part in normalized for part in _SENSITIVE_KEY_PARTS)


def _redact_text(value: str) -> str:
    value = _SENSITIVE_TEXT.sub("[redacted]", value)
    value = _OPENAI_KEY.sub("[redacted]", value)
    return value[:_MAX_STRING_CHARS]


def _safe_value(value: Any, *, depth: int = 0) -> Any:
    if depth > 4:
        return "[truncated]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, Mapping):
        return {
            str(key)[:120]: _safe_value(item, depth=depth + 1)
            for key, item in list(value.items())[:100]
            if not _sensitive_key(str(key))
        }
    if isinstance(value, (list, tuple, set)):
        return [_safe_value(item, depth=depth + 1) for item in list(value)[:100]]
    return _redact_text(str(value))


def sanitize_payload(event_type: str, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Return an allowlisted and redacted JSON-compatible event payload."""

    if event_type not in EVENT_TYPES:
        raise AgentEventError(f"unsupported agent event type: {event_type}")
    if payload is None:
        return {}
    if not isinstance(payload, Mapping):
        raise AgentEventError("agent event payload must be an object")
    allowed = _PAYLOAD_FIELDS[event_type]
    result = {
        key: _safe_value(payload[key])
        for key in allowed
        if key in payload and not _sensitive_key(key)
    }
    encoded = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    if len(encoded) <= _MAX_PAYLOAD_CHARS:
        return result
    # Keep the durable event valid JSON even when a provider/tool result is
    # unexpectedly large. The full result must remain available through a
    # domain reference, never through an oversized event row.
    bounded: dict[str, Any] = {"truncated": True, "original_length": len(encoded)}
    for key in ("tool_name", "tool_call_id", "reference", "code", "message", "summary"):
        if key in result:
            bounded[key] = result[key]
    return bounded


@dataclass(frozen=True)
class AgentEvent:
    """Versioned StoryIDE event DTO suitable for JSON, SQLite and SSE."""

    run_id: str
    project_id: str
    sequence: int
    type: str
    status: str
    payload: dict[str, Any]
    attempt_id: str | None = None
    schema_version: int = EVENT_SCHEMA_VERSION
    created_at: str = ""

    def __post_init__(self) -> None:
        if self.type not in EVENT_TYPES:
            raise AgentEventError(f"unsupported agent event type: {self.type}")
        if not self.run_id or not self.project_id:
            raise AgentEventError("agent event run_id and project_id are required")
        if self.sequence < 1:
            raise AgentEventError("agent event sequence must be positive")
        object.__setattr__(self, "payload", sanitize_payload(self.type, self.payload))
        if not self.created_at:
            object.__setattr__(self, "created_at", _now())

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "project_id": self.project_id,
            "sequence": self.sequence,
            "attempt_id": self.attempt_id,
            "schema_version": self.schema_version,
            "type": self.type,
            "status": self.status,
            "payload": self.payload,
            "created_at": self.created_at,
        }


def event_from_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """Decode one trusted database row without exposing raw provider data."""

    def value(key: str, default: Any = None) -> Any:
        if hasattr(row, "keys") and key in row.keys():
            return row[key]  # type: ignore[index]
        return row.get(key, default)

    payload = value("payload_json", "{}")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            payload = {}
    event = AgentEvent(
        run_id=str(value("run_id") or ""),
        project_id=str(value("project_id") or ""),
        sequence=int(value("sequence") or 0),
        attempt_id=value("attempt_id"),
        schema_version=int(value("schema_version") or EVENT_SCHEMA_VERSION),
        type=str(value("type") or ""),
        status=str(value("status") or ""),
        payload=payload if isinstance(payload, Mapping) else {},
        created_at=str(value("created_at") or ""),
    )
    return event.to_dict()
