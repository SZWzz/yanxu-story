"""Global model settings storage, snapshots, provider registry, and provider_for."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from typing import Any, Mapping

from .agent_context_policy import (
    DEFAULT_RESERVE_TOKENS,
    normalize_context_policy_options,
    resolve_context_policy,
)
from .model_catalog import (
    _load_models_dev_catalog,
    _metadata_has_limits,
    _metadata_with_source,
    _models_dev_metadata_for_model,
    _provider_documentation_metadata_for_model,
    _provider_documentation_source,
)
from .provider_contracts import (
    InvalidModelOutput,
    ModelRequest,
    ModelResult,
    ModelServiceError,
    OfflineProvider,
    Provider,
    ProviderError,
    ProviderTimeout,
    ProviderUnavailable,
    _positive_int,
    _result,
    _validate_output,
)
from .provider_protocols import (
    OPENAI_CHAT_COMPLETIONS,
    agent_endpoint_kind_for_model,
    api_base_url,
    default_endpoint_kind,
    endpoint_kind_for_model,
    normalize_endpoint_kind,
)
from .provider_credentials import (
    clear_provider_api_key,
    get_provider_api_key,
    get_provider_profile,
    get_provider_secret_version,
    is_provider_disabled,
    normalize_provider_name,
    provider_credential_fingerprint,
    provider_credentials_guard,
    set_provider_profile,
    set_provider_api_key,
)
from .provider_openai import (
    CLIENT_IDENTITY_HEADERS,
    FakeProvider,
    OpenAICompatibleProvider,
    _REASONING_EFFORT_LADDER,
    _command_code_headers,
    _opencode_go_headers,
    _supports_chat_completions,
    _validate_base_url,
    normalize_reasoning_effort,
    reasoning_effort_options,
    supports_binary_thinking_mode,
)


PROVIDER_DEFAULTS: dict[str, dict[str, str]] = {
    "offline": {"base_url": "", "model": ""},
    "fake": {"base_url": "", "model": ""},
    "openai-compatible": {"base_url": "", "model": ""},
    "local-openai": {"base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:14b"},
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-5-mini"},
    "deepseek": {"base_url": "https://api.deepseek.com", "model": "deepseek-v4-flash"},
    "glm": {"base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-5.2"},
    "opencode-go": {"base_url": "https://opencode.ai/zen/go/v1", "model": "deepseek-v4-flash"},
    "command-code": {"base_url": "https://api.commandcode.ai/provider/v1", "model": "deepseek/deepseek-v4-flash"},
    "minimax": {"base_url": "https://api.minimax.io/v1", "model": "MiniMax-M2.7"},
    "grok": {"base_url": "https://api.x.ai/v1", "model": "grok-4.6"},
    "qwen": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus"},
    "qwen-coding": {"base_url": "https://coding.dashscope.aliyuncs.com/v1", "model": "qwen3.7-plus"},
    "qwen-token": {
        "base_url": "https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1",
        "model": "qwen4-max",
    },
    "kimi": {"base_url": "https://api.moonshot.cn/v1", "model": "kimi-k2.6"},
    "kimi-coding": {"base_url": "https://api.kimi.com/coding/v1", "model": "k3.1-pro"},
    "doubao": {"base_url": "https://ark.cn-beijing.volces.com/api/v3", "model": "doubao-seed-2-1-pro-260915"},
    "doubao-coding": {
        "base_url": "https://ark.cn-beijing.volces.com/api/coding/v3",
        "model": "doubao-seed-2.1-pro",
    },
    "glm-coding": {
        "base_url": "https://open.bigmodel.cn/api/coding/paas/v4",
        "model": "glm-5.4",
    },
}


PROVIDER_MODEL_OPTIONS: dict[str, tuple[str, ...]] = {
    "local-openai": ("qwen2.5:14b",),
    "openai": ("gpt-5-mini", "gpt-5"),
    "deepseek": ("deepseek-v4-flash", "deepseek-v4-pro"),
    "glm": ("glm-5.2", "glm-4.7"),
    "opencode-go": ("deepseek-v4-flash", "kimi-k2.5", "glm-5", "minimax-m2.5"),
    "command-code": ("deepseek/deepseek-v4-flash",),
    "minimax": ("MiniMax-M2.7", "MiniMax-M2.5"),
    "grok": ("grok-4.6", "grok-4.1-fast"),
    "qwen": ("qwen-plus", "qwen4-max", "qwen3.8-max", "qwen3-coder-flash", "qwen-flash"),
    "qwen-coding": ("qwen3.7-plus", "qwen3.6-plus", "qwen3.5-plus", "glm-5", "MiniMax-M2.5", "kimi-k2.5"),
    "qwen-token": (
        "qwen4-max",
        "qwen3.8-max",
        "qwen3.7-plus",
        "qwen3.6-plus",
        "qwen3.6-flash",
        "deepseek-v4-pro",
        "glm-5",
        "MiniMax-M2.5",
        "kimi-k2.6",
        "kimi-k3.1-pro",
    ),
    "kimi": ("kimi-k2.6", "kimi-k3.1-pro", "kimi-k3", "kimi-k2.7-code"),
    "kimi-coding": ("k3.1-pro", "kimi-for-coding", "k3.1-pro-highspeed", "kimi-for-coding-highspeed", "k3", "k3-256k"),
    "doubao": (
        "doubao-seed-2-1-pro-260915",
        "doubao-seed-2-1-lite-260915",
        "doubao-seed-2-2-turbo-261215",
        "doubao-seed-2-0-pro-260215",
    ),
    "doubao-coding": (
        "doubao-seed-2.1-pro",
        "doubao-seed-2.1-lite",
        "doubao-seed-2.0-mini",
        "deepseek-v4-pro",
        "deepseek-v4.1-flash",
        "glm-5.3",
        "glm-5.4",
        "kimi-k3.1-pro",
        "kimi-k3",
    ),
    "glm-coding": ("glm-5.4", "glm-5.3", "glm-5.3-flash"),
}


PROVIDERS = set(PROVIDER_DEFAULTS)


PROVIDER_DISPLAY_NAMES: dict[str, str] = {
    "offline": "离线",
    "fake": "模拟测试",
    "openai-compatible": "OpenAI Compatible",
    "local-openai": "本地模型（OpenAI 兼容）",
    "openai": "OpenAI",
    "deepseek": "DeepSeek",
    "glm": "GLM",
    "opencode-go": "OpenCode Go",
    "command-code": "CommandCode",
    "minimax": "MiniMax",
    "grok": "Grok",
    "qwen": "通义千问",
    "qwen-coding": "通义千问 Coding Plan",
    "qwen-token": "通义千问 Token Plan",
    "kimi": "Kimi",
    "kimi-coding": "Kimi For Coding",
    "doubao": "豆包",
    "doubao-coding": "火山方舟 Coding Plan",
    "glm-coding": "GLM Coding Plan",
}

# Internal-only providers: kept for tests and the unconfigured/offline state,
# but never offered as a choice in the Settings provider dropdown.
HIDDEN_PROVIDER_OPTIONS = frozenset({"offline", "fake"})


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


MODELS_DEV_PROVIDER_IDS: dict[str, str] = {
    "openai": "openai",
    "deepseek": "deepseek",
    "glm": "zhipuai",
    "opencode-go": "opencode-go",
    "minimax": "minimax",
    "grok": "xai",
    "qwen": "alibaba-cn",
    "qwen-coding": "alibaba-coding-plan-cn",
    "qwen-token": "alibaba-token-plan-cn",
    "kimi": "moonshotai-cn",
    "kimi-coding": "kimi-code-plan-cn",
    "doubao": "volcengine",
    "doubao-coding": "volcengine-coding-plan",
    "glm-coding": "zhipuai-coding-plan",
}


# CommandCode's /models endpoint identifies upstream model families in model
# IDs (for example ``deepseek/deepseek-v4-flash``), but currently publishes no
# max-output field. Use models.dev only when that namespace maps to a known
# upstream provider; unmatched aliases remain unknown instead of guessing.
_COMMAND_CODE_MODELS_DEV_NAMESPACES: dict[str, str] = {
    "deepseek": "deepseek",
    "moonshotai": "moonshotai",
    "qwen": "alibaba",
    "z-ai": "zhipuai",
    "zai-org": "zhipuai",
    "google": "google",
    "xai": "xai",
    "stepfun": "stepfun",
    "sakana": "sakana",
    "nvidia": "nvidia",
    "thinkingmachines": "thinkingmachines",
    "poolside": "poolside",
    "meta": "meta",
    "mistral": "mistral",
    "minimax": "minimax",
}


def _models_dev_provider_for_model(provider: str, model: str) -> str | None:
    normalized_provider = normalize_provider_name(provider)
    if normalized_provider != "command-code":
        return MODELS_DEV_PROVIDER_IDS.get(normalized_provider)

    model_id = str(model or "").strip().casefold()
    if "/" in model_id:
        namespace = model_id.split("/", 1)[0]
        return _COMMAND_CODE_MODELS_DEV_NAMESPACES.get(namespace)
    if model_id.startswith("claude-"):
        return "anthropic"
    if model_id.startswith("gpt-"):
        return "openai"
    return None


def _models_dev_provider_ids(provider: str, model_details: list[Mapping[str, Any]], selected_model: str) -> set[str]:
    model_ids = [str(row.get("id") or "") for row in model_details]
    model_ids.append(selected_model)
    return {
        provider_id
        for model_id in model_ids
        if (provider_id := _models_dev_provider_for_model(provider, model_id))
    }


def _merge_missing_model_metadata(
    metadata: Mapping[str, Any],
    fallback_metadata: Mapping[str, Any],
    *,
    fallback_source: str,
) -> dict[str, Any]:
    merged = dict(metadata)
    added: list[str] = []
    for key in ("context_window", "max_output_tokens"):
        if _positive_int(merged.get(key)) is None and _positive_int(fallback_metadata.get(key)) is not None:
            merged[key] = fallback_metadata[key]
            added.append(key)
    if added:
        if "context_window" in added:
            merged["context_window_source"] = fallback_source
        existing_source = str(merged.get("metadata_source") or "")
        merged["metadata_source"] = (
            "mixed" if existing_source and existing_source != fallback_source else fallback_source
        )
    return merged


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
    documentation_source = _provider_documentation_source(next_provider)
    if next_provider not in PROVIDERS:
        raise ValueError(f"unsupported provider: {next_provider}")
    fallback = list(PROVIDER_MODEL_OPTIONS.get(next_provider, ()))
    if next_provider in {"offline", "fake"}:
        return {
            "status": "succeeded",
            "provider": next_provider,
            "models": fallback,
            "reasoning_effort_options_by_model": {
                model_id: reasoning_effort_options(next_provider, model_id)
                for model_id in fallback
            },
            "model_metadata": {},
            "source": "builtin",
            "metadata_source": "unknown",
        }
    definition = PROVIDER_DEFAULTS[next_provider]
    configured_provider = normalize_provider_name(values.get("provider") or "offline")
    provider_changed = provider is not None and next_provider != configured_provider
    saved_profile = get_provider_profile(next_provider) if provider_changed else {}
    saved_base_url = str(saved_profile.get("base_url") or "")
    resolved_base_url = str(
        saved_base_url
        or (definition["base_url"] if provider_changed else values.get("base_url"))
        or definition["base_url"]
    )
    resolved_model = str(
        model
        or saved_profile.get("model")
        or (definition["model"] if provider_changed else values.get("model"))
        or definition["model"]
    )
    explicit_key = str(api_key or "").strip()
    # A caller-chosen base_url must never receive a stored credential implicitly,
    # nor trigger an unauthenticated SSRF probe without an explicit api_key.
    # For a genuine saved profile address, an ephemeral key still takes precedence.
    if base_url is not None and str(base_url).strip():
        candidate_url = _validate_base_url(str(base_url))
        effective_saved_url = str(
            saved_base_url
            or ("" if provider_changed else values.get("base_url"))
            or definition["base_url"]
        )
        normalized_saved_url = _validate_base_url(effective_saved_url)
        if candidate_url == normalized_saved_url:
            resolved_base_url = candidate_url
            resolved_api_key = _resolved_api_key(store, next_provider, explicit=explicit_key)
        elif explicit_key:
            resolved_base_url = candidate_url
            resolved_api_key = explicit_key
        else:
            resolved_base_url = normalized_saved_url
            resolved_api_key = ""
    else:
        resolved_api_key = _resolved_api_key(store, next_provider, explicit=explicit_key)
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
    provider_listed_model_ids = {
        str(row.get("id") or "").strip()
        for row in model_details
        if str(row.get("id") or "").strip()
    }

    # CommandCode serves different model families on different API routes.
    # Resolve those routes from the provider's own catalog rather than showing
    # models that the Agent would later send to a guessed endpoint.
    if next_provider == "command-code":
        routed_details: list[dict[str, Any]] = []
        for row in model_details:
            endpoint_kind = endpoint_kind_for_model(
                str(row.get("id") or ""),
                row.get("supported_endpoints"),
            )
            if endpoint_kind:
                routed_details.append({**row, "endpoint_kind": endpoint_kind})
        model_details = routed_details

    models_dev_providers = _models_dev_provider_ids(next_provider, model_details, resolved_model)
    needs_models_dev = bool(models_dev_providers) and (
        endpoint_error is not None
        or not model_details
        or any(
            not _positive_int((row.get("metadata") or {}).get("context_window"))
            or not _positive_int((row.get("metadata") or {}).get("max_output_tokens"))
            for row in model_details
        )
        or not any(
            str(row.get("id") or "").strip() == resolved_model
            for row in model_details
        )
    )
    models_dev_catalogs = {
        provider_id: _load_models_dev_catalog(
            provider_id,
            timeout_seconds=float(timeout_seconds if timeout_seconds is not None else values.get("timeout_seconds") or 30),
        )
        for provider_id in sorted(models_dev_providers)
    } if needs_models_dev else {}

    def registry_metadata(model_id: str) -> dict[str, int]:
        registry_provider = _models_dev_provider_for_model(next_provider, model_id)
        if not registry_provider:
            return {}
        return _models_dev_metadata_for_model(models_dev_catalogs.get(registry_provider, {}), model_id)

    direct_registry = models_dev_catalogs.get(MODELS_DEV_PROVIDER_IDS.get(next_provider, ""), {})
    if endpoint_error is not None and not direct_registry:
        documented_metadata = _metadata_with_source(
            _provider_documentation_metadata_for_model(next_provider, resolved_model),
            documentation_source,
        )
        return {
            "status": "failed",
            "provider": next_provider,
            "models": fallback,
            "reasoning_effort_options_by_model": {
                model_id: reasoning_effort_options(next_provider, model_id)
                for model_id in fallback
            },
            "model_metadata": {resolved_model: documented_metadata} if documented_metadata else {},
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
            documented_metadata = _metadata_with_source(
                _provider_documentation_metadata_for_model(next_provider, row["id"]),
                documentation_source,
            )
            provider_metadata = _merge_missing_model_metadata(
                provider_metadata,
                documented_metadata,
                fallback_source=documentation_source,
            )
            row_registry_metadata = registry_metadata(row["id"])
            provider_metadata = _merge_missing_model_metadata(
                provider_metadata,
                _metadata_with_source(row_registry_metadata, "models.dev"),
                fallback_source="models.dev",
            )
            enriched_details.append({**row, "metadata": provider_metadata})
        model_details = enriched_details
    elif direct_registry:
        model_details = [
            {
                "id": model_id,
                "metadata": _merge_missing_model_metadata(
                    _metadata_with_source(
                        _provider_documentation_metadata_for_model(next_provider, model_id),
                        documentation_source,
                    ),
                    _metadata_with_source(metadata, "models.dev"),
                    fallback_source="models.dev",
                ),
            }
            for model_id, metadata in direct_registry.items()
        ]

    # If the endpoint omitted the selected model, expose the registry's known
    # entry so changing to that model does not leave the settings UI unknown.
    model_ids = {str(row.get("id") or "").strip() for row in model_details}
    if resolved_model and resolved_model not in model_ids and not (
        next_provider == "command-code" and resolved_model in provider_listed_model_ids
    ):
        selected_registry_metadata = registry_metadata(resolved_model)
        model_metadata = _merge_missing_model_metadata(
            _metadata_with_source(
                _provider_documentation_metadata_for_model(next_provider, resolved_model),
                    documentation_source,
            ),
            _metadata_with_source(selected_registry_metadata, "models.dev"),
            fallback_source="models.dev",
        )
        if model_metadata:
            model_details.append(
                {
                    "id": resolved_model,
                    "metadata": model_metadata,
                }
            )

    models = [row["id"] for row in model_details]
    selected_model_rows = {row["id"]: row for row in model_details}
    catalog_models = models or fallback
    reasoning_effort_options_by_model = {
        model_id: reasoning_effort_options(
            next_provider,
            model_id,
            selected_model_rows.get(model_id, {}).get("reasoning_efforts"),
        )
        for model_id in catalog_models
    }
    endpoint_kind_by_model: dict[str, str] = {}
    if next_provider == "command-code":
        for model_id in catalog_models:
            row = selected_model_rows.get(model_id) or {}
            endpoint_kind = normalize_endpoint_kind(
                row.get("endpoint_kind"),
                fallback=default_endpoint_kind(model_id),
            )
            endpoint_kind_by_model[model_id] = endpoint_kind
            if models:
                _MODEL_ENDPOINT_KINDS[
                    (_settings_key(store), next_provider, api_base_url(resolved_base_url), model_id)
                ] = endpoint_kind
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
        selected_row = selected_model_rows.get(saved_model)
        selected_metadata = dict(selected_row.get("metadata") or {}) if selected_row else {}
        selected_endpoint_kind = str(selected_row.get("endpoint_kind") or "") if selected_row else ""
        should_persist_metadata = bool(
            _positive_int(selected_metadata.get("context_window"))
            and str(values.get("context_window_source") or "").strip().lower() != "manual"
        )
        if should_persist_metadata:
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
                    **get_provider_profile(next_provider),
                    "base_url": values.get("base_url") or PROVIDER_DEFAULTS[next_provider]["base_url"],
                    "model": saved_model,
                    "timeout_seconds": values.get("timeout_seconds") or 30,
                    "context_window": _positive_int(selected_metadata.get("context_window")),
                    "max_output_tokens": _positive_int(selected_metadata.get("max_output_tokens")),
                    "context_window_source": selected_source,
                },
            )
        if selected_endpoint_kind:
            profile = get_provider_profile(next_provider)
            set_provider_profile(
                next_provider,
                {
                    **profile,
                    "base_url": values.get("base_url") or PROVIDER_DEFAULTS[next_provider]["base_url"],
                    "model": saved_model,
                    "timeout_seconds": values.get("timeout_seconds") or 30,
                    "endpoint_kind": selected_endpoint_kind,
                    "reasoning_effort": values.get("reasoning_effort") or "none",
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
        "models": catalog_models,
        "reasoning_effort_options_by_model": reasoning_effort_options_by_model,
        "model_metadata": model_metadata,
        "endpoint_kind_by_model": endpoint_kind_by_model,
        "source": "remote" if endpoint_succeeded and models else "models-dev" if models else "builtin",
        "metadata_source": metadata_source,
    }


_SETTINGS_LOCK = RLock()


_MODEL_METADATA: dict[tuple[tuple[str, str], str, str], dict[str, Any]] = {}
_MODEL_ENDPOINT_KINDS: dict[tuple[tuple[str, str], str, str, str], str] = {}


_GLOBAL_SCOPE_ID = "__global__"


def list_provider_options() -> list[dict[str, str]]:
    """Return safe provider ids, labels, and non-secret profile defaults."""

    with _SETTINGS_LOCK:
        provider_names = sorted(PROVIDERS)
        options = []
        for name in provider_names:
            if name in HIDDEN_PROVIDER_OPTIONS:
                continue
            profile = get_provider_profile(name)
            defaults = PROVIDER_DEFAULTS[name]
            options.append({
                "id": name,
                "label": PROVIDER_DISPLAY_NAMES.get(name, name),
                "base_url": str(profile.get("base_url") or defaults["base_url"]),
                "model": str(profile.get("model") or defaults["model"]),
            })
        return options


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
    Yanxu's encrypted provider registry without copying the secret into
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
                timeout_seconds REAL NOT NULL DEFAULT 120,
                context_window INTEGER,
                max_output_tokens INTEGER,
                context_window_source TEXT NOT NULL DEFAULT '',
                context_window_updated_at TEXT NOT NULL DEFAULT '',
                reasoning_effort TEXT NOT NULL DEFAULT 'none',
                subagent_fast_provider TEXT NOT NULL DEFAULT '',
                subagent_fast_model TEXT NOT NULL DEFAULT '',
                context_policy_options_json TEXT NOT NULL DEFAULT '{}',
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
            "subagent_fast_provider": "ALTER TABLE story_model_settings ADD COLUMN subagent_fast_provider TEXT NOT NULL DEFAULT ''",
            "subagent_fast_model": "ALTER TABLE story_model_settings ADD COLUMN subagent_fast_model TEXT NOT NULL DEFAULT ''",
            "context_policy_options_json": "ALTER TABLE story_model_settings ADD COLUMN context_policy_options_json TEXT NOT NULL DEFAULT '{}'",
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
        "timeout_seconds": 120.0,
        "context_window": None,
        "max_output_tokens": None,
        "context_window_source": "",
        "context_window_updated_at": "",
        "reasoning_effort": "none",
        "subagent_fast_provider": "",
        "subagent_fast_model": "",
        "context_policy_options_json": "{}",
        "endpoint_kind": "",
        }
        # A fresh vault inherits the author's account-level defaults (plan §5). Project
        # or vault rows above always win; this is only the "never configured" branch.
        try:
            from .account_settings import account_defaults_for
            from .bootstrap.runtime import current_runtime

            account_defaults = account_defaults_for(current_runtime())
        except Exception:  # noqa: BLE001 - CLI use / signed out / no account service
            account_defaults = {}
        for field in ("provider", "base_url", "model"):
            if account_defaults.get(field):
                values[field] = account_defaults[field]
        for field in ("timeout_seconds", "context_window", "max_output_tokens"):
            if account_defaults.get(field) is not None:
                values[field] = account_defaults[field]
        if account_defaults.get("reasoning_effort"):
            values["reasoning_effort"] = account_defaults["reasoning_effort"]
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
            "endpoint_kind",
        ):
            if field in profile:
                values[field] = profile[field]
    values["endpoint_kind"] = normalize_endpoint_kind(
        values.get("endpoint_kind"),
        fallback=default_endpoint_kind(str(values.get("model") or ""))
        if provider == "command-code"
        else OPENAI_CHAT_COMPLETIONS,
    )
    try:
        stored_policy_options = json.loads(str(values.get("context_policy_options_json") or "{}"))
    except json.JSONDecodeError as exc:
        raise ValueError("stored context policy options are invalid JSON") from exc
    values["context_policy_options"] = normalize_context_policy_options(stored_policy_options)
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
    effective_reserve_tokens = None
    safety_margin_tokens = None
    compaction_trigger_tokens = None
    context_policy_options = normalize_context_policy_options(
        values.get("context_policy_options")
    )
    if context_window:
        # Keep the public settings DTO aligned with the Agent Harness without
        # importing it during module initialization (the harness depends on
        # this module for provider construction).
        from .agent_harness import context_budget_details

        budget = context_budget_details(
            context_window,
            max_output_tokens=max_output_tokens,
            provider=provider,
            model=str(values.get("model") or ""),
            context_policy_options=context_policy_options,
        )
        effective_input_tokens = budget["effective_input_tokens"]
        effective_output_tokens = budget["effective_output_tokens"]
        effective_input_chars = budget["effective_input_chars"]
        effective_reserve_tokens = budget["effective_reserve_tokens"]
        safety_margin_tokens = budget["safety_margin_tokens"]
        compaction_trigger_tokens = budget["compaction_trigger_tokens"]
    requested_reasoning_effort = str(values.get("reasoning_effort") or "none").strip().lower()
    if (
        requested_reasoning_effort not in _REASONING_EFFORT_LADDER
        and not (
            requested_reasoning_effort == "enabled"
            and supports_binary_thinking_mode(provider, str(values.get("model") or ""))
        )
    ):
        requested_reasoning_effort = "none"
    effective_reasoning_effort, reasoning_effort_fallback = normalize_reasoning_effort(
        provider,
        str(values.get("model") or ""),
        requested_reasoning_effort,
    )
    endpoint_kind = normalize_endpoint_kind(
        values.get("endpoint_kind"),
        fallback=default_endpoint_kind(str(values.get("model") or ""))
        if provider == "command-code"
        else OPENAI_CHAT_COMPLETIONS,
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
            if (
                provider_requested_effort not in _REASONING_EFFORT_LADDER
                and not (
                    provider_requested_effort == "enabled"
                    and supports_binary_thinking_mode(provider_name, provider_model)
                )
            ):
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
        "endpoint_kind": endpoint_kind,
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
        "subagent_fast_provider": str(values.get("subagent_fast_provider") or "").strip(),
        "subagent_fast_model": str(values.get("subagent_fast_model") or "").strip(),
        "effective_input_tokens": effective_input_tokens,
        "effective_output_tokens": effective_output_tokens,
        "effective_input_chars": effective_input_chars,
        "effective_reserve_tokens": effective_reserve_tokens,
        "safety_margin_tokens": safety_margin_tokens,
        "compaction_trigger_tokens": compaction_trigger_tokens,
        "context_policy_options": context_policy_options,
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
    Yanxu project state.  PydanticAI needs the same ephemeral credential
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
        "context_policy_options",
        "endpoint_kind",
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
            "provider", "base_url", "model", "endpoint_kind", "timeout_seconds", "secret_source",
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
        raise ProviderUnavailable("测试模型不能用于写作，请在「模型服务」中选择可用的模型。")
    if provider in {"", "offline"}:
        raise ProviderUnavailable("还没有可用的模型。请在「设置」中连接模型服务。")
    if provider not in PROVIDER_DEFAULTS:
        raise ProviderUnavailable("模型服务设置无效，请重新选择模型服务。")
    defaults = PROVIDER_DEFAULTS[provider]
    if not model:
        model = str(defaults.get("model") or "").strip()
    base_url = str(values.get("base_url") or defaults.get("base_url") or "").strip()
    api_key = resolve_provider_api_key(store, provider)
    if not base_url or not model or (not api_key and provider != "local-openai"):
        raise ProviderUnavailable("模型服务设置不完整，请检查服务地址、模型名称和所需的 API 密钥。")
    return {
        "provider": provider,
        "model": model,
        "base_url": base_url,
        "api_key": api_key,
        "timeout_seconds": float(values.get("timeout_seconds") or 30.0),
        "reasoning_effort": str(values.get("reasoning_effort") or "none"),
        "endpoint_kind": agent_endpoint_kind_for_model(
            provider,
            model,
            normalize_endpoint_kind(
                values.get("endpoint_kind"),
                fallback=default_endpoint_kind(model) if provider == "command-code" else OPENAI_CHAT_COMPLETIONS,
            ),
        ),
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
    subagent_fast_provider: str | None = None,
    subagent_fast_model: str | None = None,
    context_policy_options: Mapping[str, Any] | None = None,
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
        next_timeout = float(timeout_seconds if timeout_seconds is not None else values.get("timeout_seconds", 120))
        if not 1 <= next_timeout <= 300:
            raise ValueError("timeout_seconds must be between 1 and 300")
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
        cached_endpoint_kind = _MODEL_ENDPOINT_KINDS.get(
            (_settings_key(store), next_provider, api_base_url(next_base_url), next_model)
        )
        if cached_endpoint_kind:
            next_endpoint_kind = cached_endpoint_kind
        elif same_model:
            next_endpoint_kind = normalize_endpoint_kind(
                values.get("endpoint_kind"),
                fallback=default_endpoint_kind(next_model)
                if next_provider == "command-code"
                else OPENAI_CHAT_COMPLETIONS,
            )
        elif provider_changed and str(saved_provider_profile.get("model") or "").strip() == next_model:
            next_endpoint_kind = normalize_endpoint_kind(
                saved_provider_profile.get("endpoint_kind"),
                fallback=default_endpoint_kind(next_model)
                if next_provider == "command-code"
                else OPENAI_CHAT_COMPLETIONS,
            )
        else:
            next_endpoint_kind = (
                default_endpoint_kind(next_model)
                if next_provider == "command-code"
                else OPENAI_CHAT_COMPLETIONS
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
        if (
            next_reasoning_effort not in _REASONING_EFFORT_LADDER
            and not (
                next_reasoning_effort == "enabled"
                and supports_binary_thinking_mode(next_provider, next_model)
            )
        ):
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
        next_context_policy_options = normalize_context_policy_options(
            context_policy_options
            if context_policy_options is not None
            else values.get("context_policy_options")
        )
        if subagent_fast_provider is None:
            next_subagent_fast_provider = str(values.get("subagent_fast_provider") or "").strip()
        else:
            raw_fast_provider = str(subagent_fast_provider or "").strip()
            if not raw_fast_provider:
                next_subagent_fast_provider = ""
            else:
                next_subagent_fast_provider = normalize_provider_name(raw_fast_provider)
                if next_subagent_fast_provider not in PROVIDERS:
                    raise ValueError(f"unsupported subagent_fast_provider: {next_subagent_fast_provider}")
        if subagent_fast_model is None:
            next_subagent_fast_model = str(values.get("subagent_fast_model") or "").strip()
        else:
            next_subagent_fast_model = str(subagent_fast_model or "").strip()
            if len(next_subagent_fast_model) > 200:
                raise ValueError("subagent_fast_model must be at most 200 characters")
        policy_window = _positive_int(cached_metadata.get("context_window"))
        policy_output = (
            min(DEFAULT_RESERVE_TOKENS, max(256, policy_window // 5))
            if policy_window is not None
            else DEFAULT_RESERVE_TOKENS
        )
        policy_output_limit = _positive_int(cached_metadata.get("max_output_tokens"))
        if policy_output_limit is not None:
            policy_output = min(policy_output, policy_output_limit)
        resolve_context_policy(
            policy_window,
            output_tokens=policy_output,
            provider=next_provider,
            model=next_model,
            global_overrides=next_context_policy_options["global"],
            model_overrides=next_context_policy_options["models"],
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
                "endpoint_kind": next_endpoint_kind,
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
                 context_window_updated_at, reasoning_effort,
                 subagent_fast_provider, subagent_fast_model,
                 context_policy_options_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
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
                    subagent_fast_provider = excluded.subagent_fast_provider,
                    subagent_fast_model = excluded.subagent_fast_model,
                    context_policy_options_json = excluded.context_policy_options_json,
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
                    next_subagent_fast_provider,
                    next_subagent_fast_model,
                    json.dumps(
                        next_context_policy_options,
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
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
            subagent_fast_provider=next_subagent_fast_provider,
            subagent_fast_model=next_subagent_fast_model,
            context_policy_options=next_context_policy_options,
            context_policy_options_json=json.dumps(
                next_context_policy_options,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ),
            endpoint_kind=next_endpoint_kind,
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
    settings_override: Mapping[str, Any] | None = None,
) -> Provider:
    # Validate and construct from one locked view. In particular, the narrative
    # worker must not validate a queued snapshot and then build an adapter from
    # settings that changed in between those two operations.
    with _SETTINGS_LOCK, provider_credentials_guard():
        if settings_snapshot is not None:
            assert_story_model_settings_snapshot_current(store, settings_snapshot)
        values = _settings_values(store)
        provider = normalize_provider_name(values.get("provider") or "offline")
        api_key_override: str | None = None
        if settings_override is not None:
            active_provider = provider
            provider = normalize_provider_name(settings_override.get("provider", provider))
            if provider not in PROVIDERS:
                raise ProviderUnavailable(f"unsupported model provider: {provider}")
            defaults = PROVIDER_DEFAULTS[provider]
            provider_changed = provider != active_provider
            profile = get_provider_profile(provider)
            candidate_base_url = str(settings_override.get("base_url") or "").strip()
            saved_url = _validate_base_url(str(profile.get("base_url") or defaults["base_url"]))
            if "base_url" in settings_override and _validate_base_url(candidate_base_url) != saved_url:
                # This is a temporary destination, not the saved provider endpoint.
                # Do not forward a stored credential to a different host.
                api_key_override = str(settings_override.get("api_key") or "").strip()
                values["_temporary_endpoint_no_saved_key"] = True
                base_url = candidate_base_url
            elif "base_url" in settings_override:
                base_url = settings_override["base_url"]
            elif provider_changed:
                base_url = profile.get("base_url") or defaults["base_url"]
            else:
                base_url = values.get("base_url") or defaults["base_url"]
            if "model" in settings_override:
                model = settings_override["model"]
            elif provider_changed:
                model = profile.get("model") or defaults["model"]
            else:
                model = values.get("model") or defaults["model"]
            timeout_seconds = settings_override.get(
                "timeout_seconds",
                profile.get("timeout_seconds") if provider_changed else values.get("timeout_seconds"),
            )
            if timeout_seconds is None:
                timeout_seconds = 120
            if not 1 <= float(timeout_seconds) <= 300:
                raise ValueError("timeout_seconds must be between 1 and 300")
            if "api_key" in settings_override:
                api_key_override = str(settings_override.get("api_key") or "").strip()
            if "reasoning_effort" in settings_override:
                reasoning_effort = settings_override["reasoning_effort"]
            elif provider_changed:
                reasoning_effort = profile.get("reasoning_effort") or "none"
            else:
                reasoning_effort = values.get("reasoning_effort") or "none"
            active_model = str(values.get("model") or "").strip()
            active_endpoint_kind = values.get("endpoint_kind")
            values.update({
                "provider": provider,
                "base_url": _validate_base_url(str(base_url or "")),
                "model": str(model or "").strip(),
                "timeout_seconds": float(timeout_seconds),
                "reasoning_effort": str(reasoning_effort or "none"),
            })
            normalized_base_url = str(values["base_url"])
            normalized_model = str(values["model"])
            cached_endpoint_kind = _MODEL_ENDPOINT_KINDS.get(
                (
                    _settings_key(store),
                    provider,
                    api_base_url(normalized_base_url),
                    normalized_model,
                )
            )
            if settings_override.get("endpoint_kind"):
                selected_override_endpoint_kind = normalize_endpoint_kind(
                    settings_override.get("endpoint_kind"),
                    fallback=default_endpoint_kind(normalized_model)
                    if provider == "command-code"
                    else OPENAI_CHAT_COMPLETIONS,
                )
            elif cached_endpoint_kind:
                selected_override_endpoint_kind = cached_endpoint_kind
            elif provider_changed and str(profile.get("model") or "").strip() == normalized_model:
                selected_override_endpoint_kind = normalize_endpoint_kind(
                    profile.get("endpoint_kind"),
                    fallback=default_endpoint_kind(normalized_model)
                    if provider == "command-code"
                    else OPENAI_CHAT_COMPLETIONS,
                )
            elif not provider_changed and normalized_model == active_model:
                selected_override_endpoint_kind = normalize_endpoint_kind(
                    active_endpoint_kind,
                    fallback=default_endpoint_kind(normalized_model)
                    if provider == "command-code"
                    else OPENAI_CHAT_COMPLETIONS,
                )
            else:
                selected_override_endpoint_kind = (
                    default_endpoint_kind(normalized_model)
                    if provider == "command-code"
                    else OPENAI_CHAT_COMPLETIONS
                )
            values["endpoint_kind"] = selected_override_endpoint_kind
            if provider_changed:
                values["context_window"] = profile.get("context_window")
                values["max_output_tokens"] = profile.get("max_output_tokens")
                values["context_window_source"] = profile.get("context_window_source")
            raw_key = settings_override.get("api_key")
            api_key_override = str(raw_key).strip() if raw_key is not None else None
        api_key = (
            str(api_key_override or "").strip()
            if values.pop("_temporary_endpoint_no_saved_key", False)
            else _resolved_api_key(store, provider, explicit=api_key_override)
        )
        if provider == "offline":
            return OfflineProvider()
        if provider == "fake":
            return FakeProvider(fake_response or '{"status":"preview"}')
        if provider not in PROVIDERS:
            raise ProviderUnavailable(f"unsupported model provider: {provider}")
        definition = PROVIDER_DEFAULTS[provider]
        selected_model = str(model_override or values.get("model") or definition["model"]).strip()
        selected_endpoint_kind = _MODEL_ENDPOINT_KINDS.get(
            (_settings_key(store), provider, api_base_url(str(values.get("base_url") or definition["base_url"])), selected_model)
        )
        if not selected_endpoint_kind:
            selected_endpoint_kind = (
                values.get("endpoint_kind")
                if selected_model == str(values.get("model") or "").strip()
                else default_endpoint_kind(selected_model)
                if provider == "command-code"
                else OPENAI_CHAT_COMPLETIONS
            )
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
            header_builder=(
                _opencode_go_headers
                if provider == "opencode-go"
                else _command_code_headers
                if provider == "command-code"
                else None
            ),
            context_window=manual_context_window or model_metadata.get("context_window") or _positive_int(values.get("context_window")),
            max_output_tokens=model_metadata.get("max_output_tokens") or _positive_int(values.get("max_output_tokens")),
            reasoning_effort=str(values.get("reasoning_effort") or "none"),
            endpoint_kind=normalize_endpoint_kind(
                selected_endpoint_kind,
                fallback=default_endpoint_kind(selected_model)
                if provider == "command-code"
                else OPENAI_CHAT_COMPLETIONS,
            ),
            dispatch_guard=(
                (lambda: story_model_settings_snapshot_guard(store, settings_snapshot))
                if settings_snapshot is not None
                else None
            ),
        )


def test_provider(
    store: Any,
    request: ModelRequest,
    *,
    fake_response: str | None = None,
    settings_override: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Probe a provider's model catalog without generating billable text.

    Catalog-capable adapters send the configured API key with a GET /models request and
    confirm that the selected model is listed and has a protocol Yanxu can dispatch.
    Catalog APIs do not universally enforce inference permissions, so this is not proof
    that a later generation request will be accepted. Local fake/offline adapters retain
    their existing behavior.
    """

    simulated = fake_response is not None
    try:
        provider_instance = provider_for(
            store,
            fake_response=fake_response,
            settings_override=settings_override,
        )
        if isinstance(provider_instance, OpenAICompatibleProvider):
            selected_model = str(request.model or provider_instance.model).strip()
            models = provider_instance.list_model_details(project_id=request.project_id)
            model_detail = next(
                (row for row in models if row.get("id") == selected_model),
                None,
            )
            if model_detail is None:
                return {
                    "status": "failed",
                    "code": "model_not_listed",
                    "message": f"模型 {selected_model} 不在服务商返回的模型清单中。",
                    "simulated": False,
                }
            supported_endpoints = model_detail.get("supported_endpoints")
            if provider_instance.name == "command-code":
                selected_endpoint_kind = endpoint_kind_for_model(selected_model, supported_endpoints)
            else:
                selected_endpoint_kind = (
                    OPENAI_CHAT_COMPLETIONS
                    if not supported_endpoints or _supports_chat_completions(supported_endpoints)
                    else None
                )
            if not selected_endpoint_kind:
                return {
                    "status": "failed",
                    "code": "model_endpoint_unsupported",
                    "message": "服务商清单未声明此模型支持 Yanxu 可用的请求接口。",
                    "simulated": False,
                }
            return {
                "status": "succeeded",
                "provider": provider_instance.name,
                "model": selected_model,
                "endpoint_kind": selected_endpoint_kind,
                "verification": "catalog",
                "simulated": False,
            }

        simulated = isinstance(provider_instance, FakeProvider)
        result = provider_instance.generate(request)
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
