"""H50-12（AC48）：拒绝后的 retry 不刷新额度。

路径：claim → run → Task completed → 验收 **REJECTED**（绑定转 rejected）→ `retry_step`
→ 账本用量保持（重试不是"重新发一份预算"）。
"""

from __future__ import annotations

import asyncio

from backend.agent_runtime.step_run import complete_task, record_run
from test_h50_shared_budget import _dispatch, _policy
from test_h50_step_run import _scene
from yanxu_harness.plans.acceptance import (
    AcceptanceCoordinator,
    AcceptanceResult,
    EvidenceSnapshot,
    VerificationDecision,
    VerifierRegistry,
)
from yanxu_harness.tasks.budgets import BudgetOwnerKind, BudgetOwnerRef


def test_rejection_then_retry_keeps_the_budget_usage(tmp_path) -> None:  # noqa: ANN001
    async def flow(control, service, claim, plan_id) -> None:  # noqa: ANN001
        store = control._store
        plan = BudgetOwnerRef(kind=BudgetOwnerKind.PLAN, namespace="alpha", owner_id=plan_id)
        await store.put_budget_policy(_policy(plan, limit=9, session_id=claim.task.session_id))
        reservation = await store.reserve_typed_budget_dispatch(_dispatch(claim, 1))
        await store.settle_typed_budget_reservation(reservation.reservation_id, actual=1)
        before = getattr(
            await store.read_typed_budget_usage(plan, "model_requests"), "used", None
        )

        run_id = claim.binding.run_id
        await record_run(
            store,
            run_id=run_id,
            state={
                "run_id": run_id,
                "namespace": "alpha",
                "session_id": claim.task.session_id,
                "status": "completed",
            },
        )
        await complete_task(store, claim.task.task_id, reason="work_completed")

        verifiers = VerifierRegistry()

        async def reject(criterion, evidence):  # noqa: ANN001
            return VerificationDecision(AcceptanceResult.REJECTED, "insufficient")

        verifiers.register("plan.candidate_present", "1", reject)

        async def reader(binding, task, run):  # noqa: ANN001
            return EvidenceSnapshot(
                namespace=binding.namespace,
                plan_id=binding.plan_id,
                revision=binding.revision,
                step_id=binding.step_id,
                binding_id=binding.binding_id,
                task_id=task.task_id,
                run_id=run.run_id,
                run_version=run.version,
                evidence_refs=("artifact:step",),
                payload={},
            )

        records = await AcceptanceCoordinator(store, reader, verifiers).accept_step(
            "alpha", plan_id, "gather", request_id="req-reject", principal="author:alpha"
        )
        assert str(getattr(records[0], "result", "")) in {
            "AcceptanceResult.REJECTED",
            "rejected",
        }

        # 拒绝会把计划置为 paused（实测 `PlanRefused: Plan is paused`）：重试前作者先恢复。
        paused = await service.read(plan_id)
        await service.resume(
            plan_id,
            expected_control_version=paused.record.control_version,
            request_id="req-resume",
        )
        current = await service.read(plan_id)
        retry = await store.retry_step(
            "alpha",
            plan_id,
            "gather",
            retries_binding_id=claim.binding.binding_id,
            expected_control_version=current.record.control_version,
            request_id="req-retry",
            principal="author:alpha",
            holder="worker-1",
            ttl_seconds=60.0,
        )
        assert retry is not None

        after = getattr(
            await store.read_typed_budget_usage(plan, "model_requests"), "used", None
        )
        assert after == before, "retry 不能刷新/重置额度"

    _scene(tmp_path, flow)
