"""冻结参考样本的**离线**完整性门。

作者 2026-10-14 的维护政策要求：构建、运行和发布验证都不得要求 pi checkout、npm 包或上游网络。
所以「参考样本没被悄悄改过」这件事必须只靠仓库内材料判定，而唯一能当证据的写法是
**pin 与样本分居两棵树**：pin 在 `scripts/p01_reference_pins.py`，样本在
`docs/reference/pi-0.86.1/`。把 digest 只写在样本旁边的 `MANIFEST.md` 里，改一份样本再顺手改清单，
两边一起变，自证永远绿。

这个文件把那条规则本身也测了（`test_the_pin_lives_outside_the_tree_it_verifies`），
并且证明离线路径**真的不碰** git/网络（把 `subprocess.run` 换成会炸的替身，CLI 仍须退出 0）。
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
import shutil
import sys
from pathlib import Path

import pytest

from child_process import run_python_child

REPO_ROOT = Path(__file__).resolve().parents[1]
REFERENCE_ROOT = REPO_ROOT / "docs" / "reference" / "pi-0.86.1"
PINS_PATH = REPO_ROOT / "scripts" / "p01_reference_pins.py"
VENDOR_SCRIPT = REPO_ROOT / "scripts" / "p01_vendor_reference.py"


def _load(module_path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, module_path)
    assert spec and spec.loader, f"无法载入 {module_path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


PINS = _load(PINS_PATH, "p01_reference_pins_under_test")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- 离线校验本身 -----------------------------------------------------------


def test_the_pinned_table_matches_the_vendored_samples() -> None:
    assert PINS.verify_offline(REFERENCE_ROOT) == []


def test_the_pin_lives_outside_the_tree_it_verifies() -> None:
    """规则本身也要有牙：pin 和样本不能同树。"""
    assert REFERENCE_ROOT not in PINS_PATH.parents
    assert REFERENCE_ROOT not in PINS_PATH.resolve().parents
    assert PINS_PATH.parent == REPO_ROOT / "scripts"


def test_every_pinned_file_exists_and_nothing_else_does() -> None:
    pinned = set(PINS.PINNED_SHA256)
    found = {
        path.relative_to(REFERENCE_ROOT).as_posix()
        for path in REFERENCE_ROOT.rglob("*")
        if path.is_file() and path.name != "MANIFEST.md"
    }
    assert found == pinned, f"样本与 pin 不一致：多 {sorted(found - pinned)} / 少 {sorted(pinned - found)}"


def test_the_manifest_agrees_with_the_pin() -> None:
    """清单可以被改，但它必须与 pin 说同一件事 —— 否则「改了样本没改清单」没人看得见。"""
    manifest = (REFERENCE_ROOT / "MANIFEST.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\|\s*`([^`]+)`\s*\|\s*\d+\s*\|\s*\d+\s*\|\s*`([0-9a-f]{64})`\s*\|$", manifest, re.MULTILINE)
    assert rows, "MANIFEST.md 里没有可解析的清单行"
    # 清单里的路径是**上游路径**（`packages/agent/...`），pin 的键是样本在参考目录里的路径
    # （`upstream/packages/...`）：两种写法说的是同一批文件，归一化后再比。
    declared = {
        (path if path == "LICENSE" else f"upstream/{path}"): digest for path, digest in rows
    }
    assert declared == dict(PINS.PINNED_SHA256), (
        "MANIFEST.md 与 p01_reference_pins.py 说的不是同一批 digest"
    )


def test_the_total_byte_count_is_pinned() -> None:
    total = sum((REFERENCE_ROOT / rel).stat().st_size for rel in PINS.PINNED_SHA256)
    assert total == PINS.PINNED_TOTAL_BYTES


# --- 篡改必须被抓到 ---------------------------------------------------------


def test_a_single_flipped_byte_is_detected(tmp_path: Path) -> None:
    copied = tmp_path / "pi-0.86.1"
    shutil.copytree(REFERENCE_ROOT, copied)
    victim = copied / "upstream/packages/agent/src/types.ts"
    data = bytearray(victim.read_bytes())
    data[len(data) // 2] ^= 0x20  # 翻一个 bit 就够
    victim.write_bytes(bytes(data))

    problems = PINS.verify_offline(copied)
    assert any("types.ts" in problem and "SHA 不符" in problem for problem in problems), problems


def test_a_missing_sample_is_detected(tmp_path: Path) -> None:
    copied = tmp_path / "pi-0.86.1"
    shutil.copytree(REFERENCE_ROOT, copied)
    (copied / "LICENSE").unlink()
    problems = PINS.verify_offline(copied)
    assert any(problem.startswith("LICENSE: 缺失") for problem in problems), problems


def test_an_unregistered_sample_is_detected(tmp_path: Path) -> None:
    copied = tmp_path / "pi-0.86.1"
    shutil.copytree(REFERENCE_ROOT, copied)
    (copied / "upstream" / "extra.ts").write_text("// 凭空多出来的文件", encoding="utf-8")
    problems = PINS.verify_offline(copied)
    assert any("未登记的样本文件" in problem for problem in problems), problems


def test_removing_an_entire_directory_is_detected(tmp_path: Path) -> None:
    copied = tmp_path / "pi-0.86.1"
    shutil.copytree(REFERENCE_ROOT, copied)
    shutil.rmtree(copied / "upstream" / "packages" / "ai")
    problems = PINS.verify_offline(copied)
    assert sum("缺失" in problem for problem in problems) == 4, problems


def test_the_manifest_rewritten_alongside_a_sample_still_fails() -> None:
    """两边一起改也过不了：「pin 在另一棵树」这条规则就是为这一幕准备的。"""
    manifest = (REFERENCE_ROOT / "MANIFEST.md").read_text(encoding="utf-8")
    tampered = manifest.replace(PINS.PINNED_SHA256["LICENSE"], "0" * 64)
    rows = re.findall(r"^\|\s*`([^`]+)`\s*\|\s*\d+\s*\|\s*\d+\s*\|\s*`([0-9a-f]{64})`\s*\|$", tampered, re.MULTILINE)
    normalized = {(path if path == "LICENSE" else f"upstream/{path}"): digest for path, digest in rows}
    assert normalized != dict(PINS.PINNED_SHA256), "清单改了之后必须与 pin 对不上"


# --- CLI：默认离线，溯源是可选审计 ------------------------------------------


def test_the_default_verify_never_runs_git_or_touches_the_network() -> None:
    """把 `subprocess.run` 换成会炸的替身，CLI 仍须退出 0 —— 证明它根本没起子进程。"""
    program = "\n".join(
        [
            "import runpy, subprocess, sys",
            "def _boom(*args, **kwargs):",
            "    raise AssertionError('offline verify spawned a subprocess')",
            "subprocess.run = _boom",
            "subprocess.Popen = _boom",
            "sys.argv = ['p01_vendor_reference.py', '--verify']",
            "runpy.run_path('scripts/p01_vendor_reference.py', run_name='__main__')",
        ]
    )
    result = run_python_child(["-c", program])
    assert result.returncode == 0, f"stdout={result.stdout[-800:]}\nstderr={result.stderr[-800:]}"
    assert "未访问 pi checkout" in result.stdout


def test_the_cli_verify_reports_the_frozen_commit() -> None:
    result = run_python_child([str(VENDOR_SCRIPT), "--verify"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert PINS.UPSTREAM_COMMIT[:8] in result.stdout
    assert str(len(PINS.PINNED_SHA256)) in result.stdout


def test_the_upstream_audit_is_optional_and_says_so_without_a_checkout(tmp_path: Path) -> None:
    missing = tmp_path / "no-such-checkout"
    result = run_python_child([str(VENDOR_SCRIPT), "--verify-upstream", "--upstream", str(missing)])
    assert result.returncode == 2, result.stdout + result.stderr
    assert "可选的历史溯源核对" in result.stdout + result.stderr


def test_the_script_does_not_hard_require_a_checkout_to_import() -> None:
    """导入脚本本身不得因为 pi checkout 不在而失败（它只在校验/落盘时才去看）。"""
    program = "\n".join(
        [
            "import runpy",
            "runpy.run_path('scripts/p01_vendor_reference.py', run_name='not_main')",
            "print('imported')",
        ]
    )
    result = run_python_child(["-c", program])
    assert result.returncode == 0, result.stderr[-800:]
    assert "imported" in result.stdout


@pytest.mark.parametrize("relative", sorted(PINS.PINNED_SHA256))
def test_each_pinned_sample_has_a_plausible_size(relative: str) -> None:
    """一个 0 字节或只剩换行的样本会让「SHA 一致」变得毫无意义。"""
    path = REFERENCE_ROOT / relative
    assert path.stat().st_size > 100, f"{relative} 太小，不像真样本"
    assert _sha256(path) == PINS.PINNED_SHA256[relative]


# --- 上游 checkout 不是运行/构建/发布的前置 ---------------------------------


HISTORICAL_COLLECTORS = (
    "p01_core_closure.py",
    "p01_provider_capabilities.py",
    "p01_reference_manifest.py",
)

#: 生产源码根。历史原文可以躺在 `docs/reference/`，但**不得**成为导入来源。
PRODUCTION_ROOTS = (
    "backend",
    "mcp_server",
    "packages/agent-harness/src",
)


@pytest.mark.parametrize("name", HISTORICAL_COLLECTORS)
def test_a_historical_collector_explains_itself_without_a_checkout(
    tmp_path: Path, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """缺环境要给出可诊断的阻塞信息与「离线门在哪」，而不是一层 traceback。"""
    import inspect

    module = _load(REPO_ROOT / "scripts" / name, f"{name[:-3]}_under_test")
    guard = getattr(module, "_require_checkout", None)
    assert guard is not None, f"{name} 没有环境阻塞守卫"
    kwargs = {"what": "测试"} if "what" in inspect.signature(guard).parameters else {}
    result = guard(tmp_path / "no-such-upstream-checkout", **kwargs)
    assert not result
    captured = capsys.readouterr()
    joined = captured.out + captured.err
    assert "p01_vendor_reference.py --verify" in joined, joined
    assert "环境阻塞" in joined, joined


def _non_docstring_strings(path: Path) -> list[tuple[int, str]]:
    """文件里**会被执行**的字符串（排除 docstring）。注释天然不在 AST 里。"""
    import ast

    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    docstrings = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        # `ast.Lambda`/`ast.IfExp` 也有 `body`，但它是表达式不是语句列表。
        if not isinstance(body, list) or not body:
            continue
        first = body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
            if isinstance(first.value.value, str):
                docstrings.add(id(first.value))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            found.append((node.lineno, node.value))
    return found


def test_no_production_source_reads_the_upstream_checkout() -> None:
    """生产代码不得把作者机器上的 pi checkout 写死成路径。

    注释里引 `docs/reference/pi-0.86.1/...` 是**出处**，不算依赖；写死
    `YANXU_PI_REPO` 指向的 checkout 才算 —— 前者是历史证据，后者是一台机器。
    """
    offenders: list[str] = []
    for root in PRODUCTION_ROOTS:
        for path in sorted((REPO_ROOT / root).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            for lineno, text in _non_docstring_strings(path):
                if "<UPSTREAM>" in text:
                    offenders.append(f"{path.relative_to(REPO_ROOT)}:{lineno}")
            # `PI_REPO` 出现在注释里无所谓；出现在代码里就是硬依赖。
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                if "PI_REPO" in line and not line.strip().startswith("#"):
                    offenders.append(f"{path.relative_to(REPO_ROOT)}:{lineno}: PI_REPO")
    assert offenders == [], "生产源码硬依赖上游 checkout：\n" + "\n".join(offenders)


def test_no_production_source_imports_the_vendored_reference_tree() -> None:
    """`docs/reference/` 是历史证据，不是导入来源（更不能被构建带进 wheel）。"""
    import ast

    offenders: list[str] = []
    for root in PRODUCTION_ROOTS:
        for path in sorted((REPO_ROOT / root).rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            if path.suffix == ".py":
                for lineno, text in _non_docstring_strings(path):
                    if "docs/reference" in text:
                        offenders.append(f"{path.relative_to(REPO_ROOT)}:{lineno} (字符串)")
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                for node in ast.walk(tree):
                    names: list[str] = []
                    if isinstance(node, ast.Import):
                        names = [alias.name for alias in node.names]
                    elif isinstance(node, ast.ImportFrom):
                        names = [node.module or ""]
                    for name in names:
                        # 只看**点分模块名里的段**：`story_material_preferences` 里的
                        # "reference" 是词中间的子串，不是 `docs.reference` 那个包。
                        if "reference" in set(name.split(".")):
                            offenders.append(f"{path.relative_to(REPO_ROOT)}: import {name}")
            elif path.suffix in {".toml", ".in", ".cfg"}:
                text = path.read_text(encoding="utf-8", errors="replace")
                for lineno, line in enumerate(text.splitlines(), start=1):
                    if "docs/reference" in line and not line.strip().startswith("#"):
                        offenders.append(f"{path.relative_to(REPO_ROOT)}:{lineno} (构建输入)")
    assert offenders == [], "生产/构建输入引用了历史参考树：\n" + "\n".join(offenders)
