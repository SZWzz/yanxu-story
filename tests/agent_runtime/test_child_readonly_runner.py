"""只读子任务执行器（HA05 S3）：独立上下文、工具取交集、预算上限、来源与版本、取消传播。

这一层验的是执行面，不是界面：作者要求的能力（只读子任务首版）在这里以**真实** `CoreHarness`
+ 真实账本 + 脚本流跑通。模型侧工具与界面入口仍未接（S3b/S4）。
"""

from __future__ import annotations

import asyncio
import itertools
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from backend.agent_child_policy import READONLY_DELEGATION_TOOL
from backend.agent_child_runner import ReadonlyChildRunner
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import core_script  # noqa: E402
from tests.agent_runtime.test_child_run_identity import suspend_parent_attempt  # noqa: E402


_CHILD_IDS = itertools.count(1)


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=30))


def _setup(tmp_path: Path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="child-run", prompt="分析这两条资料")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    entity = story.create_entity(kind="character", name="林默", summary="守塔人，习惯夜里点灯")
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
        # HR01：只读子任务的登记要有一份可核验的**服务端范围事实**。这个夹具是作者直属入口
        # （不带 POV），所以显式声明作者档 —— 不能靠「快照为空」隐式落回作者档。
        context_snapshot={"scope": "author"},
    )
    return story, journal, turn, entity, context


def _runner(tmp_path, journal, context, *, answer="两条资料的冲突在时间线。", **overrides):
    stream = core_script(output_text=answer)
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
        "visible_tool_names": ("get_material_detail", "write_chapter", READONLY_DELEGATION_TOOL),
        # 每次委派都生成新的候选 id：真正的身份判定在 (parent_task_id, spawn_identity) 上。
        "child_run_id_factory": lambda: f"child-run-{next(_CHILD_IDS)}",
        "material_reader": lambda ref: None,
        "call_id": "call-delegate-1",
        "model_action_id": "action-1",
    }
    kwargs.update(overrides)
    return ReadonlyChildRunner(**kwargs), stream


def _request(**overrides):
    payload = {
        "instruction": "整理这两条资料的冲突点",
        "material_refs": (),
        "tools": ("get_material_detail", "write_chapter"),
        "budget": 2.0,
    }
    payload.update(overrides)
    return payload


def test_a_read_only_child_runs_with_its_own_context_and_returns_a_sourced_result(tmp_path):
    story, journal, turn, entity, context = _setup(tmp_path)
    runner, stream = _runner(
        tmp_path,
        journal,
        context,
        scope_refs=(entity["id"],),
        material_reader=lambda ref: story.get_entity(ref),
    )
    payload = _run(
        runner.delegate(_request(material_refs=(entity["id"],), budget=2.0))
    )

    assert payload["status"] == "succeeded", payload
    assert payload["findings"] == "两条资料的冲突在时间线。"
    assert payload["sources"] == [entity["id"]]
    assert payload["source"]["child_run_id"].startswith("child-run-")
    assert payload["source"]["parent_turn_id"] == turn["id"]
    assert payload["version"] == {entity["id"]: str(entity["revision_id"])}
    # RB02：闭包里多了服务端装配的读回依赖（同一份理由机器可读），业务集没有变。
    assert payload["authorization"]["tools"] == ["artifact.read", "get_material_detail"]
    assert payload["authorization"]["dependency_tools"] == {
        "artifact.read": "bounded-tool-result-readback"
    }
    assert payload["authorization"]["dropped_tools"] == ["write_chapter"]
    # RB03：额度是四个分开的事实（requested/granted/charged/remaining），不再是「预留/已用」两格。
    assert payload["budget"] == {
        "requested": 2.0,
        "granted": 2.0,
        "charged": 1.0,
        "remaining": 1.0,
        "unit": "model_requests",
        "limited_by_cap": False,
        "finalization_used": False,
    }, payload["budget"]

    # 独立上下文：子运行的请求里带着任务说明与资料正文，但不带父任务的 transcript。
    sent = stream.calls[0].messages
    text = "\n".join(str(getattr(item, "content", "")) for item in sent)
    assert "只读分析任务" in text and "整理这两条资料的冲突点" in text
    assert "守塔人" in text, "必要资料没有进子任务上下文"
    assert "分析这两条资料" not in text, "子任务继承了父任务的作者输入（上下文不独立）"

    # 账本：一条 succeeded，额度按实际用量记，预留已转成 used。
    rows = journal.list_child_runs(turn["id"])
    assert len(rows) == 1
    assert rows[0]["status"] == "succeeded"
    assert rows[0]["budget_used"] == 1.0
    # 不写死 `child-run-1`：id 由**模块级计数器**发（`_CHILD_IDS`），同一进程里先跑过别的用例
    # 就会是 `child-run-3`。要证的是"账本那一行记的就是这次跑的那条子任务"，所以与本次返回的
    # 来源逐字对上 —— 这比写死一个字面量更强（换了 id 来源也照样抓得住对不上的情况）。
    assert rows[0]["result_source"]["child_run_id"] == payload["source"]["child_run_id"]
    assert tuple(rows[0]["tools"]) == ("get_material_detail",)


def test_a_child_never_receives_write_tools_or_the_delegation_tool(tmp_path):
    _story, journal, _turn, entity, context = _setup(tmp_path)
    # RB03 之后：完整交付必须有**读到了什么**的结构证据，所以这一例把资料真的绑进去。
    runner, _stream = _runner(
        tmp_path,
        journal,
        context,
        scope_refs=(entity["id"],),
        material_reader=lambda ref: context.store.get_entity(ref),
    )
    payload = _run(
        runner.delegate(
            _request(
                material_refs=(entity["id"],),
                tools=("get_material_detail", "write_chapter", "run_command"),
            )
        )
    )
    assert payload["status"] == "succeeded", payload
    # RB02：闭包里多了服务端装配的读回依赖（同一份理由机器可读），业务集没有变。
    assert payload["authorization"]["tools"] == ["artifact.read", "get_material_detail"]
    assert payload["authorization"]["dependency_tools"] == {
        "artifact.read": "bounded-tool-result-readback"
    }
    # 委派工具根本不在父任务可见集里，因此也不在交集的可能性里。
    assert READONLY_DELEGATION_TOOL not in payload["authorization"]["tools"]
    assert set(payload["authorization"]["dropped_tools"]) == {"write_chapter", "run_command"}


def test_a_repeated_delegation_reuses_the_recorded_child(tmp_path):
    _story, journal, turn, _entity, context = _setup(tmp_path)
    runner, stream = _runner(tmp_path, journal, context)
    first = _run(runner.delegate(_request()))
    calls_after_first = len(stream.calls)

    second = _run(runner.delegate(_request()))
    assert second["duplicate"] is True
    assert second["findings"] == first["findings"]
    assert len(stream.calls) == calls_after_first, "重复委派又跑了一次子任务"
    assert len(journal.list_child_runs(turn["id"])) == 1


def test_the_reserved_budget_bounds_the_child_turns(tmp_path):
    _story, journal, _turn, entity, context = _setup(tmp_path)
    runner, stream = _runner(
        tmp_path,
        journal,
        context,
        # 额度只有一格时那一格就是收尾请求：答案要指名读到的资料才算完整交付（RB03）。
        answer=f"额度内收尾：{entity['id']} 已核。",
        scope_refs=(entity["id"],),
        material_reader=lambda ref: context.store.get_entity(ref),
    )
    payload = _run(runner.delegate(_request(material_refs=(entity["id"],), budget=1.0)))
    assert payload["status"] == "succeeded", payload
    assert payload["budget"]["granted"] == 1.0
    assert len(stream.calls) == 1, "轮数上限没有跟着预留额度收紧"


def test_an_insufficient_parent_budget_is_refused_without_creating_a_child(tmp_path):
    _story, journal, turn, _entity, context = _setup(tmp_path)
    runner, _stream = _runner(tmp_path, journal, context, parent_remaining_budget=1.0)
    payload = _run(runner.delegate(_request(budget=4.0)))
    assert payload["status"] == "refused" and payload["code"] == "parent-budget-insufficient"
    assert journal.list_child_runs(turn["id"]) == []
    assert journal.reserved_child_budget(turn["id"]) == 0.0


def test_a_delegation_without_a_call_identity_is_refused(tmp_path):
    _story, journal, turn, _entity, context = _setup(tmp_path)
    runner, stream = _runner(tmp_path, journal, context, call_id="", model_action_id="")
    payload = _run(runner.delegate(_request()))
    assert payload["status"] == "refused" and payload["code"] == "missing-call-identity"
    assert journal.list_child_runs(turn["id"]) == []
    assert stream.calls == []


def test_out_of_scope_material_is_refused(tmp_path):
    _story, journal, turn, entity, context = _setup(tmp_path)
    runner, _stream = _runner(tmp_path, journal, context, scope_refs=())
    payload = _run(runner.delegate(_request(material_refs=(entity["id"],))))
    assert payload["status"] == "refused" and payload["code"] == "material-out-of-scope"
    assert journal.list_child_runs(turn["id"]) == []


def test_a_cancelled_parent_stops_the_child_and_releases_the_reservation(tmp_path):
    _story, journal, turn, _entity, context = _setup(tmp_path)
    cancelled = replace(context, is_cancelled=lambda: True)
    runner, stream = _runner(tmp_path, journal, cancelled)
    payload = _run(runner.delegate(_request()))

    assert payload["status"] == "cancelled", payload
    assert stream.calls == [], "父任务已取消，子任务不该再发模型请求"
    rows = journal.list_child_runs(turn["id"])
    assert len(rows) == 1 and rows[0]["status"] == "cancelled"
    assert rows[0]["budget_reserved"] == 0.0
    assert journal.reserved_child_budget(turn["id"]) == 0.0


# --- 父任务挂起 / 孩子独立执行（HA05 第 3–4 层的前半） ------------------------


def test_start_registers_a_planned_child_and_runs_nothing(tmp_path):
    """父任务在委派那一刻只登记 + 挂起：孩子的执行留给它自己的执行槽。"""

    _story, journal, turn, _entity, context = _setup(tmp_path)
    runner, stream = _runner(tmp_path, journal, context)
    started = _run(runner.start(_request(budget=2.0)))

    assert started["status"] == "waiting", started
    assert started["child_run_id"]
    assert started["budget"] == {"reserved": 2.0, "unit": "model_requests"}
    assert stream.calls == [], "父任务挂起时不该已经跑过子任务"
    rows = journal.list_child_runs(turn["id"])
    assert len(rows) == 1 and rows[0]["status"] == "planned"
    assert journal.reserved_child_budget(turn["id"]) == 2.0


def test_execute_claims_the_child_then_settles_it_once(tmp_path):
    _story, journal, turn, entity, context = _setup(tmp_path)
    runner, stream = _runner(
        tmp_path, journal, context, scope_refs=(entity["id"],), material_reader=lambda ref: story_get(context, ref)
    )
    started = _run(runner.start(_request(material_refs=(entity["id"],), budget=2.0)))
    child_run_id = str(started["child_run_id"])

    payload = _run(runner.execute(child_run_id))
    assert payload["status"] == "succeeded", payload
    assert payload["findings"]
    assert payload["source"]["child_run_id"] == child_run_id
    assert payload["version"]
    assert len(stream.calls) == 1
    rows = journal.list_child_runs(turn["id"])
    assert rows[0]["status"] == "succeeded" and rows[0]["budget_used"] == 1.0

    # 再领一次：读回同一条结果，不重跑。
    again = _run(runner.execute(child_run_id))
    assert again["status"] == "succeeded" and again["duplicate"] is True
    assert len(stream.calls) == 1, "已经终态的孩子被重跑了一遍"


def test_a_child_already_claimed_by_another_worker_is_not_run_twice(tmp_path):
    _story, journal, turn, _entity, context = _setup(tmp_path)
    runner, stream = _runner(tmp_path, journal, context)
    started = _run(runner.start(_request()))
    child_run_id = str(started["child_run_id"])
    # 另一个 worker 已经领走了它（planned → running）。
    journal.update_child_run(child_run_id, status="running", expected_statuses=("planned",))

    payload = _run(runner.execute(child_run_id))
    assert payload["status"] == "claimed-elsewhere", payload
    assert payload["code"] == "child-run-already-claimed"
    assert stream.calls == [], "这条孩子不该被第二个 worker 再跑一遍"
    assert journal.list_child_runs(turn["id"])[0]["status"] == "running"


def test_a_second_start_with_the_same_identity_waits_for_the_same_child(tmp_path):
    _story, journal, turn, _entity, context = _setup(tmp_path)
    runner, _stream = _runner(tmp_path, journal, context)
    first = _run(runner.start(_request()))
    second = _run(runner.start(_request()))

    assert second["status"] == "waiting" and second["duplicate"] is True
    assert second["child_run_id"] == first["child_run_id"]
    # 只预留一次（这一例的请求额度是 2.0）：重复委派不许把父任务的额度占两遍。
    assert journal.reserved_child_budget(turn["id"]) == 2.0, "重复委派把预算预留算了两遍"


def story_get(context, ref):
    return context.store.get_entity(ref)
