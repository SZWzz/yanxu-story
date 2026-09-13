"""Runtime feature flag parsing with a safe legacy default."""

from __future__ import annotations

import os
from typing import Literal


AgentRuntimeMode = Literal["legacy", "pydanticai"]
VALID_AGENT_RUNTIME_MODES = frozenset({"legacy", "pydanticai"})


class AgentRuntimeConfigError(ValueError):
    """Raised when the runtime feature flag cannot be interpreted safely."""


def get_agent_runtime_mode(value: str | None = None) -> AgentRuntimeMode:
    """Resolve ``STORYIDE_AGENT_RUNTIME`` without importing a provider."""

    raw = os.getenv("STORYIDE_AGENT_RUNTIME") if value is None else value
    normalized = str(raw or "legacy").strip().lower()
    if normalized not in VALID_AGENT_RUNTIME_MODES:
        raise AgentRuntimeConfigError(
            "STORYIDE_AGENT_RUNTIME must be one of: legacy, pydanticai"
        )
    return normalized  # type: ignore[return-value]


__all__ = ["AgentRuntimeConfigError", "AgentRuntimeMode", "get_agent_runtime_mode"]
