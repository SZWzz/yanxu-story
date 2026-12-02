"""AC20：Plan 步骤里的具体工具审批 → 批准/拒绝 → checkpoint 恢复 → 产物/验收。

计划批准仍然**不**替代文稿/工具的具体批准：ask 模式下步骤调用写工具会挂起；作者对那笔
具体操作批准之后，同一个 checkpoint 在计划驱动里续跑，写入最多一次，然后才产出/验收。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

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

CONTENT = "作者批准后写入的一句话。"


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
        plan_id="plan-planstep",
        revision=1,
        title="具体审批",
        goal="把一句话写进 notes/plan-step.md，再给一句说明。",
        execution_envelope=envelope,
        steps=(
            StepDefinition(
                step_id="draft",
                title="写文件",
                instruction="把一句话写进 notes/plan-step.md。",
                acceptance_criteria=(
                    AcceptanceCriterion("candidate", "plan.candidate_present", "1"),
                ),
            ),
        ),
    )


async def _approve(story: StoryStateStore, envelope, session_id: str):
    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    plans = AgentPlanService(
        control, actor=PlanActor(principal="author:alpha", project_id="alpha")
    )
    created = await plans.create_candidate(_plan(envelope, session_id=session_id), request_id="c1")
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
    return created.record.plan_id, plans, control


def test_an_approved_step_tool_runs_once_then_the_step_settles(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)
    AgentStore(story)
    scripts = [
        core_script(
            call_tools=["write_file"],
            args_for={"write_file": {"path": "notes/plan-step.md", "content": CONTENT}},
            output_text="写好了。",
        ),
        core_script(output_text="已经写完，说明一句。"),
    ]
    service = _service(story, vault, scripts)

    async def scenario():
        session = AgentStore(story).create_session(authorization_mode="ask")
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, plans, control = await _approve(story, envelope, session["id"])
        port = control.require_orchestration()
        first = await service.run_plan("alpha", plan_id, max_steps=1)
        steps = await plan_steps_projection(port, "alpha", plan_id)
        pending = list(steps[0].get("pending_approvals") or ())
        assert pending, steps
        assert not (vault / "notes" / "plan-step.md").exists(), "批准之前不能落盘"
        resolved = await service.resolve_plan_step_interaction(
            "alpha",
            plan_id,
            "draft",
            approved=True,
            interaction_id=pending[0]["interaction_id"],
            schedule=False,
        )
        second = await service.run_plan("alpha", plan_id, max_steps=2)
        snapshot = await plans.read(plan_id)
        bindings = await port.read_plan_bindings("alpha", plan_id)
        run = await port.load_run(bindings[0].run_id)
        turn = AgentStore(story).get_turn(str((run.state or {}).get("planstep_turn_id") or ""))
        artifacts = [
            AgentStore(story).get_artifact(item.artifact_id, session_id=session["id"])
            for item in second
            if item.artifact_id
        ]
        return first, steps, resolved, second, snapshot, turn, artifacts, control, bindings

    first, steps, resolved, second, snapshot, turn, artifacts, control, bindings = asyncio.run(
        asyncio.wait_for(scenario(), timeout=180)
    )
    control.close()

    assert first and first[0].run_status == "suspended", [item.to_dto() for item in first]
    assert steps[0]["pending_approvals"][0]["tool_name"] == "write_file", steps
    assert steps[0]["pending_approvals"][0]["preview"], steps
    assert resolved["approved"] is True
    assert second and second[0].acceptance == "accepted", [item.to_dto() for item in second]
    written = (vault / "notes" / "plan-step.md").read_text(encoding="utf-8")
    assert written == CONTENT, written
    assert snapshot.record.status.value == "completed", snapshot.record.status
    assert turn is not None and turn["status"] == "succeeded", turn
    assert artifacts and "已经写完" in artifacts[0]["content"], artifacts


def test_a_rejected_step_tool_never_writes_and_is_not_reasked(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)
    AgentStore(story)
    scripts = [
        core_script(
            call_tools=["write_file"],
            args_for={"write_file": {"path": "notes/plan-step.md", "content": CONTENT}},
            output_text="写好了。",
        ),
        core_script(output_text="作者拒绝了写入，我只给说明。"),
    ]
    service = _service(story, vault, scripts)

    async def scenario():
        session = AgentStore(story).create_session(authorization_mode="ask")
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, plans, control = await _approve(story, envelope, session["id"])
        port = control.require_orchestration()
        first = await service.run_plan("alpha", plan_id, max_steps=1)
        steps = await plan_steps_projection(port, "alpha", plan_id)
        resolved = await service.resolve_plan_step_interaction(
            "alpha",
            plan_id,
            "draft",
            approved=False,
            interaction_id=steps[0]["pending_approvals"][0]["interaction_id"],
            reason="这一步不该写文件",
            schedule=False,
        )
        second = await service.run_plan("alpha", plan_id, max_steps=2)
        bindings = await port.read_plan_bindings("alpha", plan_id)
        run = await port.load_run(bindings[0].run_id)
        turn_id = str((run.state or {}).get("planstep_turn_id") or "")
        interactions = AgentStore(story).list_interactions(turn_id)
        operations = AgentStore(story).list_operations(turn_id=turn_id)
        snapshot = await plans.read(plan_id)
        return first, resolved, second, interactions, operations, snapshot, control

    first, resolved, second, interactions, operations, snapshot, control = asyncio.run(
        asyncio.wait_for(scenario(), timeout=180)
    )
    control.close()

    assert first and first[0].run_status == "suspended", [item.to_dto() for item in first]
    assert resolved["approved"] is False
    assert not (vault / "notes" / "plan-step.md").exists(), "拒绝之后更不该落盘"
    assert operations == [], operations
    # 同一个挂起不会被再问一次；拒绝的决定仍是可读事实。
    assert [item["status"] for item in interactions] == ["resolved"], interactions
    assert interactions[0]["decision"]["approved"] is False, interactions
    assert second, [item.to_dto() for item in second]
    assert snapshot.record.status.value in {"completed", "executing"}, snapshot.record.status


def test_auto_mode_executes_without_a_step_approval_card(tmp_path: Path) -> None:
    """Auto 模式下同一个写工具直接执行：计划批准不需要再弹一张具体审批卡。"""

    story, vault = _story(tmp_path)
    AgentStore(story)
    scripts = [
        core_script(
            call_tools=["write_file"],
            args_for={"write_file": {"path": "notes/plan-step.md", "content": CONTENT}},
            output_text="写好了。",
        ),
        core_script(output_text="已按会话授权写完。"),
    ]
    service = _service(story, vault, scripts)

    async def scenario():
        session = AgentStore(story).create_session(authorization_mode="auto")
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, plans, control = await _approve(story, envelope, session["id"])
        port = control.require_orchestration()
        outcomes = await service.run_plan("alpha", plan_id, max_steps=2)
        steps = await plan_steps_projection(port, "alpha", plan_id)
        bindings = await port.read_plan_bindings("alpha", plan_id)
        run = await port.load_run(bindings[0].run_id)
        turn_id = str((run.state or {}).get("planstep_turn_id") or "")
        interactions = AgentStore(story).list_interactions(turn_id) if turn_id else []
        snapshot = await plans.read(plan_id)
        return outcomes, steps, interactions, snapshot, control

    outcomes, steps, interactions, snapshot, control = asyncio.run(
        asyncio.wait_for(scenario(), timeout=180)
    )
    control.close()

    assert outcomes and outcomes[0].acceptance == "accepted", [item.to_dto() for item in outcomes]
    assert (vault / "notes" / "plan-step.md").read_text(encoding="utf-8") == CONTENT
    assert steps[0]["pending_approvals"] == [], steps
    assert interactions == [], interactions
    assert snapshot.record.status.value == "completed", snapshot.record.status
