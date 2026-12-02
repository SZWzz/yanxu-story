"""Additional independent checks for the admission/resume fixes; temporary vaults only."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.agent_plan_projection import plan_steps_projection
from backend.agent_store import AgentStore
from core_script import core_script
from test_hup_planstep_approval import _approve, _service, _story


@pytest.fixture(autouse=True)
def isolated_configuration(monkeypatch, tmp_path):
    for key, name in (
        ("STORYIDE_PROVIDER_CONFIG_FILE", "providers.json"),
        ("OPENCODE_AUTH_FILE", "opencode.json"),
        ("STORYIDE_MCP_CONFIG_FILE", "mcp.json"),
        ("STORYIDE_MCP_SECRETS_FILE", "mcp-secrets.json"),
    ):
        monkeypatch.setenv(key, str(tmp_path / name))
    for key in ("STORYIDE_API_KEY", "STORYIDE_PROVIDER_CONFIG_KEY", "STORYIDE_MCP_CONFIG_KEY"):
        monkeypatch.delenv(key, raising=False)


async def _approved_pending_step(story, vault):
    journal = AgentStore(story)
    first = core_script(call_tools=["write_file"], args_for={"write_file": {
        "path": "notes/plan-step.md", "content": "approved write"
    }}, output_text="done")
    resumed = core_script(output_text="approved write done")
    service = _service(story, vault, [first, resumed])
    session = journal.create_session(authorization_mode="ask")
    envelope = await service.build_plan_execution_envelope("alpha")
    plan_id, plans, control = await _approve(story, envelope, session["id"])
    await service.run_plan("alpha", plan_id, max_steps=1)
    steps = await plan_steps_projection(control.require_orchestration(), "alpha", plan_id)
    pending = steps[0]["pending_approvals"][0]
    await service.resolve_plan_step_interaction(
        "alpha", plan_id, "draft", approved=True,
        interaction_id=pending["interaction_id"], schedule=False,
    )
    return journal, service, plans, control, plan_id, resumed


@pytest.mark.parametrize("failure_kind", ["injected_conflict", "future_checkpoint", "paused_after_approval"])
def test_a_resume_exception_does_not_leave_the_shared_execution_slot_occupied(tmp_path: Path, monkeypatch, failure_kind):
    from backend.agent_runtime.runner import CoreHarness
    from backend.agent_store import AgentConflict
    from yanxu_harness.context.step_context import StepContextRefused

    story, vault = _story(tmp_path)
    async def scenario():
        journal, service, plans, control, plan_id, resumed = await _approved_pending_step(story, vault)
        async def refused_resume(*args, **kwargs):
            raise AgentConflict("independent injected checkpoint validation failure")
        if failure_kind == "injected_conflict":
            monkeypatch.setattr(CoreHarness, "resume", refused_resume)
        elif failure_kind == "paused_after_approval":
            snapshot = await plans.read(plan_id)
            await plans.pause(plan_id, expected_control_version=snapshot.record.control_version,
                              request_id="pause-before-resume", reason="author paused")
        else:
            binding = (await control.require_orchestration().read_plan_bindings("alpha", plan_id))[0]
            run = await control.require_orchestration().load_run(binding.run_id)
            turn_id = run.state["planstep_turn_id"]
            record = journal.load_checkpoint_record(turn_id)
            assert record is not None
            journal.save_checkpoint(
                {**record, "schema_version": 999}, session_id=record["session_id"],
                turn_id=turn_id, attempt_id=record["attempt_id"], run_id=record["run_id"],
            )
        try:
            with pytest.raises((AgentConflict, StepContextRefused)):
                await service.run_plan("alpha", plan_id, max_steps=1)
            assert not resumed.entered
            assert not (vault / "notes/plan-step.md").exists()
            session = journal.create_session()
            turn = journal.create_turn(session["id"], request_id="after-resume-error", prompt="ordinary next turn")
            claim = journal.claim_attempt(turn["current_attempt_id"], worker_id="independent-next")
            binding = (await control.require_orchestration().read_plan_bindings("alpha", plan_id))[0]
            saved_run = await control.require_orchestration().load_run(binding.run_id)
            product_turn = journal.get_turn(saved_run.state["planstep_turn_id"])
            product_attempt = journal.get_attempt(product_turn["current_attempt_id"])
            assert claim is not None, {"plan_turn_status": product_turn["status"], "plan_attempt_status": product_attempt["status"], "next_claim": None}
        finally:
            control.close()
    asyncio.run(asyncio.wait_for(scenario(), timeout=60))


def test_a_paused_plan_does_not_resume_an_already_approved_tool(tmp_path: Path):
    from backend.agent_plan_service import PlanRefused
    from yanxu_harness.context.step_context import StepContextRefused
    story, vault = _story(tmp_path)
    async def scenario():
        journal, service, plans, control, plan_id, resumed = await _approved_pending_step(story, vault)
        try:
            snapshot = await plans.read(plan_id)
            await plans.pause(
                plan_id, expected_control_version=snapshot.record.control_version,
                request_id="pause-before-resume", reason="author paused",
            )
            try:
                await service.run_plan("alpha", plan_id, max_steps=1)
            except (PlanRefused, StepContextRefused):
                # An explicit control refusal is allowed; no dispatch or write is allowed.
                pass
            assert not resumed.entered, "paused plan dispatched its next Provider request"
            assert not (vault / "notes/plan-step.md").exists(), "paused plan executed the approved write"
        finally:
            control.close()
    asyncio.run(asyncio.wait_for(scenario(), timeout=60))


def test_an_applied_write_receipt_remains_readable_without_a_new_dispatch_budget(tmp_path: Path):
    from dataclasses import replace
    from backend.agent_control_store import AgentControlStore
    from backend.agent_runtime.harness_gateway import HarnessToolPath
    from backend.agent_runtime.typed_budget import TypedBudgetLedger, ToolDispatchMeter, root_budget_owner
    from backend.agent_tools import AgentToolContext, build_story_tool_registry
    from yanxu_harness.tools.outcomes import ToolRejected

    story, vault = _story(tmp_path)
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="receipt-read", prompt="write notes/receipt.md")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="receipt-worker")
    assert claimed is not None
    control = AgentControlStore(story, enable_typed_budgets=True)
    ledger = TypedBudgetLedger(control.require_typed_budgets(), namespace="alpha")
    context = AgentToolContext(
        project_id="alpha", session_id=session["id"], turn_id=turn["id"],
        run_id=claimed["run_id"], attempt_id=claimed["id"], store=story,
        agent_store=journal, operation_journal=journal, notes_root=vault, workspace_root=vault,
        context_snapshot={"scope": "author"}, authorization_mode="auto",
        dispatch_meter=ToolDispatchMeter(ledger, root_task_id="receipt-root"),
    )
    async def scenario():
        await ledger.ensure_root(root_task_id="receipt-root", session_id=session["id"], limit=1)
        registry = build_story_tool_registry()
        invoke = registry.invoke_tool_neutral
        handler_entries = []
        async def counted(*args, **kwargs):
            handler_entries.append(args[0])
            return await invoke(*args, **kwargs)
        registry.invoke_tool_neutral = counted
        path = HarnessToolPath(registry)
        arguments = {"path": "notes/receipt.md", "content": "confirmed write"}
        first = await path.invoke("write_file", context, "same-write-call", arguments)
        assert (vault / "notes/receipt.md").read_text(encoding="utf-8") == "confirmed write"
        assert any(x["status"] == "applied" for x in journal.list_operations(turn_id=turn["id"]))
        refusal = None
        try:
            replay = await path.invoke("write_file", context, "same-write-call", arguments)
            assert replay is not None
        except ToolRejected as exc:
            refusal = str(exc)
        # Differential control: the same real gateway already knows how to read the
        # applied receipt without invoking the host. Disabling metering here is only
        # a diagnostic control, never a proposed production workaround.
        receipt = await path.invoke("write_file", replace(context, dispatch_meter=None), "same-write-call", arguments)
        assert receipt is not None
        assert handler_entries == ["write_file"], handler_entries
        usage = await control.require_typed_budgets().read_typed_budget_usage(root_budget_owner("alpha", "receipt-root"), "dispatches")
        assert usage.actual == 1
        assert refusal is None, {"receipt_read_refused": refusal, "host_entries": handler_entries, "actual_dispatches": usage.actual}
    try:
        asyncio.run(asyncio.wait_for(scenario(), timeout=60))
    finally:
        control.close()
