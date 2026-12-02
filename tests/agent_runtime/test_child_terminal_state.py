"""HR02（R2）：子任务终态以**持久事实**为准。

独立探针里的「失败子任务重读变成功」这一条在这里落成常规回归，并补上它没有覆盖的矩阵：
`succeeded / failed / cancelled / outcome_unknown` × 空/非空部分正文 × 首读/重读，
外加两个必须显式覆盖的窗口：

* **迟到 worker**：父取消/另一 worker 已把行推到终态之后，晚到的成功结果不能把它覆写；
* **孩子终态已落、父交互尚未结算**：新实例只消费既有结果把它结算掉，不重跑模型、不重复唤醒。

全部用临时 vault 与脚本流；不调用真实 Provider，不触碰 `data/.storyide/`。
"""

from __future__ import annotations

import asyncio
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.agent_child_runner import ReadonlyChildRunner, _payload_from_row
from backend.agent_child_scope import build_scope_fact
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.story_state import StoryStateStore
from yanxu_harness.tasks import derive_spawn_identity

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import core_script  # noqa: E402
from tests.agent_runtime.test_child_run_identity import suspend_parent_attempt  # noqa: E402

CALL_ID = "terminal-call-1"
ACTION_ID = "terminal-action-1"


def _run(coro):
    async def guard():
        return await asyncio.wait_for(coro, timeout=30)

    return asyncio.run(guard())


def _scene(tmp_path: Path):
    notes = tmp_path / "notes"
    notes.mkdir(exist_ok=True)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="守塔人")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="child-terminal", prompt="整理资料")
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
        context_snapshot={"scope": "author"},
    )
    return SimpleNamespace(
        story=story,
        journal=journal,
        session=session,
        turn=turn,
        attempt=attempt,
        context=context,
        notes=notes,
        entity=entity,
    )


def _runner(scene, *, answer="两条资料的冲突在时间线。"):
    stream = core_script(output_text=answer)
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=scene.journal,
        story_store=scene.story,
        notes_root=scene.notes,
        stream_fn=stream,
        model=None,
        parent_context=scene.context,
        scope_refs=(scene.entity["id"],),
        parent_remaining_budget=8.0,
        visible_tool_names=("get_material_detail",),
        child_run_id_factory=lambda: "child-term-single",
        material_reader=lambda ref: scene.story.get_entity(str(ref)),
        call_id=CALL_ID,
        model_action_id=ACTION_ID,
    )
    return runner, stream


def _delegate(scene, **overrides):
    payload = {
        "instruction": "整理资料的冲突点",
        "material_refs": (scene.entity["id"],),
        "tools": ("get_material_detail",),
        "budget": 2.0,
        "call_id": CALL_ID,
        "model_action_id": ACTION_ID,
    }
    payload.update(overrides)
    return payload


def _register_terminal(scene, *, status, findings, sources=()):
    """直接落一条终态孩子行：验的是「读回来的终态」，不是「怎么算出来这个终态」。"""

    row, created = scene.journal.register_child_run(
        child_run_id="child-terminal-1",
        parent_turn_id=scene.turn["id"],
        parent_attempt_id=str(scene.attempt["id"]),
        parent_run_id=str(scene.attempt["run_id"]),
        parent_task_id=scene.turn["id"],
        spawn_identity=derive_spawn_identity(scene.turn["id"], ACTION_ID, CALL_ID),
        call_id=CALL_ID,
        instruction="整理资料的冲突点",
        model_action_id=ACTION_ID,
        material_refs=(scene.entity["id"],),
        tools=("get_material_detail",),
        budget_reserved=2.0,
        # 与 runner 重放时现算的那一份一致（这个场景的父上下文是显式作者档）。
        scope_fact=build_scope_fact({"scope": "author"}),
    )
    assert created
    scene.journal.update_child_run(
        str(row["child_run_id"]),
        status=status,
        result={"findings": findings, "sources": list(sources)},
        result_source={"child_run_id": str(row["child_run_id"])},
        result_version={scene.entity["id"]: "rev-1"},
        error_code="" if status == "succeeded" else "child_run_failed",
    )
    return str(row["child_run_id"])


@pytest.mark.parametrize("status", ["failed", "cancelled", "outcome_unknown"])
@pytest.mark.parametrize("findings", ["", "部分正文：时间线对不上"])
def test_a_non_success_terminal_state_is_never_read_back_as_success(tmp_path, status, findings):
    scene = _scene(tmp_path)
    runner, _stream = _runner(scene)
    child_run_id = _register_terminal(
        scene, status=status, findings=findings, sources=(scene.entity["id"],)
    )

    replay = _run(runner.execute(child_run_id))
    assert replay["status"] == status, replay
    assert replay.get("findings", "") == findings, replay
    assert replay["source"]["child_run_id"] == child_run_id

    # 重复 start 也要拿回同一个终态（同一个 spawn 身份 = 同一件事）。
    again = _run(runner.start(_delegate(scene)))
    assert again["status"] == status, again
    assert scene.journal.get_child_run(child_run_id)["status"] == status


def test_a_succeeded_child_without_a_final_answer_stays_succeeded(tmp_path):
    scene = _scene(tmp_path)
    runner, _stream = _runner(scene)
    child_run_id = _register_terminal(scene, status="succeeded", findings="")

    replay = _run(runner.execute(child_run_id))
    assert replay["status"] == "succeeded", replay
    assert replay.get("findings", "") == ""
    assert not replay.get("code"), f"成功的孩子不该带错误码：{replay}"


def test_a_late_child_result_cannot_overwrite_a_cancelled_row(tmp_path, monkeypatch):
    scene = _scene(tmp_path)
    runner, _stream = _runner(scene)
    started = _run(runner.start(_delegate(scene)))
    child_run_id = str(started["child_run_id"])

    async def late_success(_plan, _request, *, run_id="", attempt_id="", **kwargs):
        # 跑的过程中，父任务取消（或另一个 worker）已经把这一行推到终态。
        scene.journal.cancel_child_run(child_run_id, error_code="parent_cancelled")
        return "completed", 1.0, [], {
            "completion": "complete",
            "stop_reason": "child_completed",
            "checked": [],
            "unverified": [],
        }

    monkeypatch.setattr(runner, "_run_child", late_success)
    payload = _run(runner.execute(child_run_id))

    assert scene.journal.get_child_run(child_run_id)["status"] == "cancelled"
    assert payload["status"] == "cancelled", payload


def test_the_payload_builder_never_defaults_a_corrupted_row_to_success():
    for row in (
        {"status": "", "result": {"findings": "看起来像结论"}},
        {"status": "garbage", "result": {"findings": "看起来像结论"}},
        {"status": "planned", "result": {"findings": "看起来像结论"}},
        {"status": "failed", "result": "not-a-mapping"},
    ):
        payload = _payload_from_row(row)
        assert payload.get("status") != "succeeded", (row, payload)
    assert _payload_from_row({"status": "failed", "result": "not-a-mapping"})["status"] == "failed"


def test_a_terminal_child_with_an_unsettled_parent_wait_is_settled_once(tmp_path):
    """孩子终态已落、父交互未结算：结算它，但**不重跑模型**、不重复唤醒、不新增行或额度。"""

    scene = _scene(tmp_path)
    runner, _stream = _runner(scene)
    started = _run(runner.start(_delegate(scene)))
    child_run_id = str(started["child_run_id"])
    scene.journal.update_child_run(
        child_run_id,
        status="failed",
        error_code="child_run_failed",
        result={"findings": "部分正文", "sources": [scene.entity["id"]]},
        result_source={"child_run_id": child_run_id},
    )
    scene.journal.persist_deferred_interaction(
        turn_id=scene.turn["id"],
        attempt_id=scene.attempt["id"],
        pending={
            "kind": "child_wait",
            "items": [
                {
                    "tool_call_id": CALL_ID,
                    "tool_name": "delegate_readonly_analysis",
                    "args": {"instruction": "整理资料的冲突点"},
                    "child_run_id": child_run_id,
                }
            ],
            "batch_id": "terminal-batch",
            "version": 1,
        },
        result_history=[],
    )

    stream = core_script(output_text="不该跑到这里")
    service = AgentService(
        lambda _project_id: scene.story,
        lambda _project_id: scene.notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )

    reports = _run(service.run_pending_child_runs("alpha"))
    assert reports, reports
    assert reports[0]["payload"]["status"] == "failed", reports[0]
    assert reports[0]["parent"]["woke"] is True, reports[0]
    assert not stream.entered, "结算既有结果不该跑模型"

    interaction = scene.journal.find_child_wait_interaction(
        scene.turn["id"], call_id=CALL_ID, child_run_id=child_run_id
    )
    assert interaction is not None and interaction["status"] == "resolved"
    assert interaction["decision"]["child_status"] == "failed"

    rows_before = len(scene.journal.list_child_runs(scene.turn["id"]))
    reserved_before = scene.journal.reserved_child_budget(scene.turn["id"])

    # 第二趟：同一件事不结算第二次（交互已 resolved），也不新增行/额度、不再跑模型。
    second = _run(service.run_pending_child_runs("alpha"))
    assert [item for item in second if item.get("parent", {}).get("woke")] == [], second
    assert len(scene.journal.list_child_runs(scene.turn["id"])) == rows_before
    assert scene.journal.reserved_child_budget(scene.turn["id"]) == reserved_before
    assert not stream.entered


def test_a_child_row_whose_terminal_status_was_written_by_another_worker_keeps_its_result(tmp_path):
    """CAS：孩子行上的终态只能由第一个走完 CAS 的人写；别人读到的就是账本那一行。"""

    scene = _scene(tmp_path)
    runner, _stream = _runner(scene)
    started = _run(runner.start(_delegate(scene)))
    child_run_id = str(started["child_run_id"])

    with sqlite3.connect(scene.story.agent_db_path) as connection:
        connection.execute(
            "UPDATE agent_v2_child_runs SET status = 'failed', error_code = 'worker_crashed' "
            "WHERE child_run_id = ?",
            (child_run_id,),
        )
        connection.execute(
            "UPDATE agent_v2_child_runs SET result_json = ? WHERE child_run_id = ?",
            ('{"findings": "另一个 worker 留下的部分正文", "sources": []}', child_run_id),
        )

    payload = _run(runner.execute(child_run_id))
    assert payload["status"] == "failed", payload
    assert payload["code"] == "worker_crashed"
    assert payload.get("findings") == "另一个 worker 留下的部分正文"
