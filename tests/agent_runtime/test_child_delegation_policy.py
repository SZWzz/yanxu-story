"""只读子任务首版的策略门（作者 2026-10-17 定的语义）。

这一层不落库、不跑模型：它把「谁可以委派什么」判成一份可执行的授权计划，或者一条明确的拒绝。
存储、执行与界面是后续切片（见契约差异表 §16）。
"""

from __future__ import annotations

import pytest

from backend.agent_child_policy import (
    DEFAULT_CHILD_POLICY,
    READONLY_DELEGATION_TOOL,
    REFUSAL_BUDGET,
    REFUSAL_CHILD_OF_CHILD,
    REFUSAL_NO_READONLY_TOOLS,
    REFUSAL_OUT_OF_SCOPE,
    REFUSAL_TOO_MANY_CHILDREN,
    ChildRequest,
    authorization_payload,
    material_scope,
    plan_child_delegation,
    readonly_tool_subset,
    remaining_child_budget,
)
from backend.agent_tools import build_story_tool_registry
from yanxu_harness.tasks import BudgetUnit, ChildPolicy

REGISTRY = build_story_tool_registry()

#: 真实目录里的只读工具（孩子能用的那一类）。
READ_ONLY_TOOLS = ("get_material_detail", "read_document", "query_story_state")

#: 只读但**孩子拿不到**的那一类：原始工作区字节读取不走故事范围判定（SA01b）。
RAW_WORKSPACE_READ_TOOLS = ("read_document",)

#: 真正会进孩子工具集的只读工具。
CHILD_READ_ONLY_TOOLS = tuple(
    name for name in READ_ONLY_TOOLS if name not in RAW_WORKSPACE_READ_TOOLS
)

#: 真实目录里的非只读工具：写正典/改权限/执行命令。
NON_READ_ONLY_TOOLS = ("write_chapter", "manage_chapter", "stage_material_change")

PARENT_VISIBLE = (*READ_ONLY_TOOLS, *NON_READ_ONLY_TOOLS, READONLY_DELEGATION_TOOL)


def _plan(**overrides):
    kwargs = {
        "registry": REGISTRY,
        "request": ChildRequest(instruction="整理两条资料的冲突点", budget_amount=8.0),
        "parent_visible_tools": PARENT_VISIBLE,
        "parent_scope": ("entity-1", "entity-2"),
        "parent_remaining": 8.0,
        "parent_task_id": "agent_turn_parent",
        "model_action_id": "action-1",
        "call_id": "call-1",
        "namespace": "alpha",
        "session_id": "session-1",
    }
    kwargs.update(overrides)
    return plan_child_delegation(**kwargs)


def test_the_child_only_gets_read_only_tools_from_the_parents_visible_set():
    subset = readonly_tool_subset(REGISTRY, PARENT_VISIBLE)
    assert set(subset) <= set(READ_ONLY_TOOLS)
    assert READONLY_DELEGATION_TOOL not in subset, "孩子拿到委派工具就能再委派，一层限制就破了"
    for name in NON_READ_ONLY_TOOLS:
        assert name not in subset, f"{name} 是非只读工具（写正典/改权限/命令），不能进孩子的工具集"


def test_a_parent_that_is_itself_a_child_cannot_delegate():
    outcome = _plan(parent_is_child=True)
    assert outcome.allowed is False
    assert outcome.refused_code == REFUSAL_CHILD_OF_CHILD


def test_the_number_of_children_per_parent_is_capped():
    outcome = _plan(existing_children=DEFAULT_CHILD_POLICY.max_children_per_parent)
    assert outcome.allowed is False
    assert outcome.refused_code == REFUSAL_TOO_MANY_CHILDREN


def test_material_scope_is_the_intersection_and_out_of_scope_refs_are_refused():
    assert material_scope(("a", "b"), ("b", "c")) == ("b",)
    outcome = _plan(request=ChildRequest(instruction="看这条", material_refs=("entity-1", "entity-9")))
    assert outcome.allowed is False
    assert outcome.refused_code == REFUSAL_OUT_OF_SCOPE
    assert "entity-9" in outcome.reason


def test_a_delegation_without_any_read_only_tool_is_refused():
    outcome = _plan(parent_visible_tools=(*NON_READ_ONLY_TOOLS, READONLY_DELEGATION_TOOL))
    assert outcome.allowed is False
    assert outcome.refused_code == REFUSAL_NO_READONLY_TOOLS


def test_the_budget_is_reserved_out_of_the_parents_remaining_allowance():
    amount, refusal = remaining_child_budget(
        DEFAULT_CHILD_POLICY, parent_remaining=10.0, already_reserved=0.0, requested=4.0
    )
    assert (amount, refusal) == (4.0, "")

    # 孩子不各自拿一份完整额度：已经预留的部分要算进父任务的余额。
    _, refusal = remaining_child_budget(
        DEFAULT_CHILD_POLICY, parent_remaining=5.0, already_reserved=3.0, requested=4.0
    )
    assert refusal == REFUSAL_BUDGET

    # 请求超过策略上限时按上限预留，而不是按请求额度。
    amount, _ = remaining_child_budget(
        DEFAULT_CHILD_POLICY, parent_remaining=80.0, already_reserved=0.0, requested=99.0
    )
    assert amount == float(DEFAULT_CHILD_POLICY.budget_units[BudgetUnit.MODEL_REQUESTS.value])

    outcome = _plan(parent_remaining=2.0, request=ChildRequest(instruction="x", budget_amount=4.0))
    assert outcome.allowed is False and outcome.refused_code == REFUSAL_BUDGET


def test_the_plan_carries_limits_dropped_tools_and_a_stable_spawn_identity():
    outcome = _plan(
        request=ChildRequest(
            instruction="整理冲突",
            material_refs=("entity-1",),
            requested_tools=("get_material_detail", "write_chapter", "run_command"),
            budget_amount=8.0,
        )
    )
    assert outcome.allowed is True, outcome.reason
    plan = outcome.plan
    assert plan is not None
    # RB02：读回依赖随闭包进入（同一个理由字符串），业务工具集没变。
    assert set(plan.tools) == {"get_material_detail", "artifact.read"}
    assert plan.dependency_tools == {"artifact.read": "bounded-tool-result-readback"}
    assert plan.material_refs == ("entity-1",)
    assert plan.max_depth == 1
    assert plan.authorization.max_depth == 1
    assert plan.authorization.budget_amount == plan.budget_amount == 8.0
    assert plan.dropped_tools == ("run_command", "write_chapter")

    payload = authorization_payload(plan)
    # RB02：授权载荷里的工具是**闭包**（业务集 + 服务端装配的读回依赖），依赖单独可读。
    assert payload["tools"] == ["artifact.read", "get_material_detail"]
    assert payload["dependency_tools"] == {"artifact.read": "bounded-tool-result-readback"}
    assert payload["budget_amount"] == 8.0
    assert payload["dropped_tools"] == ["run_command", "write_chapter"]
    assert not any("key" in str(field).lower() or "secret" in str(field).lower() for field in payload)

    # 同一个模型动作里重复的同一次委派 → 同一个身份（存储层据此做幂等）；换了调用就是另一次。
    repeat = _plan(
        request=ChildRequest(
            instruction="整理冲突",
            material_refs=("entity-1",),
            requested_tools=("get_material_detail", "write_chapter", "run_command"),
            budget_amount=8.0,
        )
    )
    assert repeat.plan is not None and repeat.plan.spawn_identity == plan.spawn_identity
    other_call = _plan(call_id="call-2")
    assert other_call.plan is not None and other_call.plan.spawn_identity != plan.spawn_identity


def test_a_narrower_child_policy_can_forbid_children_entirely():
    strict = ChildPolicy(max_depth=0)
    outcome = _plan(policy=strict)
    assert outcome.allowed is False and outcome.refused_code == REFUSAL_CHILD_OF_CHILD


def test_requesting_no_tools_defaults_to_every_scope_safe_read_only_tool_the_parent_can_see():
    outcome = _plan()
    assert outcome.allowed is True and outcome.plan is not None
    # RB02：闭包 = 业务只读集 ∪ 服务端装配的读回依赖。
    assert set(outcome.plan.tools) == set(CHILD_READ_ONLY_TOOLS) | {"artifact.read"}


def test_a_raw_workspace_reader_is_never_offered_even_when_requested():
    """原始文件读取绕过故事范围判定：请求它也不进孩子工具集，但会在 `dropped_tools` 留痕。"""

    outcome = _plan(
        request=ChildRequest(
            instruction="读一下文件",
            requested_tools=("read_document", "get_material_detail"),
            budget_amount=8.0,
        )
    )
    assert outcome.plan is not None
    # RB02：闭包 = 业务只读集 ∪ 服务端装配的读回依赖（理由机器可读）。
    assert set(outcome.plan.tools) == {"get_material_detail", "artifact.read"}
    assert outcome.plan.dependency_tools == {"artifact.read": "bounded-tool-result-readback"}
    assert outcome.plan.dropped_tools == RAW_WORKSPACE_READ_TOOLS


@pytest.mark.parametrize("name", NON_READ_ONLY_TOOLS)
def test_each_non_read_only_category_stays_out(name):
    subset = readonly_tool_subset(REGISTRY, PARENT_VISIBLE, requested_tools=(name,))
    assert subset == (), f"{name} 不该被交集选中"


def test_no_tool_a_child_can_reach_ever_needs_an_approval():
    """目标 item 7 要求覆盖「子审批等待」：按作者定的语义，正确形态**不是**让孩子等批准。

    孩子不能写正典、不能改权限、不能执行命令，所以它拿到的每一个工具都必须是
    `requires_approval is False` —— 结构上就到不了「等作者点批准」那一格。这条比
    "孩子工具集只含只读工具"更强一层：只读是**效果**分类，审批是**交互**分类，两者
    在产品里各自独立判（一个工具可以只读却仍需授权）。它红了就说明某个需要批准的工具
    漏进了孩子的可见集 —— 那才是真的"子审批等待"场景，应当先改策略而不是补一句等待。
    """

    outcome = _plan()
    assert outcome.allowed is True, outcome.reason
    plan = outcome.plan
    assert plan is not None
    payload = authorization_payload(plan)
    reachable = list(payload["tools"])
    assert reachable, "孩子一个工具都没有，这条断言就失去对象"
    for name in reachable:
        definition = REGISTRY.get(name)
        assert definition.requires_approval is False, (
            f"孩子能调用 {name}，而它需要审批：子任务会在无人可批准的执行身份下卡住"
        )
    # 反向对照：目录里确实存在需要审批的工具，否则上面那圈断言是空的（假绿）。
    assert any(
        definition.requires_approval
        for definition in REGISTRY.definitions()
        if definition.name in PARENT_VISIBLE
    ), "对照不成立：父任务可见的工具里没有一个需要审批，这条用例证明不了任何事"
