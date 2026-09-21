"""Reviewed Agent v2 contracts captured before the remediation changes."""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pydantic_ai.models.test import TestModel

from backend import main
import backend.agent_harness as agent_harness
from backend.agent_harness import HarnessModelRequest, _default_model_factory, _public_value
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import ReadFileArgs, StageStoryChangeArgs, _bounded
from backend.ai import update_model_settings
from backend.story_state import StoryStateStore


def _run(coro):
    return asyncio.run(coro)


def test_agent_http_rejects_provider_model_and_reasoning_authority_fields(monkeypatch, tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        model_factory=lambda _request: TestModel(custom_output_text="ok"),
    )
    monkeypatch.setattr(main, "get_story_agent_service", lambda: service)
    # `with TestClient(...)` runs the app lifespan, and the lifespan resolves the
    # vault from `main.config`. Without these two lines the real `data/` vault is
    # opened (and `ensure_directories` pointed at it) by an ordinary test run.
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setattr(main, "_project_contexts", {})

    with TestClient(main.app) as client:
        created = client.post(
            "/api/agent/sessions?project_id=alpha",
            json={"title": "测试"},
        )
        assert created.status_code == 200
        session_id = created.json()["id"]
        for field in ("provider", "model", "reasoning_effort", "base_url"):
            response = client.post(
                f"/api/agent/sessions/{session_id}/messages?project_id=alpha",
                json={"request_id": field, "content": "你好", field: "fake"},
            )
            assert response.status_code == 400, (field, response.text)


def test_default_agent_factory_never_accepts_fake_provider_from_http(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    request = HarnessModelRequest(
        store=store,
        provider="fake",
        model="",
        reasoning_effort="none",
        session_id="session",
    )
    with pytest.raises(Exception, match="test|fake|配置"):
        _default_model_factory(request)


def test_agent_provider_snapshot_uses_one_provider_base_url_model_and_secret(monkeypatch, tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    captured = {}

    class CapturedProvider:
        def __init__(self, **kwargs):
            captured["provider"] = kwargs

    class CapturedClient:
        def __init__(self, *, timeout):
            captured["timeout"] = timeout

    monkeypatch.setattr(agent_harness, "get_model_settings", lambda _store: {
        "provider": "deepseek",
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-v4-flash",
        "timeout_seconds": 19,
    })
    monkeypatch.setattr(agent_harness, "resolve_provider_api_key", lambda _store, provider: (
        "secret-for-" + provider
    ))
    monkeypatch.setattr(agent_harness.httpx2, "AsyncClient", CapturedClient)
    monkeypatch.setattr(agent_harness, "OpenAIProvider", CapturedProvider)
    monkeypatch.setattr(agent_harness, "OpenAIChatModel", lambda model, **kwargs: {
        "model": model,
        **kwargs,
    })

    model = _default_model_factory(
        HarnessModelRequest(
            store=store,
            provider="openai",
            model="client-selected-model",
            base_url="https://client.example.invalid/v1",
            timeout_seconds=2,
        )
    )

    assert model["model"] == "deepseek-v4-flash"
    assert captured["provider"]["base_url"] == "https://api.deepseek.com"
    assert captured["provider"]["api_key"] == "secret-for-deepseek"
    assert captured["timeout"] == 19


def test_agent_provider_timeout_reaches_the_pydantic_ai_http_client(monkeypatch, tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    captured = {}

    class CapturedClient:
        def __init__(self, *, timeout):
            captured["timeout"] = timeout

    class CapturedProvider:
        def __init__(self, **kwargs):
            captured["client"] = kwargs["http_client"]

    monkeypatch.setattr(agent_harness, "get_model_settings", lambda _store: {
        "provider": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-5-mini",
        "timeout_seconds": 7.5,
    })
    monkeypatch.setattr(agent_harness, "resolve_provider_api_key", lambda _store, _provider: "secret")
    monkeypatch.setattr(agent_harness.httpx2, "AsyncClient", CapturedClient)
    monkeypatch.setattr(agent_harness, "OpenAIProvider", CapturedProvider)
    monkeypatch.setattr(agent_harness, "OpenAIChatModel", lambda _model, **_kwargs: object())

    _default_model_factory(HarnessModelRequest(store=store))

    assert captured["timeout"] == 7.5
    assert isinstance(captured["client"], CapturedClient)


def test_agent_model_factory_uses_the_saved_provider_credential_file(monkeypatch, tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        store,
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-5-mini",
        api_key="provider-file-secret",
    )
    captured = {}

    class CapturedProvider:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(agent_harness.httpx2, "AsyncClient", lambda *, timeout: object())
    monkeypatch.setattr(agent_harness, "OpenAIProvider", CapturedProvider)
    monkeypatch.setattr(agent_harness, "OpenAIChatModel", lambda _model, **kwargs: kwargs)

    _default_model_factory(HarnessModelRequest(store=store))

    assert captured["api_key"] == "provider-file-secret"


def test_opencode_go_agent_model_includes_stable_session_header(monkeypatch, tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    captured = {}

    class CapturedProvider:
        def __init__(self, **kwargs):
            captured["provider"] = kwargs

    monkeypatch.setattr(agent_harness, "get_model_settings", lambda _store: {
        "provider": "opencode-go",
        "base_url": "https://opencode.ai/zen/go/v1",
        "model": "deepseek-v4-flash",
        "timeout_seconds": 30,
    })
    monkeypatch.setattr(agent_harness, "resolve_provider_api_key", lambda _store, _provider: "secret")
    monkeypatch.setattr(agent_harness.httpx2, "AsyncClient", lambda *, timeout: object())
    monkeypatch.setattr(agent_harness, "OpenAIProvider", CapturedProvider)
    monkeypatch.setattr(
        agent_harness,
        "OpenAIChatModel",
        lambda _model, **kwargs: kwargs,
    )

    model = _default_model_factory(
        HarnessModelRequest(store=store, session_id="agent-session-123")
    )

    headers = model["settings"]["extra_headers"]
    assert headers["HTTP-Referer"] == "https://storyide.local"
    assert headers["X-Title"] == "StoryIDE"
    assert headers["User-Agent"].startswith("StoryIDE/")
    assert headers["x-opencode-session"] == "agent-session-123"


def test_opencode_go_agent_model_uses_saved_reasoning_effort(monkeypatch, tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    captured = {}

    monkeypatch.setattr(agent_harness, "get_model_settings", lambda _store: {
        "provider": "opencode-go",
        "base_url": "https://opencode.ai/zen/go/v1",
        "model": "deepseek-v4-flash",
        "reasoning_effort": "high",
        "timeout_seconds": 30,
    })
    monkeypatch.setattr(agent_harness, "resolve_provider_api_key", lambda _store, _provider: "secret")
    monkeypatch.setattr(agent_harness.httpx2, "AsyncClient", lambda *, timeout: object())
    monkeypatch.setattr(agent_harness, "OpenAIProvider", lambda **kwargs: kwargs)
    monkeypatch.setattr(
        agent_harness,
        "OpenAIChatModel",
        lambda _model, **kwargs: captured.update(kwargs) or kwargs,
    )

    _default_model_factory(HarnessModelRequest(store=store))

    assert captured["settings"]["openai_reasoning_effort"] == "high"
    assert "extra_body" not in captured["settings"]


def test_command_code_agent_model_uses_the_provider_api_and_namespaced_model(monkeypatch, tmp_path):
    credentials_path = tmp_path / "agent" / "providers.json"
    monkeypatch.setenv("STORYIDE_PROVIDER_CONFIG_FILE", str(credentials_path))
    store = StoryStateStore(tmp_path / "story", project_id="alpha")
    update_model_settings(store, provider="commandcode", api_key="command-code-secret")
    captured = {}

    class CapturedProvider:
        def __init__(self, **kwargs):
            captured["provider"] = kwargs

    monkeypatch.setattr(agent_harness.httpx2, "AsyncClient", lambda *, timeout: object())
    monkeypatch.setattr(agent_harness, "OpenAIProvider", CapturedProvider)
    monkeypatch.setattr(
        agent_harness,
        "OpenAIChatModel",
        lambda model, **kwargs: {"model": model, **kwargs},
    )

    model = _default_model_factory(HarnessModelRequest(store=store))

    assert model["model"] == "deepseek/deepseek-v4-flash"
    assert captured["provider"]["base_url"] == "https://api.commandcode.ai/provider/v1"
    assert captured["provider"]["api_key"] == "command-code-secret"
    assert "x-opencode-session" not in {
        key.lower() for key in model["settings"]["extra_headers"]
    }


def test_public_timeline_excludes_message_history_and_internal_protocol_fields(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        model_factory=lambda _request: TestModel(call_tools=[], custom_output_text="公开回答"),
    )

    async def exercise():
        session = service.create_session("alpha")
        submission = await service.submit_message(
            "alpha", session["id"], request_id="public-1", content="你好"
        )
        for _ in range(100):
            timeline = service.timeline("alpha", session["id"])
            turn = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
            if turn["status"] == "succeeded":
                return timeline
            await asyncio.sleep(0.01)
        raise AssertionError("turn did not finish")

    timeline = _run(exercise())
    turn = timeline["turns"][0]
    assert "message_history" not in turn
    assert "provider" not in turn
    assert "model" not in turn
    assert all("message_history" not in event for event in timeline["events"])


def test_tool_args_reject_unknown_fields():
    with pytest.raises(ValidationError):
        ReadFileArgs.model_validate({"path": "chapter.md", "unexpected": True})


def test_nested_tool_payload_has_depth_item_and_key_limits():
    with pytest.raises(ValidationError, match="depth"):
        value = {}
        cursor = value
        for _ in range(12):
            cursor["next"] = {}
            cursor = cursor["next"]
        StageStoryChangeArgs.model_validate({"kind": "draft", "payload": value})

    with pytest.raises(ValidationError, match="key"):
        StageStoryChangeArgs.model_validate({"kind": "draft", "payload": {"x" * 300: True}})


def test_tool_result_limit_applies_to_total_serialized_payload():
    bounded = _bounded(
        {"first": "x" * 500, "second": "y" * 500, "nested": ["z" * 500] * 10},
        180,
    )
    assert len(json.dumps(bounded, ensure_ascii=False, separators=(",", ":"))) <= 180


def test_public_value_limit_is_an_aggregate_budget():
    value = {f"key-{index}": "x" * 100 for index in range(500)}
    projected = _public_value(value, max_chars=240)
    assert len(json.dumps(projected, ensure_ascii=False, separators=(",", ":"))) <= 240


def test_timeline_is_paginated_and_does_not_replay_unbounded_events(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="many", prompt="many")
    for index in range(20):
        store.append_event(
            session["id"],
            turn_id=turn["id"],
            run_id=f"run-{index}",
            attempt_id=f"attempt-{index}",
            event_type="activity",
            status="running",
            payload={"index": index},
        )

    page = store.get_timeline(session["id"], after=0, limit=5)
    assert len(page["events"]) == 5
    assert page["has_more"] is True
    assert page["next_cursor"] == 5
