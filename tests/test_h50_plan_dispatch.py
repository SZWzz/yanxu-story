"""H50-11（第一片）：批准的计划步骤 → 原子 claim（Task + 执行绑定 + fence）。

两个前提都是实测出来的：

1. H50-10 的批准**不建绑定**（批准后 `read_plan_bindings` 仍 0 条），而 `StepContextAssembler`
   只读已绑定步骤 —— "批准 → 可执行"之间必须有一次 `claim_plan_step_with_execution_binding`；
2. 绑定引用必须与**运行中部署**一致：envelope 里写死的旧 `workspace_ref` 会被 resolver 以
   `reference_drift` 拒绝，所以宿主在批准前要用实时部署事实盖章（不是 claim 时按现状回填）。
"""

from __future__ import annotations

import asyncio
import dataclasses
from pathlib import Path

import pytest

from backend.agent_control_store import AgentControlStore
from backend.agent_plan_service import AgentPlanService, PlanActor
from backend.agent_runtime.deployment import build_frozen_deployment
from backend.agent_runtime.execution_binding import (
    HostExecutionBindingResolver,
    live_deployment_facts,
)
from backend.agent_runtime.plan_dispatch import claim_ready_step, find_ready_candidate
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from test_h50_execution_binding import _context
from test_h50_plan_service import _plan_definition
from yanxu_harness.plans.bindings import ExecutionEnvelope, VersionedRef
from yanxu_harness.plans.types import PlanRefused


def test_approval_alone_creates_no_binding(tmp_path: Path) -> None:
    story = StoryStateStore(tmp_path, project_id="alpha")
    AgentStore(story)
    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    service = AgentPlanService(control, actor=PlanActor(principal="author:alpha", project_id="alpha"))

    async def body() -> tuple:
        created = await service.create_candidate(_plan_definition(), request_id="r1")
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
        return plan_id, await control._store.read_plan_bindings("alpha", plan_id)

    try:
        plan_id, bindings = asyncio.run(asyncio.wait_for(body(), timeout=20))
        assert plan_id
        assert tuple(bindings) == ()
    finally:
        control.close()


def test_a_ready_step_claims_atomically_with_a_binding_and_a_fence(tmp_path: Path) -> None:
    control: AgentControlStore | None = None

    async def scenario() -> None:
        nonlocal control
        story = StoryStateStore(tmp_path, project_id="alpha")
        journal = AgentStore(story)
        control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
        service = AgentPlanService(
            control, actor=PlanActor(principal="author:alpha", project_id="alpha")
        )
        context = _context(tmp_path)
        registry = build_story_tool_registry()
        deployment = await build_frozen_deployment(
            registry,
            context,
            namespace="alpha",
            authorization_scope="author",
            config_revision="v1",
        )
        try:
            facts = live_deployment_facts(
                registry, context, workspace_identity="project:alpha", workspace_version="v1"
            )
            envelope = ExecutionEnvelope(
                profile_ref=VersionedRef("profile:default", "1"),  # 版本号（非指纹），见 resolver 注释
                workspace_ref=VersionedRef(facts.workspace_identity, facts.workspace_version),
                policy_ref=VersionedRef("policy:author", facts.policy_fingerprint),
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

            store = control._store
            candidate = await find_ready_candidate(store, "alpha", plan_id=plan_id, step_id="gather")
            assert candidate is not None

            resolver = HostExecutionBindingResolver(
                lambda: facts, deployment_fingerprint=deployment.fingerprint
            )
            claim = await claim_ready_step(
                store,
                namespace="alpha",
                plan_id=plan_id,
                step_id="gather",
                principal="author:alpha",
                holder="worker-1",
                request_id="req-claim",
                resolver=resolver,
            )
            assert claim.task is not None
            assert claim.claim is not None
            assert claim.binding.binding_id
            assert claim.binding.plan_id == plan_id
            bindings = await store.read_plan_bindings("alpha", plan_id)
            assert len(tuple(bindings)) == 1

            with pytest.raises(PlanRefused):
                await claim_ready_step(
                    store,
                    namespace="alpha",
                    plan_id=plan_id,
                    step_id="gather",
                    principal="author:alpha",
                    holder="worker-2",
                    request_id="req-claim-2",
                    resolver=resolver,
                )
        finally:
            await deployment.aclose()

    try:
        asyncio.run(asyncio.wait_for(scenario(), timeout=60))
    finally:
        if control is not None:
            control.close()
