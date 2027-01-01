import io
import json
from urllib.error import HTTPError
from unittest.mock import patch

from backend.ai import (
    _MODEL_METADATA,
    _MODELS_DEV_MEMORY_CACHE,
    _load_models_dev_catalog,
    ModelRequest,
    PROVIDER_DEFAULTS,
    PROVIDER_MODEL_OPTIONS,
    MODELS_DEV_PROVIDER_IDS,
    PROVIDERS,
    get_model_settings,
    list_provider_models,
    list_provider_options,
    normalize_reasoning_effort,
    provider_for,
    test_provider as run_provider_test,
    update_model_settings,
)
from backend.story_state import StoryStateStore
from backend.model_settings import resolve_agent_endpoint
from backend.provider_protocols import endpoint_kind_for_model


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def test_named_ai_providers_have_openai_compatible_defaults(tmp_path):
    expected = {
        "openai": ("https://api.openai.com/v1", "gpt-5-mini"),
        "deepseek": ("https://api.deepseek.com", "deepseek-v4-flash"),
        "glm": ("https://open.bigmodel.cn/api/paas/v4", "glm-5.2"),
        "opencode-go": ("https://opencode.ai/zen/go/v1", "deepseek-v4-flash"),
        "minimax": ("https://api.minimax.io/v1", "MiniMax-M2.7"),
        "grok": ("https://api.x.ai/v1", "grok-4.6"),
    }
    store = StoryStateStore(tmp_path, project_id="alpha")

    for provider, (base_url, model) in expected.items():
        settings = update_model_settings(store, provider=provider, api_key="secret")
        assert settings["provider"] == provider
        assert settings["base_url"] == base_url
        assert settings["model"] == model
        assert provider_for(store).name == provider


def test_command_code_is_a_first_class_provider_and_accepts_legacy_alias(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")

    assert "command-code" in PROVIDERS
    assert PROVIDER_DEFAULTS["command-code"] == {
        "base_url": "https://api.commandcode.ai/provider/v1",
        "model": "deepseek/deepseek-v4-flash",
    }
    assert "deepseek/deepseek-v4-flash" in PROVIDER_MODEL_OPTIONS["command-code"]

    settings = update_model_settings(store, provider="commandcode", api_key="secret")

    assert settings["provider"] == "command-code"
    assert settings["base_url"] == "https://api.commandcode.ai/provider/v1"
    assert settings["model"] == "deepseek/deepseek-v4-flash"
    assert provider_for(store).name == "command-code"


def test_domestic_providers_and_subscription_plans_have_safe_defaults(tmp_path):
    expected = {
        "qwen": ("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus", "通义千问"),
        "qwen-coding": ("https://coding.dashscope.aliyuncs.com/v1", "qwen3.7-plus", "通义千问 Coding Plan"),
        "qwen-token": (
            "https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1",
            "qwen4-max",
            "通义千问 Token Plan",
        ),
        "kimi": ("https://api.moonshot.cn/v1", "kimi-k2.6", "Kimi"),
        "kimi-coding": ("https://api.kimi.com/coding/v1", "k3.1-pro", "Kimi For Coding"),
        "doubao": ("https://ark.cn-beijing.volces.com/api/v3", "doubao-seed-2-1-pro-260915", "豆包"),
        "doubao-coding": (
            "https://ark.cn-beijing.volces.com/api/coding/v3",
            "doubao-seed-2.1-pro",
            "火山方舟 Coding Plan",
        ),
        "glm-coding": ("https://open.bigmodel.cn/api/coding/paas/v4", "glm-5.4", "GLM Coding Plan"),
    }
    store = StoryStateStore(tmp_path, project_id="alpha")
    options = {row["id"]: row for row in list_provider_options()}

    for provider, (base_url, model, label) in expected.items():
        assert provider in PROVIDERS
        assert PROVIDER_DEFAULTS[provider] == {"base_url": base_url, "model": model}
        assert model in PROVIDER_MODEL_OPTIONS[provider]
        assert options[provider]["label"] == label
        settings = update_model_settings(store, provider=provider, api_key="secret")
        assert settings["provider"] == provider
        assert settings["base_url"] == base_url
        assert settings["model"] == model
        assert provider_for(store).name == provider

    assert MODELS_DEV_PROVIDER_IDS["qwen"] == "alibaba-cn"
    assert MODELS_DEV_PROVIDER_IDS["qwen-coding"] == "alibaba-coding-plan-cn"
    assert MODELS_DEV_PROVIDER_IDS["qwen-token"] == "alibaba-token-plan-cn"
    assert MODELS_DEV_PROVIDER_IDS["kimi"] == "moonshotai-cn"
    assert MODELS_DEV_PROVIDER_IDS["kimi-coding"] == "kimi-code-plan-cn"
    assert MODELS_DEV_PROVIDER_IDS["doubao"] == "volcengine"
    assert MODELS_DEV_PROVIDER_IDS["doubao-coding"] == "volcengine-coding-plan"
    assert MODELS_DEV_PROVIDER_IDS["glm-coding"] == "zhipuai-coding-plan"


def test_domestic_providers_use_their_own_openai_compatible_models_endpoint(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    cases = {
        "qwen": ("https://dashscope.aliyuncs.com/compatible-mode/v1/models", "qwen-plus"),
        "qwen-coding": ("https://coding.dashscope.aliyuncs.com/v1/models", "qwen3.7-plus"),
        "kimi-coding": ("https://api.kimi.com/coding/v1/models", "k3.1-pro"),
        "doubao-coding": ("https://ark.cn-beijing.volces.com/api/coding/v3/models", "doubao-seed-2.1-pro"),
        "glm-coding": ("https://open.bigmodel.cn/api/coding/paas/v4/models", "glm-5.4"),
    }

    for provider, (expected_url, model) in cases.items():
        with patch(
            "backend.ai.urllib_request.urlopen",
            return_value=_Response(
                {"data": [{"id": model, "context_length": 131072, "max_output_tokens": 8192}]}
            ),
        ) as urlopen:
            result = list_provider_models(
                store,
                provider=provider,
                model=model,
                api_key="draft-secret",
            )

        assert result["status"] == "succeeded"
        assert result["models"] == [model]
        assert urlopen.call_args_list[0].args[0].full_url == expected_url


def test_provider_options_include_safe_profile_defaults_without_credentials(monkeypatch):
    def profile(provider):
        if provider == "deepseek":
            return {
                "base_url": "https://saved.deepseek.example/v1",
                "model": "deepseek-v4-pro",
                "api_key": "must-never-be-returned",
            }
        return {}

    monkeypatch.setattr("backend.model_settings.get_provider_profile", profile)
    options = {row["id"]: row for row in list_provider_options()}

    assert options["deepseek"] == {
        "id": "deepseek",
        "label": "DeepSeek",
        "base_url": "https://saved.deepseek.example/v1",
        "model": "deepseek-v4-pro",
    }
    assert "api_key" not in options["deepseek"]
    assert "offline" not in options
    assert "fake" not in options


def test_command_code_uses_openai_compatible_chat_and_models_endpoints(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="command-code",
        model="deepseek/deepseek-v4-flash",
        api_key="command-code-secret",
    )
    request = ModelRequest(
        task="direction",
        prompt="给出一个故事方向",
        project_id="alpha",
        output_mode="text",
    )

    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response(
            {"choices": [{"message": {"content": "保留悬念"}}], "usage": {"total_tokens": 3}}
        ),
    ) as urlopen:
        result = provider_for(store).generate(request)

    assert result.status == "succeeded"
    sent = urlopen.call_args.args[0]
    assert sent.full_url == "https://api.commandcode.ai/provider/v1/chat/completions"
    headers = {key.lower(): value for key, value in sent.header_items()}
    assert headers["authorization"] == "Bearer command-code-secret"
    assert "x-opencode-session" not in headers
    payload = json.loads(sent.data.decode("utf-8"))
    assert payload["model"] == "deepseek/deepseek-v4-flash"


def test_command_code_responses_model_uses_responses_endpoint_for_single_shot_generation(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="command-code",
        model="openai/gpt-5.5",
        api_key="command-code-secret",
    )
    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response(
            {
                "data": [
                    {
                        "id": "openai/gpt-5.5",
                        "supported_endpoints": ["/provider/v1/chat/completions", "/provider/v1/responses"],
                    }
                ]
            }
        ),
    ):
        list_provider_models(store, provider="command-code")
    request = ModelRequest(
        task="direction",
        prompt="给出一个故事方向",
        project_id="alpha",
        output_mode="text",
    )

    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response({"output_text": "保留悬念", "usage": {"input_tokens": 4, "output_tokens": 2}}),
    ) as urlopen:
        result = provider_for(store).generate(request)

    sent = urlopen.call_args.args[0]
    payload = json.loads(sent.data.decode("utf-8"))
    assert result.status == "succeeded"
    assert sent.full_url == "https://api.commandcode.ai/provider/v1/responses"
    assert payload == {"model": "openai/gpt-5.5", "input": "给出一个故事方向"}
    assert result.text == "保留悬念"


def test_command_code_anthropic_model_uses_messages_endpoint_for_single_shot_generation(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="command-code",
        model="claude-sonnet-5",
        api_key="command-code-secret",
    )
    request = ModelRequest(
        task="direction",
        prompt="给出一个故事方向",
        project_id="alpha",
        output_mode="text",
    )

    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response({"content": [{"type": "text", "text": "保留悬念"}]}),
    ) as urlopen:
        result = provider_for(store).generate(request)

    sent = urlopen.call_args.args[0]
    payload = json.loads(sent.data.decode("utf-8"))
    assert result.status == "succeeded"
    assert sent.full_url == "https://api.commandcode.ai/provider/v1/messages"
    assert payload == {
        "model": "claude-sonnet-5",
        "messages": [{"role": "user", "content": "给出一个故事方向"}],
        "max_tokens": 8192,
    }
    assert result.text == "保留悬念"


def _check_command_code_catalog_requests(urlopen):
    # An uncached provider can fetch supplementary public limits after the
    # authenticated catalog. That second request must never carry its key.
    first, *supplementary = [call.args[0] for call in urlopen.call_args_list]
    assert first.full_url == "https://api.commandcode.ai/provider/v1/models"
    for request in supplementary:
        assert request.full_url == "https://models.dev/api.json"
        assert not {"authorization", "x-api-key"}.intersection(name.lower() for name, _ in request.header_items())


def test_command_code_model_catalog_keeps_namespaced_model_and_context_metadata(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response(
            {
                "data": [
                    {
                        "id": "deepseek/deepseek-v4-flash",
                        "context_length": 1000000,
                        "supported_endpoints": ["/provider/v1/chat/completions"],
                    },
                    {
                        "id": "claude-sonnet-4-6",
                        "context_length": 200000,
                        "supported_endpoints": ["/provider/v1/messages"],
                    },
                    {
                        "id": "openai/gpt-5.5",
                        "context_length": 400000,
                        "max_output_tokens": 64000,
                        "supported_endpoints": ["/provider/v1/responses"],
                    },
                ]
            }
        ),
    ) as urlopen:
        result = list_provider_models(
            store,
            provider="command_code",
            model="deepseek/deepseek-v4-flash",
            api_key="draft-secret",
        )

    assert result["status"] == "succeeded"
    assert result["provider"] == "command-code"
    assert result["source"] == "remote"
    assert result["models"] == [
        "deepseek/deepseek-v4-flash",
        "claude-sonnet-4-6",
        "openai/gpt-5.5",
    ]
    assert result["endpoint_kind_by_model"] == {
        "deepseek/deepseek-v4-flash": "openai-chat-completions",
        "claude-sonnet-4-6": "anthropic-messages",
        "openai/gpt-5.5": "openai-responses",
    }
    assert result["model_metadata"]["deepseek/deepseek-v4-flash"]["context_window"] == 1000000
    assert result["model_metadata"]["openai/gpt-5.5"] == {
        "context_window": 400000,
        "max_output_tokens": 64000,
        "context_window_source": "provider",
        "metadata_source": "provider",
    }
    _check_command_code_catalog_requests(urlopen)
    assert get_model_settings(store)["has_api_key"] is False


def test_zhipu_glm_47_flash_uses_official_documented_limits_before_models_dev(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    with (
        patch(
            "backend.ai.urllib_request.urlopen",
            return_value=_Response({"data": [{"id": "glm-4.7-flash"}]}),
        ),
        patch(
            "backend.model_settings._load_models_dev_catalog",
            return_value={
                "glm-4.7-flash": {
                    "context_window": 100000,
                    "max_output_tokens": 64000,
                }
            },
        ),
    ):
        result = list_provider_models(
            store,
            provider="glm",
            model="glm-4.7-flash",
            api_key="draft-secret",
        )

    assert result["model_metadata"]["glm-4.7-flash"] == {
        "context_window": 200000,
        "max_output_tokens": 131072,
        "context_window_source": "zhipu-docs",
        "metadata_source": "zhipu-docs",
    }


def test_command_code_route_selection_uses_advertised_responses_and_safe_missing_field_fallback():
    assert endpoint_kind_for_model(
        "openai/gpt-5.5",
        ["/provider/v1/chat/completions", "/provider/v1/responses"],
    ) == "openai-responses"
    assert endpoint_kind_for_model("openai/gpt-5.5", []) == "openai-chat-completions"
    assert endpoint_kind_for_model("claude-sonnet-5", []) == "anthropic-messages"


def test_command_code_catalog_persists_selected_endpoint_kind_for_agent_dispatch(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="command-code",
        model="vendor/agent-special",
        api_key="command-code-secret",
    )

    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response(
            {
                "data": [
                    {
                        "id": "vendor/agent-special",
                        "supported_endpoints": ["/provider/v1/messages"],
                    }
                ]
            }
        ),
    ):
        catalog = list_provider_models(store, provider="command-code")

    assert catalog["endpoint_kind_by_model"]["vendor/agent-special"] == "anthropic-messages"
    endpoint = resolve_agent_endpoint(store)
    assert endpoint["endpoint_kind"] == "anthropic-messages"


def test_provider_override_uses_command_code_model_family_after_provider_switch(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(store, provider="openai", model="gpt-5-mini", api_key="openai-secret")

    provider = provider_for(
        store,
        settings_override={
            "provider": "command-code",
            "base_url": "https://api.commandcode.ai/provider/v1",
            "model": "claude-sonnet-5",
            "api_key": "command-code-secret",
        },
    )

    assert provider.endpoint_kind == "anthropic-messages"


def test_command_code_catalog_uses_models_endpoint_when_base_url_includes_chat_endpoint(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="command-code",
        base_url="https://api.commandcode.ai/provider/v1/chat/completions",
        model="deepseek/deepseek-v4-flash",
        api_key="command-code-secret",
    )

    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response(
            {
                "data": [
                    {
                        "id": "deepseek/deepseek-v4-flash",
                        "supported_endpoints": ["/provider/v1/chat/completions"],
                    }
                ]
            }
        ),
    ) as urlopen:
        result = list_provider_models(store, provider="command-code")

    assert result["models"] == ["deepseek/deepseek-v4-flash"]
    _check_command_code_catalog_requests(urlopen)


def test_command_code_model_catalog_returns_reasoning_options_per_routed_model(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response(
            {
                "data": [
                    {
                        "id": "deepseek/deepseek-v4-flash",
                        "supported_endpoints": ["/provider/v1/chat/completions"],
                        "reasoning_efforts": ["low", "high", "not-a-real-effort"],
                    },
                    {
                        "id": "openai/gpt-5.5",
                        "supported_endpoints": ["/provider/v1/chat/completions"],
                    },
                    {
                        "id": "claude-sonnet-5",
                        "supported_endpoints": ["/provider/v1/messages"],
                    },
                ]
            }
        ),
    ):
        result = list_provider_models(
            store,
            provider="command-code",
            model="deepseek/deepseek-v4-flash",
            api_key="draft-command-code-key",
        )

    assert result["models"] == ["deepseek/deepseek-v4-flash", "openai/gpt-5.5", "claude-sonnet-5"]
    assert result["reasoning_effort_options_by_model"] == {
        "deepseek/deepseek-v4-flash": [
            {"value": "none"}, {"value": "low"}, {"value": "high"},
        ],
        "openai/gpt-5.5": [
            {"value": "none"}, {"value": "low"}, {"value": "medium"},
            {"value": "high"}, {"value": "xhigh"}, {"value": "max"},
        ],
        "claude-sonnet-5": [
            {"value": "none"}, {"value": "low"}, {"value": "medium"},
            {"value": "high"}, {"value": "xhigh"}, {"value": "max"},
        ],
    }


def test_connection_test_uses_unsaved_provider_fields_without_persisting_them(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    request = ModelRequest(
        task="direction",
        prompt="连接测试",
        project_id="alpha",
        output_mode="text",
    )

    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response(
            {
                "data": [
                    {
                        "id": "deepseek/deepseek-v4-flash",
                        "supported_endpoints": ["/provider/v1/chat/completions"],
                    }
                ]
            }
        ),
    ) as urlopen:
        result = run_provider_test(
            store,
            request,
            settings_override={
                "provider": "command-code",
                "base_url": "https://api.commandcode.ai/provider/v1",
                "model": "deepseek/deepseek-v4-flash",
                "api_key": "cmd-draft-key",
                "reasoning_effort": "none",
            },
        )

    assert result == {
        "status": "succeeded",
        "provider": "command-code",
        "model": "deepseek/deepseek-v4-flash",
        "endpoint_kind": "openai-chat-completions",
        "verification": "catalog",
        "simulated": False,
    }
    sent = urlopen.call_args.args[0]
    assert sent.full_url == "https://api.commandcode.ai/provider/v1/models"
    assert sent.get_method() == "GET"
    assert sent.get_header("Authorization") == "Bearer cmd-draft-key"
    assert sent.data is None
    assert get_model_settings(store)["provider"] == "offline"
    assert get_model_settings(store)["has_api_key"] is False


def test_reasoning_normalization_records_requested_effective_and_fallback_reason():
    effective, fallback = normalize_reasoning_effort("opencode-go", "glm-5", "medium")

    assert effective == "high"
    assert fallback
    assert "medium" in fallback
    assert "high" in fallback
    assert normalize_reasoning_effort("openai", "gpt-5", "high") == ("high", None)


def test_glm_47_flash_exposes_a_binary_thinking_mode_and_accepts_legacy_efforts():
    from backend.ai import reasoning_effort_options

    assert reasoning_effort_options("glm", "glm-4.7-flash") == [
        {"value": "none", "label": "关闭思考"},
        {"value": "enabled", "label": "开启思考"},
    ]
    assert reasoning_effort_options("glm", "glm-5.2") == [
        {"value": "none"}, {"value": "low"}, {"value": "medium"}, {"value": "high"},
    ]
    assert normalize_reasoning_effort("glm", "glm-4.7-flash", "enabled") == ("enabled", None)
    assert normalize_reasoning_effort("openai", "gpt-5", "enabled")[0] == "none"

    effective, fallback = normalize_reasoning_effort("glm", "glm-4.7-flash", "high")
    assert effective == "enabled"
    assert fallback and "high" in fallback


def test_glm_47_flash_thinking_mode_is_saved_and_sent_as_a_switch(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    legacy = update_model_settings(
        store,
        provider="glm",
        model="glm-4.7-flash",
        api_key="glm-secret",
        reasoning_effort="high",
    )
    assert legacy["reasoning_effort"] == "high"
    assert legacy["effective_reasoning_effort"] == "enabled"

    saved = update_model_settings(
        store,
        provider="glm",
        model="glm-4.7-flash",
        api_key="glm-secret",
        reasoning_effort="enabled",
    )
    assert saved["reasoning_effort"] == "enabled"
    assert saved["effective_reasoning_effort"] == "enabled"

    request = ModelRequest(
        task="direction",
        prompt="测试思考开关",
        project_id="alpha",
        output_mode="text",
    )
    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response({"choices": [{"message": {"content": "已开启"}}]}),
    ) as urlopen:
        provider_for(store).generate(request)

    payload = json.loads(urlopen.call_args.args[0].data.decode("utf-8"))
    assert payload["thinking"] == {"type": "enabled"}
    assert "reasoning_effort" not in payload


def test_opencode_go_reasoning_capabilities_follow_the_selected_model():
    from backend.ai import reasoning_effort_options

    assert [item["value"] for item in reasoning_effort_options("opencode-go", "deepseek-v4-flash")] == [
        "none", "low", "medium", "high", "max"
    ]
    assert [item["value"] for item in reasoning_effort_options("opencode-go", "kimi-k2.5")] == [
        "none", "low", "medium", "high"
    ]
    assert [item["value"] for item in reasoning_effort_options("opencode-go", "glm-5")] == [
        "none", "high", "max"
    ]


def test_command_code_reasoning_efforts_use_provider_supported_vocabulary():
    from backend.ai import reasoning_effort_options

    assert [item["value"] for item in reasoning_effort_options("command-code", "deepseek/deepseek-v4-flash")] == [
        "none", "low", "medium", "high", "xhigh", "max",
    ]
    assert normalize_reasoning_effort("command-code", "deepseek/deepseek-v4-flash", "high") == (
        "high", None,
    )
    effective, fallback = normalize_reasoning_effort("command-code", "deepseek/deepseek-v4-flash", "ultra")
    assert effective == "none"
    assert fallback and "ultra" in fallback


def test_opencode_go_sends_required_client_and_session_headers(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(store, provider="opencode-go", api_key="secret")
    request = ModelRequest(
        task="direction",
        prompt="给出一个故事方向",
        project_id="alpha",
        chapter_id="chapter-1",
        input_fingerprint="fp-1",
    )

    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response(
            {"choices": [{"message": {"content": "保留悬念"}}], "usage": {"total_tokens": 3}}
        ),
    ) as urlopen:
        result = provider_for(store).generate(request)

    assert result.status == "succeeded"
    sent = urlopen.call_args_list[0].args[0]
    assert sent.full_url == "https://opencode.ai/zen/go/v1/chat/completions"
    headers = {key.lower(): value for key, value in sent.header_items()}
    assert headers["user-agent"].startswith("Yanxu/")
    assert headers["http-referer"] == "https://storyide.local"
    assert headers["x-title"] == "Yanxu Story"
    assert len(headers["x-opencode-session"]) >= 16
    assert headers["authorization"] == "Bearer secret"


def test_opencode_go_migrates_existing_auth_into_provider_registry(tmp_path, monkeypatch):
    auth_file = tmp_path / "opencode-auth.json"
    auth_file.write_text(
        json.dumps({"opencode": {"type": "api", "key": "opencode-secret"}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("OPENCODE_AUTH_FILE", str(auth_file))
    monkeypatch.delenv("STORYIDE_API_KEY", raising=False)

    store = StoryStateStore(tmp_path / "story", project_id="alpha")
    update_model_settings(store, provider="opencode-go")

    settings = get_model_settings(store)
    assert settings["has_api_key"] is True
    assert settings["secret_storage"] == "provider-file"
    assert "opencode-secret" not in json.dumps(settings)

    provider = provider_for(store)
    assert provider.api_key == "opencode-secret"
    assert "opencode-secret" not in store.db_path.read_bytes().decode("utf-8", errors="ignore")

    update_model_settings(store, provider="opencode-go", clear_api_key=True)
    cleared = get_model_settings(store)
    assert cleared["has_api_key"] is False
    assert cleared["secret_storage"] == "none"


def test_opencode_go_maps_deepseek_reasoning_to_plain_json_wire_contract(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="opencode-go",
        model="deepseek-v4-flash",
        api_key="secret",
    )

    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response(
            {"choices": [{"message": {"content": '{"ok":true}'}}]}
        ),
    ) as urlopen:
        result = provider_for(store).generate(
            ModelRequest(
                task="cards",
                prompt='{"task":"cards"}',
                project_id="alpha",
                output_mode="json",
                metadata={"reasoning_effort": "xhigh"},
            )
        )

    assert result.output == {"ok": True}
    payload = json.loads(urlopen.call_args.args[0].data.decode("utf-8"))
    assert payload["reasoning_effort"] == "max"
    assert "thinking" not in payload
    assert "response_format" not in payload


def test_opencode_go_disables_deepseek_thinking_without_reasoning_effort(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="opencode-go",
        model="deepseek-v4-flash",
        api_key="secret",
    )

    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response(
            {"choices": [{"message": {"content": '{"ok":true}'}}]}
        ),
    ) as urlopen:
        provider_for(store).generate(
            ModelRequest(
                task="cards",
                prompt='{"task":"cards"}',
                project_id="alpha",
                output_mode="json",
                metadata={"reasoning_effort": "none"},
            )
        )

    payload = json.loads(urlopen.call_args.args[0].data.decode("utf-8"))
    assert payload["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in payload


def test_opencode_go_uses_model_specific_reasoning_levels(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(store, provider="opencode-go", api_key="secret")
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(json.loads(request.data.decode("utf-8")))
        return _Response({"choices": [{"message": {"content": '{"ok":true}'}}]})

    with patch("backend.ai.urllib_request.urlopen", side_effect=fake_urlopen):
        for model, effort in (
            ("kimi-k2.5", "xhigh"),
            ("glm-5.2", "low"),
            ("minimax-m2.5", "max"),
        ):
            update_model_settings(store, provider="opencode-go", model=model, api_key="secret")
            provider_for(store).generate(
                ModelRequest(
                    task="direction",
                    prompt='{"task":"direction"}',
                    project_id="alpha",
                    output_mode="json",
                    metadata={"reasoning_effort": effort},
                )
            )

    assert calls[0]["reasoning_effort"] == "high"
    assert calls[1]["reasoning_effort"] == "high"
    assert "reasoning_effort" not in calls[2]


def test_opencode_go_retries_structured_request_without_unsupported_reasoning(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(store, provider="opencode-go", api_key="secret")
    calls = []

    def fake_urlopen(request, timeout):
        payload = json.loads(request.data.decode("utf-8"))
        calls.append(payload)
        if "reasoning_effort" in payload:
            raise HTTPError(
                request.full_url,
                400,
                "bad request",
                {},
                io.BytesIO(b'{"error":{"message":"reasoning_effort is not supported"}}'),
            )
        return _Response({"choices": [{"message": {"content": '{"ok":true}'}}]})

    with patch("backend.ai.urllib_request.urlopen", side_effect=fake_urlopen):
        result = provider_for(store).generate(
            ModelRequest(
                task="cards",
                prompt='{"task":"cards"}',
                project_id="alpha",
                output_mode="json",
                metadata={"reasoning_effort": "max"},
            )
        )

    assert result.output == {"ok": True}
    assert len(calls) == 2
    assert calls[0]["reasoning_effort"] == "max"
    assert "reasoning_effort" not in calls[1]
    assert "response_format" not in calls[0]
    assert "response_format" not in calls[1]


def test_json_output_accepts_a_single_fenced_json_block(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(store, provider="opencode-go", api_key="secret")

    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response(
            {"choices": [{"message": {"content": '```json\n{"ok":true}\n```'}}]}
        ),
    ):
        result = provider_for(store).generate(
            ModelRequest(
                task="cards",
                prompt='{"task":"cards"}',
                project_id="alpha",
                output_mode="json",
            )
        )

    assert result.output == {"ok": True}


def test_opencode_go_retries_invalid_json_with_strict_plain_json_prompt(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(store, provider="opencode-go", api_key="secret")
    calls = []
    responses = [
        _Response({"choices": [{"message": {"content": "我先分析一下这个任务。"}}]}),
        _Response({"choices": [{"message": {"content": '{"ok":true}'}}]}),
    ]

    def fake_urlopen(request, timeout):
        calls.append(json.loads(request.data.decode("utf-8")))
        return responses.pop(0)

    with patch("backend.ai.urllib_request.urlopen", side_effect=fake_urlopen):
        result = provider_for(store).generate(
            ModelRequest(
                task="cards",
                prompt='{"task":"cards"}',
                project_id="alpha",
                output_mode="json",
                metadata={"reasoning_effort": "max"},
            )
        )

    assert result.output == {"ok": True}
    assert len(calls) == 2
    assert "response_format" not in calls[1]
    assert "reasoning_effort" not in calls[1]
    assert calls[1]["messages"][0]["content"] == '{"task":"cards"}'
    assert "exactly one valid JSON object or array" in calls[1]["messages"][-1]["content"]


def test_opencode_go_retries_json_without_response_format_when_reasoning_is_none(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(store, provider="opencode-go", api_key="secret")
    calls = []

    def fake_urlopen(request, timeout):
        payload = json.loads(request.data.decode("utf-8"))
        calls.append(payload)
        if "response_format" in payload:
            raise HTTPError(
                request.full_url,
                400,
                "bad request",
                {},
                io.BytesIO(b'{"error":{"message":"response_format is not supported"}}'),
            )
        return _Response({"choices": [{"message": {"content": '{"ok":true}'}}]})

    with patch("backend.ai.urllib_request.urlopen", side_effect=fake_urlopen):
        result = provider_for(store).generate(
            ModelRequest(
                task="direction",
                prompt='{"task":"direction"}',
                project_id="alpha",
                output_mode="json",
            )
        )

    assert result.output == {"ok": True}
    assert len(calls) == 1
    assert "response_format" not in calls[0]


def test_list_provider_models_uses_draft_api_key_without_persisting_it(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response(
            {
                "data": [
                    {"id": "deepseek-v4-pro", "context_length": 131072},
                    {"id": "deepseek-v4-flash"},
                ]
            }
        ),
    ) as urlopen:
        result = list_provider_models(
            store,
            provider="deepseek",
            api_key="draft-secret",
        )

    assert result["status"] == "succeeded"
    assert result["source"] == "remote"
    assert result["models"] == ["deepseek-v4-pro", "deepseek-v4-flash"]
    assert result["model_metadata"]["deepseek-v4-pro"]["context_window"] == 131072
    # A provider catalog may omit limits; the Hermes-style models.dev
    # registry is allowed to fill them from its non-sensitive cache.
    flash_metadata = result["model_metadata"].get("deepseek-v4-flash")
    if flash_metadata:
        assert flash_metadata["context_window"] > 0
        # 2026-12-02：provider 自带的文档来源（`backend/model_catalog.py` 的
        # `"deepseek": "deepseek-docs"`）是一条合法来源，不是可疑值。
        assert flash_metadata["context_window_source"] in {
            "models.dev",
            "mixed",
            "deepseek-docs",
        }
    sent = urlopen.call_args_list[0].args[0]
    assert sent.full_url == "https://api.deepseek.com/models"
    headers = {key.lower(): value for key, value in sent.header_items()}
    assert headers["authorization"] == "Bearer draft-secret"
    assert get_model_settings(store)["has_api_key"] is False


def test_opencode_go_enriches_id_only_catalog_from_models_dev(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "story", project_id="alpha")
    cache_path = tmp_path / "models-dev-cache.json"
    monkeypatch.setenv("STORYIDE_MODELS_DEV_CACHE_FILE", str(cache_path))
    responses = [
        _Response({"data": [{"id": "deepseek-v4.1-flash"}]}),
        _Response(
            {
                "opencode-go": {
                    "models": {
                        "deepseek-v4.1-flash": {
                            "limit": {"context": 1000000, "output": 384000}
                        }
                    }
                }
            }
        ),
    ]

    with patch("backend.ai.urllib_request.urlopen", side_effect=responses) as urlopen:
        result = list_provider_models(
            store,
            provider="opencode-go",
            model="deepseek-v4.1-flash",
            api_key="draft-secret",
        )

    metadata = result["model_metadata"]["deepseek-v4.1-flash"]
    assert result["source"] == "remote"
    assert result["metadata_source"] == "models.dev"
    assert metadata["context_window"] == 1000000
    assert metadata["max_output_tokens"] == 384000
    assert metadata["context_window_source"] == "models.dev"
    assert urlopen.call_args_list[1].args[0].full_url == "https://models.dev/api.json"
    assert cache_path.exists()
    assert "draft-secret" not in cache_path.read_text(encoding="utf-8")


def test_opencode_go_uses_models_dev_when_provider_catalog_is_unavailable(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "story", project_id="alpha")
    monkeypatch.setenv("STORYIDE_MODELS_DEV_CACHE_FILE", str(tmp_path / "models-dev-cache.json"))
    responses = [
        HTTPError("https://opencode.ai/zen/go/v1/models", 503, "unavailable", {}, io.BytesIO()),
        _Response(
            {
                "opencode-go": {
                    "models": {
                        "deepseek-v4.1-flash": {
                            "limit": {"context": 1000000, "output": 384000}
                        }
                    }
                }
            }
        ),
    ]

    def fake_urlopen(request, timeout):
        response = responses.pop(0)
        if isinstance(response, HTTPError):
            raise response
        return response

    with patch("backend.ai.urllib_request.urlopen", side_effect=fake_urlopen):
        result = list_provider_models(
            store,
            provider="opencode-go",
            model="deepseek-v4.1-flash",
            api_key="draft-secret",
        )

    assert result["status"] == "succeeded"
    assert result["source"] == "models-dev"
    assert result["models"] == ["deepseek-v4.1-flash"]
    assert result["model_metadata"]["deepseek-v4.1-flash"]["context_window"] == 1000000


def test_models_dev_context_reaches_provider_after_runtime_memory_cache_is_cleared(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "story", project_id="alpha")
    monkeypatch.setenv("STORYIDE_MODELS_DEV_CACHE_FILE", str(tmp_path / "models-dev-cache.json"))
    update_model_settings(
        store,
        provider="opencode-go",
        model="deepseek-v4.1-flash",
        api_key="secret",
    )
    responses = [
        _Response({"data": [{"id": "deepseek-v4.1-flash"}]}),
        _Response(
            {
                "opencode-go": {
                    "models": {
                        "deepseek-v4.1-flash": {
                            "limit": {"context": 1000000, "output": 384000}
                        }
                    }
                }
            }
        ),
    ]
    with patch("backend.ai.urllib_request.urlopen", side_effect=responses):
        list_provider_models(
            store,
            provider="opencode-go",
            model="deepseek-v4.1-flash",
            api_key="secret",
        )

    with patch.dict(_MODEL_METADATA, {}, clear=True):
        provider = provider_for(store)

    assert provider.context_window == 1000000
    assert provider.max_output_tokens == 384000


def test_models_dev_disk_cache_survives_runtime_catalog_cache_reset(tmp_path, monkeypatch):
    cache_path = tmp_path / "models-dev-cache.json"
    monkeypatch.setenv("STORYIDE_MODELS_DEV_CACHE_FILE", str(cache_path))
    payload = {
        "opencode-go": {
            "models": {
                "deepseek-v4.1-flash": {
                    "limit": {"context": 1000000, "output": 384000}
                }
            }
        }
    }
    with patch("backend.ai.urllib_request.urlopen", return_value=_Response(payload)):
        first = _load_models_dev_catalog("opencode-go", timeout_seconds=5)

    _MODELS_DEV_MEMORY_CACHE.clear()
    with patch("backend.ai.urllib_request.urlopen", side_effect=AssertionError("unexpected network")):
        second = _load_models_dev_catalog("opencode-go", timeout_seconds=5)

    assert first == second
    assert second["deepseek-v4.1-flash"]["context_window"] == 1000000


def test_manual_context_override_wins_over_later_catalog_refresh(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "story", project_id="alpha")
    monkeypatch.setenv("STORYIDE_MODELS_DEV_CACHE_FILE", str(tmp_path / "models-dev-cache.json"))
    update_model_settings(
        store,
        provider="opencode-go",
        model="deepseek-v4.1-flash",
        api_key="secret",
        context_window_override=65536,
    )

    responses = [
        _Response({"data": [{"id": "deepseek-v4.1-flash"}]}),
        _Response(
            {
                "opencode-go": {
                    "models": {
                        "deepseek-v4.1-flash": {
                            "limit": {"context": 1000000, "output": 384000}
                        }
                    }
                }
            }
        ),
    ]
    with patch("backend.ai.urllib_request.urlopen", side_effect=responses):
        list_provider_models(
            store,
            provider="opencode-go",
            model="deepseek-v4.1-flash",
            api_key="secret",
        )

    settings = get_model_settings(store)
    assert settings["context_window"] == 65536
    assert settings["context_window_source"] == "manual"
    assert provider_for(store).context_window == 65536


def test_fetched_context_window_caps_chat_completion_budget(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response({"data": [{"id": "deepseek-v4-pro", "context_length": 4096}]}),
    ):
        list_provider_models(store, provider="deepseek", api_key="secret")

    update_model_settings(
        store,
        provider="deepseek",
        model="deepseek-v4-pro",
        api_key="secret",
    )
    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response({"choices": [{"message": {"content": "ok"}}]}),
    ) as urlopen:
        provider_for(store).generate(
            ModelRequest(
                task="direction",
                prompt="x" * 400,
                project_id="alpha",
                max_tokens=999999,
            )
        )

    payload = json.loads(urlopen.call_args.args[0].data.decode("utf-8"))
    assert 0 < payload["max_tokens"] < 999999
    assert payload["max_tokens"] <= 4096
