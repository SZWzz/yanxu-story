from __future__ import annotations

import socket
import sys
import threading
from pathlib import Path

import pytest

from backend.plugin_sandbox.runtime import PluginProcess, PluginProcessError


def _package(tmp_path: Path) -> Path:
    package = tmp_path / "package"
    (package / "plugin").mkdir(parents=True)
    (package / "plugin" / "__init__.py").write_text("", encoding="utf-8")
    (package / "plugin" / "main.py").write_text(
        "import socket\n"
        "class Plugin:\n"
        "    def on_note_load(self, note_path, content):\n"
        "        port = int(content)\n"
        "        try:\n"
        "            with socket.create_connection(('127.0.0.1', port), timeout=1):\n"
        "                return 'CONNECTED'\n"
        "        except Exception as exc:\n"
        "            return 'BLOCKED: ' + type(exc).__name__\n",
        encoding="utf-8",
    )
    return package


def _server() -> tuple[socket.socket, int, threading.Thread]:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]

    def accept_once():
        try:
            connection, _ = server.accept()
            connection.close()
        except OSError:
            pass

    thread = threading.Thread(target=accept_once, daemon=True)
    thread.start()
    return server, port, thread


@pytest.mark.skipif(
    not (sys.platform in {"darwin", "win32"} or sys.platform.startswith("linux")),
    reason="no OS-level sandbox on this platform",
)
def test_network_permission_is_enforced_by_the_sandbox(tmp_path):
    package = _package(tmp_path)
    storage = tmp_path / "storage"

    def call(permissions: tuple[str, ...]) -> str:
        server, port, thread = _server()
        process = PluginProcess(
            plugin_id="net", package_dir=package, storage_dir=storage,
            entry="plugin.main:Plugin", permissions=permissions,
        )
        try:
            try:
                process.start()
            except PluginProcessError as exc:
                if sys.platform == "win32":
                    raise
                pytest.skip(f"sandbox unavailable here: {exc.code}")
            result = process.hook("on_note_load", note_path="a.md", content=str(port))
            return str(result.get("result"))
        finally:
            process.stop()
            server.close()
            thread.join(timeout=2)

    assert call(("notes:read",)).startswith("BLOCKED:")
    # Even with outbound network permission, macOS SBPL and Windows AppContainer deny loopback so plugins
    # cannot reach the local Yanxu API directly. Linux bwrap only supports all-or-nothing
    # `--unshare-net` and cannot block loopback alone without a separate netns helper.
    if sys.platform in {"darwin", "win32"}:
        assert call(("notes:read", "network")).startswith("BLOCKED:")
