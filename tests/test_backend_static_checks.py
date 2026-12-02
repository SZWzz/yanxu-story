"""后端静态检查闸门（2026-11-23 后端审计 P1）。

15.7 万行 Python、366 个测试文件，但 `ruff` / `mypy` / `pyflakes` 一个都没有 ——
CI 里只有前端 lint。测试抓不到未定义名、重复定义这类问题，而它们**会静默失败**：

`agent_service.py:4380` 用了未导入的 `time`，外层 `except Exception` 兜住，
于是「计划草稿任务」永远不会被标成终态 —— 没有任何测试红，也没有任何日志。

这条门禁钉两件事：
1. `F821`（未定义名）与 `F811`（重复定义）必须为 0 —— 这两类是真 bug；
2. `ruff` 必须能在 CI 里跑（配置存在、可执行）。

**刻意不挡的**：`E501`（行太长，11123 处）、`F401`（未使用 import，1395 处）。
它们不改变行为，一次性清理会淹没真正的回归。记名，不挡门。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = REPO_ROOT / "backend"


def _ruff(*args: str) -> subprocess.CompletedProcess[str]:
    # 走统一入口（`tests/child_process.py`）：它把 `PYTHONIOENCODING` 钉在子进程侧，
    # 自己起 `sys.executable` 会让输出按机器 locale 解码（`test_release_paths` 守这条）。
    from child_process import run_python_child

    return run_python_child(["-m", "ruff", *args], cwd=REPO_ROOT)


def test_ruff_is_available():
    """闸门本身要能跑；装不上就明说，而不是静默跳过。"""
    result = _ruff("--version")
    assert result.returncode == 0, f"ruff 不可用：{result.stderr}"
    assert "ruff" in result.stdout.lower()


def test_no_undefined_names():
    """`F821`：用了没导入的名字。这类错误会被 `except Exception` 吞掉，静默失败。"""
    result = _ruff("check", str(BACKEND), "--select", "F821", "--output-format", "concise")
    assert result.returncode == 0, (
        "有未定义名（F821）。它们不会让测试红，但会让功能静默失效：\n"
        + result.stdout
    )


def test_no_redefinitions():
    """`F811`：同一个名字定义两遍。后一份覆盖前一份，前一份的调用方拿到的是另一个函数。"""
    result = _ruff("check", str(BACKEND), "--select", "F811", "--output-format", "concise")
    assert result.returncode == 0, (
        "有重复定义（F811）。后一份会覆盖前一份：\n" + result.stdout
    )


def test_no_duplicate_decorators():
    """同一个装饰器连写两遍（`@staticmethod` / `@classmethod`）。

    Python 3.9+ 允许链式装饰器，所以这**不是** bug —— 但它是「复制粘贴没删干净」的
    信号，而且 `ruff` 的 `F811` 抓不到它（装饰器不是名字定义）。
    2026-11-23 审计在 `agent_store.py` 里扫出 10 处。
    """
    offenders: list[str] = []
    for path in BACKEND.rglob("*.py"):
        if "__pycache__" in str(path):
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
        for index in range(len(lines) - 1):
            current = lines[index].strip()
            if current in ("@staticmethod", "@classmethod", "@property") and current == lines[index + 1].strip():
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{index + 1}: {current}")
    assert offenders == [], "重复装饰器：\n" + "\n".join(offenders)
