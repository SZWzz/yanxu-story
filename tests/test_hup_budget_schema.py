"""AC31：typed 预算是宿主基础能力，与 Plan 产品开关独立（路线 A 收紧版）。

决定见 `docs/implementation/reviews/2026-11-01-hup-budget-lease-approval-decision.md`：
同一 `agent.sqlite3` 上可以只开 typed 预算（`enable_orchestration=False`），此时不建 `plan_*`、
不提供 Plan 控制；Plan 能力仍由项目 flag + orchestration 可用性判定。只读 inspect 不建表。
"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from backend.agent_control_store import AgentControlStore, ControlStoreDisabled
from backend.agent_plan_capability import describe_plan_capability
from backend.agent_store import AgentStore
from backend.agent_runtime.shared_budget import reserve_checked
from backend.story_state import StoryStateStore
from yanxu_harness.tasks.budgets import BudgetLimit, BudgetOwnerRef, BudgetPolicySnapshot
from yanxu_harness.tasks.typed_budget_store import TypedBudgetDispatch


def _story(tmp_path: Path) -> StoryStateStore:
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    AgentStore(story)  # 初始化 agent.sqlite3，与宿主启动顺序一致
    return story


def _tables(path: Path) -> list[str]:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return sorted(
            str(row[0])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        )
    finally:
        connection.close()


def test_typed_budgets_work_without_enabling_plan_control(tmp_path: Path) -> None:
    story = _story(tmp_path)
    with AgentControlStore(story, enable_orchestration=False, enable_typed_budgets=True) as control:
        assert control.capabilities.typed_budgets_enabled is True
        assert control.capabilities.orchestration_enabled is False
        with pytest.raises(ControlStoreDisabled):
            control.require_orchestration()
        port = control.require_typed_budgets()
        from yanxu_harness.tasks.types import TaskAdmission

        asyncio.run(
            port.admit_task(
                TaskAdmission(
                    namespace="alpha",
                    session_id="s1",
                    task_id="root-1",
                    run_id="root-1",
                    root_task_id="root-1",
                )
            )
        )
        owner = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id="root-1")
        asyncio.run(
            port.put_budget_policy(
                BudgetPolicySnapshot(
                    owner=owner,
                    session_id="s1",
                    policy_version="v1",
                    limits=(BudgetLimit(unit="model_requests", limit=2, mode="hard"),),
                )
            )
        )
        reservation = asyncio.run(
            reserve_checked(
                port,
                TypedBudgetDispatch(
                    task_id="root-1",
                    run_id="root-1",
                    dispatch_identity="d1",
                    request_instance="d1",
                    unit="model_requests",
                    amount=1,
                ),
            )
        )
        asyncio.run(port.settle_typed_budget_reservation(reservation.reservation_id, actual=1))
        usage = asyncio.run(port.read_typed_budget_usage(owner, "model_requests"))
        assert usage.actual == 1, usage

    tables = _tables(story.agent_db_path)
    assert "typed_budget_policies" in tables
    assert not [name for name in tables if name.startswith("plan_")], tables


def test_typed_only_schema_does_not_count_as_an_enabled_plan(tmp_path: Path) -> None:
    story = _story(tmp_path)
    AgentControlStore(story, enable_orchestration=False, enable_typed_budgets=True).close()
    capability = describe_plan_capability(
        {"agent_plans_enabled": True},
        project_id="alpha",
        agent_db_path=story.agent_db_path,
    )
    assert capability.available is False
    assert capability.reason == "project_not_enabled", capability


def test_the_read_only_preflight_creates_nothing(tmp_path: Path) -> None:
    story = StoryStateStore(tmp_path / "empty", project_id="alpha")
    database = story.agent_db_path
    assert not database.exists()
    report = AgentControlStore.inspect(database)
    assert report["present"] is False
    assert not database.exists()
