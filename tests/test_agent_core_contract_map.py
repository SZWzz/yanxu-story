"""行为规范与项目测试的映射门：正文里每条规则都要有**真实存在**的守卫。

CR00 要求「逐项映射生命周期、轮数、队列、工具批次、流式终态、取消/错误、续跑与宿主边界到项目测试」。
一张只写在文档里的映射表会随着改名、删除、搬家而慢慢说谎，所以这里把它变成机器判据：

* 正文的规则 ID 无重复，表里的 ID 与正文**完全相同**（两边都不许有对方没有的）；
* 每个守卫是一个 `path::node`，文件必须存在，函数必须在那个文件里定义（AST，不看字符串巧合）；
* 表里的每条规则都至少有一个守卫 —— 空守卫不许静默通过；
* 文档里那句「正文共 N 条、本表 M 条、其中 K 条未覆盖」的计数必须与实测一致
  —— 加了一条规则却忘了改计数，这条门会红；
* 顺带挡住小标题编号重复（这份文档真的犯过：两个 `## 6.`）。

它不判断那些用例此刻是红是绿（那是整库门的事），只判断「映射不是空指针」。
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACT = REPO_ROOT / "docs" / "architecture" / "agent-core-contract.md"

RULE_RE = re.compile(r"^- \*\*(R\d+\.\d+)\*\* ", re.MULTILINE)
ROW_RE = re.compile(r"^\| \*\*(R\d+\.\d+)\*\* \| (.+?) \|\s*$", re.MULTILINE)
CELL_RE = re.compile(r"`([^`]+)`")
COUNT_RE = re.compile(
    r"正文共 \*\*(\d+)\*\* 条规则，本表 \*\*(\d+)\*\* 条全部有守卫，其中 \*\*(\d+)\*\* 条标为未覆盖"
)


def _contract_text() -> str:
    assert CONTRACT.is_file(), f"行为规范不在了：{CONTRACT}"
    return CONTRACT.read_text(encoding="utf-8")


def _body_rule_ids(text: str) -> list[str]:
    return RULE_RE.findall(text)


def _rows(text: str) -> list[tuple[str, str]]:
    return [(match.group(1), match.group(2)) for match in ROW_RE.finditer(text)]


def _node_exists(node: str) -> bool:
    """`path::name`（可带 pytest 参数化后缀）里的文件与函数都要真的在。"""
    path_text, _, name = node.partition("::")
    assert name, f"{node!r} 不是 path::node 形状的守卫"
    path = (REPO_ROOT / path_text).resolve()
    if not path.is_file():
        return False
    bare = name.split("[", 1)[0]
    if not bare:
        return False
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    defined = {
        item.name
        for item in ast.walk(tree)
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    }
    return bare in defined


# --- 映射的完整性 -------------------------------------------------------


def test_the_contract_and_the_map_agree_on_the_rules() -> None:
    text = _contract_text()
    body = _body_rule_ids(text)
    table = [rule for rule, _cells in _rows(text)]
    assert body, "正文里一条规则 ID 都没有"
    duplicates = sorted({rule for rule in body if body.count(rule) > 1})
    assert duplicates == [], f"正文里规则 ID 重复：{duplicates}"
    assert len(table) == len(set(table)), "表里规则 ID 重复"
    assert set(body) == set(table), (
        f"正文与表不一致：只在正文 {sorted(set(body) - set(table))}；只在表 {sorted(set(table) - set(body))}"
    )


def test_every_row_carries_at_least_one_real_guard() -> None:
    text = _contract_text()
    problems: list[str] = []
    for rule, cells in _rows(text):
        guards = CELL_RE.findall(cells)
        if not guards:
            problems.append(f"{rule}: 没有任何守卫")
            continue
        for guard in guards:
            if not _node_exists(guard):
                problems.append(f"{rule}: {guard} 不存在（文件或函数）")
    assert problems == [], "映射里有空指针：\n" + "\n".join(problems)


def test_the_declared_coverage_counts_match_the_table() -> None:
    text = _contract_text()
    match = COUNT_RE.search(text)
    assert match, "文档里没有可解析的覆盖统计句"
    declared_rules, declared_rows, declared_uncovered = (int(value) for value in match.groups())
    body = _body_rule_ids(text)
    rows = _rows(text)
    uncovered = sum("未覆盖" in cells for _rule, cells in rows)
    assert declared_rules == len(body), f"统计说正文 {declared_rules} 条，实测 {len(body)} 条"
    assert declared_rows == len(rows), f"统计说本表 {declared_rows} 条，实测 {len(rows)} 条"
    assert declared_uncovered == uncovered, f"统计说未覆盖 {declared_uncovered} 条，实测 {uncovered} 条"


def test_every_guard_is_a_test_node_not_a_bare_file() -> None:
    """守卫必须是「哪一条用例」；只写文件名等于没写（改一改文件就没人知道是谁在守）。"""
    offenders = [rule for rule, cells in _rows(_contract_text()) if not CELL_RE.findall(cells)]
    assert offenders == [], f"这些规则只挂了文件名级别的守卫：{offenders}"
    for _rule, cells in _rows(_contract_text()):
        for guard in CELL_RE.findall(cells):
            assert "::" in guard, f"{guard} 不是 path::node"


def test_the_document_has_no_duplicate_section_numbers() -> None:
    """这份文档真的犯过：两个 `## 6.`。编号重复会让「§N」这种引用指到两处。"""
    numbers = re.findall(r"^## (\d+)\.", _contract_text(), re.MULTILINE)
    duplicates = sorted({number for number in numbers if numbers.count(number) > 1})
    assert duplicates == [], f"小标题编号重复：{duplicates}"


def test_the_gate_itself_rejects_a_missing_node() -> None:
    """仪器自证：把守卫换成一个不存在的函数名，判定必须失败。"""
    assert _node_exists("tests/test_agent_core_contract_map.py::test_the_contract_and_the_map_agree_on_the_rules")
    assert not _node_exists("tests/test_agent_core_contract_map.py::test_this_name_does_not_exist")
    assert not _node_exists("tests/no_such_file.py::test_anything")


def test_every_rule_id_follows_the_section_it_sits_in() -> None:
    """`R3.2` 必须真的在第 3 节里 —— 否则 ID 与位置脱钩，引用会指错地方。"""
    section = 0
    problems: list[str] = []
    for line in _contract_text().splitlines():
        heading = re.match(r"^## (\d+)\.", line)
        if heading:
            section = int(heading.group(1))
            continue
        rule = re.match(r"^- \*\*(R(\d+)\.\d+)\*\*", line)
        if rule and int(rule.group(2)) != section:
            problems.append(f"{rule.group(1)} 出现在第 {section} 节")
    assert problems == [], "规则 ID 与所在小节不符：\n" + "\n".join(problems)


@pytest.mark.parametrize("rule", sorted(set(_body_rule_ids(_contract_text()))))
def test_each_rule_is_reachable_from_the_table(rule: str) -> None:
    assert any(candidate == rule for candidate, _cells in _rows(_contract_text())), (
        f"{rule} 在表里没有对应行"
    )
