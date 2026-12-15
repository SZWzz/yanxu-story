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
