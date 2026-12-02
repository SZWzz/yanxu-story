"""H50-10（AC40 的另一半）：Plan 批准**不是**工具审批。

两条结构性事实：

1. `decide_tool_authorization(definition, mode)` 的入参里没有 plan/binding/approval——
   计划批准在物理上无法影响工具审批；
2. 写类工具（`access="author_action"`）在任何模式下都仍要求作者确认。
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace

from backend.agent_authorization import decide_tool_authorization


def test_the_tool_decision_has_no_plan_input() -> None:
    parameters = list(inspect.signature(decide_tool_authorization).parameters)
    assert parameters == ["definition", "mode"], parameters


def test_write_tools_still_need_author_confirmation_even_under_full_mode() -> None:
    definition = SimpleNamespace(
        name="apply_blueprint",
        access="author_action",
        risk_level="medium",
        category="story",
        side_effects=("canon_write",),
        requires_approval=True,
    )
    for mode in ("auto", "ask", "full"):
        decision = decide_tool_authorization(definition, mode)
        assert decision.requires_user_approval is True, mode
        assert decision.reason == "author_confirmation_required", mode
