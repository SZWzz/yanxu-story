"""已知红名单的形式守卫：名单本身不能腐烂，也不能被悄悄扩写。

为什么需要这一条：`tests/conftest.py` 会把名单里的用例标成 `xfail(strict=True)`，
于是名单是**唯一**能让套件变绿的东西。如果它允许乱写、重复、指向不存在的函数，
"绿"就会变成一种写法而不是一个事实。

它不判断"这些用例现在还红不红" —— 那由 `conftest` 的严格 XPASS 保证：
名单里修好一条，套件立刻红，逼你在同一改动里删行。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIST_PATH = ROOT / "tests" / "known_failures.txt"
NODEID = re.compile(r"^tests/[A-Za-z0-9_.\-/]+\.py::[A-Za-z0-9_]+$")


def _entries() -> list[str]:
    return [
        line.strip()
        for line in LIST_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def test_the_list_exists_and_is_sorted_without_duplicates() -> None:
    assert LIST_PATH.is_file(), "tests/known_failures.txt 不在：棘轮没有名单就不是棘轮"
    entries = _entries()
    # 空名单是**目标状态**（2026-12-02 P0 收口时就是空的）：钩子 no-op，机制留着。
    # 这里只守住"非空时必须有序且不重复"，不再要求至少一条。
    assert entries == sorted(entries), "名单必须排序，否则每次改动都会产生无意义的 diff"
    assert len(entries) == len(set(entries)), "名单里有重复条目"


def test_every_entry_is_a_real_test_function() -> None:
    for nodeid in _entries():
        assert NODEID.match(nodeid), f"不是合法的 nodeid：{nodeid}"
        file_part, _, test_name = nodeid.partition("::")
        path = ROOT / file_part
        assert path.is_file(), f"名单指向的文件不存在：{file_part}"
        text = path.read_text(encoding="utf-8")
        assert re.search(
            rf"^(async\s+)?def {re.escape(test_name)}\(", text, re.MULTILINE
        ), f"名单指向的函数在 {file_part} 里找不到：{test_name}（改名或删除了就删这一行）"


def test_the_ignore_switch_really_disables_the_ratchet(monkeypatch, tmp_path) -> None:
    """开关要在"名单非空"时成立；拿一份临时名单测，不依赖仓库当前是不是全绿。"""

    import conftest

    sample = tmp_path / "known.txt"
    sample.write_text("tests/test_x.py::test_y\n", encoding="utf-8")
    monkeypatch.setattr(conftest, "_KNOWN_FAILURES_FILE", sample)
    assert conftest._known_failures() == frozenset({"tests/test_x.py::test_y"})
    monkeypatch.setenv(conftest._IGNORE_KNOWN_RED_ENV, "1")
    assert conftest._known_failures() == frozenset()
    monkeypatch.setenv(conftest._IGNORE_KNOWN_RED_ENV, "0")
    assert conftest._known_failures() == frozenset({"tests/test_x.py::test_y"})
