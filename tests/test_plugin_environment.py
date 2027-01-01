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


def test_no_wheels_needs_no_venv_even_in_a_source_checkout(monkeypatch, tmp_path):
    import venv

    package = tmp_path / "no_wheels"
    package.mkdir()
    monkeypatch.setattr(venv.EnvBuilder, "create", lambda *_: pytest.fail("no dependencies"))
    assert ensure_plugin_environment(package, tmp_path / "private") == ()
    assert not (tmp_path / "private").exists()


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


def test_windows_pip_install_passes_create_no_window(monkeypatch, tmp_path):
    from types import SimpleNamespace

    import backend.plugin_environment as plugin_env

    package = tmp_path / "pkg"
    (package / "plugin").mkdir(parents=True)
    _build_wheel(package / "wheels")
    data_dir = tmp_path / "data"
    fake_python = data_dir / "venv" / "Scripts" / "python.exe"
    fake_python.parent.mkdir(parents=True)
    fake_python.write_text("", encoding="utf-8")

    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    # Keep pathlib and path_safety on the host platform for real filesystem checks.
    windows_os = SimpleNamespace(name="nt", environ=plugin_env.os.environ, devnull=plugin_env.os.devnull)
    monkeypatch.setattr(plugin_env, "os", windows_os)
    monkeypatch.setattr(plugin_env.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(plugin_env.subprocess, "run", fake_run)

    plugin_env.ensure_plugin_environment(package, data_dir)
    assert captured["kwargs"].get("creationflags") == 0x08000000
    assert captured["command"][1:4] == ["-I", "-m", "pip"]
    assert captured["kwargs"]["cwd"] != str(package)


@pytest.mark.parametrize("frozen", [False, True])
@pytest.mark.parametrize("member", [
    "any/readme:extra", "foo/nul", "lib/site.pth", "any/dup/", "sitecustomize.py",
])
def test_invalid_wheels_are_rejected_before_any_installation(
    tmp_path, monkeypatch, frozen, member,
):
    import sys
    import venv

    package = tmp_path / "package"
    wheel = _build_wheel(package / "wheels")
    with zipfile.ZipFile(wheel, "a") as archive:
        if member == "any/dup/":
            archive.writestr("any/dup/name", b"value")
            archive.writestr("any/dup/NAME", b"value")
        else:
            archive.writestr(member, b"value")
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    monkeypatch.setattr(venv.EnvBuilder, "create", lambda *_: pytest.fail("invalid wheel reached venv"))
    data = tmp_path / "data"
    with pytest.raises(PluginEnvironmentError):
        ensure_plugin_environment(package, data)
    assert not data.exists()


def test_wheel_with_external_dependency_is_rejected_offline(tmp_path, monkeypatch):
    import venv

    package = tmp_path / "package"
    wheel = _build_wheel(package / "wheels")
    with zipfile.ZipFile(wheel) as archive:
        entries = [(name, archive.read(name)) for name in archive.namelist()]
    with zipfile.ZipFile(wheel, "w") as archive:
        for name, content in entries:
            if name.endswith("/METADATA"):
                content += b"Requires-Dist: sample @ https://invalid.example/sample.whl\n"
            archive.writestr(name, content)
    monkeypatch.setattr(venv.EnvBuilder, "create", lambda *_: pytest.fail("unexpected use of pip"))
    with pytest.raises(PluginEnvironmentError, match="离线"):
        ensure_plugin_environment(package, tmp_path / "data")
