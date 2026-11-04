"""SA 首版复现的三个 P1：取消后仍在发请求、失联重跑的额度不守恒、POV 初始资料泄漏正典真相。

三条都是**先冻结一个可重复的失败**再改生产代码：这份文件在修好之前必须是红的。

* P1-a：单孩子取消成功之后，正在跑的 attempt 仍继续发模型请求（取消只改了账本，没有传到孩子
  自己的执行令牌上）。
* P1-b：根额度 1、孩子划拨 1，第一个 attempt 失联后重领再发一次请求，实际 2 次而账本只记 1 次
  （失联 attempt 的未知消耗既没被计价、也没能阻止第二次派发）。
* P1-c：POV 档的初始资料直接投影 `facts.object_value`（正典真相），没有走
  `scope_projection.belief_projection_text` 那条人物信念投影。
"""

from __future__ import annotations

import asyncio
import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from backend.agent_child_policy import READONLY_DELEGATION_TOOL
from backend.agent_child_runner import ReadonlyChildRunner, _plan_from_row, _request_from_row
from backend.agent_child_scope import ChildMaterialScope, build_scope_fact
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.story_state import StoryStateStore
from tests.core_script import CoreScript


_CHILD_IDS = itertools.count(1)


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=30))


class _CancelDuringFirstRequest(CoreScript):
    """第一次模型请求里就取消这条孩子，然后照脚本回一个工具调用。

    取消发生在「请求已经在飞」之后：孩子还要不要发**第二次**请求，就是这条 P1 的分界。
    """

    def __init__(self, journal: AgentStore, child_run_id: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self._journal = journal
        self._child_run_id = child_run_id
        self.cancelled_at_requests = 0

    async def __call__(self, model, context, options=None):
        if not self.calls:
            self.cancelled_at_requests = len(self.calls)
            self._journal.cancel_child_run(self._child_run_id)
        return await super().__call__(model, context, options)


def _latest_child_turn(journal: AgentStore) -> dict:
    """子进程留下的最新回合（子进程用自己的 session/turn 生成器）。"""

    with journal._connect() as connection:  # noqa: SLF001 - 测试夹具与 store 共用连接
        row = connection.execute(
            "SELECT * FROM agent_v2_turns WHERE project_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
            (journal.project_id,),
        ).fetchone()
    return dict(row) if row is not None else {}


def _setup(tmp_path, *, scope_snapshot=None):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="p1", prompt="核查资料")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    entity = story.create_entity(kind="character", name="林默", summary="守塔人")
    entity = story.get_entity(entity["id"])
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=tmp_path / "notes",
        workspace_root=tmp_path / "notes",
        operation_journal=journal,
        worker_id="worker",
        lease_token=attempt["lease_token"],
        authorization_mode="auto",
        context_snapshot=dict(scope_snapshot or {"scope": "author"}),
    )
    return story, journal, turn, entity, context


def _runner(tmp_path, journal, context, stream, *, child_run_id="child-p1-1", **overrides):
    kwargs = {
        "registry": build_story_tool_registry(),
        "journal": journal,
        "story_store": context.store,
        "notes_root": context.notes_root,
        "stream_fn": stream,
        "model": None,
        "parent_context": context,
        "scope_refs": (),
        "parent_remaining_budget": 8.0,
        "visible_tool_names": ("get_material_detail", READONLY_DELEGATION_TOOL),
        "child_run_id_factory": lambda: child_run_id,
        "material_reader": lambda ref: None,
        "call_id": "call-p1-1",
        "model_action_id": "action-p1-1",
    }
    kwargs.update(overrides)
    return ReadonlyChildRunner(**kwargs)


def _request(**overrides):
    payload = {
        "instruction": "整理这两条资料的冲突点",
        "material_refs": (),
        "tools": ("get_material_detail",),
        "budget": 3.0,
    }
    payload.update(overrides)
    return payload


# -- P1-a：取消之后不许再发模型请求 ------------------------------------------------


def test_a_cancelled_child_stops_issuing_model_requests(tmp_path):
    story, journal, turn, entity, context = _setup(tmp_path)
    stream = _CancelDuringFirstRequest(
        journal,
        "child-p1-cancel",
        call_tools=["get_material_detail"],
        args_for={"get_material_detail": {"entity_id": entity["id"]}},
        output_text="不该跑到这里。",
    )
    runner = _runner(
        tmp_path,
        journal,
        context,
        stream,
        child_run_id="child-p1-cancel",
        scope_refs=(entity["id"],),
        material_reader=lambda ref: story.get_entity(ref),
    )
    payload = _run(
        runner.delegate(
            _request(material_refs=(entity["id"],), budget=3.0, tools=("get_material_detail",))
        )
    )

    # 取消在第一次请求里就落了账：孩子不能再发第二次请求。
    assert len(stream.calls) == 1, f"取消之后仍发出了第 {len(stream.calls)} 次模型请求"
    assert payload["status"] == "cancelled", payload
    # 取消是账本上的终态：没有第二次请求，也没有「跑完的结论」。
    attempts = journal.list_child_attempts("child-p1-cancel")
    assert [item["status"] for item in attempts] == ["cancelled"], attempts
    assert "不该跑到这里" not in str(payload.get("findings") or "")


# -- P1-b：失联重跑的额度守恒 ------------------------------------------------------


def test_a_lost_attempts_unknown_consumption_is_charged_and_blocks_a_free_replay(tmp_path):
    story, journal, turn, entity, context = _setup(tmp_path)
    stream = CoreScript(output_text="结论。")
    runner = _runner(
        tmp_path,
        journal,
        context,
        stream,
        child_run_id="child-p1-budget",
        scope_refs=(entity["id"],),
        material_reader=lambda ref: story.get_entity(ref),
    )
    # 根额度**正好 1 次**，也就是这一个孩子的划拨：失联那次已经把它花掉了。
    journal.ensure_root_budget(turn["id"], limit=1.0)
    child = _run(runner.start(_request(material_refs=(entity["id"],), budget=1.0)))
    assert child["status"] == "waiting", child
    child_run_id = str(child["child_run_id"])
    grant = journal.list_budget_reservations(turn["id"])
    grants = [item for item in grant if str(item["dispatch_identity"]).startswith("grant:")]
    assert len(grants) == 1 and float(grants[0]["amount"]) == 1.0, grants

    # 第一个 attempt：真的领过租约、**真的派发过一次**（派发前持久占用），然后进程失联。
    first = journal.claim_child_attempt(child_run_id, worker_id="dead", lease_seconds=600.0)
    assert first is not None
    charge = journal.charge_child_request(child_run_id, attempt_id=str(first["attempt"]["attempt_id"]))
    assert charge["charged"] is True, charge
    with journal._connect() as connection:  # noqa: SLF001 - 测试夹具与 store 共用连接
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE agent_v2_child_attempts SET lease_expires_at = ? "
            "WHERE project_id = ? AND attempt_id = ?",
            ("2000-01-01T00:00:00.000000+00:00", journal.project_id, first["attempt"]["attempt_id"]),
        )

    # 恢复：额度已经花在孩子身上了，重领不得再派发第二次请求。
    payload = _run(runner.execute(child_run_id))
    assert len(stream.calls) == 0, "失联重跑在额度已经用尽时仍发出了模型请求"
    assert payload["status"] == "failed", payload
    assert payload["code"] == "child-budget-exhausted", payload

    lost = next(
        item for item in journal.list_child_attempts(child_run_id) if item["attempt_id"] == first["attempt"]["attempt_id"]
    )
    assert lost["status"] == "outcome_unknown", lost
    assert float(lost["usage"]["charged_requests"]) == 1.0, "失联 attempt 的派发占用必须留在行上"

    budget = journal.get_root_budget(turn["id"]) or {}
    settled = journal.read_budget_reservation(str(grants[0]["reservation_id"])) or {}
    assert float(budget["limit_amount"]) == 1.0, budget
    assert settled["state"] in {"settled", "unknown"}, settled
    recorded = float(settled["settled_amount"] or 0) if settled["state"] == "settled" else float(settled["amount"])
    assert recorded >= 1.0, settled
    # 守恒：额度 1、账本记 1（失联那次的最低可证明消费）、没有悬着的预留、也没有第 2 次派发。
    assert float(budget["used"]) == 1.0, budget
    assert float(budget["outstanding_reserved"]) == 0.0, budget
    assert float(budget["available"]) == 0.0, budget


# -- P1-c：POV 初始资料不许泄漏正典真相 ---------------------------------------------


def _pov_scene(tmp_path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    wen = story.create_entity(kind="character", name="示例人物")["id"]
    lu = story.create_entity(kind="character", name="陆大有")["id"]
    fact = story.create_fact(
        subject_entity_id=wen, predicate="灯标状态", object_value="灯标被人挪过", status="active"
    )["id"]
    position = story.create_position(label="第二章", ordinal=2)
    return story, wen, lu, fact, position


def test_pov_initial_material_carries_the_belief_not_the_canon(tmp_path):
    story, wen, lu, fact, position = _pov_scene(tmp_path)
    assert isinstance(position, dict), "夹具需要一个知识时点"
    story.record_cognition(
        wen,
        record_type="fact",
        record_id=fact,
        stance="misbelieves",
        content="灯标没人动，是我记错了",
        from_position_id=position["id"],
    )
    fact_scope = build_scope_fact(
        {
            "scope": "pov",
            "viewer_entity_id": wen,
            "viewer_entity_source": "turn",
            "story_position_id": position["id"],
            "reader_position_id": position["id"],
        }
    )
    material = ChildMaterialScope(story, fact_scope).material(fact)

    assert material is not None, "允许读的记录不该整条消失"
    body = str(material["summary"]) + str(material.get("name") or "")
    assert "灯标被人挪过" not in body, f"POV 资料把正典真相交给了孩子：{material}"
    assert "灯标没人动" in body, f"POV 资料没有带走人物信念投影：{material}"


def test_pov_initial_material_withholds_a_belief_it_cannot_project(tmp_path):
    """有认知行但没有可投影的信念正文时**失败关闭**：不给正典，也不给空壳。"""

    story, wen, lu, fact, position = _pov_scene(tmp_path)
    story.record_cognition(
        wen, record_type="fact", record_id=fact, stance="doubts", from_position_id=position["id"]
    )
    fact_scope = build_scope_fact(
        {
            "scope": "pov",
            "viewer_entity_id": wen,
            "viewer_entity_source": "turn",
            "story_position_id": position["id"],
            "reader_position_id": position["id"],
        }
    )
    material = ChildMaterialScope(story, fact_scope).material(fact)
    assert material is None, f"投影不出来的认知不许退回正典正文：{material}"


def test_a_lost_attempt_in_a_real_process_cannot_be_replayed_for_free(tmp_path):
    """真实进程版：失联前**真的派发过 1 次**（派发前逐次占用）就断电，恢复不许再发。

    这是 P1-b 的实况形状：额度只有 1 次，失联之后「实际请求 2 次、账本记 1 次」变成了守恒 ——
    恢复侧 0 次请求，账本记 1 次（那一次是派发前落下的持久账，不是事后估算）。
    """

    from backend.agent_service import AgentService
    from backend.agent_tools import build_story_tool_registry
    from child_process import run_python_child

    report_dir = tmp_path / "notes"
    report_dir.mkdir(parents=True, exist_ok=True)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity_id = story.create_entity(kind="character", name="林默", summary="守塔人")["id"]
    result = run_python_child(
        [
            "-m", "tests.agent_runtime.child_fault_script",
            "--mode", "claim_and_die_silent",
            "--vault", str(tmp_path / "vault"),
            "--notes", str(report_dir),
            "--entity", entity_id,
        ],
        cwd=Path(__file__).resolve().parents[2],
        timeout=120,
    )
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    turn = _latest_child_turn(journal)
    row = journal.list_child_runs(turn["id"])[0]
    child_run_id = str(row["child_run_id"])

    stream = CoreScript(output_text="恢复侧不该跑到这里。")
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: report_dir,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    reports = _run(service.run_pending_child_runs("alpha", orphan_grace_seconds=0.0))
    assert reports, reports
    payload = dict(reports[0]["payload"])
    assert len(stream.calls) == 0, "失联重跑发出了第二次模型请求"
    assert payload["status"] == "failed", payload
    assert payload["code"] == "child-budget-exhausted", payload

    lost = journal.list_child_attempts(child_run_id)[0]
    assert lost["status"] == "outcome_unknown", lost
    assert float(lost["usage"]["charged_requests"]) >= 1.0, lost["usage"]
    grant = [
        item for item in journal.list_budget_reservations(turn["id"])
        if str(item["dispatch_identity"]).startswith("grant:")
    ][0]
    assert grant["state"] in {"settled", "unknown"}, grant
    budget = journal.get_root_budget(turn["id"])
    assert float(budget["used"]) == 1.0, budget
    assert float(budget["outstanding_reserved"]) == 0.0, budget
    # 再来一趟不重复派发、不重复结算。
    assert _run(service.run_pending_child_runs("alpha", orphan_grace_seconds=0.0)) in ([], reports)


# -- 复验的 limit=2 反例（逐次占用，不接受「领租约＝一次」的估算） -----------------------


@pytest.mark.parametrize("first_requests", [1, 2])
def test_a_two_request_grant_is_not_reissued_after_a_lost_attempt(tmp_path, first_requests):
    """复验条件 1/4：额度 2、失联前真的发过 1 或 2 次，恢复只能用**真实剩余**额度。

    判据是「实际 Provider 派发次数 ≤ 持久占用 ≤ 额度」，不是只看 `used <= limit`。
    """

    story, journal, turn, entity, context = _setup(tmp_path)
    journal.ensure_root_budget(turn["id"], limit=2.0)
    first_stream = CoreScript(
        call_tools=["get_material_detail"] if first_requests == 2 else [],
        args_for={"get_material_detail": {"entity_id": entity["id"]}},
        output_text="第一次跑完了（终态没提交）。",
    )
    runner = _runner(
        tmp_path,
        journal,
        context,
        first_stream,
        child_run_id="child-p1-two",
        scope_refs=(entity["id"],),
        material_reader=lambda ref: story.get_entity(ref),
    )
    started = _run(
        runner.start(_request(material_refs=(entity["id"],), budget=2.0, tools=("get_material_detail",)))
    )
    child_run_id = str(started["child_run_id"])
    first = journal.claim_child_attempt(child_run_id, worker_id="lost", lease_seconds=600.0)
    # 真实派发：跑真的 `_run_child`（闸门逐次占用），但不提交终态 —— 等价于「Provider 完成之后断电」。
    status, used, _history, _facts = _run(
        runner._run_child(  # noqa: SLF001 - 复现探针走的就是这条执行路径
            _plan_from_row(first["run"]),
            _request_from_row(first["run"]),
            run_id=str(first["run"]["run_id"]),
            attempt_id=str(first["attempt"]["attempt_id"]),
        )
    )
    assert status == "completed" and int(used) == first_requests, (status, used)
    assert len(first_stream.calls) == first_requests, len(first_stream.calls)
    charged_after_loss = journal.child_charged_requests(child_run_id)
    assert charged_after_loss == float(first_requests), charged_after_loss

    with journal._connect() as connection:  # noqa: SLF001 - 测试夹具与 store 共用连接
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE agent_v2_child_attempts SET lease_expires_at = ? "
            "WHERE project_id = ? AND attempt_id = ?",
            ("2000-01-01T00:00:00.000000+00:00", journal.project_id, str(first["attempt"]["attempt_id"])),
        )

    recovery_stream = CoreScript(
        call_tools=["get_material_detail"],
        args_for={"get_material_detail": {"entity_id": entity["id"]}},
        output_text="恢复侧跑完了。",
    )
    recovery = _runner(
        tmp_path,
        journal,
        context,
        recovery_stream,
        child_run_id=child_run_id,
        scope_refs=(entity["id"],),
        material_reader=lambda ref: story.get_entity(ref),
    )
    _run(recovery.execute(child_run_id))

    actual = first_requests + len(recovery_stream.calls)
    charged = journal.child_charged_requests(child_run_id)
    budget = journal.get_root_budget(turn["id"]) or {}
    remaining_after_loss = float(budget["limit_amount"]) - charged_after_loss
    # ① 恢复只能用**真实剩余**额度；用尽就必须一次都不发。
    assert float(len(recovery_stream.calls)) <= remaining_after_loss, (
        len(recovery_stream.calls), remaining_after_loss, first_requests,
    )
    if remaining_after_loss <= 0:
        assert len(recovery_stream.calls) == 0, "额度已用尽仍发出了恢复请求"
    # ② 实际派发 == 持久占用（逐次派发前记账，不多记也不少记），且都不超过额度。
    assert float(actual) == charged, (actual, charged, first_requests)
    assert actual <= float(budget["limit_amount"]), (actual, budget, first_requests)
    # ③ 根账本与持久占用一致，没有悬着的预留。
    assert float(budget["used"]) == charged, (budget, charged)
    assert float(budget["outstanding_reserved"]) == 0.0, budget


@pytest.mark.parametrize(("child_budget", "charges"), [(2.0, 1), (2.0, 2)])
def test_a_two_request_grant_is_not_reissued_after_a_real_process_exit(tmp_path, child_budget, charges):
    """真实进程版的 limit=2 反例：断电前真的派发过 1 或 2 次，恢复只能用剩下的那一格。

    与作者复验探针同一个边界（Provider 调用发生过、终态与 usage 未提交），只是这里用真实
    子进程退出，并且逐次占用是在**派发前**落账的（所以「发过几次」是可核对的持久事实）。
    """

    from backend.agent_service import AgentService
    from backend.agent_tools import build_story_tool_registry
    from child_process import run_python_child

    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity_id = story.create_entity(kind="character", name="林默", summary="守塔人")["id"]
    result = run_python_child(
        [
            "-m", "tests.agent_runtime.child_fault_script",
            "--mode", "claim_and_die_silent",
            "--vault", str(tmp_path / "vault"),
            "--notes", str(notes),
            "--entity", entity_id,
            "--child-budget", str(child_budget),
            "--charges", str(charges),
        ],
        cwd=Path(__file__).resolve().parents[2],
        timeout=120,
    )
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)

    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    turn = _latest_child_turn(journal)
    child_run_id = str(journal.list_child_runs(turn["id"])[0]["child_run_id"])
    charged_before = journal.child_charged_requests(child_run_id)
    assert charged_before == float(charges), charged_before

    recovery_stream = CoreScript(
        call_tools=["get_material_detail"],
        args_for={"get_material_detail": {"entity_id": entity_id}},
        output_text="恢复侧跑完了。",
    )
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: recovery_stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    reports = _run(service.run_pending_child_runs("alpha", orphan_grace_seconds=0.0))
    assert reports, reports
    actual = float(charges) + float(len(recovery_stream.calls))
    charged = journal.child_charged_requests(child_run_id)
    budget = journal.get_root_budget(turn["id"]) or {}
    remaining = float(child_budget) - charged_before
    assert float(len(recovery_stream.calls)) <= remaining, (len(recovery_stream.calls), remaining)
    if remaining <= 0:
        assert len(recovery_stream.calls) == 0, "额度已用尽仍发出了恢复请求"
    assert actual == charged, (actual, charged)
    assert actual <= float(child_budget), (actual, child_budget)
    assert float(budget["outstanding_reserved"]) == 0.0, budget
