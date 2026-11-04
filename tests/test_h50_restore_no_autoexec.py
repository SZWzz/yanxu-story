"""H50-14（AC52 的一半）：恢复备份**不会**自动执行计划。

恢复只带回控制事实（计划/批准/ready 步骤），不带任何 Task/claim/run；打开控制库也不会
自动派发——"恢复后需要作者再次触发"是产品约定，这里把它钉成用例。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from backend.agent_control_store import AgentControlStore
from backend.agent_plan_service import AgentPlanService, PlanActor
from backend.agent_store import AgentStore
from backend.story_backup import create_story_backup, restore_story_backup
from backend.story_state import StoryStateStore
from test_h50_plan_service import _plan_definition


def test_restoring_a_backup_carries_control_facts_but_starts_no_execution(tmp_path: Path) -> None:
    notes = tmp_path / "vault" / "notes"
    notes.mkdir(parents=True)
    (notes / "ch1.md").write_text("雨落在旧站台。\n", encoding="utf-8")

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    AgentStore(story)
    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    service = AgentPlanService(control, actor=PlanActor(principal="author:alpha", project_id="alpha"))

    async def approve() -> str:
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
        return plan_id

    plan_id = asyncio.run(asyncio.wait_for(approve(), timeout=20))
    artifact = create_story_backup(story, notes, tmp_path / "backup.zip")
    control.close()

    restored_root = tmp_path / "restored"
    restore_story_backup(artifact, restored_root, project_id="alpha")

    story2 = StoryStateStore(restored_root, project_id="alpha")
    AgentStore(story2)
    reopened = AgentControlStore(story2, enable_orchestration=True, enable_typed_budgets=True)
    try:
        async def inspect() -> tuple:
            plan = await reopened._store.read_plan("alpha", plan_id)
            ready = await reopened._store.read_ready_steps("alpha")
            bindings = await reopened._store.read_plan_bindings("alpha", plan_id)
            tasks = [
                await reopened._store.read_task(item.task_id) for item in bindings
            ]
            return plan, ready, bindings, tasks

        plan, ready, bindings, tasks = asyncio.run(asyncio.wait_for(inspect(), timeout=20))
        assert plan is not None, "计划应随备份恢复"
        assert ready.candidates, "恢复后步骤仍是 ready 候选"
        assert tuple(bindings) == (), "恢复不应带回执行绑定"
        assert all(task is None for task in tasks), "恢复不应带回 Task"
    finally:
        reopened.close()
