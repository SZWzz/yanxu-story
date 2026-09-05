import pytest

from storyos_v1.ai.provider import FakeProvider, InvalidModelOutput, ModelRequest, OpenAICompatibleProvider, ProviderUnavailable, UnconfiguredProvider


def test_provider_keeps_text_and_validates_json():
    request = ModelRequest(prompt="写一句话", output_mode="text")
    result = FakeProvider("你好。\n").generate(request)
    assert result.output == "你好。\n"
    data = FakeProvider('{"choices":["a"]}').generate(ModelRequest(prompt="提取", output_mode="json"))
    assert data.output["choices"] == ["a"]


def test_invalid_json_and_unconfigured_are_errors():
    with pytest.raises(InvalidModelOutput):
        FakeProvider("不是 JSON").generate(ModelRequest(prompt="提取", output_mode="json"))
    with pytest.raises(ProviderUnavailable):
        UnconfiguredProvider().generate(ModelRequest(prompt="提取"))


def test_openai_compatible_provider_parses_chat_response(monkeypatch):
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return b'{"choices":[{"message":{"content":"{\\"answer\\":\\"ok\\"}"}}],"usage":{"total_tokens":4}}'

    captured = {}
    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.headers)
        captured["body"] = request.data
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr("storyos_v1.ai.provider.urllib_request.urlopen", fake_urlopen)
    result = OpenAICompatibleProvider(base_url="http://127.0.0.1:11434/v1", model="local", api_key="secret").generate(ModelRequest(prompt="回答", output_mode="json"))

    assert result.output == {"answer": "ok"}
    assert result.usage["total_tokens"] == 4
    assert captured["url"].endswith("/v1/chat/completions")
    assert captured["headers"]["Authorization"] == "Bearer secret"
    assert b"response_format" in captured["body"]
