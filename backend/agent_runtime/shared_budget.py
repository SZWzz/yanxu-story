"""H50-07（第二片）：宿主侧"每个派生 scope 都必须有策略"的唯一预算入口。

实测（`tests/test_h50_shared_budget.py::test_a_missing_policy_is_not_silently_unlimited` 的第一版）：
`TypedBudgetStore.reserve_typed_budget_dispatch` 只对**写了 policy 的 owner** 生效 ——
某个派生 scope 没有策略时它**不会**拒绝，那一次请求就等于不受该 scope 约束。方案 §3.5 要求
"同一真实请求只有一份规范 reservation，同时覆盖 Plan、Task-root、child grant"，所以
"每个 scope 都必须有策略"这条得由**宿主**在预留前判定，不能指望包替我们兜。

这个模块只做两件事，都尽量薄：

1. `required_budget_scopes(store, task_id)`：用公开读法（`read_task`、`read_plan_binding_for_task`）
   算出这条 Task 现在该有的 owner 集合 —— 不复制包内的私有推导；
2. `reserve_checked(store, dispatch)`：先要求每个 scope 有策略，再预留；预留后核对 coverage
   **没有**多出未受策略约束的 owner（多出就释放并拒绝）。

child grant 的 scope 仍由包的 `_derive_budget_scopes_locked` 推导（这里只按已知父亲链核对策略是否齐），
"child 不创造额外根额度"要等 H50-08 真正接父子派发时再证。
"""

from __future__ import annotations

from typing import Any, Sequence

from yanxu_harness.tasks.budgets import BudgetOwnerRef
from yanxu_harness.tasks.typed_budget_store import TypedBudgetDispatch, TypedBudgetReservation

__all__ = [
    "BudgetPolicyMissing",
    "required_budget_scopes",
    "reserve_checked",
]


class BudgetPolicyMissing(RuntimeError):
    """某个派生 scope 没有策略：这一笔不许当作"不受限"发出去。"""

    code = "budget_policy_missing"


async def required_budget_scopes(store: Any, task_id: str) -> tuple[BudgetOwnerRef, ...]:
    """这条 Task 现在受约束的 owner 集合（root + Plan，按已提交事实）。"""

    task = await store.read_task(task_id)
    if task is None:
        raise BudgetPolicyMissing(f"typed budget names unknown Task {task_id!r}")
    root_id = str(getattr(task, "root_task_id", "") or "") or str(task.task_id)
    owners: list[BudgetOwnerRef] = [
        BudgetOwnerRef(kind="task_root", namespace=task.namespace, owner_id=root_id)
    ]
    # Plan 绑定只在 orchestration 可用时存在；typed 预算可以在 Plan 关闭时单独使用
    # （路线 A 收紧版），此时根 owner 就是全部 scope。
    binding = (
        await store.read_plan_binding_for_task(task_id)
        if bool(getattr(store, "orchestration_enabled", False))
        else None
    )
    if binding is not None:
        owners.append(
            BudgetOwnerRef(kind="plan", namespace=binding.namespace, owner_id=binding.plan_id)
        )
    return tuple(owners)


def _missing(
    required: Sequence[BudgetOwnerRef], policies: Sequence[Any]
) -> list[str]:
    present = {getattr(policy.owner, "key", None) for policy in policies}
    return [
        f"{getattr(owner.kind, 'value', owner.kind)}/{owner.namespace}/{owner.owner_id}"
        for owner in required
        if owner.key not in present
    ]


async def reserve_checked(
    store: Any,
    dispatch: TypedBudgetDispatch,
    *,
    now: float | None = None,
) -> TypedBudgetReservation:
    """先验策略齐备，再预留；预留后核对 coverage，多出无主策的 scope 就释放并拒绝。"""

    required = await required_budget_scopes(store, dispatch.task_id)
    policies = await store.read_budget_policies_for_task(dispatch.task_id, dispatch.run_id)
    missing = _missing(required, policies)
    if missing:
        raise BudgetPolicyMissing(
            "this dispatch has scopes without a budget policy: " + ", ".join(missing)
        )

    reservation = await store.reserve_typed_budget_dispatch(dispatch, now=now)
    # 预留之后再看一次 coverage：任何一个 owner 没有策略，这一笔就等于绕过了它。
    # 这里按**策略集合**判，而不是按 required（child grant 的 owner 从父亲链来，
    # 只要它有策略就合法）。
    policy_keys = {policy.owner.key for policy in policies}
    # `coverage` 的元素是包的类型（`BudgetScopeCoverage`），带 `.owner`；
    # 早期版本按二元组写过一次，这里两种形状都接受，免得随包的小版本漂移。
    extra = []
    for item in reservation.coverage:
        owner = getattr(item, "owner", None) or (item[0] if isinstance(item, tuple) else None)
        if owner is None:
            continue
        if owner.key not in policy_keys:
            extra.append(f"{getattr(owner.kind, 'value', owner.kind)}/{owner.namespace}/{owner.owner_id}")
    if extra:
        await store.settle_typed_budget_reservation(
            reservation.reservation_id,
            release=True,
            note="coverage included a scope without a policy",
        )
        raise BudgetPolicyMissing(
            "reservation coverage included scopes without a policy: " + ", ".join(extra)
        )
    return reservation
