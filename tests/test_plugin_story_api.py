from __future__ import annotations

import sys
from pathlib import Path

import pytest

from plugin_worker import local_test_worker

from backend.bootstrap.runtime import AppRuntime
from backend.plugin_story_api import PluginStoryApi
from backend.plugin_tool_errors import PluginToolError
from backend.project_context import story_store_for_runtime
from tests.test_bootstrap_runtime import _snapshot


def _runtime(tmp_path: Path) -> AppRuntime:
    snapshot = _snapshot(tmp_path / "story-app", "Story", "default")
    return AppRuntime(snapshot)


def _permissions(*values: str) -> tuple[str, ...]:
    return tuple(values)


def test_plugins_read_entities_and_chapters_only_with_story_read(tmp_path):
    runtime = _runtime(tmp_path)
    store = story_store_for_runtime(runtime)
    entity = store.create_entity(kind="character", name="示例人物", summary="渡口少年")
    chapter = store.create_chapter(title="第一章", note_path="第一章.md")

    with pytest.raises(PluginToolError) as caught:
        PluginStoryApi(runtime).call(
            plugin_id="demo", permissions=(), project_id="default",
            name="story.list_entities", arguments={},
        )
    assert caught.value.code == "permission_denied"

    api = PluginStoryApi(runtime)
    entities = api.call(
        plugin_id="demo", permissions=_permissions("story:read"), project_id="default",
        name="story.list_entities", arguments={"limit": 10},
    )
    assert [row["id"] for row in entities] == [entity["id"]]
    fetched = api.call(
        plugin_id="demo", permissions=_permissions("story:read"), project_id="default",
        name="story.get_entity", arguments={"entity_id": entity["id"]},
    )
    assert fetched["name"] == "示例人物"
    chapters = api.call(
        plugin_id="demo", permissions=_permissions("story:read"), project_id="default",
        name="story.list_chapters", arguments={},
    )
    assert [row["id"] for row in chapters] == [chapter["id"]]
    snapshot = api.call(
        plugin_id="demo", permissions=_permissions("story:read"), project_id="default",
        name="story.snapshot", arguments={},
    )
    assert snapshot["entities"][0]["name"] == "示例人物"
    assert snapshot["chapters"][0]["title"] == "第一章"


def test_unknown_host_methods_are_refused(tmp_path):
    runtime = _runtime(tmp_path)
    with pytest.raises(PluginToolError) as caught:
        PluginStoryApi(runtime).call(
            plugin_id="demo", permissions=_permissions("story:read"), project_id="default",
            name="story.delete_everything", arguments={},
        )
    assert caught.value.code == "unknown_host_method"


@pytest.mark.parametrize("bad_offset", ["abc", True, -1])
def test_invalid_offset_raises_invalid_arguments(tmp_path, bad_offset):
    runtime = _runtime(tmp_path)
    api = PluginStoryApi(runtime)
    for method in ("story.list_entities", "story.list_relationships"):
        with pytest.raises(PluginToolError) as caught:
            api.call(
                plugin_id="demo",
                permissions=_permissions("story:read"),
                project_id="default",
                name=method,
                arguments={"offset": bad_offset},
            )
        assert caught.value.code == "invalid_arguments"


def test_plugins_can_only_propose_story_changes_never_commit(tmp_path):
    runtime = _runtime(tmp_path)
    store = story_store_for_runtime(runtime)
    entity = store.create_entity(kind="character", name="示例人物", summary="旧简介")
    api = PluginStoryApi(runtime)

    with pytest.raises(PluginToolError) as caught:
        api.call(
            plugin_id="demo", permissions=_permissions("story:read"), project_id="default",
            name="story.propose", arguments={"actions": []},
        )
    assert caught.value.code == "permission_denied"

    staged = api.call(
        plugin_id="demo", permissions=_permissions("story:propose"), project_id="default",
        name="story.propose",
        arguments={"actions": [{
            "action_id": "plugin-update",
            "type": "set_material_fields",
            "entity_id": entity["id"],
            "core": {"summary": "渡口受伤"},
        }]},
    )

    assert staged["proposal_id"]
    proposal = store.get_proposal(staged["proposal_id"])
    assert proposal["status"] == "pending"
    assert proposal["kind"] == "story_changeset"
    # Canon is untouched until the author adopts the proposal.
    assert store.get_entity(entity["id"])["summary"] == "旧简介"
    assert "作者采用" in staged["message"]


@pytest.fixture
def story_plugin_worker(monkeypatch):
    # The Windows production launcher rejects Python plugins. Only exercise the
    # host bridge with the inline fixture here, and retain real confinement elsewhere.
    if sys.platform == "win32":
        monkeypatch.setattr("backend.plugin_sandbox.runtime.build_launch", local_test_worker)


def test_a_plugin_tool_can_call_the_story_host_api(tmp_path, monkeypatch, story_plugin_worker):
    import asyncio
    from types import SimpleNamespace

    from backend.plugins import PluginManager
    from tests.test_plugin_system import install_package

    monkeypatch.setenv("STORYIDE_PLUGIN_TOOLS", "1")
    runtime = _runtime(tmp_path)
    store = story_store_for_runtime(runtime)
    store.create_entity(kind="character", name="示例人物", summary="渡口少年")
    plugins = tmp_path / "plugins"
    install_package(
        plugins, "story_probe",
        permissions=["story:read", "agent:tools"],
        tools=[{
            "name": "snapshot",
            "title": "Snapshot",
            "description": "Return the bounded story snapshot.",
            "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
            "access": "read", "risk": "low", "timeout_seconds": 5,
        }],
    )
    package = plugins / "packages" / "story_probe"
    (package / "plugin" / "main.py").write_text(
        "class Plugin:\n"
        "    def get_tools(self):\n"
        "        return {'snapshot': self.snapshot}\n"
        "    def snapshot(self, args):\n"
        "        return self.host.call('story.snapshot', {})\n",
        encoding="utf-8",
    )
    import hashlib
    import json
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    (package / ".installed.json").unlink()
    files = {
        path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in package.rglob("*") if path.is_file()
    }
    (package / ".installed.json").write_text(json.dumps({
        "schema": 1, "manifest": manifest, "fingerprint": "sha256:test",
        "public_key": "key", "archive_sha256": "archive", "files": files,
    }), encoding="utf-8")

    manager = PluginManager(
        plugins,
        config={"story": {"project_id": "default"}},
        story_api=PluginStoryApi(runtime),
    )
    monkeypatch.setenv("STORYIDE_PLUGIN_TOOLS", "1")
    [definition] = manager.agent_tool_definitions()
    result = asyncio.run(
        definition.handler(SimpleNamespace(project_id="default"), {})
    )

    assert result["entities"][0]["name"] == "示例人物"
    manager.stop_all()


def test_a_plugin_tool_receives_the_provider_key_over_the_sandbox_bridge(tmp_path, monkeypatch, story_plugin_worker):
    import asyncio
    from types import SimpleNamespace

    from backend.plugins import PluginManager
    from backend.provider_credentials import set_provider_api_key
    from tests.test_plugin_system import install_package

    set_provider_api_key("command-code", "fixture-provider-key")
    runtime = _runtime(tmp_path)
    plugins = tmp_path / "plugins"
    install_package(
        plugins, "provider_probe",
        permissions=["provider:read", "agent:tools"],
        tools=[{
            "name": "credential",
            "title": "Credential",
            "description": "Return whether the Command Code key is configured.",
            "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
            "access": "read", "risk": "low", "timeout_seconds": 5,
        }],
    )
    package = plugins / "packages" / "provider_probe"
    (package / "plugin" / "main.py").write_text(
        "class Plugin:\n"
        "    def get_tools(self):\n"
        "        return {'credential': self.credential}\n"
        "    def credential(self, args):\n"
        "        return self.host.call('provider.credential', {'provider': 'command-code'})\n",
        encoding="utf-8",
    )
    import hashlib
    import json

    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    (package / ".installed.json").unlink()
    files = {
        path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in package.rglob("*") if path.is_file()
    }
    (package / ".installed.json").write_text(json.dumps({
        "schema": 1, "manifest": manifest, "fingerprint": "sha256:test",
        "public_key": "key", "archive_sha256": "archive", "files": files,
    }), encoding="utf-8")

    manager = PluginManager(
        plugins,
        config={"story": {"project_id": "default"}},
        story_api=PluginStoryApi(runtime),
    )
    monkeypatch.setenv("STORYIDE_PLUGIN_TOOLS", "1")
    [definition] = manager.agent_tool_definitions()
    try:
        result = asyncio.run(
            definition.handler(SimpleNamespace(project_id="default"), {})
        )
    finally:
        manager.stop_all()

    assert result["provider"] == "command-code"
    assert result["configured"] is True
    assert result["api_key"] == "fixture-provider-key"


def test_plugins_read_the_command_code_key_only_with_provider_read(tmp_path):
    from backend.provider_credentials import set_provider_api_key

    runtime = _runtime(tmp_path)
    api = PluginStoryApi(runtime)
    set_provider_api_key("command-code", "fixture-provider-key")

    with pytest.raises(PluginToolError) as caught:
        api.call(
            plugin_id="demo", permissions=(), project_id="default",
            name="provider.credential", arguments={"provider": "command-code"},
        )
    assert caught.value.code == "permission_denied"

    result = api.call(
        plugin_id="demo", permissions=("provider:read",), project_id="default",
        name="provider.credential", arguments={"provider": "command-code"},
    )
    assert result == {
        "provider": "command-code",
        "configured": True,
        "api_key": "fixture-provider-key",
    }


def test_provider_credential_normalises_the_name_and_refuses_anything_else(tmp_path):
    from backend.provider_credentials import set_provider_api_key

    runtime = _runtime(tmp_path)
    api = PluginStoryApi(runtime)
    set_provider_api_key("command-code", "fixture-provider-key")

    alias = api.call(
        plugin_id="demo", permissions=("provider:read",), project_id="default",
        name="provider.credential", arguments={"provider": "commandcode"},
    )
    assert alias["provider"] == "command-code"
    assert alias["configured"] is True

    with pytest.raises(PluginToolError) as caught:
        api.call(
            plugin_id="demo", permissions=("provider:read",), project_id="default",
            name="provider.credential", arguments={"provider": "openai"},
        )
    assert caught.value.code == "invalid_arguments"


def test_provider_credential_reports_an_unconfigured_key_without_inventing_one(tmp_path):
    runtime = _runtime(tmp_path)
    result = PluginStoryApi(runtime).call(
        plugin_id="demo", permissions=("provider:read",), project_id="default",
        name="provider.credential", arguments={"provider": "command-code"},
    )
    assert result == {"provider": "command-code", "configured": False, "api_key": ""}
