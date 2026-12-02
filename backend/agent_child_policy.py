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

#: 孩子拿不到的**类别**：原始项目字节的读取入口。它们直接读工作区文件，不经过
#: `story_scope_repository` 的 POV/时点/可见性/正文版本判定 —— 「只读」不等于「在范围内」。
#: 首版只读分析走故事记录与投影，不给孩子开文件读取。
RAW_WORKSPACE_READ_CATEGORIES = ("workspace.read", "workspace.git")

#: 孩子拿不到的对话类工具：它们会**打断作者**（提问、要方向、申请能力声明）。子任务不是作者对话
#: 里的发言人，首版不允许它把问题推给作者 —— 它只能带着「缺什么」结束，由父任务决定要不要问。
CHILD_FORBIDDEN_CATEGORIES = (
    "conversation.question",
    "conversation.question.discovery",
    "conversation.story_direction",
)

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

#: RB02：孩子的工具能产出有界结果（引用）时，读回依赖必须随之进入闭包；部署里根本没有它
#: 就**在派发前**拒绝 —— 不发一个承诺可读却永远读不回的引用。
READBACK_DEPENDENCY_REASON = "bounded-tool-result-readback"
REFUSAL_READBACK_UNAVAILABLE = "child-readback-dependency-unavailable"

#: 子任务请求的视角不是父任务的收窄（换视角 / 回到全知）时的拒绝码。
REFUSAL_SCOPE_NOT_NARROWER = "child-scope-not-narrower"

#: 收窄视角但没有给出可核验的知识时点时的拒绝码。
REFUSAL_POSITION_REQUIRED = "child-scope-position-required"

#: 根任务默认请求额度：**复用既有同口径的有限上限**（`agent_harness.DEFAULT_REQUEST_LIMIT = 48`，
#: 单跑循环的真实请求上限）。父自身、全部孩子、重试/恢复/摘要共享这一个余额。
#: 为什么不是计划初稿的 32：32 < 既有单次压缩摘要上限（32）本身，一轮大上下文自动整理就会把根额度
#: 吃光，实测打红了 `test_core_service_flow` 的 1M CJK 流程（跟 “不静默降低既有能力” 相冲）。
#: 已有更低部署上限时取交集，不静默提高。
DEFAULT_ROOT_REQUEST_LIMIT = 48.0

#: 首版服务端策略的**版本标识**：任务接纳时绑定到关系行上，之后改策略不会追溯改写历史孩子。
#: 改任何默认值（深度/名额/额度/并发/只读集合）都要同时 +1。
CHILD_POLICY_VERSION = "child-policy-v1"

#: 同一根任务下**同时活动**的只读子运行上限（计划 §3.4 初值）。
#: 它和共享执行池是两层约束：池说「整个部署同时能跑几个」，这里说「一个根最多几个孩子一起跑」。
DEFAULT_CHILD_CONCURRENCY = 2


@dataclasses.dataclass(frozen=True)
class ChildRequest:
    """模型（或作者）提出的委派请求。参数由服务端校验，模型说了不算。"""

    instruction: str
    material_refs: tuple[str, ...] = ()
    requested_tools: tuple[str, ...] = ()
    budget_amount: float = 4.0
    #: SA03：请求把孩子的可见性收窄到某个视角人物（自带项目/父范围校验）。
    viewer_entity_id: str = ""
    #: SA03：收窄视角时的知识时点；父任务没有时点时必填（不静默用「最新」）。
    story_position_id: str = ""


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
    #: 服务端**自动装配**的依赖工具（不是业务读权限）：目前只有有界结果的读回依赖。
    #: 值是机器可读的来源理由（`READBACK_DEPENDENCY_REASON`），不能只写在提示词里。
    dependency_tools: Mapping[str, str] = dataclasses.field(default_factory=dict)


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
        category = str(getattr(definition, "category", ""))
        if category in CHILD_FORBIDDEN_CATEGORIES:
            # 会打断作者的工具不进孩子工具集（请求过它会出现在 `dropped_tools` 里留痕）。
            continue
        if category in RAW_WORKSPACE_READ_CATEGORIES:
            # 原始工作区字节读取绕过故事范围判定（POV/时点/可见性/正文版本），不进孩子工具集；
            # 请求过它会出现在 `dropped_tools` 里，不会被误读成「被允许过」。
            continue
        available.append(name)
    return tuple(sorted(set(available)))


def readback_dependency(registry: Any, tools: Sequence[str]) -> tuple[dict[str, str], str]:
    """算出这批孩子工具需要的**最小读回闭包**，以及不满足时的拒绝码。

    为什么由服务端装配而不是让模型每次手动申请：有界工具结果（超限就换成 head+tail+`artifact_ref`）
    是**协议层的行为**，跟这次任务说什么无关；模型看不到 `artifact_ref` 的那一段就永远读不回来。
    只加「已部署、只读的协议依赖」——不因此换来业务读范围、工具批准、文件读取或委派权限。

    返回 `(依赖名 -> 来源理由, 拒绝码)`；两者同时非空是不可能的。
    """

    from .agent_runtime.artifact_read_tool import ARTIFACT_READ_TOOL_NAME

    names = {str(name) for name in tools}
    if not names or names == {ARTIFACT_READ_TOOL_NAME}:
        # 没有业务工具（或只有它自己）时不需要额外依赖。
        return {}, ""
    known = {definition.name: definition for definition in registry.definitions()}
    definition = known.get(ARTIFACT_READ_TOOL_NAME)
    if definition is None or getattr(definition, "access", "") != "read":
        return {}, REFUSAL_READBACK_UNAVAILABLE
    return {ARTIFACT_READ_TOOL_NAME: READBACK_DEPENDENCY_REASON}, ""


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

    # RB02：读回依赖由服务端装配（已部署、只读的协议依赖），并带机器可读的来源理由；
    # 部署里没有它就不派发 —— 不发一个承诺可读却永远读不回的引用。
    dependencies, dependency_refusal = readback_dependency(registry, tools)
    if dependency_refusal:
        return ChildPlanOutcome(
            None,
            dependency_refusal,
            "这个部署里没有有界结果的读回工具：孩子的工具会产出引用，却无法读回原文；"
            "拒绝派发（不静默截断后继续声称已读全）。",
        )
    tools = tuple(sorted({*tools, *dependencies}))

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
        # 服务端加的依赖：来源理由机器可读，且不因此扩大业务读范围。
        dependency_tools=dict(dependencies),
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
        "dependency_tools": dict(plan.dependency_tools),
    }
