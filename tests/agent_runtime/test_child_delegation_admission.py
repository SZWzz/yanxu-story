"""HR03（R3）：重复委派的幂等重读与**原子准入**。

作者 2026-10-17 定的合同是「同一个 spawn 身份 = 同一次委派」，所以：

* 名额用满、额度用满、以及孩子已经跑完（额度已消费/释放）之后，**同一次**委派仍然要被读回来；
* 只有**确实新增**的那一刻才检查名额/额度，而且这件事必须与插入在同一个事务里 ——
  进程内锁证明不了多 worker 正确；
* 同身份改行为参数（instruction/资料/工具/预算请求）是明确冲突，不能复用别次结果；
* 不能靠「把上限调成无限」让这些用例变绿。

全部用临时 vault 与脚本流；不调用真实 Provider，不触碰 `data/.storyide/`。
"""

from __future__ import annotations

import asyncio
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.agent_child_runner import ReadonlyChildRunner
from backend.agent_child_scope import build_scope_fact
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import core_script  # noqa: E402


def _run(coro):
    async def guard():
        return await asyncio.wait_for(coro, timeout=30)

    return asyncio.run(guard())


def _scene(tmp_path: Path, *, request_id="child-admission"):
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="守塔人")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id=request_id, prompt="整理资料")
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
        vault=tmp_path / "vault",
    )


def _runner(scene, *, parent_remaining_budget=float("inf"), answer="整理完成。"):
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
        parent_remaining_budget=parent_remaining_budget,
        visible_tool_names=("get_material_detail", "get_story_fact"),
        child_run_id_factory=(lambda counter=[0]: f"child-adm-{counter.__setitem__(0, counter[0] + 1) or counter[0]}"),
        material_reader=lambda ref: scene.story.get_entity(str(ref)),
    )
    return runner, stream


def _req(scene, *, call_id, model_action_id="batch-1", budget=2.0, instruction="整理资料的冲突点", tools=("get_material_detail",)):
    return {
        "instruction": instruction,
        "material_refs": (scene.entity["id"],),
        "tools": tuple(tools),
        "budget": budget,
        "call_id": call_id,
        "model_action_id": model_action_id,
    }


def _rows(scene):
    return scene.journal.list_child_runs(scene.turn["id"])


def test_a_replay_after_the_children_limit_is_reached_returns_the_same_child(tmp_path):
    from backend.agent_child_policy import DEFAULT_CHILD_POLICY

    cap = int(DEFAULT_CHILD_POLICY.max_children_per_parent)
    scene = _scene(tmp_path)
    runner, _stream = _runner(scene, parent_remaining_budget=float(cap * 2))
    requests = [_req(scene, call_id=f"call-{index}") for index in range(cap)]
    first = None
    for request in requests:
        started = _run(runner.start(request))
        assert started["status"] == "waiting", started
        first = first or started
    assert len(_rows(scene)) == cap

    replay = _run(runner.start(requests[0]))
    assert replay["status"] == "waiting", replay
    assert replay["child_run_id"] == first["child_run_id"]
    assert len(_rows(scene)) == cap, "重复启动不该新增孩子"

    # 超过上限的**新**委派仍然被拒（不能把上限调成无限来换绿灯）。
    extra = _run(runner.start(_req(scene, call_id=f"call-{cap + 1}")))
    assert extra["status"] == "refused", extra
    assert extra["code"] == "too-many-children-for-parent"
    assert len(_rows(scene)) == cap


def test_a_replay_after_the_budget_is_exactly_used_returns_the_same_child(tmp_path):
    scene = _scene(tmp_path)
    runner, _stream = _runner(scene, parent_remaining_budget=2.0)
    request = _req(scene, call_id="call-budget", budget=2.0)
    started = _run(runner.start(request))
    assert started["status"] == "waiting", started
    assert scene.journal.reserved_child_budget(scene.turn["id"]) == pytest.approx(2.0)

    replay = _run(runner.start(request))
    assert replay["status"] == "waiting", replay
    assert replay["child_run_id"] == started["child_run_id"]
    assert len(_rows(scene)) == 1

    # 额度耗尽的**新**委派仍被拒。
    fresh = _run(runner.start(_req(scene, call_id="call-other", budget=2.0)))
    assert fresh["status"] == "refused", fresh
    assert fresh["code"] == "parent-budget-insufficient"
    assert len(_rows(scene)) == 1


def test_a_finished_child_replays_its_terminal_result_after_the_budget_is_released(tmp_path):
    scene = _scene(tmp_path)
    runner, _stream = _runner(scene, parent_remaining_budget=2.0)
    request = _req(scene, call_id="call-done", budget=2.0)
    finished = _run(runner.delegate(request))
    assert finished["status"] == "succeeded", finished

    replay = _run(runner.start(request))
    assert replay["status"] == "succeeded", replay
    assert replay["findings"] == finished["findings"]
    assert len(_rows(scene)) == 1


def test_a_request_beyond_the_cap_replays_without_a_false_conflict(tmp_path):
    """预算请求 80、上限 64：批准 64。重放**同一个请求**不能被当成「参数变了」。"""

    scene = _scene(tmp_path)
    runner, _stream = _runner(scene, parent_remaining_budget=80.0)
    request = _req(scene, call_id="call-cap", budget=80.0)
    started = _run(runner.start(request))
    assert started["status"] == "waiting", started
    row = _rows(scene)[0]
    assert float(row["budget_reserved"]) == pytest.approx(64.0), row

    replay = _run(runner.start(request))
    assert replay["status"] == "waiting", replay
    assert replay["child_run_id"] == started["child_run_id"]


def test_the_same_identity_with_changed_behaviour_is_a_conflict(tmp_path):
    scene = _scene(tmp_path)
    runner, _stream = _runner(scene)
    request = _req(scene, call_id="call-conflict")
    assert _run(runner.start(request))["status"] == "waiting"
    for changed in (
        _req(scene, call_id="call-conflict", instruction="换一个任务说明"),
        _req(scene, call_id="call-conflict", tools=("get_story_fact",)),
        _req(scene, call_id="call-conflict", budget=1.0),
    ):
        with pytest.raises(AgentConflict):
            _run(runner.start(changed))
    assert len(_rows(scene)) == 1


def test_distinct_parent_tasks_do_not_share_a_child_identity(tmp_path):
    scene = _scene(tmp_path)
    runner, _stream = _runner(scene)
    first = _run(runner.start(_req(scene, call_id="call-shared")))
    assert first["status"] == "waiting"

    # 另一个父任务（不同回合、不同项目目录）：同样的 call id / 批次不得读成同一个孩子。
    other = _scene(tmp_path / "second", request_id="child-admission-2")
    other_runner, _ = _runner(other)
    second = _run(other_runner.start(_req(other, call_id="call-shared")))
    assert second["status"] == "waiting", second
    # 两边各自的库里都只有自己那一条，而且第二次不是「重放已有孩子」（没有 duplicate 标记）。
    assert "duplicate" not in second, second
    assert len(_rows(other)) == 1 and len(_rows(scene)) == 1
    assert _rows(other)[0]["parent_task_id"] == other.turn["id"]


def test_concurrent_admission_for_the_last_slot_never_overbooks(tmp_path):
    """跨连接争最后一个名额：只有一个能创建，另一个被拒 —— 不能靠进程内锁。"""

    scene = _scene(tmp_path)
    barrier = threading.Barrier(4)
    outcomes: list[tuple[str, str]] = []
    lock = threading.Lock()
    # 先把四个**独立连接**建好（建库/迁移不在并发窗口里），再让它们同时争最后一个名额：
    # 争的是「同一个事务里的数一数与插入」，不是建库。
    stores = [AgentStore(StoryStateStore(scene.vault, project_id="alpha")) for _ in range(4)]

    def worker(index: int, store: AgentStore) -> None:
        barrier.wait(timeout=10)
        try:
            _row, created, refused, _reason = store.register_child_run_admitted(
                child_run_id=f"child-race-{index}",
                parent_turn_id=scene.turn["id"],
                parent_attempt_id=str(scene.attempt["id"]),
                parent_run_id=str(scene.attempt["run_id"]),
                parent_task_id=scene.turn["id"],
                spawn_identity="spawn:sha256:" + f"{index:064d}",
                call_id=f"race-call-{index}",
                instruction="争最后一个名额",
                material_refs=(),
                tools=("get_material_detail",),
                budget_unit="model_requests",
                budget_reserved=1.0,
                budget_requested=1.0,
                scope_fact=build_scope_fact({"scope": "author"}),
                max_children=1,
                parent_budget=10.0,
            )
            result = ("created" if created else "reused", refused)
        except Exception as exc:  # noqa: BLE001
            result = ("error", type(exc).__name__)
        with lock:
            outcomes.append(result)

    threads = [
        threading.Thread(target=worker, args=(index, stores[index])) for index in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    created = [item for item in outcomes if item[0] == "created"]
    refused = [item for item in outcomes if item[1] == "too-many-children-for-parent"]
    assert len(created) == 1, outcomes
    assert len(refused) == 3, outcomes
    assert len(_rows(scene)) == 1
