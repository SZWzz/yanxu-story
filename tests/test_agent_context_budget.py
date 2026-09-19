"""Provider context-window contracts for the PydanticAI Agent runtime."""

from __future__ import annotations

import json
import asyncio
from unittest.mock import patch

import pytest
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart

from backend.agent_harness import build_usage_limits, context_budget_details, context_token_budget
from backend.agent_harness import HarnessModelRequest, _default_model_factory
from backend.agent_tools import (
    AgentToolContext,
    _get_current_context,
    _get_story_rules,
    build_story_tool_registry,
)
from backend.agent_limits import serialized_size
from backend.ai import ProviderUnavailable
from backend.agent_service import AgentService
from backend.ai import _MODEL_METADATA, list_provider_models, update_model_settings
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


def test_agent_provider_snapshot_carries_fetched_context_window_after_cache_restart(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    _MODEL_METADATA.clear()
    update_model_settings(
        store,
        provider="deepseek",
        model="deepseek-v4-pro",
        api_key="secret",
    )
    with patch(
        "backend.ai.urllib_request.urlopen",
        return_value=_Response({"data": [{"id": "deepseek-v4-pro", "context_length": 131072, "max_output_tokens": 16384}]}),
    ):
        list_provider_models(
            store,
            provider="deepseek",
            model="deepseek-v4-pro",
            api_key="secret",
        )
    _MODEL_METADATA.clear()

    service = AgentService(lambda _project_id: store, lambda _project_id: tmp_path)
    snapshot = service._provider_snapshot("alpha")

    assert snapshot["context_window"] == 131072
    assert snapshot["max_output_tokens"] == 16384
    assert snapshot["context_window_source"] == "provider"


def test_agent_usage_budget_expands_to_known_provider_window_without_unbounded_growth():
    limits = build_usage_limits(
        context_window=131072,
        request_limit=48,
        tool_calls_limit=96,
        input_tokens_limit=120_000,
    )

    assert limits.request_limit == 48
    assert limits.tool_calls_limit == 96
    assert limits.per_request_input_tokens_limit > 40_000
    assert limits.per_request_input_tokens_limit < 131_072
    assert limits.input_tokens_limit >= limits.per_request_input_tokens_limit


def test_agent_usage_budget_respects_small_provider_window():
    limits = build_usage_limits(
        context_window=4096,
        request_limit=48,
        tool_calls_limit=96,
        input_tokens_limit=120_000,
    )

    assert limits.per_request_input_tokens_limit < 4096
    assert limits.per_request_input_tokens_limit >= 1024


def test_context_budget_reserves_runtime_and_tool_schema_overhead():
    input_budget, output_reserve = context_token_budget(16_384)

    assert input_budget + output_reserve < 16_384
    assert 16_384 - input_budget - output_reserve >= 1_024


def test_context_budget_details_are_the_runtime_contract():
    details = context_budget_details(16_384, max_output_tokens=2_048)
    input_budget, output_reserve = context_token_budget(16_384, max_output_tokens=2_048)

    assert details == {
        "provider_context_window": 16_384,
        "effective_input_tokens": input_budget,
        "effective_output_tokens": output_reserve,
        "effective_input_chars": max(8_000, min(480_000, input_budget * 3)),
    }


def test_history_budget_can_be_scaled_to_provider_window():
    history = [
        ModelRequest(parts=[UserPromptPart(content="x" * 500)]),
        ModelResponse(parts=[TextPart(content="y" * 500)]),
    ]

    bounded = AgentService._bounded_history(history, max_chars=700)

    assert bounded == []


def test_current_context_includes_editor_selection_with_provider_derived_budget(tmp_path):
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        context_snapshot={
            "context_window": 4096,
            "context_window_source": "models.dev",
            "max_output_tokens": 1024,
            "context_char_budget": 9_000,
            "selection": "这是作者当前选中的文本。",
        },
    )

    result = asyncio.run(_get_current_context(context, object()))

    assert "当前选中文本" in result["model_input"]
    assert "这是作者当前选中的文本。" in result["model_input"]
    assert len(result["model_input"]) <= 9_000
    assert result["budget"]["provider_context_window"] == 4096
    assert result["budget"]["context_window_source"] == "models.dev"
    assert result["budget"]["effective_output_tokens"] == context_token_budget(
        4096,
        max_output_tokens=1024,
    )[1]


def test_context_read_tools_can_return_provider_sized_payloads_without_fake_errors(monkeypatch, tmp_path):
    """Bounded context and rules must not be rejected by the generic 20k tool cap."""

    store = StoryStateStore(tmp_path, project_id="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={
            "context_window": 1_000_000,
            "max_output_tokens": 8_192,
            "context_char_budget": 50_000,
        },
    )
    monkeypatch.setattr(
        "backend.agent_tools.build_context",
        lambda *_args, **_kwargs: {
            "fingerprint": "context-fingerprint",
            "visible_sources": [],
            "model_input": "故事上下文\n" + ("context " * 8_000),
            "budget": {},
        },
    )
    monkeypatch.setattr(
        "backend.agent_tools.read_story_rule_documents",
        lambda *_args, **_kwargs: {
            "project_id": "alpha",
            "format_version": 1,
            "documents": {
                module: {
                    "module": module,
                    "status": "ready",
                    "entries": [{"title": f"条目-{index}", "summary": "规则内容。" * 450} for index in range(4)],
                }
                for module in ("world", "entities", "relations", "threads")
            },
            "summary": {},
        },
    )

    context_result = asyncio.run(_get_current_context(context, object()))
    rules_result = asyncio.run(_get_story_rules(context, object()))
    registry = build_story_tool_registry()

    assert serialized_size(context_result) > 20_000
    assert serialized_size(rules_result) > 20_000
    assert serialized_size(context_result) <= registry.get("get_current_context").max_result_chars
    assert serialized_size(rules_result) <= registry.get("get_story_rules").max_result_chars


def test_queued_run_rejects_provider_context_metadata_drift(monkeypatch, tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    settings = {
        "provider": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-5-mini",
        "timeout_seconds": 30,
        "context_window": 16_384,
        "max_output_tokens": 2_048,
        "secret_storage": "process-memory",
        "settings_updated_at": "same",
        "secret_version": 1,
    }
    monkeypatch.setattr("backend.agent_harness.get_model_settings", lambda _store: settings)
    monkeypatch.setattr(
        "backend.agent_harness.get_model_settings_epoch",
        lambda _store: {"settings_updated_at": "same", "secret_version": 1},
    )
    monkeypatch.setattr("backend.agent_harness.resolve_provider_api_key", lambda _store, _provider: "secret")

    with pytest.raises(ProviderUnavailable, match="changed"):
        _default_model_factory(
            HarnessModelRequest(
                store=store,
                settings_snapshot={**settings, "context_window": 8_192, "max_output_tokens": 1_024},
            )
        )


def test_model_factory_reserves_output_inside_provider_context_window(monkeypatch, tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    settings = {
        "provider": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-5-mini",
        "timeout_seconds": 30,
        "context_window": 16_384,
        "max_output_tokens": 2_048,
        "secret_storage": "process-memory",
        "settings_updated_at": "same",
        "secret_version": 1,
    }
    monkeypatch.setattr("backend.agent_harness.get_model_settings", lambda _store: settings)
    monkeypatch.setattr(
        "backend.agent_harness.get_model_settings_epoch",
        lambda _store: {"settings_updated_at": "same", "secret_version": 1},
    )
    monkeypatch.setattr("backend.agent_harness.resolve_provider_api_key", lambda _store, _provider: "secret")
    monkeypatch.setattr("backend.agent_harness.httpx2.AsyncClient", lambda *, timeout: object())
    monkeypatch.setattr("backend.agent_harness.OpenAIProvider", lambda **kwargs: kwargs)
    monkeypatch.setattr(
        "backend.agent_harness.OpenAIChatModel",
        lambda model, **kwargs: {"model": model, **kwargs},
    )

    model = _default_model_factory(HarnessModelRequest(store=store, settings_snapshot=settings))

    assert model["settings"]["max_tokens"] == 2_048
