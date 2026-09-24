"""`scripts/docs_anchor_symbolize.py`：把 `path:15 name` 变成 `path#name` 的那道门槛。

§56 说「门槛写在代码里，不在我手上」，当时没有那份代码 —— 独立审计（§57 第 9 条）点的就是
这个：一个只有散文描述的判据等于没有判据。这里钉的是「什么不许自动改」：
定义不唯一、行号与定义行差一格、名字其实指的是调用处 —— 三种都跳过，只有「唯一定义 + 行号相等」
才动手，因为那种情况下改写的是**同一句话**，换的只是一个会烂的写法。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("sym", REPO / "scripts/docs_anchor_symbolize.py")
SYM = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules["docs_anchor_symbolize"] = SYM
SPEC.loader.exec_module(SYM)
CHECKER = SYM._checker()


def _plan(tmp_path: Path, body: str):
    doc = tmp_path / "a-doc.md"
    doc.write_text(body, encoding="utf-8")
    return SYM.plan(doc, CHECKER)


def test_an_exact_match_between_cited_line_and_definition_is_convertible(tmp_path):
    """`update_model_settings` 定义在工作树第 1627 行，文档也写 1627 —— 这就是「同一句话」。"""
    would, skips = _plan(tmp_path, "守卫在 `backend/ai.py:1627 update_model_settings`。\n")
    assert [w[1] for w in would] == ["`backend/ai.py:1627 update_model_settings`"], (would, skips)
    assert not skips, skips
    assert "#update_model_settings" in would[0][2]


def test_a_one_line_difference_is_left_for_a_human(tmp_path):
    """5985 vs 定义在 5986：差一行说明写的人指的可能是装饰器而不是定义，机器不许替他决定。"""
    would, skips = _plan(tmp_path, "见 `backend/ai.py:1626 update_model_settings`。\n")
    assert not would, would
    assert any("行号不符" in s[2] for s in skips), skips


def test_a_multiply_defined_name_is_not_silently_taken_as_the_first(tmp_path):
    """`artifact_version` 在 `agent_service.py` 有 6 处定义形状 —— 取第一处就是冒充核对。"""
    would, skips = _plan(tmp_path, "版本戳见 `backend/agent_service.py:399 artifact_version`。\n")
    assert not would, would
    assert any("处定义" in s[2] for s in skips), skips


def test_a_name_that_is_only_used_there_is_not_a_definition(tmp_path):
    """引调用处是合法写法，符号引用讲的是定义 —— 把它改成符号引用等于把那句话换成另一句。"""
    would, skips = _plan(tmp_path, "`backend/agent_service.py:1515 resolve_agent_endpoint` 在这里被调用。\n")
    assert not would, would
    assert any("不是定义" in s[2] for s in skips), skips


def test_the_applied_result_is_verifiable_and_the_count_matches(tmp_path):
    """`--apply` 之后那一格必须落在符号位；不匹配就报读回不一致，而不是安静少改。"""
    doc = tmp_path / "b-doc.md"
    doc.write_text("守卫在 `backend/ai.py:1627 update_model_settings`。\n", encoding="utf-8")
    assert SYM.apply_doc(doc, CHECKER) == 1
    assert "`backend/ai.py#update_model_settings`" in doc.read_text(encoding="utf-8")
    rows = CHECKER.scan(doc)
    assert [r[0] for r in rows] == ["OK"], rows
    assert "符号位" in rows[0][1], rows[0]
