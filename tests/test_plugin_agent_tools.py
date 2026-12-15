from __future__ import annotations

import pytest

from backend.agent_tool_contracts import RawArgumentContract, ToolDefinition


def _definition(name: str = "plugin_demo_echo") -> ToolDefinition:
    async def handler(context, arguments):
        return {"ok": True}

    return ToolDefinition(
        name=name,
        description="[Demo] Echo.",
        category="plugin",
        access="read",
        handler=handler,
        raw_arguments=RawArgumentContract(
            schema=lambda: {"type": "object", "properties": {}},
            validate=lambda arguments: dict(arguments or {}),
            version="v1",
        ),
        max_result_chars=20_000,
    )


def test_build_story_tool_registry_merges_enabled_plugin_tools(monkeypatch):
    from backend import agent_tools, plugin_host

    class FakeManager:
        def agent_tool_definitions(self):
            return [_definition()]

    monkeypatch.setattr(plugin_host, "get_plugin_manager", lambda: FakeManager())

    registry = agent_tools.build_story_tool_registry()

    assert registry.get("plugin_demo_echo").category == "plugin"
    assert registry.get("get_current_context") is not None


def test_a_broken_plugin_host_cannot_remove_the_core_catalogue(monkeypatch):
    from backend import agent_tools, plugin_host

    def explode():
        raise RuntimeError("plugin host unavailable")

    monkeypatch.setattr(plugin_host, "get_plugin_manager", explode)

    registry = agent_tools.build_story_tool_registry()

    assert registry.get("get_current_context") is not None
    assert all(not name.startswith("plugin_") for name in (d.name for d in registry.definitions()))


def test_plugin_tool_arguments_are_validated_before_reaching_the_plugin(monkeypatch, tmp_path):
    from backend.agent_tool_contracts import validate_tool_arguments
    from backend.plugin_packages import PluginPackageError
    from backend.plugins import PluginManager
    from tests.test_plugin_system import _echo_tool, install_package, manager_for

    monkeypatch.setenv("STORYIDE_PLUGIN_TOOLS", "1")
    plugins = tmp_path / "plugins"
    install_package(
        plugins, "demo_plugin",
        permissions=["notes:read", "agent:tools"], tools=[_echo_tool()],
    )
    [definition] = manager_for(plugins).agent_tool_definitions()

    assert validate_tool_arguments(definition, {"text": "hi"}) == {"text": "hi"}
    with pytest.raises(Exception):
        validate_tool_arguments(definition, {"text": 1})
