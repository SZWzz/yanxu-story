"""Independent HUP boundary probes. Read-only review of production implementation.

Run explicitly with PYTHONPATH=tests:. and pytest -p vaultguard; all stores are temporary.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
import pytest

from backend.agent_control_store import AgentControlStore
from backend.agent_runtime.typed_budget import TypedBudgetLedger, ToolDispatchMeter, root_budget_owner
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore


@pytest.fixture(autouse=True)
def isolated_host_configuration(monkeypatch, tmp_path):
    """This review file lives outside tests/, so repeat its config isolation."""
    for key, name in (
        ("STORYIDE_PROVIDER_CONFIG_FILE", "providers.json"),
        ("OPENCODE_AUTH_FILE", "opencode-auth.json"),
        ("STORYIDE_MCP_CONFIG_FILE", "mcp.json"),
        ("STORYIDE_MCP_SECRETS_FILE", "mcp-secrets.json"),
    ):
        monkeypatch.setenv(key, str(tmp_path / name))
    for key in ("STORYIDE_API_KEY", "STORYIDE_PROVIDER_CONFIG_KEY", "STORYIDE_MCP_CONFIG_KEY"):
        monkeypatch.delenv(key, raising=False)


def _ledger(tmp_path: Path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    AgentStore(story)
    control = AgentControlStore(story, enable_typed_budgets=True)
    return control, TypedBudgetLedger(control.require_typed_budgets(), namespace="alpha")


def test_token_bounds_cannot_suppress_a_root_request_limit_reduction(tmp_path: Path) -> None:
    control, ledger = _ledger(tmp_path)
    async def scenario():
        await ledger.ensure_root(root_task_id="root-lower", session_id="s", limit=4, token_bounds=(100, 10))
        await ledger.ensure_root(root_task_id="root-lower", session_id="s", limit=1, token_bounds=(100, 10))
        policy = await control.require_typed_budgets().read_budget_policy(root_budget_owner("alpha", "root-lower"))
        assert policy.limit_for("model_requests").limit == 1, policy
        assert policy.limit_for("dispatches").limit == 1, policy
    try:
        asyncio.run(scenario())
    finally:
        control.close()


def test_unknown_root_usage_is_not_reported_as_available(tmp_path: Path) -> None:
    control, ledger = _ledger(tmp_path)
    async def scenario():
        await ledger.ensure_root(root_task_id="root-unknown", session_id="s", limit=1)
        reservation = await ledger.reserve(root_task_id="root-unknown", dispatch_identity="entered-lost-response")
        assert reservation is not None
        await ledger.settle(reservation.reservation_id, unknown=True, note="remote result unknown")
        balance = await ledger.balance(root_task_id="root-unknown", limit=1)
        assert balance["unknown"] == 1, balance
        assert await ledger.reserve(root_task_id="root-unknown", dispatch_identity="new-request") is None
        assert balance["available"] == 0, balance
    try:
        asyncio.run(scenario())
    finally:
        control.close()


def test_reconstructed_tool_meter_does_not_reauthorize_a_settled_dispatch(tmp_path: Path) -> None:
    control, ledger = _ledger(tmp_path)
    async def scenario():
        await ledger.ensure_root(root_task_id="root-replay", session_id="s", limit=1)
        first = ToolDispatchMeter(ledger, root_task_id="root-replay")
        reservation = await first.reserve(dispatch_identity="tool:stable-operation:attempt-1")
        assert reservation is not None
        await first.settle(reservation)
        second = ToolDispatchMeter(ledger, root_task_id="root-replay")
        replay = await second.reserve(dispatch_identity="tool:stable-operation:attempt-1")
        assert replay is None, f"settled reservation returned as dispatch right: {replay!r}"
    try:
        asyncio.run(scenario())
    finally:
        control.close()


def test_one_tool_budget_cannot_execute_the_same_read_handler_twice(tmp_path: Path) -> None:
    from backend.agent_runtime.harness_gateway import HarnessToolPath
    from backend.agent_tools import AgentToolContext, build_story_tool_registry
    from yanxu_harness.tools.outcomes import ToolRejected

    control, ledger = _ledger(tmp_path)
    story = control.story_store
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="review-tool-replay", prompt="calculate")
    registry = build_story_tool_registry()
    original = registry.invoke_tool_neutral
    calls = []
    async def counted(*args, **kwargs):
        calls.append(args[0])
        return await original(*args, **kwargs)
    registry.invoke_tool_neutral = counted
    context = AgentToolContext(
        project_id="alpha", session_id=session["id"], turn_id=turn["id"],
        run_id="review-run", attempt_id="review-attempt", store=story,
        agent_store=journal, operation_journal=journal,
        notes_root=tmp_path, workspace_root=tmp_path,
        context_snapshot={"scope": "author"}, authorization_mode="auto",
        dispatch_meter=ToolDispatchMeter(ledger, root_task_id="read-replay-root"),
    )
    async def scenario():
        await ledger.ensure_root(root_task_id="read-replay-root", session_id=session["id"], limit=1)
        path = HarnessToolPath(registry)
        await path.invoke("calculate", context, "same-call", {"expression": "1+1"})
        try:
            await path.invoke("calculate", context, "same-call", {"expression": "1+1"})
        except ToolRejected:
            pass
        usage = await control.require_typed_budgets().read_typed_budget_usage(
            root_budget_owner("alpha", "read-replay-root"), "dispatches"
        )
        assert len(calls) == 1, {"handler_calls": calls, "actual": usage.actual}
    try:
        asyncio.run(scenario())
    finally:
        control.close()


async def _approve_definition(story, definition):
    from backend.agent_plan_service import AgentPlanService, PlanActor
    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    plans = AgentPlanService(control, actor=PlanActor(principal="author:alpha", project_id="alpha"))
    created = await plans.create_candidate(definition, request_id="review-create")
    reviewing = await plans.request_review(
        created.record.plan_id, expected_control_version=created.record.control_version, request_id="review-send"
    )
    await plans.decide_approval(
        created.record.plan_id, decision="approved", decision_id="review-approve",
        expected_control_version=reviewing.record.control_version, request_id="review-approve", draft=reviewing,
    )
    return control, created.record.plan_id


def test_an_explicit_candidate_only_plan_does_not_write_files(tmp_path: Path) -> None:
    from dataclasses import replace
    from core_script import core_script
    from test_hup_planstep_approval import _story, _service, _plan

    story, vault = _story(tmp_path)
    journal = AgentStore(story)
    service = _service(story, vault, [
        core_script(call_tools=["write_file"], args_for={"write_file": {
            "path": "notes/should-not-exist.md", "content": "unauthorized candidate-only write"
        }}, output_text="candidate"),
        core_script(output_text="candidate finished"),
    ])
    async def scenario():
        session = journal.create_session(authorization_mode="auto")
        envelope = await service.build_plan_execution_envelope("alpha")
        definition = _plan(envelope, session_id=session["id"])
        constraint = "只生成候选供我审阅，不要写入任何文件，不要入库。"
        definition = replace(definition, goal=constraint, steps=(replace(
            definition.steps[0], title="只生成候选", instruction=constraint
        ),))
        control, plan_id = await _approve_definition(story, definition)
        try:
            await service.run_plan("alpha", plan_id, max_steps=2)
            assert not (vault / "notes/should-not-exist.md").exists(), "candidate-only plan wrote a file"
        finally:
            control.close()
    asyncio.run(asyncio.wait_for(scenario(), timeout=60))


def test_plan_cannot_dispatch_when_the_shared_execution_slot_is_occupied(tmp_path: Path) -> None:
    from core_script import core_script
    from test_hup_planstep_approval import _story, _service, _plan

    story, vault = _story(tmp_path)
    journal = AgentStore(story)
    busy_session = journal.create_session()
    busy_turn = journal.create_turn(busy_session["id"], request_id="busy", prompt="still working")
    claimed = journal.claim_attempt(busy_turn["current_attempt_id"], worker_id="review-busy", lease_seconds=1800)
    assert claimed is not None
    script = core_script(output_text="plan candidate")
    service = _service(story, vault, [script])

    async def scenario():
        session = journal.create_session(authorization_mode="auto")
        envelope = await service.build_plan_execution_envelope("alpha")
        control, plan_id = await _approve_definition(story, _plan(envelope, session_id=session["id"]))
        try:
            outcomes = await service.run_plan("alpha", plan_id, max_steps=1)
            assert not script.entered, {"provider_calls": len(script.calls), "outcomes": [x.to_dto() for x in outcomes]}
        finally:
            control.close()
    asyncio.run(asyncio.wait_for(scenario(), timeout=60))


def test_a_second_tool_approval_after_resume_has_a_fresh_product_interaction(tmp_path: Path) -> None:
    from core_script import CoreScript
    from backend.agent_core.types import AssistantMessage, StopReason, TextContent, ToolCall, ToolResultMessage
    from backend.agent_plan_projection import plan_steps_projection
    from test_hup_planstep_approval import _story, _service, _plan

    class TwoWrites(CoreScript):
        def _next_message(self, context):
            if not any(isinstance(item, ToolResultMessage) and item.tool_name == "request_tool_capabilities" for item in context.messages):
                return AssistantMessage(content=[ToolCall(
                    id="discover-write", name="request_tool_capabilities",
                    arguments={"groups": ["workspace.write"]},
                )], stop_reason=StopReason.TOOL_USE)
            answered = sum(isinstance(item, ToolResultMessage) and item.tool_name == "write_file" for item in context.messages)
            if answered < 2:
                return AssistantMessage(content=[ToolCall(
                    id=f"write-{answered}", name="write_file",
                    arguments={"path": "notes/plan-step.md", "content": f"write {answered}"},
                )], stop_reason=StopReason.TOOL_USE)
            return AssistantMessage(content=[TextContent(text="two approved writes")], stop_reason=StopReason.STOP)

    story, vault = _story(tmp_path)
    journal = AgentStore(story)
    script = TwoWrites(call_tools=["write_file"])
    service = _service(story, vault, [script, script, script])

    async def scenario():
        session = journal.create_session(authorization_mode="ask")
        envelope = await service.build_plan_execution_envelope("alpha")
        control, plan_id = await _approve_definition(story, _plan(envelope, session_id=session["id"]))
        port = control.require_orchestration()
        try:
            initial_outcomes = await service.run_plan("alpha", plan_id, max_steps=1)
            first_steps = await plan_steps_projection(port, "alpha", plan_id)
            assert first_steps[0].get("pending_approvals"), first_steps
            first = first_steps[0]["pending_approvals"][0]
            await service.resolve_plan_step_interaction(
                "alpha", plan_id, "draft", approved=True,
                interaction_id=first["interaction_id"], schedule=False,
            )
            outcomes = await service.run_plan("alpha", plan_id, max_steps=1)
            second_steps = await plan_steps_projection(port, "alpha", plan_id)
            pending = list(second_steps[0].get("pending_approvals") or ())
            assert pending, {"steps": second_steps, "outcomes": [x.to_dto() for x in outcomes]}
            assert pending[0]["interaction_id"] != first["interaction_id"], pending
            assert (vault / "notes/plan-step.md").read_text(encoding="utf-8") == "write 0"
            await service.resolve_plan_step_interaction(
                "alpha", plan_id, "draft", approved=True,
                interaction_id=pending[0]["interaction_id"], schedule=False,
            )
            final = await service.run_plan("alpha", plan_id, max_steps=1)
            assert (vault / "notes/plan-step.md").read_text(encoding="utf-8") == "write 1"
            assert final and final[0].acceptance == "accepted", [x.to_dto() for x in final]
        finally:
            control.close()
    asyncio.run(asyncio.wait_for(scenario(), timeout=60))
