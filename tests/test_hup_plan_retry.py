"""AC21：生产路径里出现 rejected 步骤后，作者 retry 才会出现并且只新建一个 Task。"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from backend.agent_budget_projection import plan_budget_summary  # noqa: E402
from backend.agent_control_store import AgentControlStore  # noqa: E402
from backend.agent_plan_projection import plan_steps_projection  # noqa: E402
from backend.agent_plan_service import AgentPlanService, PlanActor  # noqa: E402
from backend.agent_service import AgentService  # noqa: E402
from backend.agent_store import AgentStore  # noqa: E402
from backend.agent_tools import build_story_tool_registry  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from core_script import core_script  # noqa: E402
from yanxu_harness.plans.types import (  # noqa: E402
    AcceptanceCriterion,
    PlanDefinition,
    StepDefinition,
)


def _story(tmp_path: Path) -> tuple[StoryStateStore, Path]:
    vault = tmp_path / "vault"
    vault.mkdir()
    return StoryStateStore(vault, project_id="alpha"), vault


def _service(story: StoryStateStore, vault: Path, scripts: list) -> AgentService:
    def factory(**_kwargs):
        if not scripts:
            raise AssertionError("unexpected extra provider call")
        return scripts.pop(0)

    return AgentService(
        lambda _project_id: story,
        lambda _project_id: vault,
        stream_fn_factory=factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )


def _plan(envelope, *, session_id: str) -> PlanDefinition:
    return PlanDefinition(
        namespace="alpha",
        session_id=session_id,
        plan_id="plan-retry",
        revision=1,
        title="一次失败后重试",
        goal="产出一段候选正文；首次失败可被作者重试。",
        execution_envelope=envelope,
        steps=(
            StepDefinition(
                step_id="draft",
                title="写候选",
                instruction="写一段至少 40 字的候选正文。",
                acceptance_criteria=(
                    AcceptanceCriterion(
                        "candidate", "plan.candidate_min_chars", "1", config={"min_chars": 40}
                    ),
                ),
            ),
        ),
    )


def test_a_declared_criterion_rejection_becomes_a_retryable_step(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)
    AgentStore(story)  # 初始化 agent.sqlite3（与宿主启动顺序一致）
    scripts = [
        core_script(output_text="太短。"),
        core_script(
            output_text=(
                "重写后的候选正文：雨落在旧站台，示例人物遥没有撑伞，"
                "远处的灯在水面上碎成一片，像有人把夜色轻轻翻开。"
            )
        ),
    ]
    service = _service(story, vault, scripts)

    async def scenario():
        control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
        port = control.require_orchestration()
        plans = AgentPlanService(control, actor=PlanActor(principal="author:alpha", project_id="alpha"))
        session = AgentStore(story).create_session(authorization_mode="ask")
        envelope = await service.build_plan_execution_envelope("alpha")
        created = await plans.create_candidate(_plan(envelope, session_id=session["id"]), request_id="c1")
        reviewed = await plans.request_review(
            created.record.plan_id,
            expected_control_version=created.record.control_version,
            request_id="r1",
        )
        await plans.decide_approval(
            created.record.plan_id,
            decision="approved",
            decision_id="a1",
            expected_control_version=reviewed.record.control_version,
            request_id="a1",
            draft=reviewed,
        )
        first = await service.run_plan("alpha", created.record.plan_id, max_steps=2)
        accepted = await plans.read(created.record.plan_id)
        rejected = await plans.reject_step(
            created.record.plan_id,
            "draft",
            expected_control_version=accepted.record.control_version,
            request_id="reject-1",
            reason="候选不符合这一步的要求",
        )
        projected = await plan_steps_projection(port, "alpha", created.record.plan_id)
        bindings = await port.read_plan_bindings(
            "alpha", created.record.plan_id, rejected.record.current_revision
        )
        resumed = await plans.resume(
            created.record.plan_id,
            expected_control_version=rejected.record.control_version,
            request_id="resume-1",
        )
        claim = await plans.retry_rejected_step(
            created.record.plan_id,
            "draft",
            retries_binding_id=str(bindings[-1].binding_id),
            expected_control_version=resumed.record.control_version,
            request_id="retry-1",
            holder="test",
        )
        # retry 的占位 claim 只准入新 binding；等它过期，驱动才能用执行身份领这一步。
        await asyncio.sleep(0.1)
        second = await service.run_plan("alpha", created.record.plan_id, max_steps=2)
        completed = await plans.read(created.record.plan_id)
        budget = await plan_budget_summary(port, "alpha", created.record.plan_id)
        final_bindings = await port.read_plan_bindings("alpha", created.record.plan_id)
        return first, accepted, projected, claim, second, completed, budget, final_bindings, control

    first, accepted, projected, claim, second, completed, budget, final_bindings, control = asyncio.run(
        asyncio.wait_for(scenario(), timeout=180)
    )
    control.close()

    assert first and first[0].acceptance == "rejected", [item.to_dto() for item in first]
    assert accepted.record.status.value in {"paused", "executing"}, accepted.record.status
    assert projected[0]["state"] == "rejected", projected
    assert claim is not None
    assert [item.step_id for item in second] == ["draft"], [item.to_dto() for item in second]
    assert all(item.acceptance == "accepted" for item in second), [
        item.to_dto() for item in second
    ]
    assert completed.record.status.value == "completed", completed.record.status
    statuses = sorted(item.binding_status for item in final_bindings)
    assert statuses == ["accepted", "rejected"], final_bindings
    assert len({item.binding_id for item in final_bindings}) == 2, final_bindings
    units = {row["unit"]: row for row in budget["units"]}
    assert units["model_requests"]["reserved"] == 0, budget
