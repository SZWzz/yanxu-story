"""Provider protocol, request/result types, and provider errors."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Protocol, Sequence


class ProviderError(RuntimeError):
    """A safe, machine-readable model boundary error."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class ProviderUnavailable(ProviderError):
    def __init__(self, message: str = "model provider is unavailable") -> None:
        super().__init__("provider_unavailable", message)


class ProviderTimeout(ProviderError):
    def __init__(self, message: str = "model provider timed out") -> None:
        super().__init__("provider_timeout", message)


class InvalidModelOutput(ProviderError, ValueError):
    def __init__(self, message: str) -> None:
        super().__init__("invalid_model_output", message)


class ModelServiceError(ProviderError):
    def __init__(self, message: str) -> None:
        super().__init__("provider_failed", message)


@dataclass(frozen=True)
class ModelRequest:
    task: str
    prompt: str
    output_mode: str = "text"
    model: str = ""
    project_id: str = ""
    input_fingerprint: str = ""
    chapter_id: str | None = None
    chapter_revision_id: str | None = None
    story_commit_id: str | None = None
    max_tokens: int | None = None
    messages: Sequence[Mapping[str, Any]] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not str(self.task).strip():
            raise ValueError("task is required")
        has_messages = bool(
            self.messages
            and any(
                isinstance(m, Mapping) and str(m.get("content") or "").strip()
                for m in self.messages
            )
        )
        if not str(self.prompt).strip() and not has_messages:
            raise ValueError("prompt is required")
        if self.output_mode not in {"text", "json"}:
            raise ValueError("output_mode must be text or json")
        if self.max_tokens is not None and (
            not isinstance(self.max_tokens, int) or self.max_tokens < 1
        ):
            raise ValueError("max_tokens must be a positive integer")

    @classmethod
    def offline(cls, request: "ModelRequest") -> "OfflineProvider":
        """Return the explicit offline provider for a request.

        This small convenience keeps callers from having to special-case an
        absent provider and makes the unavailable state testable.
        """

        if not isinstance(request, ModelRequest):
            raise TypeError("request must be a ModelRequest")
        return OfflineProvider()


@dataclass(frozen=True)
class ModelResult:
    status: str
    text: str
    output: Any
    provider: str
    model: str
    project_id: str
    input_fingerprint: str
    usage: dict[str, int] | None = None


class Provider(Protocol):
    name: str

    def generate(self, request: ModelRequest) -> ModelResult: ...


def _validate_output(request: ModelRequest, text: str, *, provider: str) -> Any:
    if not isinstance(text, str):
        raise InvalidModelOutput("provider response is not text")
    if request.output_mode == "text":
        return text
    try:
        output = json.loads(text)
    except json.JSONDecodeError as exc:
        fenced = re.fullmatch(
            r"\s*```(?:json)?[ \t]*\r?\n(?P<body>[\s\S]*?)\r?\n[ \t]*```\s*",
            text,
            flags=re.IGNORECASE,
        )
        if fenced is None:
            raise InvalidModelOutput(f"provider returned invalid JSON: {exc.msg}") from exc
        try:
            output = json.loads(fenced.group("body"))
        except json.JSONDecodeError as fenced_exc:
            raise InvalidModelOutput(
                f"provider returned invalid JSON: {fenced_exc.msg}"
            ) from fenced_exc
    if not isinstance(output, (dict, list)):
        raise InvalidModelOutput("JSON output must be an object or array")
    return output


def _result(request: ModelRequest, text: str, output: Any, *, provider: str, model: str) -> ModelResult:
    return ModelResult(
        status="succeeded",
        text=text,
        output=output,
        provider=provider,
        model=model or request.model,
        project_id=request.project_id,
        input_fingerprint=request.input_fingerprint,
    )


def _positive_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


class OfflineProvider:
    name = "offline"

    def generate(self, request: ModelRequest | None = None) -> ModelResult:
        raise ProviderUnavailable("no model provider is configured")


def input_fingerprint(value: Any) -> str:
    """Build a stable, provider-independent fingerprint for a task input."""
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
