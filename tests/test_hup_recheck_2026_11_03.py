"""2026-11-03 复验的 R1/R2 回归：恢复失败的生命周期收敛与已 applied 回执读取。

对应审查 `docs/implementation/reviews/2026-11-03-hup-fix-recheck.md`：

* R-HUP-R1：恢复成功准入之后的任何退出路径都必须释放产品回合的共享执行槽，
  并留下失败的 run/Task 事实，不能被普通 retry 自动重发未知效果；
* R-HUP-R2：预算耗尽时，同一 operation 的**已证明成功**回执仍可只读重放，
  不调用 handler、不消耗新额度；unknown/缺回执/参数或身份不符仍然拒绝。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from backend.agent_control_store import AgentControlStore
from backend.agent_plan_projection import plan_steps_projection
from backend.agent_runtime.harness_gateway import HarnessToolPath
from backend.agent_runtime.typed_budget import (
    ToolDispatchMeter,
    TypedBudgetLedger,
    root_budget_owner,
)
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from child_process import REPO_ROOT, run_python_child
from core_script import core_script
from test_hup_planstep_approval import _approve, _service, _story
from test_hup_review_2026_11_02 import TwoWrites, _start_two_write_plan
from yanxu_harness.context.step_context import StepContextRefused
from yanxu_harness.plans.types import PlanRefused
from yanxu_harness.tools.outcomes import ToolRejected


# -- R-HUP-R1 -------------------------------------------------------------------


async def _approved_pending_step(story, vault):
    """建一份已批准、已挂起具体 write 的计划；返回服务与测量对象。"""

    journal = AgentStore(story)
    first = core_script(
        call_tools=["write_file"],
        args_for={
            "write_file": {"path": "notes/plan-step.md", "content": "approved write"}
        },
        output_text="done",
    )
    resumed = core_script(output_text="approved write done")
    scripts = [first, resumed]
    service = _service(story, vault, scripts)
    session = journal.create_session(authorization_mode="ask")
    envelope = await service.build_plan_execution_envelope("alpha")
    plan_id, plans, control = await _approve(story, envelope, session["id"])
    await service.run_plan("alpha", plan_id, max_steps=1)
    steps = await plan_steps_projection(control.require_orchestration(), "alpha", plan_id)
    pending = steps[0]["pending_approvals"][0]
    await service.resolve_plan_step_interaction(
        "alpha",
        plan_id,
        "draft",
        approved=True,
        interaction_id=pending["interaction_id"],
        schedule=False,
    )
    return journal, service, plans, control, plan_id, resumed


async def _product_turn_and_run(journal, control, plan_id):
    bindings = await control.require_orchestration().read_plan_bindings("alpha", plan_id)
    assert bindings
    run = await control.require_orchestration().load_run(bindings[0].run_id)
    assert run is not None
    turn_id = str((run.state or {}).get("planstep_turn_id") or "")
    assert turn_id
    turn = journal.get_turn(turn_id)
    attempt = journal.get_attempt(str(turn["current_attempt_id"]))
    return bindings[0], run, turn, attempt


@pytest.mark.parametrize(
    "failure_kind", ["injected_conflict", "future_checkpoint", "paused_after_approval"]
)
def test_a_resume_failure_releases_the_slot_and_leaves_explicit_failed_facts(
    tmp_path: Path, monkeypatch, failure_kind: str
) -> None:
    from backend.agent_runtime.runner import CoreHarness

    story, vault = _story(tmp_path)

    async def scenario():
        journal, service, plans, control, plan_id, resumed = await _approved_pending_step(
            story, vault
        )
        try:
            if failure_kind == "injected_conflict":
                async def refused_resume(*_args, **_kwargs):
                    raise AgentConflict("independent injected checkpoint validation failure")

                monkeypatch.setattr(CoreHarness, "resume", refused_resume)
            elif failure_kind == "paused_after_approval":
                snapshot = await plans.read(plan_id)
                await plans.pause(
                    plan_id,
                    expected_control_version=snapshot.record.control_version,
                    request_id="pause-before-resume",
                    reason="author paused",
                )
            else:
                binding = (
                    await control.require_orchestration().read_plan_bindings("alpha", plan_id)
                )[0]
                run = await control.require_orchestration().load_run(binding.run_id)
                turn_id = run.state["planstep_turn_id"]
                record = journal.load_checkpoint_record(turn_id)
                assert record is not None
                journal.save_checkpoint(
                    {**record, "schema_version": 999},
                    session_id=record["session_id"],
                    turn_id=turn_id,
                    attempt_id=record["attempt_id"],
                    run_id=record["run_id"],
                )
            with pytest.raises((AgentConflict, StepContextRefused, PlanRefused)):
                await service.run_plan("alpha", plan_id, max_steps=1)
            assert not resumed.entered, "恢复失败后不许再派发模型请求"
            assert not (vault / "notes/plan-step.md").exists(), "恢复失败后不许落盘"

            _, saved_run, product_turn, product_attempt = await _product_turn_and_run(
                journal, control, plan_id
            )
            # 产品回合/attempt 必须已经收敛，否则 1800s 租约仍占着共享执行槽。
            assert product_turn["status"] in {"failed", "cancelled"}, product_turn
            assert product_attempt["status"] in {"failed", "cancelled"}, product_attempt
            assert str((saved_run.state or {}).get("status")) == "failed", saved_run.state
            assert (saved_run.state or {}).get("planstep_turn_id") == product_turn["id"]

            # 另一个普通任务必须立刻能拿到执行槽（不必等租约过期）。
            session = journal.create_session()
            turn = journal.create_turn(
                session["id"], request_id="after-resume-error", prompt="ordinary next turn"
            )
            claim = journal.claim_attempt(turn["current_attempt_id"], worker_id="next-worker")
            assert claim is not None, {
                "product_turn": product_turn["status"],
                "product_attempt": product_attempt["status"],
            }

            # 再跑一次计划也不能偷偷重发：失败 run 是终态，普通 retry 没有新派发权。
            await service.run_plan("alpha", plan_id, max_steps=1)
            assert not resumed.entered, "失败的 run 被普通 retry 重发了"
            return control
        finally:
            control.close()

    control = asyncio.run(asyncio.wait_for(scenario(), timeout=90))
    control.close()


def test_a_paused_plan_never_dispatches_an_already_approved_tool(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)

    async def scenario():
        _, service, plans, control, plan_id, resumed = await _approved_pending_step(story, vault)
        try:
            snapshot = await plans.read(plan_id)
            await plans.pause(
                plan_id,
                expected_control_version=snapshot.record.control_version,
                request_id="pause-before-resume",
                reason="author paused",
            )
            try:
                await service.run_plan("alpha", plan_id, max_steps=1)
            except (PlanRefused, StepContextRefused):
                # 明确的控制拒绝是允许的；派发与写入绝不允许。
                pass
            assert not resumed.entered
            assert not (vault / "notes/plan-step.md").exists()
            return control
        finally:
            control.close()

    control = asyncio.run(asyncio.wait_for(scenario(), timeout=90))
    control.close()


# -- R-HUP-R2 -------------------------------------------------------------------


def _tool_context(tmp_path: Path, *, allow_handler_inspection: bool = True):
    story, vault = _story(tmp_path)
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="receipt-read", prompt="write")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="receipt-worker")
    assert claimed is not None
    control = AgentControlStore(story, enable_typed_budgets=True)
    ledger = TypedBudgetLedger(control.require_typed_budgets(), namespace="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=story,
        agent_store=journal,
        operation_journal=journal,
        notes_root=vault,
        workspace_root=vault,
        context_snapshot={"scope": "author"},
        authorization_mode="auto",
        dispatch_meter=ToolDispatchMeter(ledger, root_task_id="receipt-root")
        if allow_handler_inspection
        else None,
    )
    return story, vault, journal, control, ledger, context, turn, claimed


async def _first_write(path, context, arguments, journal, turn):
    result = await path.invoke("write_file", context, "same-write-call", arguments)
    rows = journal.list_operations(turn_id=turn["id"])
    applied = [row for row in rows if row.get("status") == "applied"]
    assert applied, rows
    return result, applied[0]


def test_an_applied_receipt_is_readable_when_the_dispatch_budget_is_spent(
    tmp_path: Path,
) -> None:
    story, vault, journal, control, ledger, context, turn, _ = _tool_context(tmp_path)

    async def scenario():
        await ledger.ensure_root(
            root_task_id="receipt-root", session_id=context.session_id, limit=1
        )
        registry = build_story_tool_registry()
        original = registry.invoke_tool_neutral
        handler_entries: list[str] = []

        async def counted(*args, **kwargs):
            handler_entries.append(args[0])
            return await original(*args, **kwargs)

        registry.invoke_tool_neutral = counted
        path = HarnessToolPath(registry)
        arguments = {"path": "notes/receipt.md", "content": "confirmed write"}
        first, _row = await _first_write(path, context, arguments, journal, turn)
        replay = await path.invoke("write_file", context, "same-write-call", arguments)
        assert replay == first, "只读重放必须返回同一份已 applied 回执"
        assert handler_entries == ["write_file"], handler_entries
        usage = await control.require_typed_budgets().read_typed_budget_usage(
            root_budget_owner("alpha", "receipt-root"), "dispatches"
        )
        assert int(usage.actual) == 1, usage
        assert (vault / "notes/receipt.md").read_text(encoding="utf-8") == "confirmed write"
        return control

    control = asyncio.run(asyncio.wait_for(scenario(), timeout=60))
    control.close()


def test_an_unknown_operation_receipt_is_not_read_back_as_success(tmp_path: Path) -> None:
    from backend.agent_tools import _tool_args_hash, operation_identity
    from yanxu_harness.errors import OutcomeUnknown

    story, vault, journal, control, ledger, context, turn, _ = _tool_context(tmp_path)

    async def scenario():
        await ledger.ensure_root(
            root_task_id="receipt-root", session_id=context.session_id, limit=1
        )
        registry = build_story_tool_registry()
        original = registry.invoke_tool_neutral
        handler_entries: list[str] = []

        async def counted(*args, **kwargs):
            handler_entries.append(args[0])
            return await original(*args, **kwargs)

        registry.invoke_tool_neutral = counted
        path = HarnessToolPath(registry)
        arguments = {"path": "notes/receipt.md", "content": "unproven write"}
        call_id = "unknown-write-call"
        operation_id = operation_identity(
            session_id=context.session_id,
            turn_id=context.turn_id,
            tool_call_id=call_id,
            args=arguments,
        )
        journal.create_operation(
            operation_id=operation_id,
            turn_id=context.turn_id,
            attempt_id=context.attempt_id,
            tool_call_id=call_id,
            tool_name="write_file",
            args_hash=_tool_args_hash(arguments),
            status="outcome_unknown",
        )
        with pytest.raises(OutcomeUnknown):
            await path.invoke("write_file", context, call_id, arguments)
        assert handler_entries == [], "unknown 回执绝不能再进 handler"
        with pytest.raises(ToolRejected):
            await path.invoke("write_file", context, call_id, arguments)
        assert handler_entries == [], handler_entries
        assert not (vault / "notes/receipt.md").exists()
        return control

    control = asyncio.run(asyncio.wait_for(scenario(), timeout=60))
    control.close()


def test_a_missing_receipt_is_not_read_back_without_a_new_dispatch_right(
    tmp_path: Path,
) -> None:
    story, vault, journal, control, ledger, context, turn, _ = _tool_context(tmp_path)

    async def scenario():
        await ledger.ensure_root(
            root_task_id="receipt-root", session_id=context.session_id, limit=1
        )
        registry = build_story_tool_registry()
        original = registry.invoke_tool_neutral
        handler_entries: list[str] = []

        async def counted(*args, **kwargs):
            handler_entries.append(args[0])
            return await original(*args, **kwargs)

        registry.invoke_tool_neutral = counted
        path = HarnessToolPath(registry)
        # `calculate` is a read tool: it consumes a dispatch but writes no operation row.
        arguments = {"expression": "1+1"}
        first = await path.invoke("calculate", context, "read-call", arguments)
        assert first is not None
        with pytest.raises(ToolRejected):
            await path.invoke("calculate", context, "read-call", arguments)
        assert handler_entries == ["calculate"], handler_entries
        usage = await control.require_typed_budgets().read_typed_budget_usage(
            root_budget_owner("alpha", "receipt-root"), "dispatches"
        )
        assert int(usage.actual) == 1, usage
        return control

    control = asyncio.run(asyncio.wait_for(scenario(), timeout=60))
    control.close()


def test_a_changed_argument_set_is_not_read_back_as_the_old_receipt(
    tmp_path: Path,
) -> None:
    story, vault, journal, control, ledger, context, turn, _ = _tool_context(tmp_path)

    async def scenario():
        await ledger.ensure_root(
            root_task_id="receipt-root", session_id=context.session_id, limit=1
        )
        registry = build_story_tool_registry()
        original = registry.invoke_tool_neutral
        handler_entries: list[str] = []

        async def counted(*args, **kwargs):
            handler_entries.append(args[0])
            return await original(*args, **kwargs)

        registry.invoke_tool_neutral = counted
        path = HarnessToolPath(registry)
        await _first_write(
            path,
            context,
            {"path": "notes/receipt.md", "content": "confirmed write"},
            journal,
            turn,
        )
        with pytest.raises(ToolRejected):
            await path.invoke(
                "write_file",
                context,
                "same-write-call",
                {"path": "notes/receipt.md", "content": "different content"},
            )
        assert handler_entries == ["write_file"], handler_entries
        assert (vault / "notes/receipt.md").read_text(encoding="utf-8") == "confirmed write"
        return control

    control = asyncio.run(asyncio.wait_for(scenario(), timeout=60))
    control.close()


def test_concurrent_receipt_reads_never_run_the_handler_twice(tmp_path: Path) -> None:
    story, vault, journal, control, ledger, context, turn, _ = _tool_context(tmp_path)

    async def scenario():
        await ledger.ensure_root(
            root_task_id="receipt-root", session_id=context.session_id, limit=1
        )
        registry = build_story_tool_registry()
        original = registry.invoke_tool_neutral
        handler_entries: list[str] = []

        async def counted(*args, **kwargs):
            handler_entries.append(args[0])
            return await original(*args, **kwargs)

        registry.invoke_tool_neutral = counted
        path = HarnessToolPath(registry)
        arguments = {"path": "notes/receipt.md", "content": "confirmed write"}
        first, _row = await _first_write(path, context, arguments, journal, turn)
        replays = await asyncio.gather(
            *(
                path.invoke("write_file", context, "same-write-call", arguments)
                for _ in range(3)
            )
        )
        assert all(item == first for item in replays), replays
        assert handler_entries == ["write_file"], handler_entries
        usage = await control.require_typed_budgets().read_typed_budget_usage(
            root_budget_owner("alpha", "receipt-root"), "dispatches"
        )
        assert int(usage.actual) == 1, usage
        return control

    control = asyncio.run(asyncio.wait_for(scenario(), timeout=60))
    control.close()


# -- 跨进程：第二张具体审批（不是同进程新建 AgentService） -------------------------

CHILD_SCRIPT = REPO_ROOT / "tests" / "hup_planstep_child_approval_script.py"


def test_a_second_approval_from_a_real_child_process_resumes_the_same_step(
    tmp_path: Path,
) -> None:
    story, vault = _story(tmp_path)
    journal = AgentStore(story)
    script = TwoWrites(call_tools=["write_file"])
    scripts = [script, script]
    service, plans, control, plan_id = _start_two_write_plan(
        story, vault, scripts, authorization_mode="ask"
    )

    async def scenario():
        port = control.require_orchestration()
        try:
            await service.run_plan("alpha", plan_id, max_steps=1)
            first = (await plan_steps_projection(port, "alpha", plan_id))[0]
            await service.resolve_plan_step_interaction(
                "alpha",
                plan_id,
                "draft",
                approved=True,
                interaction_id=first["pending_approvals"][0]["interaction_id"],
                schedule=False,
            )
            await service.run_plan("alpha", plan_id, max_steps=1)
            second = (await plan_steps_projection(port, "alpha", plan_id))[0]
            assert second["pending_approvals"], second
            assert (vault / "notes/plan-step.md").read_text(encoding="utf-8") == "write 0"
            bindings = await port.read_plan_bindings("alpha", plan_id)
            run = await port.load_run(bindings[0].run_id)
            turn_id = str((run.state or {}).get("planstep_turn_id") or "")
            before_writes = [
                item
                for item in journal.list_operations(turn_id=turn_id)
                if str(item.get("tool_name") or "") == "write_file"
            ]
            assert [item["status"] for item in before_writes] == ["applied"]
            parent_worker = service.worker_id
            return parent_worker
        finally:
            control.close()

    parent_worker = asyncio.run(asyncio.wait_for(scenario(), timeout=90))

    child = run_python_child(
        [
            str(CHILD_SCRIPT),
            "--vault",
            str(vault),
            "--plan-id",
            plan_id,
            "--step-id",
            "draft",
        ],
        timeout=180,
    )
    assert child.returncode == 0, child.stdout + child.stderr
    payload = json.loads(child.stdout.strip().splitlines()[-1])
    assert payload["worker_id"] != parent_worker, "子进程必须是一个新的 worker"
    assert payload["file"] == "write 1", payload
    assert payload["plan_status"] == "completed", payload
    assert payload["bindings"] == ["accepted"], payload
    assert payload["provider_calls"] == 1, payload
    assert payload["interactions"] == [
        {"status": "resolved", "approved": True},
        {"status": "resolved", "approved": True},
    ], payload
    # 第一笔写入没有被重做：账本里只有两笔 write_file（write 0 与 write 1）。
    assert payload["applied_writes"] == ["applied", "applied"], payload
