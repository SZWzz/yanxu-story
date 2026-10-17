"""只读子任务（subagent 首版）的**策略与授权**：一层、取交集、预算从父任务预留。

作者 2026-10-17 定的首版语义（这一段就是它的可执行形式）：

* 模型可在作者当前任务范围内**显式委派只读分析**，作者也可直接要求；父子关系由服务端创建；
* **只允许一层**（孩子不能再委派）—— 委派工具本身不在孩子的工具集里；
* 资料范围、POV、工具权限取**父任务与子任务配置的交集**；
* 孩子**不能写正典、不能改变权限、不能执行命令** —— 非只读工具（`propose`/`mutate`/`author_action`）
  一律不进孩子的工具集；
* 上下文独立：只传任务说明与必要资料；
* **预算从父任务额度中预留**（不是每个孩子各拿一份完整额度）；
* 结果携带来源与版本回到父任务接受验收。

这一层只做判定与授权计划，不落库、不跑模型：存储与执行是后续切片（见契约差异表 §16 的切片表）。
身份用包内 `derive_spawn_identity(parent_task_id, model_action_id, call_id)`：同一个模型动作里
**重复的同一次委派**得到同一个 spawn identity，于是「重复启动」在存储层可以幂等。
"""

from __future__ import annotations

import dataclasses
from typing import Any, Mapping, Sequence

from yanxu_harness.tasks import (
    BudgetUnit,
    ChildAuthorization,
    ChildPolicy,
    derive_spawn_identity,
)

#: 委派工具自己的名字。孩子**不**持有它 —— 这就是「只允许一层」的落点。
READONLY_DELEGATION_TOOL = "delegate_readonly_analysis"

#: 孩子永远拿不到的访问类别：写正典、改权限、执行命令。
FORBIDDEN_CHILD_ACCESS = ("propose", "mutate", "author_action")

#: 首版的默认上限：每个父任务最多 4 个只读孩子，每个孩子 4 次模型请求。
DEFAULT_CHILD_POLICY = ChildPolicy(
    max_depth=1,
    max_children_per_parent=4,
    budget_units={BudgetUnit.MODEL_REQUESTS.value: 4.0},
    result_schema={
        "type": "object",
        "required": ["findings", "sources"],
        "properties": {
            "findings": {"type": "string"},
            "sources": {"type": "array", "items": {"type": "string"}},
        },
    },
)

REFUSAL_CHILD_OF_CHILD = "child-may-not-delegate"
REFUSAL_NO_READONLY_TOOLS = "no-readonly-tools-available"
REFUSAL_OUT_OF_SCOPE = "material-out-of-scope"
REFUSAL_BUDGET = "parent-budget-insufficient"
REFUSAL_TOO_MANY_CHILDREN = "too-many-children-for-parent"


@dataclasses.dataclass(frozen=True)
class ChildRequest:
    """模型（或作者）提出的委派请求。参数由服务端校验，模型说了不算。"""

    instruction: str
    material_refs: tuple[str, ...] = ()
    requested_tools: tuple[str, ...] = ()
    budget_amount: float = 4.0


@dataclasses.dataclass(frozen=True)
class ChildPlan:
    """授权通过后的计划：父子身份、工具交集、预算预留与包侧的授权对象。"""

    spawn_identity: str
    profile: str
    tools: tuple[str, ...]
    material_refs: tuple[str, ...]
    budget_unit: str
    budget_amount: float
    max_depth: int
    authorization: ChildAuthorization
    #: 请求里被丢掉的非只读工具（写正典/改权限/执行命令）。留下痕迹，避免以后有人以为
    #: 「模型请求过」就等于「被允许过」。
    dropped_tools: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class ChildPlanOutcome:
    plan: ChildPlan | None
    refused_code: str = ""
    reason: str = ""

    @property
    def allowed(self) -> bool:
        return self.plan is not None


def readonly_tool_subset(
    registry: Any,
    parent_visible_tools: Sequence[str],
    *,
    requested_tools: Sequence[str] = (),
) -> tuple[str, ...]:
    """孩子的工具集：父任务可见 ∩ 请求的工具 ∩ **只读**，并去掉委派工具本身。"""

    known = {definition.name: definition for definition in registry.definitions()}
    available: list[str] = []
    for name in parent_visible_tools:
        if name == READONLY_DELEGATION_TOOL:
            continue
        if requested_tools and name not in requested_tools:
            continue
        definition = known.get(name)
        if definition is None or getattr(definition, "access", "") != "read":
            continue
        available.append(name)
    return tuple(sorted(set(available)))


def material_scope(parent_scope: Sequence[str], requested_refs: Sequence[str]) -> tuple[str, ...]:
    """资料范围取交集：父任务范围之外的引用一个都不给。"""

    allowed = {str(item) for item in parent_scope}
    return tuple(sorted({str(ref) for ref in requested_refs if str(ref) in allowed}))


def remaining_child_budget(
    policy: ChildPolicy,
    *,
    parent_remaining: float,
    already_reserved: float,
    requested: float,
) -> tuple[float, str]:
    """从父任务的余额里预留：孩子不各自获得完整额度。返回 (预留额度, 拒绝码)。"""

    cap = float(policy.budget_units.get(BudgetUnit.MODEL_REQUESTS.value, 0.0))
    wanted = min(float(requested), cap) if cap > 0 else float(requested)
    if wanted <= 0:
        return 0.0, REFUSAL_BUDGET
    if already_reserved + wanted > float(parent_remaining):
        return 0.0, REFUSAL_BUDGET
    return wanted, ""


def plan_child_delegation(
    *,
    registry: Any,
    request: ChildRequest,
    parent_visible_tools: Sequence[str],
    parent_scope: Sequence[str],
    parent_remaining: float,
    already_reserved: float = 0.0,
    existing_children: int = 0,
    parent_task_id: str,
    model_action_id: str,
    call_id: str,
    parent_is_child: bool = False,
    namespace: str = "",
    session_id: str = "",
    policy: ChildPolicy = DEFAULT_CHILD_POLICY,
    profile: str = "readonly-analysis",
) -> ChildPlanOutcome:
    """把作者定的语义判成一份可执行的授权计划，或者一条明确的拒绝。"""

    if parent_is_child or policy.max_depth < 1:
        return ChildPlanOutcome(None, REFUSAL_CHILD_OF_CHILD, "孩子不能再委派（首版只允许一层）")
    if existing_children >= policy.max_children_per_parent:
        return ChildPlanOutcome(
            None,
            REFUSAL_TOO_MANY_CHILDREN,
            f"父任务已有的孩子数达到上限 {policy.max_children_per_parent}",
        )

    tools = readonly_tool_subset(registry, parent_visible_tools, requested_tools=request.requested_tools)
    if not tools:
        return ChildPlanOutcome(None, REFUSAL_NO_READONLY_TOOLS, "交集为空：这个父任务下没有可用的只读工具")

    refs = material_scope(parent_scope, request.material_refs)
    out_of_scope = sorted({str(ref) for ref in request.material_refs} - set(refs))
    if out_of_scope:
        return ChildPlanOutcome(
            None,
            REFUSAL_OUT_OF_SCOPE,
            f"这些资料不在父任务范围内：{out_of_scope}",
        )

    amount, refusal = remaining_child_budget(
        policy,
        parent_remaining=parent_remaining,
        already_reserved=already_reserved,
        requested=float(request.budget_amount),
    )
    if refusal:
        return ChildPlanOutcome(
            None,
            REFUSAL_BUDGET,
            f"父任务剩余额度不足：剩 {parent_remaining}、已预留 {already_reserved}、这次要 {request.budget_amount}",
        )

    authorization = ChildAuthorization(
        profile=profile,
        tools=tools,
        workspace_ref=str(namespace or ""),
        result_schema=dict(policy.result_schema),
        budget_unit=BudgetUnit.MODEL_REQUESTS,
        budget_amount=amount,
        budget_cap=amount,
        max_depth=1,
    )
    plan = ChildPlan(
        spawn_identity=derive_spawn_identity(parent_task_id, model_action_id, call_id),
        profile=profile,
        tools=tools,
        material_refs=refs,
        budget_unit=BudgetUnit.MODEL_REQUESTS.value,
        budget_amount=amount,
        max_depth=1,
        authorization=authorization,
        # 请求里没进交集的一律记下来（非只读工具、命令工具、没注册的名字、委派工具本身）：
        # 不拒绝整次委派，但「请求过」不等于「被允许过」这件事要留痕迹。
        dropped_tools=tuple(
            sorted(
                {
                    str(name)
                    for name in request.requested_tools
                    if str(name) not in tools and str(name) != READONLY_DELEGATION_TOOL
                }
            )
        ),
    )
    return ChildPlanOutcome(plan)


def authorization_payload(plan: ChildPlan) -> Mapping[str, Any]:
    """落库/回传用的中立形状：工具、预算、深度与资料引用（不含任何凭据）。"""

    return {
        "profile": plan.profile,
        "tools": list(plan.tools),
        "material_refs": list(plan.material_refs),
        "budget_unit": plan.budget_unit,
        "budget_amount": plan.budget_amount,
        "max_depth": plan.max_depth,
        "result_schema": dict(plan.authorization.result_schema),
        "dropped_tools": list(plan.dropped_tools),
    }
