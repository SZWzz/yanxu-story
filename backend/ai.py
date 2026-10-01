"""Provider-neutral AI contracts for the current StoryIDE runtime.

Connection metadata is global within the current vault's shared SQLite store.
Provider credentials are resolved through the global Agent provider registry,
never through project state. Story requests still carry their own project
scope.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from threading import RLock
from typing import Any, Callable, Mapping, Protocol
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import urlsplit

from .provider_credentials import (
    clear_provider_api_key,
    get_provider_profile,
    get_provider_api_key,
    get_provider_secret_version,
    is_provider_disabled,
    normalize_provider_name,
    provider_credential_fingerprint,
    provider_credentials_guard,
    set_provider_profile,
    set_provider_api_key,
)


PROVIDER_DEFAULTS: dict[str, dict[str, str]] = {
    "offline": {"base_url": "", "model": ""},
    "fake": {"base_url": "", "model": ""},
    "openai-compatible": {"base_url": "", "model": ""},
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-5-mini"},
    "deepseek": {"base_url": "https://api.deepseek.com", "model": "deepseek-v4-flash"},
    "glm": {"base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-5.2"},
    "opencode-go": {"base_url": "https://opencode.ai/zen/go/v1", "model": "deepseek-v4-flash"},
    "command-code": {"base_url": "https://api.commandcode.ai/provider/v1", "model": "deepseek/deepseek-v4-flash"},
    "minimax": {"base_url": "https://api.minimax.io/v1", "model": "MiniMax-M2.7"},
    "grok": {"base_url": "https://api.x.ai/v1", "model": "grok-4.6"},
}
PROVIDER_MODEL_OPTIONS: dict[str, tuple[str, ...]] = {
    "openai": ("gpt-5-mini", "gpt-5"),
    "deepseek": ("deepseek-v4-flash", "deepseek-v4-pro"),
    "glm": ("glm-5.2", "glm-4.7"),
    "opencode-go": ("deepseek-v4-flash", "kimi-k2.5", "glm-5", "minimax-m2.5"),
    "command-code": ("deepseek/deepseek-v4-flash",),
    "minimax": ("MiniMax-M2.7", "MiniMax-M2.5"),
    "grok": ("grok-4.6", "grok-4.1-fast"),
}
PROVIDERS = set(PROVIDER_DEFAULTS)


def register_provider(name: str, *, base_url: str, model: str,
                      model_options: tuple[str, ...] = ()) -> dict[str, str]:
    """把一个**新品牌**接进设置页与回合派单。计划 §8 第 6 条要的「经注册接入」就是这里。

    它只动宿主这三张表，模型循环与适配器一概不认识它：品牌选中之后，
    `AgentService` 把 `stream_fn_factory` 递给自己注册的实现，`agent_loop` 收到的仍然是一个
    `stream_fn` 参数。两个刻意的设计点：

    * **原子**：先全部验完再落，任何一格不合格就整笔不落。半个品牌（进了 `PROVIDERS`
      却没有 `PROVIDER_DEFAULTS`）比没有品牌糟得多 —— 设置页能列出它，一选就 KeyError。
    * **不给默认模型就不算注册**：只给端点不给品牌的 `openai-compatible` 是作者手填那一格，
      程序化注册没有可继承的默认值，`provider._max_tokens_for` 与推理档位都从模型名算。
    """

    normalized = normalize_provider_name(name)
    if not normalized:
        raise ValueError("provider 品牌名不能为空")
    with _SETTINGS_LOCK:
        if normalized in PROVIDERS:
            raise ValueError(f"provider 品牌已存在，注册不静默覆盖：{normalized}")
        checked_url = _validate_base_url(str(base_url or ""))
        checked_model = str(model or "").strip()
        if not checked_model:
            raise ValueError(f"注册新 provider 品牌 {normalized!r} 必须给出默认模型")
        options = tuple(str(item).strip() for item in model_options if str(item).strip()) or (checked_model,)
        PROVIDER_DEFAULTS[normalized] = {"base_url": checked_url, "model": checked_model}
        PROVIDER_MODEL_OPTIONS[normalized] = options
        PROVIDERS.add(normalized)
    return dict(PROVIDER_DEFAULTS[normalized])

MODELS_DEV_URL = "https://models.dev/api.json"
MODELS_DEV_TTL_SECONDS = 4 * 60 * 60
MODELS_DEV_PROVIDER_IDS: dict[str, str] = {
    "openai": "openai",
    "deepseek": "deepseek",
    "glm": "zhipuai",
    "opencode-go": "opencode-go",
    "minimax": "minimax",
    "grok": "xai",
}
_REASONING_EFFORT_LADDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
_OPENCODE_DEEPSEEK_EFFORTS = ("low", "medium", "high", "max")
_OPENCODE_KIMI_EFFORTS = ("low", "medium", "high")
_OPENCODE_GLM_EFFORTS = ("high", "max")
STORY_TASK_OUTPUT_PROTOCOL_VERSION = 2
STORY_TASK_OUTPUT_SHAPES: dict[str, dict[str, str]] = {
    "setting": {"candidates": "non_empty_array"},
    "direction": {"direction": "non_empty_string"},
    "outline": {"outline": "non_empty_string"},
    "draft": {"draft": "non_empty_string"},
    "review": {"findings": "array", "goal_results": "array"},
}
STORY_SETTING_CANDIDATE_FIELDS = ("kind", "type", "payload", "risks")
STORY_SETTING_PAYLOAD_FIELDS = {
    "entity": ("kind", "entity_kind", "name", "summary", "aliases", "status", "metadata"),
    "relationship": (
        "source_entity_id", "source_name", "target_entity_id", "target_name",
        "relation_type", "type", "direction", "evidence", "status", "valid_from",
        "valid_to", "visibility", "confidence", "notes", "metadata",
    ),
    "fact": (
        "subject_entity_id", "subject_name", "predicate", "object_entity_id",
        "object_value", "status", "evidence", "valid_from", "valid_to",
        "confidence", "notes", "metadata",
    ),
    "thread": ("title", "name", "summary", "status", "entity_ids", "chapter_ids", "metadata"),
}
STORY_SETTING_PAYLOAD_REQUIRED_ANY = {
    "entity": (("kind", "entity_kind"), ("name",)),
    "relationship": (
        ("source_entity_id", "source_name"),
        ("target_entity_id", "target_name"),
        ("relation_type", "type"),
    ),
    "fact": (
        ("subject_entity_id", "subject_name"),
        ("predicate",),
        ("object_entity_id", "object_value"),
    ),
    "thread": (("title", "name"),),
}
STORY_SETTING_RISK_FIELDS = ("code", "severity", "message")
STORY_REVIEW_FINDING_FIELDS = ("rule_id", "severity", "message", "source")
STORY_REVIEW_SEVERITIES = ("error", "warning", "info")
STORY_REVIEW_GOAL_RESULT_FIELDS = ("goal_id", "status", "reason", "evidence")
STORY_REVIEW_GOAL_STATUSES = ("completed", "unmet", "unknown")
STORY_REVIEW_GOAL_EVIDENCE_FIELDS = ("quote", "start", "end", "revision_id")
STORY_TASK_CONTRACTS: dict[str, tuple[str, ...]] = {
    task: tuple(fields) for task, fields in STORY_TASK_OUTPUT_SHAPES.items()
}


def story_task_output_protocol(task: str) -> dict[str, Any]:
    normalized = str(task or "").strip()
    if normalized not in STORY_TASK_OUTPUT_SHAPES:
        raise ValueError(f"unsupported story task: {normalized}")
    fields = STORY_TASK_OUTPUT_SHAPES[normalized]
    is_text = normalized == "draft"
    protocol: dict[str, Any] = {
        "version": 3 if normalized == "review" else STORY_TASK_OUTPUT_PROTOCOL_VERSION,
        "format": "markdown_text" if is_text else "json_object",
        "required_fields": [] if is_text else list(fields),
        "allowed_fields": [] if is_text else list(fields),
        "field_types": {} if is_text else dict(fields),
    }
    if normalized == "setting":
        protocol["nested_schemas"] = {
            "candidates": {
                "items": {
                    "required_any": [["kind", "type"], ["payload"]],
                    "allowed_fields": list(STORY_SETTING_CANDIDATE_FIELDS),
                    "payload_by_kind": {
                        kind: {
                            "required_any": [list(group) for group in groups],
                            "allowed_fields": list(allowed),
                        }
                        for kind, allowed in STORY_SETTING_PAYLOAD_FIELDS.items()
                        for groups in (STORY_SETTING_PAYLOAD_REQUIRED_ANY[kind],)
                    },
                    "risks": {
                        "item_required_fields": ["code"],
                        "item_allowed_fields": list(STORY_SETTING_RISK_FIELDS),
                    },
                }
            }
        }
    elif normalized == "review":
        protocol["nested_schemas"] = {
            "findings": {
                "items": {
                    "required_fields": ["rule_id", "severity", "message"],
                    "allowed_fields": list(STORY_REVIEW_FINDING_FIELDS),
                    "severity_values": list(STORY_REVIEW_SEVERITIES),
                    "source_type": "object",
                }
            },
            "goal_results": {
                "items": {
                    "required_fields": list(STORY_REVIEW_GOAL_RESULT_FIELDS),
                    "allowed_fields": list(STORY_REVIEW_GOAL_RESULT_FIELDS),
                    "status_values": list(STORY_REVIEW_GOAL_STATUSES),
                    "evidence": {
                        "item_required_fields": list(STORY_REVIEW_GOAL_EVIDENCE_FIELDS),
                        "item_allowed_fields": list(STORY_REVIEW_GOAL_EVIDENCE_FIELDS),
                        "locator": "zero-based Python string offsets into the frozen chapter revision",
                    },
                }
            },
        }
        protocol["report_rules"] = {
            "goal_ids": "use only the frozen ids in chapter_goal_review; cover each configured goal exactly once",
            "no_configured_goals": "return an empty goal_results array; never invent targets",
            "statuses": list(STORY_REVIEW_GOAL_STATUSES),
            "evidence": "completed and unmet require verbatim current-body evidence; unknown may have no evidence",
            "assessment": "model status is a proposal for author review, not a verified semantic fact",
        }
    elif normalized == "draft":
        protocol["response_constraints"] = {"non_empty": True}
    return protocol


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


def reasoning_effort_options(provider: str, model: str) -> list[dict[str, str]]:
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
        # Command Code is a multi-model relay. Its live catalog currently
        # exposes model ids and limits, but not a portable reasoning contract;
        # keep requests conservative until a selected model declares one.
        supported = ("none",)
    elif provider_name in {"openai", "openai-compatible", "deepseek", "glm", "minimax", "grok"}:
        supported = ("none", "low", "medium", "high")
    else:
        supported = ("none",)
    return [{"value": value} for value in supported]


# 客户端身份三件：一些 relay 按 X-Title / User-Agent 做限流与归因，缺了会被当成陌生客户端。
CLIENT_IDENTITY_HEADERS: dict[str, str] = {
    "HTTP-Referer": "https://storyide.local",
    "X-Title": "StoryIDE",
    "User-Agent": "StoryIDE/0.3.2",
}


def agent_wire_headers(provider: str, session_id: str = "", project_id: str = "global") -> dict[str, str]:
    """Agent 请求里**按品牌**多出来的那几格请求头（身份三件由适配器统一带，这里只补约定）。

    `x-opencode-session` 只有 opencode-go 一家认：中继按它做会话亲和，同一会话的续跑落到
    同一后端。没有会话身份时退成项目派生的稳定值 —— 少发这一格不会报错，只会让每一帧都
    像新会话，那种缺陷在现场才看得见。
    """
    if normalize_provider_name(provider) != "opencode-go":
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
    provider_value = normalize_provider_name(provider)
    if provider_value != "opencode-go":
        if provider_value == "command-code" and requested_value != "none":
            return "none", f"Command Code model capability does not declare requested effort {requested_value}"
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
    limit = row.get("limit") if isinstance(row.get("limit"), Mapping) else {}
    context_window = next(
        (
            _positive_int(source.get(key))
            for source in (row, nested, limit)
            for key in (
                "context_window",
                "context_length",
                "max_context_length",
                "max_input_tokens",
                "input_token_limit",
                "context_tokens",
                "context",
                "max_position_embeddings",
                "max_model_len",
                "max_sequence_length",
                "max_seq_len",
                "n_ctx_train",
                "n_ctx",
                "ctx_size",
            )
            if _positive_int(source.get(key)) is not None
        ),
        None,
    )
    max_output_tokens = next(
        (
            _positive_int(source.get(key))
            for source in (row, nested, limit)
            for key in (
                "max_output_tokens",
                "max_completion_tokens",
                "output_token_limit",
                "output",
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


def _metadata_with_source(metadata: Mapping[str, Any] | None, source: str) -> dict[str, Any]:
    """Attach a provenance label to non-sensitive model capability metadata."""

    result = {
        name: value
        for name in ("context_window", "max_output_tokens")
        if (value := _positive_int((metadata or {}).get(name))) is not None
    }
    if result.get("context_window"):
        result["context_window_source"] = source
    if result:
        result["metadata_source"] = source
    return result


def _metadata_has_limits(metadata: Mapping[str, Any] | None) -> bool:
    return bool(
        _positive_int((metadata or {}).get("context_window"))
        or _positive_int((metadata or {}).get("max_output_tokens"))
    )


def _models_dev_cache_path() -> Path:
    explicit = os.getenv("STORYIDE_MODELS_DEV_CACHE_FILE", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    xdg_cache = os.getenv("XDG_CACHE_HOME", "").strip()
    if xdg_cache:
        return Path(xdg_cache).expanduser() / "storyide" / "models_dev_cache.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "StoryIDE" / "models_dev_cache.json"
    if os.name == "nt":
        local_app_data = os.getenv("LOCALAPPDATA", "").strip()
        root = Path(local_app_data).expanduser() if local_app_data else Path.home() / "AppData" / "Local"
        return root / "StoryIDE" / "models_dev_cache.json"
    return Path.home() / ".cache" / "storyide" / "models_dev_cache.json"


def _models_dev_normalize(payload: Any) -> dict[str, dict[str, dict[str, int]]]:
    """Normalize models.dev's provider/model registry to the StoryIDE shape."""

    if not isinstance(payload, Mapping):
        return {}
    providers: dict[str, dict[str, dict[str, int]]] = {}
    for provider_id, provider_row in payload.items():
        if not isinstance(provider_row, Mapping):
            continue
        models = provider_row.get("models")
        if not isinstance(models, Mapping):
            continue
        normalized_models: dict[str, dict[str, int]] = {}
        for model_id, model_row in models.items():
            if not isinstance(model_row, Mapping):
                continue
            resolved_id = str(model_row.get("id") or model_id).strip()
            metadata = _model_metadata(model_row)
            if resolved_id and metadata:
                normalized_models[resolved_id] = metadata
        if normalized_models:
            providers[str(provider_id).strip().lower()] = normalized_models
    return providers


def _read_models_dev_cache(path: Path) -> dict[str, Any] | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError):
        return None
    if not isinstance(raw, Mapping):
        return None
    providers = raw.get("providers")
    fetched_at = raw.get("fetched_at")
    if not isinstance(providers, Mapping):
        return None
    try:
        fetched_at_value = float(fetched_at)
    except (TypeError, ValueError):
        return None
    return {
        "fetched_at": fetched_at_value,
        "etag": str(raw.get("etag") or ""),
        "providers": {
            str(provider).strip().lower(): dict(models)
            for provider, models in providers.items()
            if isinstance(models, Mapping)
        },
    }


def _write_models_dev_cache(path: Path, *, providers: Mapping[str, Any], etag: str) -> None:
    payload = {
        "fetched_at": time.time(),
        "etag": etag,
        "providers": providers,
    }
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


_MODELS_DEV_MEMORY_CACHE: dict[str, dict[str, Any]] = {}


def _load_models_dev_catalog(provider_id: str, *, timeout_seconds: float) -> dict[str, dict[str, int]]:
    """Resolve a provider-aware model catalog with a Hermes-style disk cache."""

    path = _models_dev_cache_path()
    cache_key = str(path.expanduser().resolve())
    now = time.time()
    cached = _MODELS_DEV_MEMORY_CACHE.get(cache_key) or _read_models_dev_cache(path)
    if cached:
        _MODELS_DEV_MEMORY_CACHE[cache_key] = cached
        if now - float(cached.get("fetched_at") or 0) < MODELS_DEV_TTL_SECONDS:
            providers = cached.get("providers") or {}
            return dict(providers.get(provider_id, {}))

    headers = {
        "Accept": "application/json",
        "User-Agent": "StoryIDE/0.3.2",
    }
    if cached and cached.get("etag"):
        headers["If-None-Match"] = str(cached["etag"])
    http_request = urllib_request.Request(MODELS_DEV_URL, headers=headers, method="GET")
    try:
        with urllib_request.urlopen(
            http_request,
            timeout=max(1.0, min(float(timeout_seconds), 30.0)),
        ) as response:
            status = int(getattr(response, "status", 200) or 200)
            if status == 304 and cached:
                cached["fetched_at"] = now
                _MODELS_DEV_MEMORY_CACHE[cache_key] = cached
                _write_models_dev_cache(
                    path,
                    providers=cached.get("providers") or {},
                    etag=str(cached.get("etag") or ""),
                )
                return dict((cached.get("providers") or {}).get(provider_id, {}))
            payload = json.loads(response.read().decode("utf-8"))
            providers = _models_dev_normalize(payload)
            if not providers:
                raise ValueError("models.dev catalog was empty")
            response_headers = getattr(response, "headers", {})
            etag = str(response_headers.get("ETag") or response_headers.get("etag") or "")
            fresh = {"fetched_at": now, "etag": etag, "providers": providers}
            _MODELS_DEV_MEMORY_CACHE[cache_key] = fresh
            _write_models_dev_cache(path, providers=providers, etag=etag)
            return dict(providers.get(provider_id, {}))
    except urllib_error.HTTPError as exc:
        if exc.code == 304 and cached:
            cached["fetched_at"] = now
            _MODELS_DEV_MEMORY_CACHE[cache_key] = cached
            return dict((cached.get("providers") or {}).get(provider_id, {}))
    except (OSError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        pass

    # A stale registry is still more useful than losing a known model window.
    if cached:
        return dict((cached.get("providers") or {}).get(provider_id, {}))
    return {}


def _models_dev_metadata_for_model(
    catalog: Mapping[str, Mapping[str, Any]],
    model: str,
) -> dict[str, int]:
    requested = str(model or "").strip()
    if not requested:
        return {}
    candidates = [requested]
    if "/" in requested:
        candidates.append(requested.rsplit("/", 1)[-1])
    lower_index = {str(key).lower(): value for key, value in catalog.items()}
    for candidate in candidates:
        metadata = catalog.get(candidate) or lower_index.get(candidate.lower())
        if isinstance(metadata, Mapping):
            return {
                name: value
                for name in ("context_window", "max_output_tokens")
                if (value := _positive_int(metadata.get(name))) is not None
            }
    return {}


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
        max_output_tokens: int | None = None,
        reasoning_effort: str = "none",
        dispatch_guard: Callable[[], Any] | None = None,
    ) -> None:
        self.base_url = _validate_base_url(base_url)
        self.model = str(model).strip()
        self.api_key = str(api_key or "")
        self.timeout_seconds = max(1.0, min(float(timeout_seconds), 120.0))
        self.name = provider_name or type(self).name
        self.endpoint_path = "/" + endpoint_path.strip("/")
        self.header_builder = header_builder
        self.context_window = _positive_int(context_window)
        self.max_output_tokens = _positive_int(max_output_tokens)
        self.reasoning_effort = str(reasoning_effort or "none").strip().lower()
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
        endpoint = self.base_url if self.base_url.endswith(self.endpoint_path) else f"{self.base_url}{self.endpoint_path}"
        max_tokens = request.max_tokens
        if self.context_window:
            estimated_input_tokens = max(1, len(request.prompt) // 3)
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
                with self._open_request(http_request) as response:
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
                with self._open_request(retry_request) as response:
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
    persist_settings: bool = True,
) -> dict[str, Any]:
    values = _settings_values(store)
    next_provider = normalize_provider_name(provider if provider is not None else values.get("provider") or "offline")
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
            "metadata_source": "unknown",
        }
    definition = PROVIDER_DEFAULTS[next_provider]
    resolved_base_url = str(base_url or values.get("base_url") or definition["base_url"])
    resolved_model = str(model or values.get("model") or definition["model"])
    resolved_api_key = _resolved_api_key(store, next_provider, explicit=api_key)
    provider_instance = OpenAICompatibleProvider(
        base_url=resolved_base_url,
        model=resolved_model,
        api_key=resolved_api_key,
        timeout_seconds=float(timeout_seconds if timeout_seconds is not None else values.get("timeout_seconds") or 30),
        provider_name=next_provider,
        header_builder=_opencode_go_headers if next_provider == "opencode-go" else None,
    )
    endpoint_error: ProviderError | None = None
    try:
        model_details = provider_instance.list_model_details(project_id=project_id)
    except ProviderError as exc:
        endpoint_error = exc
        model_details = []

    models_dev_provider = MODELS_DEV_PROVIDER_IDS.get(next_provider)
    needs_models_dev = bool(models_dev_provider) and (
        endpoint_error is not None
        or not model_details
        or any(
            not _positive_int((row.get("metadata") or {}).get("context_window"))
            for row in model_details
        )
        or not any(
            str(row.get("id") or "").strip() == resolved_model
            for row in model_details
        )
    )
    models_dev_catalog = (
        _load_models_dev_catalog(
            models_dev_provider,
            timeout_seconds=float(timeout_seconds if timeout_seconds is not None else values.get("timeout_seconds") or 30),
        )
        if needs_models_dev and models_dev_provider
        else {}
    )

    if endpoint_error is not None and not models_dev_catalog:
        return {
            "status": "failed",
            "provider": next_provider,
            "models": fallback,
            "model_metadata": {},
            "source": "builtin",
            "metadata_source": "unknown",
            "code": endpoint_error.code,
            "message": str(endpoint_error),
        }

    endpoint_succeeded = endpoint_error is None
    if model_details:
        enriched_details: list[dict[str, Any]] = []
        for row in model_details:
            provider_metadata = _metadata_with_source(row.get("metadata"), "provider")
            registry_metadata = _models_dev_metadata_for_model(models_dev_catalog, row["id"])
            if registry_metadata and not _positive_int(provider_metadata.get("context_window")):
                provider_metadata.update(_metadata_with_source(registry_metadata, "models.dev"))
            elif registry_metadata and not _positive_int(provider_metadata.get("max_output_tokens")):
                provider_metadata["max_output_tokens"] = registry_metadata["max_output_tokens"]
                provider_metadata["metadata_source"] = "mixed"
            enriched_details.append({"id": row["id"], "metadata": provider_metadata})
        model_details = enriched_details
    elif models_dev_catalog:
        model_details = [
            {
                "id": model_id,
                "metadata": _metadata_with_source(metadata, "models.dev"),
            }
            for model_id, metadata in models_dev_catalog.items()
        ]

    # If the endpoint omitted the selected model, expose the registry's known
    # entry so changing to that model does not leave the settings UI unknown.
    model_ids = {str(row.get("id") or "").strip() for row in model_details}
    if resolved_model and resolved_model not in model_ids:
        registry_metadata = _models_dev_metadata_for_model(models_dev_catalog, resolved_model)
        if registry_metadata:
            model_details.append(
                {
                    "id": resolved_model,
                    "metadata": _metadata_with_source(registry_metadata, "models.dev"),
                }
            )

    models = [row["id"] for row in model_details]
    model_metadata = {
        row["id"]: row["metadata"]
        for row in model_details
        if _metadata_has_limits(row.get("metadata"))
    }
    for row in model_details:
        if _metadata_has_limits(row.get("metadata")):
            _MODEL_METADATA[(_settings_key(store), next_provider, row["id"])] = row["metadata"]
    saved_provider = normalize_provider_name(values.get("provider") or "offline")
    saved_model = str(values.get("model") or "").strip()
    if persist_settings and saved_provider == next_provider and saved_model:
        selected_metadata = next(
            (
                dict(row.get("metadata") or {})
                for row in model_details
                if str(row.get("id") or "").strip() == saved_model and row.get("metadata")
            ),
            None,
        )
        if (
            selected_metadata
            and _positive_int(selected_metadata.get("context_window"))
            and str(values.get("context_window_source") or "").strip().lower() != "manual"
        ):
            selected_source = str(selected_metadata.get("context_window_source") or "provider")
            with store._connect() as connection:
                connection.execute(
                    """
                    UPDATE story_model_settings
                    SET context_window = ?,
                        max_output_tokens = ?,
                        context_window_source = ?,
                        context_window_updated_at = datetime('now')
                    WHERE project_id = ?
                    """,
                    (
                        _positive_int(selected_metadata.get("context_window")),
                        _positive_int(selected_metadata.get("max_output_tokens")),
                        selected_source,
                        _GLOBAL_SCOPE_ID,
                    ),
                )
            set_provider_profile(
                next_provider,
                {
                    "base_url": values.get("base_url") or PROVIDER_DEFAULTS[next_provider]["base_url"],
                    "model": saved_model,
                    "timeout_seconds": values.get("timeout_seconds") or 30,
                    "context_window": _positive_int(selected_metadata.get("context_window")),
                    "max_output_tokens": _positive_int(selected_metadata.get("max_output_tokens")),
                    "context_window_source": selected_source,
                },
            )
    metadata_sources = {
        str(row.get("metadata", {}).get("context_window_source") or "")
        for row in model_details
        if _positive_int((row.get("metadata") or {}).get("context_window"))
    }
    metadata_source = (
        next(iter(metadata_sources))
        if len(metadata_sources) == 1
        else "mixed"
        if metadata_sources
        else "unknown"
    )
    return {
        "status": "succeeded",
        "provider": next_provider,
        "models": models or fallback,
        "model_metadata": model_metadata,
        "source": "remote" if endpoint_succeeded and models else "models-dev" if models else "builtin",
        "metadata_source": metadata_source,
    }


_SETTINGS_LOCK = RLock()
_MODEL_METADATA: dict[tuple[tuple[str, str], str, str], dict[str, Any]] = {}
_GLOBAL_SCOPE_ID = "__global__"


def _settings_key(store: Any) -> tuple[str, str]:
    return str(store.db_path.resolve()), _GLOBAL_SCOPE_ID


def _cached_model_metadata(store: Any, provider: str, model: str) -> dict[str, Any]:
    """Return non-secret model limits learned from the provider model catalog."""

    key = (_settings_key(store), normalize_provider_name(provider), str(model or "").strip())
    cached = _MODEL_METADATA.get(key)
    if isinstance(cached, Mapping):
        result: dict[str, Any] = {
            name: value
            for name in ("context_window", "max_output_tokens")
            if (value := _positive_int(cached.get(name))) is not None
        }
        if result.get("context_window"):
            result["context_window_source"] = str(
                cached.get("context_window_source") or cached.get("metadata_source") or "provider"
            )
        if result:
            result["metadata_source"] = str(cached.get("metadata_source") or result.get("context_window_source") or "provider")
        return result
    return {}


def _merge_cached_model_metadata(store: Any, values: Mapping[str, Any]) -> dict[str, Any]:
    merged = dict(values)
    provider = normalize_provider_name(merged.get("provider"))
    model = str(merged.get("model") or "").strip()
    cached = _cached_model_metadata(store, provider, model)
    if not _positive_int(merged.get("context_window")) and cached.get("context_window"):
        merged["context_window"] = cached["context_window"]
        merged["max_output_tokens"] = cached.get("max_output_tokens")
        merged["context_window_source"] = cached.get("context_window_source") or "provider"
    return merged


def _opencode_auth_path() -> Path:
    """Return the local OpenCode credential file without copying its contents."""

    explicit = os.getenv("OPENCODE_AUTH_FILE", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    data_home = os.getenv("XDG_DATA_HOME", "").strip()
    if data_home:
        return Path(data_home).expanduser() / "opencode" / "auth.json"
    return Path.home() / ".local" / "share" / "opencode" / "auth.json"


def _opencode_go_auth_key() -> str:
    """Read the legacy OpenCode Go credential for one-time migration only.

    Runtime provider resolution is file-backed for every provider.  This
    compatibility read lets an existing OpenCode installation be migrated into
    StoryIDE's encrypted provider registry without copying the secret into
    project state, a response payload, or a backup.
    """

    try:
        payload = json.loads(_opencode_auth_path().read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError):
        return ""
    entry = payload.get("opencode") if isinstance(payload, dict) else None
    if not isinstance(entry, dict):
        return ""
    return str(entry.get("key") or "").strip()


def _provider_environment_api_key(provider: str) -> str:
    """Read only the explicitly provider-scoped environment credential."""

    normalized = re.sub(r"[^A-Za-z0-9]+", "_", normalize_provider_name(provider)).strip("_").upper()
    if not normalized:
        return ""
    return os.getenv(f"STORYIDE_{normalized}_API_KEY", "").strip()


def _legacy_environment_api_key() -> str:
    """Read the pre-provider-scope key for active-provider migration only."""

    return os.getenv("STORYIDE_API_KEY", "").strip()


def _resolved_api_key(
    store: Any,
    provider: str,
    *,
    explicit: str | None = None,
) -> str:
    """Resolve a provider secret from the shared provider credential paths."""

    if str(explicit or "").strip():
        return str(explicit).strip()
    if is_provider_disabled(provider):
        return ""
    configured = get_provider_api_key(provider)
    if configured:
        return configured
    configured = _provider_environment_api_key(provider)
    if configured:
        return configured
    # Keep old deployments usable without allowing the legacy generic key to
    # make every provider look configured.  `store=None` is deliberately not
    # allowed to use this fallback because it is used for the per-provider
    # public status map.
    if store is not None:
        active_provider = normalize_provider_name(_settings_values(store).get("provider") or "offline")
        if active_provider == normalize_provider_name(provider):
            configured = _legacy_environment_api_key()
            if configured:
                return configured
    if normalize_provider_name(provider) == "opencode-go":
        legacy = _opencode_go_auth_key()
        if legacy:
            set_provider_api_key(provider, legacy)
            return get_provider_api_key(provider)
    return ""


def _secret_storage_label(store: Any, provider: str, api_key: str) -> str:
    if api_key and get_provider_api_key(provider):
        return "provider-file"
    if api_key and _provider_environment_api_key(provider):
        return "environment"
    if api_key and store is not None:
        active_provider = normalize_provider_name(_settings_values(store).get("provider") or "offline")
        if active_provider == normalize_provider_name(provider) and _legacy_environment_api_key():
            return "environment"
    if api_key and normalize_provider_name(provider) == "opencode-go" and _opencode_go_auth_key():
        return "environment"
    return "none"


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
                context_window INTEGER,
                max_output_tokens INTEGER,
                context_window_source TEXT NOT NULL DEFAULT '',
                context_window_updated_at TEXT NOT NULL DEFAULT '',
                reasoning_effort TEXT NOT NULL DEFAULT 'none',
                updated_at TEXT NOT NULL
            )
            """
        )
        columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(story_model_settings)").fetchall()
        }
        migrations = {
            "context_window": "ALTER TABLE story_model_settings ADD COLUMN context_window INTEGER",
            "max_output_tokens": "ALTER TABLE story_model_settings ADD COLUMN max_output_tokens INTEGER",
            "context_window_source": "ALTER TABLE story_model_settings ADD COLUMN context_window_source TEXT NOT NULL DEFAULT ''",
            "context_window_updated_at": "ALTER TABLE story_model_settings ADD COLUMN context_window_updated_at TEXT NOT NULL DEFAULT ''",
            "reasoning_effort": "ALTER TABLE story_model_settings ADD COLUMN reasoning_effort TEXT NOT NULL DEFAULT 'none'",
        }
        for column, statement in migrations.items():
            if column not in columns:
                connection.execute(statement)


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
                    (project_id, provider, base_url, model, timeout_seconds, reasoning_effort, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        _GLOBAL_SCOPE_ID,
                        legacy_values["provider"],
                        legacy_values["base_url"],
                        legacy_values["model"],
                        legacy_values["timeout_seconds"],
                        legacy_values.get("reasoning_effort") or "none",
                        legacy_values["updated_at"],
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM story_model_settings WHERE project_id = ?",
                    (_GLOBAL_SCOPE_ID,),
                ).fetchone()
    if row:
        values = dict(row)
    else:
        values = {
        "project_id": _GLOBAL_SCOPE_ID,
        "provider": os.getenv("STORYIDE_PROVIDER", "offline").strip() or "offline",
        "base_url": os.getenv("STORYIDE_BASE_URL", "").strip(),
        "model": os.getenv("STORYIDE_MODEL", "").strip(),
        "timeout_seconds": 30.0,
        "context_window": None,
        "max_output_tokens": None,
        "context_window_source": "",
        "context_window_updated_at": "",
        "reasoning_effort": "none",
        }
    # The provider registry is the authoritative per-provider profile.  The
    # SQLite row remains a compatibility mirror for old installations and for
    # the active-provider pointer, but UI, catalog discovery and Agent model
    # construction all read the same file-backed profile here.
    provider = normalize_provider_name(values.get("provider") or "offline")
    values["provider"] = provider
    profile = get_provider_profile(provider)
    if profile:
        for field in (
            "base_url",
            "model",
            "timeout_seconds",
            "context_window",
            "max_output_tokens",
            "context_window_source",
            "reasoning_effort",
        ):
            if field in profile:
                values[field] = profile[field]
    return values


def _public_settings(
    values: Mapping[str, Any],
    *,
    has_api_key: bool,
    secret_storage: str = "none",
) -> dict[str, Any]:
    provider = normalize_provider_name(values.get("provider") or "offline")
    configured = provider == "offline" or bool(values.get("base_url") and values.get("model"))
    context_window = _positive_int(values.get("context_window"))
    max_output_tokens = _positive_int(values.get("max_output_tokens"))
    effective_input_tokens = None
    effective_output_tokens = None
    effective_input_chars = None
    if context_window:
        # Keep the public settings DTO aligned with the Agent Harness without
        # importing it during module initialization (the harness depends on
        # this module for provider construction).
        from .agent_harness import context_budget_details

        budget = context_budget_details(
            context_window,
            max_output_tokens=max_output_tokens,
        )
        effective_input_tokens = budget["effective_input_tokens"]
        effective_output_tokens = budget["effective_output_tokens"]
        effective_input_chars = budget["effective_input_chars"]
    requested_reasoning_effort = str(values.get("reasoning_effort") or "none").strip().lower()
    if requested_reasoning_effort not in _REASONING_EFFORT_LADDER:
        requested_reasoning_effort = "none"
    effective_reasoning_effort, reasoning_effort_fallback = normalize_reasoning_effort(
        provider,
        str(values.get("model") or ""),
        requested_reasoning_effort,
    )
    provider_credentials = {}
    for provider_name in sorted(PROVIDERS):
        provider_profile = get_provider_profile(provider_name)
        if provider_name == provider:
            # The active provider was resolved with the actual settings store;
            # reuse only its boolean/storage metadata here. This keeps the
            # legacy active-provider fallback visible without exposing the key
            # or applying it to every provider row.
            provider_has_api_key = bool(has_api_key)
            provider_secret_storage = secret_storage
            provider_model = str(values.get("model") or "")
            provider_requested_effort = requested_reasoning_effort
        else:
            provider_key = _resolved_api_key(store=None, provider=provider_name)
            provider_has_api_key = bool(provider_key)
            provider_secret_storage = _secret_storage_label(None, provider_name, provider_key)
            provider_model = str(provider_profile.get("model") or "")
            provider_requested_effort = str(provider_profile.get("reasoning_effort") or "none").strip().lower()
            if provider_requested_effort not in _REASONING_EFFORT_LADDER:
                provider_requested_effort = "none"
        provider_effective_effort, provider_effort_fallback = normalize_reasoning_effort(
            provider_name,
            provider_model,
            provider_requested_effort,
        )
        provider_credentials[provider_name] = {
            "has_api_key": provider_has_api_key,
            "secret_storage": provider_secret_storage,
            "reasoning_effort": provider_requested_effort,
            "effective_reasoning_effort": provider_effective_effort,
            "reasoning_effort_fallback": provider_effort_fallback,
            "reasoning_effort_options": reasoning_effort_options(provider_name, provider_model),
        }
    return {
        "provider": provider,
        "base_url": str(values.get("base_url") or ""),
        "model": str(values.get("model") or ""),
        "timeout_seconds": float(values.get("timeout_seconds") or 30),
        "context_window": context_window,
        "max_output_tokens": max_output_tokens,
        "reasoning_effort": requested_reasoning_effort,
        "requested_reasoning_effort": requested_reasoning_effort,
        "effective_reasoning_effort": effective_reasoning_effort,
        "reasoning_effort_fallback": reasoning_effort_fallback,
        "reasoning_effort_options": reasoning_effort_options(
            provider,
            str(values.get("model") or ""),
        ),
        "effective_input_tokens": effective_input_tokens,
        "effective_output_tokens": effective_output_tokens,
        "effective_input_chars": effective_input_chars,
        "context_window_source": str(values.get("context_window_source") or ""),
        "context_window_updated_at": str(values.get("context_window_updated_at") or ""),
        "has_api_key": bool(has_api_key),
        "status": "configured_unverified" if configured and provider != "offline" else "offline",
        "secret_storage": secret_storage,
        "provider_credentials": provider_credentials,
        "scope": "global",
    }


def get_model_settings(store: Any) -> dict[str, Any]:
    with _SETTINGS_LOCK, provider_credentials_guard():
        values = _merge_cached_model_metadata(store, _settings_values(store))
        key = _settings_key(store)
        values["_db_path"] = key[0]
        provider = normalize_provider_name(values.get("provider") or "offline")
        resolved_key = _resolved_api_key(store, provider)
        return _public_settings(
            values,
            has_api_key=bool(resolved_key),
            secret_storage=_secret_storage_label(store, provider, resolved_key),
        )


def get_model_settings_epoch(store: Any) -> dict[str, Any]:
    """Return non-secret settings identity used to fence queued Agent runs."""

    with _SETTINGS_LOCK, provider_credentials_guard():
        values = _settings_values(store)
        provider = normalize_provider_name(values.get("provider") or "offline")
        api_key = _resolved_api_key(store, provider)
        secret_source = _secret_storage_label(store, provider, api_key)
        return {
            "settings_updated_at": str(values.get("updated_at") or ""),
            "secret_version": get_provider_secret_version(provider),
            "secret_fingerprint": provider_credential_fingerprint(provider, secret_source, api_key),
        }


def get_model_settings_snapshot(store: Any) -> dict[str, Any]:
    """Read public provider settings and their non-secret epoch atomically."""

    with _SETTINGS_LOCK, provider_credentials_guard():
        stored_values = _settings_values(store)
        values = _merge_cached_model_metadata(store, stored_values)
        provider = normalize_provider_name(values.get("provider") or "offline")
        resolved_key = _resolved_api_key(store, provider)
        snapshot = _public_settings(
            values,
            has_api_key=bool(resolved_key),
            secret_storage=_secret_storage_label(store, provider, resolved_key),
        )
        snapshot.update(
            settings_updated_at=str(values.get("updated_at") or ""),
            secret_version=get_provider_secret_version(provider),
            secret_fingerprint=provider_credential_fingerprint(
                provider,
                str(snapshot.get("secret_storage") or "none"),
                resolved_key,
            ),
            durable_context_window=_positive_int(stored_values.get("context_window")),
            durable_max_output_tokens=_positive_int(stored_values.get("max_output_tokens")),
            context_limits_persisted=bool(
                _positive_int(stored_values.get("context_window"))
                or _positive_int(stored_values.get("max_output_tokens"))
            ),
        )
        return snapshot


def resolve_provider_api_key(store: Any, provider: str | None = None) -> str:
    """Resolve a provider secret for an in-process model adapter only.

    The value is intentionally not part of the public settings response or any
    StoryIDE project state.  PydanticAI needs the same ephemeral credential
    resolution as the existing provider test/generation boundary.
    """

    with _SETTINGS_LOCK:
        values = _settings_values(store)
        resolved_provider = normalize_provider_name(provider or values.get("provider") or "offline")
        return _resolved_api_key(store, resolved_provider)


def _refuse_if_provider_config_drifted(store: Any, snapshot: Mapping[str, Any]) -> None:
    """排队的回合不许在配置已经变了之后按旧配置发出去。

    一条排队中的回合带的是一份**服务端**创建的配置快照。作者在这期间换了 Key、改了端点或
    换了模型，这一跑就不该再用旧的那一份去发请求 —— 那等于凭据轮换之后还有一笔写会用退役
    的 Key 打出去。公开 DTO 把凭据来源叫 `secret_storage`，持久快照里保留内部名
    `secret_source`：比的是同一个语义值，不许把命名差当成「配置变了」。
    """
    live = get_model_settings(store)
    for key in (
        "provider",
        "base_url",
        "model",
        "timeout_seconds",
        "context_window",
        "max_output_tokens",
        "secret_source",
    ):
        expected = snapshot.get(key)
        if key == "secret_source" and expected is None:
            # Public snapshots use `secret_storage`; durable Agent snapshots use
            # `secret_source`. Both carry only the credential-store label.
            expected = snapshot.get("secret_storage")
        actual = live.get("secret_storage") if key == "secret_source" else live.get(key)
        if key == "timeout_seconds":
            try:
                drifted = abs(float(expected or 0) - float(actual or 0)) > 1e-9
            except (TypeError, ValueError) as exc:
                raise ProviderUnavailable("Agent provider configuration changed; please retry") from exc
            if drifted:
                raise ProviderUnavailable("Agent provider configuration changed; please retry")
        elif expected is not None and str(expected) != str(actual):
            raise ProviderUnavailable("Agent provider configuration changed; please retry")
    epoch = get_model_settings_epoch(store)
    for key in ("settings_updated_at", "secret_version", "secret_fingerprint"):
        expected = snapshot.get(key)
        if expected is not None and str(expected) != str(epoch.get(key)):
            raise ProviderUnavailable("Agent provider credentials changed; please retry")


def assert_model_settings_snapshot_current(store: Any, snapshot: Mapping[str, Any]) -> None:
    """Reject queued work when its non-secret model settings snapshot has drifted."""

    _refuse_if_provider_config_drifted(store, snapshot)


def assert_story_model_settings_snapshot_current(store: Any, snapshot: Mapping[str, Any]) -> None:
    """Bind narrative jobs to durable config, ignoring transient model-catalog cache data."""

    stable_snapshot = {
        key: snapshot[key]
        for key in (
            "provider", "base_url", "model", "timeout_seconds", "secret_source",
            "secret_storage", "settings_updated_at", "secret_version",
            "secret_fingerprint",
        )
        if key in snapshot
    }
    _refuse_if_provider_config_drifted(store, stable_snapshot)
    live = get_model_settings(store)
    for key in ("reasoning_effort",):
        expected = snapshot.get(key)
        if expected is not None and str(expected) != str(live.get(key)):
            raise ProviderUnavailable("Story provider configuration changed; create a new run")
    stored_values = _settings_values(store)
    for key, durable_key in (
        ("context_window", "durable_context_window"),
        ("max_output_tokens", "durable_max_output_tokens"),
    ):
        if durable_key in snapshot:
            expected = _positive_int(snapshot.get(durable_key))
            actual = _positive_int(stored_values.get(key))
            if expected != actual:
                raise ProviderUnavailable("Story provider context limits changed; create a new run")


@contextmanager
def story_model_settings_snapshot_guard(store: Any, snapshot: Mapping[str, Any]):
    """Fence settings and credentials from snapshot validation through provider dispatch."""

    with _SETTINGS_LOCK, provider_credentials_guard():
        assert_story_model_settings_snapshot_current(store, snapshot)
        yield


def resolve_agent_endpoint(store: Any, settings: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """把 Agent 的 provider 配置解析成「能发请求的那份端点描述」，配置不全就**在发请求之前**拒绝。

    两个引擎共用这一把尺子（0.6.0 P09 换默认引擎时加）：旧引擎以前在自己的模型工厂里写一遍，
    新引擎再写一遍就会出现「同一份配置一边拒绝一边照发」。凭据故意不落进 attempt config，
    所以这里按 provider 现取；返回的 `api_key` 只许交给适配器，不许进事件、DTO 或日志。
    """

    values = dict(settings or get_model_settings(store))
    if settings:
        _refuse_if_provider_config_drifted(store, settings)
    provider = normalize_provider_name(values.get("provider") or "offline")
    model = str(values.get("model") or "").strip()
    if provider in {"fake", "test"}:
        raise ProviderUnavailable("fake/test Agent provider 只能由测试注入的模型面使用")
    if provider in {"", "offline"}:
        raise ProviderUnavailable("没有配置可用的 Agent 模型服务")
    if provider not in PROVIDER_DEFAULTS:
        raise ProviderUnavailable("Agent 模型 provider 配置无效")
    defaults = PROVIDER_DEFAULTS[provider]
    if not model:
        model = str(defaults.get("model") or "").strip()
    base_url = str(values.get("base_url") or defaults.get("base_url") or "").strip()
    api_key = resolve_provider_api_key(store, provider)
    if not base_url or not model or not api_key:
        raise ProviderUnavailable("Agent 模型服务未配置完整")
    return {
        "provider": provider,
        "model": model,
        "base_url": base_url,
        "api_key": api_key,
        "timeout_seconds": float(values.get("timeout_seconds") or 30.0),
        "reasoning_effort": str(values.get("reasoning_effort") or "none"),
    }


def update_model_settings(
    store: Any,
    *,
    provider: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    clear_api_key: bool = False,
    timeout_seconds: float | None = None,
    context_window_override: int | None = None,
    clear_context_window_override: bool = False,
    reasoning_effort: str | None = None,
) -> dict[str, Any]:
    with _SETTINGS_LOCK:
        values = _settings_values(store)
        next_provider = normalize_provider_name(provider if provider is not None else values["provider"])
        if next_provider not in PROVIDERS:
            raise ValueError(f"unsupported provider: {next_provider}")
        defaults = PROVIDER_DEFAULTS[next_provider]
        saved_provider_profile = get_provider_profile(next_provider)
        provider_changed = next_provider != normalize_provider_name(values.get("provider") or "offline")
        raw_base_url = base_url if base_url is not None else (
            saved_provider_profile.get("base_url") or defaults["base_url"] or values.get("base_url", "")
            if provider_changed else values.get("base_url", "")
        )
        raw_model = model if model is not None else (
            saved_provider_profile.get("model") or defaults["model"] or values.get("model", "")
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
        if api_key is not None and not clear_api_key:
            # A key travels in an HTTP header, and headers are latin-1. A key that cannot
            # be encoded must be refused at this boundary: storing it produced a 200 plus
            # "已配置", and the failure only surfaced later as a Python codec error inside
            # the connection test.
            try:
                str(api_key).strip().encode("latin-1")
            except UnicodeEncodeError as exc:
                raise ValueError(
                    "api_key must only contain characters that can be sent in an HTTP header"
                ) from exc
        key = _settings_key(store)
        same_model = (
            next_provider == normalize_provider_name(values.get("provider") or "offline")
            and next_model == str(values.get("model") or "").strip()
        )
        next_reasoning_effort = str(
            reasoning_effort
            if reasoning_effort is not None
            else (
                saved_provider_profile.get("reasoning_effort")
                if provider_changed
                else values.get("reasoning_effort")
            )
            or "none"
        ).strip().lower()
        if next_reasoning_effort not in _REASONING_EFFORT_LADDER:
            raise ValueError("reasoning_effort is unsupported")
        manual_context_window = _positive_int(context_window_override)
        if context_window_override is not None and not manual_context_window:
            raise ValueError("context_window_override must be a positive integer")
        if manual_context_window and clear_context_window_override:
            raise ValueError("context window override cannot be set and cleared together")
        saved_manual_override = (
            same_model
            and str(values.get("context_window_source") or "").strip().lower() == "manual"
            and _positive_int(values.get("context_window"))
        )
        if manual_context_window:
            cached_metadata = _cached_model_metadata(store, next_provider, next_model)
            if same_model and not cached_metadata.get("max_output_tokens"):
                cached_metadata["max_output_tokens"] = _positive_int(values.get("max_output_tokens"))
            cached_metadata.update(
                {
                    "context_window": manual_context_window,
                    "context_window_source": "manual",
                    "metadata_source": "manual",
                }
            )
        elif saved_manual_override and not clear_context_window_override:
            cached_metadata = {
                "context_window": _positive_int(values.get("context_window")),
                "max_output_tokens": _positive_int(values.get("max_output_tokens")),
                "context_window_source": "manual",
                "metadata_source": "manual",
            }
        else:
            cached_metadata = _cached_model_metadata(store, next_provider, next_model)
        if not cached_metadata and provider_changed and not clear_context_window_override:
            profile_context = {
                name: value
                for name in ("context_window", "max_output_tokens")
                if (value := _positive_int(saved_provider_profile.get(name))) is not None
            }
            if profile_context.get("context_window"):
                profile_context["context_window_source"] = str(
                    saved_provider_profile.get("context_window_source") or "provider"
                )
                cached_metadata = profile_context
        if not cached_metadata and same_model and not clear_context_window_override:
            cached_metadata = {
                name: value
                for name in ("context_window", "max_output_tokens")
                if (value := _positive_int(values.get(name))) is not None
            }
            if cached_metadata.get("context_window"):
                cached_metadata["context_window_source"] = str(
                    values.get("context_window_source") or "provider"
                )
        if clear_api_key:
            clear_provider_api_key(next_provider)
        elif api_key:
            set_provider_api_key(next_provider, str(api_key))
        set_provider_profile(
            next_provider,
            {
                "base_url": next_base_url,
                "model": next_model,
                "timeout_seconds": next_timeout,
                "context_window": cached_metadata.get("context_window"),
                "max_output_tokens": cached_metadata.get("max_output_tokens"),
                "context_window_source": cached_metadata.get("context_window_source", "") if cached_metadata else "",
                "reasoning_effort": next_reasoning_effort,
            },
        )
        with store._connect() as connection:
            connection.execute(
                """
                INSERT INTO story_model_settings
                (project_id, provider, base_url, model, timeout_seconds,
                context_window, max_output_tokens, context_window_source,
                 context_window_updated_at, reasoning_effort, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                ON CONFLICT(project_id) DO UPDATE SET
                    provider = excluded.provider,
                    base_url = excluded.base_url,
                    model = excluded.model,
                    timeout_seconds = excluded.timeout_seconds,
                    context_window = excluded.context_window,
                    max_output_tokens = excluded.max_output_tokens,
                    context_window_source = excluded.context_window_source,
                    context_window_updated_at = excluded.context_window_updated_at,
                    reasoning_effort = excluded.reasoning_effort,
                    updated_at = excluded.updated_at
                """,
                (
                    _GLOBAL_SCOPE_ID,
                    next_provider,
                    next_base_url,
                    next_model,
                    next_timeout,
                    cached_metadata.get("context_window"),
                    cached_metadata.get("max_output_tokens"),
                    cached_metadata.get("context_window_source") if cached_metadata else "",
                    str(values.get("context_window_updated_at") or "") if same_model and cached_metadata else "",
                    next_reasoning_effort,
                ),
            )
        values.update(
            provider=next_provider,
            base_url=next_base_url,
            model=next_model,
            timeout_seconds=next_timeout,
            context_window=cached_metadata.get("context_window"),
            max_output_tokens=cached_metadata.get("max_output_tokens"),
            context_window_source=cached_metadata.get("context_window_source", "") if cached_metadata else "",
            reasoning_effort=next_reasoning_effort,
            _db_path=key[0],
        )
        resolved_key = _resolved_api_key(store, next_provider)
        return _public_settings(
            values,
            has_api_key=bool(resolved_key),
            secret_storage=_secret_storage_label(store, next_provider, resolved_key),
        )


def provider_for(
    store: Any,
    *,
    fake_response: str | None = None,
    model_override: str | None = None,
    settings_snapshot: Mapping[str, Any] | None = None,
) -> Provider:
    # Validate and construct from one locked view. In particular, the narrative
    # worker must not validate a queued snapshot and then build an adapter from
    # settings that changed in between those two operations.
    with _SETTINGS_LOCK, provider_credentials_guard():
        if settings_snapshot is not None:
            assert_story_model_settings_snapshot_current(store, settings_snapshot)
        values = _settings_values(store)
        provider = normalize_provider_name(values.get("provider") or "offline")
        api_key = _resolved_api_key(store, provider)
        if provider == "offline":
            return OfflineProvider()
        if provider == "fake":
            return FakeProvider(fake_response or '{"status":"preview"}')
        if provider not in PROVIDERS:
            raise ProviderUnavailable(f"unsupported model provider: {provider}")
        definition = PROVIDER_DEFAULTS[provider]
        selected_model = str(model_override or values.get("model") or definition["model"]).strip()
        values = _merge_cached_model_metadata(store, values)
        manual_context_window = (
            _positive_int(values.get("context_window"))
            if str(values.get("context_window_source") or "").strip().lower() == "manual"
            else None
        )
        model_metadata = {} if manual_context_window else _cached_model_metadata(store, provider, selected_model)
        return OpenAICompatibleProvider(
            base_url=str(values.get("base_url") or definition["base_url"]),
            model=selected_model,
            api_key=api_key,
            timeout_seconds=float(values.get("timeout_seconds") or 30),
            provider_name=provider,
            header_builder=_opencode_go_headers if provider == "opencode-go" else None,
            context_window=manual_context_window or model_metadata.get("context_window") or _positive_int(values.get("context_window")),
            max_output_tokens=model_metadata.get("max_output_tokens") or _positive_int(values.get("max_output_tokens")),
            reasoning_effort=str(values.get("reasoning_effort") or "none"),
            dispatch_guard=(
                (lambda: story_model_settings_snapshot_guard(store, settings_snapshot))
                if settings_snapshot is not None
                else None
            ),
        )


def test_provider(store: Any, request: ModelRequest, *, fake_response: str | None = None) -> dict[str, Any]:
    """Run a provider connection/contract check with a redacted response.

    ``simulated`` is part of the contract, not decoration: a caller that supplied its own
    ``fake_response`` proved only that the plumbing runs. Without it the settings surface
    could show "connected" for a reply that never left the machine.
    """

    simulated = fake_response is not None
    try:
        result = provider_for(store, fake_response=fake_response).generate(request)
    except ProviderError as exc:
        return {"status": "failed", "code": exc.code, "message": str(exc), "simulated": simulated}
    return {
        "status": "succeeded",
        "provider": result.provider,
        "model": result.model,
        "output_mode": request.output_mode,
        "input_fingerprint": request.input_fingerprint,
        "simulated": simulated,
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


def _reject_unknown_fields(value: Mapping[str, Any], allowed: tuple[str, ...], label: str) -> None:
    unknown = sorted(set(value) - set(allowed))
    if unknown:
        raise InvalidModelOutput(
            f"story task {label} has unsupported fields: " + ", ".join(str(item) for item in unknown)
        )


def _require_any_non_empty_text(
    value: Mapping[str, Any], groups: tuple[tuple[str, ...], ...], label: str
) -> None:
    for group in groups:
        if not any(isinstance(value.get(field), str) and value[field].strip() for field in group):
            raise InvalidModelOutput(
                f"story task {label} requires one non-empty field from: " + ", ".join(group)
            )


def _validate_evidence_items(value: Any, label: str) -> None:
    if not isinstance(value, list):
        raise InvalidModelOutput(f"story task {label} must be an array")
    allowed = ("source", "locator", "quote", "revision_id", "start", "end")
    for index, item in enumerate(value):
        item_label = f"{label}[{index}]"
        if not isinstance(item, Mapping):
            raise InvalidModelOutput(f"story task {item_label} must be an object")
        _reject_unknown_fields(item, allowed, item_label)
        if not isinstance(item.get("source"), str) or not item["source"].strip():
            raise InvalidModelOutput(f"story task {item_label}.source must be non-empty text")
        for field in allowed[1:]:
            member = item.get(field)
            if member is not None and not isinstance(member, (str, int)):
                raise InvalidModelOutput(f"story task {item_label}.{field} must be text or an integer")


def _validate_setting_candidate(candidate: Any, index: int) -> None:
    label = f"setting candidate[{index}]"
    if not isinstance(candidate, Mapping):
        raise InvalidModelOutput(f"story task {label} must be an object")
    _reject_unknown_fields(candidate, STORY_SETTING_CANDIDATE_FIELDS, label)
    if "kind" in candidate and "type" in candidate and candidate["kind"] != candidate["type"]:
        raise InvalidModelOutput(f"story task {label}.kind and type cannot disagree")
    kind = candidate.get("kind", candidate.get("type"))
    if not isinstance(kind, str) or kind not in STORY_SETTING_PAYLOAD_FIELDS:
        raise InvalidModelOutput(f"story task {label}.kind is unsupported")
    payload = candidate.get("payload")
    if not isinstance(payload, Mapping):
        raise InvalidModelOutput(f"story task {label}.payload must be an object")
    _reject_unknown_fields(payload, STORY_SETTING_PAYLOAD_FIELDS[kind], f"{label}.payload")
    _require_any_non_empty_text(
        payload, STORY_SETTING_PAYLOAD_REQUIRED_ANY[kind], f"{label}.payload"
    )
    for left, right in (
        ("kind", "entity_kind"),
        ("relation_type", "type"),
        ("source_entity_id", "source_name"),
        ("target_entity_id", "target_name"),
        ("subject_entity_id", "subject_name"),
        ("title", "name"),
    ):
        if left in payload and right in payload:
            raise InvalidModelOutput(
                f"story task {label}.payload cannot include both {left} and {right}"
            )
    text_fields = {
        "entity": ("kind", "entity_kind", "name", "summary", "status"),
        "relationship": (
            "source_entity_id", "source_name", "target_entity_id", "target_name",
            "relation_type", "type", "direction", "status", "valid_from", "valid_to",
            "visibility", "confidence", "notes",
        ),
        "fact": (
            "subject_entity_id", "subject_name", "predicate", "object_entity_id",
            "object_value", "status", "valid_from", "valid_to", "confidence", "notes",
        ),
        "thread": ("title", "name", "summary", "status"),
    }[kind]
    for field in text_fields:
        member = payload.get(field)
        if member is not None and not isinstance(member, str):
            raise InvalidModelOutput(f"story task {label}.payload.{field} must be text")
    for field in ("metadata",):
        if field in payload and not isinstance(payload[field], Mapping):
            raise InvalidModelOutput(f"story task {label}.payload.{field} must be an object")
    list_fields = {
        "entity": ("aliases",),
        "relationship": (),
        "fact": (),
        "thread": ("entity_ids", "chapter_ids"),
    }[kind]
    for field in list_fields:
        if field in payload and (
            not isinstance(payload[field], list)
            or any(not isinstance(item, str) or not item.strip() for item in payload[field])
        ):
            raise InvalidModelOutput(f"story task {label}.payload.{field} must be an array of non-empty strings")
    if "evidence" in payload:
        _validate_evidence_items(payload["evidence"], f"{label}.payload.evidence")
    risks = candidate.get("risks", [])
    if not isinstance(risks, list):
        raise InvalidModelOutput(f"story task {label}.risks must be an array")
    for risk_index, risk in enumerate(risks):
        risk_label = f"{label}.risks[{risk_index}]"
        if not isinstance(risk, Mapping):
            raise InvalidModelOutput(f"story task {risk_label} must be an object")
        _reject_unknown_fields(risk, STORY_SETTING_RISK_FIELDS, risk_label)
        if not isinstance(risk.get("code"), str) or not risk["code"].strip():
            raise InvalidModelOutput(f"story task {risk_label}.code must be non-empty text")
        for field in ("severity", "message"):
            if field in risk and not isinstance(risk[field], str):
                raise InvalidModelOutput(f"story task {risk_label}.{field} must be text")


def _validate_review_findings(findings: list[Any]) -> None:
    for index, finding in enumerate(findings):
        label = f"review finding[{index}]"
        if not isinstance(finding, Mapping):
            raise InvalidModelOutput(f"story task {label} must be an object")
        _reject_unknown_fields(finding, STORY_REVIEW_FINDING_FIELDS, label)
        for field in ("rule_id", "severity", "message"):
            if not isinstance(finding.get(field), str) or not finding[field].strip():
                raise InvalidModelOutput(f"story task {label}.{field} must be non-empty text")
        if finding["severity"] not in STORY_REVIEW_SEVERITIES:
            raise InvalidModelOutput(f"story task {label}.severity is unsupported")
        if "source" in finding and not isinstance(finding["source"], Mapping):
            raise InvalidModelOutput(f"story task {label}.source must be an object")


def _validate_review_goal_results(goal_results: list[Any]) -> None:
    for index, result in enumerate(goal_results):
        label = f"review goal result[{index}]"
        if not isinstance(result, Mapping):
            raise InvalidModelOutput(f"story task {label} must be an object")
        _reject_unknown_fields(result, STORY_REVIEW_GOAL_RESULT_FIELDS, label)
        for field in ("goal_id", "status", "reason"):
            if not isinstance(result.get(field), str) or not result[field].strip():
                raise InvalidModelOutput(f"story task {label}.{field} must be non-empty text")
        if result["status"] not in STORY_REVIEW_GOAL_STATUSES:
            raise InvalidModelOutput(f"story task {label}.status is unsupported")
        evidence = result.get("evidence")
        if not isinstance(evidence, list):
            raise InvalidModelOutput(f"story task {label}.evidence must be an array")
        for evidence_index, item in enumerate(evidence):
            evidence_label = f"{label}.evidence[{evidence_index}]"
            if not isinstance(item, Mapping):
                raise InvalidModelOutput(f"story task {evidence_label} must be an object")
            _reject_unknown_fields(item, STORY_REVIEW_GOAL_EVIDENCE_FIELDS, evidence_label)
            if not isinstance(item.get("quote"), str) or not item["quote"]:
                raise InvalidModelOutput(f"story task {evidence_label}.quote must be non-empty text")
            if (
                isinstance(item.get("start"), bool)
                or not isinstance(item.get("start"), int)
                or isinstance(item.get("end"), bool)
                or not isinstance(item.get("end"), int)
            ):
                raise InvalidModelOutput(f"story task {evidence_label} start and end must be integers")
            if not isinstance(item.get("revision_id"), str) or not item["revision_id"].strip():
                raise InvalidModelOutput(f"story task {evidence_label}.revision_id must be non-empty text")


def validate_story_output(contract: StoryTaskContract, output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        raise InvalidModelOutput("story task output must be an object")
    fields = STORY_TASK_OUTPUT_SHAPES.get(contract.task)
    if fields is None:
        raise InvalidModelOutput(f"unsupported story task: {contract.task}")
    missing = [field for field in fields if field not in output]
    if missing:
        raise InvalidModelOutput("story task output is missing: " + ", ".join(missing))
    unknown = sorted(set(output) - set(fields))
    if unknown:
        raise InvalidModelOutput("story task output has unsupported fields: " + ", ".join(unknown))
    for field, shape in fields.items():
        value = output[field]
        if shape == "non_empty_string" and (not isinstance(value, str) or not value.strip()):
            raise InvalidModelOutput(f"story task output field {field} must be a non-empty string")
        if shape == "array" and not isinstance(value, list):
            raise InvalidModelOutput(f"story task output field {field} must be an array")
        if shape == "non_empty_array" and (not isinstance(value, list) or not value):
            raise InvalidModelOutput(f"story task output field {field} must be a non-empty array")
    if contract.task == "setting":
        for index, candidate in enumerate(output["candidates"]):
            _validate_setting_candidate(candidate, index)
    elif contract.task == "review":
        _validate_review_findings(output["findings"])
        _validate_review_goal_results(output["goal_results"])
    return dict(output)


def input_fingerprint(value: Any) -> str:
    """Build a stable, provider-independent fingerprint for a task input."""
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
