"""许可姿势：产品是专有的，第三方 notice 不许被顺手删掉。

2026-12-02 作者裁定：本仓库不公开，许可从 MIT 改为专有。这条守卫钉的是
「别人（包括以后的 agent）不要把 MIT 改回去」，不是钉某个具体商用条款 ——
条款怎么改都行，但不能重新变成开源、也不能把第三方声明删掉。

**为什么读 pyproject 不用顶层 `import tomllib`**：`pyproject.toml` 的
`requires-python` 下界是 3.10，而 `tomllib` 3.11 才进标准库；CI 有 3.10 job。
`tests/test_agent_core_boundaries.py#test_no_unguarded_tomllib_import_left_in_the_repo`
就是为这件事立的，2026-12-02 新加的这份许可守卫撞上了它。这里沿用仓库既有的
「动态取模块 + 最小解析」写法：3.11+ 用 `tomllib`，3.10 用手写读法读本文件
真正用到的两个字段，并另有一条判据在 3.11+ 上对账两侧结果。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _toml_loader():
    """按仓库既有口径取一个 TOML 读取器：先 tomllib，再 tomli，都没有就 None。"""

    for name in ("tomllib", "tomli"):
        try:
            return __import__(name)
        except ImportError:
            continue
    return None


def _project_minimal() -> dict:
    """3.10 上没有 TOML 读取器时的最小读法：只认本文件用到的两个字段。

    形状变了就**直接失败**，不静默返回空 —— 那会让"许可还是专有的"这条判据
    在 3.10 上失去牙。
    """

    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    _, separator, project_text = text.partition("[project]")
    if not separator:
        raise AssertionError("pyproject.toml 没有 [project] 段")
    license_match = re.search(
        r'(?m)^\s*license\s*=\s*\{[^}]*text\s*=\s*"([^"]+)"', project_text
    )
    classifiers_match = re.search(r'(?ms)^\s*classifiers\s*=\s*\[(.*?)\]', project_text)
    if license_match is None or classifiers_match is None:
        raise AssertionError(
            "pyproject.toml 的 license/classifiers 形状变了：3.10 最小解析要跟着改"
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


def test_the_minimal_reader_agrees_with_tomllib_field_by_field() -> None:
    """3.10 的兜底读法不许与真解析器漂移（没有 tomllib 的机器上这一格无从对账）。"""

    loader = _toml_loader()
    if loader is None:
        pytest.skip("这台机器既没有 tomllib 也没有 tomli：最小读法无从对账")
    with (ROOT / "pyproject.toml").open("rb") as handle:
        project = loader.load(handle)["project"]
    assert _project_minimal() == {
        "license": {"text": project["license"]["text"]},
        "classifiers": project["classifiers"],
    }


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
