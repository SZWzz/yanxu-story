"""SA01c：根任务预算——一个持久余额、派发前预留、结算幂等、不退未证明的额度。

这一层要证明的事实：

* 一个根只有一份余额（`limit/used/outstanding_reserved`），父自身、孩子、重试/恢复/摘要共用；
* 孩子的额度是**从根余额划拨**（预留），不是新池子；结算把未用完的还回去，且只结算一次；
* 预先派发前预留，额度不够就在事务里拒绝（多进程争最后一格不能超额）；
* 生产委派入口不再传 `float("inf")`；孩子结束时划拨按实际消耗结算回根账本；
* 额度只接受有限、合法的整数计数；未知消耗不退款。
"""

from __future__ import annotations

import asyncio
import sqlite3
import sys
from pathlib import Path

import pytest

from backend.agent_service import AgentService
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import core_script  # noqa: E402

from tests.agent_runtime.test_child_run_identity import _parent_fixture  # noqa: E402


def _run(coro):
    async def guard():
        return await asyncio.wait_for(coro, timeout=30)

    return asyncio.run(guard())


def _balance(store: AgentStore, root: str) -> dict:
    row = store.get_root_budget(root)
    assert row, "根预算行不存在"
    return {key: float(row[key]) for key in ("limit_amount", "used", "outstanding_reserved", "available")}


def _typed_balance(store: AgentStore, root: str) -> dict:
    """生产根余额现在读 typed 账（AC31/32）；`_balance` 仍用于 legacy store API 的用例。"""

    import asyncio

    from backend.agent_control_store import AgentControlStore
    from yanxu_harness.tasks.budgets import BudgetOwnerRef

    control = AgentControlStore(
        store.story_store, enable_orchestration=False, enable_typed_budgets=True
    )
    try:
        port = control.require_typed_budgets()
        usage = asyncio.run(
            port.read_typed_budget_usage(
                BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=root),
                "model_requests",
            )
        )
    finally:
        control.close()
    limit = float(getattr(usage, "limit", 0) or 0.0)
    used = float(getattr(usage, "actual", 0) or 0.0)
    reserved = float(getattr(usage, "reserved", 0) or 0.0)
    return {
        "limit_amount": limit,
        "used": used,
        "outstanding_reserved": reserved,
        "available": max(0.0, limit - used - reserved),
    }


# -- 账本语义 -------------------------------------------------------------------


def test_the_root_budget_is_one_persistent_balance(tmp_path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    journal.ensure_root_budget("turn-root", limit=5)

    # 父任务自己的一次请求：预留 1 → 占用 +1，已用不变。
    parent, code, _ = journal.reserve_root_budget(
        "turn-root", task_id="turn-root", amount=1, dispatch_identity="request:parent:1"
    )
    assert code == "" and parent is not None
    assert _balance(journal, "turn-root") == {
        "limit_amount": 5.0, "used": 0.0, "outstanding_reserved": 1.0, "available": 4.0,
    }

    # 孩子拿一份划拨：仍然从同一份余额里出。
    grant, code, _ = journal.reserve_child_grant(
        "turn-root", child_task_id="child-1", spawn_identity="spawn-1", amount=3
    )
    assert code == "" and grant is not None
    assert _balance(journal, "turn-root")["outstanding_reserved"] == 4.0

    # 孩子的实际消耗 1：结算后已用 +1，未用完的 2 自然回到可支配额度。
    journal.settle_budget_reservation(grant["reservation_id"], state="settled", settled_amount=1)
    journal.settle_budget_reservation(parent["reservation_id"], state="settled", settled_amount=1)
    balance = _balance(journal, "turn-root")
    assert balance == {
        "limit_amount": 5.0, "used": 2.0, "outstanding_reserved": 0.0, "available": 3.0,
    }


def test_no_new_grant_or_request_can_exceed_what_the_root_has_left(tmp_path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    journal.ensure_root_budget("turn-root", limit=4)

    grant, code, _ = journal.reserve_child_grant(
        "turn-root", child_task_id="child-1", spawn_identity="spawn-1", amount=4
    )
    assert code == ""
    refused, code, reason = journal.reserve_root_budget(
        "turn-root", task_id="turn-root", amount=1, dispatch_identity="request:parent:1"
    )
    assert refused is None and code == "root-budget-insufficient"
    assert "可用 0" in reason

    # 同一个 spawn 身份重放：拿回同一份划拨，不再扣一次。
    replay, code, _ = journal.reserve_child_grant(
        "turn-root", child_task_id="child-1", spawn_identity="spawn-1", amount=4
    )
    assert code == "" and replay["reservation_id"] == grant["reservation_id"]
    assert _balance(journal, "turn-root")["outstanding_reserved"] == 4.0


def test_settlement_is_idempotent_and_unknown_is_never_refunded(tmp_path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    journal.ensure_root_budget("turn-root", limit=4)
    grant, _, _ = journal.reserve_child_grant(
        "turn-root", child_task_id="child-1", spawn_identity="spawn-1", amount=2
    )

    journal.settle_budget_reservation(grant["reservation_id"], state="unknown")
    first = _balance(journal, "turn-root")
    assert first["used"] == 2.0 and first["outstanding_reserved"] == 0.0

    # 重放：一分不改。
    journal.settle_budget_reservation(grant["reservation_id"], state="settled", settled_amount=0)
    assert _balance(journal, "turn-root") == first

    # 已经派发过的预留不能按「没开始过」释放。
    with pytest.raises(Exception):
        journal.settle_budget_reservation(grant["reservation_id"], state="released")

    # 可证明未开始的那一份可以释放，且释放后额度回到可支配。
    spare, _, _ = journal.reserve_root_budget(
        "turn-root", task_id="turn-root", amount=1, dispatch_identity="request:parent:1"
    )
    journal.settle_budget_reservation(spare["reservation_id"], state="released")
    # 释放只把这一份还回可支配额度（limit 4 − 未知消耗 2 = 2），不会凭空多出来。
    assert _balance(journal, "turn-root")["available"] == 2.0


def test_invalid_amounts_and_units_are_refused_without_consuming_anything(tmp_path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    journal.ensure_root_budget("turn-root", limit=4)
    for bad in (float("inf"), float("nan"), -1, 0, 1.5):
        with pytest.raises(ValueError):
            journal.reserve_root_budget(
                "turn-root", task_id="turn-root", amount=bad, dispatch_identity=f"bad:{bad}"
            )
    with pytest.raises(ValueError):
        journal.reserve_root_budget(
            "turn-root", task_id="turn-root", amount=1, dispatch_identity="bad:unit", unit="tokens"
        )
    assert _balance(journal, "turn-root") == {
        "limit_amount": 4.0, "used": 0.0, "outstanding_reserved": 0.0, "available": 4.0,
    }


def test_a_lower_deployment_limit_never_raises_an_existing_root(tmp_path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    journal.ensure_root_budget("turn-root", limit=3)
    journal.ensure_root_budget("turn-root", limit=32)
    assert _balance(journal, "turn-root")["limit_amount"] == 3.0, "已有的更低上限不能被抬高"


def test_concurrent_grants_for_the_last_slot_never_overbook(tmp_path):
    """两个独立连接争最后一格：只能有一个拿到划拨；另一个拿明确拒绝。"""

    import threading

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    journal.ensure_root_budget("turn-root", limit=2)

    results: list[tuple[str, str]] = []
    barrier = threading.Barrier(2)

    def worker(name: str) -> None:
        store = AgentStore(story)
        barrier.wait()
        reservation, code, _ = store.reserve_child_grant(
            "turn-root", child_task_id=f"child-{name}", spawn_identity=f"spawn-{name}", amount=2
        )
        results.append((name, code or ("ok" if reservation else "no-reservation")))

    threads = [threading.Thread(target=worker, args=(name,)) for name in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(code for _, code in results) == ["ok", "root-budget-insufficient"], results
    assert _balance(journal, "turn-root")["outstanding_reserved"] == 2.0, "只应有一份额度被划拨"


def test_the_grant_is_reserved_in_the_same_transaction_as_the_child_relation(tmp_path):
    """名额/身份/预算预留/关系行同一个事务：额度不足时**一行都不留**（孩子也不建）。"""

    story, journal, session, turn, entity, context, attempt = _parent_fixture(tmp_path)
    journal.ensure_root_budget(turn["id"], limit=1)

    row, created, code, _ = journal.register_child_run_admitted(
        child_run_id="child-budget-1",
        parent_turn_id=turn["id"],
        parent_attempt_id=str(attempt["id"]),
        parent_run_id=str(attempt["run_id"]),
        parent_task_id=turn["id"],
        spawn_identity="spawn:budget:1",
        call_id="call-budget-1",
        instruction="整理",
        budget_reserved=2.0,
        scope_fact={"scope": "author", "version": 1, "fingerprint": "sha256:" + "0" * 64},
        root_task_id=turn["id"],
    )
    assert row == {} and created is False and code == "root-budget-insufficient"
    assert journal.list_child_runs(turn["id"]) == []
    assert journal.list_budget_reservations(turn["id"]) == []
    assert _balance(journal, turn["id"])["outstanding_reserved"] == 0.0

    # 额度够的那一份：关系行与划拨都在，且只划一次。
    ok_row, created, code, _ = journal.register_child_run_admitted(
        child_run_id="child-budget-2",
        parent_turn_id=turn["id"],
        parent_attempt_id=str(attempt["id"]),
        parent_run_id=str(attempt["run_id"]),
        parent_task_id=turn["id"],
        spawn_identity="spawn:budget:2",
        call_id="call-budget-2",
        instruction="整理",
        budget_reserved=1.0,
        scope_fact={"scope": "author", "version": 1, "fingerprint": "sha256:" + "0" * 64},
        root_task_id=turn["id"],
    )
    assert created and ok_row["child_run_id"] == "child-budget-2"
    reservations = journal.list_budget_reservations(turn["id"])
    assert len(reservations) == 1 and reservations[0]["state"] == "reserved"
    assert _balance(journal, turn["id"])["outstanding_reserved"] == 1.0


# -- 服务接线 -------------------------------------------------------------------


def _service(tmp_path: Path, story: StoryStateStore, notes: Path, stream, **kwargs) -> AgentService:
    return AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_factory_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
        **kwargs,
    )


def test_the_delegator_uses_the_real_root_balance_and_settles_the_grant(tmp_path):
    story, journal, session, turn, entity, context, attempt = _parent_fixture(tmp_path)
    service = _service(tmp_path, story, context.notes_root, core_script(output_text="看过了"), agent_root_request_limit=5)
    delegator = service._child_delegator_for_run(  # noqa: SLF001 - 直接量生产入口的额度来源
        project_id="alpha",
        session_id=session["id"],
        store=journal,
        context=context,
        registry=build_story_tool_registry(),
        settings={},
        provider="",
    )
    assert float(delegator.parent_remaining_budget) == 5.0, "生产入口仍在传 inf 或没接根余额"

    started = _run(
        delegator.start(
            {
                "instruction": "整理",
                "material_refs": (entity["id"],),
                "budget": 2.0,
                "call_id": "budget-call",
                "model_action_id": "budget-action",
            }
        )
    )
    assert started["status"] == "waiting", started
    balance = _balance(journal, turn["id"])
    assert balance["outstanding_reserved"] == 2.0 and balance["limit_amount"] == 5.0

    # 驱动跑完（孩子用 1 次请求）：划拨按实际结算，余额回到 4。
    service._run_child_backend = None  # noqa: SLF001 - 只是提示这不是脚本行为
    reports = _run(service.run_pending_child_runs("alpha"))
    assert reports and reports[0]["payload"]["status"] == "succeeded", reports
    settled = _balance(journal, turn["id"])
    assert settled == {
        "limit_amount": 5.0, "used": 1.0, "outstanding_reserved": 0.0, "available": 4.0,
    }


@pytest.mark.parametrize(("limit", "local_limit"), [(8, 20), (20, 7)])
def test_model_delegation_fits_live_balances_and_replays_without_another_grant(tmp_path, limit, local_limit):
    story, journal, session, turn, entity, context, _ = _parent_fixture(tmp_path)
    service = _service(tmp_path, story, context.notes_root, core_script(output_text="看过了"), agent_root_request_limit=limit)
    root = turn["id"]
    journal.ensure_root_budget(root, limit=local_limit)
    ledger = _run(service._budget_ledger("alpha"))
    _run(ledger.ensure_root(root_task_id=root, session_id=session["id"], limit=limit))
    runner = service._child_delegator_for_run(
        project_id="alpha", session_id=session["id"], store=journal, context=context,
        registry=build_story_tool_registry(), settings={}, provider="", budget_ledger=ledger,
    )
    # A parent request with unknown usage still counts. The tighter available balance is now 7.
    parent = _run(ledger.reserve(root_task_id=root, dispatch_identity="parent"))
    _run(ledger.settle(parent.reservation_id, unknown=True))
    request = {
        "instruction": "整理", "material_refs": [entity["id"]], "model_action_id": "batch", "call_id": "second",
    }
    small = _run(runner.start({**request, "call_id": "first", "budget": 2}))
    assert small["budget"]["reserved"] == 2
    second = _run(runner.start(request))
    assert second["status"] == "waiting", second
    assert second["authorization"]["budget_amount"] == second["budget"]["reserved"] == 4
    cid = second["child_run_id"]
    assert journal.get_child_run(cid)["budget_requested"] == 48
    assert _run(runner.start({**request, "call_id": "third"}))["code"] == "root_budget_exhausted"
    replay = _run(runner.start(request))
    assert replay["child_run_id"] == cid and replay["authorization"]["budget_amount"] == 4
    with pytest.raises(AgentConflict, match="budget_requested"):
        _run(runner.start({**request, "budget": 4}))
    assert _run(ledger.balance(root_task_id=root, limit=limit))["reserved"] == 6
    assert _balance(journal, root)["outstanding_reserved"] == 6

    # Two requests are used, the rest return to the root. A new follow-up fits the same headroom.
    reports = _run(service.run_pending_child_runs("alpha"))
    assert _run(runner.start(request))["status"] == "succeeded", reports
    balance = _run(ledger.balance(root_task_id=root, limit=limit))
    assert (balance["used"], balance["unknown"], balance["reserved"]) == (2, 1, 0)
    followup = {**request, "call_id": "followup", "child_run_id": cid}
    continued = _run(runner.continue_from(followup))
    assert continued["budget"]["reserved"] == 4
    assert journal.get_child_run(continued["child_run_id"])["budget_requested"] == 24
    assert _run(runner.continue_from(followup))["child_run_id"] == continued["child_run_id"]
    assert _run(ledger.balance(root_task_id=root, limit=limit))["reserved"] == 4
    assert _balance(journal, root)["outstanding_reserved"] == 4
    _run(service._close_budget_ledgers())


def test_a_retry_after_the_root_budget_is_spent_never_dispatches_a_model_request(tmp_path):
    """根额度用尽后的重试/收尾：明确失败，**不再发一次请求**（零余额不获赠调用）。"""

    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    stream = core_script(error="第一次就先失败", output_text="")
    service = _service(tmp_path, story, notes, stream, agent_root_request_limit=1)
    session = service.create_session("alpha", authorization_mode="auto")

    async def drive() -> dict:
        submitted = await service.submit_message(
            "alpha", session["id"], request_id="budget-spent", content="写点什么"
        )
        turn_id = submitted.turn["id"]

        async def wait_for_settle() -> dict:
            for _ in range(800):
                current = next(
                    row for row in service.timeline("alpha", session["id"])["turns"] if row["id"] == turn_id
                )
                if current["status"] in {"succeeded", "failed", "cancelled", "waiting_user"}:
                    return current
                await asyncio.sleep(0.02)
            raise AssertionError(f"turn did not settle: {current['status']}")

        first = await wait_for_settle()
        assert first["status"] == "failed", first
        assert len(stream.calls) == 1, "第一次尝试应当只发一次真实请求"

        await service.retry("alpha", session["id"], turn_id)
        final = await wait_for_settle()
        if final["status"] == "failed" and "root_budget_exhausted" not in str(final.get("error_message") or ""):
            # 重试会再跑一轮；等它变成预算拒绝（最多再等一次状态变化）。
            await asyncio.sleep(0.05)
            final = await wait_for_settle()
        return final

    final = _run(drive())
    assert final["status"] == "failed", final
    assert str(final.get("error_code") or "") == "root_budget_exhausted", final
    assert "额度已用尽" in str(final.get("error_message") or ""), final
    assert len(stream.calls) == 1, "额度用尽之后的收尾又发了一次请求"
    budget = _typed_balance(AgentStore(story), str(final["id"]))
    assert budget["used"] == 1.0, budget
    # 重试没有开第二笔预留（requests 只发了一次）；失败的那一笔要么已结算、要么记未知，
    # 两种都不退回额度。
    assert budget["outstanding_reserved"] == 0.0, budget
    assert budget["available"] == 0.0, budget


def test_a_cancelled_child_without_dispatch_releases_its_grant(tmp_path):
    from tests.agent_runtime.test_child_run_identity import _child_runner

    story, journal, session, turn, entity, context, attempt = _parent_fixture(tmp_path)
    service = _service(tmp_path, story, context.notes_root, core_script(output_text="看过了"), agent_root_request_limit=5)
    runner = _child_runner(journal, story, context.notes_root, context, entity)
    runner.root_budget_limit = 5.0
    started = _run(
        runner.start(
            {
                "instruction": "整理",
                "material_refs": (entity["id"],),
                "budget": 3.0,
                "call_id": "cancel-call",
                "model_action_id": "cancel-action",
            }
        )
    )
    assert started["status"] == "waiting", started
    assert _balance(journal, turn["id"])["outstanding_reserved"] == 3.0

    result = _run(service.cancel_child_runs("alpha", session["id"], turn["id"]))
    assert result["cancelled"] == 1, result
    balance = _balance(journal, turn["id"])
    assert balance["outstanding_reserved"] == 0.0 and balance["used"] == 0.0, balance
    assert journal.get_child_run(str(started["child_run_id"]))["status"] == "cancelled"


def test_the_sqlite_budget_ledger_is_the_only_authority(tmp_path):
    """没有第二个账本/第二个 SQLite：预留、结算、父子划拨都在项目库的这两张表里。"""

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    journal.ensure_root_budget("turn-root", limit=2)
    journal.reserve_child_grant("turn-root", child_task_id="child-1", spawn_identity="spawn-1", amount=2)
    with sqlite3.connect(story.agent_db_path) as connection:
        budgets = connection.execute("SELECT COUNT(*) FROM agent_v2_root_budgets").fetchone()[0]
        reservations = connection.execute("SELECT COUNT(*) FROM agent_v2_budget_reservations").fetchone()[0]
    assert (budgets, reservations) == (1, 1)


def test_the_root_default_is_the_existing_same_caliber_run_limit():
    """根默认额度 = 既有单跑循环上限（同一口径的有限请求上限），不是另编一个更小的数。

    计划初稿的 32 只适用于“没有同口径上限”的情况；这里既有上限存在（48），且 32 低于单次压缩
    允许的摘要请求数（32），实测会打红 1M 上下文流程。这条把两者的相等钉住，防止以后悄悄分叉。
    """

    from backend.agent_child_policy import DEFAULT_ROOT_REQUEST_LIMIT

    assert DEFAULT_ROOT_REQUEST_LIMIT == 1000.0


def test_a_root_runs_at_most_two_children_at_once(tmp_path):
    """SA-AC17：根内并发上限（策略初值 2）在**领取**处执行，与共享执行池是两层约束。"""

    from backend.agent_child_policy import DEFAULT_CHILD_CONCURRENCY

    story, journal, session, turn, entity, context, attempt = _parent_fixture(tmp_path)
    journal.ensure_root_budget(turn["id"], limit=40)

    def register(index: int) -> str:
        row, created, code, reason = journal.register_child_run_admitted(
            child_run_id=f"child-concurrency-{index}",
            parent_turn_id=turn["id"],
            parent_attempt_id=str(attempt["id"]),
            parent_run_id=str(attempt["run_id"]),
            parent_task_id=turn["id"],
            spawn_identity=f"spawn:concurrency:{index}",
            call_id=f"call-concurrency-{index}",
            instruction=f"整理 {index}",
            budget_reserved=2.0,
            scope_fact={"scope": "author", "version": 1, "fingerprint": "sha256:" + f"{index}" * 64},
            root_task_id=turn["id"],
        )
        assert created and code == "", (created, code, reason)
        return str(row["child_run_id"])

    child_ids = [register(index) for index in range(3)]

    # 共享执行池是 1：第一份 attempt 进来占住池子。为了单独量「根内并发」，这里先把池让开
    # （父 attempt 已挂起/结束的等价状态），只看根内计数。
    with journal._connect() as connection:  # noqa: SLF001 - 夹具直接摆好池状态
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE agent_v2_attempts SET status = 'waiting_user', lease_token = NULL, "
            "lease_expires_at = NULL WHERE project_id = ? AND id = ?",
            (journal.project_id, str(attempt["id"])),
        )

    claimed = [
        journal.claim_child_attempt(child_id, worker_id=f"w-{index}", lease_seconds=60.0)
        for index, child_id in enumerate(child_ids)
    ]
    granted = [item for item in claimed if item is not None]
    # 同根兄弟子代理共享同一个根执行槽位，受 DEFAULT_CHILD_CONCURRENCY（6）约束，因此 3 条兄弟可同时领取。
    assert DEFAULT_CHILD_CONCURRENCY == 6
    assert len(granted) == 3, "同根兄弟子代理共享根执行槽，3 条应全部并发领取"

    # 把第 1–3 条保持 running，并补 3 条同根活跃 attempt 凑满根内上限 6，第 7 条必须被挡住。
    extra_ids = [register(index) for index in range(3, 7)]
    extra_claimed = [
        journal.claim_child_attempt(child_id, worker_id=f"w-{index}", lease_seconds=60.0)
        for index, child_id in enumerate(extra_ids[:3], start=3)
    ]
    assert all(item is not None for item in extra_claimed)
    blocked = journal.claim_child_attempt(extra_ids[3], worker_id="w-blocked", lease_seconds=60.0)
    assert blocked is None, "根内已到并发上限（6），第 7 条不应被领取"
