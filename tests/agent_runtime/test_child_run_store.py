"""只读子任务的存储层：幂等委派、预算预留、CAS 迁移与父取消（HA05 首版）。

策略层（`backend/agent_child_policy.py`）决定「谁能委派什么」，这一层决定「这件事记在哪、重复启动
怎么办、预算怎么算」。作者 2026-10-17 的语义在这里落成三件可验证的事实：

* 同一个 (parent_task_id, spawn_identity) 只能有一条孩子 —— 重复启动拿回同一条，不重复预留预算；
* 预算从父任务额度里预留，终态失败/取消时释放；
* 父任务取消会把它名下还活着的孩子一起取消。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.agent_store import AgentConflict, AgentStore
from backend.story_state import StoryStateStore


def _store(tmp_path: Path) -> tuple[StoryStateStore, AgentStore, dict, dict, dict]:
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="ask")
    turn = journal.create_turn(session["id"], request_id="child-parent", prompt="分析这两条资料")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    return story, journal, session, turn, attempt


def _register(journal: AgentStore, turn: dict, attempt: dict, **overrides):
    kwargs = {
        "child_run_id": "child-1",
        "parent_turn_id": turn["id"],
        "parent_attempt_id": attempt["id"],
        "parent_run_id": attempt["run_id"],
        "parent_task_id": turn["id"],
        "spawn_identity": "spawn-1",
        "call_id": "call-1",
        "instruction": "整理冲突点",
        "material_refs": ["entity-1"],
        "tools": ["get_material_detail"],
        "dropped_tools": ["write_chapter"],
        "result_schema": {"type": "object", "required": ["findings"]},
        "budget_reserved": 4.0,
    }
    kwargs.update(overrides)
    return journal.register_child_run(**kwargs)


def test_a_repeated_delegation_returns_the_same_child_without_double_reserving(tmp_path):
    _story, journal, _session, turn, attempt = _store(tmp_path)
    first, created = _register(journal, turn, attempt)
    assert created is True and first["status"] == "planned"

    repeat, repeat_created = _register(journal, turn, attempt, child_run_id="child-1-copy")
    assert repeat_created is False, "同一个 spawn identity 的第二次委派必须复用已有孩子"
    assert repeat["child_run_id"] == first["child_run_id"]
    assert repeat["budget_reserved"] == 4.0
    assert journal.reserved_child_budget(turn["id"]) == 4.0, "重复委派把预算预留算了两遍"
    assert len(journal.list_child_runs(turn["id"])) == 1


def test_the_same_spawn_identity_bound_to_another_call_is_refused(tmp_path):
    _story, journal, _session, turn, attempt = _store(tmp_path)
    _register(journal, turn, attempt)
    with pytest.raises(AgentConflict, match="child delegation identity conflict"):
        _register(journal, turn, attempt, child_run_id="child-2", call_id="call-2")


def test_budget_reservations_accumulate_and_are_released_on_cancel(tmp_path):
    _story, journal, _session, turn, attempt = _store(tmp_path)
    _register(journal, turn, attempt, child_run_id="child-1", spawn_identity="spawn-1")
    _register(
        journal, turn, attempt, child_run_id="child-2", spawn_identity="spawn-2", budget_reserved=2.0
    )
    assert journal.reserved_child_budget(turn["id"]) == 6.0

    cancelled = journal.cancel_child_runs(turn["id"])
    assert cancelled == 2
    assert journal.reserved_child_budget(turn["id"]) == 0.0
    statuses = {row["child_run_id"]: row["status"] for row in journal.list_child_runs(turn["id"])}
    assert statuses == {"child-1": "cancelled", "child-2": "cancelled"}


def test_status_transitions_are_compare_and_set(tmp_path):
    _story, journal, _session, turn, attempt = _store(tmp_path)
    _register(journal, turn, attempt)
    running = journal.update_child_run("child-1", status="running", expected_statuses=("planned",))
    assert running["status"] == "running"

    with pytest.raises(AgentConflict):
        journal.update_child_run("child-1", status="succeeded", expected_statuses=("planned",))

    done = journal.update_child_run(
        "child-1",
        status="succeeded",
        budget_used=2.0,
        result={"findings": "两条资料的冲突在时间线", "sources": ["entity-1"]},
        result_source={"child_run_id": "child-1", "parent_turn_id": turn["id"]},
        result_version={"entity-1": "rev-3"},
        expected_statuses=("running",),
    )
    assert done["status"] == "succeeded"
    assert done["result"]["findings"].startswith("两条资料")
    assert done["result_source"]["child_run_id"] == "child-1"
    assert done["result_version"] == {"entity-1": "rev-3"}
    assert done["budget_used"] == 2.0


def test_a_failed_child_releases_its_reservation_but_keeps_what_it_spent(tmp_path):
    _story, journal, _session, turn, attempt = _store(tmp_path)
    _register(journal, turn, attempt)
    journal.update_child_run("child-1", status="running", expected_statuses=("planned",))
    failed = journal.update_child_run(
        "child-1",
        status="failed",
        budget_used=1.0,
        error_code="provider_failed",
        expected_statuses=("running",),
    )
    assert failed["status"] == "failed"
    assert failed["budget_reserved"] == 0.0, "失败的孩子不该继续占着父任务的额度"
    assert failed["budget_used"] == 1.0
    assert failed["error_code"] == "provider_failed"


def test_child_runs_are_project_scoped(tmp_path):
    _story, journal, _session, turn, attempt = _store(tmp_path)
    _register(journal, turn, attempt)

    beta = AgentStore(StoryStateStore(tmp_path / "beta", project_id="beta"))
    assert beta.get_child_run("child-1") is None
    assert beta.list_child_runs(turn["id"]) == []
    assert beta.reserved_child_budget(turn["id"]) == 0.0
