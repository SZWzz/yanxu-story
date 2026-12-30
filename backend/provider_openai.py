"""OpenAI-compatible provider client, local stubs, and reasoning-effort mapping."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Callable, Mapping
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import urlsplit

from .model_catalog import _model_metadata
from .provider_contracts import (
    InvalidModelOutput,
    ModelRequest,
    ModelResult,
    ModelServiceError,
    ProviderTimeout,
    ProviderUnavailable,
    _positive_int,
    _result,
    _validate_output,
)
from .provider_credentials import normalize_provider_name
from .provider_protocols import (
    ANTHROPIC_MESSAGES,
    OPENAI_CHAT_COMPLETIONS,
    OPENAI_RESPONSES,
    api_base_url,
    default_endpoint_kind,
    endpoint_kind_for_model,
    endpoint_path_for_kind,
    normalize_endpoint_kind,
)


_REASONING_EFFORT_LADDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")


_COMMAND_CODE_REASONING_EFFORTS = ("low", "medium", "high", "xhigh", "max")


_OPENCODE_DEEPSEEK_EFFORTS = ("low", "medium", "high", "max")


_OPENCODE_KIMI_EFFORTS = ("low", "medium", "high")


_OPENCODE_GLM_EFFORTS = ("high", "max")


def _request_messages(request: ModelRequest) -> list[dict[str, str]]:
    """Return normalized multi-turn messages when supplied, else a single user message."""
    raw = getattr(request, "messages", None)
    if raw:
        normalized: list[dict[str, str]] = []
        for item in raw:
            if not isinstance(item, Mapping):
                continue
            role = str(item.get("role") or "user").strip().lower()
            if role not in {"system", "user", "assistant"}:
                role = "user"
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            normalized.append({"role": role, "content": content})
        if normalized:
            return normalized
    return [{"role": "user", "content": request.prompt}]


def _split_system_messages(messages: list[dict[str, str]]) -> tuple[str, list[dict[str, str]]]:
    """Separate system instructions from conversational turns for Anthropic/Responses APIs."""
    system_parts: list[str] = []
    turns: list[dict[str, str]] = []
    for msg in messages:
        if msg["role"] == "system":
            system_parts.append(msg["content"])
        else:
            turns.append(msg)
    if not turns:
        turns = [{"role": "user", "content": system_parts[0] if system_parts else ""}]
    return "\n\n".join(system_parts), turns


def _estimate_request_input_tokens(request: ModelRequest) -> int:
    msgs = _request_messages(request)
    total_chars = sum(len(m["content"]) for m in msgs)
    return max(1, total_chars // 3)


def _clamp_reasoning_effort(
    requested: str,
    supported: tuple[str, ...],
    overrides: Mapping[str, str] | None = None,
) -> str | None:
    """Map the UI effort ladder to a provider's model-specific wire ladder."""

    value = str(requested or "").strip().lower()
    if not value or value == "none":
        return None
    if value in supported:
        return value
    if overrides and overrides.get(value) in supported:
        return overrides[value]
    if value not in _REASONING_EFFORT_LADDER:
        return None
    candidates = [level for level in supported if level != "none"]
    if not candidates:
        return None
    requested_index = _REASONING_EFFORT_LADDER.index(value)
    weaker = [
        level for level in candidates
        if _REASONING_EFFORT_LADDER.index(level) < requested_index
    ]
    return max(weaker, key=_REASONING_EFFORT_LADDER.index) if weaker else min(
        candidates,
        key=_REASONING_EFFORT_LADDER.index,
    )


def supports_binary_thinking_mode(provider: str, model: str) -> bool:
    """Whether this provider/model supports a thinking toggle without effort levels."""

    provider_name = normalize_provider_name(provider)
    normalized_model = str(model or "").strip().lower().rsplit("/", 1)[-1]
    return provider_name == "glm" and normalized_model == "glm-4.7-flash"


def reasoning_effort_options(
    provider: str,
    model: str,
    declared_efforts: Any = None,
) -> list[dict[str, str]]:
    """Return the safe effort choices for the selected provider/model.

    The UI uses one stable vocabulary, but a provider/model may support a
    smaller ladder.  Keeping this capability decision in the backend ensures
    the visible choices and the wire adapter cannot drift apart.  Unknown
    custom models expose only a conservative generic ladder; ``none`` is
    always available and is the safe fallback when a model has no reasoning
    contract.
    """

    provider_name = normalize_provider_name(provider)
    normalized_model = str(model or "").strip().lower().rsplit("/", 1)[-1]
    if supports_binary_thinking_mode(provider_name, model):
        return [
            {"value": "none", "label": "关闭思考"},
            {"value": "enabled", "label": "开启思考"},
        ]
    if provider_name in {"offline", "fake", "test"}:
        supported = ("none",)
    elif provider_name == "opencode-go":
        deepseek = (
            (normalized_model.startswith("deepseek-v") and not normalized_model.startswith("deepseek-v3"))
            or normalized_model in {"deepseek-reasoner", "deepseek-flash"}
        )
        if deepseek:
            supported = ("none", *_OPENCODE_DEEPSEEK_EFFORTS)
        elif normalized_model.startswith("kimi-k2"):
            supported = ("none", *_OPENCODE_KIMI_EFFORTS)
        elif normalized_model == "glm-5" or any(
            token in normalized_model for token in ("glm-5.2", "glm-5-2", "glm-5p2")
        ):
            supported = ("none", *_OPENCODE_GLM_EFFORTS)
        else:
            supported = ("none",)
    elif provider_name == "openai" and normalized_model.startswith("gpt-5"):
        supported = ("none", "minimal", "low", "medium", "high")
    elif provider_name == "command-code":
        declared = []
        if isinstance(declared_efforts, (list, tuple)):
            for raw_value in declared_efforts:
                value = str(raw_value or "").strip().lower()
                if value in _COMMAND_CODE_REASONING_EFFORTS and value not in declared:
                    declared.append(value)
        supported = ("none", *(declared or _COMMAND_CODE_REASONING_EFFORTS))
    elif provider_name in {"openai", "openai-compatible", "deepseek", "glm", "glm-coding", "minimax", "grok"}:
        supported = ("none", "low", "medium", "high")
    else:
        supported = ("none",)
    return [{"value": value} for value in supported]


# 客户端身份三件：一些 relay 按 X-Title / User-Agent 做限流与归因，缺了会被当成陌生客户端。
CLIENT_IDENTITY_HEADERS: dict[str, str] = {
    "HTTP-Referer": "https://storyide.local",
    "X-Title": "Yanxu Story",
    "User-Agent": "Yanxu/0.6.0",
}


COMMAND_CODE_SESSION_HEADER = "CommandCode-Session-Id"


def _valid_session_id(value: Any) -> str:
    """Command Code accepts one printable ASCII value, 1–256 characters long."""
    candidate = str(value or "").strip()
    if not candidate or len(candidate) > 256:
        return ""
    if any(not 0x20 <= ord(char) <= 0x7E for char in candidate):
        return ""
    return candidate


def _storyide_session_id(seed: str) -> str:
    digest = hashlib.sha256(str(seed or "global").encode("utf-8")).hexdigest()[:32]
    return f"storyide-{digest}"


def agent_wire_headers(provider: str, session_id: str = "", project_id: str = "global") -> dict[str, str]:
    """Agent 请求里**按品牌**多出来的那几格请求头（身份三件由适配器统一带，这里只补约定）。

    `x-opencode-session` 只有 opencode-go 一家认：中继按它做会话亲和，同一会话的续跑落到
    同一后端。没有会话身份时退成项目派生的稳定值 —— 少发这一格不会报错，只会让每一帧都
    像新会话，那种缺陷在现场才看得见。

    Command Code 自 2026-12-23 起要求 Provider 推理请求带 `CommandCode-Session-Id`：
    一个会话一个值，续跑与重试复用同一个值。它只属于这个品牌，不能泛化成通用头。
    """
    provider_name = normalize_provider_name(provider)
    if provider_name == "command-code":
        stable = _valid_session_id(session_id)
        if not stable:
            stable = _storyide_session_id(f"command-code:{project_id or 'global'}")
        return {COMMAND_CODE_SESSION_HEADER: stable}
    if provider_name != "opencode-go":
        return {}
    stable = str(session_id or "").strip()
    if not stable:
        stable = "storyide-" + hashlib.sha256(str(project_id or "global").encode("utf-8")).hexdigest()[:32]
    return {"x-opencode-session": stable}


def _opencode_go_reasoning_fields(model: str, requested: str) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    """Return mutually exclusive top-level OpenCode Go reasoning fields.

    Hermes uses the same wire contract: DeepSeek/Kimi can explicitly disable
    thinking with ``thinking``, while an enabled effort is sent as the
    top-level ``reasoning_effort`` field. GLM exposes only its native graded
    effort knob. Unknown models are left untouched so the relay can use its
    default behavior.
    """

    normalized = str(model or "").strip().lower().rsplit("/", 1)[-1]
    effort = str(requested or "").strip().lower()
    deepseek = (
        (normalized.startswith("deepseek-v") and not normalized.startswith("deepseek-v3"))
        or normalized in {"deepseek-reasoner", "deepseek-flash"}
    )
    kimi = normalized.startswith("kimi-k2")
    # OpenCode Go currently exposes both glm-5 and glm-5.2 aliases. Treat the
    # unversioned model like the GLM-5.2 profile used by Hermes.
    glm = normalized == "glm-5" or any(
        token in normalized for token in ("glm-5.2", "glm-5-2", "glm-5p2")
    )
    if deepseek:
        if effort == "none":
            return {}, {"thinking": {"type": "disabled"}}
        mapped = _clamp_reasoning_effort(
            effort,
            _OPENCODE_DEEPSEEK_EFFORTS,
            {"xhigh": "max"},
        )
        return ({"reasoning_effort": mapped}, {}) if mapped else ({}, {})
    if kimi:
        if effort == "none":
            return {}, {"thinking": {"type": "disabled"}}
        mapped = _clamp_reasoning_effort(effort, _OPENCODE_KIMI_EFFORTS)
        return ({"reasoning_effort": mapped}, {}) if mapped else ({}, {})
    if glm:
        mapped = _clamp_reasoning_effort(
            effort,
            _OPENCODE_GLM_EFFORTS,
            {"xhigh": "max"},
        )
        return ({"reasoning_effort": mapped}, {}) if mapped else ({}, {})
    return {}, {}


def agent_session_title_reasoning_effort(
    provider: str,
    model: str,
    declared_efforts: Any = None,
    endpoint_kind: str | None = None,
) -> str:
    """Choose the lightest reasoning mode the title request can reliably use.

    Prefer a real wire-level thinking-off switch. A UI ``none`` option often
    means only "omit the reasoning field", which can leave the provider's own
    default thinking mode enabled. In that case choose the lowest known graded
    effort for this provider/model.
    """

    provider_name = normalize_provider_name(provider)
    normalized_endpoint = normalize_endpoint_kind(
        endpoint_kind,
        fallback=default_endpoint_kind(model),
    )
    if normalized_endpoint == OPENAI_CHAT_COMPLETIONS:
        if supports_binary_thinking_mode(provider_name, model):
            return "none"
        if provider_name == "opencode-go":
            _top_level, extra_body = _opencode_go_reasoning_fields(model, "none")
            if extra_body.get("thinking", {}).get("type") == "disabled":
                return "none"

    options = reasoning_effort_options(provider_name, model, declared_efforts)
    supported = {
        str(option.get("value") or "").strip().lower()
        for option in options
        if isinstance(option, Mapping)
    }
    return next(
        (effort for effort in _REASONING_EFFORT_LADDER if effort != "none" and effort in supported),
        "none",
    )


def normalize_reasoning_effort(
    provider: str,
    model: str,
    requested: str,
) -> tuple[str, str | None]:
    """Return the effective UI effort and an explanation for any fallback.

    The UI exposes one stable ladder, while a provider may expose a smaller
    model-specific ladder. Keep the requested value for audit purposes and
    only pass the effective value to the model adapter.
    """

    requested_value = str(requested or "none").strip().lower()
    binary_thinking = supports_binary_thinking_mode(provider, model)
    if requested_value == "none":
        return "none", None
    if binary_thinking:
        if requested_value == "enabled":
            return "enabled", None
        if requested_value in _REASONING_EFFORT_LADDER:
            return "enabled", (
                f"GLM-4.7-Flash supports thinking on/off only; legacy effort {requested_value} mapped to enabled"
            )
        return "none", f"requested effort {requested_value or '<empty>'} is unsupported"
    if requested_value not in _REASONING_EFFORT_LADDER:
        return "none", f"requested effort {requested_value or '<empty>'} is unsupported"
    provider_value = normalize_provider_name(provider)
    if provider_value == "command-code":
        if requested_value in _COMMAND_CODE_REASONING_EFFORTS:
            return requested_value, None
        return "none", f"Command Code does not support requested effort {requested_value}"
    if provider_value != "opencode-go":
        return requested_value, None

    top_level, extra_body = _opencode_go_reasoning_fields(model, requested_value)
    mapped = str(top_level.get("reasoning_effort") or "").strip().lower()
    if mapped:
        if mapped == requested_value:
            return mapped, None
        return mapped, f"OpenCode Go model capability mapped {requested_value} to {mapped}"
    if extra_body.get("thinking", {}).get("type") == "disabled":
        return "none", None
    return "none", f"OpenCode Go model does not support requested effort {requested_value}"


class FakeProvider:
    """Deterministic provider used by tests and local contract previews."""

    name = "fake"

    def __init__(self, response: str | Callable[[ModelRequest], str]) -> None:
        self.response = response

    def generate(self, request: ModelRequest) -> ModelResult:
        text = self.response(request) if callable(self.response) else self.response
        output = _validate_output(request, text, provider=self.name)
        return _result(request, text, output, provider=self.name, model=request.model or "fake")


def _provider_http_error_message(
    exc: urllib_error.HTTPError,
    *,
    api_key: str,
    include_message: bool = True,
    sensitive_values: tuple[str, ...] = (),
) -> str:
    """Keep a bounded, redacted error code/message for provider diagnosis."""

    try:
        raw = exc.read(16_384)
    except OSError:
        raw = b""
    finally:
        try:
            exc.close()
        except OSError:
            pass

    payload: Any = None
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        pass

    details: Any = payload.get("error") if isinstance(payload, Mapping) else None
    if not isinstance(details, Mapping) and isinstance(payload, Mapping):
        details = payload.get("detail")
    if not isinstance(details, Mapping):
        details = payload if isinstance(payload, Mapping) else {}

    def safe_text(value: Any, *, limit: int) -> str:
        if not isinstance(value, str):
            return ""
        result = value.replace(api_key, "[redacted]") if api_key else value
        for sensitive_value in sensitive_values:
            if sensitive_value:
                result = result.replace(sensitive_value, "[request redacted]")
        result = " ".join(result.split())
        return result[:limit]

    upstream_code = safe_text(
        details.get("code") or details.get("type"),
        limit=96,
    )
    provider_message = (
        details.get("message")
        or details.get("detail")
        or (payload.get("detail") if isinstance(payload, Mapping) else None)
    )
    upstream_message = safe_text(
        provider_message if include_message else None,
        limit=320,
    )
    suffix = "; ".join(
        item for item in (
            f"code={upstream_code}" if upstream_code else "",
            upstream_message,
        ) if item
    )
    base = f"provider returned HTTP {exc.code}"
    return f"{base} ({suffix})" if suffix else base


class OpenAICompatibleProvider:
    """Standard-library adapter for the supported OpenAI/Anthropic request shapes."""

    name = "openai-compatible"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout_seconds: float = 30.0,
        provider_name: str | None = None,
        endpoint_path: str | None = None,
        endpoint_kind: str | None = None,
        header_builder: Callable[[ModelRequest], Mapping[str, str]] | None = None,
        context_window: int | None = None,
        max_output_tokens: int | None = None,
        reasoning_effort: str = "none",
        temperature: float | None = None,
        top_p: float | None = None,
        dispatch_guard: Callable[[], Any] | None = None,
    ) -> None:
        self.base_url = _validate_base_url(base_url)
        self.model = str(model).strip()
        self.api_key = str(api_key or "")
        self.timeout_seconds = max(1.0, min(float(timeout_seconds), 120.0))
        self.name = provider_name or type(self).name
        inferred_kind = (
            default_endpoint_kind(self.model)
            if normalize_provider_name(self.name) == "command-code"
            else OPENAI_CHAT_COMPLETIONS
        )
        if endpoint_path:
            advertised_kind = endpoint_kind_for_model(self.model, [endpoint_path])
            if advertised_kind:
                inferred_kind = advertised_kind
        self.endpoint_kind = normalize_endpoint_kind(endpoint_kind, fallback=inferred_kind)
        self.endpoint_path = endpoint_path_for_kind(self.endpoint_kind)
        self.header_builder = header_builder
        self.context_window = _positive_int(context_window)
        self.max_output_tokens = _positive_int(max_output_tokens)
        self.reasoning_effort = str(reasoning_effort or "none").strip().lower()
        self.temperature = float(temperature) if isinstance(temperature, (int, float)) else None
        self.top_p = float(top_p) if isinstance(top_p, (int, float)) else None
        self.dispatch_guard = dispatch_guard
        if not self.base_url or not self.model:
            raise ProviderUnavailable("model provider is not configured")

    def _open_request(self, request: Any) -> Any:
        if self.dispatch_guard is None:
            return urllib_request.urlopen(request, timeout=self.timeout_seconds)
        with self.dispatch_guard():
            # Keep the settings/credential lease until urllib has sent the
            # request and received response headers. The potentially long body
            # read happens after releasing it.
            return urllib_request.urlopen(request, timeout=self.timeout_seconds)

    def generate(self, request: ModelRequest) -> ModelResult:
        endpoint = f"{api_base_url(self.base_url)}{self.endpoint_path}"
        max_tokens = request.max_tokens
        if self.context_window:
            estimated_input_tokens = _estimate_request_input_tokens(request)
            available_tokens = max(1, self.context_window - estimated_input_tokens - 256)
            max_tokens = min(max_tokens, available_tokens) if max_tokens is not None else available_tokens
        if self.max_output_tokens:
            max_tokens = (
                min(max_tokens, self.max_output_tokens)
                if max_tokens is not None
                else self.max_output_tokens
            )
        configured_reasoning = request.metadata.get("reasoning_effort")
        requested_reasoning = self.reasoning_effort if configured_reasoning is None else configured_reasoning
        reasoning_effort, _reasoning_fallback = normalize_reasoning_effort(
            self.name,
            self.model,
            str(requested_reasoning or "none"),
        )
        # Keep generation requests on the same truthful client identity as the
        # model catalog request. Some provider front doors apply Cloudflare's
        # browser-signature check to POST routes as well as /models.
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            **CLIENT_IDENTITY_HEADERS,
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.header_builder:
            headers.update(self.header_builder(request))
        if (
            normalize_provider_name(self.name) == "command-code"
            and COMMAND_CODE_SESSION_HEADER not in headers
        ):
            # A directly-constructed adapter (or a builder that does not know
            # this brand contract) still honors the mandatory header on
            # inference. Model catalog GETs never enter this branch.
            headers.update(_command_code_headers(request))

        def build_payload(*, include_reasoning: bool, include_response_format: bool) -> dict[str, Any]:
            wire_messages = _request_messages(request)
            has_structured_messages = bool(getattr(request, "messages", None))
            if self.endpoint_kind == OPENAI_RESPONSES:
                if has_structured_messages:
                    system_text, turn_messages = _split_system_messages(wire_messages)
                    payload: dict[str, Any] = {
                        "model": self.model,
                        "input": turn_messages,
                    }
                    if system_text:
                        payload["instructions"] = system_text
                else:
                    payload = {
                        "model": self.model,
                        "input": request.prompt,
                    }
                if max_tokens is not None:
                    payload["max_output_tokens"] = max_tokens
                if include_response_format and request.output_mode == "json":
                    payload["text"] = {"format": {"type": "json_object"}}
                if include_reasoning and reasoning_effort and reasoning_effort != "none":
                    payload["reasoning"] = {"effort": reasoning_effort}
            elif self.endpoint_kind == ANTHROPIC_MESSAGES:
                system_text, turn_messages = _split_system_messages(wire_messages)
                payload = {
                    "model": self.model,
                    "messages": turn_messages,
                    "max_tokens": max_tokens or 8192,
                }
                if system_text:
                    payload["system"] = system_text
            else:
                payload = {
                    "model": self.model,
                    "messages": wire_messages,
                }
                if max_tokens is not None:
                    payload["max_tokens"] = max_tokens
                if include_response_format and request.output_mode == "json":
                    payload["response_format"] = {"type": "json_object"}
                if include_reasoning and self.name == "opencode-go":
                    top_level, extra_body = _opencode_go_reasoning_fields(self.model, reasoning_effort)
                    payload.update(top_level)
                    payload.update(extra_body)
                elif include_reasoning and supports_binary_thinking_mode(self.name, self.model):
                    payload["thinking"] = {
                        "type": "enabled" if reasoning_effort == "enabled" else "disabled"
                    }
                elif include_reasoning and reasoning_effort and reasoning_effort != "none":
                    payload["reasoning_effort"] = reasoning_effort
                reasoning_active = bool(
                    include_reasoning and reasoning_effort not in {"", "none", "disabled"}
                )
                if not reasoning_active:
                    if self.temperature is not None:
                        payload["temperature"] = max(0.0, min(2.0, self.temperature))
                    if self.top_p is not None:
                        payload["top_p"] = max(0.05, min(1.0, self.top_p))
            return payload

        # OpenCode Go does not consistently support OpenAI's structured-output
        # parameter. Keep the structured contract first, then retry this
        # provider on HTTP 400 without the unsupported fields. This must also
        # cover requests with no reasoning setting: the model test endpoint
        # sends those requests with ``reasoning_effort=none``.
        compatibility_retry = (
            self.endpoint_kind == OPENAI_CHAT_COMPLETIONS
            and self.name == "opencode-go"
            and request.output_mode == "json"
        )
        # The relay accepts prompt-enforced JSON, but its OpenAI-compatible
        # endpoint rejects response_format for some models. Do not send that
        # optional field to OpenCode Go in the first place.
        initial_response_format = request.output_mode == "json" and not compatibility_retry
        attempts = [(True, initial_response_format)]
        if compatibility_retry:
            if reasoning_effort not in {"", "none"}:
                attempts.append((False, False))

        raw: bytes | None = None
        for index, (include_reasoning, include_response_format) in enumerate(attempts):
            payload = build_payload(
                include_reasoning=include_reasoning,
                include_response_format=include_response_format,
            )
            http_request = urllib_request.Request(
                endpoint,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                with self._open_request(http_request) as response:
                    raw = response.read()
                break
            except urllib_error.HTTPError as exc:
                if compatibility_retry and exc.code == 400 and index < len(attempts) - 1:
                    continue
                raise ModelServiceError(
                    _provider_http_error_message(
                        exc,
                        api_key=self.api_key,
                        include_message=request.metadata.get("_connection_test") is True,
                        sensitive_values=(request.prompt,),
                    )
                ) from exc
            except urllib_error.URLError as exc:
                reason = str(getattr(exc, "reason", "connection failed"))
                if "timed out" in reason.lower():
                    raise ProviderTimeout() from exc
                raise ProviderUnavailable("provider connection failed") from exc
            except TimeoutError as exc:
                raise ProviderTimeout() from exc
            except OSError as exc:
                raise ProviderUnavailable("provider connection failed") from exc

        if raw is None:
            raise ModelServiceError("provider returned no response")
        def decode_response(response_raw: bytes) -> tuple[dict[str, Any], Any]:
            try:
                response_json = json.loads(response_raw.decode("utf-8"))
                if self.endpoint_kind == OPENAI_RESPONSES:
                    content = response_json.get("output_text")
                    if not isinstance(content, str):
                        output = response_json.get("output", [])
                        content = "".join(
                            str(part.get("text") or "")
                            for item in output if isinstance(item, Mapping)
                            for part in (item.get("content") or [])
                            if isinstance(part, Mapping)
                            and str(part.get("type") or "") in {"output_text", "text"}
                        )
                elif self.endpoint_kind == ANTHROPIC_MESSAGES:
                    content = "".join(
                        str(part.get("text") or "")
                        for part in response_json.get("content", [])
                        if isinstance(part, Mapping) and part.get("type") == "text"
                    )
                else:
                    content = response_json["choices"][0]["message"]["content"]
            except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError) as exc:
                raise ModelServiceError("provider response did not contain message content") from exc
            if isinstance(content, list):
                content = "".join(
                    str(item.get("text", "")) for item in content if isinstance(item, Mapping)
                )
            return response_json, content

        response_json, content = decode_response(raw)
        try:
            output = _validate_output(request, content, provider=self.name)
        except InvalidModelOutput as first_error:
            # Some OpenCode Go models answer a structured request with a
            # short reasoning preamble even after response_format has been
            # removed. Retry once with a plain JSON-only instruction before
            # surfacing the validation error; do not retry other providers or
            # text responses.
            if self.name != "opencode-go" or request.output_mode != "json":
                raise
            retry_prompt = (
                f"{request.prompt}\n\n"
                "Return exactly one valid JSON object or array. "
                "Do not include Markdown fences, explanations, reasoning, or extra characters."
            )
            retry_payload = build_payload(include_reasoning=False, include_response_format=False)
            if isinstance(retry_payload.get("messages"), list):
                retry_payload["messages"] = [
                    *retry_payload["messages"],
                    {
                        "role": "user",
                        "content": (
                            "Return exactly one valid JSON object or array. "
                            "Do not include Markdown fences, explanations, reasoning, or extra characters."
                        ),
                    },
                ]
            else:
                retry_payload["messages"] = [{"role": "user", "content": retry_prompt}]
            retry_request = urllib_request.Request(
                endpoint,
                data=json.dumps(retry_payload, ensure_ascii=False).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                with self._open_request(retry_request) as response:
                    retry_raw = response.read()
            except urllib_error.HTTPError as exc:
                raise ModelServiceError(
                    _provider_http_error_message(
                        exc,
                        api_key=self.api_key,
                        include_message=request.metadata.get("_connection_test") is True,
                        sensitive_values=(request.prompt,),
                    )
                ) from exc
            except urllib_error.URLError as exc:
                reason = str(getattr(exc, "reason", "connection failed"))
                if "timed out" in reason.lower():
                    raise ProviderTimeout() from exc
                raise ProviderUnavailable("provider connection failed") from exc
            except TimeoutError as exc:
                raise ProviderTimeout() from exc
            except OSError as exc:
                raise ProviderUnavailable("provider connection failed") from exc
            response_json, content = decode_response(retry_raw)
            try:
                output = _validate_output(request, content, provider=self.name)
            except InvalidModelOutput:
                raise first_error
        usage = response_json.get("usage") if isinstance(response_json, dict) else None
        return ModelResult(
            status="succeeded",
            text=content,
            output=output,
            provider=self.name,
            model=self.model,
            project_id=request.project_id,
            input_fingerprint=request.input_fingerprint,
            usage=usage if isinstance(usage, dict) else None,
        )

    def generate_streaming(
        self,
        request: ModelRequest,
        *,
        max_total_seconds: float = 300.0,
        on_progress: Callable[[str, str], None] | None = None,
    ) -> ModelResult:
        """Stream a text completion so idle socket timeouts track liveness, not total reasoning time.

        Reasoning/thinking SSE chunks keep the connection alive without leaking
        into ``ModelResult.text``. Non-SSE JSON responses fall back seamlessly.
        """
        import time as _time

        endpoint = f"{api_base_url(self.base_url)}{self.endpoint_path}"
        max_tokens = request.max_tokens
        if self.context_window:
            estimated_input_tokens = _estimate_request_input_tokens(request)
            available_tokens = max(1, self.context_window - estimated_input_tokens - 256)
            max_tokens = min(max_tokens, available_tokens) if max_tokens is not None else available_tokens
        if self.max_output_tokens:
            max_tokens = (
                min(max_tokens, self.max_output_tokens)
                if max_tokens is not None
                else self.max_output_tokens
            )
        configured_reasoning = request.metadata.get("reasoning_effort")
        requested_reasoning = self.reasoning_effort if configured_reasoning is None else configured_reasoning
        reasoning_effort, _reasoning_fallback = normalize_reasoning_effort(
            self.name,
            self.model,
            str(requested_reasoning or "none"),
        )
        headers = {
            "Accept": "text/event-stream, application/json",
            "Content-Type": "application/json",
            **CLIENT_IDENTITY_HEADERS,
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.header_builder:
            headers.update(self.header_builder(request))
        if (
            normalize_provider_name(self.name) == "command-code"
            and COMMAND_CODE_SESSION_HEADER not in headers
        ):
            headers.update(_command_code_headers(request))

        wire_messages = _request_messages(request)
        has_structured_messages = bool(getattr(request, "messages", None))
        if self.endpoint_kind == OPENAI_RESPONSES:
            if has_structured_messages:
                system_text, turn_messages = _split_system_messages(wire_messages)
                payload: dict[str, Any] = {
                    "model": self.model,
                    "input": turn_messages,
                    "stream": True,
                }
                if system_text:
                    payload["instructions"] = system_text
            else:
                payload = {
                    "model": self.model,
                    "input": request.prompt,
                    "stream": True,
                }
            if max_tokens is not None:
                payload["max_output_tokens"] = max_tokens
            if reasoning_effort and reasoning_effort != "none":
                payload["reasoning"] = {"effort": reasoning_effort}
        elif self.endpoint_kind == ANTHROPIC_MESSAGES:
            system_text, turn_messages = _split_system_messages(wire_messages)
            payload = {
                "model": self.model,
                "messages": turn_messages,
                "max_tokens": max_tokens or 8192,
                "stream": True,
            }
            if system_text:
                payload["system"] = system_text
        else:
            payload = {
                "model": self.model,
                "messages": wire_messages,
                "stream": True,
            }
            if max_tokens is not None:
                payload["max_tokens"] = max_tokens
            if self.name == "opencode-go":
                top_level, extra_body = _opencode_go_reasoning_fields(self.model, reasoning_effort)
                payload.update(top_level)
                payload.update(extra_body)
            elif supports_binary_thinking_mode(self.name, self.model):
                payload["thinking"] = {
                    "type": "enabled" if reasoning_effort == "enabled" else "disabled"
                }
            elif reasoning_effort and reasoning_effort != "none":
                payload["reasoning_effort"] = reasoning_effort
            reasoning_active = reasoning_effort not in {"", "none", "disabled"}
            if not reasoning_active:
                if self.temperature is not None:
                    payload["temperature"] = max(0.0, min(2.0, self.temperature))
                if self.top_p is not None:
                    payload["top_p"] = max(0.05, min(1.0, self.top_p))

        http_request = urllib_request.Request(
            endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        started_at = _time.monotonic()
        last_emit_at = 0.0
        last_stage = ""
        parts: list[str] = []
        usage: dict[str, Any] | None = None

        def _emit_progress(stage: str, *, force: bool = False) -> None:
            nonlocal last_emit_at, last_stage
            if on_progress is None:
                return
            now = _time.monotonic()
            min_interval = 0.25 if stage == "writing" else 0.5
            if force or stage != last_stage or (now - last_emit_at) >= min_interval:
                last_emit_at = now
                last_stage = stage
                try:
                    on_progress(stage, "".join(parts) if stage == "writing" else "")
                except Exception:
                    pass

        try:
            with self._open_request(http_request) as response:
                content_type = ""
                if hasattr(response, "headers") and response.headers is not None:
                    content_type = str(response.headers.get("Content-Type") or "").lower()
                stream_completed = False
                stream_error = False
                current_sse_event = ""
                if "event-stream" not in content_type and content_type and "json" in content_type:
                    raw = response.read()
                    response_json = json.loads(raw.decode("utf-8"))
                    if self.endpoint_kind == OPENAI_RESPONSES:
                        text = str(response_json.get("output_text") or "")
                    elif self.endpoint_kind == ANTHROPIC_MESSAGES:
                        text = "".join(
                            str(part.get("text") or "")
                            for part in response_json.get("content", [])
                            if isinstance(part, Mapping) and part.get("type") == "text"
                        )
                    else:
                        text = str(response_json["choices"][0]["message"]["content"] or "")
                    usage_val = response_json.get("usage")
                    if isinstance(usage_val, dict):
                        usage = usage_val
                    parts.append(text)
                    stream_completed = True
                else:
                    for raw_line in response:
                        if (_time.monotonic() - started_at) > max_total_seconds:
                            raise ProviderTimeout()
                        line = raw_line.decode("utf-8", errors="replace").strip()
                        if not line or line.startswith(":"):
                            continue
                        if line.startswith("event:"):
                            current_sse_event = line[len("event:"):].strip().lower()
                            if current_sse_event == "error":
                                stream_error = True
                            continue
                        if not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if not data_str:
                            continue
                        if data_str == "[DONE]":
                            if parts:
                                stream_completed = True
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(chunk, Mapping):
                            continue
                        if chunk.get("error") or chunk.get("type") in {"error", "response.error", "response.failed"}:
                            stream_error = True
                            break
                        if self.endpoint_kind == OPENAI_RESPONSES:
                            ev_type = str(chunk.get("type") or "")
                            if ev_type == "response.output_text.delta":
                                delta = chunk.get("delta")
                                if isinstance(delta, str) and delta:
                                    parts.append(delta)
                                    _emit_progress("writing")
                            elif "reasoning" in ev_type:
                                _emit_progress("thinking")
                            elif ev_type == "response.completed":
                                stream_completed = True
                                resp = chunk.get("response")
                                if isinstance(resp, Mapping):
                                    if isinstance(resp.get("usage"), dict):
                                        usage = resp["usage"]
                                    if not parts and isinstance(resp.get("output_text"), str):
                                        parts.append(resp["output_text"])
                        elif self.endpoint_kind == ANTHROPIC_MESSAGES:
                            ev_type = str(chunk.get("type") or "")
                            if ev_type == "content_block_delta":
                                delta = chunk.get("delta")
                                if isinstance(delta, Mapping) and delta.get("type") == "text_delta":
                                    text = delta.get("text")
                                    if isinstance(text, str) and text:
                                        parts.append(text)
                                        _emit_progress("writing")
                                elif isinstance(delta, Mapping) and delta.get("type") == "thinking_delta":
                                    _emit_progress("thinking")
                            elif ev_type == "message_delta":
                                if isinstance(chunk.get("usage"), dict):
                                    usage = chunk["usage"]
                            elif ev_type == "message_stop":
                                stream_completed = True
                                break
                        else:
                            if current_sse_event == "error":
                                stream_error = True
                                break
                            # An event name only applies to the next data frame;
                            # an old error event must not poison a later frame.
                            current_sse_event = ""
                            if isinstance(chunk.get("usage"), dict):
                                usage = chunk["usage"]
                            choices = chunk.get("choices")
                            if isinstance(choices, list) and choices:
                                first = choices[0]
                                if isinstance(first, Mapping):
                                    if first.get("finish_reason") in {"error", "stop", "length"}:
                                        stream_error = stream_error or first.get("finish_reason") == "error"
                                        stream_completed = True
                                    delta = first.get("delta")
                                    if isinstance(delta, Mapping):
                                        # Reasoning/thinking deltas keep the socket alive without
                                        # leaking internal chain-of-thought into public_text.
                                        if delta.get("reasoning_content") or delta.get("reasoning"):
                                            _emit_progress("thinking")
                                        text = delta.get("content")
                                        if isinstance(text, str) and text:
                                            parts.append(text)
                                            _emit_progress("writing")
        except urllib_error.HTTPError as exc:
            raise ModelServiceError(
                _provider_http_error_message(
                    exc,
                    api_key=self.api_key,
                    include_message=request.metadata.get("_connection_test") is True,
                    sensitive_values=(request.prompt,),
                )
            ) from exc
        except urllib_error.URLError as exc:
            reason = str(getattr(exc, "reason", "connection failed"))
            if "timed out" in reason.lower():
                raise ProviderTimeout() from exc
            raise ProviderUnavailable("provider connection failed") from exc
        except TimeoutError as exc:
            raise ProviderTimeout() from exc
        except OSError as exc:
            raise ProviderUnavailable("provider connection failed") from exc

        if stream_error:
            raise ModelServiceError("provider stream reported an error")
        if not stream_completed:
            raise ModelServiceError("provider stream ended before a terminal event")
        content = "".join(parts)
        if not content.strip():
            raise ModelServiceError("provider response did not contain message content")
        _emit_progress("writing", force=True)
        output = _validate_output(request, content, provider=self.name)
        return ModelResult(
            status="succeeded",
            text=content,
            output=output,
            provider=self.name,
            model=self.model,
            project_id=request.project_id,
            input_fingerprint=request.input_fingerprint,
            usage=usage,
        )

    def list_models(self, *, project_id: str = "", metadata: Mapping[str, Any] | None = None) -> list[str]:
        return [
            row["id"]
            for row in self.list_model_details(project_id=project_id, metadata=metadata)
        ]

    def list_model_details(
        self,
        *,
        project_id: str = "",
        metadata: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        models_base_url = api_base_url(self.base_url)
        endpoint = models_base_url if models_base_url.endswith("/models") else f"{models_base_url}/models"
        # Use the same truthful Yanxu client identity as generation requests.
        # Without this urllib supplies `Python-urllib/...`, which can trip a
        # provider's Cloudflare Browser Integrity Check on the catalog route.
        headers = {"Accept": "application/json", **CLIENT_IDENTITY_HEADERS}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.header_builder:
            headers.update(self.header_builder(
                ModelRequest(
                    task="model-list",
                    prompt="list available models",
                    project_id=project_id,
                    metadata=dict(metadata or {}),
                )
            ))
        http_request = urllib_request.Request(endpoint, headers=headers, method="GET")
        try:
            with urllib_request.urlopen(http_request, timeout=self.timeout_seconds) as response:
                raw = response.read()
        except urllib_error.HTTPError as exc:
            raise ModelServiceError(
                _provider_http_error_message(exc, api_key=self.api_key)
            ) from exc
        except urllib_error.URLError as exc:
            reason = str(getattr(exc, "reason", "connection failed"))
            if "timed out" in reason.lower():
                raise ProviderTimeout() from exc
            raise ProviderUnavailable("provider connection failed") from exc
        except TimeoutError as exc:
            raise ProviderTimeout() from exc
        except OSError as exc:
            raise ProviderUnavailable("provider connection failed") from exc
        try:
            response_json = json.loads(raw.decode("utf-8"))
            model_rows = response_json.get("data", [])
            if not isinstance(model_rows, list):
                raise TypeError("data is not a list")
            models = []
            for row in model_rows:
                if not isinstance(row, Mapping) or not str(row.get("id") or "").strip():
                    continue
                detail = {
                    "id": str(row.get("id")).strip(),
                    "metadata": _model_metadata(row),
                }
                supported_endpoints = row.get("supported_endpoints")
                if isinstance(supported_endpoints, list):
                    detail["supported_endpoints"] = [
                        str(value).strip()
                        for value in supported_endpoints
                        if isinstance(value, str) and value.strip()
                    ]
                reasoning_efforts = row.get("reasoning_efforts")
                if isinstance(reasoning_efforts, list):
                    detail["reasoning_efforts"] = [
                        str(value).strip().lower()
                        for value in reasoning_efforts
                        if isinstance(value, str) and value.strip()
                    ]
                models.append(detail)
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, AttributeError) as exc:
            raise ModelServiceError("provider model list was invalid") from exc
        unique: dict[str, dict[str, Any]] = {}
        for row in models:
            unique.setdefault(row["id"], row)
        return list(unique.values())


def _validate_base_url(value: str) -> str:
    normalized = str(value or "").strip().rstrip("/")
    if not normalized:
        return ""
    parsed = urlsplit(normalized)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("base_url must be an http(s) URL")
    if parsed.username or parsed.password:
        raise ValueError("base_url must not contain credentials")
    return normalized


def _opencode_go_headers(request: ModelRequest) -> Mapping[str, str]:
    session_id = str(request.metadata.get("opencode_session") or "").strip()
    if not session_id:
        seed = f"storyide:{request.project_id or 'global'}:{request.chapter_id or 'workspace'}"
        session_id = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]
    return {
        "HTTP-Referer": "https://storyide.local",
        "X-Title": "Yanxu Story",
        "User-Agent": "Yanxu/0.6.0",
        "x-opencode-session": session_id,
    }


def _command_code_headers(request: ModelRequest) -> Mapping[str, str]:
    """Add the Command Code conversation header to inference requests only.

    The catalog GET is not one of the three Provider inference routes covered by
    the session contract.  Explicit conversation IDs travel in request metadata;
    stateless callers fall back to the same project/chapter-scoped stable value
    that the OpenCode relay header uses, so a direct request never drops the
    required header.
    """
    if str(getattr(request, "task", "") or "") == "model-list":
        return {}
    metadata = getattr(request, "metadata", {})
    metadata = metadata if isinstance(metadata, Mapping) else {}
    candidate = ""
    for key in (
        "provider_session_id",
        "commandcode_session_id",
        "command_code_session_id",
        "session_id",
    ):
        candidate = _valid_session_id(metadata.get(key))
        if candidate:
            break
    if not candidate:
        seed = (
            f"storyide:command-code:{request.project_id or 'global'}:"
            f"{request.chapter_id or 'workspace'}"
        )
        candidate = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]
    return {COMMAND_CODE_SESSION_HEADER: candidate}


def _supports_chat_completions(supported_endpoints: Any) -> bool:
    """Whether a provider catalog row supports this adapter's fixed endpoint."""

    if not isinstance(supported_endpoints, list):
        return False
    for endpoint in supported_endpoints:
        if not isinstance(endpoint, str):
            continue
        path = urlsplit(endpoint.strip()).path.rstrip("/")
        if path.endswith("/chat/completions") or path == "chat/completions":
            return True
    return False
