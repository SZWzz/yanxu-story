"""已安装 Harness 发行物的运行时门：版本/模块/符号三层，以及"它真的被调用"。

HA01 的 pin 门只在**测试期**核对制品摘要；这一格管的是**跑起来之后**。两种故障要分开证：
装错版本（`TypeError` 或更糟——静默改语义）与"这个版本缺了宿主依赖的某一项"。
另外两条同样重要：① 这道门与 `scripts/harness_artifact_pins.py` 是同一份事实（不一致就红）；
② 宿主新 import 一个 Harness 模块时不许绕过它。
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

from backend.agent_runtime import harness_runtime as guard

REPO = Path(__file__).resolve().parents[2]


def _pins():
    spec = importlib.util.spec_from_file_location(
        "harness_artifact_pins_for_guard_test", REPO / "scripts/harness_artifact_pins.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _fresh_cache():
    guard.verify_harness_runtime.cache_clear()
    yield
    guard.verify_harness_runtime.cache_clear()


def test_the_pinned_distribution_passes_and_reports_what_it_checked() -> None:
    facts = guard.verify_harness_runtime()
    assert facts["distribution"] == guard.HARNESS_DISTRIBUTION == "yanxu-harness"
    assert facts["installed_version"] == guard.HARNESS_REQUIRED_VERSION == "0.8.0a1"
    assert facts["modules_checked"] == len(guard.HARNESS_IMPORT_MODULES) > 0
    assert facts["symbols_checked"] == len(guard.HARNESS_REQUIRED_SYMBOLS) > 0
    # 成功也要能被读出来（安装证明要打印它，不是"没报错就算过"）。
    assert guard.installed_version() == guard.HARNESS_REQUIRED_VERSION


def test_a_different_installed_version_is_refused_by_name(monkeypatch) -> None:
    """回退/换成别的 wheel：必须点名"装的是什么、要的是什么"，并且给出修法。"""

    monkeypatch.setattr(guard, "installed_version", lambda distribution=guard.HARNESS_DISTRIBUTION: "0.1.0a1")
    with pytest.raises(guard.HarnessRuntimeMismatch) as refusal:
        guard.verify_harness_runtime()
    message = str(refusal.value)
    assert "0.1.0a1" in message and guard.HARNESS_REQUIRED_VERSION in message
    assert guard.HARNESS_REPAIR_HINT in message
    assert "vendor/harness" in message, "修法里要给出去哪儿拿被验收过的那一份"


def test_a_missing_distribution_is_its_own_state(monkeypatch) -> None:
    """"没装"与"装错了"是两件事：前者不该被说成版本不对。"""

    monkeypatch.setattr(guard, "installed_version", lambda distribution=guard.HARNESS_DISTRIBUTION: None)
    with pytest.raises(guard.HarnessRuntimeMismatch) as refusal:
        guard.verify_harness_runtime()
    message = str(refusal.value)
    assert "没有安装" in message
    assert "装的是" not in message


def test_a_missing_symbol_is_caught_even_when_the_version_matches(monkeypatch) -> None:
    """同名不同实现：版本号对得上、符号没了，也必须拦住（这层是版本比不了的）。"""

    monkeypatch.setattr(
        guard,
        "HARNESS_REQUIRED_SYMBOLS",
        (*guard.HARNESS_REQUIRED_SYMBOLS, ("yanxu_harness.context", "bounded_tool_output_v2")),
    )
    with pytest.raises(guard.HarnessRuntimeMismatch) as refusal:
        guard.verify_harness_runtime()
    message = str(refusal.value)
    assert "缺符号：yanxu_harness.context:bounded_tool_output_v2" in message
    assert "装的是" not in message, "版本是对的，别把原因写成版本不对"


def test_a_missing_module_is_caught_even_when_the_version_matches(monkeypatch) -> None:
    monkeypatch.setattr(
        guard, "HARNESS_IMPORT_MODULES", (*guard.HARNESS_IMPORT_MODULES, "yanxu_harness.context.nonexistent")
    )
    with pytest.raises(guard.HarnessRuntimeMismatch) as refusal:
        guard.verify_harness_runtime()
    assert "缺模块：yanxu_harness.context.nonexistent" in str(refusal.value)


def test_the_guard_reads_the_contract_once_per_process(monkeypatch) -> None:
    """这是启动期事实，不是每次调用都重读 dist-info；但 `cache_clear` 之后必须重读。"""

    calls: list[str] = []

    def counted(distribution=guard.HARNESS_DISTRIBUTION):
        calls.append(distribution)
        return guard.HARNESS_REQUIRED_VERSION

    monkeypatch.setattr(guard, "installed_version", counted)
    guard.verify_harness_runtime()
    guard.verify_harness_runtime()
    assert len(calls) == 1, f"每次调用都重新读了一遍发行元数据：{calls}"
    guard.verify_harness_runtime.cache_clear()
    guard.verify_harness_runtime()
    assert len(calls) == 2


def test_the_guard_and_the_artifact_pin_are_the_same_fact() -> None:
    """两处各写一份版本号时，改一边必须让另一边红 —— 否则运行时门量的是另一个发行物。"""

    pins = _pins()
    assert guard.HARNESS_DISTRIBUTION == pins.HARNESS_DISTRIBUTION
    assert guard.HARNESS_REQUIRED_VERSION == pins.HARNESS_VERSION
    assert pins.HARNESS_REQUIREMENT == f"{pins.HARNESS_DISTRIBUTION}=={pins.HARNESS_VERSION}"


def test_every_harness_module_the_backend_imports_is_covered_by_the_guard() -> None:
    """新增一条 `from yanxu_harness…` 依赖时，必须把它加进被核对的那张表。

    没有这一条，这道门会慢慢变成"核对了它当初写的那几个模块"，而新的依赖悄悄绕过。
    """

    pattern = re.compile(r"^\s*(?:from|import)\s+(yanxu_harness[\w.]*)", re.MULTILINE)
    found: set[str] = set()
    for path in (REPO / "backend").rglob("*.py"):
        found.update(pattern.findall(path.read_text(encoding="utf-8")))
    covered = set(guard.HARNESS_IMPORT_MODULES)
    assert found, "一条 Harness import 都没扫到：这条用例失去意义"
    uncovered = sorted(found - covered)
    assert uncovered == [], f"这些 Harness 模块还没进运行时门的核对表：{uncovered}"


def test_the_model_loop_checks_the_guard_before_it_runs(monkeypatch) -> None:
    """这道门真的被调用了 —— 不然它只是"存在"，不是"生效"。"""

    from backend.agent_runtime import runner as runner_module
    from backend.agent_tools import build_story_tool_registry

    def refuse() -> dict:
        raise guard.HarnessRuntimeMismatch("合成的发行物不一致")

    monkeypatch.setattr(runner_module, "verify_harness_runtime", refuse)
    with pytest.raises(guard.HarnessRuntimeMismatch) as refusal:
        runner_module.CoreHarness(build_story_tool_registry(), stream_fn=lambda **_kwargs: None)
    assert "合成的发行物不一致" in str(refusal.value)
