"""HUP-07 故障窗口子进程夹具：Run 已提交、Task 结算未写时真实退出。

两个模式都由**同一个生产入口**（`AgentService.run_plan`）执行：

* `run_commit_before_settle`：第一步的 run 快照已提交后，`complete_task` 处的替身直接
  `os._exit(9)` —— 不是抛异常、不是换一个服务实例，而是进程消失；
* `recover`：新进程重新打开同一个 vault，用生产恢复入口（`run_plan` → `recover`）收敛：
  原 Task/Run/binding 沿用，Provider 不再被调用，产物与验收补齐。

测试通过 `tests/child_process.py` 启动，编码约定与仓库其它子进程夹具一致。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for _entry in (str(REPO_ROOT / "tests"), str(REPO_ROOT)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from backend.agent_control_store import AgentControlStore  # noqa: E402
from backend.agent_plan_service import AgentPlanService, PlanActor  # noqa: E402
from backend.agent_runtime import plan_execution as plan_execution_module  # noqa: E402
from backend.agent_service import AgentService  # noqa: E402
from backend.agent_store import AgentStore  # noqa: E402
from backend.agent_tools import build_story_tool_registry  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from core_script import core_script  # noqa: E402
from yanxu_harness.plans.types import (  # noqa: E402
    AcceptanceCriterion,
    PlanDefinition,
    ResourceRef,
    StepDefinition,
)

PLAN_ID = "plan-hup07"
CHAPTER_TEXT = "雨落在旧站台，示例人物遥没有撑伞。"


def _plan3(
    envelope,
    *,
    namespace: str,
    session_id: str,
    chapter_id: str,
    chapter_version: str,
    plan_id: str = "plan-abc",
):
    """A/B/C 三窗口：A 读资料、B 提纲（在这里断电）、C 核对（永不开始）。"""

    base = _plan(
        envelope,
        namespace=namespace,
        session_id=session_id,
        chapter_id=chapter_id,
        chapter_version=chapter_version,
    )
    return base.__class__(
        **{
            **base.__dict__,
            "plan_id": plan_id,
            "title": "A/B/C 窗口",
            "steps": (
                *base.steps,
                StepDefinition(
                    step_id="outline",
                    title="生成待审提纲",
                    instruction="基于已接受的上一步给三行提纲。",
                    acceptance_criteria=(
                        AcceptanceCriterion("candidate", "plan.candidate_present", "1"),
                    ),
                    depends_on=("gather",),
                ),
                StepDefinition(
                    step_id="verify",
                    title="核对来源与结构",
                    instruction="核对来源与提纲。",
                    acceptance_criteria=(
                        AcceptanceCriterion("candidate", "plan.candidate_present", "1"),
                    ),
                    depends_on=("outline",),
                ),
            ),
        }
    )


def _plan(
    envelope,
    *,
    namespace: str,
    session_id: str,
    chapter_id: str,
    chapter_version: str,
    plan_id: str = PLAN_ID,
):
    return PlanDefinition(
        namespace=namespace,
        session_id=session_id,
        plan_id=plan_id,
        revision=1,
        title="读资料 → 提纲",
        goal="读选定资料，给待审提纲。",
        execution_envelope=envelope,
        steps=(
            StepDefinition(
                step_id="gather",
                title="读取选定资料",
                instruction="只读下面的章节资料，用一句话复述关键事实。",
                acceptance_criteria=(
                    AcceptanceCriterion("candidate", "plan.candidate_present", "1"),
                ),
                input_refs=(
                    ResourceRef(
                        namespace=namespace,
                        owner_kind="chapter",
                        owner_id=chapter_id,
                        version=chapter_version,
                        kind="chapter",
                        digest="sha256:" + "0" * 64,
                    ),
                ),
            ),
        ),
    )


async def _prepare(vault: Path, calls: Path, *, plan_id: str = PLAN_ID):
    story = StoryStateStore(vault, project_id="alpha")
    chapter = story.find_chapter_by_note_path("chapters/ch-1.md")
    if chapter is None:
        chapter = story.create_chapter(
            note_path="chapters/ch-1.md", title="第一章 雨夜来客"
        )
    note = vault / "chapters" / "ch-1.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(CHAPTER_TEXT, encoding="utf-8")

    def factory(**_kwargs):
        async def count_call(*_args, **_kwargs):
            with calls.open("a", encoding="utf-8") as handle:
                handle.write("call\n")
            return await core_script(output_text="资料要点：雨夜，旧站台，未撑伞。")(*_args, **_kwargs)

        class _Stream:
            async def __call__(self, *args, **kwargs):
                return await count_call(*args, **kwargs)

        return _Stream()

    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: vault,
        stream_fn_factory=factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    envelope = await service.build_plan_execution_envelope("alpha")
    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    port = control.require_orchestration()
    snapshot = await port.read_plan("alpha", plan_id)
    if snapshot is not None:
        return story, service, control, snapshot.definition.session_id, chapter["id"]

    planner = AgentPlanService(
        control, actor=PlanActor(principal="author:alpha", project_id="alpha")
    )
    session = AgentStore(story).create_session(authorization_mode="ask")
    builder = _plan3 if plan_id != PLAN_ID else _plan
    created = await planner.create_candidate(
        builder(
            envelope,
            namespace="alpha",
            session_id=session["id"],
            chapter_id=chapter["id"],
            chapter_version=chapter["updated_at"],
            plan_id=plan_id,
        ),
        request_id=f"create-{plan_id}",
    )
    reviewed = await planner.request_review(
        created.record.plan_id,
        expected_control_version=created.record.control_version,
        request_id=f"review-{plan_id}",
    )
    await planner.decide_approval(
        created.record.plan_id,
        decision="approved",
        decision_id=f"approval-{plan_id}",
        expected_control_version=reviewed.record.control_version,
        request_id=f"approve-{plan_id}",
        draft=reviewed,
    )
    return story, service, control, created.record.session_id, chapter["id"]


def _run_commit_before_settle(vault: Path, calls: Path) -> None:
    async def scenario() -> None:
        _story, service, control, _session_id, _chapter = await _prepare(vault, calls)
        try:
            original = plan_execution_module.complete_task

            async def exit_after_run_is_committed(store, task_id, *, reason, attempt_id=""):
                binding = await store.read_plan_binding_for_task(task_id)
                assert binding is not None, "Task 还没有绑定就断电，窗口不对"
                run = await store.load_run(binding.run_id)
                assert run is not None and run.state.get("status") == "completed", "run 还没提交"
                os._exit(9)  # 可观察边界：Run 已提交，Task 结算未写

            plan_execution_module.complete_task = exit_after_run_is_committed
            try:
                await service.run_plan("alpha", PLAN_ID, max_steps=4)
            finally:
                plan_execution_module.complete_task = original
        finally:
            control.close()

    asyncio.run(scenario())
    os._exit(8)  # 没在预期的地方断电


def _recover(vault: Path, calls: Path) -> None:
    async def scenario() -> dict:
        story = StoryStateStore(vault, project_id="alpha")
        service = AgentService(
            lambda _project_id: story,
            lambda _project_id: vault,
            # 恢复进程不允许再调模型：任何一次调用都让用例失败。
            stream_fn_factory=lambda **_kwargs: (_ for _ in ()).throw(
                AssertionError("recovery must not call the provider again")
            ),
            registry_factory=build_story_tool_registry,
            heartbeat_interval=0.02,
        )
        control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
        try:
            outcomes = await service.run_plan("alpha", PLAN_ID, max_steps=4)
            snapshot = await AgentPlanService(
                control, actor=PlanActor(principal="author:alpha", project_id="alpha")
            ).read(PLAN_ID)
            bindings = await control.require_orchestration().read_plan_bindings("alpha", PLAN_ID)
            artifacts = [
                AgentStore(story).get_artifact(item.artifact_id, session_id=snapshot.definition.session_id)
                for item in outcomes
                if item.artifact_id
            ]
            return {
                "outcomes": [item.to_dto() for item in outcomes],
                "plan_status": snapshot.record.status.value,
                "bindings": [item.binding_status for item in bindings],
                "artifacts": [item["artifact_id"] for item in artifacts if item],
                "calls": len(calls.read_text(encoding="utf-8").splitlines()) if calls.exists() else 0,
            }
        finally:
            control.close()

    print(json.dumps(asyncio.run(scenario()), ensure_ascii=False))


def _abc_unknown(vault: Path, calls: Path) -> None:
    """A 已 accepted；B 的模型已返回但 run 未提交；C 永不开始。"""

    async def scenario() -> None:
        from backend.agent_runtime import plan_service_runtime

        original = plan_service_runtime.make_plan_step_runner_factory

        def patched(**kwargs):  # noqa: ANN003
            inner = original(**kwargs)

            def factory(
                *, binding, task, guard, meter, namespace, turn_id="", attempt_id=""
            ):  # noqa: ANN001
                runner = inner(
                    binding=binding,
                    task=task,
                    guard=guard,
                    meter=meter,
                    namespace=namespace,
                    turn_id=turn_id,
                    attempt_id=attempt_id,
                )

                async def run(prompt: str, token=None):  # noqa: ANN001
                    outcome = await runner(prompt, token)
                    if binding.step_id == "outline":
                        # 可观察边界：Provider 已返回，run 快照尚未提交。
                        os._exit(9)
                    return outcome

                if hasattr(runner, "resume"):
                    run.resume = runner.resume  # type: ignore[attr-defined]
                return run

            return factory

        plan_service_runtime.make_plan_step_runner_factory = patched
        try:
            _story, service, control, _session, _chapter = await _prepare(
                vault, calls, plan_id="plan-abc"
            )
            try:
                await service.run_plan("alpha", "plan-abc", max_steps=4)
            finally:
                control.close()
        finally:
            plan_service_runtime.make_plan_step_runner_factory = original

    asyncio.run(scenario())
    os._exit(8)


def _manifest_before_exit(vault: Path, calls: Path) -> None:
    """在 manifest 提交**之前**断电：Provider 一次都不该被调用。"""

    async def scenario() -> None:
        from backend.agent_runtime import plan_execution

        original = plan_execution.run_step_with_manifest

        async def crash_before_publish(*args, **kwargs):  # noqa: ANN002, ANN003
            os._exit(9)

        plan_execution.run_step_with_manifest = crash_before_publish
        try:
            _story, service, control, _session, _chapter = await _prepare(
                vault, calls, plan_id="plan-manifest"
            )
            try:
                await service.run_plan("alpha", "plan-manifest", max_steps=2)
            finally:
                control.close()
        finally:
            plan_execution.run_step_with_manifest = original

    asyncio.run(scenario())
    os._exit(8)


def _recover_abc(vault: Path, calls: Path, *, plan_id: str = "plan-abc") -> None:
    async def scenario() -> dict:
        story = StoryStateStore(vault, project_id="alpha")
        service = AgentService(
            lambda _project_id: story,
            lambda _project_id: vault,
            stream_fn_factory=lambda **_kwargs: (_ for _ in ()).throw(
                AssertionError("recovery must not call the provider again")
            ),
            registry_factory=build_story_tool_registry,
            heartbeat_interval=0.02,
        )
        control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
        try:
            await service.run_plan("alpha", plan_id, max_steps=4)
            port = control.require_orchestration()
            snapshot = await port.read_plan("alpha", plan_id)
            bindings = {
                item.step_id: item.binding_status
                for item in await port.read_plan_bindings("alpha", plan_id)
            }
            page = await port.read_ready_steps("alpha", limit=64)
            ready = sorted(
                item.step_id for item in page.candidates if item.plan_id == plan_id
            )
            return {
                "plan_status": snapshot.record.status.value,
                "bindings": bindings,
                "ready": ready,
                "calls": len(calls.read_text(encoding="utf-8").splitlines()) if calls.exists() else 0,
            }
        finally:
            control.close()

    print(json.dumps(asyncio.run(scenario()), ensure_ascii=False))


def _settle_before_exit(vault: Path, calls: Path) -> None:
    """模型已返回、预算 settle 之前断电：reservation 持续占额。"""

    async def scenario() -> None:
        from backend.agent_runtime.dispatch_metering import TypedDispatchMeter

        original = TypedDispatchMeter.settle

        async def crash_on_settle(self, reservation, *, actual=None):  # noqa: ANN001
            if getattr(self, "_unit", "") == "model_requests":
                os._exit(9)
            await original(self, reservation, actual=actual)

        TypedDispatchMeter.settle = crash_on_settle
        try:
            _story, service, control, _session, _chapter = await _prepare(vault, calls)
            try:
                await service.run_plan("alpha", PLAN_ID, max_steps=1)
            finally:
                control.close()
        finally:
            TypedDispatchMeter.settle = original

    asyncio.run(scenario())
    os._exit(8)


def _recover_settle(vault: Path, calls: Path) -> None:
    async def scenario() -> dict:
        story = StoryStateStore(vault, project_id="alpha")
        service = AgentService(
            lambda _project_id: story,
            lambda _project_id: vault,
            stream_fn_factory=lambda **_kwargs: (_ for _ in ()).throw(
                AssertionError("recovery must not call the provider again")
            ),
            registry_factory=build_story_tool_registry,
            heartbeat_interval=0.02,
        )
        control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
        try:
            port = control.require_orchestration()
            await service.run_plan("alpha", PLAN_ID, max_steps=1)
            from yanxu_harness.tasks.budgets import BudgetOwnerRef

            usage = await port.read_typed_budget_usage(
                BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=PLAN_ID),
                "model_requests",
            )
            snapshot = await port.read_plan("alpha", PLAN_ID)
            return {
                "plan_status": snapshot.record.status.value,
                "usage": {
                    "actual": usage.actual,
                    "reserved": usage.reserved,
                    "unknown": usage.unknown,
                },
                "calls": len(calls.read_text(encoding="utf-8").splitlines()) if calls.exists() else 0,
            }
        finally:
            control.close()

    print(json.dumps(asyncio.run(scenario()), ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--vault", required=True)
    parser.add_argument("--calls", required=True)
    parser.add_argument(
        "--mode",
        required=True,
        choices=[
            "run_commit_before_settle",
            "recover",
            "abc_unknown",
            "recover_abc",
            "manifest_before_exit",
            "recover_manifest",
            "settle_before_exit",
            "recover_settle",
        ],
    )
    args = parser.parse_args()
    vault = Path(args.vault)
    calls = Path(args.calls)
    if args.mode == "run_commit_before_settle":
        _run_commit_before_settle(vault, calls)
    elif args.mode == "abc_unknown":
        _abc_unknown(vault, calls)
    elif args.mode == "recover_abc":
        _recover_abc(vault, calls)
    elif args.mode == "manifest_before_exit":
        _manifest_before_exit(vault, calls)
    elif args.mode == "recover_manifest":
        _recover_abc(vault, calls, plan_id="plan-manifest")
    elif args.mode == "settle_before_exit":
        _settle_before_exit(vault, calls)
    elif args.mode == "recover_settle":
        _recover_settle(vault, calls)
    else:
        _recover(vault, calls)


if __name__ == "__main__":
    main()
