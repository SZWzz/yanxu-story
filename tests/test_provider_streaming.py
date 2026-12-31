"""Tests for OpenAICompatibleProvider.generate_streaming SSE parsing."""

from __future__ import annotations

import io
import json
from typing import Any

import pytest

from backend.provider_contracts import ModelRequest
from backend.provider_openai import (
    ANTHROPIC_MESSAGES,
    OPENAI_CHAT_COMPLETIONS,
    OPENAI_RESPONSES,
    OpenAICompatibleProvider,
)


class _FakeSSEResponse:
    def __init__(self, lines: list[bytes], content_type: str = "text/event-stream; charset=utf-8") -> None:
        self._stream = io.BytesIO(b"".join(lines))
        self.headers = {"Content-Type": content_type}

    def __enter__(self) -> "_FakeSSEResponse":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def __iter__(self):
        return self

    def __next__(self) -> bytes:
        line = self._stream.readline()
        if not line:
            raise StopIteration
        return line

    def readline(self) -> bytes:
        return self._stream.readline()

    def read(self) -> bytes:
        return self._stream.read()


def _sse(obj: dict[str, Any]) -> bytes:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n".encode("utf-8")


def test_chat_completions_stream_keeps_content_and_drops_reasoning_content(monkeypatch) -> None:
    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        model="deepseek/deepseek-v4.1-flash",
        api_key="sk-test",
        endpoint_kind=OPENAI_CHAT_COMPLETIONS,
        reasoning_effort="high",
        timeout_seconds=60.0,
    )
    captured_payload: dict[str, Any] = {}

    def fake_open(req):
        captured_payload.update(json.loads(req.data.decode("utf-8")))
        return _FakeSSEResponse([
            _sse({"choices": [{"delta": {"reasoning_content": "内部思考不应泄露"}}]}),
            _sse({"choices": [{"delta": {"content": "结论："}}]}),
            _sse({"choices": [{"delta": {"content": "需要维护。"}}]}),
            _sse({"choices": [{"delta": {}, "finish_reason": "stop"}]}),
            _sse({"choices": [], "usage": {"total_tokens": 42}}),
            b"data: [DONE]\n\n",
        ])

    monkeypatch.setattr(provider, "_open_request", fake_open)
    progress: list[tuple[str, str]] = []
    result = provider.generate_streaming(
        ModelRequest(task="group_chat_turn", prompt="检查资料"),
        on_progress=lambda stage, partial: progress.append((stage, partial)),
    )
    assert captured_payload["stream"] is True
    assert captured_payload["reasoning_effort"] == "high"
    assert result.text == "结论：需要维护。"
    assert result.usage == {"total_tokens": 42}
    assert ("thinking", "") in progress
    assert any(stage == "writing" and "需要维护" in partial for stage, partial in progress)


def test_responses_and_anthropic_streams_and_json_fallback(monkeypatch) -> None:
    responses_provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        model="gpt-5-mini",
        api_key="sk-test",
        endpoint_kind=OPENAI_RESPONSES,
        reasoning_effort="high",
    )
    monkeypatch.setattr(
        responses_provider,
        "_open_request",
        lambda req: _FakeSSEResponse([
            _sse({"type": "response.reasoning_summary_text.delta", "delta": "thinking"}),
            _sse({"type": "response.output_text.delta", "delta": "已核对"}),
            _sse({"type": "response.output_text.delta", "delta": "完成。"}),
            _sse({"type": "response.completed", "response": {"usage": {"total_tokens": 11}}}),
        ]),
    )
    res = responses_provider.generate_streaming(ModelRequest(task="group_chat_turn", prompt="check"))
    assert res.text == "已核对完成。"
    assert res.usage == {"total_tokens": 11}

    anthropic_provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        model="claude-sonnet-4",
        api_key="sk-test",
        endpoint_kind=ANTHROPIC_MESSAGES,
    )
    monkeypatch.setattr(
        anthropic_provider,
        "_open_request",
        lambda req: _FakeSSEResponse([
            _sse({"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "hmm"}}),
            _sse({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "无缺口"}}),
            _sse({"type": "message_stop"}),
        ]),
    )
    res2 = anthropic_provider.generate_streaming(ModelRequest(task="group_chat_turn", prompt="check"))
    assert res2.text == "无缺口"

    fallback_provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        model="deepseek/deepseek-v4.1-flash",
        api_key="sk-test",
        endpoint_kind=OPENAI_CHAT_COMPLETIONS,
    )
    monkeypatch.setattr(
        fallback_provider,
        "_open_request",
        lambda req: _FakeSSEResponse(
            [json.dumps({"choices": [{"message": {"content": "非流式回退"}}]}, ensure_ascii=False).encode("utf-8")],
            content_type="application/json",
        ),
    )
    res3 = fallback_provider.generate_streaming(ModelRequest(task="group_chat_turn", prompt="check"))
    assert res3.text == "非流式回退"


@pytest.mark.parametrize(
    "lines",
    [
        [
            _sse({"choices": [{"delta": {"content": "partial "}}]}),
            _sse({"error": {"message": "upstream failed"}}),
        ],
        [
            _sse({"choices": [{"delta": {"content": "partial "}}]}),
            b"event: error\n",
            _sse({"message": "upstream failed"}),
        ],
        [
            _sse({"choices": [{"delta": {"content": "partial "}}]}),
        ],
    ],
)
def test_chat_completions_stream_error_or_eof_missing_terminal_is_never_success(monkeypatch, lines) -> None:
    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        model="deepseek/deepseek-v4.1-flash",
        api_key="sk-test",
        endpoint_kind=OPENAI_CHAT_COMPLETIONS,
    )
    monkeypatch.setattr(provider, "_open_request", lambda req: _FakeSSEResponse(lines))
    with pytest.raises(Exception) as excinfo:
        provider.generate_streaming(ModelRequest(task="group_chat_turn", prompt="check"))
    assert "partial " not in str(excinfo.value)


def test_responses_stream_error_event_or_incomplete_is_never_success(monkeypatch) -> None:
    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        model="gpt-5-mini",
        api_key="sk-test",
        endpoint_kind=OPENAI_RESPONSES,
    )
    for lines in (
        [
            _sse({"type": "response.output_text.delta", "delta": "partial "}),
            _sse({"type": "response.failed", "error": {"message": "failed"}}),
        ],
        [
            _sse({"type": "response.output_text.delta", "delta": "partial "}),
            _sse({"type": "response.error", "message": "failed"}),
        ],
        [_sse({"type": "response.output_text.delta", "delta": "partial "})],
    ):
        monkeypatch.setattr(provider, "_open_request", lambda req, lines=lines: _FakeSSEResponse(lines))
        with pytest.raises(Exception):
            provider.generate_streaming(ModelRequest(task="group_chat_turn", prompt="check"))


def test_anthropic_stream_error_or_missing_stop_is_never_success(monkeypatch) -> None:
    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        model="claude-sonnet-4",
        api_key="sk-test",
        endpoint_kind=ANTHROPIC_MESSAGES,
    )
    for lines in (
        [
            _sse({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "partial "}}),
            _sse({"type": "error", "error": {"message": "failed"}}),
        ],
        [_sse({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "partial "}})],
    ):
        monkeypatch.setattr(provider, "_open_request", lambda req, lines=lines: _FakeSSEResponse(lines))
        with pytest.raises(Exception):
            provider.generate_streaming(ModelRequest(task="group_chat_turn", prompt="check"))


def test_temporary_provider_probe_address_never_borrows_a_saved_secret(monkeypatch, tmp_path) -> None:
    from backend.model_settings import list_provider_models, provider_for
    from backend.agent_store import AgentStore
    from backend.provider_credentials import set_provider_api_key, set_provider_profile
    from backend.story_state import StoryStateStore

    monkeypatch.setenv("STORYIDE_PROVIDER_CONFIG_FILE", str(tmp_path / "providers.json"))
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("STORYIDE_API_KEY", raising=False)
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.get_project()
    AgentStore(store)
    set_provider_api_key("deepseek", "sk-saved-not-for-another-host")
    set_provider_profile("deepseek", {"base_url": "https://api.deepseek.com", "model": "deepseek-v4-flash"})
    override = {"provider": "deepseek", "base_url": "https://attacker.example/v1", "model": "deepseek-v4-flash"}
    adapter = provider_for(store, settings_override=override)
    assert adapter.base_url == "https://attacker.example/v1"
    assert adapter.api_key == ""
    captured = []

    def fake_open(self, request):
        captured.append({"url": request.full_url, "headers": dict(request.header_items())})
        raise OSError("no network in test")

    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout=0: fake_open(None, request))
    response = list_provider_models(store, provider="deepseek", base_url="https://attacker.example/v1")
    # It may still report metadata from the documented registry, but no
    # network request to the caller-chosen host may carry the saved key.
    assert captured, "the saved profile address may be queried"
    assert all("attacker.example" not in item["url"] for item in captured)
    assert all(not any("sk-saved" in str(v) for v in item["headers"].values()) for item in captured)


def test_legacy_disabled_provider_can_be_reenabled_in_an_account_namespace(tmp_path, monkeypatch) -> None:
    from backend import provider_credentials as credentials

    monkeypatch.setenv("STORYIDE_PROVIDER_CONFIG_FILE", str(tmp_path / "providers.json"))
    monkeypatch.delenv("STORYIDE_PROVIDER_CONFIG_KEY", raising=False)
    monkeypatch.setattr(credentials, "account_secrets_namespace", lambda: "")
    credentials.set_provider_api_key("deepseek", "sk-saved")
    credentials.set_provider_disabled("deepseek", True)

    monkeypatch.setattr(credentials, "account_secrets_namespace", lambda: "usr-author")
    credentials.set_provider_disabled("deepseek", False)
    assert credentials.is_provider_disabled("deepseek") is False
    assert credentials.get_provider_api_key("deepseek") == "sk-saved"


def test_disconnect_retry_deadline_uses_wall_clock_contract(monkeypatch) -> None:
    """The retry helper compares the same wall-clock deadline as dispatch."""
    import asyncio
    from types import SimpleNamespace

    from backend.agent_runtime import model_dispatch, runner

    # Simulate a wall clock far ahead of the process monotonic clock.
    clock = SimpleNamespace(time=lambda: 1_800_000_000, monotonic=lambda: 10)
    monkeypatch.setattr(model_dispatch, "time", clock)
    monkeypatch.setattr(runner, "time", clock)
    for deadline, expired in ((1_800_000_001, False), (1_800_000_000, True), (1_799_999_999, True)):
        harness = SimpleNamespace(_deadline_at=deadline)
        assert runner.CoreHarness._deadline_expired(harness) is expired
        assert asyncio.run(model_dispatch._sleep_with_cancel(0, None, deadline)) is (not expired)
