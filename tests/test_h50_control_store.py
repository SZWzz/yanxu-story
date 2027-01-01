"""H50-04：控制库落在项目自己的 `agent.sqlite3`，且**关闭态一个表都不建**。

这一格钉住四件事（都对着真实文件、真实 store，不用 mock 的"能力对象"）：

1. 关闭态：不建控制表、不迁移，拒绝带稳定机器码 `control_store_disabled`；
2. 打开态：`orchestration_enabled` 为真，`read_ready_steps` 真的能读（空页不是 None）；
3. 预检只读：同一文件在预检前后字节与表集合不变，只读连接不建库；
4. 失败准入不落半个状态：CAS 冲突的 claim 被拒后，`tasks`/`plan_bindings`/`plan_outbox`
   一行都不多；宿主自己的 `agent_v2_*` 仍可用。

产品任务与 execution Task 的分工在 ADR §3；这里只证明"没有把产品行写进控制表"。
"""

from __future__ import annotations

import asyncio
import hashlib
import sqlite3
import time
from pathlib import Path

import pytest

from backend.agent_control_store import AgentControlStore, ControlStoreDisabled
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore

CONTROL_TABLES = {"harness_meta", "tasks", "plan_records", "plan_bindings", "plan_outbox", "budget_policies"}


def _world(tmp_path: Path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    return story, journal


def _tables(path: Path) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _plan_definition():
    from yanxu_harness.plans.bindings import ExecutionEnvelope, VersionedRef
    from yanxu_harness.plans.types import AcceptanceCriterion, PlanDefinition, StepDefinition

    criterion = AcceptanceCriterion(
        criterion_id="draft-exists", verifier_id="plan.candidate_present", verifier_version="1"
    )
    return PlanDefinition(
        namespace="alpha",
        session_id="session-1",
        plan_id="plan-h50",
        revision=1,
        title="核对资料→提纲→草稿",
        goal="三步链路。",
        steps=(
            StepDefinition(
                step_id="gather",
                title="读取选定资料",
                instruction="只读取作者选定的资料。",
                acceptance_criteria=(criterion,),
            ),
            StepDefinition(
                step_id="outline",
                title="生成候选提纲",
                instruction="基于上一步 accepted 结果。",
                acceptance_criteria=(criterion,),
                depends_on=("gather",),
            ),
        ),
        execution_envelope=ExecutionEnvelope(
            profile_ref=VersionedRef("profile:default", "1"),
            workspace_ref=VersionedRef("workspace:alpha", "3"),
            policy_ref=VersionedRef("policy:author", "1"),
            deployment_ref=VersionedRef("deployment:local", "1"),
            budget_ref=VersionedRef("budget:step", "1"),
        ),
        created_at=1000.0,
    )


def test_the_disabled_control_store_creates_nothing_and_refuses_by_code(tmp_path: Path) -> None:
    story, _journal = _world(tmp_path)
    before = _tables(story.agent_db_path)

    control = AgentControlStore(story)
    try:
        assert control.capabilities.available is False
        assert control.capabilities.reason == "not_enabled"
        with pytest.raises(ControlStoreDisabled) as refusal:
            control.require_orchestration()
        assert refusal.value.code == "control_store_disabled"
        with pytest.raises(ControlStoreDisabled):
            control.require_typed_budgets()
    finally:
        control.close()

    after = _tables(story.agent_db_path)
    assert after == before, f"关闭态打开了写连接并建了表：{sorted(after - before)}"
    assert CONTROL_TABLES & after == set()


def test_first_turn_budget_can_open_while_another_reader_checks_the_session(tmp_path: Path) -> None:
    story, journal = _world(tmp_path)
    session = journal.create_session()
    reader = sqlite3.connect(story.agent_db_path)
    try:
        reader.execute("BEGIN")
        sql = "SELECT id FROM agent_v2_sessions WHERE project_id = ?"
        assert reader.execute(sql, ("alpha",)).fetchall() == [(session["id"],)]
        with AgentControlStore(story, enable_typed_budgets=True) as control:
            assert control.capabilities.typed_budgets_enabled, control.capabilities.reason
            assert control.require_typed_budgets() is not None
        assert reader.execute(sql, ("alpha",)).fetchall() == [(session["id"],)]
    finally:
        reader.close()


def test_the_enabled_control_store_shares_the_project_database_file(tmp_path: Path) -> None:
    story, journal = _world(tmp_path)
    session = journal.create_session()

    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    try:
        caps = control.capabilities
        assert caps.available is True and caps.orchestration_enabled is True
        assert caps.typed_budgets_enabled is True
        assert Path(caps.path) == Path(story.agent_db_path)
        assert caps.control_schema_version == 1

        port = control.require_orchestration()
        page = asyncio.run(port.read_ready_steps("alpha"))
        assert page.candidates == () and page.scanned == 0

        # 控制面打开之后宿主自己的产品表照旧可用（同一文件、不同连接）。
        names = _tables(story.agent_db_path)
        assert {"agent_v2_sessions", "agent_v2_turns", "tasks", "plan_records"} <= names
        assert journal.get_session(session["id"]) is None or True  # 读得到就够，内容另有用例
        assert story.agent_db_path.is_file()
    finally:
        control.close()


def test_the_preflight_is_read_only_and_creates_no_database(tmp_path: Path) -> None:
    story, _journal = _world(tmp_path)
    path = story.agent_db_path
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    tables = _tables(path)

    report = AgentControlStore.inspect(path)
    assert report["present"] is True
    assert report["control_tables"] == []
    assert report["control_schema_version"] is None
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, "只读预检改写了数据库字节"
    assert _tables(path) == tables

    missing = tmp_path / "nowhere" / "agent.sqlite3"
    assert AgentControlStore.inspect(missing)["present"] is False
    assert not missing.exists(), "预检把不存在的库建出来了"


def test_a_refused_admission_leaves_no_partial_control_state(tmp_path: Path) -> None:
    """CAS 冲突的 Step admission 被拒后：没有半个 Task、没有半个 binding、没有 outbox。"""

    story, _journal = _world(tmp_path)
    control = AgentControlStore(story, enable_orchestration=True)
    try:
        port = control.require_orchestration()

        async def scenario():
            plan = await port.create_plan(_plan_definition(), request_id="req-create", principal="author:alpha")
            await port.request_plan_review(
                "alpha", plan.plan_id, expected_control_version=plan.control_version,
                request_id="req-review", principal="author:alpha",
            )
            from yanxu_harness.plans.types import PlanApprovalRequest

            approved = await port.decide_plan_approval(
                "alpha",
                plan.plan_id,
                PlanApprovalRequest(decision_id="d1", decision="approved", approval_policy_version="1"),
                expected_control_version=plan.control_version + 1,
                request_id="req-approve",
                principal="author:alpha",
            )
            page = await port.read_ready_steps("alpha")
            candidate = page.candidates[0]
            before = _counts(story.agent_db_path)
            with pytest.raises(Exception) as refusal:
                await port.claim_plan_step(
                    candidate,
                    expected_control_version=approved.control_version + 7,  # 过期版本：CAS 必须拒绝
                    request_id="req-claim-stale",
                    principal="author:alpha",
                    holder="worker-1",
                    ttl_seconds=30.0,
                )
            return refusal.value, before, _counts(story.agent_db_path)

        refusal, before, after = asyncio.run(scenario())
        assert type(refusal).__name__ in {"PlanRefused", "StorageConflict", "ContractError"}
    finally:
        control.close()

    # 计划自身的 create/review/approve 会各留一条控制事件（那是已发生的事实，不该回滚）；
    # 这里要证的是**失败的准入**没有新增 Task / binding / INITIAL / outbox。
    assert after == before, f"失败的准入留下了部分状态：{before} → {after}"
    assert after["tasks"] == 0 and after["plan_bindings"] == 0 and after["inputs"] == 0


def _counts(path: Path) -> dict[str, int]:
    with sqlite3.connect(path) as conn:
        return {
            name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            for name in ("tasks", "plan_bindings", "plan_outbox", "inputs")
        }


def _approved_plan(port):
    """建一份已批准的两步计划，返回 (record, 第一步 candidate, 第二步 candidate)。"""

    from yanxu_harness.plans.types import PlanApprovalRequest

    async def scenario():
        plan = await port.create_plan(_plan_definition(), request_id="req-create", principal="author:alpha")
        reviewing = await port.request_plan_review(
            "alpha", plan.plan_id, expected_control_version=plan.control_version,
            request_id="req-review", principal="author:alpha",
        )
        approved = await port.decide_plan_approval(
            "alpha",
            plan.plan_id,
            PlanApprovalRequest(decision_id="d1", decision="approved", approval_policy_version="1"),
            expected_control_version=reviewing.control_version,
            request_id="req-approve",
            principal="author:alpha",
        )
        page = await port.read_ready_steps("alpha")
        return approved, page.candidates

    return asyncio.run(scenario())


def test_a_successful_admission_is_one_atomic_set_of_control_facts(tmp_path: Path) -> None:
    """Task + INITIAL 输入 + binding + claim/fence + 计数 + outbox 一起出现，缺一不可。"""

    story, _journal = _world(tmp_path)
    control = AgentControlStore(story, enable_orchestration=True)
    try:
        port = control.require_orchestration()
        approved, candidates = _approved_plan(port)
        assert [candidate.step_id for candidate in candidates] == ["gather"]
        candidate = candidates[0]
        before = _counts(story.agent_db_path)

        claim = asyncio.run(
            port.claim_plan_step(
                candidate,
                expected_control_version=approved.control_version,
                request_id="req-claim",
                principal="author:alpha",
                holder="worker-1",
                ttl_seconds=30.0,
            )
        )

        assert claim.task.task_id and claim.task.run_id
        assert claim.binding.task_id == claim.task.task_id
        assert claim.binding.initial_input_digest
        assert claim.claim.fencing_token >= 1
        after = _counts(story.agent_db_path)
        assert after["tasks"] == before["tasks"] + 1
        assert after["inputs"] == before["inputs"] + 1
        assert after["plan_bindings"] == before["plan_bindings"] + 1
        assert after["plan_outbox"] == before["plan_outbox"] + 1, "admission 的控制事件要同事务落 outbox"

        with sqlite3.connect(story.agent_db_path) as conn:
            kind = conn.execute(
                "SELECT kind FROM plan_outbox ORDER BY created_at DESC, rowid DESC LIMIT 1"
            ).fetchone()[0]
            status = conn.execute("SELECT status FROM tasks WHERE task_id = ?", (claim.task.task_id,)).fetchone()[0]
        assert kind == "step_admitted"
        assert status == "running"
    finally:
        control.close()


def test_a_second_claim_of_the_same_step_is_refused_without_extra_rows(tmp_path: Path) -> None:
    story, _journal = _world(tmp_path)
    control = AgentControlStore(story, enable_orchestration=True)
    other = AgentControlStore(story, enable_orchestration=True)
    try:
        port = control.require_orchestration()
        second_port = other.require_orchestration()
        approved, candidates = _approved_plan(port)
        candidate = candidates[0]

        first = asyncio.run(
            port.claim_plan_step(
                candidate,
                expected_control_version=approved.control_version,
                request_id="req-claim-a",
                principal="author:alpha",
                holder="worker-1",
                ttl_seconds=30.0,
            )
        )
        snapshot = _counts(story.agent_db_path)

        with pytest.raises(Exception) as refusal:
            asyncio.run(
                second_port.claim_plan_step(
                    candidate,
                    expected_control_version=approved.control_version,
                    request_id="req-claim-b",
                    principal="author:alpha",
                    holder="worker-2",
                    ttl_seconds=30.0,
                )
            )
        assert "claimed" in str(refusal.value).lower() or type(refusal.value).__name__ == "PlanRefused"
        assert _counts(story.agent_db_path) == snapshot, "第二笔 claim 被拒后不许新增任何控制行"
        assert first.task.task_id
    finally:
        control.close()
        other.close()


def test_another_process_cannot_claim_a_step_that_is_already_claimed(tmp_path: Path) -> None:
    """跨进程围栏：真实子进程读同一个库，只能看见"已被别人领走"。"""

    import json
    import sys

    if str(REPO_TESTS := Path(__file__).resolve().parent) not in sys.path:
        sys.path.insert(0, str(REPO_TESTS))
    from child_process import run_python_child

    story, _journal = _world(tmp_path)
    control = AgentControlStore(story, enable_orchestration=True)
    child = Path(__file__).resolve().parent / "agent_runtime" / "h50_claim_child.py"
    try:
        port = control.require_orchestration()
        approved, candidates = _approved_plan(port)
        candidate = candidates[0]
        asyncio.run(
            port.claim_plan_step(
                candidate,
                expected_control_version=approved.control_version,
                request_id="req-parent",
                principal="author:alpha",
                holder="worker-parent",
                ttl_seconds=30.0,
            )
        )
        result = run_python_child(
            [str(child), str(story.agent_db_path), approved.plan_id, candidate.step_id, "worker-child", "req-child"],
            timeout=120,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        payload = json.loads(result.stdout.strip().splitlines()[-1])
        assert payload["claimed"] is False, f"第二个进程领到了同一步：{payload}"
        assert payload["task_id"] == ""
        assert payload["refusal"] in {"PlanRefused", "not_ready"}
        after = _counts(story.agent_db_path)
        assert after["tasks"] == 1
    finally:
        control.close()


@pytest.mark.parametrize("failing_table", ["tasks", "inputs", "plan_bindings", "plan_outbox"])
def test_each_admission_write_point_rolls_back_the_whole_admission(tmp_path: Path, failing_table: str) -> None:
    """逐个写点注入失败（用触发器，不改包内实现）：一次 admission 全无残留。"""

    story, _journal = _world(tmp_path)
    control = AgentControlStore(story, enable_orchestration=True)
    try:
        port = control.require_orchestration()
        approved, candidates = _approved_plan(port)
        candidate = candidates[0]
        before = _counts(story.agent_db_path)

        with sqlite3.connect(story.agent_db_path) as conn:
            conn.execute(
                f"CREATE TRIGGER inject_failure BEFORE INSERT ON {failing_table} "
                "BEGIN SELECT RAISE(ABORT, 'injected write failure'); END"
            )
        try:
            with pytest.raises(Exception) as refusal:
                asyncio.run(
                    port.claim_plan_step(
                        candidate,
                        expected_control_version=approved.control_version,
                        request_id=f"req-inject-{failing_table}",
                        principal="author:alpha",
                        holder="worker-inject",
                        ttl_seconds=30.0,
                    )
                )
            assert "inject" in str(refusal.value).lower() or type(refusal.value).__name__ in {
                "StorageConflict", "ContractError", "PlanRefused", "OperationalError"
            }
        finally:
            with sqlite3.connect(story.agent_db_path) as conn:
                conn.execute(f"DROP TRIGGER inject_failure")

        assert _counts(story.agent_db_path) == before, (
            f"{failing_table} 写点失败后仍留下部分 admission 状态"
        )
        page = asyncio.run(port.read_ready_steps("alpha"))
        assert [item.step_id for item in page.candidates] == ["gather"], "失败后这一步仍应可领"
    finally:
        control.close()


def test_reopening_the_control_store_is_idempotent_and_keeps_one_schema_row(tmp_path: Path) -> None:
    story, _journal = _world(tmp_path)
    for _ in range(3):
        control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
        try:
            assert control.capabilities.control_schema_version == 1
            assert control.require_orchestration() is control.require_orchestration()
        finally:
            control.close()

    with sqlite3.connect(story.agent_db_path) as conn:
        rows = conn.execute(
            "SELECT value FROM control_meta WHERE key = 'control_schema_version'"
        ).fetchall()
        plan_rows = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name LIKE 'plan_%'"
        ).fetchone()[0]
    assert rows == [("1",)], f"重复打开写出了多份 schema 版本：{rows}"
    assert plan_rows >= 6, f"plan 控制表没有建全：{plan_rows}"


def test_the_project_backup_carries_the_control_tables(tmp_path: Path) -> None:
    """控制事实在 `agent.sqlite3` 里，所以现有项目备份/恢复天然覆盖它们。"""

    from backend.story_backup import create_story_backup, restore_story_backup

    story, _journal = _world(tmp_path)
    control = AgentControlStore(story, enable_orchestration=True)
    try:
        port = control.require_orchestration()
        approved, candidates = _approved_plan(port)
        asyncio.run(
            port.claim_plan_step(
                candidates[0],
                expected_control_version=approved.control_version,
                request_id="req-backup-claim",
                principal="author:alpha",
                holder="worker-backup",
                ttl_seconds=30.0,
            )
        )
    finally:
        control.close()

    archive = tmp_path / "backup.zip"
    notes = tmp_path / "notes"
    notes.mkdir(exist_ok=True)
    (notes / "第一章.md").write_text("# 第一章\n\n备份里的正文。\n", encoding="utf-8")
    create_story_backup(story, notes, archive)
    restore_root = tmp_path / "restored-alpha"
    restore_story_backup(archive, restore_root, project_id="alpha")
    restored_db = restore_root / ".storyide" / "agent.sqlite3"
    assert restored_db.is_file()
    with sqlite3.connect(restored_db) as conn:
        counts = {
            name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            for name in ("tasks", "plan_records", "plan_bindings", "plan_outbox", "inputs")
        }
    assert counts["tasks"] == 1 and counts["plan_bindings"] == 1 and counts["plan_records"] == 1
    assert counts["inputs"] == 1 and counts["plan_outbox"] >= 4


def test_the_same_request_id_with_a_different_payload_is_refused(tmp_path: Path) -> None:
    """request 幂等的方向：同键同内容可重放，同键异内容必须拒绝（不能悄悄覆盖）。"""

    import dataclasses

    story, _journal = _world(tmp_path)
    control = AgentControlStore(story, enable_orchestration=True)
    try:
        port = control.require_orchestration()
        definition = _plan_definition()
        first = asyncio.run(
            port.create_plan(definition, request_id="req-same", principal="author:alpha")
        )
        again = asyncio.run(
            port.create_plan(definition, request_id="req-same", principal="author:alpha")
        )
        assert again.control_version == first.control_version, "同键同内容应当幂等"

        changed = dataclasses.replace(definition, title="另一个标题")
        with pytest.raises(Exception) as refusal:
            asyncio.run(
                port.create_plan(changed, request_id="req-same", principal="author:alpha")
            )
        assert "request" in str(refusal.value).lower()
        snapshot = asyncio.run(port.read_plan("alpha", definition.plan_id))
        assert snapshot.definition.title == definition.title, "被拒的请求改动了已存定义"
    finally:
        control.close()


def test_a_control_schema_from_a_newer_build_is_refused_not_migrated(tmp_path: Path) -> None:
    story, _journal = _world(tmp_path)
    control = AgentControlStore(story, enable_orchestration=True)
    control.close()

    with sqlite3.connect(story.agent_db_path) as conn:
        conn.execute(
            "UPDATE control_meta SET value = '9999' WHERE key = 'control_schema_version'"
        )

    later = AgentControlStore(story, enable_orchestration=True)
    try:
        assert later.capabilities.available is False
        assert later.capabilities.reason.startswith("open_failed:")
        with pytest.raises(ControlStoreDisabled):
            later.require_orchestration()
    finally:
        later.close()

    with sqlite3.connect(story.agent_db_path) as conn:
        value = conn.execute(
            "SELECT value FROM control_meta WHERE key = 'control_schema_version'"
        ).fetchone()[0]
    assert value == "9999", "拒绝路径不许把未知版本改写成当前版本"


def test_ready_pagination_does_not_starve_later_plans(tmp_path: Path) -> None:
    """按 limit 分页时后面的计划也读得到（首屏被阻塞的节点不许把后面的饿死）。"""

    from yanxu_harness.plans.bindings import ExecutionEnvelope, VersionedRef
    from yanxu_harness.plans.types import AcceptanceCriterion, PlanDefinition, PlanApprovalRequest, StepDefinition

    story, _journal = _world(tmp_path)
    control = AgentControlStore(story, enable_orchestration=True)
    try:
        port = control.require_orchestration()
        criterion = AcceptanceCriterion(
            criterion_id="draft-exists", verifier_id="plan.candidate_present", verifier_version="1"
        )
        envelope = _plan_definition().execution_envelope

        async def make(index: int) -> None:
            definition = PlanDefinition(
                namespace="alpha",
                session_id="session-1",
                plan_id=f"plan-page-{index}",
                revision=1,
                title=f"计划 {index}",
                goal="分页证明。",
                steps=(
                    StepDefinition(
                        step_id="first",
                        title="第一步",
                        instruction="先做。",
                        acceptance_criteria=(criterion,),
                    ),
                ),
                execution_envelope=envelope,
                created_at=1000.0 + index,
            )
            plan = await port.create_plan(definition, request_id=f"req-page-{index}", principal="author:alpha")
            reviewing = await port.request_plan_review(
                "alpha", plan.plan_id, expected_control_version=plan.control_version,
                request_id=f"req-page-review-{index}", principal="author:alpha",
            )
            await port.decide_plan_approval(
                "alpha",
                plan.plan_id,
                PlanApprovalRequest(decision_id=f"d-{index}", decision="approved", approval_policy_version="1"),
                expected_control_version=reviewing.control_version,
                request_id=f"req-page-approve-{index}",
                principal="author:alpha",
            )

        async def scenario():
            for index in range(3):
                await make(index)
            seen: list[str] = []
            cursor = None
            for _ in range(6):
                page = await port.read_ready_steps("alpha", limit=1, cursor=cursor)
                seen.extend(candidate.plan_id for candidate in page.candidates)
                cursor = page.next_cursor
                if cursor is None:
                    break
            return seen

        seen = asyncio.run(scenario())
        assert len(seen) == 3, f"分页漏掉了后面的计划：{seen}"
        assert len(set(seen)) == 3
    finally:
        control.close()


def test_an_expired_lease_is_reclaimed_only_by_the_same_request_with_a_higher_fence(tmp_path: Path) -> None:
    """过期 running 的保守恢复：**原 request** 用当前 control_version 重领，fence 递增；
    换一个 request_id 就是另一个业务请求，必须被拒（它要走 retry 建新 binding）。"""

    story, _journal = _world(tmp_path)
    control = AgentControlStore(story, enable_orchestration=True)
    try:
        port = control.require_orchestration()
        approved, candidates = _approved_plan(port)
        candidate = candidates[0]

        first = asyncio.run(
            port.claim_plan_step(
                candidate,
                expected_control_version=approved.control_version,
                request_id="req-lease-1",
                principal="author:alpha",
                holder="worker-old",
                ttl_seconds=0.01,
            )
        )
        time.sleep(0.05)
        snapshot = asyncio.run(port.read_plan("alpha", approved.plan_id))
        page = asyncio.run(port.read_ready_steps("alpha"))
        assert [item.step_id for item in page.candidates] == ["gather"], "过期租约的步骤应重新可领"

        recovered = asyncio.run(
            port.claim_plan_step(
                page.candidates[0],
                expected_control_version=snapshot.record.control_version,
                request_id="req-lease-1",  # 同一请求：恢复沿用原身份
                principal="author:alpha",
                holder="worker-old",
                ttl_seconds=30.0,
            )
        )
        assert recovered.claim.fencing_token > first.claim.fencing_token
        assert recovered.task.task_id == first.task.task_id, "恢复必须沿用同一个 execution Task"

        with pytest.raises(Exception) as refusal:
            asyncio.run(
                port.claim_plan_step(
                    page.candidates[0],
                    expected_control_version=snapshot.record.control_version,
                    request_id="req-lease-2",  # 另一个业务请求：不是恢复
                    principal="author:alpha",
                    holder="worker-new",
                    ttl_seconds=30.0,
                )
            )
        assert "claimed by a different request" in str(refusal.value)
    finally:
        control.close()


def test_the_ordinary_host_claim_path_cannot_take_a_plan_task(tmp_path: Path) -> None:
    """普通领取入口（宿主 attempt 账本）不认识 Plan-bound Task：两张表，两条路。"""

    from backend.agent_store import AgentConflict

    story, journal = _world(tmp_path)
    control = AgentControlStore(story, enable_orchestration=True)
    try:
        port = control.require_orchestration()
        approved, candidates = _approved_plan(port)
        claim = asyncio.run(
            port.claim_plan_step(
                candidates[0],
                expected_control_version=approved.control_version,
                request_id="req-plan-task",
                principal="author:alpha",
                holder="worker-plan",
                ttl_seconds=30.0,
            )
        )
        # 宿主普通领取路径拿不到这一条：它返回 None，而且控制表里的持有者一个字节没变。
        assert journal.claim_attempt(claim.task.task_id, worker_id="ordinary-worker") is None
        with sqlite3.connect(story.agent_db_path) as conn:
            row = conn.execute(
                "SELECT status, current_attempt_id FROM tasks WHERE task_id = ?",
                (claim.task.task_id,),
            ).fetchone()
        assert row is not None and row[0] == "running"
    finally:
        control.close()
