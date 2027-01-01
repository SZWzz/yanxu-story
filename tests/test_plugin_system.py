from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from backend.plugins import PluginManager, PluginRouteError


def _manifest(plugin_id: str, permissions: list[str] | None = None) -> dict:
    return {
        "schema": 1,
        "id": plugin_id,
        "name": plugin_id.replace("_", " ").title(),
        "version": "1.0.0",
        "entry": "plugin.main:Plugin",
        "publisher": "Test Publisher",
        "description": "",
        "permissions": permissions if permissions is not None else ["notes:read", "notes:write", "log"],
        "python": ">=3.11",
    }


def install_package(
    plugins_dir: Path,
    plugin_id: str,
    *,
    permissions: list[str] | None = None,
    fingerprint: str = "sha256:test",
    tools: list[dict] | None = None,
) -> Path:
    package = plugins_dir / "packages" / plugin_id
    (package / "plugin").mkdir(parents=True)
    manifest = _manifest(plugin_id, permissions)
    if tools:
        manifest["schema"] = 2
        manifest["contributes"] = {"tools": tools}
    (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (package / "plugin" / "main.py").write_text("class Plugin:\n    pass\n", encoding="utf-8")
    files = {
        path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in package.rglob("*")
        if path.is_file()
    }
    (package / ".installed.json").write_text(json.dumps({
        "schema": 1,
        "manifest": manifest,
        "fingerprint": fingerprint,
        "public_key": "test-key",
        "archive_sha256": "archive",
        "files": files,
    }), encoding="utf-8")
    return package


def _rewrite_installed(package: Path, manifest: dict) -> None:
    """Recompute the install manifest after a test edits manifest.json."""
    files = {
        path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in package.rglob("*")
        if path.is_file() and path.name != ".installed.json"
    }
    (package / ".installed.json").write_text(json.dumps({
        "schema": 1, "manifest": manifest, "fingerprint": "sha256:test",
        "public_key": "key", "archive_sha256": "archive", "files": files,
    }), encoding="utf-8")


class FakeProcess:
    """Records hook/route calls; behaviour is looked up per plugin id."""

    behaviour: dict[str, dict] = {}

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.plugin_id = kwargs["plugin_id"]
        self.notes_read_dir = kwargs.get("notes_read_dir")
        self.project_id = kwargs.get("project_id")
        self.config = kwargs.get("config") or {}
        self.running = False
        self.calls: list[tuple[str, dict]] = []
        self.route_calls: list[dict] = []

    def start(self):
        self.running = True
        return {"protocol": 1, "name": self.plugin_id, "version": "1.0.0"}

    def stop(self):
        self.running = False

    def hook(self, name: str, **params):
        self.calls.append((name, params))
        handler = self.behaviour.get(self.plugin_id, {}).get(name)
        if handler is not None:
            return handler(params)
        return {"handled": True, "result": params.get("content")}

    def route(self, **params):
        self.route_calls.append(params)
        return {"status": 200, "headers": {"content-type": "application/json"}, "body": "e30="}  # {}

    def call_tool(self, name, arguments, *, timeout=None):
        self.calls.append(("tool", {"name": name, "arguments": arguments}))
        return {"on": self.plugin_id, "name": name, "args": arguments}


@pytest.fixture(autouse=True)
def reset_behaviour():
    FakeProcess.behaviour = {}
    yield
    FakeProcess.behaviour = {}


def manager_for(plugins_dir: Path, *, state: dict[str, bool] | None = None) -> PluginManager:
    if state is not None:
        (plugins_dir / "plugin_config.json").write_text(json.dumps(state), encoding="utf-8")
    return PluginManager(str(plugins_dir), process_factory=FakeProcess)


def test_legacy_python_files_are_ignored(tmp_path):
    plugins = tmp_path / "plugins"
    (plugins / "packages").mkdir(parents=True)
    (plugins / "legacy.py").write_text("raise SystemExit('must not be imported')\n", encoding="utf-8")

    manager = manager_for(plugins)

    assert len(manager) == 0


def test_installed_package_is_listed_with_permissions_and_fingerprint(tmp_path):
    plugins = tmp_path / "plugins"
    install_package(plugins, "demo_plugin")
    manager = manager_for(plugins)

    [row] = manager.list_plugins()

    assert row["id"] == "demo_plugin"
    assert row["version"] == "1.0.0"
    assert row["permissions"] == ["notes:read", "notes:write", "log"]
    assert row["fingerprint"] == "sha256:test"
    assert row["enabled"] is True
    assert row["status"] == "stopped"


def test_tampered_package_is_refused_and_reported(tmp_path):
    plugins = tmp_path / "plugins"
    package = install_package(plugins, "demo_plugin")
    (package / "plugin" / "main.py").write_text("class Plugin:\n    raise SystemExit('tampered')\n", encoding="utf-8")

    manager = manager_for(plugins)

    [row] = manager.list_plugins()
    assert row["enabled"] is False
    assert row["status"] == "error"
    assert "改动" in (row["error"] or "")


def test_legacy_state_file_disables_a_package_before_first_dispatch(tmp_path):
    plugins = tmp_path / "plugins"
    install_package(plugins, "demo_plugin")
    manager = manager_for(plugins, state={"demo_plugin": False})

    assert manager.dispatch("on_note_save", note_path="a.md", content="body") == "body"


def test_enabled_plugin_transforms_content_and_is_stopped_on_disable(tmp_path):
    plugins = tmp_path / "plugins"
    install_package(plugins, "demo_plugin")
    manager = manager_for(plugins)

    class Suffix:
        def __call__(self, params):
            return {"handled": True, "result": params["content"] + "!"}

    FakeProcess.behaviour["demo_plugin"] = {"on_note_save": Suffix()}

    assert manager.dispatch("on_note_save", note_path="a.md", content="body") == "body!"
    manager.disable_plugin("demo_plugin")
    assert manager.dispatch("on_note_save", note_path="a.md", content="body") == "body"


def test_plugin_without_notes_read_never_receives_content(tmp_path):
    plugins = tmp_path / "plugins"
    install_package(plugins, "reader", permissions=["notes:read", "notes:write"])
    install_package(plugins, "blind", permissions=["log"])
    manager = manager_for(plugins)
    FakeProcess.behaviour["reader"] = {"on_note_save": lambda p: {"handled": True, "result": p["content"] + "R"}}
    FakeProcess.behaviour["blind"] = {"on_note_save": lambda p: {"handled": True, "result": "BLIND"}}

    assert manager.dispatch("on_note_save", note_path="a.md", content="body") == "bodyR"


def test_plugin_without_notes_write_cannot_replace_content(tmp_path):
    plugins = tmp_path / "plugins"
    install_package(plugins, "readonly", permissions=["notes:read"])
    manager = manager_for(plugins)
    FakeProcess.behaviour["readonly"] = {"on_note_save": lambda p: {"handled": True, "result": "overwritten"}}

    assert manager.dispatch("on_note_save", note_path="a.md", content="body") == "body"


def test_invalid_return_type_is_ignored(tmp_path, caplog):
    plugins = tmp_path / "plugins"
    install_package(plugins, "broken")
    manager = manager_for(plugins)
    FakeProcess.behaviour["broken"] = {"on_note_save": lambda p: {"handled": True, "result": 42}}

    assert manager.dispatch("on_note_save", note_path="a.md", content="body") == "body"
    assert "expected str" in caplog.text


def test_http_proxy_refuses_disabled_plugins_and_forwards_when_enabled(tmp_path):
    plugins = tmp_path / "plugins"
    install_package(plugins, "demo_plugin")
    manager = manager_for(plugins)
    manager.disable_plugin("demo_plugin")

    with pytest.raises(PluginRouteError) as caught:
        manager.route("demo_plugin", method="GET", path="/ping", query="", headers={}, body=b"")
    assert caught.value.code == "plugin_disabled"

    manager.enable_plugin("demo_plugin")
    result = manager.route("demo_plugin", method="GET", path="/ping", query="a=1", headers={}, body=b"")
    assert result["status"] == 200


@pytest.mark.parametrize("contents", ['{"demo_plugin":', "[]", '{"demo_plugin":"false"}'])
def test_unreadable_plugin_switches_do_not_enable_plugins_or_overwrite_state(tmp_path, contents):
    from backend.plugins import PluginToolError

    plugins = tmp_path / "plugins"
    install_package(plugins, "demo_plugin")
    path = plugins / "plugin_config.json"
    path.write_text(contents, encoding="utf-8")

    manager = manager_for(plugins)
    manager.start_all()
    row = manager.list_plugins()[0]
    assert not row["enabled"] and "读取" in row["error"]
    assert manager.get("demo_plugin").process is None
    with pytest.raises(PluginToolError) as rejected:
        manager.enable_plugin("demo_plugin")
    assert rejected.value.code == "plugin_state_unavailable"
    assert path.read_text(encoding="utf-8") == contents

    path.write_text('{"demo_plugin":false}', encoding="utf-8")
    manager.enable_plugin("demo_plugin")
    assert manager.get("demo_plugin").running


def test_failed_state_write_cannot_start_a_disabled_plugin_or_report_success(tmp_path, monkeypatch):
    from backend.plugins import PluginToolError

    plugins = tmp_path / "plugins"
    install_package(plugins, "demo_plugin")
    manager = manager_for(plugins)
    manager.disable_plugin("demo_plugin")

    def reject_replace(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr("os.replace", reject_replace)
    with pytest.raises(PluginToolError):
        manager.enable_plugin("demo_plugin")
    assert not manager.get("demo_plugin").enabled
    assert manager.get("demo_plugin").process is None
    assert not manager_for(plugins).get("demo_plugin").enabled


def test_plugin_without_readable_settings_does_not_fall_back_to_defaults_at_startup(tmp_path):
    plugins = tmp_path / "plugins"
    install_package(plugins, "demo_plugin")
    manager = manager_for(plugins)
    plugin = manager.get("demo_plugin")
    plugin.data_dir.mkdir(parents=True, exist_ok=True)
    (plugin.data_dir / "settings.json").write_bytes(b'{"enabled": fal')
    manager.start_all()
    assert plugin.process is None
    assert "读取" in plugin.error
    (plugin.data_dir / "settings.json").write_text("{}", encoding="utf-8")
    manager.enable_plugin("demo_plugin")
    assert plugin.running


def test_an_incomplete_uninstall_remains_disabled_and_can_be_retried(tmp_path, monkeypatch):
    from backend.plugins import PluginToolError

    plugins = tmp_path / "plugins"
    package = install_package(plugins, "demo_plugin")
    manager = manager_for(plugins)
    manager.start_all()

    def keep_package(*args, **kwargs):
        if not kwargs.get("ignore_errors"):
            raise PermissionError("in use")

    with monkeypatch.context() as patch:
        patch.setattr("backend.plugins.shutil.rmtree", keep_package)
        with pytest.raises(PluginToolError) as failure:
            manager.uninstall("demo_plugin")
        assert failure.value.code == "uninstall_incomplete"
        assert package.exists()
        assert not manager.get("demo_plugin").enabled
        assert not manager_for(plugins).get("demo_plugin").enabled
    manager.uninstall("demo_plugin")
    assert not package.exists()
    assert manager.get("demo_plugin") is None


def test_toggle_api_requires_a_boolean_and_preserves_state(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.http.routers import discovery as discovery_router

    plugins = tmp_path / "plugins"
    install_package(plugins, "demo_plugin")
    manager = manager_for(plugins)
    manager.disable_plugin("demo_plugin")
    monkeypatch.setattr(discovery_router, "get_plugin_manager", lambda: manager)
    client = TestClient(main.app)
    for body in ({"enabled": "false"}, {}, {"enabled": 1}):
        response = client.post("/api/plugins/demo_plugin/toggle", json=body)
        assert response.status_code == 400, response.text
        assert not manager.get("demo_plugin").enabled


def test_toggle_api_lists_and_persists_state(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.http.routers import discovery as discovery_router

    plugins = tmp_path / "plugins"
    install_package(plugins, "demo_plugin")
    manager = manager_for(plugins)
    monkeypatch.setattr(discovery_router, "get_plugin_manager", lambda: manager)

    client = TestClient(main.app)
    listed = client.get("/api/plugins")
    assert listed.status_code == 200
    assert listed.json()["plugins"][0]["id"] == "demo_plugin"

    toggled = client.post("/api/plugins/demo_plugin/toggle", json={"enabled": False})
    assert toggled.status_code == 200, toggled.text
    assert toggled.json()["enabled"] is False
    assert json.loads((plugins / "plugin_config.json").read_text(encoding="utf-8")) == {
        "demo_plugin": False
    }

    missing = client.post("/api/plugins/nope/toggle", json={"enabled": True})
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "plugin_not_found"


def _echo_tool() -> dict:
    return {
        "name": "echo",
        "title": "Echo",
        "description": "Echo the supplied text.",
        "input_schema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        },
        "access": "read",
        "risk": "low",
        "timeout_seconds": 5,
    }


def test_plugin_tools_are_exposed_as_tool_definitions_and_called_via_the_manager(
    monkeypatch, tmp_path
):
    import asyncio
    from types import SimpleNamespace

    monkeypatch.setenv("STORYIDE_PLUGIN_TOOLS", "1")
    plugins = tmp_path / "plugins"
    install_package(
        plugins, "demo_plugin",
        permissions=["notes:read", "agent:tools"], tools=[_echo_tool()],
    )
    manager = manager_for(plugins)

    [definition] = manager.agent_tool_definitions()

    assert definition.name == "plugin_demo_plugin_echo"
    assert definition.access == "read"
    assert definition.requires_approval is False
    assert definition.description.startswith("[Demo Plugin]")
    result = asyncio.run(
        definition.handler(SimpleNamespace(project_id="alpha"), {"text": "hi"})
    )
    assert result == {"on": "demo_plugin", "name": "echo", "args": {"text": "hi"}}

    manager.disable_plugin("demo_plugin")
    assert manager.agent_tool_definitions() == []


def test_plugin_tool_definitions_are_opt_out_for_the_suite(monkeypatch, tmp_path):
    plugins = tmp_path / "plugins"
    install_package(
        plugins, "demo_plugin",
        permissions=["notes:read", "agent:tools"], tools=[_echo_tool()],
    )
    monkeypatch.setenv("STORYIDE_PLUGIN_TOOLS", "0")
    assert manager_for(plugins).agent_tool_definitions() == []


def test_route_mounts_the_project_notes_directory_read_only(tmp_path):
    plugins = tmp_path / "plugins"
    install_package(plugins, "demo_plugin", permissions=["notes:read"])
    manager = manager_for(plugins)
    notes = tmp_path / "project-notes"
    notes.mkdir()

    manager.route(
        "demo_plugin", method="GET", path="/page/report", query="",
        headers={}, body=b"", notes_dir=notes,
    )

    process = manager.get("demo_plugin").process
    assert process.notes_read_dir == notes.resolve()


def test_tool_calls_mount_the_project_notes_for_manuscript_tools(tmp_path):
    plugins = tmp_path / "plugins"
    install_package(plugins, "demo_plugin", permissions=["notes:read", "agent:tools"], tools=[_echo_tool()])
    manager = manager_for(plugins)
    notes = tmp_path / "notes"
    notes.mkdir()

    manager.call_tool("demo_plugin", "echo", {"text": "hi"}, notes_dir=notes)

    assert manager.get("demo_plugin").process.notes_read_dir == notes.resolve()


def test_plugin_settings_are_handed_to_the_worker_as_config(tmp_path):
    plugins = tmp_path / "plugins"
    package = install_package(plugins, "demo_plugin", permissions=["notes:read"])
    manifest = _manifest("demo_plugin")
    manifest["schema"] = 2
    manifest["permissions"] = ["notes:read", "ui:pages"]
    manifest["contributes"] = {"settings": {"schema": {
        "type": "object",
        "properties": {"dock_enabled": {"type": "boolean", "default": True}},
        "additionalProperties": False,
    }}}
    (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    _rewrite_installed(package, manifest)
    manager = manager_for(plugins)

    manager.route("demo_plugin", method="GET", path="/dock", query="", headers={}, body=b"")
    assert manager.get("demo_plugin").process.kwargs["config"] == {"dock_enabled": True}

    manager.save_settings("demo_plugin", {"dock_enabled": False})
    manager.route("demo_plugin", method="GET", path="/dock", query="", headers={}, body=b"")
    process = manager.get("demo_plugin").process
    assert process.kwargs["config"] == {"dock_enabled": False}
    assert process is not None


def test_describe_exposes_contributed_slots(tmp_path):
    plugins = tmp_path / "plugins"
    package = install_package(plugins, "demo_plugin", permissions=["ui:pages", "notes:read"])
    manifest = _manifest("demo_plugin", ["ui:pages", "notes:read"])
    manifest["schema"] = 2
    manifest["contributes"] = {
        "settings": {"schema": {
            "type": "object",
            "properties": {"dock_enabled": {"type": "boolean", "default": True}},
            "additionalProperties": False,
        }},
        "slots": [
            {"id": "dock", "slot": "composer.dock", "title": "额度",
             "layout": {"kind": "readout", "route": "/dock"}, "permissions": []},
            {"id": "options", "slot": "settings.section", "title": "额度选项",
             "layout": {"kind": "settings"}, "permissions": []},
        ],
    }
    (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    _rewrite_installed(package, manifest)

    [row] = manager_for(plugins).list_plugins()

    assert [slot["slot"] for slot in row["slots"]] == ["composer.dock", "settings.section"]
    assert row["slots"][0]["layout"] == {"kind": "readout", "route": "/dock"}


def test_transient_plugin_failure_recovers_until_circuit_breaker_trips(tmp_path):
    from backend.plugin_sandbox.runtime import PluginProcessError
    from backend.plugins import MAX_CONSECUTIVE_FAILURES

    plugins = tmp_path / "plugins"
    install_package(plugins, "flaky_plugin", permissions=["log"])
    attempts = 0
    fail_mode = {"fail": True}

    class FlakyProcess(FakeProcess):
        def route(self, **params):
            nonlocal attempts
            attempts += 1
            if fail_mode["fail"]:
                self.running = False
                raise PluginProcessError("timeout", "plugin timed out")
            return super().route(**params)

    manager = PluginManager(str(plugins), process_factory=FlakyProcess)

    with pytest.raises(PluginRouteError) as first_err:
        manager.route("flaky_plugin", method="GET", path="/ping", query="", headers={}, body=b"")
    assert first_err.value.code == "timeout"
    assert manager.describe(manager.get("flaky_plugin"))["status"] == "error"

    # A transient failure recovers automatically on the next request.
    fail_mode["fail"] = False
    recovered = manager.route("flaky_plugin", method="GET", path="/ping", query="", headers={}, body=b"")
    assert recovered["status"] == 200
    assert manager.describe(manager.get("flaky_plugin"))["status"] == "running"
    assert manager.get("flaky_plugin").error is None

    # Consecutive failures past the threshold trip the circuit breaker.
    fail_mode["fail"] = True
    attempts_before_breaker = attempts
    for _ in range(MAX_CONSECUTIVE_FAILURES):
        with pytest.raises(PluginRouteError):
            manager.route("flaky_plugin", method="GET", path="/ping", query="", headers={}, body=b"")
    assert attempts == attempts_before_breaker + MAX_CONSECUTIVE_FAILURES

    # Once tripped, further calls fail immediately without spawning again.
    fail_mode["fail"] = False
    with pytest.raises(PluginRouteError) as tripped:
        manager.route("flaky_plugin", method="GET", path="/ping", query="", headers={}, body=b"")
    assert tripped.value.code == "plugin_error"
    assert attempts == attempts_before_breaker + MAX_CONSECUTIVE_FAILURES

    # Explicitly re-enabling resets the circuit breaker.
    manager.enable_plugin("flaky_plugin")
    assert manager.route("flaky_plugin", method="GET", path="/ping", query="", headers={}, body=b"")["status"] == 200


def test_same_project_hook_reuses_process_with_mounted_notes_dir(tmp_path):
    plugins = tmp_path / "plugins"
    install_package(plugins, "demo_plugin", permissions=["notes:read", "notes:write"])
    manager = manager_for(plugins, )
    notes = tmp_path / "project-notes"
    notes.mkdir()

    manager.route(
        "demo_plugin", method="GET", path="/page", query="", headers={}, body=b"",
        notes_dir=notes, project_id="default",
    )
    first_process = manager.get("demo_plugin").process
    assert first_process is not None

    manager.dispatch("on_note_save", note_path="a.md", content="hello", project_id="default")
    assert manager.get("demo_plugin").process is first_process

    manager.dispatch("on_note_save", note_path="a.md", content="hello", project_id="other")
    assert manager.get("demo_plugin").process is not first_process


def test_dead_worker_is_closed_before_replacement(tmp_path, monkeypatch):
    install_package(tmp_path, "fixture")
    manager = manager_for(tmp_path)
    manager.start_all()
    item = manager.get("fixture")
    process = item.process
    process.running = False
    closed = []
    monkeypatch.setattr(process, "stop", lambda: closed.append(True))

    try:
        manager.start_all()
        assert item.process is not process and item.process.running
        assert closed == [True]
    finally:
        manager.stop_all()


@pytest.mark.parametrize("contents", ["[]", "{}", "{bad", '{"files":{}}'])
def test_unusable_install_receipt_disables_only_that_plugin(tmp_path, contents):
    package = install_package(tmp_path, "bad")
    install_package(tmp_path, "good")
    (package / ".installed.json").write_text(contents, encoding="utf-8")
    manager = manager_for(tmp_path)
    try:
        manager.start_all()
        assert manager.get("good").running
        broken = manager.get("bad")
        assert broken and broken.integrity_broken and not broken.enabled
        assert not manager.enable_plugin("bad")["enabled"]
    finally:
        manager.stop_all()


def test_receipt_is_checked_before_following_paths(tmp_path, monkeypatch):
    import backend.plugins as plugins

    package = install_package(tmp_path, "unsafe")
    metadata = package / ".installed.json"
    settings = json.loads(metadata.read_text(encoding="utf-8"))
    outside = tmp_path / "sample.txt"
    outside.write_text("unrelated", encoding="utf-8")
    settings["files"][outside.as_posix()] = hashlib.sha256(outside.read_bytes()).hexdigest()
    metadata.write_text(json.dumps(settings), encoding="utf-8")
    original = plugins._digest

    def check(path):
        assert path.resolve().is_relative_to(package)
        return original(path)

    monkeypatch.setattr(plugins, "_digest", check)
    manager = manager_for(tmp_path)
    assert manager.get("unsafe").integrity_broken
