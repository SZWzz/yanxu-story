"""Portable Linux builds must pass the same nonempty-artifact gate as installers."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml


@pytest.mark.parametrize(("arch", "machine"), [("arm64", "arm64"), ("x64", "x86_64")])
def test_macos_ci_accepts_the_native_python_machine_name(tmp_path, monkeypatch, arch, machine):
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load((root / ".github/workflows/desktop-installers.yml").read_text(encoding="utf-8"))
    step = next(step for step in workflow["jobs"]["macos"]["steps"] if step.get("name") == "Build the frozen sidecar")
    # Execute the actual verification heredoc against a representative build layout.
    inline = step["run"].split("python - <<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
    sidecar = tmp_path / "desktop/resources/sidecar"
    (sidecar / "_internal/frontend/dist").mkdir(parents=True)
    (sidecar / "_internal/frontend/dist/index.html").write_text("built", encoding="utf-8")
    import json

    (sidecar / "build-info.json").write_text(json.dumps({"machine": machine, "python": "3.12"}), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    exec(compile(inline.replace("${{ matrix.arch }}", arch), "<macos-build-verification>", "exec"), {})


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
