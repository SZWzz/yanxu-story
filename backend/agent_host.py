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
    with runtime.agent_service_lock:
        root = str(Path(runtime.config["storage"]["notes_dir"]).expanduser().resolve())
        previous = runtime.agent_service
        previous_root = runtime.agent_service_root
        if previous is not None and (not previous_root or previous_root == root):
            return previous
        service = runtime.inactive_agent_services.pop(root, None)
        if service is None:
            # Each lookup stays pinned to the vault that owns the workers.
            service = AgentService(
                lambda project_id: story_store_for_runtime(runtime, project_id, vault_root=root),
                lambda project_id: context_for_runtime(runtime, project_id, vault_root=root).notes_root,
                semantic_settings_store_provider=lambda: context_for_runtime(runtime, vault_root=root).story_store,
                mcp_runtime=runtime_mcp(runtime),
            )
        if previous is not None:
            runtime.inactive_agent_services[previous_root] = previous
        runtime.agent_service = service
        runtime.agent_service_root = root
        return service
