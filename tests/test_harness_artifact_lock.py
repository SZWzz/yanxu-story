"""独立 Harness 发行物的锁定门：运行/构建/容器只能用同一个已验收 wheel。

计划 §6 要求「部署锁定确切版本与制品哈希，不能只靠 `>=0.1.0a1`」，而真正决定装到哪个
harness 的地方有四类：Python 依赖声明、Dockerfile、CI、`scripts/build_harness_wheel.py`
的打包源。只改其中一处，另一条构建路径就会静默回到项目内旧源码（`packages/agent-harness`），
装出来的运行时和作者机器上的不是同一份 —— 所以这里四类各钉一条。

digest 与制品分居两棵树：pin 在 `scripts/harness_artifact_pins.py`，wheel 在
`vendor/harness/`。只改 wheel 或只改 pin 都会红，两边一起改才自证。
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
import sys
from pathlib import Path

from child_process import run_python_child

REPO_ROOT = Path(__file__).resolve().parents[1]
VENDOR_DIR = REPO_ROOT / "vendor" / "harness"
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_harness_wheel.py"
PINS_PATH = REPO_ROOT / "scripts" / "harness_artifact_pins.py"
DOCKERFILE = REPO_ROOT / "Dockerfile"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "quality.yml"
PYPROJECT = REPO_ROOT / "pyproject.toml"
REQUIREMENTS = REPO_ROOT / "requirements.txt"


def _load_pins():
    spec = importlib.util.spec_from_file_location("harness_artifact_pins_under_test", PINS_PATH)
    assert spec and spec.loader, f"无法载入 {PINS_PATH}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_vendored_wheel_matches_the_pinned_digest() -> None:
    """仓库里的 wheel 必须与 pin 逐字节一致，并且版本名自洽。"""
    pins = _load_pins()
    wheel = VENDOR_DIR / pins.HARNESS_WHEEL_FILENAME
    assert wheel.is_file(), (
        f"{wheel.relative_to(REPO_ROOT)} 不存在；发行物必须随仓库提供，"
        "否则干净检出与 CI 只能回去现场打包 packages/agent-harness"
    )
    assert _sha256(wheel) == pins.HARNESS_WHEEL_SHA256, "vendor/harness 里的 wheel 与 pin 不一致"
    assert f"-{pins.HARNESS_VERSION}-" in wheel.name, "wheel 文件名里的版本与 pin 不一致"


def test_the_staging_entry_point_verifies_and_stages_the_vendored_artifact(tmp_path: Path) -> None:
    """唯一的安装入口：先按 pin 校验，再把同一份 wheel 放进 wheelhouse。"""
    pins = _load_pins()
    verified = run_python_child([str(BUILD_SCRIPT), "--verify"])
    assert verified.returncode == 0, verified.stdout + verified.stderr
    assert pins.HARNESS_WHEEL_SHA256 in verified.stdout, (
        "校验模式要把实际 sha256 打出来，作者才能把它和发行报告对上"
    )

    staged = run_python_child([str(BUILD_SCRIPT), "--dest", str(tmp_path)])
    assert staged.returncode == 0, staged.stdout + staged.stderr
    produced = tmp_path / pins.HARNESS_WHEEL_FILENAME
    assert produced.is_file(), f"没有把 wheel 放进 {tmp_path}"
    assert _sha256(produced) == pins.HARNESS_WHEEL_SHA256, "放入 wheelhouse 的不是被校验的那一份"


def test_python_dependency_declarations_pin_the_exact_version() -> None:
    """`>=0.1.0a1` 这类宽范围在本地候选上等于没有锁：解析依赖时可能装到别的版本。"""
    pins = _load_pins()
    expected = f"yanxu-harness=={pins.HARNESS_VERSION}"

    pyproject = PYPROJECT.read_text(encoding="utf-8")
    assert expected in pyproject, f"pyproject.toml 里没有钉死的 {expected}"
    assert not re.search(r'"yanxu-harness>=[^"]*"', pyproject), "pyproject.toml 仍留着宽范围 harness 依赖"

    requirements = REQUIREMENTS.read_text(encoding="utf-8")
    assert expected in requirements, f"requirements.txt 里没有钉死的 {expected}"
    assert not re.search(r"^yanxu-harness>=.*$", requirements, flags=re.MULTILINE), (
        "requirements.txt 仍留着宽范围 harness 依赖"
    )


def test_no_build_path_still_packs_the_in_tree_copy() -> None:
    """旧源码目录只能作为冻结历史：Docker、CI 和打包脚本都不许再从它构建。"""
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    assert "packages/agent-harness" not in dockerfile, "Dockerfile 仍 COPY 项目内旧源码"
    assert "vendor/harness" in dockerfile, "Dockerfile 没有使用随仓库提供的发行物目录"

    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "packages/agent-harness" not in workflow, "CI 仍从项目内旧源码构建 harness"

    script = BUILD_SCRIPT.read_text(encoding="utf-8")
    assert "pip wheel" not in script, "打包脚本仍在现场构建 wheel"
    assert "\"packages\"" not in script and "'packages'" not in script, (
        "打包脚本仍以项目内 packages/ 目录为源"
    )
    assert "harness_artifact_pins" in script, "打包脚本没有引用 digest pin"

    # 项目内旧包仍在原地（迁移期作冻结历史/对照），但不再是构建来源。
    assert (REPO_ROOT / "packages" / "agent-harness" / "pyproject.toml").is_file()


def test_the_imported_package_comes_from_the_installed_artifact() -> None:
    """运行时的 `yanxu_harness` 必须是被安装的那一份，而不是项目内源码目录。"""
    pins = _load_pins()
    import yanxu_harness

    assert yanxu_harness.__version__ == pins.HARNESS_VERSION, (
        f"跑起来的 harness 是 {yanxu_harness.__version__}，pin 的是 {pins.HARNESS_VERSION}"
    )
    resolved = Path(yanxu_harness.__file__).resolve()
    in_tree = (REPO_ROOT / "packages" / "agent-harness" / "src").resolve()
    assert in_tree not in resolved.parents, f"导入解析到了项目内旧源码：{resolved}"


def test_the_vendored_directory_carries_only_the_locked_artifact_and_provenance() -> None:
    """发行目录只放这一份已验收制品和它的来源材料，防止以后混入别的版本。"""
    pins = _load_pins()
    entries = sorted(path.name for path in VENDOR_DIR.iterdir()) if VENDOR_DIR.is_dir() else []
    assert entries, "vendor/harness/ 不存在或为空"
    wheels = [name for name in entries if name.endswith(".whl")]
    assert wheels == [pins.HARNESS_WHEEL_FILENAME], f"发行目录里有非本版本的 wheel：{wheels}"
    assert "PROVENANCE.md" in entries, "发行目录缺来源说明"
    assert "SHA256SUMS" in entries, "发行目录缺完整性清单"
