"""H60-01：把唯一发行物换成正式 `0.6.0a1`，并且四处声明仍指同一份字节。

这一格管的是**换包本身**，不管新能力有没有接上：

* `scripts/harness_artifact_pins.py` 与 `vendor/harness/` 的字节是官方 PyPI 上那一份
  （版本、文件名、wheel/sdist 摘要、来源提交）；
* 依赖声明（`requirements.txt`、`pyproject.toml` 基础与 `[mcp]` extra、`requirements-mcp.txt`、
  `requirements-mcp.lock`）同版同 digest，基础安装不因换包多装 SDK；
* 运行时守卫的版本常量跟上，并且守卫核对的模块/符号在装好的 0.6.0a1 里都在；
* 发行目录里只剩这一份 wheel（旧的 0.3.0a1 制品不许留在原地冒充历史）。

断言写死正式发行事实（而不是"pin 与别处相等"）：两边一起改成错的也能自证绿，
是 0.3.0a1 之前那版守卫留下的教训。
"""

from __future__ import annotations

import hashlib
import importlib.metadata as metadata
import importlib.util
import json
import re
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VENDOR = REPO / "vendor" / "harness"
PINS_PATH = REPO / "scripts" / "harness_artifact_pins.py"

#: 正式发行事实（PyPI 元数据 2026-12-14，来源提交 `c6f8dca`，见方案 §1）。
VERSION = "0.6.0a1"
WHEEL = "yanxu_harness-0.6.0a1-py3-none-any.whl"
WHEEL_SHA256 = "2e62d146c5c0e5033b169a86da2be5a3c3f01604cd06a0ed470ad21bbb978a25"
WHEEL_BYTES = 778802
SDIST_SHA256 = "d04904c0ca8a1dc6afdfe76404cd7a18cd3a221040cf0b8f0bb9bfc2d76e6617"
SOURCE_COMMIT = "62ecf79500856156fb0dc6c119679e33ff14f48f"


def _load_pins():
    spec = importlib.util.spec_from_file_location("harness_artifact_pins_h60", PINS_PATH)
    assert spec and spec.loader, f"无法载入 {PINS_PATH}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_pins_name_the_official_release_bytes() -> None:
    pins = _load_pins()
    assert pins.HARNESS_VERSION == VERSION
    assert pins.HARNESS_WHEEL_FILENAME == WHEEL
    assert pins.HARNESS_WHEEL_SHA256 == WHEEL_SHA256
    assert pins.HARNESS_SOURCE_COMMIT == SOURCE_COMMIT
    assert pins.HARNESS_REQUIREMENT == f"yanxu-harness=={VERSION}"


def test_the_vendored_wheel_is_that_exact_file() -> None:
    wheel = VENDOR / WHEEL
    assert wheel.is_file(), f"{wheel} 缺失：正式制品必须随仓库提供"
    assert wheel.stat().st_size == WHEEL_BYTES
    assert _sha256(wheel) == WHEEL_SHA256
    others = sorted(p.name for p in VENDOR.iterdir() if p.suffix == ".whl")
    assert others == [WHEEL], f"发行目录里还留着别的 wheel：{others}"


def test_the_provenance_material_agrees_with_the_bytes() -> None:
    source = json.loads((VENDOR / "source.json").read_text(encoding="utf-8"))
    assert source["version"] == VERSION
    assert source["source_commit"] == SOURCE_COMMIT
    assert source["artifacts"][WHEEL]["sha256"] == WHEEL_SHA256
    assert source["artifacts"][WHEEL]["bytes"] == WHEEL_BYTES
    sdist = f"yanxu_harness-{VERSION}.tar.gz"
    assert source["artifacts"][sdist]["sha256"] == SDIST_SHA256

    sums = (VENDOR / "SHA256SUMS").read_text(encoding="utf-8")
    assert f"{WHEEL_SHA256}  {WHEEL}" in sums
    provenance = (VENDOR / "PROVENANCE.md").read_text(encoding="utf-8")
    assert VERSION in provenance and WHEEL_SHA256 in provenance and SOURCE_COMMIT in provenance


def test_dependency_declarations_all_pin_the_same_release() -> None:
    expected = f"yanxu-harness=={VERSION}"
    extra = f"yanxu-harness[mcp]=={VERSION}"

    requirements = (REPO / "requirements.txt").read_text(encoding="utf-8")
    assert expected in requirements

    project = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert f'"{expected}"' in project, "pyproject 基础依赖没有钉死新版本"
    assert f'"{extra}"' in project, "pyproject 的 [mcp] extra 没有钉死新版本"
    assert 'yanxu-harness==0.3.0a1' not in project

    requirements_mcp = (REPO / "requirements-mcp.txt").read_text(encoding="utf-8")
    assert extra in requirements_mcp

    lock = (REPO / "requirements-mcp.lock").read_text(encoding="utf-8")
    line = next((ln for ln in lock.splitlines() if ln.startswith("yanxu-harness==")), None)
    assert line is not None, "MCP hash lock 里没有 yanxu-harness"
    assert line.startswith(f"yanxu-harness=={VERSION} "), line
    assert f"--hash=sha256:{WHEEL_SHA256}" in line
    assert "mcp==2.3.0" in lock, "extra 的 SDK 版本要与新 wheel 的 METADATA 一致"


def test_the_wheel_keeps_the_base_install_sdk_free() -> None:
    """基础安装不带任何无条件运行时依赖：pydantic/yaml/mcp 都是 extra。"""

    wheel = VENDOR / WHEEL
    with zipfile.ZipFile(wheel) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
        text = archive.read(name).decode("utf-8")
    requires = [line.split(": ", 1)[1] for line in text.splitlines() if line.startswith("Requires-Dist: ")]
    unconditional = [item for item in requires if "extra == " not in item]
    assert unconditional == [], f"基础安装多了无条件依赖：{unconditional}"
    assert any(item.startswith("mcp==2.3.0") and 'extra == "mcp"' in item for item in requires)
    assert 'Provides-Extra: mcp' in text


def test_the_running_harness_is_the_new_release_from_site_packages() -> None:
    pins = _load_pins()

    assert metadata.version("yanxu-harness") == VERSION, "项目 venv 里装的还不是 0.6.0a1"
    import yanxu_harness

    assert yanxu_harness.__version__ == VERSION
    resolved = Path(yanxu_harness.__file__).resolve()
    assert "site-packages" in resolved.parts, f"导入解析到了非安装来源：{resolved}"
    assert (REPO / "packages" / "agent-harness" / "src").resolve() not in resolved.parents
    assert pins.HARNESS_VERSION == yanxu_harness.__version__


def test_the_runtime_guard_covers_the_new_release() -> None:
    from backend.agent_runtime import harness_runtime as guard

    pins = _load_pins()
    assert guard.HARNESS_REQUIRED_VERSION == VERSION == pins.HARNESS_VERSION

    for module_name in guard.HARNESS_IMPORT_MODULES:
        importlib.import_module(module_name)
    for module_name, attribute in guard.HARNESS_REQUIRED_SYMBOLS:
        module = importlib.import_module(module_name)
        assert hasattr(module, attribute), f"{module_name}:{attribute} 在 0.6.0a1 里不见了"

    guard.verify_harness_runtime.cache_clear()
    facts = guard.verify_harness_runtime()
    assert facts["installed_version"] == VERSION


def test_no_declaration_still_points_at_the_old_release() -> None:
    """换包之后旧版本号不许留在会生效的声明里（注释/历史文档保留原数字）。

    判据是“声明”而不是“文本”：
    `==0.3.0a1`（依赖）与 `HARNESS_VERSION = "0.3.0a1"`（pin/守卫）才是会决定装哪一份的写法，
    而 pin 模块/docstring 里提到历史版本属于归属记录，不该被这条门当成漂移。
    """

    declarations = [
        REPO / "requirements.txt",
        REPO / "requirements-mcp.txt",
        REPO / "requirements-mcp.lock",
        REPO / "pyproject.toml",
    ]
    for path in declarations:
        text = path.read_text(encoding="utf-8")
        assert "==0.3.0a1" not in text, f"{path.relative_to(REPO)} 仍声明旧版本"
        assert "==0.5.0a1" not in text, f"{path.relative_to(REPO)} 仍声明上一版发行物"

    constants = [
        REPO / "scripts" / "harness_artifact_pins.py",
        REPO / "backend" / "agent_runtime" / "harness_runtime.py",
    ]
    for path in constants:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r'(?:HARNESS_VERSION|HARNESS_REQUIRED_VERSION)\s*=\s*"0\.3\.0a1"', text), (
            f"{path.relative_to(REPO)} 的版本常量还指向旧发行物"
        )
        assert not re.search(r'(?:HARNESS_VERSION|HARNESS_REQUIRED_VERSION)\s*=\s*"0\.5\.0a1"', text), (
            f"{path.relative_to(REPO)} 的版本常量仍停在上一版发行物"
        )
        assert re.search(r'(?:HARNESS_VERSION|HARNESS_REQUIRED_VERSION)\s*=\s*"0\.6\.0a1"', text), (
            f"{path.relative_to(REPO)} 没有把版本常量抬到 0.6.0a1"
        )
