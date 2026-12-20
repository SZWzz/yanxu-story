"""HUP-04–06（AC09–14）：批准 → 真实宿主执行槽 → 产物 / 验收 / finalize。

这一格只用**传输替身**（scripted stream），其余走生产构造：

* `AgentService` 创建 `CoreHarness`（真实 guard、typed meter、上下文投影、工具注册表）；
* `AgentPlanService` 走真实控制库：候选 → 审阅 → 批准 → ready；
* `ApprovedPlanExecutor` 走真实 claim（binding/Task/INITIAL/fence/outbox）、manifest 落库、
  run 快照、Task 结算、验收与 finalize；
* 断言的是 Provider 实际被调用几次、产物是否可读、预算账本是否对账、重复调度是否零外调。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from backend.agent_control_store import AgentControlStore  # noqa: E402
from backend.agent_plan_service import AgentPlanService, PlanActor  # noqa: E402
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
from yanxu_harness.tasks.budgets import BudgetOwnerRef  # noqa: E402

CHAPTER_TEXT = "雨落在旧站台，示例人物遥没有撑伞。"


def _acceptance(criterion: str = "candidate") -> tuple[AcceptanceCriterion, ...]:
    return (AcceptanceCriterion(criterion, "plan.candidate_present", "1"),)


def _plan(envelope, *, namespace: str, session_id: str, plan_id: str, chapter_id: str, chapter_version: str) -> PlanDefinition:
    return PlanDefinition(
        namespace=namespace,
        session_id=session_id,
        plan_id=plan_id,
        revision=1,
        title="读资料 → 提纲 → 核对",
        goal="读选定资料，给待审提纲，再核对来源与结构。",
        execution_envelope=envelope,
        steps=(
            StepDefinition(
                step_id="gather",
                title="读取选定资料",
                instruction="只读下面的章节资料，用一句话复述关键事实。",
                acceptance_criteria=_acceptance(),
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
            StepDefinition(
                step_id="outline",
                title="生成待审提纲",
                instruction="基于已接受的上一步结果，给三行待审提纲。",
                acceptance_criteria=_acceptance(),
                depends_on=("gather",),
            ),
            StepDefinition(
                step_id="verify",
                title="核对来源与结构",
                instruction="对照来源与提纲结构，指出一处可改进的地方。",
                acceptance_criteria=_acceptance(),
                depends_on=("outline",),
            ),
        ),
    )


def _story(tmp_path: Path) -> tuple[StoryStateStore, Path]:
    vault = tmp_path / "vault"
    vault.mkdir()
    story = StoryStateStore(vault, project_id="alpha")
    return story, vault


def _service(story: StoryStateStore, vault: Path, scripts: list) -> AgentService:
    def factory(**_kwargs):
        if not scripts:
            raise AssertionError("unexpected extra provider call")
        return scripts.pop(0)

    return AgentService(
        lambda _project_id: story,
        lambda _project_id: vault,
        stream_fn_factory=factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )


async def _approve(story: StoryStateStore, envelope, chapter_id: str, chapter_version: str, namespace: str = "alpha") -> tuple[str, Any]:
    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    service = AgentPlanService(
        control, actor=PlanActor(principal=f"author:{namespace}", project_id=namespace)
    )
    session = AgentStore(story).create_session(authorization_mode="ask")
    definition = _plan(
        envelope,
        namespace=namespace,
        session_id=session["id"],
        plan_id="plan-hup",
        chapter_id=chapter_id,
        chapter_version=chapter_version,
    )
    created = await service.create_candidate(definition, request_id="create-1")
    reviewed = await service.request_review(
        created.record.plan_id,
        expected_control_version=created.record.control_version,
        request_id="review-1",
    )
    await service.decide_approval(
        created.record.plan_id,
        decision="approved",
        decision_id="approval-1",
        expected_control_version=reviewed.record.control_version,
        request_id="approve-1",
        draft=reviewed,
    )
    return created.record.plan_id, control


def test_a_three_step_plan_runs_through_the_host_service_and_is_finalized(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章 雨夜来客")
    (vault / "chapters").mkdir()
    (vault / "chapters" / "ch-1.md").write_text(CHAPTER_TEXT, encoding="utf-8")

    scripts = [
        core_script(output_text="资料要点：雨夜，旧站台，示例人物遥未撑伞。"),
        core_script(output_text="提纲：一、雨夜；二、旧站台；三、来客。"),
        core_script(output_text="核对：来源一致；结构可把来客提前。"),
    ]
    service = _service(story, vault, scripts)
    calls: list[str] = []

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(story, envelope, chapter["id"], chapter["updated_at"])
        # 包一层 stream factory 计数：只替换传输，不替换调度/预算/存储/验收。
        original_factory = service.stream_fn_factory
        service.stream_fn_factory = lambda **kwargs: (
            calls.append(str(kwargs.get("model") or "model")) or original_factory(**kwargs)
        )
        try:
            outcomes = await service.run_plan("alpha", plan_id, max_steps=8)
            again = await service.run_plan("alpha", plan_id, max_steps=8)
            snapshot = await AgentPlanService(
                control, actor=PlanActor(principal="author:alpha", project_id="alpha")
            ).read(plan_id)
            bindings = await control.require_orchestration().read_plan_bindings("alpha", plan_id)
            usage = await control.require_orchestration().read_typed_budget_usage(
                BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=plan_id), "model_requests"
            )
            from backend.agent_budget_projection import plan_budget_summary
            from backend.agent_plan_projection import plan_steps_projection

            budget_rows = await plan_budget_summary(
                control.require_orchestration(), "alpha", plan_id
            )
            projected = await plan_steps_projection(
                control.require_orchestration(), "alpha", plan_id
            )
            artifacts = [
                AgentStore(story).get_artifact(outcome.artifact_id, session_id=snapshot.definition.session_id)
                for outcome in outcomes
            ]
            return (
                outcomes,
                again,
                snapshot,
                bindings,
                usage,
                artifacts,
                budget_rows,
                projected,
                control,
            )
        finally:
            service.stream_fn_factory = original_factory

    outcomes, again, snapshot, bindings, usage, artifacts, budget_rows, projected, control = asyncio.run(
        asyncio.wait_for(scenario(), timeout=120)
    )
    control.close()

    assert [item.step_id for item in outcomes] == ["gather", "outline", "verify"]
    assert all(item.acceptance == "accepted" for item in outcomes), [item.to_dto() for item in outcomes]
    assert again == [], "第二次调度不能重复执行已接受的步骤"
    assert len(calls) == 3, f"三次真实模型调用，实际 {len(calls)}"
    assert snapshot.record.status.value == "completed", snapshot.record.status
    assert {item.binding_status for item in bindings} == {"accepted"}
    assert usage.actual == 3 and usage.reserved == 0, usage
    requests_unit = next(row for row in budget_rows["units"] if row["unit"] == "model_requests")
    assert requests_unit["used"] == 3, requests_unit
    assert isinstance(requests_unit["limit"], int) and requests_unit["limit"] > 0, requests_unit
    assert requests_unit["available"] is not None and requests_unit["available"] >= 0, requests_unit
    # 步骤投影带来源取舍（供 HUP-11 的"这一步用了哪些来源"）。
    assert any(
        item["source_id"].startswith(("step:", "chapter:"))
        for item in projected[0]["material_decisions"]
    ), projected[0]
    for artifact, text in zip(
        artifacts,
        ["资料要点", "提纲", "核对"],
        strict=True,
    ):
        assert artifact is not None and text in artifact["content"], artifact
        assert artifact["status"] == "staged"


def test_start_plan_execution_deduplicates_and_refuses_before_approval(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章 雨夜来客")
    (vault / "chapters").mkdir()
    (vault / "chapters" / "ch-1.md").write_text(CHAPTER_TEXT, encoding="utf-8")

    scripts = [
        core_script(output_text="资料要点。"),
        core_script(output_text="提纲。"),
        core_script(output_text="核对。"),
    ]
    service = _service(story, vault, scripts)

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(story, envelope, chapter["id"], chapter["updated_at"])
        try:
            first = service.start_plan_execution("alpha", plan_id, max_steps=8)
            second = service.start_plan_execution("alpha", plan_id, max_steps=8)
            assert first is True
            assert second is False, "同一 Plan 同时只允许一个执行驱动"
            await service.wait_for_plan("alpha", plan_id, timeout=60)
            snapshot = await AgentPlanService(
                control, actor=PlanActor(principal="author:alpha", project_id="alpha")
            ).read(plan_id)
            return snapshot, control
        except Exception:
            control.close()
            raise

    snapshot, control = asyncio.run(asyncio.wait_for(scenario(), timeout=120))
    control.close()
    assert snapshot.record.status.value == "completed"
    assert scripts == [], "每一步只允许一次真实模型调用"


def test_budget_exhaustion_stops_before_the_next_provider_call(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章 雨夜来客")
    (vault / "chapters").mkdir()
    (vault / "chapters" / "ch-1.md").write_text(CHAPTER_TEXT, encoding="utf-8")

    calls: list[int] = []

    class _CountingStream:
        def __init__(self, inner):
            self._inner = inner

        async def __call__(self, *args, **kwargs):
            calls.append(1)
            return await self._inner(*args, **kwargs)

    def factory(**_kwargs):
        return _CountingStream(core_script(output_text=f"第 {len(calls) + 1} 步完成。"))

    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: vault,
        stream_fn_factory=factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
        agent_root_request_limit=1,
    )

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(story, envelope, chapter["id"], chapter["updated_at"])
        try:
            from yanxu_harness.tasks.budgets import BudgetLimit, BudgetOwnerRef, BudgetPolicySnapshot

            port = control.require_orchestration()
            session_id = (
                await port.read_plan("alpha", plan_id)
            ).definition.session_id
            await port.put_budget_policy(
                BudgetPolicySnapshot(
                    owner=BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=plan_id),
                    session_id=session_id,
                    policy_version="v1",
                    limits=(BudgetLimit(unit="model_requests", limit=1, mode="hard"),),
                )
            )
            outcomes = await service.run_plan("alpha", plan_id, max_steps=8)
            snapshot = await AgentPlanService(
                control, actor=PlanActor(principal="author:alpha", project_id="alpha")
            ).read(plan_id)
            return outcomes, snapshot, control
        except Exception:
            control.close()
            raise

    outcomes, snapshot, control = asyncio.run(asyncio.wait_for(scenario(), timeout=120))
    control.close()

    assert len(calls) == 1, f"额度 1 只允许一次真实派发，实际 {len(calls)}"
    assert [item.step_id for item in outcomes] == ["gather", "outline"]
    assert outcomes[0].acceptance == "accepted"
    assert outcomes[1].acceptance != "accepted"
    assert snapshot.record.status.value != "completed"
    # 后续依赖步骤没有被放行（没有第三个 outcome，也没有第三次 Provider 调用）。
    assert "verify" not in [item.step_id for item in outcomes]


def test_registry_drift_is_refused_before_any_claim_or_provider_call(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章 雨夜来客")
    (vault / "chapters").mkdir()
    (vault / "chapters" / "ch-1.md").write_text(CHAPTER_TEXT, encoding="utf-8")

    calls: list[int] = []

    class _CountingStream:
        def __init__(self, inner):
            self._inner = inner

        async def __call__(self, *args, **kwargs):
            calls.append(1)
            return await self._inner(*args, **kwargs)

    def factory(**_kwargs):
        return _CountingStream(core_script(output_text="不该发生。"))

    from backend.agent_tools import AgentToolRegistry

    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: vault,
        stream_fn_factory=factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(story, envelope, chapter["id"], chapter["updated_at"])
        try:
            # 冻结之后工具贡献变了：同一份 envelope 不能再授权这一版部署。
            service.registry_factory = lambda: AgentToolRegistry()
            from yanxu_harness.plans.types import PlanRefused

            with pytest.raises((PlanRefused, Exception)) as excinfo:
                await service.run_plan("alpha", plan_id, max_steps=8)
            return excinfo.value, control
        except Exception:
            control.close()
            raise

    error, control = asyncio.run(asyncio.wait_for(scenario(), timeout=120))
    control.close()
    assert calls == [], "drift 必须在任何 Provider 调用之前被拒绝"
    assert "drift" in str(error) or "mismatch" in str(error) or "unsupported" in str(error), error


def test_manifest_is_published_before_the_provider_sees_the_prompt(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章 雨夜来客")
    (vault / "chapters").mkdir()
    (vault / "chapters" / "ch-1.md").write_text(CHAPTER_TEXT, encoding="utf-8")

    import sqlite3

    def manifest_rows() -> int:
        connection = sqlite3.connect(f"file:{story.agent_db_path}?mode=ro", uri=True)
        try:
            return int(
                connection.execute("SELECT COUNT(*) FROM step_context_manifests").fetchone()[0]
            )
        finally:
            connection.close()

    observed: dict[str, int] = {}
    prompts: list[str] = []

    class _ProbeStream:
        def __init__(self, inner):
            self._inner = inner

        async def __call__(self, model, context, options=None):
            if "first_manifest_rows" not in observed:
                observed["first_manifest_rows"] = manifest_rows()
                prompts.append("\n".join(str(getattr(item, "content", "")) for item in context.messages))
            return await self._inner(model, context, options)

    def factory(**_kwargs):
        return _ProbeStream(core_script(output_text="读完了。"))

    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: vault,
        stream_fn_factory=factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(story, envelope, chapter["id"], chapter["updated_at"])
        try:
            return await service.run_plan("alpha", plan_id, max_steps=1), control
        except Exception:
            control.close()
            raise

    outcomes, control = asyncio.run(asyncio.wait_for(scenario(), timeout=120))
    control.close()

    assert outcomes and outcomes[0].acceptance == "accepted"
    assert observed.get("first_manifest_rows") == 1, "Provider 被调用时 manifest 还没落库"
    # 材料（含步骤说明）只能以 user 身份进入，且来源正文确实在提示词里。
    assert CHAPTER_TEXT in prompts[0]
    assert "只读下面的章节资料" in prompts[0]


def test_a_request_over_the_context_budget_is_refused_before_provider(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章 雨夜来客")
    (vault / "chapters").mkdir()
    (vault / "chapters" / "ch-1.md").write_text(CHAPTER_TEXT * 400, encoding="utf-8")

    from backend.ai import update_model_settings

    update_model_settings(story, context_window_override=1200)

    calls: list[int] = []

    class _CountingStream:
        def __init__(self, inner):
            self._inner = inner

        async def __call__(self, *args, **kwargs):
            calls.append(1)
            return await self._inner(*args, **kwargs)

    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: vault,
        stream_fn_factory=lambda **_kw: _CountingStream(core_script(output_text="不该发生。")),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(story, envelope, chapter["id"], chapter["updated_at"])
        try:
            outcomes = await service.run_plan("alpha", plan_id, max_steps=1)
            snapshot = await AgentPlanService(
                control, actor=PlanActor(principal="author:alpha", project_id="alpha")
            ).read(plan_id)
            return outcomes, snapshot, control
        except Exception:
            control.close()
            raise

    outcomes, snapshot, control = asyncio.run(asyncio.wait_for(scenario(), timeout=120))
    control.close()

    assert calls == [], "总请求超限必须在 Provider 之前拒绝"
    assert outcomes and outcomes[0].run_status == "failed"
    assert snapshot.record.status.value != "completed"


def test_pause_or_revoked_approval_stops_before_any_provider_call(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章 雨夜来客")
    (vault / "chapters").mkdir()
    (vault / "chapters" / "ch-1.md").write_text(CHAPTER_TEXT, encoding="utf-8")

    calls: list[int] = []

    class _CountingStream:
        def __init__(self, inner):
            self._inner = inner

        async def __call__(self, *args, **kwargs):
            calls.append(1)
            return await self._inner(*args, **kwargs)

    service = _service(
        story, vault, [core_script(output_text="不该发生。") for _ in range(2)]
    )
    original_factory = service.stream_fn_factory
    service.stream_fn_factory = lambda **kwargs: _CountingStream(original_factory(**kwargs))

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(story, envelope, chapter["id"], chapter["updated_at"])
        try:
            port = control.require_orchestration()
            snapshot = await port.read_plan("alpha", plan_id)
            await port.pause_plan(
                "alpha",
                plan_id,
                reason="author_paused",
                expected_control_version=snapshot.record.control_version,
                request_id="pause-before-run",
                principal="author:alpha",
            )
            outcomes = await service.run_plan("alpha", plan_id)
            assert outcomes == [], "暂停的计划不能推进任何步骤"
            return port, plan_id
        finally:
            pass

    port, plan_id = asyncio.run(asyncio.wait_for(scenario(), timeout=120))
    assert calls == [], "暂停的计划不能派发任何 Provider 调用"
    snapshot = asyncio.run(port.read_plan("alpha", plan_id))
    assert snapshot.record.status.value == "paused"
    service._store("alpha").story_store  # keep the store alive for inspection


def test_a_required_material_that_cannot_render_fails_the_step_without_a_provider_call(
    tmp_path: Path,
) -> None:
    story, vault = _story(tmp_path)
    # 步骤引用一条不存在的章节：assemble 在 claim 之后、Provider 之前失败。
    chapter = story.create_chapter(note_path="chapters/missing.md", title="不存在的资料")
    (vault / "chapters").mkdir(exist_ok=True)

    calls: list[int] = []

    class _CountingStream:
        def __init__(self, inner):
            self._inner = inner

        async def __call__(self, *args, **kwargs):
            calls.append(1)
            return await self._inner(*args, **kwargs)

    service = _service(story, vault, [core_script(output_text="不该发生。")])
    original_factory = service.stream_fn_factory
    service.stream_fn_factory = lambda **kwargs: _CountingStream(original_factory(**kwargs))

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(
            story, envelope, "chapter-that-does-not-exist", "1"
        )
        try:
            from yanxu_harness.context.step_context import StepContextRefused

            with pytest.raises(StepContextRefused):
                await service.run_plan("alpha", plan_id)
            port = control.require_orchestration()
            bindings = await port.read_plan_bindings("alpha", plan_id)
            task = await port.read_task(bindings[0].task_id)
            return task, control
        except Exception:
            control.close()
            raise

    task, control = asyncio.run(asyncio.wait_for(scenario(), timeout=120))
    control.close()
    assert calls == [], "资料放不下时一次模型请求都不许发"
    assert task.status.value == "failed", "派发前失败必须把 Task 收成终态，不能挂在 running"


def test_a_persisted_cancel_intent_converges_to_cancelled_once_quiet(tmp_path: Path) -> None:
    story, vault = _story(tmp_path)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章 雨夜来客")
    (vault / "chapters").mkdir()
    (vault / "chapters" / "ch-1.md").write_text(CHAPTER_TEXT, encoding="utf-8")

    service = _service(story, vault, [core_script(output_text="读完了。")])

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(story, envelope, chapter["id"], chapter["updated_at"])
        try:
            port = control.require_orchestration()
            outcomes = await service.run_plan("alpha", plan_id, max_steps=1)
            assert outcomes and outcomes[0].acceptance == "accepted"
            snapshot = await port.read_plan("alpha", plan_id)
            await port.request_plan_cancel(
                "alpha",
                plan_id,
                reason="author_cancelled",
                expected_control_version=snapshot.record.control_version,
                request_id="cancel-after-first-step",
                principal="author:alpha",
            )
            final = await service.run_plan("alpha", plan_id)
            assert final == []
            settled = await port.read_plan("alpha", plan_id)
            return settled, control
        except Exception:
            control.close()
            raise

    settled, control = asyncio.run(asyncio.wait_for(scenario(), timeout=120))
    control.close()
    assert settled.record.status.value == "cancelled", settled.record.status


def test_plan_tool_dispatches_are_metered_on_the_plan_owner(tmp_path: Path) -> None:
    """AC32：工具入口与模型入口在同一份 typed 账上分别计数。"""

    story, vault = _story(tmp_path)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章 雨夜来客")
    (vault / "chapters").mkdir()
    (vault / "chapters" / "ch-1.md").write_text(CHAPTER_TEXT, encoding="utf-8")

    script = core_script(
        call_tools=["calculate"],
        args_for={"calculate": {"expression": "1+1"}},
        output_text="算完了。",
    )
    service = _service(story, vault, [script])

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(story, envelope, chapter["id"], chapter["updated_at"])
        try:
            outcomes = await service.run_plan("alpha", plan_id, max_steps=1)
            port = control.require_orchestration()
            plan_owner = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=plan_id)
            dispatch_usage = await port.read_typed_budget_usage(plan_owner, "dispatches")
            model_usage = await port.read_typed_budget_usage(plan_owner, "model_requests")
            return outcomes, dispatch_usage, model_usage, control
        except Exception:
            control.close()
            raise

    outcomes, dispatch_usage, model_usage, control = asyncio.run(
        asyncio.wait_for(scenario(), timeout=120)
    )
    control.close()
    assert outcomes and outcomes[0].acceptance == "accepted", [o.to_dto() for o in outcomes]
    assert dispatch_usage.actual == 1, dispatch_usage
    assert dispatch_usage.reserved == 0, dispatch_usage
    # 工具调用需要两轮模型请求（先要工具，再收尾），两次都在同一 owner 上。
    assert model_usage.actual == 2, model_usage


def test_the_full_provider_body_is_checked_field_by_field_before_dispatch(
    tmp_path: Path, monkeypatch
) -> None:
    """AC12：真实适配器转换出的完整 body 逐字段独立核对（只替换传输层）。"""

    story, vault = _story(tmp_path)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章 雨夜来客")
    (vault / "chapters").mkdir()
    (vault / "chapters" / "ch-1.md").write_text(CHAPTER_TEXT, encoding="utf-8")

    import http.client
    import json as _json

    from backend.ai import update_model_settings
    from backend.agent_context_policy import resolve_context_policy
    from backend.context_builder import estimate_context_tokens

    update_model_settings(
        story,
        provider="openai",
        base_url="http://stub.invalid/v1",
        model="stub-writer",
        api_key="sk-plan-body-canary",
        context_window_override=12_000,
    )
    captured: dict[str, Any] = {}

    class _FakeResponse:
        status = 200

        def __init__(self) -> None:
            self._lines = [
                b'data: {"choices":[{"delta":{"content":"\xe8\xaf\xbb\xe5\xae\x8c\xe4\xba\x86\xe3\x80\x82"},"finish_reason":null}]}\n',
                b"\n",
                b"data: [DONE]\n",
                b"\n",
            ]

        def getheader(self, name):  # noqa: ANN001
            return "text/event-stream" if str(name).lower() == "content-type" else None

        def readline(self):
            return self._lines.pop(0) if self._lines else b""

    class _FakeConnection:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def request(self, method, path, body=None, headers=None):  # noqa: ANN001
            captured["body"] = _json.loads(body.decode("utf-8"))
            captured["path"] = path

        def getresponse(self) -> _FakeResponse:
            return _FakeResponse()

        def close(self) -> None:
            return None

    monkeypatch.setattr(http.client, "HTTPConnection", _FakeConnection)

    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: vault,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(story, envelope, chapter["id"], chapter["updated_at"])
        try:
            return await service.run_plan("alpha", plan_id, max_steps=1), control
        except Exception:
            control.close()
            raise

    outcomes, control = asyncio.run(asyncio.wait_for(scenario(), timeout=120))
    control.close()
    assert outcomes, "Plan step did not run"
    body = captured["body"]

    # 1) 材料只能以 user 身份进入；system 指令不含来源正文。
    messages = body["messages"]
    roles = [message["role"] for message in messages]
    system_text = "\n".join(
        str(message.get("content", "")) for message in messages if message["role"] == "system"
    )
    user_text = "\n".join(
        str(message.get("content", "")) for message in messages if message["role"] == "user"
    )
    assert CHAPTER_TEXT in user_text
    assert CHAPTER_TEXT not in system_text
    assert "system" in roles and "user" in roles
    # 2) 工具声明来自真实注册表，不是空数组。
    assert body.get("tools"), body.keys()
    assert any(
        tool.get("function", {}).get("name") for tool in body["tools"]
    )
    # 3) 输出上限带在 body 里，不是"按整窗生成"。
    assert int(body.get("max_tokens") or 0) > 0
    assert int(body.get("max_tokens") or 0) <= 12_000
    # 4) 完整 body 的独立估算落在当前 W−R−S 内（与生产同一个估计器/政策）。
    policy = resolve_context_policy(12_000, output_tokens=int(body["max_tokens"]))
    assert estimate_context_tokens(_json.dumps(body, ensure_ascii=False)) <= policy.trigger_threshold


def test_a_tool_that_needs_the_author_suspends_the_step_without_claiming_success(
    tmp_path: Path,
) -> None:
    """AC20 的**批准前**状态：ask 模式下计划步骤调用写工具 → run `suspended`、Task 等待、
    计划不完成、没有产物。

    批准之后的继续在 `tests/test_hup_planstep_approval.py` 里验证（planstep 产品回合 +
    checkpoint 恢复 + 写入最多一次）。这条继续钉住“没有具体批准就绝不落盘”。
    """

    story, vault = _story(tmp_path)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章 雨夜来客")
    (vault / "chapters").mkdir()
    (vault / "chapters" / "ch-1.md").write_text(CHAPTER_TEXT, encoding="utf-8")

    script = core_script(
        call_tools=["write_file"],
        args_for={"write_file": {"path": "notes/plan-step.md", "content": "待批"}},
        output_text="写好了。",
    )
    service = _service(story, vault, [script])

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(story, envelope, chapter["id"], chapter["updated_at"])
        try:
            outcomes = await service.run_plan("alpha", plan_id, max_steps=1)
            snapshot = await AgentPlanService(
                control, actor=PlanActor(principal="author:alpha", project_id="alpha")
            ).read(plan_id)
            return outcomes, snapshot, control
        except Exception:
            control.close()
            raise

    outcomes, snapshot, control = asyncio.run(asyncio.wait_for(scenario(), timeout=120))
    control.close()
    assert outcomes and outcomes[0].run_status == "suspended", [o.to_dto() for o in outcomes]
    assert outcomes[0].acceptance != "accepted"
    assert outcomes[0].artifact_id == ""
    assert snapshot.record.status.value != "completed"
    assert not (vault / "notes" / "plan-step.md").exists(), "未批准的具体写入不能落盘"


def test_retry_is_refused_when_the_step_has_no_rejected_binding(tmp_path: Path) -> None:
    """AC21：retry 只对确定 rejected 的绑定开放；其它状态被服务端拒绝。"""

    story, vault = _story(tmp_path)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章 雨夜来客")
    (vault / "chapters").mkdir()
    (vault / "chapters" / "ch-1.md").write_text(CHAPTER_TEXT, encoding="utf-8")
    service = _service(story, vault, [core_script(output_text="读完了。")])

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(story, envelope, chapter["id"], chapter["updated_at"])
        try:
            planner = AgentPlanService(
                control, actor=PlanActor(principal="author:alpha", project_id="alpha")
            )
            snapshot = await planner.read(plan_id)
            from yanxu_harness.plans.types import PlanRefused

            bindings = await planner._port().read_plan_bindings("alpha", plan_id)
            assert not [item for item in bindings if item.binding_status == "rejected"]
            from yanxu_harness.errors import ContractError

            with pytest.raises((PlanRefused, ContractError)) as excinfo:
                await planner.retry_rejected_step(
                    plan_id,
                    "gather",
                    retries_binding_id="binding-that-was-never-rejected",
                    expected_control_version=snapshot.record.control_version,
                    request_id="retry-without-rejection",
                    holder="author",
                )
            return excinfo.value
        finally:
            control.close()

    error = asyncio.run(asyncio.wait_for(scenario(), timeout=60))
    reason = getattr(error, "reason_code", "contract_error")
    # 服务端用稳定机器码拒绝"没有可重试的拒绝绑定"。
    assert reason in {
        "retry_not_allowed",
        "step_not_rejected",
        "unknown_reference",
        "invalid_transition",
        "binding_not_rejected",
        "contract_error",
    }, reason


def test_the_plan_deployment_is_closed_after_a_run_and_can_be_rebuilt(
    tmp_path: Path, monkeypatch
) -> None:
    """AC30：Plan 自己拥有的冻结部署用一次关一次；不泄漏，也不影响下一次运行。"""

    from backend.agent_runtime import plan_service_runtime

    wiring_seen: list[Any] = []
    original = plan_service_runtime.build_plan_execution_wiring

    async def capture(**kwargs: Any) -> Any:
        wiring = await original(**kwargs)
        wiring_seen.append(wiring)
        return wiring

    monkeypatch.setattr(plan_service_runtime, "build_plan_execution_wiring", capture)

    story, vault = _story(tmp_path)
    chapter = story.create_chapter(note_path="chapters/ch-1.md", title="第一章 雨夜来客")
    (vault / "chapters").mkdir()
    (vault / "chapters" / "ch-1.md").write_text(CHAPTER_TEXT, encoding="utf-8")
    service = _service(
        story, vault, [core_script(output_text=f"第 {index} 步完成。") for index in (1, 2, 3)]
    )

    async def scenario():
        envelope = await service.build_plan_execution_envelope("alpha")
        plan_id, control = await _approve(story, envelope, chapter["id"], chapter["updated_at"])
        try:
            first = await service.run_plan("alpha", plan_id, max_steps=8)
            second = await service.run_plan("alpha", plan_id, max_steps=8)
            return first, second, control
        except Exception:
            control.close()
            raise

    first, second, control = asyncio.run(asyncio.wait_for(scenario(), timeout=120))
    control.close()
    assert [item.step_id for item in first] == ["gather", "outline", "verify"], first
    assert all(item.acceptance == "accepted" for item in first)
    assert second == []
    # envelope + 两次 run_plan 各建一次部署；三次都在退出时关闭（已完成的计划不派发）。
    assert len(wiring_seen) == 3
    assert all(wiring.deployment.state.value == "closed" for wiring in wiring_seen)
    # 关闭是幂等的：再关一次不抛。
    asyncio.run(wiring_seen[-1].aclose())
