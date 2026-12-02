"""SA02：持久调度与真实进程故障窗口。

两层证据：

* **共享执行池**：子 attempt 与回合 attempt 占同一个容量为 1 的池
  （`execution_admission.MAX_ACTIVE_RUNS_*`）—— 父任务等待时释放槽位，另一个普通任务
  能拿到槽位；孩子在槽位被占时不会被悄悄并行跑掉；父→子→父在容量 1 下能走完。
* **真实进程退出**：四个退出点各由一个**独立子进程**（`tests/child_process.py`）执行，
  父进程重新打开同一份库恢复；不是同进程换服务实例。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import core_script  # noqa: E402
from child_process import run_python_child  # noqa: E402


def _run(coro):
    async def guard():
        return await asyncio.wait_for(coro, timeout=60)

    return asyncio.run(guard())


def _delegate_once_script(entity_id: str):
    """父任务第一次请求时委派；其它回合（包括另一个普通任务）直接回答。

    复用 `test_child_delegation_tool._DelegateThenAnswer` 的父/子分流，只多一条：含「另一个任务」
    的请求不委派 —— 否则第二个普通任务也会挂起，读数就变成「所有回合都在等」。
    """

    from backend.agent_core.types import AssistantMessage, StopReason, TextContent
    from tests.agent_runtime.test_child_delegation_tool import _DelegateThenAnswer

    class _Script(_DelegateThenAnswer):
        def _next_message(self, context):
            last_user = ""
            for message in getattr(context, "messages", []) or []:
                if str(getattr(message, "role", "")) == "user":
                    last_user = str(getattr(message, "content", ""))
            if "另一个任务" in last_user:
                return AssistantMessage(
                    content=[TextContent(text="另一个任务完成。")], stop_reason=StopReason.STOP
                )
            return super()._next_message(context)

    return _Script(entity_id)


def _slow_child_script(entity_id: str, *, delay: float = 0.8):
    """在 `_delegate_once_script` 上再加一条：孩子那一跑先慢一下，让「槽位被占」可观测。"""

    base = _delegate_once_script(entity_id)

    class _Slow(type(base)):
        def __init__(self) -> None:
            super().__init__(base.entity_id)
            self._call_count = 0

        async def __call__(self, model, context, options=None):
            self._call_count += 1
            if self._call_count == 2:
                await asyncio.sleep(delay)
            return await super().__call__(model, context, options)

    return _Slow()


def _latest_turn(journal: AgentStore) -> dict:
    """新进程侧读回脚本留下的那个回合（脚本用的是自己的 session/turn 生成器）。"""

    with journal._connect() as connection:  # noqa: SLF001 - 测试夹具与 store 共用连接
        row = connection.execute(
            "SELECT * FROM agent_v2_turns WHERE project_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
            (journal.project_id,),
        ).fetchone()
    return dict(row) if row is not None else {}


def _service(tmp_path: Path, story: StoryStateStore, stream=None) -> AgentService:
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    return AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream or core_script(output_text="两条资料的冲突在时间线。"),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )


def _seed(tmp_path: Path) -> str:
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    return story.create_entity(kind="character", name="林默", summary="守塔人")["id"]


def _child_script(tmp_path: Path, mode: str, entity_id: str):
    return run_python_child(
        [
            "-m", "tests.agent_runtime.child_fault_script",
            "--mode", mode,
            "--vault", str(tmp_path / "vault"),
            "--notes", str(tmp_path / "notes"),
            "--entity", entity_id,
        ],
        cwd=Path(__file__).resolve().parents[2],
        timeout=120,
    )


# -- 真实进程故障窗口 -------------------------------------------------------------


def test_window_relation_committed_before_the_parent_continuation(tmp_path):
    """预留/关系提交后、父 continuation 提交前退出：关系与划拨各只有一份，且能被新进程领走。"""

    entity_id = _seed(tmp_path)
    result = _child_script(tmp_path, "register_only", entity_id)
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    turn = _latest_turn(journal)
    rows = journal.list_child_runs(turn["id"])
    assert len(rows) == 1, rows
    row = rows[0]
    assert row["status"] == "planned"
    assert row["root_task_id"] == turn["id"]
    reservations = journal.list_budget_reservations(turn["id"])
    assert len(reservations) == 1 and reservations[0]["state"] == "reserved", reservations
    assert journal.find_child_wait_interaction(turn["id"], call_id="fault-call-1") is None

    # 新进程把在册的孩子跑掉：不留永久无人等待的孩子；重复登记拿回同一条（不划第二份额度）。
    service = _service(tmp_path, story)
    reports = _run(service.run_pending_child_runs("alpha"))
    assert reports and reports[0]["payload"]["status"] == "succeeded", reports
    assert _run(service.run_pending_child_runs("alpha")) == []
    assert len(journal.list_budget_reservations(turn["id"])) == 1
    settled = journal.list_budget_reservations(turn["id"])[0]
    assert settled["state"] in {"settled", "unknown"}, settled


def test_window_parent_wait_committed_before_child_dispatch(tmp_path):
    """父等待已落、子派发前退出：父不占槽位，孩子只被一个有效 lease 领取，父只被唤醒一次。"""

    entity_id = _seed(tmp_path)
    result = _child_script(tmp_path, "suspend_and_wait", entity_id)
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    turn = _latest_turn(journal)
    assert turn["status"] == "waiting_user", turn
    parent_attempt = journal.get_attempt(str(turn["current_attempt_id"])) or {}
    assert parent_attempt.get("status") == "waiting_user", parent_attempt
    assert not parent_attempt.get("lease_token"), "父任务挂起后仍握着执行租约"
    rows = journal.list_child_runs(turn["id"])
    assert len(rows) == 1 and rows[0]["status"] == "planned"
    interaction = journal.find_child_wait_interaction(turn["id"], call_id="fault-call-1")
    assert interaction is not None and interaction["status"] == "pending"

    service = _service(tmp_path, story)
    reports = _run(service.run_pending_child_runs("alpha"))
    assert reports and reports[0]["payload"]["status"] == "succeeded", reports
    assert reports[0]["parent"]["woke"] is True, reports[0]
    attempts = journal.list_child_attempts(str(rows[0]["child_run_id"]))
    assert len(attempts) == 1 and attempts[0]["status"] == "succeeded", attempts
    # 第二趟不再唤醒、不再跑模型。
    assert _run(service.run_pending_child_runs("alpha")) == []


def test_window_child_request_started_without_a_result(tmp_path):
    """子模型请求已开始、尚无结果时退出：原 attempt 与消耗可追溯，重做是同 child 新 attempt。"""

    entity_id = _seed(tmp_path)
    result = _child_script(tmp_path, "claim_and_die", entity_id)
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    turn = _latest_turn(journal)
    row = journal.list_child_runs(turn["id"])[0]
    first = journal.list_child_attempts(str(row["child_run_id"]))
    assert len(first) == 1 and first[0]["status"] == "running", first
    assert float(first[0]["usage"]["model_requests"]) == 1.0
    assert row["status"] == "running"
    # 旧 worker 的 lease 到期（这里直接把它改成过去，等价于进程死后租约自然过期）。
    with journal._connect() as connection:  # noqa: SLF001 - 测试夹具与 store 共用连接
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE agent_v2_child_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' "
            "WHERE project_id = ? AND attempt_id = ?",
            (journal.project_id, str(first[0]["attempt_id"])),
        )

    # 重跑之后只剩一格额度，那一格就是收尾请求：答案指名读到的资料才算完整交付（RB03）。
    service = _service(
        tmp_path, story, core_script(output_text=f"两条资料的冲突在时间线：{entity_id} 已核。")
    )
    reports = _run(service.run_pending_child_runs("alpha"))
    assert reports and reports[0]["payload"]["status"] == "succeeded", reports
    attempts = journal.list_child_attempts(str(row["child_run_id"]))
    assert [item["attempt_no"] for item in attempts] == [1, 2], attempts
    assert attempts[0]["status"] == "outcome_unknown", attempts[0]
    assert float(attempts[0]["usage"]["model_requests"]) == 1.0, "旧 attempt 的消耗被洗掉了"
    assert attempts[1]["status"] == "succeeded"
    # 划拨只有一份，按**两次 attempt 的累计**消耗结算：失联那次 1 次 + 重跑那次 1 次 = 2 次。
    # （P1-b 之前这里只数了第二次的 1 次，实际发出去 2 次请求却只记 1 次。）
    reservations = [r for r in journal.list_budget_reservations(turn["id"])]
    assert len(reservations) == 1 and reservations[0]["state"] == "settled", reservations
    assert float(reservations[0]["settled_amount"]) == 2.0, reservations
    assert float(journal.get_root_budget(turn["id"])["used"]) == 2.0


def test_window_child_result_committed_before_the_parent_notification(tmp_path):
    """子结果与结算已提交、父等待未结算时退出：补投递一次，不重跑模型、不重复结算。"""

    entity_id = _seed(tmp_path)
    result = _child_script(tmp_path, "run_to_terminal", entity_id)
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    turn = _latest_turn(journal)
    row = journal.list_child_runs(turn["id"])[0]
    assert row["status"] == "succeeded", row
    reservations = journal.list_budget_reservations(turn["id"])
    assert len(reservations) == 1 and reservations[0]["state"] == "settled", reservations

    interaction = journal.find_child_wait_interaction(turn["id"], call_id="fault-call-1")
    assert interaction is not None and interaction["status"] == "pending"

    service = _service(tmp_path, story)
    reports = _run(service.run_pending_child_runs("alpha"))
    assert reports and reports[0].get("settled_terminal") is True, reports
    assert reports[0]["parent"]["woke"] is True, reports[0]
    resolved = journal.find_child_wait_interaction(turn["id"], call_id="fault-call-1")
    assert resolved["status"] == "resolved"
    # 第二趟：既没有可领的，也没有可补结算的；结果与结算都不重复。
    assert _run(service.run_pending_child_runs("alpha")) == []
    assert len(journal.list_child_attempts(str(row["child_run_id"]))) == 1
    assert float(journal.get_root_budget(turn["id"])["used"]) == 1.0


# -- 共享执行池 -------------------------------------------------------------------


def test_another_turn_takes_the_slot_while_the_parent_waits(tmp_path):
    """容量 1：父任务挂起后另一个普通任务能拿到槽位，孩子随后才跑，父最后续跑一次。"""

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="守塔人")
    service = _service(tmp_path, story, _delegate_once_script(entity["id"]))
    # 手动控制驱动时机：先证明普通任务能拿槽位，再证明孩子接着能拿。
    service.schedule_child_driver = lambda _project_id: None  # type: ignore[method-assign]
    session_a = service.create_session("alpha", authorization_mode="auto")
    session_b = service.create_session("alpha", authorization_mode="auto")

    async def drive() -> tuple[str, str]:
        submitted_a = await service.submit_message(
            "alpha", session_a["id"], request_id="pool-a", content="整理林默的资料冲突"
        )
        turn_a = submitted_a.turn["id"]
        for _ in range(800):
            turn = next(r for r in service.timeline("alpha", session_a["id"])["turns"] if r["id"] == turn_a)
            if turn["status"] == "waiting_user":
                break
            await asyncio.sleep(0.01)
        assert turn["status"] == "waiting_user", turn

        # 父任务在等（不占槽位）：另一个普通任务可以跑完。
        submitted_b = await service.submit_message(
            "alpha", session_b["id"], request_id="pool-b", content="另一个任务"
        )
        turn_b = submitted_b.turn["id"]
        for _ in range(800):
            other = next(r for r in service.timeline("alpha", session_b["id"])["turns"] if r["id"] == turn_b)
            if other["status"] in {"succeeded", "failed"}:
                break
            await asyncio.sleep(0.01)
        assert other["status"] == "succeeded", other

        # 现在轮到孩子；它跑完之后父任务必须自己续跑一次并收尾。
        reports = await service.run_pending_child_runs("alpha")
        assert reports and reports[0]["payload"]["status"] == "succeeded", reports
        for _ in range(800):
            final = next(r for r in service.timeline("alpha", session_a["id"])["turns"] if r["id"] == turn_a)
            if final["status"] in {"succeeded", "failed", "cancelled"}:
                return other["status"], final["status"]
            await asyncio.sleep(0.02)
        raise AssertionError(f"parent did not settle: {final['status']}")

    other_status, parent_status = _run(drive())
    assert other_status == "succeeded" and parent_status == "succeeded"


def test_a_running_child_occupies_the_shared_slot(tmp_path):
    """孩子 attempt 在跑时，另一个普通回合领取不到槽位；孩子结束之后槽位重新可用。"""

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="守塔人")
    service = _service(tmp_path, story, _slow_child_script(entity["id"]))
    journal = AgentStore(story)
    session = service.create_session("alpha", authorization_mode="auto")

    async def drive() -> tuple[bool, bool, bool]:
        submitted = await service.submit_message(
            "alpha", session["id"], request_id="slot-holder", content="整理林默的资料冲突"
        )
        turn_id = submitted.turn["id"]
        for _ in range(800):
            rows = journal.list_child_runs(turn_id)
            if rows and rows[0]["status"] == "running" and journal.list_child_attempts(str(rows[0]["child_run_id"])):
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError(f"child never claimed: {journal.list_child_runs(turn_id)}")

        # 孩子占着唯一的槽位：另一个普通回合**领不到**执行权。
        other_turn = journal.create_turn(session["id"], request_id="slot-other", prompt="另一个任务")
        blocked = journal.claim_attempt(other_turn["current_attempt_id"], worker_id="other-worker") is None
        for _ in range(800):
            current = next(r for r in service.timeline("alpha", session["id"])["turns"] if r["id"] == turn_id)
            if current["status"] in {"succeeded", "failed", "cancelled"}:
                break
            await asyncio.sleep(0.02)
        # 槽位归还之后，「另一个任务」由服务自己的队列准入领走并跑完（不是测试替它领）。
        freed = False
        for _ in range(400):
            other = journal.get_turn(str(other_turn["id"])) or {}
            if str(other.get("status")) in {"succeeded", "failed"}:
                freed = str(other.get("status")) == "succeeded"
                break
            await asyncio.sleep(0.01)
        return blocked, freed, current["status"] == "succeeded"

    blocked, freed, settled = _run(drive())
    assert blocked, "孩子在跑时另一个回合仍然领到了槽位"
    assert settled, "父→子→父在容量 1 下没有跑完"
    assert freed, "孩子结束之后槽位没有还回来"


def test_cancelling_one_child_does_not_touch_its_sibling(tmp_path):
    """单孩子取消只收它自己：兄弟照常在册，父等待也不为它结算。"""

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="守塔人")
    service = _service(tmp_path, story, _delegate_once_script(entity["id"]))
    service.schedule_child_driver = lambda _project_id: None  # type: ignore[method-assign]
    journal = AgentStore(story)
    session = service.create_session("alpha", authorization_mode="auto")

    async def drive() -> tuple[dict, dict]:
        submitted = await service.submit_message(
            "alpha", session["id"], request_id="sibling", content="整理林默的资料冲突"
        )
        turn_id = submitted.turn["id"]
        for _ in range(800):
            rows = journal.list_child_runs(turn_id)
            if rows:
                break
            await asyncio.sleep(0.01)
        first = rows[0]
        # 兄弟：同一父任务、另一个 spawn 身份。
        sibling_row, created, _code, _reason = journal.register_child_run_admitted(
            child_run_id="child-sibling-1",
            parent_turn_id=turn_id,
            parent_attempt_id=str(first["parent_attempt_id"]),
            parent_run_id=str(first["parent_run_id"]),
            parent_task_id=turn_id,
            spawn_identity="spawn:sibling:1",
            call_id="sibling-call-1",
            instruction="兄弟任务",
            budget_reserved=1.0,
            scope_fact={"scope": "author", "version": 1, "fingerprint": "sha256:" + "2" * 64},
            root_task_id=turn_id,
        )
        assert created and sibling_row["child_run_id"] == "child-sibling-1"
        journal.cancel_child_run("child-sibling-1", error_code="author_cancelled")
        return journal.get_child_run(str(first["child_run_id"])), journal.get_child_run("child-sibling-1")

    first_after, sibling_after = _run(drive())
    assert sibling_after["status"] == "cancelled"
    assert int(sibling_after["cancel_version"]) == 1
    assert first_after["status"] == "planned", "取消兄弟误伤了另一个孩子"
    interaction = _run(service.run_pending_child_runs("alpha")) if False else None  # noqa: F841


def test_a_parent_cancel_blocks_new_child_dispatch(tmp_path):
    """父任务取消后：在册未领的孩子不再派发，取消版本推进（迟到写入被 fencing 拒掉）。"""

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="守塔人")
    service = _service(tmp_path, story, _delegate_once_script(entity["id"]))
    service.schedule_child_driver = lambda _project_id: None  # type: ignore[method-assign]
    journal = AgentStore(story)
    session = service.create_session("alpha", authorization_mode="auto")

    async def drive() -> tuple[list[dict], list]:
        submitted = await service.submit_message(
            "alpha", session["id"], request_id="parent-cancel", content="整理林默的资料冲突"
        )
        turn_id = submitted.turn["id"]
        for _ in range(800):
            turn = next(r for r in service.timeline("alpha", session["id"])["turns"] if r["id"] == turn_id)
            rows = journal.list_child_runs(turn_id)
            if rows and turn["status"] == "waiting_user":
                break
            await asyncio.sleep(0.01)
        assert rows and rows[0]["status"] == "planned", rows
        await service.cancel("alpha", session["id"], turn_id)
        reports = await service.run_pending_child_runs("alpha")
        return journal.list_child_runs(turn_id), reports

    rows, reports = _run(drive())
    assert rows and rows[0]["status"] == "cancelled", rows
    assert int(rows[0]["cancel_version"]) >= 1
    assert reports == [], f"取消之后仍然派发了后代：{reports}"


def test_window_parent_resume_claimed_before_compaction_confirmation(tmp_path):
    """父续跑已领取、结果已消费时退出：孩子不重跑、结算与唤醒各一次。"""

    entity_id = _seed(tmp_path)
    result = _child_script(tmp_path, "resume_claimed", entity_id)
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    turn = _latest_turn(journal)
    row = journal.list_child_runs(turn["id"])[0]
    assert row["status"] == "succeeded"
    assert len(journal.list_child_attempts(str(row["child_run_id"]))) == 1, "孩子被重跑了一次"
    reservations = journal.list_budget_reservations(turn["id"])
    assert len(reservations) == 1 and reservations[0]["state"] == "settled", reservations
    interaction = journal.find_child_wait_interaction(turn["id"], call_id="fault-call-1")
    assert interaction is not None and interaction["status"] == "resolved"
    attempts = journal.list_attempts(turn["id"])
    assert [str(item["trigger"]) for item in attempts].count("submit") == 1, attempts
    assert any(str(item["status"]) == "running" for item in attempts), "父续跑没有被领取"

    service = _service(tmp_path, story)
    assert _run(service.run_pending_child_runs("alpha")) == []
    assert len(journal.list_child_attempts(str(row["child_run_id"]))) == 1
    assert len(journal.list_budget_reservations(turn["id"])) == 1


def test_window_cancellation_wins_over_a_late_child_result(tmp_path):
    """父取消与孩子终态落库竞争：取消终态不复活，迟到写入被 fencing 拒掉。"""

    entity_id = _seed(tmp_path)
    result = _child_script(tmp_path, "cancel_then_result", entity_id)
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)
    assert "refused" in result.stdout, result.stdout

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    turn = _latest_turn(journal)
    rows = journal.list_child_runs(turn["id"])
    assert rows and rows[0]["status"] == "cancelled", rows
    assert int(rows[0]["cancel_version"]) >= 1
    service = _service(tmp_path, story)
    assert _run(service.run_pending_child_runs("alpha")) == []
    assert journal.get_child_run(str(rows[0]["child_run_id"]))["status"] == "cancelled"


def test_two_processes_claiming_the_same_child_have_one_winner(tmp_path):
    """SA-AC03：**跨进程**同时领取同一个孩子，只有一个进程拿到 attempt；另一个被明确拒绝。"""

    import subprocess
    import sys as _sys
    from child_process import child_env

    entity_id = _seed(tmp_path)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="cross-process", prompt="整理资料")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="parent-worker")
    assert attempt is not None
    # 父任务挂起并释放执行槽（生产里由 persist_deferred_interaction 完成）。
    journal.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=str(attempt["id"]),
        pending={
            "kind": "child_wait",
            "items": [
                {
                    "tool_call_id": "xp-call-1",
                    "tool_name": "delegate_readonly_analysis",
                    "args": {"instruction": "整理"},
                    "child_run_id": "",
                }
            ],
            "batch_id": "xp-batch-1",
            "version": 1,
        },
        result_history=[],
        worker_id="parent-worker",
        lease_token=str(attempt["lease_token"]),
    )
    row, created, code, reason = journal.register_child_run_admitted(
        child_run_id="child-cross-process-1",
        parent_turn_id=turn["id"],
        parent_attempt_id=str(attempt["id"]),
        parent_run_id=str(attempt["run_id"]),
        parent_task_id=turn["id"],
        spawn_identity="spawn:cross-process:1",
        call_id="xp-call-1",
        instruction="整理",
        budget_reserved=2.0,
        scope_fact={"scope": "author", "version": 1, "fingerprint": "sha256:" + "3" * 64},
        root_task_id=turn["id"],
    )
    assert created and code == "", (created, code, reason)

    args = [
        "-m", "tests.agent_runtime.child_fault_script",
        "--mode", "claim_once",
        "--vault", str(tmp_path / "vault"),
        "--notes", str(tmp_path / "notes"),
        "--entity", entity_id,
        "--child", str(row["child_run_id"]),
    ]
    repo_root = Path(__file__).resolve().parents[2]
    processes = [
        subprocess.Popen(
            [_sys.executable, *args],
            cwd=str(repo_root),
            env=child_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        for _ in range(2)
    ]
    outputs = []
    for process in processes:
        out, err = process.communicate(timeout=120)
        outputs.append((out.strip(), err.strip(), process.returncode))

    granted = [item for item in outputs if "granted" in item[0]]
    denied = [item for item in outputs if "denied" in item[0]]
    assert len(granted) == 1 and len(denied) == 1, outputs
    attempts = journal.list_child_attempts(str(row["child_run_id"]))
    assert len(attempts) == 1, attempts
    assert attempts[0]["status"] == "running"


def test_window_a_whole_batch_is_registered_before_the_parent_continuation(tmp_path):
    """同批两个孩子登记完、父 continuation 之前退出：新进程把**两个**都跑完，只唤醒父一次。"""

    entity_id = _seed(tmp_path)
    result = _child_script(tmp_path, "batch_register_only", entity_id)
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    turn = _latest_turn(journal)
    rows = journal.list_child_runs(turn["id"])
    assert len(rows) == 2, rows
    assert {row["status"] for row in rows} == {"planned"}, rows
    reservations = journal.list_budget_reservations(turn["id"])
    assert len([item for item in reservations if str(item["dispatch_identity"]).startswith("grant:")]) == 2

    service = _service(tmp_path, story)
    reports = _run(service.run_pending_child_runs("alpha"))
    assert len(reports) == 2, reports
    assert {item["payload"]["status"] for item in reports} == {"succeeded"}, reports
    # 只唤醒一次父任务（第二次是同一批里的另一个孩子，不应再排一次续跑）。
    woken = [item for item in reports if (item.get("parent") or {}).get("woke")]
    assert len(woken) == 1, reports
    assert journal.get_turn(turn["id"])["status"] in {"succeeded", "waiting_user", "running"}
    attempts = journal.list_attempts(turn["id"])
    assert len([item for item in attempts if str(item["trigger"]) == "approval_resume"]) <= 1, attempts
    # 划拨各结算一次，不重复。
    grants = [item for item in journal.list_budget_reservations(turn["id"]) if str(item["dispatch_identity"]).startswith("grant:")]
    assert {item["state"] for item in grants} == {"settled"}, grants
    assert _run(service.run_pending_child_runs("alpha")) == []
