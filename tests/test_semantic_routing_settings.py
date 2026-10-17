from __future__ import annotations

import pytest

from backend.agent_service import AgentService
from backend.semantic_routing_settings import (
    get_semantic_routing_settings,
    update_semantic_routing_settings,
)
from backend.story_state import StoryStateStore


ROUTING_MODES = ("off", "rules_only", "rules_first", "decision_first")


def _store(tmp_path):
    return StoryStateStore(tmp_path, project_id="alpha")


def _without_secrets(monkeypatch):
    monkeypatch.setattr("backend.semantic_routing_settings._secret_status", lambda _store, _provider: (False, "none"))


@pytest.mark.parametrize("strategy", ROUTING_MODES)
def test_four_routing_modes_persist_without_replacing_provider_configuration(
    tmp_path, monkeypatch, strategy
):
    _without_secrets(monkeypatch)
    store = _store(tmp_path)
    update_semantic_routing_settings(
        store,
        strategy="rules_first",
        provider="command-code",
        model="typesafe/jev-custom",
        timeout_seconds=7,
    )
    monkeypatch.setattr(
        "backend.semantic_routing_settings.set_provider_api_key",
        lambda *_args: pytest.fail("mode changes must not write provider credentials"),
    )
    monkeypatch.setattr(
        "backend.semantic_routing_settings.clear_provider_api_key",
        lambda *_args: pytest.fail("mode changes must not clear provider credentials"),
    )

    settings = update_semantic_routing_settings(store, strategy=strategy)

    assert settings["strategy"] == strategy
    assert settings["provider"] == "command-code"
    assert settings["model"] == "typesafe/jev-custom"
    assert settings["timeout_seconds"] == 7
    assert settings["routing_status"] == (
        "routing_off" if strategy == "off"
        else "rules_only" if strategy == "rules_only"
        else "missing_api_key"
    )


@pytest.mark.parametrize("strategy", ("rules_only", "rules_first", "decision_first"))
def test_legacy_three_strategy_values_remain_readable(tmp_path, monkeypatch, strategy):
    _without_secrets(monkeypatch)
    store = _store(tmp_path)

    settings = update_semantic_routing_settings(store, strategy=strategy)

    assert get_semantic_routing_settings(store)["strategy"] == strategy
    assert settings["routing_status"] == ("rules_only" if strategy == "rules_only" else "missing_api_key")


def test_environment_routing_override_is_reported_without_losing_selected_strategy(
    tmp_path, monkeypatch
):
    _without_secrets(monkeypatch)
    store = _store(tmp_path)
    update_semantic_routing_settings(store, strategy="rules_first")
    monkeypatch.setenv("STORYIDE_AGENT_TOOL_ROUTING_MODE", "shadow")

    settings = get_semantic_routing_settings(store)

    assert settings["strategy"] == "rules_first"
    assert settings["configured_tool_routing_mode"] == "shadow"
    assert settings["tool_routing_mode_explicit"] is True
    assert settings["tool_routing_mode_override_reason"] == "environment"


@pytest.mark.parametrize(
    ("strategy", "expected"),
    [
        ("off", (None, "rules", "off", "off")),
        ("rules_only", (None, "rules", "rules_only", "routed")),
        ("rules_first", (None, "hybrid", "rules_first", "routed")),
        ("decision_first", (None, "hybrid", "decision_first", "routed")),
    ],
)
def test_service_resolves_modes_before_constructing_a_semantic_router(
    tmp_path, monkeypatch, strategy, expected
):
    _without_secrets(monkeypatch)
    monkeypatch.delenv("STORYIDE_AGENT_TOOL_ROUTING_MODE", raising=False)
    store = _store(tmp_path)
    update_semantic_routing_settings(store, strategy=strategy)
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        semantic_settings_store_provider=lambda: store,
    )

    assert service._semantic_router_for_run() == expected


@pytest.mark.parametrize("mode", ("off", "shadow", "routed"))
def test_explicit_environment_exposure_mode_overrides_active_global_mode(
    tmp_path, monkeypatch, mode
):
    _without_secrets(monkeypatch)
    store = _store(tmp_path)
    update_semantic_routing_settings(store, strategy="rules_only")
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        tool_routing_mode=mode,
        semantic_settings_store_provider=lambda: store,
    )

    assert service._semantic_router_for_run() == (None, "rules", "rules_only", mode)
