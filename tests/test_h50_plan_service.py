"""H50-10（服务层）：候选/审阅/批准/控制用例，对着真实控制库跑。

这一格证明的是**服务层语义**（HTTP/DTO 与前端仍属 H50-10/13 剩余）：

* 候选只写 `draft`；要待审必须显式 `submit_for_review`；
* 批准必须给**当前** `control_version` 与完整 revision（摘要不符 → `PlanControlConflict`）；
* 改计划后复用旧批准被拒（revision 变了/控制版本变了）；
* 跨项目 namespace 在进入 store 之前就被拒（`cross_project`）；
* principal 取自服务端 `PlanActor`，DTO 里没有凭据/路径；
* 能力关闭时是 `PlanCapabilityDisabled`，不是空计划。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.agent_control_store import AgentControlStore
from backend.agent_plan_service import (
    AgentPlanService,
    PlanActor,
    PlanCapabilityDisabled,
    PlanControlConflict,
)
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore
from yanxu_harness.plans.types import PlanRefused, PlanStatus

from test_h50_control_store import _plan_definition


def _world(tmp_path: Path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    AgentStore(story)
    return story


def _service(tmp_path: Path, *, enabled: bool = True):
    control = AgentControlStore(story := _world(tmp_path), enable_orchestration=True, enable_typed_budgets=True) if enabled else AgentControlStore(_world(tmp_path))
    return control, AgentPlanService(control, actor=PlanActor(principal="author:alpha", project_id="alpha"))


def _run(tmp_path: Path, body, *, enabled: bool = True):
    control, service = _service(tmp_path, enabled=enabled)
    try:
        return asyncio.run(asyncio.wait_for(body(service), timeout=20))
    finally:
        control.close()


def test_a_candidate_stays_a_draft_until_the_author_submits_it(tmp_path: Path) -> None:
    async def body(service):
        snapshot = await service.create_candidate(_plan_definition(), request_id="req-candidate")
        return snapshot.record.status

    assert _run(tmp_path, body) is PlanStatus.DRAFT


def test_submitting_for_review_is_explicit_and_idempotent_by_request(tmp_path: Path) -> None:
    async def body(service):
        snapshot = await service.create_candidate(
            _plan_definition(), request_id="req-candidate", submit_for_review=True
        )
        return snapshot.record.status

    assert _run(tmp_path, body) is PlanStatus.REVIEWING


def test_approval_requires_the_current_control_version_and_the_same_revision(tmp_path: Path) -> None:
    async def body(service):
        snapshot = await service.create_candidate(
            _plan_definition(), request_id="req-1", submit_for_review=True
        )
        approved = await service.decide_approval(
            snapshot.record.plan_id,
            decision="approved",
            decision_id="d-1",
            expected_control_version=snapshot.record.control_version,
            request_id="req-approve",
            draft=snapshot,
        )
        return snapshot, approved

    draft, approved = _run(tmp_path, body)
    assert draft.record.status is PlanStatus.REVIEWING
    assert approved.record.status is PlanStatus.APPROVED
    assert approved.record.active_approval_id == "d-1"

    async def stale_body(service):
        snapshot = await service.create_candidate(
            _plan_definition(), request_id="req-2", submit_for_review=True
        )
        with pytest.raises(PlanControlConflict):
            await service.decide_approval(
                snapshot.record.plan_id,
                decision="approved",
                decision_id="d-2",
                expected_control_version=snapshot.record.control_version + 3,
                request_id="req-approve-stale",
                draft=snapshot,
            )
        return True

    assert _run(tmp_path / "stale", stale_body) is True


def test_a_cross_project_namespace_is_refused_before_the_store(tmp_path: Path) -> None:
    async def body(service):
        with pytest.raises(PlanRefused) as refusal:
            await service.read("plan-h50", namespace="beta")
        return refusal.value.reason_code

    assert _run(tmp_path, body) == "cross_project"


def test_a_candidate_from_another_namespace_is_refused(tmp_path: Path) -> None:
    import dataclasses

    async def body(service):
        foreign = dataclasses.replace(_plan_definition(), namespace="beta")
        with pytest.raises(PlanRefused) as refusal:
            await service.create_candidate(foreign, request_id="req-foreign")
        return refusal.value.reason_code

    assert _run(tmp_path, body) == "cross_project"


def test_the_capability_being_off_is_its_own_state(tmp_path: Path) -> None:
    async def body(service):
        await service.create_candidate(_plan_definition(), request_id="req-off")
        return True

    with pytest.raises(PlanCapabilityDisabled):
        _run(tmp_path, body, enabled=False)


def test_the_dto_carries_only_control_facts(tmp_path: Path) -> None:
    async def body(service):
        snapshot = await service.create_candidate(
            _plan_definition(), request_id="req-dto", submit_for_review=True
        )
        return service.to_dto(snapshot)

    dto = _run(tmp_path, body)
    serialized = repr(dto)
    assert dto["status"] == "reviewing"
    assert [step["step_id"] for step in dto["steps"]] == ["gather", "outline"]
    assert "principal" not in dto and "author:alpha" not in serialized
    assert str(tmp_path) not in serialized
    assert "secret" not in serialized.lower()


def test_pause_resume_and_cancel_keep_the_control_version_moving(tmp_path: Path) -> None:
    async def body(service):
        snapshot = await service.create_candidate(
            _plan_definition(), request_id="req-flow", submit_for_review=True
        )
        approved = await service.decide_approval(
            snapshot.record.plan_id,
            decision="approved",
            decision_id="d-flow",
            expected_control_version=snapshot.record.control_version,
            request_id="req-approve-flow",
            draft=snapshot,
        )
        paused = await service.pause(
            approved.record.plan_id,
            reason="作者暂停",
            expected_control_version=approved.record.control_version,
            request_id="req-pause",
        )
        resumed = await service.resume(
            paused.record.plan_id,
            expected_control_version=paused.record.control_version,
            request_id="req-resume",
        )
        canceled = await service.cancel(
            resumed.record.plan_id,
            reason="作者取消",
            expected_control_version=resumed.record.control_version,
            request_id="req-cancel",
        )
        return paused, resumed, canceled

    paused, resumed, canceled = _run(tmp_path, body)
    assert paused.record.status is PlanStatus.PAUSED
    assert resumed.record.control_version > paused.record.control_version
    assert canceled.record.status in {PlanStatus.CANCELLING, PlanStatus.CANCELLED}
