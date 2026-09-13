from __future__ import annotations

import pytest

from backend.agent_runtime_config import AgentRuntimeConfigError, get_agent_runtime_mode


def test_runtime_mode_defaults_to_legacy(monkeypatch) -> None:
    monkeypatch.delenv("STORYIDE_AGENT_RUNTIME", raising=False)
    assert get_agent_runtime_mode() == "legacy"


def test_runtime_mode_accepts_pydanticai(monkeypatch) -> None:
    monkeypatch.setenv("STORYIDE_AGENT_RUNTIME", "pydanticai")
    assert get_agent_runtime_mode() == "pydanticai"


def test_runtime_mode_rejects_invalid_values(monkeypatch) -> None:
    monkeypatch.setenv("STORYIDE_AGENT_RUNTIME", "something-else")
    with pytest.raises(AgentRuntimeConfigError, match="legacy.*pydanticai"):
        get_agent_runtime_mode()
