"""Server-side limits and authority checks for PydanticAI tool calls."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import time
from threading import Event
from typing import Any, Mapping


_RESERVED_ARGUMENTS = frozenset(
    {"project_id", "session_id", "run_id", "attempt_id", "approval_id", "actor", "idempotency_key", "confirm", "override_args"}
)


class AgentPolicyError(ValueError):
    """A safe policy rejection that can be returned to the model/UI."""

    def __init__(self, message: str, code: str = "agent_policy_rejected") -> None:
        self.code = code
        super().__init__(message)


def normalize_tool_arguments(arguments: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(arguments, Mapping):
        raise AgentPolicyError("tool arguments must be an object", "invalid_tool_arguments")
    forbidden = sorted(_RESERVED_ARGUMENTS.intersection(str(key) for key in arguments))
    if forbidden:
        raise AgentPolicyError(
            f"tool arguments cannot contain server authority fields: {', '.join(forbidden)}",
            "authority_field_in_arguments",
        )
    return json.loads(json.dumps(dict(arguments), ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def normalized_arguments_hash(arguments: Mapping[str, Any]) -> str:
    normalized = normalize_tool_arguments(arguments)
    return hashlib.sha256(
        json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


@dataclass
class AgentPolicy:
    """Cumulative limits for one logical run, shared by all attempts."""

    project_id: str
    session_id: str
    run_id: str
    attempt_id: str
    max_requests: int = 8
    max_tool_calls: int = 16
    max_active_runtime_ms: int = 120_000
    active_elapsed_ms: int = 0
    cancellation: Event | None = None
    _started_at: float = field(default_factory=time.monotonic, repr=False)
    _request_count: int = 0
    _tool_call_count: int = 0
    _successful_calls: dict[tuple[str, str], int] = field(default_factory=dict, repr=False)
    _empty_results: dict[tuple[str, str], int] = field(default_factory=dict, repr=False)
    _cancelled: bool = field(default=False, repr=False)

    def _elapsed_ms(self) -> int:
        return max(0, int(self.active_elapsed_ms + (time.monotonic() - self._started_at) * 1000))

    @property
    def request_count(self) -> int:
        return self._request_count

    @property
    def tool_call_count(self) -> int:
        return self._tool_call_count

    @property
    def current_active_elapsed_ms(self) -> int:
        return self._elapsed_ms()

    def cancel(self) -> None:
        self._cancelled = True
        if self.cancellation is not None:
            self.cancellation.set()

    def check_cancellation(self) -> None:
        if self._cancelled or (self.cancellation is not None and self.cancellation.is_set()):
            raise AgentPolicyError("run canceled", "run_canceled")

    def before_model_request(self) -> None:
        self.check_cancellation()
        if self._elapsed_ms() >= self.max_active_runtime_ms:
            raise AgentPolicyError("active runtime limit exceeded", "agent_limit_exceeded")
        if self._request_count >= self.max_requests:
            raise AgentPolicyError("model request limit exceeded", "agent_limit_exceeded")
        self._request_count += 1

    def before_tool(self, tool_name: str, arguments: Mapping[str, Any]) -> str:
        self.check_cancellation()
        if self._elapsed_ms() >= self.max_active_runtime_ms:
            raise AgentPolicyError("active runtime limit exceeded", "agent_limit_exceeded")
        if self._tool_call_count >= self.max_tool_calls:
            raise AgentPolicyError("tool call limit exceeded", "agent_limit_exceeded")
        normalized_hash = normalized_arguments_hash(arguments)
        key = (str(tool_name), normalized_hash)
        if self._successful_calls.get(key, 0) >= 2:
            raise AgentPolicyError("identical tool call repeat limit exceeded", "tool_repeat_limit")
        if self._empty_results.get(key, 0) >= 3:
            raise AgentPolicyError("identical empty tool result limit exceeded", "tool_empty_result_limit")
        return normalized_hash

    @staticmethod
    def _empty_result(result: Any) -> bool:
        if result is None:
            return True
        if isinstance(result, Mapping):
            collections = [value for key, value in result.items() if key in {"results", "entities", "relationships", "facts", "threads", "graph_results"}]
            return bool(collections) and all(isinstance(value, (list, tuple, dict)) and not value for value in collections)
        return isinstance(result, (list, tuple, dict, str)) and not result

    def after_tool(self, tool_name: str, arguments: Mapping[str, Any], result: Any) -> None:
        normalized_hash = normalized_arguments_hash(arguments)
        key = (str(tool_name), normalized_hash)
        self._tool_call_count += 1
        self._successful_calls[key] = self._successful_calls.get(key, 0) + 1
        if self._empty_result(result):
            self._empty_results[key] = self._empty_results.get(key, 0) + 1
        else:
            self._empty_results[key] = 0

    def derive_idempotency_key(self, *, tool_name: str, tool_call_id: str, arguments: Mapping[str, Any]) -> str:
        args_hash = normalized_arguments_hash(arguments)
        return f"agent:{self.project_id}:{self.run_id}:{tool_call_id}:{tool_name}:{args_hash}"

    def assert_project(self, project_id: str) -> None:
        if str(project_id or "").strip() != self.project_id:
            raise AgentPolicyError("project scope mismatch", "project_scope_mismatch")


__all__ = [
    "AgentPolicy",
    "AgentPolicyError",
    "normalize_tool_arguments",
    "normalized_arguments_hash",
]
