"""许可姿势：产品是专有的，第三方 notice 不许被顺手删掉。

2026-12-02 作者裁定：本仓库不公开，许可从 MIT 改为专有。这条守卫钉的是
「别人（包括以后的 agent）不要把 MIT 改回去」，不是钉某个具体商用条款 ——
条款怎么改都行，但不能重新变成开源、也不能把第三方声明删掉。
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _project() -> dict:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)["project"]


def test_project_license_is_proprietary_and_not_osi_approved() -> None:
    project = _project()
    declared = str(project["license"]["text"]).lower()
    assert "proprietary" in declared or "专有" in declared, declared
    classifiers = project["classifiers"]
    assert not any("MIT" in item for item in classifiers), classifiers
    assert not any("OSI Approved" in item for item in classifiers), classifiers


def test_root_license_grants_nothing_by_default() -> None:
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "保留所有权利" in text or "All rights reserved" in text
    assert "专有" in text or "proprietary" in text.lower()


def test_javascript_packages_are_unlicensed_for_reuse() -> None:
    for relative in ("frontend/package.json", "desktop/package.json"):
        package = json.loads((ROOT / relative).read_text(encoding="utf-8"))
        assert package["license"] == "UNLICENSED", relative


def test_third_party_notices_survive_the_license_change() -> None:
    licenses = ROOT / "docs" / "licenses"
    assert licenses.is_dir()
    assert at_least_one_notice(licenses)
    assert (ROOT / "vendor" / "harness" / "THIRD_PARTY_NOTICES.md").is_file()


def at_least_one_notice(directory: Path) -> bool:
    return any(path.is_file() for path in directory.iterdir())
