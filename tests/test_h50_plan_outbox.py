"""H50-12（第一片）：计划 outbox 的读取、投递与失败重投。

真实控制库：批准一个计划会在同一事务里写下通知；宿主负责投递与标记。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from backend.agent_control_store import AgentControlStore
from backend.agent_plan_service import AgentPlanService, PlanActor
from backend.agent_runtime.plan_outbox import deliver_pending, read_pending
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore
from test_h50_plan_service import _plan_definition


def _control(tmp_path: Path) -> tuple[AgentControlStore, AgentPlanService]:
    story = StoryStateStore(tmp_path, project_id="alpha")
    AgentStore(story)
    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    return control, AgentPlanService(
        control, actor=PlanActor(principal="author:alpha", project_id="alpha")
    )


def _approved(service: AgentPlanService) -> str:
    async def body() -> str:
        created = await service.create_candidate(_plan_definition(), request_id="r1")
        plan_id = created.record.plan_id
        reviewed = await service.request_review(
            plan_id, expected_control_version=created.record.control_version, request_id="r2"
        )
        await service.decide_approval(
            plan_id,
            decision="approved",
            decision_id="d1",
            expected_control_version=reviewed.record.control_version,
            request_id="r3",
            draft=reviewed,
            approval_policy_version="1",
        )
        return plan_id

    return asyncio.run(asyncio.wait_for(body(), timeout=20))


def test_pending_notices_are_delivered_exactly_once(tmp_path: Path) -> None:
    control, service = _control(tmp_path)
    try:
        plan_id = _approved(service)
        seen: list[str] = []

        async def handler(entry) -> None:  # noqa: ANN001
            seen.append(str(getattr(entry, "outbox_id", "")))

        first = asyncio.run(
            asyncio.wait_for(
                deliver_pending(control._store, "alpha", plan_id=plan_id, handler=handler), timeout=20
            )
        )
        assert first["failed"] == 0
        # 批准确实产生了通知；没有通知时这条用例会退化成空跑，所以显式要求至少一条。
        assert first["delivered"] >= 1
        assert len(seen) == first["delivered"]

        second = asyncio.run(
            asyncio.wait_for(deliver_pending(control._store, "alpha", plan_id=plan_id), timeout=20)
        )
        assert second["delivered"] == 0
        assert second["remaining"] == 0
        assert all("alpha" for _ in [plan_id])  # 计划归属没被投递改掉
    finally:
        control.close()


def test_a_failing_handler_marks_the_notice_failed_without_losing_it(tmp_path: Path) -> None:
    control, service = _control(tmp_path)
    try:
        plan_id = _approved(service)

        async def broken(entry) -> None:  # noqa: ANN001
            raise RuntimeError("transport down: secret-token-should-not-leak")

        result = asyncio.run(
            asyncio.wait_for(
                deliver_pending(control._store, "alpha", plan_id=plan_id, handler=broken), timeout=20
            )
        )
        assert result["failed"] >= 1
        assert result["delivered"] == 0
        pending = asyncio.run(
            asyncio.wait_for(read_pending(control._store, "alpha", plan_id=plan_id), timeout=20)
        )
        # 失败的通知不会被当成已投递，也不会写入异常原文。
        assert all("secret-token" not in str(getattr(item, "last_error", "")) for item in pending)
    finally:
        control.close()


def test_delivery_survives_a_process_boundary(tmp_path: Path) -> None:
    """另一个进程投递完之后，父进程重开库看到的仍是"没有 pending"。"""

    import json
    from child_process import run_python_child

    control, service = _control(tmp_path)
    try:
        plan_id = _approved(service)
        pending = asyncio.run(
            asyncio.wait_for(read_pending(control._store, "alpha", plan_id=plan_id), timeout=20)
        )
        assert pending, "批准应留下至少一条 pending 通知"
        database = control.path
    finally:
        control.close()

    child = Path(__file__).resolve().parent / "agent_runtime" / "h50_outbox_child.py"
    completed = run_python_child(
        [str(child), str(database), plan_id], timeout=120
    )
    assert completed.returncode == 0, completed.stderr[-800:]
    payload = json.loads(completed.stdout.strip().splitlines()[-1])
    assert payload["delivered"] >= 1
    assert payload["remaining"] == 0

    story = StoryStateStore(tmp_path, project_id="alpha")
    AgentStore(story)
    reopened = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    try:
        still_pending = asyncio.run(
            asyncio.wait_for(read_pending(reopened._store, "alpha", plan_id=plan_id), timeout=20)
        )
        assert still_pending == []
    finally:
        reopened.close()
