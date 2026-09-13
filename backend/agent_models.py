"""PydanticAI model construction behind the StoryIDE provider contract."""

from __future__ import annotations

from dataclasses import dataclass
import asyncio
import re
from typing import Any, Mapping

from .agent_events import sanitize_payload
from .ai import (
    PROVIDER_DEFAULTS,
    InvalidModelOutput,
    ProviderError,
    ProviderTimeout,
    ProviderUnavailable,
)


@dataclass(frozen=True)
class AgentModelRunMetadata:
    """Trusted server-derived identifiers attached to one provider client."""

    project_id: str
    session_id: str
    logical_run_id: str
    attempt_id: str
    provider_session_id: str

    def __post_init__(self) -> None:
        for field_name in (
            "project_id",
            "session_id",
            "logical_run_id",
            "attempt_id",
            "provider_session_id",
        ):
            if not str(getattr(self, field_name) or "").strip():
                raise ValueError(f"{field_name} is required")


class StoryIDEOpenAICompatibleProvider:
    """Provider wrapper that preserves the StoryIDE provider identity.

    PydanticAI's OpenAI-compatible transport is reused, but the provider name
    is intentionally not ``openai`` so telemetry and persisted diagnostics do
    not misrepresent MiniMax, Grok or OpenCode Go as OpenAI.
    """

    def __new__(cls, *, provider_name: str, openai_client: Any) -> Any:
        from pydantic_ai.providers.openai import OpenAIProvider

        class _Provider(OpenAIProvider):
            @property
            def name(self) -> str:
                return provider_name

        return _Provider(openai_client=openai_client)


def provider_headers(
    *,
    provider: str,
    request_profile: Mapping[str, object],
    trusted_run_metadata: AgentModelRunMetadata,
) -> dict[str, str]:
    """Build non-secret headers without accepting session identity from input."""

    headers = {
        "User-Agent": "StoryIDE-Agent-Runtime/1",
        "HTTP-Referer": str(request_profile.get("http_referer") or "https://storyide.local")[:500],
        "X-Title": str(request_profile.get("x_title") or "StoryIDE")[:200],
    }
    if provider == "opencode-go":
        headers["x-opencode-session"] = trusted_run_metadata.provider_session_id
    return headers


def _default_base_url(provider: str) -> str:
    return str(PROVIDER_DEFAULTS.get(provider, {}).get("base_url") or "").strip()


def _make_client(
    *,
    provider: str,
    api_key: str,
    request_profile: Mapping[str, object],
    trusted_run_metadata: AgentModelRunMetadata,
) -> Any:
    try:
        from openai import AsyncOpenAI
    except ImportError as exc:  # pragma: no cover - guarded by the locked extra
        raise ProviderUnavailable("OpenAI SDK is not installed") from exc
    base_url = str(request_profile.get("base_url") or _default_base_url(provider)).strip()
    if not base_url:
        raise ProviderUnavailable(f"{provider} provider is not configured")
    timeout = request_profile.get("timeout_seconds")
    try:
        timeout_value = float(timeout) if timeout is not None else 60.0
    except (TypeError, ValueError):
        timeout_value = 60.0
    # AsyncOpenAI requires a non-empty key even for some local compatible
    # endpoints. The placeholder is process-local and is never persisted.
    return AsyncOpenAI(
        api_key=str(api_key or "storyide-runtime-placeholder"),
        base_url=base_url,
        timeout=max(1.0, min(timeout_value, 120.0)),
        default_headers=provider_headers(
            provider=provider,
            request_profile=request_profile,
            trusted_run_metadata=trusted_run_metadata,
        ),
    )


def build_agent_model(
    *,
    provider: str,
    model: str,
    api_key: str | None,
    request_profile: Mapping[str, object],
    trusted_run_metadata: AgentModelRunMetadata,
) -> Any:
    """Return one configured PydanticAI model for one trusted run.

    ``fake`` is deliberately local and deterministic. ``offline`` is an
    explicit unavailable state; it never silently pretends that a model call
    succeeded.
    """

    normalized_provider = str(provider or "").strip().lower()
    normalized_model = str(model or "").strip() or str(PROVIDER_DEFAULTS.get(normalized_provider, {}).get("model") or "")
    if normalized_provider == "offline":
        raise ProviderUnavailable("no model provider is configured")
    if normalized_provider == "fake":
        function = request_profile.get("function")
        stream_function = request_profile.get("stream_function")
        if callable(function) or callable(stream_function):
            from pydantic_ai.models.function import FunctionModel

            kwargs: dict[str, object] = {}
            if callable(function):
                kwargs["function"] = function
            if callable(stream_function):
                kwargs["stream_function"] = stream_function
            return FunctionModel(**kwargs)
        from pydantic_ai.models.test import TestModel

        # A plain fake provider must not ask every registered tool to run. It
        # is used for deterministic local smoke tests and should never create
        # domain errors merely because a project has no chapter open.
        return TestModel(call_tools=[], custom_output_text="fake provider response")
    if normalized_provider not in {
        "openai",
        "deepseek",
        "glm",
        "grok",
        "minimax",
        "opencode-go",
        "openai-compatible",
    }:
        raise ProviderUnavailable(f"unsupported model provider: {normalized_provider}")
    if not str(api_key or "").strip():
        raise ProviderUnavailable(f"{normalized_provider} provider is not configured")
    try:
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.deepseek import DeepSeekProvider
        from pydantic_ai.providers.openai import OpenAIProvider
    except ImportError as exc:  # pragma: no cover - locked dependency smoke test covers this
        raise ProviderUnavailable("PydanticAI OpenAI adapter is not installed") from exc

    client = _make_client(
        provider=normalized_provider,
        api_key=str(api_key),
        request_profile=request_profile,
        trusted_run_metadata=trusted_run_metadata,
    )
    if normalized_provider == "openai":
        provider_instance: Any = OpenAIProvider(openai_client=client)
    elif normalized_provider == "deepseek":
        provider_instance = DeepSeekProvider(openai_client=client)
    else:
        provider_instance = StoryIDEOpenAICompatibleProvider(
            provider_name=normalized_provider,
            openai_client=client,
        )
    profile = request_profile.get("profile")
    if not isinstance(profile, Mapping):
        profile = None
    return OpenAIChatModel(normalized_model, provider=provider_instance, profile=profile)


def _safe_failure_message(value: object) -> str:
    message = str(value or "Agent Runtime failed")[:1_000]
    safe = sanitize_payload("run_failed", {"message": message}).get("message")
    return str(safe or "Agent Runtime failed")[:1_000]


def normalize_agent_exception(error: BaseException) -> dict[str, object]:
    """Map SDK/PydanticAI/provider exceptions to StoryIDE stable error codes."""

    if isinstance(error, asyncio.CancelledError):
        return {"status": "canceled", "code": "run_canceled", "message": "run canceled", "retryable": False}
    if isinstance(error, ProviderError):
        code = error.code
        status = "failed"
        return {
            "status": status,
            "code": code,
            "message": _safe_failure_message(error),
            "retryable": code in {"provider_unavailable", "provider_timeout", "provider_failed"},
        }
    if isinstance(error, (asyncio.TimeoutError, TimeoutError, ProviderTimeout)):
        return {"status": "failed", "code": "provider_timeout", "message": "model provider timed out", "retryable": True}
    try:
        from pydantic import ValidationError
        from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior, UsageLimitExceeded, UserError
    except ImportError:  # pragma: no cover
        ValidationError = ()  # type: ignore[assignment]
        ModelHTTPError = UnexpectedModelBehavior = UsageLimitExceeded = UserError = ()  # type: ignore[assignment]
    if isinstance(error, UsageLimitExceeded):
        return {"status": "failed", "code": "agent_limit_exceeded", "message": "agent usage limit exceeded", "retryable": False}
    if isinstance(error, (ValidationError, UnexpectedModelBehavior)):
        return {"status": "failed", "code": "invalid_model_output", "message": _safe_failure_message(error), "retryable": False}
    if isinstance(error, UserError):
        return {"status": "failed", "code": "provider_unavailable", "message": _safe_failure_message(error), "retryable": True}
    if isinstance(error, ModelHTTPError):
        return {"status": "failed", "code": "provider_failed", "message": _safe_failure_message(error), "retryable": True}
    text = str(error).lower()
    if "invalid" in text or "validation" in text or "tool argument" in text:
        code = "invalid_model_output"
    elif "timeout" in text or "timed out" in text:
        code = "provider_timeout"
    else:
        code = "provider_failed"
    return {
        "status": "failed",
        "code": code,
        "message": _safe_failure_message(error),
        "retryable": code in {"provider_timeout", "provider_failed"},
    }


__all__ = [
    "AgentModelRunMetadata",
    "StoryIDEOpenAICompatibleProvider",
    "build_agent_model",
    "normalize_agent_exception",
    "provider_headers",
]
