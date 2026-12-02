"""H50-14（AC52 删除半边）：项目删除必须连带清掉控制面事实。

实测缺口：`delete_agent_project_rows` 只删名字以 `agent_`/`agent_v2_` 开头、且带 `project_id` 列的表；
Harness 控制表（`plan_records`/`tasks`/`plan_bindings`/`step_context_manifests` …）用的是
`namespace`，于是删项目后计划/验收/manifest 都留在库里 —— 这既是残留，也是跨项目隔离问题。
"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

from backend.agent_control_store import AgentControlStore
from backend.agent_database import delete_agent_project_rows
from backend.agent_plan_service import AgentPlanService, PlanActor
from backend.agent_runtime.step_manifest_log import StepManifestLog
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore
from test_h50_plan_service import _plan_definition


def connection_execute_count(database: Path, table: str) -> int:
    connection = sqlite3.connect(database)
    try:
        return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    finally:
        connection.close()


def test_deleting_a_project_removes_control_facts_for_that_namespace(tmp_path: Path) -> None:
    story = StoryStateStore(tmp_path, project_id="alpha")
    AgentStore(story)
    control = AgentControlStore(story, enable_orchestration=True)
    service = AgentPlanService(control, actor=PlanActor(principal="author:alpha", project_id="alpha"))

    async def create() -> None:
        await service.create_candidate(_plan_definition(), request_id="r1")

    asyncio.run(asyncio.wait_for(create(), timeout=20))
    database = control.path
    control.close()

    class _Manifest:
        digest = "sha256:" + "c" * 64
        binding_id = "binding-1"
        plan_id = "plan-h50"
        step_id = "gather"
        namespace = "alpha"
        created_at = 1.0
        materials = ()

    StepManifestLog(database).publish(_Manifest())

    connection = sqlite3.connect(database)
    before = connection.execute(
        "SELECT COUNT(*) FROM plan_records WHERE namespace = 'alpha'"
    ).fetchone()[0]
    manifests_before = connection.execute("SELECT COUNT(*) FROM step_context_manifests").fetchone()[0]
    connection.close()
    assert before >= 1 and manifests_before == 1

    delete_agent_project_rows(database, "alpha")

    connection = sqlite3.connect(database)
    after = connection.execute(
        "SELECT COUNT(*) FROM plan_records WHERE namespace = 'alpha'"
    ).fetchone()[0]
    manifests_after = connection.execute("SELECT COUNT(*) FROM step_context_manifests").fetchone()[0]
    connection.close()
    assert after == 0, "项目删除后计划记录应清空"
    assert manifests_after == 0, "项目删除后 manifest 也应清空"

    leftovers = {}
    for table in ("runs", "events", "task_claims", "claim_counters"):
        try:
            leftovers[table] = connection_execute_count(database, table)
        except sqlite3.OperationalError:
            leftovers[table] = 0
    assert leftovers == {"runs": 0, "events": 0, "task_claims": 0, "claim_counters": 0}


def test_deleting_a_project_also_clears_runs_claims_and_counters(tmp_path: Path) -> None:
    """真实 claim 会产生 tasks/task_claims/claim_counters；删除后不能留孤儿行。"""

    from backend.agent_runtime.step_run import record_run
    from test_h50_step_run import _scene

    async def flow(control, service, claim, plan_id) -> None:  # noqa: ANN001
        store = control._store
        await record_run(
            store,
            run_id=claim.binding.run_id,
            state={
                "run_id": claim.binding.run_id,
                "namespace": "alpha",
                "session_id": claim.task.session_id,
                "status": "completed",
            },
        )
        database = control.path
        before = {
            table: connection_execute_count(database, table)
            for table in ("tasks", "runs", "task_claims", "claim_counters")
        }
        assert before["tasks"] >= 1 and before["runs"] >= 1
        assert before["task_claims"] >= 1 and before["claim_counters"] >= 1

        # 阶段事实表（dispatch_phase_facts）没有 namespace 列：靠"账上还有没有这笔预留"判孤儿。
        from backend.agent_runtime.dispatch_phases import DispatchPhaseLog

        DispatchPhaseLog(database).record("reservation-that-dies-with-the-project", "handler_entered")

        delete_agent_project_rows(database, "alpha")

        after = {
            table: connection_execute_count(database, table)
            for table in ("tasks", "runs", "task_claims", "claim_counters", "plan_records")
        }
        assert after == {
            "tasks": 0,
            "runs": 0,
            "task_claims": 0,
            "claim_counters": 0,
            "plan_records": 0,
        }

        # 没有 namespace 列、键为 task/资源字符串的几张表也要干净。
        connection = sqlite3.connect(database)
        try:
            assert connection.execute("SELECT COUNT(*) FROM inbox_counters").fetchone()[0] == 0
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM typed_budget_coverage WHERE owner_namespace = 'alpha'"
                ).fetchone()[0]
                == 0
            )
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM budgets WHERE task_id = ?", (claim.task.task_id,)
                ).fetchone()[0]
                == 0
            )
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM leases WHERE resource LIKE ?",
                    (f"%{claim.task.task_id}%",),
                ).fetchone()[0]
                == 0
            )
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM dispatch_phase_facts"
                ).fetchone()[0]
                == 0
            ), "阶段事实也要随项目清理"
        finally:
            connection.close()

    _scene(tmp_path, flow)
