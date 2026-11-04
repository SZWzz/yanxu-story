"""H50-11（AC41/42 的守卫面）：超时是 inconclusive，证据身份不符直接拒绝。

两条都只依赖已有控制链（run → Task completed → AcceptanceCoordinator）。
"""

from __future__ import annotations

import asyncio

import pytest

from backend.agent_runtime.step_run import complete_task, record_run
from test_h50_step_run import _scene
from yanxu_harness.plans.acceptance import (
    AcceptanceCoordinator,
    AcceptanceResult,
    EvidenceSnapshot,
    VerificationDecision,
    VerifierRegistry,
)
from yanxu_harness.plans.types import PlanRefused


async def _finish_run(store, claim) -> None:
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


def test_a_slow_verifier_is_inconclusive_not_accepted(tmp_path) -> None:  # noqa: ANN001
    async def flow(control, service, claim, plan_id) -> None:  # noqa: ANN001
        store = control._store
        await _finish_run(store, claim)
        verifiers = VerifierRegistry()

        async def slow(criterion, evidence):  # noqa: ANN001
            await asyncio.sleep(0.2)
            return VerificationDecision(AcceptanceResult.ACCEPTED, "too-late")

        verifiers.register("plan.candidate_present", "1", slow, timeout_seconds=0.02)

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
            "alpha", plan_id, "gather", request_id="req-timeout", principal="author:alpha"
        )
        assert records
        assert str(getattr(records[0], "result", "")) in {
            "AcceptanceResult.INCONCLUSIVE",
            "inconclusive",
        }
        assert getattr(records[0], "reason_code", "") in {"verifier_timeout", "evidence_missing"}

    _scene(tmp_path, flow)


def test_evidence_for_another_binding_is_refused(tmp_path) -> None:  # noqa: ANN001
    async def flow(control, service, claim, plan_id) -> None:  # noqa: ANN001
        store = control._store
        await _finish_run(store, claim)
        verifiers = VerifierRegistry()

        async def verifier(criterion, evidence):  # noqa: ANN001
            return VerificationDecision(AcceptanceResult.ACCEPTED, "ok")

        verifiers.register("plan.candidate_present", "1", verifier)

        async def reader(binding, task, run):  # noqa: ANN001
            return EvidenceSnapshot(
                namespace=binding.namespace,
                plan_id=binding.plan_id,
                revision=binding.revision,
                step_id=binding.step_id,
                binding_id="binding-from-another-run",  # 身份不符
                task_id=task.task_id,
                run_id=run.run_id,
                run_version=run.version,
                evidence_refs=("artifact:step",),
                payload={},
            )

        with pytest.raises(PlanRefused) as refusal:
            await AcceptanceCoordinator(store, reader, verifiers).accept_step(
                "alpha", plan_id, "gather", request_id="req-mismatch", principal="author:alpha"
            )
        assert getattr(refusal.value, "reason_code", "") == "evidence_identity_mismatch"

    _scene(tmp_path, flow)
