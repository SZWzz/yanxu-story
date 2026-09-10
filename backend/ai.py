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
from threading import RLock
from typing import Any, Callable, Mapping, Protocol
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import urlsplit


PROVIDERS = {"offline", "fake", "openai-compatible"}
STORY_TASK_CONTRACTS: dict[str, tuple[str, ...]] = {
    "setting": ("candidates",),
    "direction": ("direction",),
    "outline": ("outline",),
    "draft": ("draft",),
    "review": ("findings",),
}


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
        raise InvalidModelOutput(f"provider returned invalid JSON: {exc.msg}") from exc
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
    ) -> None:
        self.base_url = _validate_base_url(base_url)
        self.model = str(model).strip()
        self.api_key = str(api_key or "")
        self.timeout_seconds = max(1.0, min(float(timeout_seconds), 120.0))
        if not self.base_url or not self.model:
            raise ProviderUnavailable("model provider is not configured")

    def generate(self, request: ModelRequest) -> ModelResult:
        endpoint = (
            self.base_url
            if self.base_url.endswith("/chat/completions")
            else f"{self.base_url}/chat/completions"
        )
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "user", "content": request.prompt}],
        }
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        if request.output_mode == "json":
            payload["response_format"] = {"type": "json_object"}
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        http_request = urllib_request.Request(
            endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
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
            content = response_json["choices"][0]["message"]["content"]
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise ModelServiceError("provider response did not contain message content") from exc
        if isinstance(content, list):
            content = "".join(
                str(item.get("text", "")) for item in content if isinstance(item, Mapping)
            )
        output = _validate_output(request, content, provider=self.name)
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


_SETTINGS_LOCK = RLock()
_SECRET_VALUES: dict[tuple[str, str], str] = {}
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
        next_base_url = _validate_base_url(
            str(base_url if base_url is not None else values.get("base_url", ""))
        )
        next_model = str(model if model is not None else values.get("model", "")).strip()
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


def provider_for(store: Any, *, fake_response: str | None = None) -> Provider:
    values = _settings_values(store)
    provider = str(values.get("provider") or "offline")
    key = _settings_key(store)
    api_key = _SECRET_VALUES.get(key) or os.getenv("STORYIDE_API_KEY", "")
    if provider == "offline":
        return OfflineProvider()
    if provider == "fake":
        return FakeProvider(fake_response or '{"status":"preview"}')
    return OpenAICompatibleProvider(
        base_url=str(values.get("base_url") or ""),
        model=str(values.get("model") or ""),
        api_key=api_key,
        timeout_seconds=float(values.get("timeout_seconds") or 30),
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
