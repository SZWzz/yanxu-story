"""H50-11（执行单元骨架）：记录 run → 完成任务 → 结算绑定 → 验收落库。

不调用模型：这里只证明"控制事实链"能闭合——这是前面两次探针撞到的前置条件
（验收要 Task completed + run；结算要 QuiescenceProof 的 run 事实）。
"""

from __future__ import annotations

import asyncio
import dataclasses
from pathlib import Path

from backend.agent_control_store import AgentControlStore
from backend.agent_plan_service import AgentPlanService, PlanActor
from backend.agent_runtime.deployment import build_frozen_deployment
from backend.agent_runtime.execution_binding import (
    HostExecutionBindingResolver,
    live_deployment_facts,
)
from backend.agent_runtime.plan_dispatch import claim_ready_step
from backend.agent_runtime.step_run import complete_task, record_run
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from test_h50_execution_binding import _context
from test_h50_plan_service import _plan_definition
from yanxu_harness.plans.acceptance import (
    AcceptanceCoordinator,
    AcceptanceResult,
    EvidenceSnapshot,
    VerificationDecision,
    VerifierRegistry,
)
from yanxu_harness.plans.bindings import ExecutionEnvelope, VersionedRef


def _scene(tmp_path: Path, flow=None):
    async def body():
        story = StoryStateStore(tmp_path, project_id="alpha")
        AgentStore(story)
        control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
        service = AgentPlanService(
            control, actor=PlanActor(principal="author:alpha", project_id="alpha")
        )
        context = _context(tmp_path)
        registry = build_story_tool_registry()
        deployment = await build_frozen_deployment(
            registry, context, namespace="alpha", authorization_scope="author", config_revision="v1"
        )
        facts = live_deployment_facts(
            registry, context, workspace_identity="project:alpha", workspace_version="v1"
        )
        envelope = ExecutionEnvelope(
            profile_ref=VersionedRef("profile:default", "1"),
            workspace_ref=VersionedRef(facts.workspace_identity, facts.workspace_version),
            policy_ref=VersionedRef("policy:author", "1"),
            deployment_ref=VersionedRef("deployment:local", deployment.fingerprint),
            budget_ref=VersionedRef("budget:step", "1"),
        )
        definition = dataclasses.replace(_plan_definition(), execution_envelope=envelope)
        created = await service.create_candidate(definition, request_id="r1")
        plan_id = created.record.plan_id
        reviewed = await service.request_review(
            plan_id, expected_control_version=created.record.control_version, request_id="r2"
        )
        await service.decide_approval(
            plan_id,
            decision="approved",
            decision_id="d1",
            expected_control_version=reviewed.record.control_version,
            request_id="r3",
            draft=reviewed,
            approval_policy_version="1",
        )
        resolver = HostExecutionBindingResolver(
            lambda: facts, deployment_fingerprint=deployment.fingerprint
        )
        claim = await claim_ready_step(
            control._store,
            namespace="alpha",
            plan_id=plan_id,
            step_id="gather",
            principal="author:alpha",
            holder="worker-1",
            request_id="req-claim",
            resolver=resolver,
        )
        try:
            await (flow or body_flow)(control, service, claim, plan_id)
        finally:
            await deployment.aclose()
            control.close()

    async def body_flow(control, service, claim, plan_id) -> None:
        store = control._store
        # claim 已经把 task/binding 绑到同一个 run id（实测），run 快照必须自报 run_id/namespace/session/status。
        run_id = getattr(claim.binding, "run_id", "") or f"run-{claim.claim.task_id}"
        version = await record_run(
            store,
            run_id=run_id,
            state={
                "run_id": run_id,
                "namespace": claim.binding.namespace,
                "session_id": getattr(claim.task, "session_id", ""),
                "status": "completed",
                "step": "gather",
            },
        )
        assert version == 1

        await complete_task(store, claim.claim.task_id, reason="work_completed")

        # 正常路径**不**结算绑定：`settle_plan_binding` 只在 replan/cancel 期间有效（实测）。

        verifiers = VerifierRegistry()

        async def verifier(criterion, evidence) -> VerificationDecision:  # noqa: ANN001
            # 包的调用约定：verifier(criterion, evidence)（两个位置参数）。
            return VerificationDecision(AcceptanceResult.ACCEPTED, "candidate_present")

        verifiers.register("plan.candidate_present", "1", verifier)

        async def reader(binding, task, run) -> EvidenceSnapshot:  # noqa: ANN001
            return EvidenceSnapshot(
                namespace=binding.namespace,
                plan_id=binding.plan_id,
                revision=binding.revision,
                step_id=binding.step_id,
                binding_id=binding.binding_id,
                task_id=str(getattr(task, "task_id", "")),
                run_id=run_id,
                run_version=version,
                evidence_refs=("artifact:outline",),
                payload={"candidate": "outline"},
            )

        coordinator = AcceptanceCoordinator(store, reader, verifiers)
        records = await coordinator.accept_step(
            "alpha", plan_id, "gather", request_id="req-accept", principal="author:alpha"
        )
        assert records
        acceptances = tuple(await store.read_plan_acceptances("alpha", plan_id))
        assert len(acceptances) == 1
        first = acceptances[0]
        assert str(getattr(first, "result", "")) in {"accepted", "AcceptanceResult.ACCEPTED"}

        # 这一步验收后，下一步（outline）成为 ready 候选。
        page = await store.read_ready_steps("alpha")
        assert any(item.step_id == "outline" for item in page.candidates)

    asyncio.run(asyncio.wait_for(body(), timeout=120))


def test_the_run_binding_and_acceptance_chain_closes(tmp_path: Path) -> None:
    _scene(tmp_path)


def test_cancel_settles_the_binding_then_finalizes(tmp_path: Path) -> None:
    """取消路径才允许结算绑定：领取消 → Task 终态 → settle → finalize。"""

    async def flow(control, service, claim, plan_id) -> None:
        store = control._store
        current = await service.read(plan_id)
        await service.cancel(
            plan_id,
            reason="作者取消",
            expected_control_version=current.record.control_version,
            request_id="req-cancel",
        )
        cancelling = await service.read(plan_id)
        cancellation = await store.claim_plan_cancellation(
            claim.claim.task_id, holder="worker-1", ttl_seconds=60.0
        )
        assert cancellation is not None
        await complete_task(store, claim.claim.task_id, reason="work_completed")

        run_id = getattr(claim.binding, "run_id", "")
        version = await record_run(
            store,
            run_id=run_id,
            state={
                "run_id": run_id,
                "namespace": claim.binding.namespace,
                "session_id": getattr(claim.task, "session_id", ""),
                "status": "completed",
            },
        )
        # 每一步控制动作都会推进 control_version：结算/终结前都要重新读。
        before_settle = await service.read(plan_id)
        await settle_after_run(
            store,
            claim.binding,
            run_id=run_id,
            run_state={"status": "completed"},
            run_version=version,
            expected_control_version=before_settle.record.control_version,
            request_id="req-settle",
            principal="author:alpha",
        )
        before_final = await service.read(plan_id)
        record = await store.finalize_plan_cancellation(
            "alpha",
            plan_id,
            expected_control_version=before_final.record.control_version,
            request_id="req-final",
            principal="author:alpha",
        )
        assert str(getattr(record, "status", "")) in {"cancelled", "PlanStatus.CANCELLED"}

    _scene(tmp_path, flow)


from backend.agent_runtime.step_run import settle_after_run  # noqa: E402
