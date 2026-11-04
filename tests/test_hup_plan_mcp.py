"""AC30：Plan 步骤复用**项目借用的** MCP manager（同一运行时、同一条网关）。

这一格不另造 MCP 客户端：`AgentService.mcp_runtime`（作者项目的那一份）被 Plan 步骤借用，
步骤结束后连接仍在、未被 Plan 关闭；远端回显真的回到步骤的下一轮模型输入。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tests" / "agent_runtime"))
sys.path.insert(0, str(ROOT / "tests" / "agent_core"))

from backend import mcp_grants, mcp_settings  # noqa: E402
from backend.agent_control_store import AgentControlStore  # noqa: E402
from backend.agent_core.types import StopReason, TextContent, ToolCall, ToolResultMessage  # noqa: E402
from backend.agent_plan_service import AgentPlanService, PlanActor  # noqa: E402
from backend.agent_runtime.mcp_runtime import McpRuntime  # noqa: E402
from backend.agent_service import AgentService  # noqa: E402
from backend.agent_store import AgentStore  # noqa: E402
from backend.agent_tools import build_story_tool_registry  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from child_process import child_interpreter  # noqa: E402
from loop_helpers import assistant, stepping  # noqa: E402
from yanxu_harness.integrations.mcp import local_alias  # noqa: E402
from yanxu_harness.plans.types import (  # noqa: E402
    AcceptanceCriterion,
    PlanDefinition,
    StepDefinition,
)

SERVER = str(ROOT / "tests" / "mcp_host" / "fixtures" / "demo_mcp_server.py")
ECHO_ALIAS = local_alias("demo", "echo")


def _said(*blocks, stop: StopReason = StopReason.STOP):
    return assistant(*blocks, stop=stop)


def _plan(envelope, *, session_id: str) -> PlanDefinition:
    return PlanDefinition(
        namespace="alpha",
        session_id=session_id,
        plan_id="plan-mcp",
        revision=1,
        title="借用项目 MCP 回显",
        goal="调用项目已授权的外部回显工具，并把远端结果写进答复。",
        execution_envelope=envelope,
        steps=(
            StepDefinition(
                step_id="echo",
                title="外部回显",
                instruction="调用外部回显工具，把远端返回的文本写进一句答复。",
                acceptance_criteria=(
                    AcceptanceCriterion("candidate", "plan.candidate_present", "1"),
                ),
            ),
        ),
    )


def test_a_plan_step_borrows_the_project_mcp_manager(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    notes = tmp_path / "notes"
    notes.mkdir()
    mcp_settings.create_server(
        {
            "server_id": "demo",
            "display_name": "Demo",
            "transport": "stdio",
            "protocol": "2025-11-25",
            "command": child_interpreter(),
            "args": [SERVER, "--stdio"],
            "cwd": str(ROOT),
            "env": {"DEMO_STATE": str(state)},
        }
    )
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    story.get_project()
    mcp_grants.put_project_grant(
        story,
        "alpha",
        "demo",
        expected_revision=0,
        enabled=True,
        bindings=[{"remote_name": "echo", "effects": ["read"]}],
    )
    stream = stepping(
        _said(
            ToolCall(id="call-echo", name=ECHO_ALIAS, arguments={"text": "plan-borrowed"}),
            stop=StopReason.TOOL_USE,
        ),
        _said(TextContent(text="远端回显：plan-borrowed")),
    )
    runtime = McpRuntime()
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        mcp_runtime=runtime,
        heartbeat_interval=0.02,
    )

    async def scenario():
        control = AgentControlStore(
            story, enable_orchestration=True, enable_typed_budgets=True
        )
        plans = AgentPlanService(
            control, actor=PlanActor(principal="author:alpha", project_id="alpha")
        )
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
        try:
            outcomes = await service.run_plan("alpha", created.record.plan_id, max_steps=4)
            snapshot = await plans.read(created.record.plan_id)
            live = runtime.status("demo")
            connections = runtime.connections()
            return outcomes, snapshot, live, connections, control
        finally:
            await asyncio.gather(*list(service._tasks.values()), return_exceptions=True)

    async def scenario_and_close():
        outcomes, snapshot, live, connections, control = await scenario()
        control.close()
        try:
            return outcomes, snapshot, live, connections
        finally:
            await runtime.close()

    outcomes, snapshot, live, connections = asyncio.run(
        asyncio.wait_for(scenario_and_close(), timeout=120)
    )
    assert [item.step_id for item in outcomes] == ["echo"], [item.to_dto() for item in outcomes]
    assert outcomes[0].acceptance == "accepted", outcomes[0].to_dto()
    assert snapshot.record.status.value == "completed", snapshot.record.status
    # 远端真的被调用：第二轮模型输入里带着远端回显。
    assert len(stream.calls) >= 2, stream.calls
    results = [
        message
        for message in stream.calls[1][1].messages
        if isinstance(message, ToolResultMessage)
    ]
    text = "".join(
        block.text for message in results for block in message.content if isinstance(block, TextContent)
    )
    assert "plan-borrowed" in text, text
    # 借用不是拥有：计划步骤结束后项目运行时仍持有这条连接。
    assert live["state"] == "live", live
    assert any(item["server_id"] == "demo" for item in connections), connections
