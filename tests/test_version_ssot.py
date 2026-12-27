"""Single-source-of-truth (SSOT) guard for the repository version."""

from __future__ import annotations

import json
import re
from pathlib import Path

from tests.child_process import run_python_child

ROOT = Path(__file__).resolve().parents[1]


def _pep440_to_npm_prerelease(version: str) -> str:
    """Convert PEP 440 prerelease (e.g. 0.6.4a1) to npm semver (0.6.4-a1)."""
    match = re.fullmatch(r"(\d+\.\d+\.\d+)([ab]|rc)(\d+)", version)
    if match:
        return f"{match.group(1)}-{match.group(2)}{match.group(3)}"
    if re.fullmatch(r"\d+\.\d+\.\d+", version):
        return version
    raise AssertionError(f"Unsupported VERSION format: {version!r}")


def test_bump_version_check_passes_and_matches_all_manifests():
    script = ROOT / "scripts" / "bump_version.py"
    assert script.is_file(), "scripts/bump_version.py must exist"
    result = run_python_child([str(script), "--check"], cwd=ROOT)
    assert result.returncode == 0, f"stdout={result.stdout}\nstderr={result.stderr}"

    pep_version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    npm_version = _pep440_to_npm_prerelease(pep_version)
    assert re.fullmatch(r"\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?", pep_version), (
        f"VERSION must follow PEP 440 release/prerelease format, got {pep_version!r}"
    )

    for rel in (
        "desktop/package.json",
        "frontend/package.json",
    ):
        pkg = json.loads((ROOT / rel).read_text(encoding="utf-8"))
        assert pkg["version"] == npm_version, f"{rel} has {pkg['version']!r}, expected {npm_version!r}"

    for rel in (
        "desktop/package-lock.json",
        "frontend/package-lock.json",
    ):
        lock = json.loads((ROOT / rel).read_text(encoding="utf-8"))
        assert lock["version"] == npm_version, f"{rel} top version mismatch"
        assert lock["packages"][""]["version"] == npm_version, f"{rel} root package version mismatch"


def test_desktop_workflow_and_lifecycle_test_do_not_hardcode_old_version():
    workflow = (ROOT / ".github" / "workflows" / "desktop-installers.yml").read_text(encoding="utf-8")
    assert "0.6.3a2" not in workflow, "desktop-installers.yml still hardcodes 0.6.3a2"
    assert "0.6.4a1" not in workflow, "desktop-installers.yml should read VERSION dynamically instead of hardcoding"
    assert "GITHUB_ENV" in workflow, "desktop-installers.yml should export resolved version via GITHUB_ENV"

    lifecycle_test = (ROOT / "desktop" / "test" / "main-lifecycle.test.js").read_text(encoding="utf-8")
    assert "0.6.3-a2" not in lifecycle_test, "main-lifecycle.test.js still hardcodes 0.6.3-a2"
    assert "package.json" in lifecycle_test, "main-lifecycle.test.js should read version from desktop/package.json"


def test_bump_version_check_detects_drift(tmp_path):
    """Running --check against a drifted copy must exit 1."""
    script = ROOT / "scripts" / "bump_version.py"
    assert script.is_file(), "scripts/bump_version.py must exist"
    (tmp_path / "VERSION").write_text("0.6.4a1\n", encoding="utf-8")
    for name in ("desktop", "frontend"):
        d = tmp_path / name
        d.mkdir()
        (d / "package.json").write_text(json.dumps({"name": name, "version": "0.6.3-a2"}), encoding="utf-8")
        (d / "package-lock.json").write_text(
            json.dumps({"name": name, "version": "0.6.4-a1", "packages": {"": {"version": "0.6.4-a1"}}}),
            encoding="utf-8",
        )
    result = run_python_child([str(script), "--root", str(tmp_path), "--check"], cwd=ROOT)
    assert result.returncode == 1
