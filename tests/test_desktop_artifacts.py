"""Portable Linux builds must pass the same nonempty-artifact gate as installers."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_windows_smoke_finds_the_frozen_exe_before_checking_its_resources(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "desktop/scripts/smoke-sidecar.py"
    spec = importlib.util.spec_from_file_location("desktop_sidecar_smoke", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / "yanxu-sidecar.exe").write_bytes(b"MZ")
    monkeypatch.setattr(module, "DEFAULT_SIDECAR", tmp_path)
    monkeypatch.setattr(module, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr("sys.argv", [str(script)])
    with pytest.raises(SystemExit, match="frontend build missing"):
        module.main()


def test_linux_verifier_requires_the_requested_architecture(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "desktop/scripts/verify-artifacts.py"
    spec = importlib.util.spec_from_file_location("desktop_artifact_verifier", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "MAKE_ROOT", tmp_path / "make")
    archive = module.MAKE_ROOT / "zip/linux/arm64/Yanxu Story-linux-arm64.zip"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"wrong architecture")
    monkeypatch.setattr("sys.argv", [str(script), "--platform", "linux", "--arch", "x64"])
    assert module.main() == 1
    archive = module.MAKE_ROOT / "zip/linux/x64/Yanxu Story-linux-x64.zip"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"portable build")
    assert module.main() == 0
