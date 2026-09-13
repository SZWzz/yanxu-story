"""Provider-neutral AI contracts for the current StoryIDE runtime.

The module intentionally keeps provider secrets out of the project database.
Connection metadata is global within the current vault's shared SQLite store,
while API keys live only in process memory (or are supplied by the process
environment at startup). Story requests still carry their own project scope.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
import re
from threading import RLock
from typing import Any, Callable, Mapping, Protocol
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import urlsplit


PROVIDER_DEFAULTS: dict[str, dict[str, str]] = {
    "offline": {"base_url": "", "model": ""},
    "fake": {"base_url": "", "model": ""},
    "openai-compatible": {"base_url": "", "model": ""},
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-5-mini"},
    "deepseek": {"base_url": "https://api.deepseek.com", "model": "deepseek-v4-flash"},
    "glm": {"base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-5.2"},
    "opencode-go": {"base_url": "https://opencode.ai/zen/go/v1", "model": "deepseek-v4.1-flash"},
    "minimax": {"base_url": "https://api.minimax.io/v1", "model": "MiniMax-M2.7"},
    "grok": {"base_url": "https://api.x.ai/v1", "model": "grok-4.6"},
}
PROVIDER_MODEL_OPTIONS: dict[str, tuple[str, ...]] = {
    "openai": ("gpt-5-mini", "gpt-5"),
    "deepseek": ("deepseek-v4-flash", "deepseek-v4-pro"),
    "glm": ("glm-5.2", "glm-4.7"),
    "opencode-go": ("deepseek-v4.1-flash", "kimi-k2.5", "glm-5", "minimax-m2.5"),
    "minimax": ("MiniMax-M2.7", "MiniMax-M2.5"),
    "grok": ("grok-4.6", "grok-4.1-fast"),
}
PROVIDERS = set(PROVIDER_DEFAULTS)
_REASONING_EFFORT_LADDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
_OPENCODE_DEEPSEEK_EFFORTS = ("low", "medium", "high", "max")
_OPENCODE_KIMI_EFFORTS = ("low", "medium", "high")
_OPENCODE_GLM_EFFORTS = ("high", "max")
STORY_TASK_CONTRACTS: dict[str, tuple[str, ...]] = {
    "setting": ("candidates",),
    "direction": ("direction",),
    "outline": ("outline",),
    "draft": ("draft",),
    "review": ("findings",),
}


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
    if requested_value not in _REASONING_EFFORT_LADDER:
        return "none", f"requested effort {requested_value or '<empty>'} is unsupported"
    if requested_value == "none":
        return "none", None
    provider_value = str(provider or "").strip().lower()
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
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not str(self.task).strip():
            raise ValueError("task is required")
        if not str(self.prompt).strip():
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


def _model_metadata(row: Mapping[str, Any]) -> dict[str, int]:
    nested = row.get("limits") if isinstance(row.get("limits"), Mapping) else {}
    context_window = next(
        (
            _positive_int(source.get(key))
            for source in (row, nested)
            for key in (
                "context_window",
                "context_length",
                "max_context_length",
                "max_input_tokens",
                "input_token_limit",
                "context_tokens",
            )
            if _positive_int(source.get(key)) is not None
        ),
        None,
    )
    max_output_tokens = next(
        (
            _positive_int(source.get(key))
            for source in (row, nested)
            for key in (
                "max_output_tokens",
                "max_completion_tokens",
                "output_token_limit",
            )
            if _positive_int(source.get(key)) is not None
        ),
        None,
    )
    metadata: dict[str, int] = {}
    if context_window is not None:
        metadata["context_window"] = context_window
    if max_output_tokens is not None:
        metadata["max_output_tokens"] = max_output_tokens
    return metadata


class OfflineProvider:
    name = "offline"

    def generate(self, request: ModelRequest | None = None) -> ModelResult:
        raise ProviderUnavailable("no model provider is configured")


class FakeProvider:
    """Deterministic provider used by tests and local contract previews."""

    name = "fake"

    def __init__(self, response: str | Callable[[ModelRequest], str]) -> None:
        self.response = response

    def generate(self, request: ModelRequest) -> ModelResult:
        text = self.response(request) if callable(self.response) else self.response
        output = _validate_output(request, text, provider=self.name)
        return _result(request, text, output, provider=self.name, model=request.model or "fake")


class OpenAICompatibleProvider:
    """Minimal standard-library OpenAI Chat Completions adapter."""

    name = "openai-compatible"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout_seconds: float = 30.0,
        provider_name: str | None = None,
        endpoint_path: str = "/chat/completions",
        header_builder: Callable[[ModelRequest], Mapping[str, str]] | None = None,
        context_window: int | None = None,
    ) -> None:
        self.base_url = _validate_base_url(base_url)
        self.model = str(model).strip()
        self.api_key = str(api_key or "")
        self.timeout_seconds = max(1.0, min(float(timeout_seconds), 120.0))
        self.name = provider_name or type(self).name
        self.endpoint_path = "/" + endpoint_path.strip("/")
        self.header_builder = header_builder
        self.context_window = _positive_int(context_window)
        if not self.base_url or not self.model:
            raise ProviderUnavailable("model provider is not configured")

    def generate(self, request: ModelRequest) -> ModelResult:
        endpoint = self.base_url if self.base_url.endswith(self.endpoint_path) else f"{self.base_url}{self.endpoint_path}"
        max_tokens = request.max_tokens
        if self.context_window:
            estimated_input_tokens = max(1, len(request.prompt) // 3)
            available_tokens = max(1, self.context_window - estimated_input_tokens - 256)
            max_tokens = min(max_tokens, available_tokens) if max_tokens is not None else available_tokens
        reasoning_effort = str(request.metadata.get("reasoning_effort") or "").strip().lower()
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.header_builder:
            headers.update(self.header_builder(request))

        def build_payload(*, include_reasoning: bool, include_response_format: bool) -> dict[str, Any]:
            payload: dict[str, Any] = {
                "model": self.model,
                "messages": [{"role": "user", "content": request.prompt}],
            }
            if max_tokens is not None:
                payload["max_tokens"] = max_tokens
            if include_response_format and request.output_mode == "json":
                payload["response_format"] = {"type": "json_object"}
            if include_reasoning and self.name == "opencode-go":
                top_level, extra_body = _opencode_go_reasoning_fields(self.model, reasoning_effort)
                payload.update(top_level)
                payload.update(extra_body)
            elif include_reasoning and reasoning_effort and reasoning_effort != "none":
                payload["reasoning_effort"] = reasoning_effort
            return payload

        # OpenCode Go does not consistently support OpenAI's structured-output
        # parameter. Keep the structured contract first, then retry this
        # provider on HTTP 400 without the unsupported fields. This must also
        # cover requests with no reasoning setting: the model test endpoint
        # sends those requests with ``reasoning_effort=none``.
        compatibility_retry = self.name == "opencode-go" and request.output_mode == "json"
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
                with urllib_request.urlopen(http_request, timeout=self.timeout_seconds) as response:
                    raw = response.read()
                break
            except urllib_error.HTTPError as exc:
                if compatibility_retry and exc.code == 400 and index < len(attempts) - 1:
                    continue
                raise ModelServiceError(f"provider returned HTTP {exc.code}") from exc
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
                content = response_json["choices"][0]["message"]["content"]
            except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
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
            retry_payload["messages"] = [{"role": "user", "content": retry_prompt}]
            retry_request = urllib_request.Request(
                endpoint,
                data=json.dumps(retry_payload, ensure_ascii=False).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                with urllib_request.urlopen(retry_request, timeout=self.timeout_seconds) as response:
                    retry_raw = response.read()
            except urllib_error.HTTPError as exc:
                raise ModelServiceError(f"provider returned HTTP {exc.code}") from exc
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
        endpoint = self.base_url if self.base_url.endswith("/models") else f"{self.base_url}/models"
        headers = {"Accept": "application/json"}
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
            raise ModelServiceError(f"provider returned HTTP {exc.code}") from exc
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
            models = [
                {
                    "id": str(row.get("id")).strip(),
                    "metadata": _model_metadata(row),
                }
                for row in model_rows
                if isinstance(row, Mapping) and str(row.get("id") or "").strip()
            ]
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
        "X-Title": "StoryIDE",
        "User-Agent": "StoryIDE/0.3.2",
        "x-opencode-session": session_id,
    }


def list_provider_models(
    store: Any,
    *,
    provider: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    timeout_seconds: float | None = None,
    project_id: str = "",
) -> dict[str, Any]:
    values = _settings_values(store)
    next_provider = str(provider if provider is not None else values.get("provider") or "offline").strip().lower()
    if next_provider not in PROVIDERS:
        raise ValueError(f"unsupported provider: {next_provider}")
    fallback = list(PROVIDER_MODEL_OPTIONS.get(next_provider, ()))
    if next_provider in {"offline", "fake"}:
        return {
            "status": "succeeded",
            "provider": next_provider,
            "models": fallback,
            "model_metadata": {},
            "source": "builtin",
        }
    definition = PROVIDER_DEFAULTS[next_provider]
    resolved_base_url = str(base_url or values.get("base_url") or definition["base_url"])
    resolved_model = str(model or values.get("model") or definition["model"])
    resolved_api_key = str(api_key or _SECRET_VALUES.get(_settings_key(store)) or os.getenv("STORYIDE_API_KEY", ""))
    provider_instance = OpenAICompatibleProvider(
        base_url=resolved_base_url,
        model=resolved_model,
        api_key=resolved_api_key,
        timeout_seconds=float(timeout_seconds if timeout_seconds is not None else values.get("timeout_seconds") or 30),
        provider_name=next_provider,
        header_builder=_opencode_go_headers if next_provider == "opencode-go" else None,
    )
    try:
        model_details = provider_instance.list_model_details(project_id=project_id)
        models = [row["id"] for row in model_details]
        model_metadata = {
            row["id"]: row["metadata"]
            for row in model_details
            if row.get("metadata")
        }
    except ProviderError as exc:
        return {
            "status": "failed",
            "provider": next_provider,
            "models": fallback,
            "model_metadata": {},
            "source": "builtin",
            "code": exc.code,
            "message": str(exc),
        }
    for row in model_details:
        if row.get("metadata"):
            _MODEL_METADATA[(_settings_key(store), next_provider, row["id"])] = row["metadata"]
    return {
        "status": "succeeded",
        "provider": next_provider,
        "models": models or fallback,
        "model_metadata": model_metadata,
        "source": "remote" if models else "builtin",
    }


_SETTINGS_LOCK = RLock()
_SECRET_VALUES: dict[tuple[str, str], str] = {}
_MODEL_METADATA: dict[tuple[tuple[str, str], str, str], dict[str, int]] = {}
_GLOBAL_SCOPE_ID = "__global__"


def _settings_key(store: Any) -> tuple[str, str]:
    return str(store.db_path.resolve()), _GLOBAL_SCOPE_ID


def _ensure_settings_table(store: Any) -> None:
    with store._connect() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS story_model_settings (
                project_id TEXT PRIMARY KEY,
                provider TEXT NOT NULL DEFAULT 'offline',
                base_url TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                timeout_seconds REAL NOT NULL DEFAULT 30,
                updated_at TEXT NOT NULL
            )
            """
        )


def _settings_values(store: Any) -> dict[str, Any]:
    _ensure_settings_table(store)
    with store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM story_model_settings WHERE project_id = ?",
            (_GLOBAL_SCOPE_ID,),
        ).fetchone()
        if row is None:
            # 0.3.1 briefly wrote model settings by project. Promote the most
            # recently changed legacy row once so an upgrade does not lose the
            # author's existing connection configuration.
            legacy_row = connection.execute(
                """
                SELECT * FROM story_model_settings
                WHERE project_id <> ?
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (_GLOBAL_SCOPE_ID,),
            ).fetchone()
            if legacy_row:
                legacy_values = dict(legacy_row)
                connection.execute(
                    """
                    INSERT OR IGNORE INTO story_model_settings
                    (project_id, provider, base_url, model, timeout_seconds, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        _GLOBAL_SCOPE_ID,
                        legacy_values["provider"],
                        legacy_values["base_url"],
                        legacy_values["model"],
                        legacy_values["timeout_seconds"],
                        legacy_values["updated_at"],
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM story_model_settings WHERE project_id = ?",
                    (_GLOBAL_SCOPE_ID,),
                ).fetchone()
                legacy_key = (str(store.db_path.resolve()), str(legacy_values["project_id"]))
                if legacy_key in _SECRET_VALUES and _settings_key(store) not in _SECRET_VALUES:
                    _SECRET_VALUES[_settings_key(store)] = _SECRET_VALUES[legacy_key]
    if row:
        return dict(row)
    return {
        "project_id": _GLOBAL_SCOPE_ID,
        "provider": os.getenv("STORYIDE_PROVIDER", "offline").strip() or "offline",
        "base_url": os.getenv("STORYIDE_BASE_URL", "").strip(),
        "model": os.getenv("STORYIDE_MODEL", "").strip(),
        "timeout_seconds": 30.0,
    }


def _public_settings(values: Mapping[str, Any], *, has_api_key: bool) -> dict[str, Any]:
    provider = str(values.get("provider") or "offline")
    configured = provider == "offline" or bool(values.get("base_url") and values.get("model"))
    return {
        "provider": provider,
        "base_url": str(values.get("base_url") or ""),
        "model": str(values.get("model") or ""),
        "timeout_seconds": float(values.get("timeout_seconds") or 30),
        "has_api_key": bool(has_api_key),
        "status": "configured_unverified" if configured and provider != "offline" else "offline",
        "secret_storage": "process-memory",
        "scope": "global",
    }


def get_model_settings(store: Any) -> dict[str, Any]:
    with _SETTINGS_LOCK:
        values = _settings_values(store)
        key = _settings_key(store)
        values["_db_path"] = key[0]
        has_key = bool(_SECRET_VALUES.get(key) or os.getenv("STORYIDE_API_KEY", ""))
        return _public_settings(values, has_api_key=has_key)


def update_model_settings(
    store: Any,
    *,
    provider: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    clear_api_key: bool = False,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    with _SETTINGS_LOCK:
        values = _settings_values(store)
        next_provider = str(provider if provider is not None else values["provider"]).strip().lower()
        if next_provider not in PROVIDERS:
            raise ValueError(f"unsupported provider: {next_provider}")
        defaults = PROVIDER_DEFAULTS[next_provider]
        provider_changed = next_provider != str(values.get("provider") or "offline")
        raw_base_url = base_url if base_url is not None else (
            defaults["base_url"] or values.get("base_url", "")
            if provider_changed else values.get("base_url", "")
        )
        raw_model = model if model is not None else (
            defaults["model"] or values.get("model", "")
            if provider_changed else values.get("model", "")
        )
        if not str(raw_base_url or "").strip() and defaults["base_url"]:
            raw_base_url = defaults["base_url"]
        if not str(raw_model or "").strip() and defaults["model"]:
            raw_model = defaults["model"]
        next_base_url = _validate_base_url(str(raw_base_url or ""))
        next_model = str(raw_model or "").strip()
        next_timeout = float(timeout_seconds if timeout_seconds is not None else values.get("timeout_seconds", 30))
        if not 1 <= next_timeout <= 120:
            raise ValueError("timeout_seconds must be between 1 and 120")
        key = _settings_key(store)
        if clear_api_key:
            _SECRET_VALUES.pop(key, None)
        elif api_key:
            _SECRET_VALUES[key] = str(api_key)
        with store._connect() as connection:
            connection.execute(
                """
                INSERT INTO story_model_settings
                (project_id, provider, base_url, model, timeout_seconds, updated_at)
                VALUES (?, ?, ?, ?, ?, datetime('now'))
                ON CONFLICT(project_id) DO UPDATE SET
                    provider = excluded.provider,
                    base_url = excluded.base_url,
                    model = excluded.model,
                    timeout_seconds = excluded.timeout_seconds,
                    updated_at = excluded.updated_at
                """,
                (_GLOBAL_SCOPE_ID, next_provider, next_base_url, next_model, next_timeout),
            )
        values.update(
            provider=next_provider,
            base_url=next_base_url,
            model=next_model,
            timeout_seconds=next_timeout,
            _db_path=key[0],
        )
        return _public_settings(values, has_api_key=bool(_SECRET_VALUES.get(key)))


def provider_for(
    store: Any,
    *,
    fake_response: str | None = None,
    model_override: str | None = None,
) -> Provider:
    values = _settings_values(store)
    provider = str(values.get("provider") or "offline")
    key = _settings_key(store)
    api_key = _SECRET_VALUES.get(key) or os.getenv("STORYIDE_API_KEY", "")
    if provider == "offline":
        return OfflineProvider()
    if provider == "fake":
        return FakeProvider(fake_response or '{"status":"preview"}')
    if provider not in PROVIDERS:
        raise ProviderUnavailable(f"unsupported model provider: {provider}")
    definition = PROVIDER_DEFAULTS[provider]
    selected_model = str(model_override or values.get("model") or definition["model"]).strip()
    model_metadata = _MODEL_METADATA.get((key, provider, selected_model), {})
    return OpenAICompatibleProvider(
        base_url=str(values.get("base_url") or definition["base_url"]),
        model=selected_model,
        api_key=api_key,
        timeout_seconds=float(values.get("timeout_seconds") or 30),
        provider_name=provider,
        header_builder=_opencode_go_headers if provider == "opencode-go" else None,
        context_window=model_metadata.get("context_window"),
    )


def test_provider(store: Any, request: ModelRequest, *, fake_response: str | None = None) -> dict[str, Any]:
    """Run a provider connection/contract check with a redacted response."""
    try:
        result = provider_for(store, fake_response=fake_response).generate(request)
    except ProviderError as exc:
        return {"status": "failed", "code": exc.code, "message": str(exc)}
    return {
        "status": "succeeded",
        "provider": result.provider,
        "model": result.model,
        "output_mode": request.output_mode,
        "input_fingerprint": request.input_fingerprint,
    }


@dataclass(frozen=True)
class StoryTaskContract:
    """Typed metadata binding an AI result to author-visible source state."""

    task: str
    project_id: str
    input_fingerprint: str
    prompt: str
    chapter_id: str | None = None
    chapter_revision_id: str | None = None
    story_commit_id: str | None = None

    def request(self, *, output_mode: str = "json", model: str = "") -> ModelRequest:
        if self.task not in STORY_TASK_CONTRACTS:
            raise ValueError(f"unsupported story task: {self.task}")
        if not self.input_fingerprint.strip():
            raise ValueError("input_fingerprint is required")
        return ModelRequest(
            task=self.task,
            prompt=self.prompt,
            output_mode=output_mode,
            model=model,
            project_id=self.project_id,
            input_fingerprint=self.input_fingerprint,
            chapter_id=self.chapter_id,
            chapter_revision_id=self.chapter_revision_id,
            story_commit_id=self.story_commit_id,
        )


def validate_story_output(contract: StoryTaskContract, output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        raise InvalidModelOutput("story task output must be an object")
    missing = [field for field in STORY_TASK_CONTRACTS[contract.task] if field not in output]
    if missing:
        raise InvalidModelOutput("story task output is missing: " + ", ".join(missing))
    return dict(output)


def input_fingerprint(value: Any) -> str:
    """Build a stable, provider-independent fingerprint for a task input."""
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
