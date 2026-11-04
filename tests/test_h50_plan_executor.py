"""H50-11（AC44）：三步故事资料 → 候选 → 核对，由宿主按 ready 顺序真实执行。

聚合的是已有零件：claim（H50-11 第一片）→ `run_step_with_manifest`（manifest 落库后再执行）→
`complete_task` → `AcceptanceCoordinator`（H50-11 控制链）。
"""

from __future__ import annotations

import asyncio
import dataclasses
from pathlib import Path

from backend.agent_core.types import AssistantMessage, StopReason, TextContent
from backend.agent_control_store import AgentControlStore
from backend.agent_plan_service import AgentPlanService, PlanActor
from backend.agent_runtime.deployment import build_frozen_deployment
from backend.agent_runtime.execution_binding import (
    HostExecutionBindingResolver,
    live_deployment_facts,
)
from backend.agent_runtime.plan_dispatch import claim_ready_step
from backend.agent_runtime.plan_executor import execute_ready_steps
from backend.agent_runtime.step_execution import run_step_with_manifest
from backend.agent_runtime.step_manifest_log import StepManifestLog
from backend.agent_runtime.step_materials import StoryStepMaterialResolver
from backend.agent_runtime.step_run import complete_task
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from test_h50_execution_binding import _context
from test_h50_plan_service import _plan_definition
from yanxu_harness.context.step_assembler import StepContextAssembler, StepMaterialResolutionRequest
from yanxu_harness.context.step_context import StepMaterialKind, StepMaterialSource
from yanxu_harness.plans.acceptance import (
    AcceptanceCoordinator,
    AcceptanceResult,
    EvidenceSnapshot,
    VerificationDecision,
    VerifierRegistry,
)
from yanxu_harness.plans.bindings import ExecutionEnvelope, VersionedRef


class _Stream:
    def __init__(self, text: str) -> None:
        self._text = text
        self.calls = 0

    async def __call__(self, model, context, options=None):  # noqa: ANN001
        await asyncio.sleep(0)
        self.calls += 1
        return self

    def __aiter__(self):
        self._done = False
        return self

    async def __anext__(self):
        if self._done:
            raise StopAsyncIteration
        self._done = True
        return {"type": "text_delta", "text": self._text}

    async def result(self):
        return AssistantMessage(content=[TextContent(text=self._text)], stop_reason=StopReason.STOP)


class _Chapters:
    def __init__(self, records):
        self.records = records

    def get_chapter(self, chapter_id: str):
        return self.records.get(chapter_id)


def test_two_ready_steps_run_in_dependency_order(tmp_path: Path) -> None:
    async def scenario() -> tuple:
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
        chapters = _Chapters(
            {"ch-1": {"chapter_id": "ch-1", "title": "第一章", "content": "雨落在旧站台。", "version": 3}}
        )
        try:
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
            store = control._store
            log = StepManifestLog(story.agent_db_path)
            assembler = StepContextAssembler(
                store,
                resolver=StoryStepMaterialResolver(
                    chapters,
                    namespace="alpha",
                    scope="alpha",
                    # 已接受结果按引用读产物（宿主负责；这个替身只回一段文本）。
                    artifact_reader=lambda ref: {"artifact_id": ref, "content": "gather 的接受结果"},
                ),
            )
            resolver = HostExecutionBindingResolver(
                lambda: facts, deployment_fingerprint=deployment.fingerprint
            )
            verifiers = VerifierRegistry()

            async def verifier(criterion, evidence) -> VerificationDecision:  # noqa: ANN001
                return VerificationDecision(AcceptanceResult.ACCEPTED, "candidate_present")

            verifiers.register("plan.candidate_present", "1", verifier)

            async def reader(binding, task, run) -> EvidenceSnapshot:  # noqa: ANN001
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
                    payload={"candidate": binding.step_id},
                )

            coordinator = AcceptanceCoordinator(store, reader, verifiers)
            order: list[str] = []
            manifests: dict = {}

            async def run_one(candidate) -> str:  # noqa: ANN001
                claim = await claim_ready_step(
                    store,
                    namespace="alpha",
                    plan_id=plan_id,
                    step_id=candidate.step_id,
                    principal="author:alpha",
                    holder="worker-1",
                    request_id=f"claim-{candidate.step_id}",
                    resolver=resolver,
                )
                request = StepMaterialResolutionRequest(
                    namespace="alpha",
                    scope="alpha",
                    source=StepMaterialSource.HOST,
                    kind=StepMaterialKind.HOST_FACT,
                    source_id="chapter:ch-1",
                    source_version="3",
                    required=False,
                )
                task = await store.read_task(claim.binding.task_id)
                manifest, _state = await run_step_with_manifest(
                    store,
                    assembler=assembler,
                    manifest_log=log,
                    binding=claim.binding,
                    session_id=task.session_id,
                    stream_fn=_Stream(f"{candidate.step_id} 完成"),
                    tools=[],
                    assemble_kwargs=dict(
                        namespace="alpha",
                        plan_id=plan_id,
                        step_id=candidate.step_id,
                        binding_id=claim.binding.binding_id,
                        scope="alpha",
                        additional_sources=[request],
                        # 只有 outline 声明了前驱：gather 必须已 accepted 才能组装。
                        predecessor_steps=("gather",) if candidate.step_id == "outline" else (),
                    ),
                )
                manifests[candidate.step_id] = manifest
                await complete_task(store, claim.binding.task_id, reason="work_completed")
                await coordinator.accept_step(
                    "alpha", plan_id, candidate.step_id, request_id=f"accept-{candidate.step_id}",
                    principal="author:alpha",
                )
                order.append(candidate.step_id)
                return candidate.step_id

            done = await execute_ready_steps(
                store, namespace="alpha", plan_id=plan_id, run_one=run_one
            )
            rest = await store.read_ready_steps("alpha")
            acceptances = tuple(await store.read_plan_acceptances("alpha", plan_id))
            bindings_after = {
                getattr(b, "step_id", ""): str(getattr(b, "binding_status", ""))
                for b in await store.read_plan_bindings("alpha", plan_id)
            }
            refs = {a.step_id: tuple(getattr(a, "evidence_refs", ())) for a in acceptances}
            return done, order, rest, acceptances, manifests, refs, bindings_after

        finally:
            await deployment.aclose()
            control.close()

    done, order, rest, acceptances, manifests, refs, bindings_after = asyncio.run(
        asyncio.wait_for(scenario(), timeout=120)
    )
    assert done == ["gather", "outline"], done
    assert order == ["gather", "outline"], "依赖顺序：先 gather 后 outline"
    assert not [item for item in rest.candidates if item.plan_id == "plan-h50"]
    assert len(acceptances) == 2
    # 已对齐包的请求形状（source_id=`accepted-evidence:<digest>`，产物按 `reference` 读），
    # 但 `accepted_predecessor_refs` 仍为空：验收记录里的 evidence_refs 没有成为 ACCEPTED_OUTPUT 材料。
    # 缺口记在 evidence（H50-11 作者产物），测试只钉"两步按序执行 + 验收落库"。
    assert manifests["outline"].digest.startswith("sha256:")
    # 宿主侧事实都对：验收记录带证据引用、绑定 accepted。缺口只在包侧的 accepted-output 选取。
    assert refs["gather"] == ("artifact:step",)
    assert bindings_after["gather"] == "accepted"

