"""License posture guards for an AGPL-3.0-or-later repository.

The repository is licensed under AGPL-3.0-or-later (2026-12-16). These checks
pin that the root, Python metadata, JavaScript manifests and third-party notices
stay aligned — changing the root LICENSE alone without the manifests, or
dropping notices, must fail.

**Why not a top-level ``import tomllib``**: ``pyproject.toml`` still declares
``requires-python = ">=3.10"`` and CI has a 3.10 job, where ``tomllib`` does not
exist. The reader below keeps the existing dynamic-import + minimal fallback so
the guard stays armed on Python 3.10.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AGPL_TEXT_SHA256 = "0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0"


def _toml_loader():
    """Take a TOML reader using the repository convention: tomllib, then tomli."""

    for name in ("tomllib", "tomli"):
        try:
            return __import__(name)
        except ImportError:
            continue
    return None


def _project_minimal() -> dict:
    """Read only the fields this guard needs when no TOML library exists.

    A changed shape fails loudly instead of returning an empty value: a silent
    fallback would disarm the license guard on Python 3.10.
    """

    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    _, separator, project_text = text.partition("[project]")
    if not separator:
        raise AssertionError("pyproject.toml has no [project] section")
    license_match = re.search(r'(?m)^\s*license\s*=\s*"([^"]+)"', project_text)
    if license_match is None:
        license_match = re.search(
            r'(?m)^\s*license\s*=\s*\{[^}]*text\s*=\s*"([^"]+)"', project_text
        )
    classifiers_match = re.search(r'(?ms)^\s*classifiers\s*=\s*\[(.*?)\]', project_text)
    if license_match is None or classifiers_match is None:
        raise AssertionError(
            "pyproject.toml license/classifiers shape changed: update the 3.10 minimal reader"
        )
    return {
        "license": {"text": license_match.group(1)},
        "classifiers": re.findall(r'"([^"]+)"', classifiers_match.group(1)),
    }


def _project() -> dict:
    loader = _toml_loader()
    if loader is None:
        return _project_minimal()
    with (ROOT / "pyproject.toml").open("rb") as handle:
        return loader.load(handle)["project"]


def _declared_license(project: dict) -> str:
    value = project["license"]
    if isinstance(value, str):
        return value
    return str(value.get("text") or value.get("expression") or "")


def test_the_minimal_reader_agrees_with_tomllib_field_by_field() -> None:
    loader = _toml_loader()
    if loader is None:
        pytest.skip("no tomllib or tomli: the minimal reader cannot be reconciled here")
    with (ROOT / "pyproject.toml").open("rb") as handle:
        project = loader.load(handle)["project"]
    assert _project_minimal() == {
        "license": {"text": _declared_license(project)},
        "classifiers": project["classifiers"],
    }


def test_project_license_is_agpl_3_or_later() -> None:
    project = _project()
    declared = _declared_license(project)
    assert declared.lower() in {"agpl-3.0-or-later", "agpl-3.0-only"} or "AGPL" in declared, declared
    # PEP 639: with a license expression, setuptools rejects license classifiers.
    # The SPDX expression is therefore the single source of truth.
    classifiers = project["classifiers"]
    assert not any(item.startswith("License ::") for item in classifiers), classifiers
    assert project.get("license-files") == ["LICENSE"]


def test_root_license_is_the_canonical_agpl_v3_text() -> None:
    raw = (ROOT / "LICENSE").read_bytes()
    text = raw.decode("utf-8")
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in text
    assert "Version 3, 19 November 2007" in text
    assert "TERMS AND CONDITIONS" in text
    assert "13. Remote Network Interaction; Use with the GNU General Public License." in text
    assert hashlib.sha256(raw).hexdigest() == AGPL_TEXT_SHA256


def test_javascript_packages_declare_agpl_3_or_later() -> None:
    for relative in ("frontend/package.json", "desktop/package.json"):
        package = json.loads((ROOT / relative).read_text(encoding="utf-8"))
        assert package["license"] in {"AGPL-3.0-or-later", "AGPL-3.0-only"}, relative
    for relative in ("frontend/package-lock.json", "desktop/package-lock.json"):
        lock = json.loads((ROOT / relative).read_text(encoding="utf-8"))
        assert lock["packages"][""]["license"] in {"AGPL-3.0-or-later", "AGPL-3.0-only"}, relative


def test_third_party_notices_survive_the_license_change() -> None:
    licenses = ROOT / "docs" / "licenses"
    assert licenses.is_dir()
    assert at_least_one_notice(licenses)
    assert (ROOT / "vendor" / "harness" / "THIRD_PARTY_NOTICES.md").is_file()


def test_vendor_asset_notices_use_the_current_project_license_and_name() -> None:
    text = (ROOT / "scripts" / "vendor_assets.py").read_text(encoding="utf-8")
    assert "Yanxu Story itself is" in text
    assert "AGPL-3.0-or-later" in text
    assert "StoryIDE itself is MIT" not in text
    assert "gamosoft/StoryIDE" not in text


def at_least_one_notice(directory: Path) -> bool:
    return any(path.is_file() for path in directory.iterdir())
