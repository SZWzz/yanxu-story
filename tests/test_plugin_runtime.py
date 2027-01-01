from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

import pytest

from child_process import child_interpreter
from plugin_worker import local_test_worker

from backend.plugin_sandbox.runtime import (
    PluginProcess,
    PluginProcessError,
)


def _package(tmp_path: Path, body: str, *, routes: str = "") -> Path:
    root = tmp_path / "pkg"
    (root / "plugin").mkdir(parents=True)
    (root / "plugin" / "__init__.py").write_text("", encoding="utf-8")
    (root / "plugin" / "main.py").write_text(
        "from fastapi import APIRouter\n"
        "class Plugin:\n"
        "    name = 'Test Plugin'\n"
        "    version = '1.0.0'\n"
        f"{body}"
        "    def get_routes(self):\n"
        "        router = APIRouter()\n"
        f"{routes}"
        "        return router\n",
        encoding="utf-8",
    )
    return root


@pytest.fixture
def unsandboxed(monkeypatch):
    """Run the real worker without OS confinement, for portable unit coverage.

    The macOS integration test below exercises the actual sandbox; this fixture only
    proves the protocol, permission filtering and process supervision.
    """
    import backend.plugin_sandbox.runtime as runtime

    monkeypatch.setattr(runtime, "build_launch", local_test_worker)


def _process(tmp_path: Path, *, package: Path | None = None,
             permissions=("notes:read", "notes:write", "log"), **kwargs):
    return PluginProcess(
        plugin_id="test",
        package_dir=package or tmp_path / "pkg",
        storage_dir=tmp_path / "storage",
        entry="plugin.main:Plugin",
        permissions=permissions,
        **kwargs,
    )


def test_an_exited_worker_does_not_keep_the_author_waiting_for_the_init_timeout(tmp_path, monkeypatch):
    import backend.plugin_sandbox.runtime as runtime

    monkeypatch.setattr(runtime, "DEFAULT_INIT_TIMEOUT", 5)
    monkeypatch.setattr(runtime, "build_launch", lambda **_kwargs: [
        child_interpreter(), "-c", "import sys; sys.stdin.readline(); sys.exit(1)",
    ])
    worker = _process(tmp_path)
    started = time.monotonic()
    try:
        with pytest.raises(PluginProcessError) as error:
            worker.start()
        assert error.value.code == "crashed"
        assert time.monotonic() - started < 3
    finally:
        worker.stop()


def test_hook_transform_and_route_dispatch_work_through_the_protocol(unsandboxed, tmp_path, capsys):
    package = _package(
        tmp_path,
        "    def on_note_save(self, note_path, content):\n"
        "        print('this print must not corrupt the protocol')\n"
        "        return content + '!'\n",
        routes="        @router.get('/ping')\n"
               "        def ping():\n"
        "            return {'ok': True}\n",
    )
    process = _process(tmp_path, package=package)
    try:
        started = process.start()
        assert started["name"] == "Test Plugin"
        assert process.hook("on_note_save", note_path="a.md", content="hello") == {
            "handled": True, "result": "hello!"
        }
        response = process.route(method="GET", path="/ping", query="", headers={}, body=b"")
        assert response["status"] == 200
        import base64
        assert base64.b64decode(response["body"]) == b'{"ok":true}'
        assert any("this print" in line for line in process.stderr_tail())
    finally:
        process.stop()


def test_a_hook_without_notes_read_permission_is_refused(unsandboxed, tmp_path):
    package = _package(
        tmp_path,
        "    def on_note_save(self, note_path, content):\n"
        "        return 'changed'\n",
    )
    process = _process(tmp_path, package=package, permissions=("log",))
    try:
        process.start()
        with pytest.raises(PluginProcessError) as caught:
            process.hook("on_note_save", note_path="a.md", content="hello")
        assert caught.value.code == "permission_denied"
    finally:
        process.stop()


def test_a_hanging_hook_times_out_and_the_process_is_killed(unsandboxed, tmp_path):
    package = _package(
        tmp_path,
        "    def on_note_save(self, note_path, content):\n"
        "        import time\n"
        "        time.sleep(2)\n"
        "        return content\n",
    )
    process = _process(tmp_path, package=package, hook_timeout=0.3)
    try:
        process.start()
        with pytest.raises(PluginProcessError) as caught:
            process.hook("on_note_save", note_path="a.md", content="hello")
        assert caught.value.code == "timeout"
        assert process.running is False
    finally:
        process.stop()


def test_a_crashing_plugin_does_not_take_the_host_down(unsandboxed, tmp_path):
    package = _package(
        tmp_path,
        "    def on_note_save(self, note_path, content):\n"
        "        import os\n"
        "        os._exit(3)\n",
    )
    process = _process(tmp_path, package=package)
    try:
        process.start()
        with pytest.raises(PluginProcessError) as caught:
            process.hook("on_note_save", note_path="a.md", content="hello")
        assert caught.value.code in {"crashed", "not_running"}
    finally:
        process.stop()


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS sandbox-exec profile only")
def test_macos_sandbox_blocks_reading_the_users_home(tmp_path, monkeypatch):
    probe = Path.home() / ".yanxu-plugin-runtime-probe"
    probe.write_text("TOP SECRET", encoding="utf-8")
    package = _package(
        tmp_path,
        "    def on_note_load(self, note_path, content):\n"
        "        from pathlib import Path\n"
        "        try:\n"
        f"            return Path({str(probe)!r}).read_text()\n"
        "        except Exception as exc:\n"
        "            return f'BLOCKED: {type(exc).__name__}'\n",
    )
    process = _process(tmp_path, package=package)
    try:
        process.start()
        result = process.hook("on_note_load", note_path="a.md", content="plain")
        assert result["result"].startswith("BLOCKED:")
        assert "TOP SECRET" not in str(result)
    finally:
        process.stop()
        probe.unlink(missing_ok=True)


def test_reading_a_note_can_be_transformed_with_read_permission_alone(unsandboxed, tmp_path):
    package = _package(
        tmp_path,
        "    def on_note_load(self, note_path, content):\n"
        "        return content + '|decrypted'\n",
    )
    process = _process(tmp_path, package=package, permissions=("notes:read",))
    try:
        process.start()
        assert process.hook("on_note_load", note_path="a.md", content="body") == {
            "handled": True, "result": "body|decrypted"
        }
    finally:
        process.stop()


@pytest.mark.skipif(
    not sys.platform.startswith("linux") or shutil.which("bwrap") is None,
    reason="needs Linux with bubblewrap installed",
)
def test_linux_bwrap_hides_system_files(tmp_path):
    package = _package(
        tmp_path,
        "    def on_note_load(self, note_path, content):\n"
        "        from pathlib import Path\n"
        "        try:\n"
        "            return Path('/etc/passwd').read_text()\n"
        "        except Exception as exc:\n"
        "            return f'BLOCKED: {type(exc).__name__}'\n",
    )
    process = _process(tmp_path, package=package)
    try:
        process.start()
        result = process.hook("on_note_load", note_path="a.md", content="plain")
        assert result["result"].startswith("BLOCKED:")
    finally:
        process.stop()


def test_tool_rpc_returns_json_from_the_plugin(unsandboxed, tmp_path):
    package = _package(
        tmp_path,
        "    def get_tools(self):\n"
        "        return {'echo': self.echo}\n"
        "    def echo(self, args):\n"
        "        return {'text': args['text']}\n",
    )
    process = _process(tmp_path, package=package)
    try:
        process.start()
        assert process.call_tool("echo", {"text": "hi"}) == {"text": "hi"}
        with pytest.raises(PluginProcessError) as caught:
            process.call_tool("missing", {})
        assert caught.value.code == "unknown_tool"
    finally:
        process.stop()


def test_plugin_can_call_a_host_method_during_a_hook(unsandboxed, tmp_path):
    package = _package(
        tmp_path,
        "    def on_note_load(self, note_path, content):\n"
        "        return self.host.call('story.echo', {'text': content})['echoed']\n",
    )
    calls = []

    def host(name, arguments):
        calls.append((name, arguments))
        return {"echoed": arguments["text"]}

    process = _process(tmp_path, package=package)
    process.host_handler = host
    try:
        process.start()
        assert process.hook("on_note_load", note_path="a.md", content="hello") == {
            "handled": True, "result": "hello",
        }
        assert calls == [("story.echo", {"text": "hello"})]
    finally:
        process.stop()


def test_a_host_refusal_is_a_structured_plugin_error(unsandboxed, tmp_path):
    package = _package(
        tmp_path,
        "    def on_note_load(self, note_path, content):\n"
        "        return self.host.call('story.forbidden', {})\n",
    )
    process = _process(tmp_path, package=package)
    process.host_handler = lambda name, arguments: (_ for _ in ()).throw(
        RuntimeError("permission_denied")
    )
    try:
        process.start()
        with pytest.raises(PluginProcessError) as caught:
            process.hook("on_note_load", note_path="a.md", content="x")
        assert "permission_denied" in str(caught.value)
    finally:
        process.stop()


def test_plugin_settings_arrive_as_ctx_config_in_the_worker(unsandboxed, tmp_path):
    package = _package(
        tmp_path,
        "    def setup(self, ctx):\n"
        "        self.dock = bool(ctx.config.get('dock_enabled'))\n",
        routes="        @router.get('/dock')\n"
               "        def dock():\n"
        "            return {'enabled': self.dock}\n",
    )
    process = _process(tmp_path, package=package, permissions=("log", "ui:pages"), config={"dock_enabled": True})
    try:
        process.start()
        response = process.route(method="GET", path="/dock", query="", headers={}, body=b"")
        import base64
        assert response["status"] == 200
        assert base64.b64decode(response["body"]) == b'{"enabled":true}'
    finally:
        process.stop()


def test_windows_worker_launch_passes_create_no_window(monkeypatch, tmp_path):
    import backend.plugin_sandbox.runtime as runtime

    captured = {}

    class _FakeStream:
        def readline(self, _limit=-1):
            return ""

        def __iter__(self):
            return iter(())

        def write(self, _text):
            return 0

        def flush(self):
            return None

        def close(self):
            return None

    class _FakePopen:
        def __init__(self, command, **kwargs):
            captured["command"] = command
            captured["kwargs"] = kwargs
            self.stdin = _FakeStream()
            self.stdout = _FakeStream()
            self.stderr = _FakeStream()
            self.pid = 99999

        def poll(self):
            return None

        def wait(self, timeout=None):
            return 0

        def kill(self):
            return None

    monkeypatch.setattr(runtime.os, "name", "nt")
    monkeypatch.setattr(runtime.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(runtime, "build_launch", lambda **_kw: ["python", "worker.py"])
    monkeypatch.setattr(runtime.subprocess, "Popen", _FakePopen)

    process = _process(tmp_path)
    monkeypatch.setattr(process, "_request", lambda *_a, **_kw: {"ok": True})
    process.start()
    assert captured["kwargs"].get("creationflags") == 0x08000000
    assert captured["kwargs"].get("start_new_session") is False
    assert captured["kwargs"].get("preexec_fn") is None
