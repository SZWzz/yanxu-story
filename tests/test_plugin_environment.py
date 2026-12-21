from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path

import pytest

from backend.plugin_environment import PluginEnvironmentError, ensure_plugin_environment


def _build_wheel(directory: Path, *, corrupt: bool = False) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    wheel = directory / "demo_dep-1.0-py3-none-any.whl"
    files = {
        "demo_dep/__init__.py": "MAGIC = 'from-wheel'\n",
        "demo_dep-1.0.dist-info/METADATA": "Metadata-Version: 2.1\nName: demo-dep\nVersion: 1.0\n",
        "demo_dep-1.0.dist-info/WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        "demo_dep-1.0.dist-info/RECORD": (
            "demo_dep/__init__.py,,\n"
            "demo_dep-1.0.dist-info/METADATA,,\n"
            "demo_dep-1.0.dist-info/WHEEL,,\n"
            "demo_dep-1.0.dist-info/RECORD,,\n"
        ),
    }
    with zipfile.ZipFile(wheel, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    if corrupt:
        wheel.write_bytes(b"not a wheel")
    return wheel


def test_bundled_wheel_is_installed_offline_into_the_plugin_venv(tmp_path):
    package = tmp_path / "package"
    (package / "plugin").mkdir(parents=True)
    _build_wheel(package / "wheels")

    site_packages = ensure_plugin_environment(package, tmp_path / "data")

    assert site_packages, "venv site-packages should be returned"
    interpreter = next(
        path for path in (tmp_path / "data" / "venv").rglob("python*")
        if path.is_file() and path.parent.name in {"bin", "Scripts"}
    )
    completed = subprocess.run(
        [str(interpreter), "-c", "import demo_dep; print(demo_dep.MAGIC)"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "from-wheel"


def test_a_broken_wheel_fails_install_instead_of_running_a_half_environment(tmp_path):
    package = tmp_path / "package"
    (package / "plugin").mkdir(parents=True)
    _build_wheel(package / "wheels", corrupt=True)

    with pytest.raises(PluginEnvironmentError):
        ensure_plugin_environment(package, tmp_path / "data")


def test_frozen_environment_skips_venv_without_wheels_and_extracts_pure_wheels(monkeypatch, tmp_path):
    import sys
    import venv

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(
        venv.EnvBuilder,
        "create",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("venv must not run in frozen mode")),
    )

    plain_package = tmp_path / "plain_pkg"
    (plain_package / "plugin").mkdir(parents=True)
    assert ensure_plugin_environment(plain_package, tmp_path / "plain_data") == ()

    wheel_package = tmp_path / "wheel_pkg"
    (wheel_package / "plugin").mkdir(parents=True)
    _build_wheel(wheel_package / "wheels")
    sites = ensure_plugin_environment(wheel_package, tmp_path / "wheel_data")
    assert len(sites) == 1
    assert (sites[0] / "demo_dep" / "__init__.py").is_file()

    bad_package = tmp_path / "bad_pkg"
    (bad_package / "plugin").mkdir(parents=True)
    _build_wheel(bad_package / "wheels", corrupt=True)
    with pytest.raises(PluginEnvironmentError):
        ensure_plugin_environment(bad_package, tmp_path / "bad_data")
