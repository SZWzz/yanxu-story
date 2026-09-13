import io
import json
from urllib.error import HTTPError
from unittest.mock import patch

from backend.ai import (
    ModelRequest,
    get_model_settings,
    list_provider_models,
    normalize_reasoning_effort,
    provider_for,
    update_model_settings,
)
from backend.story_state import StoryStateStore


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
        "opencode-go": ("https://opencode.ai/zen/go/v1", "deepseek-v4.1-flash"),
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


def test_reasoning_normalization_records_requested_effective_and_fallback_reason():
    effective, fallback = normalize_reasoning_effort("opencode-go", "glm-5", "medium")

    assert effective == "high"
    assert fallback
    assert "medium" in fallback
    assert "high" in fallback
    assert normalize_reasoning_effort("openai", "gpt-5", "high") == ("high", None)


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
    sent = urlopen.call_args.args[0]
    assert sent.full_url == "https://opencode.ai/zen/go/v1/chat/completions"
    headers = {key.lower(): value for key, value in sent.header_items()}
    assert headers["user-agent"].startswith("StoryIDE/")
    assert headers["http-referer"] == "https://storyide.local"
    assert headers["x-title"] == "StoryIDE"
    assert len(headers["x-opencode-session"]) >= 16
    assert headers["authorization"] == "Bearer secret"


def test_opencode_go_maps_deepseek_reasoning_to_plain_json_wire_contract(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="opencode-go",
        model="deepseek-v4.1-flash",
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
        model="deepseek-v4.1-flash",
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
    assert "exactly one valid JSON object or array" in calls[1]["messages"][0]["content"]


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
    assert "deepseek-v4-flash" not in result["model_metadata"]
    sent = urlopen.call_args.args[0]
    assert sent.full_url == "https://api.deepseek.com/models"
    headers = {key.lower(): value for key, value in sent.header_items()}
    assert headers["authorization"] == "Bearer draft-secret"
    assert get_model_settings(store)["has_api_key"] is False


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
