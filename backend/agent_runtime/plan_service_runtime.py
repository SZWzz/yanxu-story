"""HUP-04：把"批准的 Plan"接到宿主**唯一**执行槽（`CoreHarness`）的生产装配。

这一格只做装配，不做事务判断：

* `build_plan_execution_wiring` 在真实工具注册表上冻结一个部署身份，并给出 Plan 的
  `ExecutionEnvelope`（批准时写进 definition，执行时用同一批贡献重新算指纹做漂移判定）；
* `make_plan_step_runner` 用宿主现有的 `AgentService._core_stream_fn`（Provider 配置快照）与
  `CoreHarness` 构造一次 Step 的执行槽：guard / typed meter / 取消 / 期限都在里面；
* `make_plan_executor` 把 claim、manifest、run、验收、产物拼成 `ApprovedPlanExecutor`。

不另开裸 core loop，也不在测试里伪造 meter/guard：生产构造就是这一条。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from yanxu_harness.context.step_assembler import StepContextAssembler
from yanxu_harness.extensions import ExtensionState
from yanxu_harness.plans.acceptance import EvidenceSnapshot
from yanxu_harness.plans.bindings import ExecutionEnvelope, VersionedRef
from yanxu_harness.tasks.budgets import BudgetLimit, BudgetOwnerRef, BudgetPolicySnapshot

from ..agent_core.types import Model
from ..agent_store import AgentStore
from ..agent_tools import AgentToolContext, AgentToolRegistry
from .deployment import build_frozen_deployment
from .dispatch_metering import TypedDispatchMeter
from .execution_binding import HostExecutionBindingResolver, live_deployment_facts
from .plan_execution import ApprovedPlanExecutor, execute_approved_plan
from .runner import CoreHarness
from .step_manifest_log import StepManifestLog
from .step_materials import StoryStepMaterialResolver

__all__ = [
    "PlanExecutionWiring",
    "build_plan_execution_wiring",
    "build_plan_step_executor",
    "run_plan_to_completion",
]

#: 审批策略/预算档的稳定版本号；升级这些数字必须同时改 ADR 与验收。
APPROVAL_POLICY_VERSION = "1"
PLAN_BUDGET_POLICY_VERSION = "v1"


@dataclass(frozen=True)
class PlanExecutionWiring:
    namespace: str
    deployment: Any
    facts: Any
    envelope: ExecutionEnvelope
    binding_resolver: HostExecutionBindingResolver
    material_resolver: StoryStepMaterialResolver
    context: AgentToolContext

    async def aclose(self) -> None:
        await self.deployment.aclose()


def _note_reader(notes_root: Path) -> Callable[[str], str | None]:
    """有界、限定在项目目录内的正文读取器（章节正文在 Markdown 文件里）。"""

    root = notes_root.resolve()

    def read(note_path: str) -> str | None:
        candidate = (root / note_path).resolve()
        if root not in candidate.parents and candidate != root:
            return None
        if not candidate.is_file():
            return None
        try:
            return candidate.read_text(encoding="utf-8")
        except OSError:
            return None

    return read


async def build_plan_execution_wiring(
    *,
    story_store: Any,
    notes_root: str | Path,
    registry: AgentToolRegistry,
    namespace: str,
    workspace_version: str = "v1",
    authorization_scope: str = "author",
    config_revision: str = "v1",
) -> PlanExecutionWiring:
    """冻结一次部署身份，并给出批准/执行共用的 envelope 与解析器。"""

    notes = Path(notes_root).resolve()
    context = AgentToolContext(
        project_id=namespace,
        session_id="plan-wiring",
        turn_id="plan-wiring",
        run_id="plan-wiring",
        attempt_id="",
        store=story_store,
        notes_root=notes,
        workspace_root=notes,
        context_snapshot={"scope": authorization_scope},
        authorization_mode="ask",
    )
    deployment = await build_frozen_deployment(
        registry,
        context,
        namespace=namespace,
        authorization_scope=authorization_scope,
        config_revision=config_revision,
    )
    try:
        facts = live_deployment_facts(
            registry,
            context,
            workspace_identity=f"project:{namespace}",
            workspace_version=workspace_version,
        )
        envelope = ExecutionEnvelope(
            profile_ref=VersionedRef("profile:default", "1"),
            workspace_ref=VersionedRef(facts.workspace_identity, facts.workspace_version),
            policy_ref=VersionedRef(f"policy:{authorization_scope}", "1"),
            deployment_ref=VersionedRef("deployment:local", deployment.fingerprint),
            budget_ref=VersionedRef("budget:step", "1"),
        )
    except BaseException:
        await deployment.aclose()
        raise
    binding_resolver = HostExecutionBindingResolver(
        lambda: facts, deployment_fingerprint=deployment.fingerprint
    )
    material_resolver = StoryStepMaterialResolver(
        story_store,
        namespace=namespace,
        scope=namespace,
        note_reader=_note_reader(notes),
    )
    return PlanExecutionWiring(
        namespace=namespace,
        deployment=deployment,
        facts=facts,
        envelope=envelope,
        binding_resolver=binding_resolver,
        material_resolver=material_resolver,
        context=context,
    )


def make_plan_step_runner_factory(
    *,
    service: Any,
    store: AgentStore,
    settings: Mapping[str, Any],
    project_id: str,
    model: Model,
    provider: str,
    budget_store: Any = None,
) -> Callable[..., Any]:
    """构造 `step_runner_factory`：每个 Step 一个 `CoreHarness`（宿主唯一执行槽）。"""

    def factory(
        *,
        binding: Any,
        task: Any,
        guard: Any,
        meter: Any,
        namespace: str,
        turn_id: str = "",
        attempt_id: str = "",
    ) -> Any:
        registry = service.registry_factory()
        stream_fn = service._core_stream_fn(
            store.story_store,
            settings,
            provider=provider,
            model=str(getattr(task, "model", "") or model.id),
            session_id=str(task.session_id),
            project_id=project_id,
        )
        # 计划步骤使用**当时会话的授权模式**，不因为"计划已批准"就升级成 full/auto。
        session = store.get_session(str(task.session_id)) or {}
        authorization_mode = str(session.get("authorization_mode") or "ask")
        context = AgentToolContext(
            project_id=project_id,
            session_id=str(task.session_id),
            turn_id=str(turn_id or binding.task_id),
            run_id=str(binding.run_id),
            attempt_id=str(attempt_id or getattr(task, "current_attempt_id", "") or ""),
            store=store.story_store,
            notes_root=Path(service.notes_root_provider(project_id)).resolve(),
            agent_store=store,
            workspace_root=Path(service.workspace_root_provider(project_id)).resolve(),
            operation_journal=store,
            authorization_mode=authorization_mode,
            context_snapshot={"scope": "author"},
            model_provider=provider,
            model_id=model.id,
            dispatch_meter=(
                TypedDispatchMeter(
                    budget_store,
                    task_id=str(binding.task_id),
                    run_id=str(binding.run_id),
                    unit="dispatches",
                )
                if budget_store is not None
                else None
            ),
        )
        harness = CoreHarness(
            registry,
            stream_fn=stream_fn,
            model=model,
            max_turns=getattr(service, "plan_step_max_turns", None) or 24,
            dispatch_guard=guard,
            dispatch_meter=meter,
            run_deadline_seconds=getattr(service, "agent_run_deadline_seconds", None),
        )

        async def noop(_event: Any) -> None:
            return None

        class _PlanStepRunner:
            persisted_pending: dict[str, Any] | None = None

            async def __call__(self, prompt: str, cancellation_token: Any = None) -> Any:
                # AC30：计划步骤与普通回合共用**项目借用的** MCP manager（不另起一套连接、
                # 不拥有生命周期）。附件失败只记录在该附件报告里，不阻断本地步骤。
                await service._attach_external_tools(
                    registry, project_id=project_id, session_id=str(task.session_id)
                )
                outcome = await harness.run(
                    prompt=prompt,
                    context=context,
                    on_event=noop,
                    settings_snapshot=dict(settings),
                    cancellation_token=cancellation_token,
                )
                # AC20：挂起的具体工具审批写成 planstep 产品回合的 pending/checkpoint。
                if turn_id and getattr(outcome, "pending", None) is not None:
                    self.persisted_pending = await service.persist_planstep_suspension(
                        project_id,
                        turn_id=str(turn_id),
                        binding=binding,
                        context=context,
                        registry=registry,
                        outcome=outcome,
                    )
                return outcome

            async def resume(self, prompt: str, cancellation_token: Any = None) -> Any:
                journal = getattr(context, "operation_journal", None)
                interactions = (
                    journal.list_interactions(str(turn_id))
                    if journal is not None and hasattr(journal, "list_interactions")
                    else []
                )
                runtime_context = context
                if interactions:
                    from dataclasses import replace as _replace

                    approved = {
                        str(item.get("tool_call_id")): item
                        for item in interactions
                        if str(item.get("status")) == "resolved"
                        and item.get("kind") == "approval"
                        and isinstance(item.get("decision"), dict)
                        and item["decision"].get("approved") is True
                    }
                    declined = {
                        str(item.get("tool_call_id")): dict(item.get("decision") or {})
                        for item in interactions
                        if str(item.get("status")) == "resolved"
                        and str(item.get("kind") or "") == "approval"
                        and isinstance(item.get("decision"), dict)
                        and item["decision"].get("approved") is False
                    }
                    runtime_context = _replace(
                        context, approved_interactions=approved, declined_interactions=declined
                    )
                outcome = await harness.resume(
                    context=runtime_context,
                    on_event=noop,
                    turn_id=str(turn_id),
                    planning_prompt=prompt,
                    cancellation_token=cancellation_token,
                )
                # R-HUP-02：恢复后再挂起也必须耐久写入**这一次** attempt/lease 的
                # pending/checkpoint，否则第二张卡可见却无法 resolve（首笔写入也已
                # 不在可恢复的 checkpoint 里）。与首次 `__call__` 走同一条落库路径。
                if turn_id and getattr(outcome, "pending", None) is not None:
                    self.persisted_pending = await service.persist_planstep_suspension(
                        project_id,
                        turn_id=str(turn_id),
                        binding=binding,
                        context=runtime_context,
                        registry=registry,
                        outcome=outcome,
                    )
                return outcome

        return _PlanStepRunner()

    return factory


def _owner_policies(
    *,
    namespace: str,
    plan_id: str,
    task_id: str,
    session_id: str,
    limit: int,
    dispatch_limit: int | None = None,
) -> tuple[BudgetPolicySnapshot, BudgetPolicySnapshot]:
    effective_dispatch_limit = (
        max(1, int(limit)) if dispatch_limit is None else max(1, int(dispatch_limit))
    )

    def policy(owner: BudgetOwnerRef) -> BudgetPolicySnapshot:
        return BudgetPolicySnapshot(
            owner=owner,
            session_id=session_id,
            policy_version=PLAN_BUDGET_POLICY_VERSION,
            limits=(
                BudgetLimit(unit="model_requests", limit=limit, mode="hard"),
                # AC32：计划步骤里的工具派发也走 typed 账；与模型请求额度解耦。
                BudgetLimit(unit="dispatches", limit=effective_dispatch_limit, mode="hard"),
            ),
        )

    return (
        policy(BudgetOwnerRef(kind="task_root", namespace=namespace, owner_id=task_id)),
        policy(BudgetOwnerRef(kind="plan", namespace=namespace, owner_id=plan_id)),
    )


def make_plan_budget_factory(
    *,
    store: Any,
    namespace: str,
    limit: int,
    dispatch_limit: int | None = None,
) -> Callable[..., Any]:
    async def factory(*, task: Any, plan_id: str, run_id: str) -> TypedDispatchMeter:
        root_policy, plan_policy = _owner_policies(
            namespace=namespace,
            plan_id=plan_id,
            task_id=str(task.task_id),
            session_id=str(task.session_id),
            limit=max(1, int(limit)),
            dispatch_limit=dispatch_limit,
        )
        # 预算**不刷新**：已有 policy 就读回沿用，只有第一次执行才建立。
        for policy in (root_policy, plan_policy):
            if await store.read_budget_policy(policy.owner) is None:
                await store.put_budget_policy(policy)
        return TypedDispatchMeter(store, task_id=str(task.task_id), run_id=str(run_id))

    return factory


def _evidence_reader(store: AgentStore) -> Callable[..., Any]:
    async def read(binding: Any, task: Any, run: Any) -> EvidenceSnapshot:
        state = dict(run.state or {})
        artifact_id = str(state.get("artifact_id") or "")
        refs: list[str] = []
        if artifact_id:
            refs.append(f"artifact:{artifact_id}")
        refs.append(f"run:{run.run_id}")
        return EvidenceSnapshot(
            namespace=binding.namespace,
            plan_id=binding.plan_id,
            revision=binding.revision,
            step_id=binding.step_id,
            binding_id=binding.binding_id,
            task_id=task.task_id,
            run_id=run.run_id,
            run_version=run.version,
            evidence_refs=tuple(refs),
            payload={
                "run_status": str(state.get("status") or ""),
                "final_text_digest": str(state.get("final_text_digest") or ""),
                "final_text_chars": int(state.get("final_text_chars") or 0),
                "artifact_id": artifact_id,
                "rendered_prompt_digest": str(state.get("rendered_prompt_digest") or ""),
            },
        )

    return read


def build_plan_step_executor(
    *,
    service: Any,
    wiring: PlanExecutionWiring,
    store: AgentStore,
    control_port: Any,
    settings: Mapping[str, Any],
    project_id: str,
    plan_id: str,
    model: Model,
    provider: str,
    cancellation_token: Any = None,
    max_steps: int = 8,
) -> ApprovedPlanExecutor:
    budget_limit = getattr(service, "agent_root_request_limit", None) or 64
    configured_dispatch_limit = getattr(service, "agent_root_dispatch_limit", None)
    dispatch_limit = (
        int(configured_dispatch_limit)
        if configured_dispatch_limit is not None
        else max(256, int(budget_limit) * 4)
    )
    manifest_log = StepManifestLog(store.story_store.agent_db_path)

    def artifact_writer(**kwargs: Any) -> Mapping[str, Any]:
        return store.stage_plan_step_output(**kwargs)

    def notify_plan(
        session_id: str,
        plan_id: str,
        revision: int,
        control_version: int,
        event_type: str,
    ) -> None:
        store.append_plan_control_event(
            session_id=session_id,
            plan_id=plan_id,
            revision=revision,
            control_version=control_version,
            event_type=event_type,
        )
        publish = getattr(service, "_publish", None)
        if callable(publish):
            try:
                publish(
                    str(getattr(store.story_store, "project_id", project_id)),
                    str(session_id),
                    {
                        "sequence": None,
                        "type": "plan_control_wake",
                        "status": "succeeded",
                        "turn_id": "",
                        "run_id": "",
                        "attempt_id": "",
                        "payload": {
                            "plan_id": str(plan_id),
                            "control_version": int(control_version),
                            "event_type": str(event_type),
                        },
                    },
                )
            except Exception:  # noqa: BLE001 - 唤醒失败就退回 heartbeat
                return

    return ApprovedPlanExecutor(
        store=control_port,
        namespace=wiring.namespace,
        principal=f"author:{wiring.namespace}",
        # R-HUP-02：计划驱动的 holder 是**命名空间内的稳定身份**，不是进程实例 id。
        # 批准后的恢复本来就是一个新 attempt，进程重启也必须能沿原 Step/Run 继续；
        # 真正的执行互斥由产品回合 attempt 的 CAS 与 run 版本 CAS 承担，claim 只记录
        # “哪一步已被哪个驱动领取”。用进程 id 会让重启后的批准卡在
        # `bound Task is not recoverable yet` 直到旧 claim TTL 过期。
        holder=f"plan-driver:{wiring.namespace}",
        material_resolver=wiring.material_resolver,
        manifest_log=manifest_log,
        binding_resolver=wiring.binding_resolver,
        deployment_facts=lambda: live_deployment_facts(
            service.registry_factory(),
            wiring.context,
            workspace_identity=wiring.envelope.workspace_ref.ref,
            workspace_version=wiring.envelope.workspace_ref.version,
        ),
        deployment_fingerprint=wiring.deployment.fingerprint,
        deployed_open=lambda: wiring.deployment.state is not ExtensionState.CLOSED,
        step_runner_factory=make_plan_step_runner_factory(
            service=service,
            store=store,
            settings=settings,
            project_id=project_id,
            model=model,
            provider=provider,
            budget_store=control_port,
        ),
        evidence_reader=_evidence_reader(store),
        artifact_writer=artifact_writer,
        budget_factory=make_plan_budget_factory(
            store=control_port,
            namespace=wiring.namespace,
            limit=int(budget_limit),
            dispatch_limit=int(dispatch_limit),
        ),
        max_steps=max_steps,
        cancellation_token=cancellation_token,
        planstep=service,
        notify=notify_plan,
    )


async def run_plan_to_completion(executor: ApprovedPlanExecutor, plan_id: str) -> list[Any]:
    return await execute_approved_plan(executor, plan_id)
