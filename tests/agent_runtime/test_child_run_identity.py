"""SA01a：子运行是**独立持久对象**（自己的 run/attempt、lease/fencing、取消版本、绝对期限）。

这一层要证明的不是「父子关系行还在」，而是：

* 子运行有自己的持久 `run_id`（不是父 run id 拼接）与每次领取的独立 `attempt`；
* 每次 attempt 有自己的历史/checkpoint 引用与真实用量，父 transcript 不被复制；
* 领取带 lease + fencing：活 lease 拒绝第二次领取，过期后**同 child 新 attempt**，
  旧 attempt 保留为未知而不是洗回 queued；
* 取消版本单调，迟到 worker 的终态写入被拒；
* 期限是绝对时刻，继承父任务且新 attempt 不刷新。

只用临时 vault 与脚本流，不调用真实 Provider。
"""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.agent_child_runner import ReadonlyChildRunner
from backend.agent_core.types import AssistantMessage, StopReason, ToolCall, UserMessage
from backend.agent_service import AgentService
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import core_script  # noqa: E402


def _run(coro):
    async def guard():
        return await asyncio.wait_for(coro, timeout=30)

    return asyncio.run(guard())


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def suspend_parent_attempt(journal: AgentStore, attempt_id: str) -> None:
    """把父 attempt 置成生产形状的「挂起并释放执行槽」：`waiting_user` + 清租约。

    生产里这一步由 `AgentStore.persist_deferred_interaction` 在同一事务里完成；夹具没有
    交互记录，所以只把执行权那一格改对 —— 共享执行池（容量 1）因此空出来给孩子。
    """

    with journal._connect() as connection:  # noqa: SLF001 - 测试夹具与 store 共用连接
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE agent_v2_attempts SET status = 'waiting_user', lease_token = NULL, "
            "lease_expires_at = NULL WHERE project_id = ? AND id = ?",
            (journal.project_id, str(attempt_id)),
        )


def _parent_fixture(tmp_path: Path, *, budget: float = 8.0):
    """一个可登记孩子的父任务上下文（父 run/attempt 来自宿主执行存储）。"""

    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    entity = story.create_entity(kind="character", name="林默", summary="守塔人")
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="child-identity", prompt="整理资料冲突")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="parent-worker")
    assert attempt is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=str(attempt["run_id"]),
        attempt_id=str(attempt["id"]),
        store=story,
        notes_root=notes,
        workspace_root=notes,
        operation_journal=journal,
        authorization_mode="auto",
        worker_id="parent-worker",
        lease_token=str(attempt["lease_token"]),
        context_snapshot={"scope": "author"},
    )
    return story, journal, session, turn, entity, context, attempt


def _child_runner(journal: AgentStore, story: StoryStateStore, notes: Path, context: AgentToolContext, entity: dict):
    return ReadonlyChildRunner(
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
        child_run_id_factory=lambda: "child-identity-1",
        material_reader=lambda ref: story.get_entity(str(ref)),
        call_id="delegate-call-1",
        model_action_id="delegate-action-1",
    )


def _register(tmp_path: Path, **kwargs):
    story, journal, session, turn, entity, context, attempt = _parent_fixture(tmp_path)
    runner = _child_runner(journal, story, context.notes_root, context, entity)
    started = _run(
        runner.start(
            {
                "instruction": "整理冲突",
                "material_refs": (entity["id"],),
                "budget": 2.0,
                "call_id": "delegate-call-1",
                "model_action_id": "delegate-action-1",
                **kwargs.get("start_extra", {}),
            }
        )
    )
    assert started["status"] == "waiting", started
    return story, journal, session, turn, entity, context, attempt, runner, str(started["child_run_id"])


# -- 独立身份 -------------------------------------------------------------------


def test_a_child_run_gets_its_own_run_and_attempt_identity(tmp_path):
    story, journal, session, turn, entity, context, parent_attempt, runner, child_run_id = _register(tmp_path)

    row = journal.get_child_run(child_run_id)
    assert row["run_id"], "子运行没有自己的持久 run id"
    assert "child" not in row["run_id"] or ":child:" not in row["run_id"], row["run_id"]
    assert row["run_id"] != str(parent_attempt["run_id"]), "子 run id 不能是父 run id 的复用/拼接"

    reports = _run(AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path / "notes",
        stream_fn_factory=lambda **_kwargs: core_script(output_text="两条资料的冲突在时间线。"),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    ).run_pending_child_runs("alpha"))
    assert len(reports) == 1 and reports[0]["payload"]["status"] == "succeeded", reports

    attempts = journal.list_child_attempts(child_run_id)
    assert len(attempts) == 1, attempts
    attempt = attempts[0]
    assert attempt["attempt_no"] == 1
    assert attempt["status"] == "succeeded"
    assert attempt["worker_id"], "attempt 没有记录领取者"
    assert float(attempt["fence"]) >= 1
    run = journal.get_child_run(child_run_id)
    assert run["current_attempt_id"] == attempt["attempt_id"]
    assert int(run["attempt_count"]) == 1


def test_the_child_runs_under_its_own_execution_identity_not_the_parents(tmp_path):
    """孩子的工具上下文用它自己的 run/attempt 身份；父身份不被复用。"""

    story, journal, session, turn, entity, context, parent_attempt, runner, child_run_id = _register(tmp_path)
    seen: dict[str, str] = {}
    original = runner._run_child  # noqa: SLF001 - 断言执行身份用的就是子对象

    async def spy(
        plan, request, *, run_id="", attempt_id="",
        worker_id="", lease_token="", cancellation_token=None,
    ):
        row = journal.get_child_run(child_run_id)
        seen["run_id"] = str(row["run_id"])
        seen["parent_run_id"] = str(parent_attempt["run_id"])
        outcome = await original(
            plan, request, run_id=run_id, attempt_id=attempt_id,
            worker_id=worker_id, lease_token=lease_token,
            cancellation_token=cancellation_token,
        )
        attempt = journal.list_child_attempts(child_run_id)[0]
        seen["attempt_id"] = str(attempt["attempt_id"])
        seen["child_run_id"] = child_run_id
        return outcome

    runner._run_child = spy  # type: ignore[assignment]
    payload = _run(runner.execute(child_run_id))
    assert payload["status"] == "succeeded", payload
    assert seen["run_id"] != seen["parent_run_id"]
    assert seen["attempt_id"] != seen["child_run_id"], "attempt id 不能直接拿 child id 顶替"


# -- 每次领取一个 attempt ---------------------------------------------------------


def test_each_claim_creates_a_new_attempt_and_keeps_the_lost_one_unknown(tmp_path):
    story, journal, session, turn, entity, context, parent_attempt, runner, child_run_id = _register(tmp_path)

    base = datetime.now(timezone.utc)
    first = journal.claim_child_attempt(
        child_run_id, worker_id="worker-1", lease_seconds=60.0, now=_iso(base)
    )
    assert first is not None
    first_attempt_id = str(first["attempt"]["attempt_id"])
    assert first["attempt"]["attempt_no"] == 1

    # 活 lease 还在：第二个 worker 领不走（用显式时刻判，不依赖本机快慢）。
    assert (
        journal.claim_child_attempt(
            child_run_id, worker_id="worker-2", lease_seconds=60.0,
            now=_iso(base + timedelta(seconds=30)),
        )
        is None
    )

    # 失联 worker 已报告的消耗留在旧 attempt 上（结算仍要看得见）。
    journal.record_child_attempt_checkpoint(
        first_attempt_id,
        worker_id="worker-1",
        lease_token=str(first["attempt"]["lease_token"]),
        usage={"model_requests": 1},
    )

    # lease 过期：新的领取是同 child 下的**新 attempt**，旧 attempt 留成未知（带原用量）。
    # 执行池按**真实**时刻计活跃运行，所以这里把旧 attempt 的租约直接改成过去（等价于 worker 死了、
    # 租约自然到期），不靠模拟未来时刻。
    with journal._connect() as connection:  # noqa: SLF001 - 测试夹具与 store 共用连接
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE agent_v2_child_attempts SET lease_expires_at = ? WHERE project_id = ? AND attempt_id = ?",
            (_iso(base - timedelta(seconds=1)), journal.project_id, first_attempt_id),
        )
    second = journal.claim_child_attempt(child_run_id, worker_id="worker-2", lease_seconds=60.0)
    assert second is not None, "过期 lease 之后应当能重领"
    assert second["attempt"]["attempt_no"] == 2
    assert second["attempt"]["attempt_id"] != first_attempt_id

    attempts = journal.list_child_attempts(child_run_id)
    assert [item["attempt_no"] for item in attempts] == [1, 2]
    lost = next(item for item in attempts if item["attempt_no"] == 1)
    assert lost["status"] == "outcome_unknown", lost
    assert float(lost["usage"]["model_requests"]) == 1.0, "旧 attempt 的未知消耗必须保留"
    run = journal.get_child_run(child_run_id)
    assert run["status"] == "running"
    assert run["current_attempt_id"] == second["attempt"]["attempt_id"]


def test_a_stale_worker_cannot_write_a_newer_attempts_terminal_state(tmp_path):
    story, journal, session, turn, entity, context, parent_attempt, runner, child_run_id = _register(tmp_path)

    first = journal.claim_child_attempt(child_run_id, worker_id="worker-1", lease_seconds=0.001)
    assert first is not None
    later = _iso(datetime.now(timezone.utc) + timedelta(seconds=5))
    second = journal.claim_child_attempt(child_run_id, worker_id="worker-2", lease_seconds=60.0, now=later)
    assert second is not None

    with pytest.raises(AgentConflict):
        journal.complete_child_attempt(
            str(first["attempt"]["attempt_id"]),
            worker_id="worker-1",
            lease_token=str(first["attempt"]["lease_token"]),
            status="succeeded",
            result={"findings": "旧 worker 的结论", "sources": []},
        )
    run = journal.get_child_run(child_run_id)
    assert run["status"] == "running", "旧 worker 不能把仍在跑的子运行写成终态"
    assert run["current_attempt_id"] == second["attempt"]["attempt_id"]


# -- 自有历史 / checkpoint ---------------------------------------------------------


def test_a_child_keeps_its_own_bounded_history_and_checkpoint(tmp_path):
    story, journal, session, turn, entity, context, parent_attempt, runner, child_run_id = _register(tmp_path)
    _run(runner.execute(child_run_id))

    attempt = journal.list_child_attempts(child_run_id)[0]
    history = attempt["history"]
    assert isinstance(history, list) and history, "子 attempt 没有留下自己的历史"
    # 子历史里是孩子自己的消息，不夹带父任务的 transcript。
    serialized = str(history)
    assert "整理资料冲突" not in serialized or "只读分析任务" in serialized
    assert attempt["checkpoint"], "子 attempt 没有留下自己的 checkpoint 引用"

    # 父任务的 checkpoint 账本里没有把子历史写进父 transcript。
    parent_checkpoint = journal.load_checkpoint_record(turn["id"])
    assert parent_checkpoint is None or "两条资料的冲突" not in str(parent_checkpoint)


# -- 取消版本 --------------------------------------------------------------------


def test_cancelling_a_child_bumps_its_cancel_version_and_blocks_late_writes(tmp_path):
    story, journal, session, turn, entity, context, parent_attempt, runner, child_run_id = _register(tmp_path)
    claimed = journal.claim_child_attempt(child_run_id, worker_id="worker-1", lease_seconds=60.0)
    assert claimed is not None

    before = int(journal.get_child_run(child_run_id)["cancel_version"])
    journal.cancel_child_run(child_run_id, error_code="author_cancelled")
    after = journal.get_child_run(child_run_id)["cancel_version"]
    assert after == before + 1, "取消必须推进取消版本"
    assert journal.get_child_run(child_run_id)["status"] == "cancelled"

    with pytest.raises(AgentConflict):
        journal.complete_child_attempt(
            str(claimed["attempt"]["attempt_id"]),
            worker_id="worker-1",
            lease_token=str(claimed["attempt"]["lease_token"]),
            status="succeeded",
            result={"findings": "迟到的结论", "sources": []},
        )
    assert journal.get_child_run(child_run_id)["status"] == "cancelled"


def test_the_public_projection_hides_the_child_runtime_identity(tmp_path):
    """SA01a：新的 run/attempt/lease/fencing/期限字段**不进**作者侧投影（工具/结果照旧可见）。"""

    from backend.agent_contracts import public_child_run

    story, journal, session, turn, entity, context, parent_attempt, runner, child_run_id = _register(tmp_path)
    _run(runner.execute(child_run_id))
    projected = public_child_run(journal.get_child_run(child_run_id))
    for forbidden in (
        "run_id", "root_task_id", "current_attempt_id", "attempt_count", "fence",
        "cancel_version", "deadline_at", "lease_token", "lease_expires_at", "worker_id",
        "scope_fact", "scope_fingerprint",
    ):
        assert forbidden not in projected, f"{forbidden} 不该进作者侧投影"
    assert projected["status"] == "succeeded"
    assert projected["result"]["sources"] == [entity["id"]]


# -- 绝对期限 --------------------------------------------------------------------


def test_a_child_deadline_is_absolute_and_inherited_from_the_parent(tmp_path):
    story, journal, session, turn, entity, context, parent_attempt, runner, child_run_id = _register(
        tmp_path,
        start_extra={"deadline_at": "2030-01-02T03:04:05+00:00"},
    )
    run = journal.get_child_run(child_run_id)
    assert run["deadline_at"] == "2030-01-02T03:04:05+00:00"

    # 新 attempt 不刷新期限：第二次领取之后期限一字不变。
    journal.claim_child_attempt(child_run_id, worker_id="worker-1", lease_seconds=0.001)
    later = _iso(datetime.now(timezone.utc) + timedelta(seconds=5))
    journal.claim_child_attempt(child_run_id, worker_id="worker-2", lease_seconds=60.0, now=later)
    assert journal.get_child_run(child_run_id)["deadline_at"] == "2030-01-02T03:04:05+00:00"


def test_a_child_past_its_absolute_deadline_fails_without_calling_the_model(tmp_path):
    story, journal, session, turn, entity, context, parent_attempt, runner, child_run_id = _register(
        tmp_path,
        start_extra={"deadline_at": "2020-01-02T03:04:05+00:00"},
    )
    calls: list[str] = []
    script = core_script(output_text="不该跑到这里")

    async def stream_fn(model, context, options):
        calls.append("called")
        async for event in script(model, context, options):
            yield event

    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path / "notes",
        stream_fn_factory=lambda **_kwargs: stream_fn,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    reports = _run(service.run_pending_child_runs("alpha"))
    assert reports and reports[0]["payload"]["status"] == "failed", reports
    assert reports[0]["payload"]["code"] == "child-deadline-exceeded"
    assert calls == [], "过了绝对期限还调用了模型"


def test_the_child_row_binds_the_server_policy_version_at_admission(tmp_path):
    """SA-AC17：策略是**版本化的服务端事实**，接纳时绑定到关系行；旧行不冒充当前策略。"""

    from backend.agent_child_policy import CHILD_POLICY_VERSION

    story, journal, session, turn, entity, context, parent_attempt, runner, child_run_id = _register(tmp_path)
    row = journal.get_child_run(child_run_id)
    assert row["policy_version"] == CHILD_POLICY_VERSION, row["policy_version"]
    # 对外投影看不到它（内部策略事实，不是作者要的）。
    from backend.agent_contracts import public_child_run

    assert "policy_version" not in public_child_run(row)
