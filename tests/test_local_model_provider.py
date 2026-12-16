"""Local OpenAI-compatible generative model preset (no API key required)."""

from __future__ import annotations

import json
from unittest.mock import patch

from backend.ai import (
    PROVIDER_DEFAULTS,
    PROVIDER_DISPLAY_NAMES,
    PROVIDER_MODEL_OPTIONS,
    ModelRequest,
    list_provider_options,
    provider_for,
    resolve_agent_endpoint,
    update_model_settings,
)
from backend.story_state import StoryStateStore


class _Response:
    def __init__(self, payload: dict):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


def test_local_openai_is_a_listed_preset_with_local_defaults():
    assert PROVIDER_DEFAULTS["local-openai"] == {
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:14b",
    }
    assert PROVIDER_DISPLAY_NAMES["local-openai"] == "本地模型（OpenAI 兼容）"
    assert PROVIDER_MODEL_OPTIONS["local-openai"] == ("qwen2.5:14b",)

    options = {row["id"]: row for row in list_provider_options()}
    assert options["local-openai"] == {
        "id": "local-openai",
        "label": "本地模型（OpenAI 兼容）",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:14b",
    }


def test_local_openai_saves_and_resolves_without_an_api_key(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")

    saved = update_model_settings(store, provider="local-openai")

    assert saved["provider"] == "local-openai"
    assert saved["base_url"] == "http://127.0.0.1:11434/v1"
    assert saved["model"] == "qwen2.5:14b"
    assert saved["has_api_key"] is False

    endpoint = resolve_agent_endpoint(store)
    assert endpoint["provider"] == "local-openai"
    assert endpoint["base_url"] == "http://127.0.0.1:11434/v1"
    assert endpoint["model"] == "qwen2.5:14b"
    assert endpoint["api_key"] == ""


def test_local_openai_generation_uses_chat_completions_without_authorization(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(store, provider="local-openai")
    request = ModelRequest(task="direction", prompt="给出一个方向", project_id="alpha")

    with patch(
        "backend.provider_openai.urllib_request.urlopen",
        return_value=_Response({"choices": [{"message": {"content": "保留悬念"}}], "usage": {"total_tokens": 3}}),
    ) as urlopen:
        result = provider_for(store).generate(request)

    assert result.status == "succeeded"
    sent = urlopen.call_args.args[0]
    assert sent.full_url == "http://127.0.0.1:11434/v1/chat/completions"
    headers = {key.lower(): value for key, value in sent.header_items()}
    assert "authorization" not in headers
