"""2026-11-02 独立复核的修复回归：Plan 准入/二次审批/预算降限/派发权/unknown 余额。

对应 R-HUP-01…05。所有场景仍走生产入口（`AgentService.run_plan`、
`TypedBudgetLedger`/`ToolDispatchMeter`），不另建第二套执行器。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.agent_control_store import AgentControlStore
from backend.agent_plan_projection import plan_steps_projection
from backend.agent_runtime.typed_budget import (
    ToolDispatchMeter,
    TypedBudgetLedger,
    root_budget_owner,
)
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore
from core_script import CoreScript, core_script
from test_hup_planstep_approval import _approve, _plan, _service, _story


def _ledger(tmp_path: Path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    AgentStore(story)
    control = AgentControlStore(story, enable_typed_budgets=True)
    return control, TypedBudgetLedger(control.require_typed_budgets(), namespace="alpha")


# -- R-HUP-01：拿不到共享执行槽时计划不派发，释放后原步骤推进 ----------------------------


def _expire_busy_lease(journal: AgentStore, attempt_id: str, lease_token: str) -> None:
    # 只移动占槽任务的到期时间，保持 running 状态，让生产准入逻辑自行判定槽位已释放。
    with journal._connect() as connection:
        updated = connection.execute(
            """UPDATE agent_v2_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00'
            WHERE project_id = ? AND id = ? AND status = 'running' AND lease_token = ?""",
            (journal.project_id, attempt_id, lease_token),
        )
        assert updated.rowcount == 1


def test_a_plan_step_waits_for_the_shared_slot_then_advances_the_same_step(
    tmp_path: Path,
) -> None:
    story, vault = _story(tmp_path)
    journal = AgentStore(story)
    busy_session = journal.create_session()
    busy_turn = journal.create_turn(busy_session["id"], request_id="busy", prompt="still working")
    claimed = journal.claim_attempt(
        busy_turn["current_attempt_id"], worker_id="review-busy", lease_seconds=300
    )
    assert claimed is not None
    script = core_script(output_text="plan candidate")
    scripts = [script]
    service = _service(story, vault, scripts)

    async def scenario():
        session = journal.create_session(authorization_mode="auto")
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, plans, control = await _approve(story, envelope, session["id"])
        port = control.require_orchestration()
        try:
            first = await service.run_plan("alpha", plan_id, max_steps=1)
            deferred = {
                "provider_calls": len(script.calls),
                "outcomes": [item.to_dto() for item in first],
                "bindings_before": len(await port.read_plan_bindings("alpha", plan_id)),
                "ready": len(
                    [c for c in (await port.read_ready_steps("alpha", limit=64)).candidates]
                ),
            }
            assert not script.entered, deferred
            assert first and first[0].run_status == "deferred", deferred
            assert deferred["bindings_before"] == 0, "没拿到执行槽就不许建 binding"

            # 占槽的租约过期 = 释放；同一份已批准 Plan（同一 revision/step）再推进。
            _expire_busy_lease(journal, claimed["id"], claimed["lease_token"])
            second = await service.run_plan("alpha", plan_id, max_steps=1)
            snapshot = await plans.read(plan_id)
            bindings = await port.read_plan_bindings("alpha", plan_id)
            return deferred, second, snapshot, bindings, control
        finally:
            control.close()

    deferred, second, snapshot, bindings, control = asyncio.run(
        asyncio.wait_for(scenario(), timeout=90)
    )
    control.close()

    assert deferred["provider_calls"] == 0, deferred
    assert script.calls, "释放槽位后同一步必须真的执行"
    assert second and second[0].acceptance == "accepted", [x.to_dto() for x in second]
    assert len(bindings) == 1, bindings
    assert bindings[0].step_id == "draft" and bindings[0].revision == 1, bindings
    assert snapshot.record.status.value == "completed", snapshot.record.status


# -- R-HUP-02：恢复后再次挂起要耐久写入本次 attempt 的 pending/checkpoint -----------------


class TwoWrites(CoreScript):
    """先申请写权限；之后每收到一个缺口就再请求一次写，第二次后收尾。"""

    def _next_message(self, context):
        from backend.agent_core.types import (
            AssistantMessage,
            StopReason,
            TextContent,
            ToolCall,
            ToolResultMessage,
        )

        discovered = any(
            isinstance(item, ToolResultMessage) and item.tool_name == "request_tool_capabilities"
            for item in context.messages
        )
        if not discovered:
            return AssistantMessage(
                content=[
                    ToolCall(
                        id="discover-write",
                        name="request_tool_capabilities",
                        arguments={"groups": ["workspace.write"]},
                    )
                ],
                stop_reason=StopReason.TOOL_USE,
            )
        answered = sum(
            isinstance(item, ToolResultMessage) and item.tool_name == "write_file"
            for item in context.messages
        )
        if answered < 2:
            return AssistantMessage(
                content=[
                    ToolCall(
                        id=f"write-{answered}",
                        name="write_file",
                        arguments={"path": "notes/plan-step.md", "content": f"write {answered}"},
                    )
                ],
                stop_reason=StopReason.TOOL_USE,
            )
        return AssistantMessage(
            content=[TextContent(text="two decided writes")], stop_reason=StopReason.STOP
        )


def _two_write_service(story: StoryStateStore, vault: Path, scripts: list):
    return _service(story, vault, scripts)


def _start_two_write_plan(story, vault, scripts, *, authorization_mode: str):
    session = AgentStore(story).create_session(authorization_mode=authorization_mode)
    service = _two_write_service(story, vault, scripts)
    envelope = asyncio.run(service.build_plan_execution_envelope("alpha"))
    plan_id, plans, control = asyncio.run(_approve(story, envelope, session["id"]))
    return service, plans, control, plan_id


def test_a_second_rejection_after_resume_finishes_without_replaying_the_first_write(
    tmp_path: Path,
) -> None:
    story, vault = _story(tmp_path)
    AgentStore(story)
    script = TwoWrites(call_tools=["write_file"])
    scripts = [script, script, script]
    service, plans, control, plan_id = _start_two_write_plan(
        story, vault, scripts, authorization_mode="ask"
    )

    async def scenario():
        port = control.require_orchestration()
        try:
            await service.run_plan("alpha", plan_id, max_steps=1)
            first = (await plan_steps_projection(port, "alpha", plan_id))[0]
            first_card = first["pending_approvals"][0]
            await service.resolve_plan_step_interaction(
                "alpha",
                plan_id,
                "draft",
                approved=True,
                interaction_id=first_card["interaction_id"],
                schedule=False,
            )
            await service.run_plan("alpha", plan_id, max_steps=1)
            second = (await plan_steps_projection(port, "alpha", plan_id))[0]
            second_card = second["pending_approvals"][0]
            assert second_card["interaction_id"] != first_card["interaction_id"]
            await service.resolve_plan_step_interaction(
                "alpha",
                plan_id,
                "draft",
                approved=False,
                interaction_id=second_card["interaction_id"],
                reason="第二次写入也不要",
                schedule=False,
            )
            outcomes = await service.run_plan("alpha", plan_id, max_steps=1)
            snapshot = await plans.read(plan_id)
            return outcomes, snapshot, control
        finally:
            control.close()

    outcomes, snapshot, control = asyncio.run(asyncio.wait_for(scenario(), timeout=90))
    control.close()

    assert outcomes and outcomes[0].acceptance == "accepted", [x.to_dto() for x in outcomes]
    # 第一笔批准写入只执行一次；第二笔被拒绝，没有落盘。
    assert (vault / "notes/plan-step.md").read_text(encoding="utf-8") == "write 0"
    assert snapshot.record.status.value == "completed", snapshot.record.status


def test_a_second_approval_after_a_rebuilt_service_resumes_from_the_saved_checkpoint(
    tmp_path: Path,
) -> None:
    story, vault = _story(tmp_path)
    AgentStore(story)
    script = TwoWrites(call_tools=["write_file"])
    scripts = [script, script, script]
    first_service, plans, control, plan_id = _start_two_write_plan(
        story, vault, scripts, authorization_mode="ask"
    )

    async def scenario():
        port = control.require_orchestration()
        try:
            await first_service.run_plan("alpha", plan_id, max_steps=1)
            first = (await plan_steps_projection(port, "alpha", plan_id))[0]
            first_card = first["pending_approvals"][0]
            await first_service.resolve_plan_step_interaction(
                "alpha",
                plan_id,
                "draft",
                approved=True,
                interaction_id=first_card["interaction_id"],
                schedule=False,
            )
            await first_service.run_plan("alpha", plan_id, max_steps=1)
            second = (await plan_steps_projection(port, "alpha", plan_id))[0]
            second_card = second["pending_approvals"][0]
            assert second_card["interaction_id"] != first_card["interaction_id"]
            assert (vault / "notes/plan-step.md").read_text(encoding="utf-8") == "write 0"

            # “重建服务”：同进程内的新 AgentService（内存里的 planstep 映射为空），
            # 批准第二张卡。真实 OS 进程退出的跨进程夹具见
            # tests/test_hup_recheck_2026_11_03.py。
            restarted = _two_write_service(story, vault, scripts)
            assert not restarted._planstep_turns
            await restarted.resolve_plan_step_interaction(
                "alpha",
                plan_id,
                "draft",
                approved=True,
                interaction_id=second_card["interaction_id"],
                schedule=False,
            )
            outcomes = await restarted.run_plan("alpha", plan_id, max_steps=1)
            snapshot = await plans.read(plan_id)
            return outcomes, snapshot, control
        finally:
            control.close()

    outcomes, snapshot, control = asyncio.run(asyncio.wait_for(scenario(), timeout=90))
    control.close()

    assert outcomes and outcomes[0].acceptance == "accepted", [x.to_dto() for x in outcomes]
    assert (vault / "notes/plan-step.md").read_text(encoding="utf-8") == "write 1"
    assert snapshot.record.status.value == "completed", snapshot.record.status


# -- R-HUP-03：任何单位的降限都不能被 token 单调规则吞掉 ---------------------------------


def test_lowering_the_root_request_limit_survives_token_bounds(tmp_path: Path) -> None:
    control, ledger = _ledger(tmp_path)
    try:
        asyncio.run(
            ledger.ensure_root(
                root_task_id="root-lower", session_id="s", limit=4, token_bounds=(100, 10)
            )
        )
        first = asyncio.run(
            control.require_typed_budgets().read_budget_policy(
                root_budget_owner("alpha", "root-lower")
            )
        )
        asyncio.run(
            ledger.ensure_root(
                root_task_id="root-lower", session_id="s", limit=1, token_bounds=(100, 10)
            )
        )
        policy = asyncio.run(
            control.require_typed_budgets().read_budget_policy(
                root_budget_owner("alpha", "root-lower")
            )
        )
        assert first is not None and policy is not None
        assert first.limit_for("input_tokens").limit == 400
        assert policy.limit_for("model_requests").limit == 1, policy
        assert policy.limit_for("dispatches").limit == 1, policy
        # token 上限仍按单调不降保留，并在变更记录里写明原因（不是静默丢字段）。
        assert policy.limit_for("input_tokens").limit == 400, policy
        changes = asyncio.run(
            control.require_typed_budgets().read_budget_policy_changes(
                root_budget_owner("alpha", "root-lower")
            )
        )
        assert changes and "input_tokens" in changes[-1].reason, changes
    finally:
        control.close()


def test_removing_a_token_bound_keeps_it_but_still_applies_the_request_reduction(
    tmp_path: Path,
) -> None:
    control, ledger = _ledger(tmp_path)
    try:
        asyncio.run(
            ledger.ensure_root(
                root_task_id="root-drop", session_id="s", limit=4, token_bounds=(100, 10)
            )
        )
        asyncio.run(ledger.ensure_root(root_task_id="root-drop", session_id="s", limit=2))
        policy = asyncio.run(
            control.require_typed_budgets().read_budget_policy(
                root_budget_owner("alpha", "root-drop")
            )
        )
        assert policy is not None
        assert policy.limit_for("model_requests").limit == 2, policy
        assert policy.limit_for("input_tokens").limit == 400, policy
        assert policy.limit_for("output_tokens").limit == 40, policy
    finally:
        control.close()


def test_a_reduction_below_already_reserved_usage_is_not_reported_as_available(
    tmp_path: Path,
) -> None:
    control, ledger = _ledger(tmp_path)
    try:
        asyncio.run(ledger.ensure_root(root_task_id="root-busy", session_id="s", limit=4))
        reservation = asyncio.run(
            ledger.reserve(root_task_id="root-busy", dispatch_identity="already-running")
        )
        assert reservation is not None
        asyncio.run(ledger.ensure_root(root_task_id="root-busy", session_id="s", limit=1))
        balance = asyncio.run(ledger.balance(root_task_id="root-busy", limit=1))
        assert balance["limit"] == 1, balance
        assert balance["reserved"] == 1, balance
        assert balance["available"] == 0, balance
        assert (
            asyncio.run(ledger.reserve(root_task_id="root-busy", dispatch_identity="new-one"))
            is None
        )
    finally:
        control.close()


# -- R-HUP-04：只有仍 RESERVED 且抢到持久派发权的预留才能执行工具 -------------------------


@pytest.mark.parametrize("state", ["unknown", "released"])
def test_a_reconstructed_tool_meter_refuses_an_unknown_or_released_replay(
    tmp_path: Path, state: str
) -> None:
    control, ledger = _ledger(tmp_path)
    try:
        asyncio.run(ledger.ensure_root(root_task_id=f"root-{state}", session_id="s", limit=1))
        first = ToolDispatchMeter(ledger, root_task_id=f"root-{state}")
        reservation = asyncio.run(first.reserve(dispatch_identity="tool:stable:attempt-1"))
        assert reservation is not None
        if state == "unknown":
            asyncio.run(first.unknown(reservation, "remote result unknown"))
        else:
            asyncio.run(first.release(reservation, note="the gate refused"))
        replay = asyncio.run(
            ToolDispatchMeter(ledger, root_task_id=f"root-{state}").reserve(
                dispatch_identity="tool:stable:attempt-1"
            )
        )
        assert replay is None, replay
    finally:
        control.close()


def test_two_tool_meters_cannot_both_authorize_one_reserved_dispatch(tmp_path: Path) -> None:
    control, ledger = _ledger(tmp_path)
    try:
        asyncio.run(ledger.ensure_root(root_task_id="root-race", session_id="s", limit=2))
        grant = asyncio.run(
            ledger.reserve(root_task_id="root-race", dispatch_identity="tool:race", unit="dispatches")
        )
        assert grant is not None
        # 先构造一条未结算的预留，再由两把计量器同时读回同一身份：只有一把能拿到派发权
        # （持久账上的 `dispatch_authorized` CAS），另一把必须阻塞。
        from backend.agent_runtime.dispatch_phases import DispatchPhaseLog

        claims = DispatchPhaseLog(control.require_typed_budgets().path)
        assert claims.claim(grant.reservation_id) is True
        second = ToolDispatchMeter(ledger, root_task_id="root-race").reserve(
            dispatch_identity="tool:race"
        )
        assert asyncio.run(second) is None
    finally:
        control.close()


def test_unknown_root_usage_is_not_reported_as_available(tmp_path: Path) -> None:
    control, ledger = _ledger(tmp_path)
    try:
        asyncio.run(ledger.ensure_root(root_task_id="root-unknown-balance", session_id="s", limit=1))
        reservation = asyncio.run(
            ledger.reserve(root_task_id="root-unknown-balance", dispatch_identity="lost")
        )
        assert reservation is not None
        asyncio.run(ledger.settle(reservation.reservation_id, unknown=True, note="remote unknown"))
        balance = asyncio.run(ledger.balance(root_task_id="root-unknown-balance", limit=1))
        assert balance["unknown"] == 1, balance
        assert balance["available"] == 0, balance
    finally:
        control.close()


def _named_plan(envelope, *, session_id: str, plan_id: str):
    from yanxu_harness.plans.types import AcceptanceCriterion, PlanDefinition, StepDefinition

    return PlanDefinition(
        namespace="alpha",
        session_id=session_id,
        plan_id=plan_id,
        revision=1,
        title=plan_id,
        goal="写一句，然后说明。",
        execution_envelope=envelope,
        steps=(
            StepDefinition(
                step_id="draft",
                title="写文件",
                instruction="写一句说明。",
                acceptance_criteria=(
                    AcceptanceCriterion("candidate", "plan.candidate_present", "1"),
                ),
            ),
        ),
    )


async def _approve_named(story, definition):
    from backend.agent_plan_service import AgentPlanService, PlanActor

    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    plans = AgentPlanService(
        control, actor=PlanActor(principal="author:alpha", project_id="alpha")
    )
    created = await plans.create_candidate(definition, request_id=f"create-{definition.plan_id}")
    reviewed = await plans.request_review(
        created.record.plan_id,
        expected_control_version=created.record.control_version,
        request_id=f"send-{definition.plan_id}",
    )
    await plans.decide_approval(
        created.record.plan_id,
        decision="approved",
        decision_id=f"approve-{definition.plan_id}",
        expected_control_version=reviewed.record.control_version,
        request_id=f"approve-{definition.plan_id}",
        draft=reviewed,
    )
    return plans, control


class _GatedScript(CoreScript):
    """在模型调用处停住，直到测试放行：用来把执行槽按住。"""

    def __init__(self, gate, **kwargs):
        super().__init__(**kwargs)
        self._gate = gate

    async def __call__(self, model, context, options=None):
        # 先标记「已进入模型调用」，再等放行：闸门要按住的正是执行槽。
        self.entered = True
        await self._gate.wait()
        return await super().__call__(model, context, options)


def test_a_second_approved_plan_defers_while_the_first_holds_the_slot(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)
    journal = AgentStore(story)
    gate = asyncio.Event()
    held = _GatedScript(gate, output_text="first plan done")
    other = core_script(output_text="second plan done")
    scripts = [held, other]
    service = _service(story, vault, scripts)

    async def scenario():
        first_session = journal.create_session(authorization_mode="auto")
        second_session = journal.create_session(authorization_mode="auto")
        envelope = await service.build_plan_execution_envelope("alpha")
        plans_a, control_a = await _approve_named(
            story, _named_plan(envelope, session_id=first_session["id"], plan_id="plan-held")
        )
        plans_b, control_b = await _approve_named(
            story, _named_plan(envelope, session_id=second_session["id"], plan_id="plan-waiter")
        )
        try:
            running = asyncio.create_task(service.run_plan("alpha", "plan-held", max_steps=1))
            for _ in range(200):
                if held.entered:
                    break
                await asyncio.sleep(0.01)
            assert held.entered, "第一份计划没有进入执行"
            while not other.calls:
                deferred = await service.run_plan("alpha", "plan-waiter", max_steps=1)
                if deferred:
                    break
                await asyncio.sleep(0.01)
            gate.set()
            first = await running
            snapshot_a = await plans_a.read("plan-held")
            snapshot_b = await plans_b.read("plan-waiter")
            return deferred, first, snapshot_a, snapshot_b, control_a, control_b
        finally:
            control_a.close()
            control_b.close()

    deferred, first, snapshot_a, snapshot_b, control_a, control_b = asyncio.run(
        asyncio.wait_for(scenario(), timeout=90)
    )
    control_a.close()
    control_b.close()

    assert deferred and deferred[0].run_status == "deferred", [x.to_dto() for x in deferred]
    assert not other.calls, "第二份计划没拿到槽位就不许派发"
    assert first and first[0].acceptance == "accepted", [x.to_dto() for x in first]
    assert snapshot_a.record.status.value == "completed", snapshot_a.record.status
    assert snapshot_b.record.status.value in {"approved", "executing"}, snapshot_b.record.status


def test_a_deferred_plan_cannot_dispatch_after_the_author_cancels_it(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)
    journal = AgentStore(story)
    busy_session = journal.create_session()
    busy_turn = journal.create_turn(busy_session["id"], request_id="busy", prompt="still working")
    claimed = journal.claim_attempt(
        busy_turn["current_attempt_id"], worker_id="review-busy", lease_seconds=300
    )
    assert claimed
    script = core_script(output_text="should never run")
    service = _service(story, vault, [script])

    async def scenario():
        session = journal.create_session(authorization_mode="auto")
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, plans, control = await _approve(story, envelope, session["id"])
        try:
            first = await service.run_plan("alpha", plan_id, max_steps=1)
            assert first and first[0].run_status == "deferred", [x.to_dto() for x in first]
            await plans.cancel(
                plan_id,
                reason="作者取消",
                expected_control_version=(await plans.read(plan_id)).record.control_version,
                request_id="cancel-after-defer",
            )
            _expire_busy_lease(journal, claimed["id"], claimed["lease_token"])
            second = await service.run_plan("alpha", plan_id, max_steps=1)
            snapshot = await plans.read(plan_id)
            return first, second, snapshot, control
        finally:
            control.close()

    first, second, snapshot, control = asyncio.run(asyncio.wait_for(scenario(), timeout=90))
    control.close()

    assert first and first[0].run_status == "deferred", [x.to_dto() for x in first]
    assert not script.entered, "取消之后不许再派发"
    assert second == [] or all(item.run_status != "completed" for item in second), [
        x.to_dto() for x in second
    ]
    assert snapshot.record.status.value == "cancelled", snapshot.record.status


def test_a_smaller_token_window_alone_does_not_churn_the_policy(tmp_path: Path) -> None:
    """保留旧 token 上限后若没有任何可生效变化，就不该写一条空变更。"""

    control, ledger = _ledger(tmp_path)
    try:
        asyncio.run(
            ledger.ensure_root(
                root_task_id="root-nochurn", session_id="s", limit=4, token_bounds=(100, 10)
            )
        )
        owner = root_budget_owner("alpha", "root-nochurn")
        first = asyncio.run(control.require_typed_budgets().read_budget_policy(owner))
        before = len(asyncio.run(control.require_typed_budgets().read_budget_policy_changes(owner)))
        asyncio.run(
            ledger.ensure_root(
                root_task_id="root-nochurn", session_id="s", limit=4, token_bounds=(50, 5)
            )
        )
        after = asyncio.run(control.require_typed_budgets().read_budget_policy(owner))
        changes = asyncio.run(control.require_typed_budgets().read_budget_policy_changes(owner))
        assert first is not None and after is not None
        assert after.digest == first.digest, after
        assert after.limit_for("input_tokens").limit == 400, after
        assert len(changes) == before, changes
    finally:
        control.close()


def test_the_root_request_limit_can_be_raised_and_lowered_back(tmp_path: Path) -> None:
    """回到曾经用过的额度也是一次真实变更，不能撞上不可复用的旧 policy version。"""

    control, ledger = _ledger(tmp_path)
    try:
        asyncio.run(ledger.ensure_root(root_task_id="root-toggle", session_id="s", limit=1))
        asyncio.run(ledger.ensure_root(root_task_id="root-toggle", session_id="s", limit=4))
        asyncio.run(ledger.ensure_root(root_task_id="root-toggle", session_id="s", limit=1))
        policy = asyncio.run(
            control.require_typed_budgets().read_budget_policy(
                root_budget_owner("alpha", "root-toggle")
            )
        )
        assert policy is not None
        assert policy.limit_for("model_requests").limit == 1, policy
        assert policy.limit_for("dispatches").limit == 1, policy
    finally:
        control.close()
