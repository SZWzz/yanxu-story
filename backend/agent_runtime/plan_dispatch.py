"""H50-11（第一片）：把"批准的 Plan 步骤"落成 Task + 执行绑定 + claim + fence。

为什么必须有这一片：`StepContextAssembler` 只接受**已经绑定**的步骤（它读
`read_plan_bindings`），而 H50-10 的批准只推进计划状态，不建绑定 —— 实测批准后
`read_plan_bindings` 仍是 0 条。所以"批准 → 可执行"之间缺一个原子动作，正是包里
`claim_plan_step_with_execution_binding`：解析在存储之外，绑定与 claim 在**同一个事务**里提交。

这里只做调度侧的**一次** claim：找一个 ready 候选 → 用 H50-06 的 resolver 解析实际部署 →
原子 claim。执行（真派发）与验收仍属 H50-11 其余片。
"""

from __future__ import annotations

from typing import Any

from yanxu_harness.plans.bindings import (
    ExecutionBindingReferences,
    ExecutionBindingRequest,
    step_binding_id,
)
from yanxu_harness.plans.types import PlanRefused


async def _read_plan_definition(store: Any, namespace: str, plan_id: str) -> Any:
    snapshot = await store.read_plan(namespace, plan_id)
    if snapshot is None:
        raise PlanRefused("unknown_plan", f"no plan {plan_id} in {namespace}")
    return snapshot.definition


async def find_ready_candidate(
    store: Any, namespace: str, *, plan_id: str, step_id: str, limit: int = 64, max_pages: int = 4
) -> Any | None:
    """在有限页数内找这个步骤的 ready 候选；翻页游标不会漏掉后续计划。"""

    cursor: str | None = None
    for _ in range(max_pages):
        page = await store.read_ready_steps(namespace, limit=limit, cursor=cursor)
        for candidate in page.candidates:
            if candidate.plan_id == plan_id and candidate.step_id == step_id:
                return candidate
        cursor = page.next_cursor
        if cursor is None:
            return None
    return None


def _binding_request(definition: Any, candidate: Any, *, principal: str) -> ExecutionBindingRequest:
    envelope = definition.execution_envelope
    return ExecutionBindingRequest(
        namespace=candidate.namespace,
        session_id=definition.session_id,
        plan_id=candidate.plan_id,
        revision=candidate.revision,
        step_id=candidate.step_id,
        binding_id=step_binding_id(
            candidate.namespace, candidate.plan_id, candidate.revision, candidate.step_id, ""
        ),
        retries_binding_id="",
        definition_digest=candidate.definition_digest,
        envelope_digest=definition.envelope_digest,
        references=ExecutionBindingReferences(
            profile_ref=envelope.profile_ref,
            workspace_ref=envelope.workspace_ref,
            policy_ref=envelope.policy_ref,
            deployment_ref=envelope.deployment_ref,
            budget_ref=envelope.budget_ref,
        ),
        principal_ref=principal,
    )


async def claim_ready_step(
    store: Any,
    *,
    namespace: str,
    plan_id: str,
    step_id: str,
    principal: str,
    holder: str,
    request_id: str,
    resolver: Any,
    ttl_seconds: float = 120.0,
    resolved_out: list[Any] | None = None,
) -> Any:
    """绑定 + Task + INITIAL + claim + fence 一次提交；拿不到 ready 候选就拒绝。

    `resolved_out` 让生产驱动拿到**同一次**解析结果（guard 要用它比对实际部署），
    而不是再解析一遍 —— 二次解析会在两次读取之间引入漂移窗口。
    """

    candidate = await find_ready_candidate(store, namespace, plan_id=plan_id, step_id=step_id)
    if candidate is None:
        raise PlanRefused("step_not_ready", f"{plan_id}/{step_id} is not a ready step")
    definition = await _read_plan_definition(store, namespace, plan_id)
    request = _binding_request(definition, candidate, principal=principal)
    resolved = await resolver.resolve(request)
    if resolved_out is not None:
        resolved_out.append(resolved)
    # retry 准入的新 binding 由包的 `retry_step` 建 Task，但没有（也拿不到）持久
    # execution binding；再用 bound claim 会被包以 `execution_binding_missing` 拒绝。
    # 这种唯一已知窗口用普通 claim 领同一个 Task；guard 仍用本次解析结果比对部署。
    bindings = await store.read_plan_bindings(namespace, plan_id, candidate.revision)
    latest = next(
        (
            item
            for item in reversed(bindings)
            if item.step_id == step_id and str(item.binding_status) == "admitted"
        ),
        None,
    )
    if latest is not None and getattr(latest, "retries_binding_id", ""):
        stored = await store.read_plan_execution_binding_for_task(latest.task_id)
        if stored is None:
            return await store.claim_plan_step(
                candidate,
                expected_control_version=candidate.control_version,
                request_id=request_id,
                principal=principal,
                holder=holder,
                ttl_seconds=ttl_seconds,
            )
    return await store.claim_plan_step_with_execution_binding(
        candidate,
        binding_request=request,
        resolved_binding=resolved,
        expected_control_version=candidate.control_version,
        request_id=request_id,
        principal=principal,
        holder=holder,
        ttl_seconds=ttl_seconds,
    )


__all__ = ["claim_ready_step", "find_ready_candidate"]
