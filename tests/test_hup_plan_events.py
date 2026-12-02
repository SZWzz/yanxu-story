"""HUP-08/AC18：Plan 变化经**现有 session 流**通知，不新增 Plan 流。

RED：`AgentPlanService` 目前只写控制库，session 事件表里没有 `plan_changed`。
实现后钉住：控制动作产生带 plan_id/revision/control_version 的安全事件；
合成通知回合不出现在作者时间线；同一版本/事件类型幂等。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.agent_control_store import AgentControlStore
from backend.agent_plan_service import AgentPlanService, PlanActor
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore
from test_h50_plan_service import _plan_definition


def test_control_actions_emit_plan_changed_on_the_session_stream(tmp_path: Path) -> None:
    async def scenario():
        story = StoryStateStore(tmp_path / "vault", project_id="alpha")
        journal = AgentStore(story)
        session = journal.create_session()
        control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
        service = AgentPlanService(
            control, actor=PlanActor(principal="author:alpha", project_id="alpha")
        )
        try:
            definition = _plan_definition()
            definition = definition.__class__(
                **{**definition.__dict__, "session_id": session["id"]}
            )
            created = await service.create_candidate(definition, request_id="create-1")
            reviewed = await service.request_review(
                created.record.plan_id,
                expected_control_version=created.record.control_version,
                request_id="review-1",
            )
            await service.decide_approval(
                created.record.plan_id,
                decision="approved",
                decision_id="approval-1",
                expected_control_version=reviewed.record.control_version,
                request_id="approve-1",
                draft=reviewed,
            )
            events = journal.list_events(session["id"])
            timeline = journal.get_timeline(session["id"])
            return created.record.plan_id, events, timeline, control
        except Exception:
            control.close()
            raise

    plan_id, events, timeline, control = asyncio.run(asyncio.wait_for(scenario(), timeout=60))
    control.close()
    plan_events = [event for event in events if event["type"] == "plan_changed"]
    assert plan_events, events
    kinds = [event["payload"]["event_type"] for event in plan_events]
    assert kinds[:3] == ["created", "review_requested", "approval_decided"], kinds
    assert all(event["payload"]["plan_id"] == plan_id for event in plan_events)
    assert all("principal" not in event["payload"] for event in plan_events)
    # 合成通知回合不是作者回合：时间线不显示它（事件仍在 session 流里）。
    assert timeline["turns"] == [], timeline["turns"]
