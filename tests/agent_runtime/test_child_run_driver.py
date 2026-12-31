"""父任务挂起 + 孩子独立执行 + 唤醒父任务（HA05 第 3–4 层）。

作者定的语义在这里落成一条可跑通的链：

1. 父任务委派 → 孩子登记成 `planned`，**父任务挂起并释放自己的执行槽**；
2. 驱动领走这条孩子（CAS `planned` → `running`）并在自己的执行身份下跑完；
3. 结果写进父任务等的那一笔交互记录 → 父任务被唤醒（新的 resume attempt）；
4. 父任务恢复时，`assemble_resume_messages` 交出来的就是**孩子带来源与版本的结果**。

整条链只用临时 vault、脚本流，不调用真实 Provider。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from backend.agent_child_runner import ReadonlyChildRunner
from backend.agent_core.types import AssistantMessage, StopReason, ToolCall, UserMessage
from backend.agent_runtime.checkpoint import as_record, checkpoint_from_pause
from backend.agent_runtime.resume_messages import assemble_resume_messages
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import core_script  # noqa: E402


def _run(coro):
    async def guard():
        return await asyncio.wait_for(coro, timeout=30)

    return asyncio.run(guard())


def _suspended_parent_with_child(tmp_path: Path):
    """造一个「父任务委派后挂起、孩子在册等执行」的状态。"""

    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    entity = story.create_entity(kind="character", name="林默", summary="守塔人")
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="child-driver", prompt="整理资料冲突")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="parent-worker")
    assert attempt is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=notes,
        workspace_root=notes,
        operation_journal=journal,
        authorization_mode="auto",
        worker_id="parent-worker",
        lease_token=attempt["lease_token"],
        # HR01：登记要有一份可核验的服务端范围事实（作者直属入口显式声明作者档）。
        context_snapshot={"scope": "author"},
    )
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=journal,
        story_store=story,
        notes_root=notes,
        stream_fn=core_script(output_text="两条资料的冲突在时间线。"),
        model=None,
        parent_context=context,
        scope_refs=(entity["id"],),
        parent_remaining_budget=8.0,
        visible_tool_names=("get_material_detail", "write_chapter"),
        child_run_id_factory=lambda: "child-driver-1",
        material_reader=lambda ref: story.get_entity(str(ref)),
        call_id="delegate-call-1",
        model_action_id="delegate-action-1",
    )
    started = _run(runner.start({"instruction": "整理冲突", "material_refs": (entity["id"],), "budget": 2.0}))
    assert started["status"] == "waiting", started
    child_run_id = str(started["child_run_id"])

    call = ToolCall(id="delegate-call-1", name="delegate_readonly_analysis", arguments={"instruction": "整理冲突"})
    journal.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        pending={
            "kind": "child_wait",
            "items": [
                {
                    "tool_call_id": "delegate-call-1",
                    "tool_name": "delegate_readonly_analysis",
                    "args": {"instruction": "整理冲突"},
                    "child_run_id": child_run_id,
                }
            ],
            "batch_id": "batch-child-1",
            "version": 1,
        },
        result_history=[],
    )
    checkpoint = checkpoint_from_pause(
        run_id=str(attempt["run_id"]),
        tool_calls=[call],
        executed_tool_call_ids=[],
        pending_tool_call_ids=["delegate-call-1"],
        # transcript 只放真正的 core 消息：`TextContent` 不是消息，混进去会在落库的 codec
        # 那一步炸（role=None）—— 与 resume 路径读的是同一种形状。
        transcript=[
            UserMessage(content="整理资料冲突"),
            AssistantMessage(content=[call], stop_reason=StopReason.TOOL_USE),
        ],
        context=context,
        # 故意不带 registry、也不写配置/指令/政策指纹：这份夹具模拟的是**迁移期/无指纹的旧形状
        # checkpoint**（`legacy_contract_unavailable` 那条兼容路径）。带上工具指纹却留空配置指纹会
        # 让 `plan_resume` 正确地拒绝恢复（「指纹为空或已变化」）—— 那是守卫在工作，不是产品缺陷。
        registry=None,
    )
    journal.save_checkpoint(
        as_record(checkpoint),
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=str(attempt["id"]),
        run_id=str(attempt["run_id"]),
    )
    return story, journal, session, turn, entity, child_run_id, checkpoint


def test_the_driver_runs_the_child_then_wakes_the_waiting_parent(tmp_path):
    story, journal, session, turn, entity, child_run_id, checkpoint = _suspended_parent_with_child(tmp_path)
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path / "notes",
        stream_fn_factory=lambda **_kwargs: core_script(output_text="两条资料的冲突在时间线。"),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )

    reports = _run(service.run_pending_child_runs("alpha"))
    assert len(reports) == 1, reports
    payload = reports[0]["payload"]
    assert payload["status"] == "succeeded", payload
    assert payload["findings"] == "两条资料的冲突在时间线。"
    assert payload["source"]["child_run_id"] == child_run_id
    assert payload["version"] == {entity["id"]: str(story.get_entity(entity["id"])["revision_id"])}
    assert reports[0]["parent"]["woke"] is True, reports[0]

    rows = journal.list_child_runs(turn["id"])
    assert rows[0]["status"] == "succeeded" and rows[0]["budget_used"] == 1.0

    # 父任务等的那一笔已经带上孩子的结果（决定里能读出是哪个孩子、结果与版本）。
    interaction = journal.find_child_wait_interaction(
        turn["id"], call_id="delegate-call-1", child_run_id=child_run_id
    )
    assert interaction is not None and interaction["status"] == "resolved"
    assert interaction["decision"]["child_status"] == "succeeded"
    assert interaction["decision"]["result"]["findings"] == "两条资料的冲突在时间线。"
    assert interaction["decision"]["source"]["child_run_id"] == child_run_id

    # 父任务恢复时，交出来的就是这个结果。
    resumed = assemble_resume_messages(
        checkpoint=checkpoint,
        operations=[],
        interactions=journal.list_interactions(turn["id"], include_resolved=True),
    )
    assert resumed.blocked_reasons == ()
    assert resumed.execute_calls == ()
    terminal = resumed.terminal_results[0]
    assert terminal.tool_call_id == "delegate-call-1" and terminal.is_error is False
    assert "两条资料的冲突" in "".join(str(getattr(block, "text", "")) for block in terminal.content)


def test_a_second_driver_pass_finds_nothing_to_claim_and_does_not_wake_twice(tmp_path):
    story, journal, session, turn, entity, child_run_id, checkpoint = _suspended_parent_with_child(tmp_path)
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path / "notes",
        stream_fn_factory=lambda **_kwargs: core_script(output_text="两条资料的冲突在时间线。"),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    first = _run(service.run_pending_child_runs("alpha"))
    assert first and first[0]["parent"]["woke"] is True

    second = _run(service.run_pending_child_runs("alpha"))
    assert second == [], "已经跑完的孩子又被领了一次"
    assert len(journal.list_child_runs(turn["id"])) == 1


def test_a_child_row_without_a_waiting_parent_is_still_executed(tmp_path):
    """作者入口那一跑没有父任务在等（`delegate` 直接跑完），驱动照样能把在册的孩子跑掉。"""

    story, journal, session, turn, entity, child_run_id, checkpoint = _suspended_parent_with_child(tmp_path)
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path / "notes",
        stream_fn_factory=lambda **_kwargs: core_script(output_text="只读结论。"),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    # 把那条等待记录先撤掉，模拟「没有父任务在等」。
    for item in journal.list_interactions(turn["id"]):
        journal.resolve_interaction(
            turn_id=turn["id"],
            interaction_id=str(item["id"]),
            decision={"child_status": "succeeded", "result": {"findings": "旧的"}},
        )
    reports = _run(service.run_pending_child_runs("alpha"))
    assert reports and reports[0]["payload"]["status"] == "succeeded"
    assert reports[0]["parent"]["woke"] is False


def test_an_orphaned_running_child_is_reclaimed_with_a_new_attempt(tmp_path):
    """崩溃留下的孤儿孩子：lease 过期后**同 child 新 attempt**，旧 attempt 留未知，不洗回 planned。"""

    story, journal, session, turn, entity, child_run_id, checkpoint = _suspended_parent_with_child(tmp_path)
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path / "notes",
        stream_fn_factory=lambda **_kwargs: core_script(output_text="两条资料的冲突在时间线。"),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    # 另一个 worker 领走之后崩了：attempt 还在，lease 已过期。
    dead = journal.claim_child_attempt(child_run_id, worker_id="dead-worker", lease_seconds=0.001)
    assert dead is not None
    assert journal.get_child_run(child_run_id)["status"] == "running"

    reports = _run(service.run_pending_child_runs("alpha", orphan_grace_seconds=0.0))
    assert len(reports) == 1, reports
    assert reports[0]["requeued_as_orphan"] is True
    assert reports[0]["payload"]["status"] == "succeeded"
    assert reports[0]["parent"]["woke"] is True

    attempts = journal.list_child_attempts(child_run_id)
    assert [item["attempt_no"] for item in attempts] == [1, 2], attempts
    assert attempts[0]["status"] == "outcome_unknown", "旧 attempt 不能被洗掉"
    assert attempts[1]["status"] == "succeeded"
    assert journal.get_child_run(child_run_id)["status"] == "succeeded"


def test_a_legacy_orphan_without_an_attempt_waits_for_the_grace_period(tmp_path):
    """旧格式的 running 行（没有 attempt/lease）不能只凭 `updated_at` 抢跑，要等宽限期。"""

    story, journal, session, turn, entity, child_run_id, checkpoint = _suspended_parent_with_child(tmp_path)
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path / "notes",
        stream_fn_factory=lambda **_kwargs: core_script(output_text="两条资料的冲突在时间线。"),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    journal.update_child_run(child_run_id, status="running", expected_statuses=("planned",))

    # 还在宽限期内：不碰它。
    assert _run(service.run_pending_child_runs("alpha", orphan_grace_seconds=3600.0)) == []
    assert journal.get_child_run(child_run_id)["status"] == "running"

    # 宽限期之后：新 attempt 接管（旧行没有 attempt，所以这是 attempt 1）。
    reports = _run(service.run_pending_child_runs("alpha", orphan_grace_seconds=0.0))
    assert len(reports) == 1, reports
    assert reports[0]["requeued_as_orphan"] is True
    assert reports[0]["payload"]["status"] == "succeeded"
    assert reports[0]["parent"]["woke"] is True
    assert journal.get_child_run(child_run_id)["status"] == "succeeded"
    attempts = journal.list_child_attempts(child_run_id)
    assert [item["attempt_no"] for item in attempts] == [1]
    assert attempts[0]["status"] == "succeeded"


def test_a_child_registered_by_one_service_instance_runs_under_another(tmp_path):
    """跨进程（这里是跨服务实例）恢复：孩子在册这件事只在账本里，换一个执行者照样能领走。"""

    story, journal, session, turn, entity, child_run_id, checkpoint = _suspended_parent_with_child(tmp_path)

    def build() -> AgentService:
        return AgentService(
            lambda _project_id: story,
            lambda _project_id: tmp_path / "notes",
            stream_fn_factory=lambda **_kwargs: core_script(output_text="两条资料的冲突在时间线。"),
            registry_factory=build_story_tool_registry,
            heartbeat_interval=0.02,
        )

    registry_owner = build()  # 只用来证明「另一个实例也能读到同一条孩子」
    assert registry_owner._store("alpha").get_child_run(child_run_id)["status"] == "planned"  # noqa: SLF001

    reports = _run(build().run_pending_child_runs("alpha"))
    assert len(reports) == 1 and reports[0]["payload"]["status"] == "succeeded"
    assert reports[0]["parent"]["woke"] is True


def test_cancelling_a_waiting_child_releases_budget_and_wakes_the_parent(tmp_path):
    """作者取消：孩子停、预留还回去，父任务带着「已取消」继续，而不是永远停在等待。"""

    story, journal, session, turn, entity, child_run_id, checkpoint = _suspended_parent_with_child(tmp_path)
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path / "notes",
        stream_fn_factory=lambda **_kwargs: core_script(output_text="两条资料的冲突在时间线。"),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )

    async def drive():
        result = await service.cancel_child_runs("alpha", session["id"], turn["id"])
        # `waiting_user` 在取消生效前的一瞬间也可能出现（那笔交互还没结算完），所以这一轮不把它
        # 当作「已经结束」：要等的是取消**之后**父任务真的被唤醒并收尾。
        for index in range(600):
            current = next(
                row
                for row in service.timeline("alpha", session["id"])["turns"]
                if row["id"] == turn["id"]
            )
            if index > 0 and current["status"] in {"succeeded", "failed", "cancelled"}:
                return result, current
            await asyncio.sleep(0.02)
        raise AssertionError(f"parent did not settle after the cancellation: last={current['status']}")

    result, current = _run(drive())
    assert result["cancelled"] == 1, result
    assert result["settled"][0]["woke"] is True, result
    interaction = journal.find_child_wait_interaction(
        turn["id"], call_id="delegate-call-1", child_run_id=child_run_id
    )
    assert interaction["decision"]["code"] == "child_cancelled"
    assert interaction["decision"]["reason"] == "作者已取消协作助手的这项任务。"
    assert current["status"] in {"succeeded", "failed"}, current
    row = journal.get_child_run(child_run_id)
    assert row["status"] == "cancelled"
    assert row["budget_reserved"] == 0.0, "取消之后预留要还回父任务"
    assert journal.reserved_child_budget(turn["id"]) == 0.0
