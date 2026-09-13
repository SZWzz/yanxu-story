from __future__ import annotations

import asyncio

import pytest

from backend.agent_models import (
    AgentModelRunMetadata,
    build_agent_model,
    normalize_agent_exception,
    provider_headers,
)
from backend.ai import ProviderUnavailable


def _metadata(project_id: str = "alpha") -> AgentModelRunMetadata:
    return AgentModelRunMetadata(
        project_id=project_id,
        session_id=f"session-{project_id}",
        logical_run_id=f"run-{project_id}",
        attempt_id=f"attempt-{project_id}",
        provider_session_id=f"provider-session-{project_id}",
    )


def test_fake_model_is_offline_and_does_not_need_provider_credentials() -> None:
    model = build_agent_model(
        provider="fake",
        model="fake-local",
        api_key=None,
        request_profile={},
        trusted_run_metadata=_metadata(),
    )
    assert model.model_name == "test"


def test_offline_provider_is_explicitly_unavailable() -> None:
    with pytest.raises(ProviderUnavailable):
        build_agent_model(
            provider="offline",
            model="",
            api_key=None,
            request_profile={},
            trusted_run_metadata=_metadata(),
        )


def test_opencode_headers_are_bound_to_the_trusted_run_and_not_project_input() -> None:
    headers = provider_headers(
        provider="opencode-go",
        request_profile={"http_referer": "https://storyide.test", "x_title": "StoryIDE"},
        trusted_run_metadata=_metadata("alpha"),
    )
    other_headers = provider_headers(
        provider="opencode-go",
        request_profile={"http_referer": "https://storyide.test", "x_title": "StoryIDE"},
        trusted_run_metadata=_metadata("beta"),
    )

    assert headers["HTTP-Referer"] == "https://storyide.test"
    assert headers["X-Title"] == "StoryIDE"
    assert headers["x-opencode-session"] == "provider-session-alpha"
    assert headers["x-opencode-session"] != other_headers["x-opencode-session"]
    assert "Authorization" not in headers


def test_provider_errors_are_stable_and_redacted() -> None:
    error = normalize_agent_exception(
        RuntimeError("Authorization: Bearer secret-value provider response sk-123456789012")
    )
    assert error["status"] == "failed"
    assert error["code"] == "provider_failed"
    assert "secret-value" not in error["message"]
    assert "sk-123456789012" not in error["message"]
