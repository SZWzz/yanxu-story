"""提交响应里的 `turn` 要么有，要么说清楚为什么没有（2026-11-26）。

`POST /api/agent/sessions/{id}/messages` 返回：

```json
{"created": true, "session": {...}, "turn": {...} | null, "artifact": ...}
```

`turn` 是 `null` 的合法场景：提交还在 `waiting_predecessor` / `preparing` /
`compacting`（异步准备中）。那时没有回合可返回。

**但 9 处测试直接 `response.json()["turn"]["id"]`** —— 它们假设 `turn` 永远非空。
于是 `TypeError: 'NoneType' object is not subscriptable`，错误信息完全指不到
「提交还在准备中」这个事实。

这一文件守的是「异步准备要能被测试看见」这一层：
`turn` 为 `null` 时，响应必须带一个能读的 `preparation.status`，
测试据此等待或断言，而不是盲取 `["id"]`。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"

#: 直接对提交响应取 `["turn"]["..."]` 的写法。
_BLIND_TURN_ACCESS = re.compile(r"""\.json\(\)\[["']turn["']\]\[""")


def _test_files() -> list[Path]:
    return sorted(TESTS.rglob("test_*.py"))


def test_no_test_blindly_subscripts_the_submitted_turn():
    """测试不许直接 `response.json()["turn"]["id"]` —— `turn` 可以是 `null`。"""

    offenders = []
    for path in _test_files():
        if path.name == Path(__file__).name:
            continue  # 本文件自己的文档字符串里就有反例
        source = path.read_text(encoding="utf-8")
        for match in _BLIND_TURN_ACCESS.finditer(source):
            line = source[: match.start()].count("\n") + 1
            offenders.append(f"{path.relative_to(ROOT)}:{line}")

    assert not offenders, (
        "这些地方直接对提交响应取 `['turn']['...']`，而 `turn` 在异步准备时是 `null`：\n  "
        + "\n  ".join(offenders)
    )


def test_the_scan_actually_reads_the_test_tree():
    """一条空扫描会让上面那条永远绿。"""

    assert len(_test_files()) > 300, "扫描器坏了"


def test_every_submit_route_reports_the_preparation_state():
    """`turn` 为 `null` 时，响应必须带 `submission`（准备状态）—— 否则调用方无从判断。

    两条提交路由（`/messages` 与 `/messages/{...}`）必须**同形**：
    以前一条带 `"submission"`、另一条不带，于是同一个 `turn: null` 在两条路上
    一个能解释、一个只能盲取 `["turn"]["id"]`。
    """

    source = (ROOT / "backend" / "http" / "routers" / "agent.py").read_text(encoding="utf-8")
    turn_fields = source.count('"turn": submission.turn')
    submission_fields = source.count('"submission": submission.preparation')
    assert turn_fields >= 2, f"只找到 {turn_fields} 处提交响应，扫描器坏了"
    assert submission_fields == turn_fields, (
        f"{turn_fields} 处提交响应里只有 {submission_fields} 处带 `submission`（准备状态）"
    )
