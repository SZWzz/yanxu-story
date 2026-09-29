from __future__ import annotations

from types import SimpleNamespace


def test_plugin_manager_dispatches_shutdown_hook_only_to_enabled_plugins():
    from backend.plugins import PluginManager

    calls = []
    manager = PluginManager.__new__(PluginManager)
    manager.plugins = {
        "active": SimpleNamespace(
            enabled=True,
            on_app_shutdown=lambda: calls.append("active"),
        ),
        "disabled": SimpleNamespace(
            enabled=False,
            on_app_shutdown=lambda: calls.append("disabled"),
        ),
    }

    manager.dispatch("on_app_shutdown")

    assert calls == ["active"]
