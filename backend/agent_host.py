"""Runtime-scoped construction for the HTTP-hosted Agent service."""

from __future__ import annotations

from pathlib import Path

from .agent_runtime.mcp_runtime import runtime_mcp
from .agent_service import AgentService
from .bootstrap.runtime import current_runtime
from .project_context import context_for_runtime, story_store_for_runtime


def get_story_agent_service() -> AgentService:
    """Return the Agent service owned by the active app runtime."""

    runtime = current_runtime()
    root = str(Path(runtime.config["storage"]["notes_dir"]).expanduser().resolve())
    if runtime.agent_service is None or (
        runtime.agent_service_root and runtime.agent_service_root != root
    ):
        runtime.agent_service = AgentService(
            lambda project_id: story_store_for_runtime(runtime, project_id),
            lambda project_id: context_for_runtime(runtime, project_id).notes_root,
            semantic_settings_store_provider=lambda: context_for_runtime(runtime).story_store,
            mcp_runtime=runtime_mcp(runtime),
        )
        runtime.agent_service_root = root
    return runtime.agent_service
