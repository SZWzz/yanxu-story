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


def test_linux_without_bwrap_refuses_to_run_instead_of_running_unsandboxed(monkeypatch, tmp_path):
    monkeypatch.setattr(confinement.sys, "platform", "linux")
    monkeypatch.setattr(confinement.shutil, "which", lambda name: None)

    with pytest.raises(confinement.SandboxUnavailable) as caught:
        confinement.build_launch(permissions=(), **_paths(tmp_path))

    assert caught.value.code == "sandbox_unavailable"
    assert "bwrap" in str(caught.value)


def test_windows_refuses_until_appcontainer_is_implemented(monkeypatch, tmp_path):
    monkeypatch.setattr(confinement.sys, "platform", "win32")

    with pytest.raises(confinement.SandboxUnavailable) as caught:
        confinement.build_launch(permissions=(), **_paths(tmp_path))

    assert caught.value.code == "windows_appcontainer_unavailable"
