"""H50-12（AC45/48）：崩溃窗口的判定表。

同一个绑定在四个阶段分别给出 `dispatch → settle_task → accept → done`；
中途状态（run 非 completed）只允许 `wait`，绝不"重发"。
"""

from __future__ import annotations

import asyncio

from backend.agent_runtime.step_recovery import inspect_step
from backend.agent_runtime.step_run import complete_task, record_run
from test_h50_acceptance_guards import _finish_run
from test_h50_step_run import _scene
from yanxu_harness.plans.acceptance import (
    AcceptanceCoordinator,
    AcceptanceResult,
    EvidenceSnapshot,
    VerificationDecision,
    VerifierRegistry,
)


def test_the_recovery_decision_walks_from_dispatch_to_done(tmp_path) -> None:  # noqa: ANN001
    async def flow(control, service, claim, plan_id) -> None:  # noqa: ANN001
        store = control._store
        binding = claim.binding

        assert (await inspect_step(store, binding))["action"] == "dispatch"

        run_id = binding.run_id
        await record_run(
            store,
            run_id=run_id,
            state={"run_id": run_id, "namespace": "alpha", "session_id": claim.task.session_id,
                   "status": "running"},
        )
        assert (await inspect_step(store, binding))["action"] == "wait", "在飞/未知不能重发"

        # 阶段事实并入判定：entered 过就要在结果里体现（调度据此不退款、不重发）。
        from backend.agent_runtime.dispatch_phases import DispatchPhaseLog

        log = DispatchPhaseLog(store.path)
        log.record(run_id, "provider_entered")
        observed = await inspect_step(store, binding, phase_log=log)
        assert observed["entered"] is True

        # 同一个 run 推进到 completed（版本 +1）
        current = await store.load_run(run_id)
        await store.save_run(
            run_id,
            {"run_id": run_id, "namespace": "alpha", "session_id": claim.task.session_id,
             "status": "completed"},
            expected_version=getattr(current, "version", 1),
        )
        assert (await inspect_step(store, binding))["action"] == "settle_task"

        await complete_task(store, claim.task.task_id, reason="work_completed")
        assert (await inspect_step(store, binding))["action"] == "accept"

        verifiers = VerifierRegistry()

        async def ok(criterion, evidence):  # noqa: ANN001
            return VerificationDecision(AcceptanceResult.ACCEPTED, "ok")

        verifiers.register("plan.candidate_present", "1", ok)

        async def reader(inner_binding, task, run):  # noqa: ANN001
            return EvidenceSnapshot(
                namespace=inner_binding.namespace,
                plan_id=inner_binding.plan_id,
                revision=inner_binding.revision,
                step_id=inner_binding.step_id,
                binding_id=inner_binding.binding_id,
                task_id=task.task_id,
                run_id=run.run_id,
                run_version=run.version,
                evidence_refs=("artifact:step",),
                payload={},
            )

        await AcceptanceCoordinator(store, reader, verifiers).accept_step(
            "alpha", plan_id, "gather", request_id="req-accept", principal="author:alpha"
        )
        assert (await inspect_step(store, binding))["action"] == "done"

    _scene(tmp_path, flow)
