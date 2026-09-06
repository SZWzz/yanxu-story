"""Provider-neutral model boundary with strict text/JSON output modes."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from urllib import error as urllib_error
from urllib import request as urllib_request
from typing import Any, Protocol


class ProviderUnavailable(RuntimeError):
    pass


class InvalidModelOutput(ValueError):
    pass


class ModelServiceError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelRequest:
    prompt: str
    output_mode: str = "text"
    model: str = "local"
    max_tokens: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.output_mode not in {"text", "json"}:
            raise ValueError("output_mode must be text or json")
        if not self.prompt.strip():
            raise ValueError("prompt is required")


@dataclass(frozen=True)
class ModelResult:
    text: str
    output: Any
    provider: str
    model: str
    usage: dict[str, int] | None = None


class Provider(Protocol):
    name: str

    def generate(self, request: ModelRequest) -> ModelResult: ...


def _validate(request: ModelRequest, text: str, *, provider: str) -> ModelResult:
    if request.output_mode == "text":
        return ModelResult(text=text, output=text, provider=provider, model=request.model)
    try:
        output = json.loads(text)
    except json.JSONDecodeError as exc:
        raise InvalidModelOutput(f"provider returned invalid JSON: {exc.msg}") from exc
    if not isinstance(output, (dict, list)):
        raise InvalidModelOutput("JSON output must be an object or array")
    return ModelResult(text=text, output=output, provider=provider, model=request.model)


class FakeProvider:
    """Deterministic provider for tests and explicit demo mode."""

    name = "fake"

    def __init__(self, response: str):
        self.response = response

    def generate(self, request: ModelRequest) -> ModelResult:
        return _validate(request, self.response, provider=self.name)


class UnconfiguredProvider:
    name = "unconfigured"

    def generate(self, request: ModelRequest) -> ModelResult:
        raise ProviderUnavailable("model provider is not configured")


class OpenAICompatibleProvider:
    """Minimal OpenAI Chat Completions compatible provider.

    The provider intentionally uses the Python standard library so the local
    engine remains usable in the bundled distribution.  Configuration is
    supplied by the process-local settings service; callers never persist the
    API key in a project database or artifact.
    """

    name = "openai-compatible"

    def __init__(self, *, base_url: str, model: str, api_key: str = "", timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.model = model.strip()
        self.api_key = api_key
        self.timeout = max(1.0, min(float(timeout), 120.0))
        if not self.base_url or not self.model:
            raise ProviderUnavailable("model provider is not configured")

    def generate(self, request: ModelRequest) -> ModelResult:
        endpoint = self.base_url if self.base_url.endswith("/chat/completions") else f"{self.base_url}/chat/completions"
        # ModelRequest.model identifies the logical StoryIDE task (for example,
        # ``narrative-director``).  The configured provider model is the model
        # that must be sent to the remote service and reported back to callers.
        body: dict[str, Any] = {"model": self.model, "messages": [{"role": "user", "content": request.prompt}]}
        if request.max_tokens is not None:
            body["max_tokens"] = int(request.max_tokens)
        if request.output_mode == "json":
            body["response_format"] = {"type": "json_object"}
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        http_request = urllib_request.Request(endpoint, data=data, headers=headers, method="POST")
        try:
            with urllib_request.urlopen(http_request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib_error.HTTPError as exc:
            # Do not include response bodies: providers often echo prompts or
            # credentials in diagnostics.  The status is sufficient to retry
            # or show a safe user-facing error.
            raise ModelServiceError(f"provider returned HTTP {exc.code}") from exc
        except (urllib_error.URLError, TimeoutError, OSError) as exc:
            raise ProviderUnavailable(f"provider connection failed: {exc.reason if isinstance(exc, urllib_error.URLError) else exc}") from exc
        try:
            result = json.loads(raw.decode("utf-8"))
            content = result["choices"][0]["message"]["content"]
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise ModelServiceError("provider response did not contain choices[0].message.content") from exc
        if isinstance(content, list):
            content = "".join(str(item.get("text", "")) for item in content if isinstance(item, dict))
        if not isinstance(content, str):
            raise ModelServiceError("provider message content is not text")
        usage = result.get("usage") if isinstance(result, dict) else None
        validated = _validate(request, content, provider=self.name)
        return ModelResult(text=validated.text, output=validated.output, provider=self.name, model=self.model, usage=usage if isinstance(usage, dict) else None)
