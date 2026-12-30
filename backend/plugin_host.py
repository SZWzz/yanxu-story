"""Runtime-scoped construction for the app's plugin host."""

from __future__ import annotations

from .bootstrap.runtime import current_runtime
from .plugin_story_api import PluginStoryApi
from .plugins import PluginManager


def get_plugin_manager() -> PluginManager:
    """Return the plugin host owned by the active app runtime."""

    runtime = current_runtime()
    if runtime.plugin_manager is None:
        runtime.plugin_manager = PluginManager(
            runtime.config["storage"]["plugins_dir"],
            notes_dir=runtime.config["storage"]["notes_dir"],
            config=runtime.config,
            story_api=PluginStoryApi(runtime),
        )
    return runtime.plugin_manager


def plugin_skill_mounts() -> list[tuple[str, object]]:
    """Read-only skill mounts from the active runtime's plugin manager, if any."""
    from .bootstrap.runtime import current_runtime

    try:
        runtime = current_runtime()
    except RuntimeError:
        return []
    manager = getattr(runtime, "plugin_manager", None)
    if manager is None:
        return []
    try:
        return list(manager.plugin_skill_roots())
    except Exception:  # noqa: BLE001 - catalog must stay available if host manager is broken
        return []


def dispatch_chapter_audit_for_review(project_id: str | None, chapter_id: str) -> list[dict]:
    """Run enabled plugins' advisory chapter audit for one project/chapter."""
    from .bootstrap.runtime import current_runtime
    from .plugin_story_api import PluginStoryApi

    runtime = current_runtime()
    manager = getattr(runtime, "plugin_manager", None)
    if manager is None:
        return []
    api = PluginStoryApi(runtime)
    snapshot = api.chapter_audit_snapshot(chapter_id, project_id)
    return manager.dispatch(
        "on_chapter_audit", snapshot=snapshot, project_id=project_id or runtime.project_id
    )
