"""Provider 上下文窗口契约：谁的窗口、留多少输出、排队的快照按哪一份发。"""

from __future__ import annotations

import json
import asyncio
from unittest.mock import patch

import pytest
from backend.agent_core.types import Model
from backend.agent_harness import (
    DEFAULT_REQUEST_LIMIT,
    context_budget_details,
    context_token_budget,
    instructions_for,
)
from backend.agent_runtime.history import bounded_core_history
from backend.agent_runtime.provider import _max_tokens_for
from backend.agent_tools import (
    AgentToolContext,
    _get_current_context,
    _get_story_rules,
    build_story_tool_registry,
)
from backend.agent_limits import serialized_size
from backend.ai import ProviderUnavailable
from backend.agent_service import AgentService
from backend.ai import (
    _MODEL_METADATA,
    get_model_settings,
    list_provider_models,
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


def test_context_policy_overrides_persist_in_settings_and_agent_snapshot(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    options = {
        "global": {"reserve_tokens": 12_000},
        "models": {
            "command-code/deepseek-v4.1-flash": {"reserve_tokens": 24_576},
        },
    }

    updated = update_model_settings(
        store,
        provider="command-code",
        model="deepseek-v4.1-flash",
        context_window_override=1_000_000,
        context_policy_options=options,
    )
    public = get_model_settings(store)
    snapshot = AgentService(lambda _project_id: store, lambda _project_id: tmp_path)._provider_snapshot("alpha")

    assert updated["context_policy_options"] == options
    assert public["context_policy_options"] == options
    assert snapshot["context_policy_options"] == options
    assert updated["effective_input_tokens"] == 974_912
    assert updated["effective_reserve_tokens"] == 24_576
    assert updated["safety_margin_tokens"] == 512
    assert updated["compaction_trigger_tokens"] == 974_912


def test_agent_usage_budget_expands_to_known_provider_window_without_unbounded_growth():
    input_budget, output_reserve = context_token_budget(131072)

    # 请求数那一格换了引擎也没消失：旧引擎 `UsageLimits(request=48)`，core 是
    # `AgentLoopConfig.max_turns`（服务层派单时把 DEFAULT_REQUEST_LIMIT 递进去）。
    assert DEFAULT_REQUEST_LIMIT == 48
    assert 40_000 < input_budget < 131_072
    assert output_reserve < input_budget


def test_agent_usage_budget_respects_small_provider_window():
    input_budget, output_reserve = context_token_budget(4096)

    assert input_budget + output_reserve <= 4096
    assert input_budget >= 1024


def test_context_budget_reserves_runtime_and_tool_schema_overhead():
    input_budget, output_reserve = context_token_budget(16_384)

    assert input_budget + output_reserve < 16_384
    # One shared policy reserves the exact 512-token protocol margin.
    assert 16_384 - input_budget - output_reserve == 512


def test_context_budget_details_are_the_runtime_contract():
    details = context_budget_details(16_384, max_output_tokens=2_048)
    input_budget, output_reserve = context_token_budget(16_384, max_output_tokens=2_048)

    assert details == {
        "provider_context_window": 16_384,
        "effective_input_tokens": input_budget,
        "effective_output_tokens": output_reserve,
        "effective_input_chars": max(8_000, min(480_000, input_budget * 3)),
        "effective_reserve_tokens": 3_276,
        "safety_margin_tokens": 512,
        "compaction_trigger_tokens": input_budget,
    }


def test_history_budget_can_be_scaled_to_provider_window():
    history = [
        {"role": "user", "content": "x" * 500},
        {"role": "assistant", "content": [{"type": "text", "text": "y" * 500}], "stopReason": "stop"},
    ]

    assert bounded_core_history(history, max_chars=700) == []
    # 预算够的时候不许裁：裁错一次的代价是作者上一轮说的话凭空消失
    kept = bounded_core_history(history, max_chars=7_000)
    assert [item["role"] for item in kept] == ["user", "assistant"]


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
            "scope": "author",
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
    monkeypatch.setattr("backend.model_settings.get_model_settings", lambda _store: settings)
    monkeypatch.setattr(
        "backend.model_settings.get_model_settings_epoch",
        lambda _store: {"settings_updated_at": "same", "secret_version": 1},
    )
    monkeypatch.setattr("backend.model_settings.resolve_provider_api_key", lambda _store, _provider: "secret")

    from backend import ai as ai_module

    # 只有窗口/输出这两格漂了：照样拒 —— 它们决定请求形状，按新的发就是另一件事
    with pytest.raises(ProviderUnavailable, match="changed"):
        ai_module.resolve_agent_endpoint(
            store, {**settings, "context_window": 8_192, "max_output_tokens": 1_024}
        )
    # 两格都对得上就照常解析
    resolved = ai_module.resolve_agent_endpoint(store, dict(settings))
    assert resolved["model"] == "gpt-5-mini"


def test_the_output_reserve_does_not_shrink_to_hide_input_overflow(monkeypatch, tmp_path):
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
    model = Model(
        id=settings["model"], provider=settings["provider"],
        context_window=settings["context_window"], max_output_tokens=settings["max_output_tokens"],
    )
    payload = {"model": settings["model"], "messages": [{"role": "user", "content": "问"}], "stream": True}

    assert _max_tokens_for(model, payload) == 2_048
    # 输入增长不能靠偷偷缩小既定输出上限来绕开压缩/溢出处理。
    crowded = _max_tokens_for(
        model,
        {"model": settings["model"], "messages": [{"role": "user", "content": "长" * 60_000}], "stream": True},
    )
    assert crowded == 2_048
