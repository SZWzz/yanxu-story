from __future__ import annotations

import sys
from pathlib import Path

import pytest

from child_process import child_interpreter
from backend.plugin_sandbox import confinement


def _paths(tmp_path: Path) -> dict:
    package = tmp_path / "package"
    storage = tmp_path / "storage"
    package.mkdir()
    storage.mkdir()
    return {
        "python": child_interpreter(),
        "worker_path": Path(confinement.__file__).with_name("worker.py"),
        "package_dir": package,
        "storage_dir": storage,
    }


def test_macos_profile_denies_user_data_and_gates_network(tmp_path):
    if sys.platform != "darwin":
        pytest.skip("macOS only")
    args = _paths(tmp_path)

    without_network = confinement.build_launch(permissions=("notes:read",), **args)
    with_network = confinement.build_launch(permissions=("notes:read", "network"), **args)

    assert without_network[0].endswith("sandbox-exec")
    profile = without_network[2]
    assert '(deny file-read* (subpath "/Users")' in profile
    assert "(allow network-outbound)" not in profile
    assert "(allow network-outbound)" in with_network[2]
    assert '127.0.0.1' not in with_network[2]
    assert '::1' not in with_network[2]
    assert '169.254' not in with_network[2]


def test_macos_sandbox_exec_accepts_network_profile_and_resolves_notes_dir(tmp_path):
    if sys.platform != "darwin":
        pytest.skip("macOS only")
    import os
    import subprocess

    args = _paths(tmp_path)
    notes = tmp_path / "notes"
    notes.mkdir()
    notes_link = tmp_path / "notes-link"
    notes_link.symlink_to(notes)
    command = confinement.build_launch(
        permissions=("notes:read", "network"),
        notes_read_dir=notes_link,
        **args,
    )
    profile = command[2]
    assert str(notes.resolve()) in profile
    # The guard suite runs the parent with PYTHONPATH=tests; the confined child
    # must not inherit that test-only path (the sandbox intentionally denies it).
    child_env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    check = subprocess.run(
        [command[0], "-p", profile, "--", args["python"], "-c", "print('ok')"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
        env=child_env,
    )
    assert check.returncode == 0, check.stderr
    assert check.stdout.strip() == "ok"


def test_linux_without_bwrap_refuses_to_run_instead_of_running_unsandboxed(monkeypatch, tmp_path):
    monkeypatch.setattr(confinement.sys, "platform", "linux")
    monkeypatch.setattr(confinement.shutil, "which", lambda name: None)

    with pytest.raises(confinement.SandboxUnavailable) as caught:
        confinement.build_launch(permissions=(), **_paths(tmp_path))

    assert caught.value.code == "sandbox_unavailable"
    assert "bwrap" in str(caught.value)


def test_windows_refuses_when_appcontainer_is_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(confinement.sys, "platform", "win32")
    monkeypatch.setattr(confinement, "_windows_issue", lambda: "Windows AppContainer 拒绝创建")

    with pytest.raises(confinement.SandboxUnavailable) as caught:
        confinement.build_launch(permissions=(), **_paths(tmp_path))

    assert caught.value.code == "windows_appcontainer_unavailable"


def test_frozen_sidecar_uses_plugin_worker_flag_instead_of_python_flags(monkeypatch, tmp_path):
    if sys.platform != "darwin":
        pytest.skip("macOS only")
    meipass = tmp_path / "_internal"
    meipass.mkdir()
    monkeypatch.setattr(confinement.sys, "frozen", True, raising=False)
    monkeypatch.setattr(confinement.sys, "_MEIPASS", str(meipass), raising=False)

    command = confinement.build_launch(permissions=("log",), **_paths(tmp_path))

    assert "--" in command
    argv = command[command.index("--") + 1 :]
    assert argv[1] == "--plugin-worker"
    assert "-s" not in argv
    assert "-u" not in argv
    assert str(meipass.resolve()) in command[2]


def test_linux_bwrap_skips_missing_worker_parent_when_frozen(monkeypatch, tmp_path):
    monkeypatch.setattr(confinement.sys, "platform", "linux")
    monkeypatch.setattr(confinement.shutil, "which", lambda name: "/usr/bin/bwrap" if name == "bwrap" else None)
    monkeypatch.setattr(confinement, "READ_ONLY_ROOTS", ("/usr",))
    monkeypatch.setattr(confinement.sys, "frozen", True, raising=False)
    args = _paths(tmp_path)
    missing_worker = tmp_path / "missing_dir" / "worker.py"
    args["worker_path"] = missing_worker

    command = confinement.build_launch(permissions=(), **args)

    assert str(missing_worker.parent) not in command
    argv = command[command.index("--") + 1 :]
    assert argv[1] == "--plugin-worker"


def test_desktop_sidecar_main_dispatches_plugin_worker(monkeypatch, tmp_path):
    import desktop.sidecar.main as sidecar_main
    import backend.plugin_sandbox.worker as plugin_worker

    captured = {}

    def fake_worker_main(argv=None):
        captured["argv"] = list(argv or ())
        return 0

    monkeypatch.setattr(plugin_worker, "main", fake_worker_main)
    monkeypatch.setattr(
        sidecar_main.sys,
        "argv",
        ["yanxu-sidecar", "--plugin-worker", "--package", str(tmp_path), "--storage", str(tmp_path)],
    )

    assert sidecar_main.main() == 0
    assert captured["argv"] == ["--package", str(tmp_path), "--storage", str(tmp_path)]
