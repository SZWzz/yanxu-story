"""H50-09/11：Step context manifest 在**派发前**组装（AC36–37 的第一半）。

前提：H50-11 的 claim 建好绑定后，`StepContextAssembler`（包内）只读已绑定步骤，所以这里
用真实控制库当 plan reader、用 `StoryStepMaterialResolver` 当宿主 source adapter。

覆盖：manifest 落定（materials/decisions/digest）、必需源缺失→整步拒绝、必需源在组装期被改动→
`required_material_changed_during_assembly`。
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
from backend.agent_runtime.plan_dispatch import claim_ready_step
from backend.agent_runtime.step_materials import StoryStepMaterialResolver
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from test_h50_execution_binding import _context
from test_h50_plan_service import _plan_definition
from yanxu_harness.context.step_assembler import StepContextAssembler, StepMaterialResolutionRequest
from yanxu_harness.context.step_context import StepMaterialKind, StepMaterialSource
from yanxu_harness.context.step_preparation import StepContextRefused
from yanxu_harness.plans.bindings import ExecutionEnvelope, VersionedRef


class _Chapters:
    """宿主故事库的替身：只实现 get_chapter，正文由 note_reader 提供。"""

    def __init__(self, records: dict[str, dict]) -> None:
        self.records = records

    def get_chapter(self, chapter_id: str):
        return self.records.get(chapter_id)


class _ChangingResolver:
    """在 resolve 之后偷偷改资料：用来触发组装期的 recheck 失败。"""

    def __init__(self, inner, chapters: _Chapters, chapter_id: str) -> None:
        self._inner = inner
        self._chapters = chapters
        self._chapter_id = chapter_id

    async def resolve(self, request):
        resolution = await self._inner.resolve(request)
        self._chapters.records[self._chapter_id] = {
            "chapter_id": self._chapter_id,
            "title": "第一章",
            "content": "作者在组装期间改了正文",
            "version": 99,
        }
        return resolution

    async def recheck(self, request, resolution):
        return await self._inner.recheck(request, resolution)


def test_the_manifest_is_assembled_before_dispatch_and_carries_our_material(tmp_path: Path) -> None:
    control: AgentControlStore | None = None

    async def scenario() -> None:
        nonlocal control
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

            assembler = StepContextAssembler(
                control._store,
                resolver=StoryStepMaterialResolver(chapters, namespace="alpha", scope="alpha"),
            )
            request = StepMaterialResolutionRequest(
                namespace="alpha",
                scope="alpha",
                source=StepMaterialSource.HOST,
                kind=StepMaterialKind.HOST_FACT,
                source_id="chapter:ch-1",
                source_version="3",
                required=True,
            )
            manifest = await assembler.assemble(
                namespace="alpha",
                plan_id=plan_id,
                step_id="gather",
                binding_id=claim.binding.binding_id,
                scope="alpha",
                additional_sources=[request],
            )

            assert manifest.binding_id == claim.binding.binding_id
            assert manifest.digest.startswith("sha256:")
            assert any(
                getattr(item, "source_id", "") == "chapter:ch-1" for item in manifest.materials
            )
            assert all(
                getattr(decision, "disposition", "") != "dropped" for decision in manifest.decisions
            )

            # 同一输入重复组装：**材料**相同，但 manifest.digest 不同 —— 摘要含发布时间戳，
            # 所以"重复组装得到同一 digest"是错的假设（实测）。
            again = await assembler.assemble(
                namespace="alpha",
                plan_id=plan_id,
                step_id="gather",
                binding_id=claim.binding.binding_id,
                scope="alpha",
                additional_sources=[request],
            )
            assert [(item.source_id, item.source_digest) for item in again.materials] == [
                (item.source_id, item.source_digest) for item in manifest.materials
            ]
        finally:
            await deployment.aclose()

    try:
        asyncio.run(asyncio.wait_for(scenario(), timeout=90))
    finally:
        if control is not None:
            control.close()


def _serve(tmp_path: Path, body, *, chapters: _Chapters, wrap=None) -> None:
    """批准 + claim 一个 ready 步骤，然后把 assembler 交给 body。"""

    async def scenario() -> None:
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
            inner = StoryStepMaterialResolver(chapters, namespace="alpha", scope="alpha")
            assembler = StepContextAssembler(
                control._store, resolver=wrap(inner) if wrap else inner
            )
            await body(control._store, assembler, plan_id, claim.binding.binding_id)
        finally:
            await deployment.aclose()
            control.close()

    asyncio.run(asyncio.wait_for(scenario(), timeout=90))


def _request(source_id: str = "chapter:ch-1") -> StepMaterialResolutionRequest:
    return StepMaterialResolutionRequest(
        namespace="alpha",
        scope="alpha",
        source=StepMaterialSource.HOST,
        kind=StepMaterialKind.HOST_FACT,
        source_id=source_id,
        source_version="3",
        required=True,
    )


def test_a_missing_required_source_refuses_the_whole_step(tmp_path: Path) -> None:
    chapters = _Chapters({})

    async def body(store, assembler, plan_id, binding_id) -> None:  # noqa: ANN001
        with pytest.raises(StepContextRefused) as refusal:
            await assembler.assemble(
                namespace="alpha",
                plan_id=plan_id,
                step_id="gather",
                binding_id=binding_id,
                scope="alpha",
                additional_sources=[_request("chapter:absent")],
            )
        # 实测：resolver 抛拒绝会被 assembler 包成 material_source_failed（原因仍是"源读不到"）。
        assert refusal.value.reason_code == "material_source_failed"

    _serve(tmp_path, body, chapters=chapters)


def test_a_required_source_changed_during_assembly_refuses_the_step(tmp_path: Path) -> None:
    chapters = _Chapters(
        {"ch-1": {"chapter_id": "ch-1", "title": "第一章", "content": "雨落在旧站台。", "version": 3}}
    )

    async def body(store, assembler, plan_id, binding_id) -> None:  # noqa: ANN001
        with pytest.raises(StepContextRefused) as refusal:
            await assembler.assemble(
                namespace="alpha",
                plan_id=plan_id,
                step_id="gather",
                binding_id=binding_id,
                scope="alpha",
                additional_sources=[_request()],
            )
        assert refusal.value.reason_code == "required_material_changed_during_assembly"

    _serve(tmp_path, body, chapters=chapters, wrap=lambda inner: _ChangingResolver(inner, chapters, "ch-1"))


def _manifest_stub(digest: str = "sha256:" + "a" * 64, materials=()) -> object:
    from types import SimpleNamespace

    return SimpleNamespace(
        digest=digest,
        binding_id="binding-1",
        plan_id="plan-h50",
        step_id="gather",
        namespace="alpha",
        created_at=1.0,
        materials=materials,
    )


def test_publishing_a_manifest_is_idempotent_and_readable_by_binding(tmp_path: Path) -> None:
    from backend.agent_runtime.step_manifest_log import StepManifestLog

    log = StepManifestLog(tmp_path / "agent.sqlite3")
    material = type("M", (), {"source_id": "chapter:ch-1", "source_digest": "sha256:" + "b" * 64, "required": True})()

    digest = log.publish(_manifest_stub(materials=(material,)))
    log.publish(_manifest_stub(materials=(material,)))  # 同摘要 = 同一行

    rows = log.read("binding-1")
    assert digest.startswith("sha256:")
    assert len(rows) == 1
    assert rows[0]["material_count"] == 1
    assert rows[0]["materials"][0]["source_id"] == "chapter:ch-1"
    assert log.read("binding-other") == []


def test_a_manifest_without_a_digest_is_refused(tmp_path: Path) -> None:
    from backend.agent_runtime.step_manifest_log import StepManifestLog

    log = StepManifestLog(tmp_path / "agent.sqlite3")
    with pytest.raises(ValueError):
        log.publish(_manifest_stub(digest=""))


def test_a_refused_assembly_publishes_nothing(tmp_path: Path) -> None:
    from backend.agent_runtime.step_manifest_log import StepManifestLog, assemble_and_publish

    log = StepManifestLog(tmp_path / "agent.sqlite3")
    published: list[str] = []

    class _Refusing:
        async def assemble(self, **kwargs):  # noqa: ANN003
            raise StepContextRefused("material_source_failed", "nope", required_count=1, limit=1)

    class _Accepting:
        async def assemble(self, **kwargs):  # noqa: ANN003
            return _manifest_stub()

    with pytest.raises(StepContextRefused):
        asyncio.run(assemble_and_publish(_Refusing(), log, namespace="alpha"))
    assert log.read("binding-1") == []

    asyncio.run(assemble_and_publish(_Accepting(), log, namespace="alpha"))
    assert len(log.read("binding-1")) == 1
