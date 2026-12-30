"""HUP-04–06：批准的 Plan step → 宿主唯一执行槽（CoreHarness）→ 产物 / 验收 / 收尾。

这一格把已有零件按**生产顺序**装起来，不另写执行器：

1. `claim_ready_step`：binding + Task + INITIAL + claim + fence + 计数 + outbox 在同一事务；
2. `StepContextAssembler` + `StoryStepMaterialResolver`：server 端解析作者选定资料与 accepted 前驱；
3. `render_manifest_prompt` 在 publish **之前**渲染（放不下就拒绝，零 Provider）；
4. `StepManifestLog.publish`：manifest/请求身份/渲染摘要先落库；
5. `execute_step(step_runner=…)`：交给 `AgentService` 构造的 `CoreHarness`（token/meter/guard 都在那一条链上）；
6. run 终态落库 → `complete_task` → `AcceptanceCoordinator.accept_step`（只读证据）；
7. 全部 step accepted 且无 ready/claimed → `finalize_plan`。

失败如实：Provider 失败、取消、证据不足分别落 `failed`/`cancelled`/`inconclusive`，不会把
"执行结束"当成"计划完成"。
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from yanxu_harness.context.step_assembler import (
    StepContextAssembler,
    StepMaterialResolution,
    StepMaterialResolutionRequest,
    StepMaterialSourceVersion,
)
from yanxu_harness.context.step_context import (
    StepContextRefused,
    StepMaterialKind,
    StepMaterialRef,
    StepMaterialSource,
    StepMaterialValidity,
)
from yanxu_harness.plans.acceptance import (
    AcceptanceCoordinator,
    AcceptanceResult,
    EvidenceSnapshot,
    VerificationDecision,
    VerifierRegistry,
)
from yanxu_harness.plans.types import PlanRefused, PlanStatus, PlanStepCandidate

from .execution_binding import make_dispatch_guard
from .plan_dispatch import _binding_request, claim_ready_step
from .step_execution import run_step_with_manifest
from .step_run import complete_task

__all__ = [
    "ApprovedPlanExecutor",
    "PlanStepExecutionUnavailable",
    "PlanStepOutcome",
    "install_plan_step_verifiers",
]


class PlanStepExecutionUnavailable(PlanRefused):
    """拿不到共享执行槽：这一步必须等待/显式拒绝，不能无产品回合执行。

    R-HUP-01：普通 Agent / Story Job / Plan 共用同一个执行容量。计划步骤的产品回合
    （`agent_v2_attempts` 的 running 租约）既是审批/checkpoint 的载体，也是这份准入的
    持久证据；没抢到就到此为止，零 Provider、零工具、不建 binding。
    """

    def __init__(self, detail: str = "") -> None:
        super().__init__("execution_slot_unavailable", detail or "execution_slot_unavailable")

#: 已提交、不会再被一次恢复改写的 run 终态。`suspended` **不在**其中：它正是恢复/收敛
#: 要处理的状态，恢复失败时不能用它冒充"这一笔已经定案"。
_COMMITTED_RUN_STATES = frozenset(
    {"completed", "failed", "cancelled", "rejected", "usage_limited"}
)


#: 内置的只读验收判据：这一步**确实产出了可读候选**（完成 + 有正文/产物摘要），
#: 不是文学质量认证。需要 AI 审校时按计划另开一个受预算步骤。
CANDIDATE_VERIFIER_ID = "plan.candidate_present"
CANDIDATE_VERIFIER_VERSION = "1"

#: 作者在步骤上声明的**可拒绝**判据：候选正文至少 N 字。这是 retry 的生产入口之一：
#: 第一次产出太短 → 正式 rejected（binding 可重试），不是系统把失败/取消伪装成拒绝。
MIN_CHARS_VERIFIER_ID = "plan.candidate_min_chars"
MIN_CHARS_VERIFIER_VERSION = "1"


def install_plan_step_verifiers(verifiers: VerifierRegistry) -> None:
    """注册宿主自带的只读 verifier；重复注册同版本直接返回。"""

    async def candidate_present(criterion: Any, evidence: EvidenceSnapshot) -> VerificationDecision:
        payload = dict(evidence.payload or {})
        if payload.get("run_status") != "completed":
            return VerificationDecision(AcceptanceResult.REJECTED, "run_not_completed")
        if not (payload.get("final_text_digest") or payload.get("artifact_id")):
            return VerificationDecision(AcceptanceResult.INCONCLUSIVE, "candidate_missing")
        return VerificationDecision(AcceptanceResult.ACCEPTED, "candidate_present")

    async def candidate_min_chars(criterion: Any, evidence: EvidenceSnapshot) -> VerificationDecision:
        payload = dict(evidence.payload or {})
        if payload.get("run_status") != "completed":
            return VerificationDecision(AcceptanceResult.REJECTED, "run_not_completed")
        try:
            minimum = int(dict(getattr(criterion, "config", {}) or {}).get("min_chars") or 1)
        except (TypeError, ValueError):
            return VerificationDecision(AcceptanceResult.INCONCLUSIVE, "invalid_criterion_config")
        characters = int(payload.get("final_text_chars") or 0)
        if characters >= minimum:
            return VerificationDecision(AcceptanceResult.ACCEPTED, "candidate_long_enough")
        return VerificationDecision(AcceptanceResult.REJECTED, "candidate_too_short")

    for verifier_id, version, verifier in (
        (CANDIDATE_VERIFIER_ID, CANDIDATE_VERIFIER_VERSION, candidate_present),
        (MIN_CHARS_VERIFIER_ID, MIN_CHARS_VERIFIER_VERSION, candidate_min_chars),
    ):
        try:
            verifiers.register(verifier_id, version, verifier)
        except Exception:  # noqa: BLE001 - 已注册同版本时保持第一份
            pass


@dataclass(frozen=True)
class PlanStepOutcome:
    step_id: str
    task_id: str
    binding_id: str
    run_id: str
    run_status: str
    acceptance: str
    artifact_id: str = ""
    detail: str = ""

    def to_dto(self) -> Mapping[str, Any]:
        return {
            "step_id": self.step_id,
            "task_id": self.task_id,
            "binding_id": self.binding_id,
            "run_id": self.run_id,
            "run_status": self.run_status,
            "acceptance": self.acceptance,
            "artifact_id": self.artifact_id,
            "detail": self.detail,
        }


class _InstructionResolver:
    """把"本步要做什么"作为 manifest 材料交给 assembler，而不是绕过 manifest 拼字符串。

    这样模型的完整输入仍然只有一处来源（manifest 渲染），required 放不下时同样在派发前拒绝。
    """

    def __init__(self, inner: Any, instructions: Mapping[str, str]) -> None:
        self._inner = inner
        self._instructions = dict(instructions)

    async def resolve(self, request: StepMaterialResolutionRequest) -> StepMaterialResolution:
        if not request.source_id.startswith("step:"):
            return await self._inner.resolve(request)
        step_id = request.source_id.split(":", 1)[1]
        content = self._instructions.get(step_id, "")
        if not content:
            raise StepContextRefused(
                "material_unavailable",
                f"no instruction for step {step_id!r}",
                required_count=1,
                limit=1,
            )
        digest = "sha256:" + hashlib.sha256(content.encode("utf-8")).hexdigest()
        material = StepMaterialRef(
            namespace=request.namespace,
            scope=request.scope,
            source=request.source,
            kind=request.kind,
            source_id=request.source_id,
            source_version=request.source_version,
            source_digest=digest,
            authorization_ref=request.authorization_ref or f"author:{request.namespace}",
            content=content,
            required=request.required,
            validity=StepMaterialValidity.CURRENT,
            valid_until=None,
        )
        evidence = StepMaterialSourceVersion(
            namespace=request.namespace,
            scope=request.scope,
            source=request.source,
            kind=request.kind,
            source_id=request.source_id,
            source_version=request.source_version,
            source_digest=digest,
            reference_digest=request.reference_digest,
            authorization_ref=request.authorization_ref or f"author:{request.namespace}",
            validity=StepMaterialValidity.CURRENT,
            authorized=True,
        )
        return StepMaterialResolution(material=material, source_version=evidence)

    async def recheck(
        self,
        request: StepMaterialResolutionRequest,
        resolution: StepMaterialResolution,
    ) -> StepMaterialSourceVersion:
        if request.source_id.startswith("step:"):
            return resolution.source_version
        return await self._inner.recheck(request, resolution)


class ApprovedPlanExecutor:
    """一个已批准 Plan 的有界执行驱动；同一 Plan 同时只跑一份（由宿主任务槽保证）。"""

    def __init__(
        self,
        *,
        store: Any,
        namespace: str,
        principal: str,
        holder: str,
        material_resolver: Any,
        manifest_log: Any,
        binding_resolver: Any,
        deployment_facts: Callable[[], Any],
        deployment_fingerprint: str,
        deployed_open: Callable[[], bool],
        step_runner_factory: Callable[..., Any],
        evidence_reader: Callable[..., Any],
        artifact_writer: Callable[..., Mapping[str, Any]] | None = None,
        budget_factory: Callable[..., Any] | None = None,
        verifiers: VerifierRegistry | None = None,
        max_steps: int = 8,
        cancellation_token: Any = None,
        clock: Callable[[], float] = time.time,
        notify: Callable[..., Any] | None = None,
        planstep: Any = None,
    ) -> None:
        self._store = store
        self._namespace = namespace
        self._principal = principal
        self._holder = holder
        self._material_resolver = material_resolver
        self._manifest_log = manifest_log
        self._binding_resolver = binding_resolver
        self._deployment_facts = deployment_facts
        self._deployment_fingerprint = deployment_fingerprint
        self._deployed_open = deployed_open
        self._step_runner_factory = step_runner_factory
        self._artifact_writer = artifact_writer
        self._budget_factory = budget_factory
        self._max_steps = max(1, int(max_steps))
        self._token = cancellation_token
        self._clock = clock
        self._notify = notify
        # AC20：planstep 产品回合的生命周期（建/挂起/关闭）由宿主服务提供；
        # 没有它时保持旧行为（无产品回合，步骤仍按原方式执行）。
        self._planstep = planstep

        registry = verifiers if verifiers is not None else VerifierRegistry()
        install_plan_step_verifiers(registry)
        self._acceptance = AcceptanceCoordinator(store, evidence_reader, registry)

    # -- 读 ---------------------------------------------------------------------

    async def _snapshot(self, plan_id: str) -> Any:
        snapshot = await self._store.read_plan(self._namespace, plan_id)
        if snapshot is None:
            raise PlanRefused("unknown_plan", f"no plan {plan_id!r} in {self._namespace}")
        return snapshot

    async def _material_requests(self, step: Any) -> list[StepMaterialResolutionRequest]:
        requests = [
            StepMaterialResolutionRequest(
                namespace=self._namespace,
                scope=self._namespace,
                source=StepMaterialSource.HOST,
                kind=StepMaterialKind.STEP_GOAL,
                source_id=f"step:{step.step_id}",
                source_version="1",
                required=True,
            )
        ]
        for reference in (*getattr(step, "input_refs", ()), *getattr(step, "required_context_refs", ())):
            owner_kind = str(getattr(reference, "owner_kind", "") or "resource")
            owner_id = str(getattr(reference, "owner_id", "") or "")
            source_id = f"{owner_kind}:{owner_id}" if owner_kind else owner_id
            requests.append(
                StepMaterialResolutionRequest(
                    namespace=self._namespace,
                    scope=self._namespace,
                    source=StepMaterialSource.HOST,
                    kind=StepMaterialKind.HOST_FACT,
                    source_id=source_id,
                    source_version=str(getattr(reference, "version", "") or "1"),
                    required=True,
                    reference=reference,
                    reference_digest=str(getattr(reference, "digest", "") or ""),
                )
            )
        return requests

    # -- 执行 -------------------------------------------------------------------

    def _require_active_approval(self, snapshot: Any) -> None:
        """控制事实层面：撤销/过期/摘要不符 → 不再派发（每一步之前都重验）。"""

        from ..agent_plan_service import active_approval

        if active_approval(snapshot, now_ms=int(self._clock() * 1000)) is None:
            raise PlanRefused("plan_not_approved", "this revision has no active approval")

    async def _converge_admitted_failure(
        self,
        *,
        planstep: dict[str, Any] | None,
        binding: Any | None,
        task: Any | None,
        exc: BaseException,
    ) -> None:
        """收敛一次"已准入但没成功结算"的步骤，释放产品回合占用的执行容量（R-HUP-R1）。

        起点的判据是**产品回合的 running 租约**（`PlanStepExecutionUnavailable` 之前
        根本不会走到这里）。任何装配/checkpoint/上下文/manifest/harness/提交/取消异常
        都必须把这个租约收掉，否则 1800s 的租约会让整个共享执行池在这个计划上冻结。

        写法是"留下事实 + 释放容量"：产品回合落终态，Run 落 failed/cancelled/unknown
        （已提交 completed 的 run 不动，交给 `recover()` 收结算），Task 落失败。
        不吞原异常，不把可能已发生的副作用说成成功，也不替作者重发。
        """

        cancelled = isinstance(exc, asyncio.CancelledError)
        run = None
        if binding is not None:
            try:
                run = await self._store.load_run(binding.run_id)
            except Exception:  # noqa: BLE001 - 读不到 run 不阻止释放槽位
                run = None
        previous_state = dict(run.state or {}) if run is not None else {}
        run_status = str(previous_state.get("status") or "")
        if run_status == "completed":
            turn_status = "succeeded"
        elif cancelled or run_status == "cancelled":
            turn_status = "cancelled"
        else:
            turn_status = "failed"
        code = "planstep_cancelled" if turn_status == "cancelled" else "planstep_failed"
        if planstep and self._planstep is not None and hasattr(
            self._planstep, "close_planstep_turn"
        ):
            try:
                self._planstep.close_planstep_turn(
                    self._namespace,
                    str(planstep["turn_id"]),
                    status=turn_status,
                    error_code=code,
                    error_message=str(exc)[:500],
                )
            except Exception:  # noqa: BLE001 - 释放容量优先，原异常继续上抛
                pass
        if binding is None:
            return
        if run_status == "completed":
            # Run 已经提交：产物/Task/验收由 `recover()` 按已提交事实收尾，不能在这里
            # 把一条已完成的 run 改写成失败。
            return
        if run_status not in _COMMITTED_RUN_STATES:
            failed_state = {
                **previous_state,
                "run_id": str(binding.run_id),
                "namespace": self._namespace,
                "session_id": str(
                    getattr(task, "session_id", "")
                    or previous_state.get("session_id")
                    or ""
                ),
                "status": "cancelled" if turn_status == "cancelled" else "failed",
                "error_code": code,
                "detail": str(exc)[:500],
                "final_text_digest": "",
                "final_text_chars": 0,
                "final_text": "",
                "unresolved_operations": [],
            }
            failed_state.pop("pending_interaction", None)
            try:
                await self._store.save_run(
                    binding.run_id,
                    failed_state,
                    expected_version=int(run.version) if run is not None else None,
                )
            except Exception:  # noqa: BLE001 - run 写失败不阻止 close task / 释放槽
                pass
        try:
            await self._close_task(
                binding.task_id, "cancelled" if turn_status == "cancelled" else "failed"
            )
        except Exception:  # noqa: BLE001 - Task 已终态或写失败：槽位仍由 close turn 释放
            pass

    async def _run_step(self, candidate: Any) -> PlanStepOutcome:
        snapshot = await self._snapshot(candidate.plan_id)
        if snapshot.record.status not in {PlanStatus.APPROVED, PlanStatus.EXECUTING}:
            raise PlanRefused("plan_not_approved", f"plan status {snapshot.record.status.value} cannot execute")
        self._require_active_approval(snapshot)
        step = next(
            (item for item in snapshot.definition.steps if item.step_id == candidate.step_id), None
        )
        if step is None:
            raise PlanRefused("unknown_reference", f"unknown step {candidate.step_id!r}")

        # R-HUP-01：先取得共享执行准入（产品回合的 running 租约），再 claim 步骤。
        # 没有槽位时这一步不派发、不建 binding，计划保持可重试的 ready 状态；绝不能
        # 退回“无产品回合”的执行路径。
        planstep: dict[str, Any] | None = None
        if self._planstep is not None and hasattr(self._planstep, "begin_planstep_turn"):
            try:
                planstep = self._planstep.begin_planstep_turn(
                    self._namespace,
                    str(snapshot.definition.session_id),
                    plan_id=candidate.plan_id,
                    revision=int(candidate.revision),
                    step_id=candidate.step_id,
                    instruction=str(getattr(step, "instruction", "") or ""),
                )
            except PlanStepExecutionUnavailable as exc:
                # 作者需要看到“已批准但在等执行槽”，否则界面看起来像卡住了。
                await self._notify_plan(candidate.plan_id, "step_deferred")
                return PlanStepOutcome(
                    step_id=candidate.step_id,
                    task_id="",
                    binding_id="",
                    run_id="",
                    run_status="deferred",
                    acceptance="inconclusive",
                    detail=str(exc)[:500],
                )

        binding: Any | None = None
        task: Any | None = None
        try:
            resolved_bindings: list[Any] = []
            claim = await claim_ready_step(
                self._store,
                namespace=self._namespace,
                plan_id=candidate.plan_id,
                step_id=candidate.step_id,
                principal=self._principal,
                holder=self._holder,
                request_id=f"claim:{candidate.plan_id}:{candidate.step_id}:{candidate.revision}",
                resolver=self._binding_resolver,
                resolved_out=resolved_bindings,
            )
            binding = claim.binding
            task = await self._store.read_task(binding.task_id)
            if task is None:
                raise PlanRefused("unknown_reference", f"no task {binding.task_id}")
            if planstep and self._planstep is not None and hasattr(
                self._planstep, "attach_planstep_binding"
            ):
                self._planstep.attach_planstep_binding(
                    self._namespace, str(planstep["turn_id"]), binding=binding, task=task
                )
            guard = make_dispatch_guard(
                resolved_bindings[0],
                facts_for=self._deployment_facts,
                deployment_fingerprint=self._deployment_fingerprint,
                deployed_open=self._deployed_open,
            )
            meter = None
            if self._budget_factory is not None:
                maybe_meter = self._budget_factory(
                    task=task, plan_id=candidate.plan_id, run_id=binding.run_id
                )
                meter = await maybe_meter if hasattr(maybe_meter, "__await__") else maybe_meter
            runner = self._step_runner_factory(
                binding=binding,
                task=task,
                guard=guard,
                meter=meter,
                namespace=self._namespace,
                turn_id=str((planstep or {}).get("turn_id") or ""),
                attempt_id=str((planstep or {}).get("attempt_id") or ""),
            )
            assembler = StepContextAssembler(
                self._store,
                resolver=_InstructionResolver(
                    self._material_resolver,
                    {item.step_id: item.instruction for item in snapshot.definition.steps},
                ),
            )
            assemble_kwargs = dict(
                namespace=self._namespace,
                plan_id=candidate.plan_id,
                step_id=candidate.step_id,
                binding_id=binding.binding_id,
                scope=self._namespace,
                additional_sources=await self._material_requests(step),
                predecessor_steps=tuple(getattr(step, "depends_on", ()) or ()),
            )
            manifest, state = await run_step_with_manifest(
                self._store,
                assembler=assembler,
                manifest_log=self._manifest_log,
                binding=binding,
                session_id=task.session_id,
                step_runner=runner,
                assemble_kwargs=assemble_kwargs,
                cancellation_token=self._token,
            )
            if planstep:
                state = {**state, "planstep_turn_id": str(planstep["turn_id"])}
                persisted_pending = getattr(runner, "persisted_pending", None)
                if persisted_pending:
                    state["pending_interaction"] = dict(persisted_pending)
                state["run_version"] = await self._store.save_run(
                    binding.run_id, state, expected_version=int(state.get("run_version") or 0)
                )
            return await self._finish_step(
                binding=binding,
                task=task,
                step=step,
                state=state,
                manifest_digest=str(getattr(manifest, "digest", "") or ""),
            )
        except BaseException as exc:
            # R-HUP-R1：从成功准入到最终结算的任何退出路径（claim/装配/checkpoint/
            # manifest/harness/提交/取消）都收敛产品回合、Task 与 run 事实，释放共享
            # 执行槽；原异常继续上抛，不伪成功、不退款、不自动重发未知效果。
            await self._converge_admitted_failure(
                planstep=planstep, binding=binding, task=task, exc=exc
            )
            raise

    async def _finish_step(
        self,
        *,
        binding: Any,
        task: Any,
        step: Any,
        state: dict[str, Any],
        manifest_digest: str = "",
    ) -> PlanStepOutcome:
        """Run 已提交之后的事实落盘：产物 → Task 终态 → 只读验收。

        这个函数**幂等**：恢复进程读到同一条已提交 run 时可以再调一次，
        产物按 binding 去重、Task 已终态原样返回、验收按控制库的请求身份去重。
        """

        run_status = str(state.get("status") or "")
        detail = str(state.get("detail") or state.get("error_code") or "")
        artifact_id = str(state.get("artifact_id") or "")
        final_text = str(state.get("final_text") or "")
        if (
            not artifact_id
            and run_status == "completed"
            and final_text.strip()
            and self._artifact_writer is not None
        ):
            written = self._artifact_writer(
                session_id=task.session_id,
                plan_id=binding.plan_id,
                step_id=binding.step_id,
                binding_id=binding.binding_id,
                run_id=binding.run_id,
                content=final_text,
                title=f"{getattr(step, 'title', binding.step_id)}（待审）",
                source_manifest={
                    "plan_id": binding.plan_id,
                    "revision": binding.revision,
                    "step_id": binding.step_id,
                    "binding_id": binding.binding_id,
                    "rendered_prompt_digest": state.get("rendered_prompt_digest", ""),
                    "manifest_digest": manifest_digest,
                },
            )
            artifact_id = str(written.get("artifact_id") or "")
            if artifact_id:
                persisted = dict(state)
                persisted["artifact_id"] = artifact_id
                version = await self._store.save_run(
                    binding.run_id, persisted, expected_version=int(state.get("run_version") or 0)
                )
                state = {**persisted, "run_version": version}

        # Task 的终态与 run 的事实分开写：失败/取消/挂起也必须落到 Task 上，
        # 否则恢复与验收会把"没跑完"当成"还在跑"。
        if run_status == "completed":
            await complete_task(self._store, binding.task_id, reason="work_completed")
        else:
            await self._close_task(binding.task_id, run_status)

        acceptance = "not_evaluated"
        # 只在 run 完成时自动评验收。失败/取消/挂起不自动落 rejected：包的验收门要求
        # 绑定的 Task 已 completed，失败步骤的“可重试”来自作者对已完成步骤的明确拒绝
        # （`AgentPlanService.reject_step`），不是系统替作者判失败。
        if run_status == "completed":
            try:
                records = await self._acceptance.accept_step(
                    self._namespace,
                    binding.plan_id,
                    binding.step_id,
                    request_id=f"accept:{binding.binding_id}",
                    principal=self._principal,
                )
                results = {
                    str(getattr(getattr(item, "result", ""), "value", getattr(item, "result", "")))
                    for item in records
                }
                if results == {"accepted"}:
                    acceptance = "accepted"
                elif "rejected" in results:
                    acceptance = "rejected"
                else:
                    acceptance = "inconclusive"
            except PlanRefused as exc:
                acceptance = "inconclusive"
                detail = f"{exc.reason_code}: {exc}"
            except Exception as exc:  # noqa: BLE001 - 验收读失败是"判不动"，不是业务拒绝
                acceptance = "inconclusive"
                detail = f"acceptance_error: {type(exc).__name__}"
        else:
            acceptance = "inconclusive"

        if self._notify is not None:
            try:
                snapshot = await self._snapshot(binding.plan_id)
                self._notify(
                    task.session_id,
                    binding.plan_id,
                    snapshot.record.current_revision,
                    snapshot.record.control_version,
                    "step_settled",
                )
            except Exception:  # noqa: BLE001 - 通知失败不改写已提交的步骤事实
                pass

        if (
            self._planstep is not None
            and str(state.get("planstep_turn_id") or "")
            and run_status != "suspended"
            and hasattr(self._planstep, "close_planstep_turn")
        ):
            close_status = (
                "succeeded"
                if run_status == "completed"
                else "cancelled"
                if run_status == "cancelled"
                else "failed"
            )
            self._planstep.close_planstep_turn(
                self._namespace,
                str(state["planstep_turn_id"]),
                status=close_status,
                text=final_text,
                error_code=str(state.get("error_code") or ""),
                error_message=detail,
            )

        return PlanStepOutcome(
            step_id=binding.step_id,
            task_id=binding.task_id,
            binding_id=binding.binding_id,
            run_id=binding.run_id,
            run_status=run_status,
            acceptance=acceptance,
            artifact_id=artifact_id,
            detail=detail,
        )

    async def resume_suspended(self, plan_id: str) -> list[PlanStepOutcome]:
        """批准之后恢复一个挂起的步骤：同一 checkpoint 续跑，不重新派发批次。"""

        if self._planstep is None or not hasattr(
            self._planstep, "planstep_interactions_resolved"
        ):
            return []
        snapshot = await self._snapshot(plan_id)
        if snapshot.record.status not in {PlanStatus.EXECUTING, PlanStatus.PAUSED}:
            return []
        bindings = await self._store.read_plan_bindings(
            self._namespace, plan_id, snapshot.record.current_revision
        )
        steps = {item.step_id: item for item in snapshot.definition.steps}
        outcomes: list[PlanStepOutcome] = []
        for binding in bindings:
            if str(getattr(binding, "binding_status", "")) in {"accepted", "rejected"}:
                continue
            run = await self._store.load_run(binding.run_id)
            if run is None:
                continue
            state = dict(run.state or {})
            turn_id = str(state.get("planstep_turn_id") or "")
            if str(state.get("status") or "") != "suspended" or not turn_id:
                continue
            if not self._planstep.planstep_interactions_resolved(self._namespace, turn_id):
                continue
            step = steps.get(binding.step_id)
            if step is None:
                continue
            candidate = PlanStepCandidate(
                namespace=self._namespace,
                plan_id=plan_id,
                revision=int(snapshot.record.current_revision),
                step_id=binding.step_id,
                priority=0,
                ready_since=self._clock(),
                control_version=int(snapshot.record.control_version),
                definition_digest=str(snapshot.record.definition_digest),
            )
            request = _binding_request(snapshot.definition, candidate, principal=self._principal)
            resolved_binding = await self._binding_resolver.resolve(request)
            claim = await self._store.claim_plan_step_with_execution_binding(
                candidate,
                binding_request=request,
                resolved_binding=resolved_binding,
                expected_control_version=candidate.control_version,
                # 与第一次 claim 相同的请求身份：包要求既有 binding 的 request/digest 一致。
                request_id=f"claim:{plan_id}:{binding.step_id}:{candidate.revision}",
                principal=self._principal,
                holder=self._holder,
                ttl_seconds=120.0,
            )
            task = await self._store.read_task(claim.binding.task_id)
            if task is None:
                continue
            guard = make_dispatch_guard(
                resolved_binding,
                facts_for=self._deployment_facts,
                deployment_fingerprint=self._deployment_fingerprint,
                deployed_open=self._deployed_open,
            )
            meter = None
            if self._budget_factory is not None:
                maybe_meter = self._budget_factory(
                    task=task, plan_id=plan_id, run_id=claim.binding.run_id
                )
                meter = (
                    await maybe_meter if hasattr(maybe_meter, "__await__") else maybe_meter
                )
            runner = self._step_runner_factory(
                binding=claim.binding,
                task=task,
                guard=guard,
                meter=meter,
                namespace=self._namespace,
                turn_id=turn_id,
                attempt_id=(
                    str(self._planstep.planstep_attempt_id(self._namespace, turn_id))
                    if hasattr(self._planstep, "planstep_attempt_id")
                    else ""
                ),
            )
            resume_runner = getattr(runner, "resume", runner)
            # R-HUP-02/R1：批准后是新 attempt（旧 lease 已释放），恢复前必须重新占槽；
            # 拿不到就显式 deferred，绝不带着失效租约续跑或写第二次挂起。
            admitted = False
            try:
                if self._planstep is not None and hasattr(
                    self._planstep, "admit_planstep_resume"
                ):
                    try:
                        self._planstep.admit_planstep_resume(self._namespace, turn_id)
                        admitted = True
                    except PlanStepExecutionUnavailable as exc:
                        await self._notify_plan(plan_id, "step_deferred")
                        outcomes.append(
                            PlanStepOutcome(
                                step_id=claim.binding.step_id,
                                task_id=claim.binding.task_id,
                                binding_id=claim.binding.binding_id,
                                run_id=claim.binding.run_id,
                                run_status="deferred",
                                acceptance="inconclusive",
                                detail=str(exc)[:500],
                            )
                        )
                        break
                assembler = StepContextAssembler(
                    self._store,
                    resolver=_InstructionResolver(
                        self._material_resolver,
                        {item.step_id: item.instruction for item in snapshot.definition.steps},
                    ),
                )
                assemble_kwargs = dict(
                    namespace=self._namespace,
                    plan_id=plan_id,
                    step_id=claim.binding.step_id,
                    binding_id=claim.binding.binding_id,
                    scope=self._namespace,
                    additional_sources=await self._material_requests(step),
                    predecessor_steps=tuple(getattr(step, "depends_on", ()) or ()),
                )
                logged = self._manifest_log.read(claim.binding.binding_id)
                expected_digest = (
                    str(logged[0].get("manifest_digest") or "") if logged else None
                )
                # StepContextManifest.digest hashes created_at; reuse the baseline
                # assembly timestamp so unchanged resumes produce the exact same digest.
                if logged and logged[0].get("created_at") is not None:
                    assemble_kwargs["now"] = float(logged[0]["created_at"])
                manifest, resumed_state = await run_step_with_manifest(
                    self._store,
                    assembler=assembler,
                    manifest_log=self._manifest_log,
                    binding=claim.binding,
                    session_id=str(task.session_id),
                    step_runner=resume_runner,
                    assemble_kwargs=assemble_kwargs,
                    cancellation_token=self._token,
                    expected_run_version=int(run.version),
                    expected_manifest_digest=expected_digest or None,
                )
                resumed_state = {**resumed_state, "planstep_turn_id": turn_id}
                persisted_pending = getattr(runner, "persisted_pending", None)
                if persisted_pending:
                    resumed_state["pending_interaction"] = dict(persisted_pending)
                resumed_state["run_version"] = await self._store.save_run(
                    claim.binding.run_id,
                    resumed_state,
                    expected_version=int(resumed_state.get("run_version") or 0),
                )
                outcomes.append(
                    await self._finish_step(
                        binding=claim.binding,
                        task=task,
                        step=step,
                        state=resumed_state,
                        manifest_digest=str(manifest.digest),
                    )
                )
            except BaseException as exc:
                # R-HUP-R1：准入成功之后的任何退出路径都必须收掉产品 attempt/turn，
                # 否则 1800s 租约会把共享执行池冻结；原异常继续上抛。
                if admitted:
                    await self._converge_admitted_failure(
                        planstep={"turn_id": turn_id},
                        binding=claim.binding,
                        task=task,
                        exc=exc,
                    )
                raise
        return outcomes

    async def recover(self, plan_id: str) -> list[PlanStepOutcome]:
        """从生产事实收敛"Run 已提交、Task/产物/验收未写"的窗口。

        恢复只读已提交的 run 快照；**没有** run 或 run 未终态的绑定保持原样（unknown），
        绝不因为重启就重新派发一次模型请求。
        """

        snapshot = await self._snapshot(plan_id)
        bindings = await self._store.read_plan_bindings(
            self._namespace, plan_id, snapshot.record.current_revision
        )
        steps = {item.step_id: item for item in snapshot.definition.steps}
        recovered: list[PlanStepOutcome] = []
        for binding in bindings:
            # 已经定论的 binding 不再重放：accepted 是完成，rejected 是**等作者决定**
            # （retry 会准入新的 binding）。把 rejected 当"未完成"会每轮重跑旧 run 的
            # 验收并让计划停在原地，新 binding 永远轮不到。
            if str(getattr(binding, "binding_status", "")) in {"accepted", "rejected"}:
                continue
            run = await self._store.load_run(binding.run_id)
            if run is None:
                continue
            state = dict(run.state or {})
            if str(state.get("status") or "") not in {
                "completed",
                "failed",
                "cancelled",
                "rejected",
                "suspended",
                "usage_limited",
            }:
                continue
            task = await self._store.read_task(binding.task_id)
            if task is None:
                continue
            outcome = await self._finish_step(
                binding=binding,
                task=task,
                step=steps.get(binding.step_id),
                state={**state, "run_version": run.version},
            )
            recovered.append(outcome)
        return recovered

    async def _close_task(self, task_id: str, run_status: str) -> None:
        from yanxu_harness.tasks.types import TaskStatus

        task = await self._store.read_task(task_id)
        if task is None or task.is_terminal:
            return
        # 包的 Task 状态机只接受固定 reason（running->failed 只认 work_failed，
        # running->cancelled 只认 cancellation_settled…）。用错 reason 会被
        # ContractError 拒绝，而这里的 try 会把它吞掉，Task 就永远停在 running。
        target = {
            "failed": (TaskStatus.FAILED, "work_failed"),
            "cancelled": (TaskStatus.CANCELLED, "cancellation_settled"),
            "rejected": (TaskStatus.FAILED, "work_failed"),
            "suspended": (TaskStatus.WAITING, "awaiting_external_fact"),
            "usage_limited": (TaskStatus.USAGE_LIMITED, "budget_exhausted"),
        }.get(run_status)
        if target is None:
            return
        status, reason = target
        try:
            await self._store.save_task(task.transition(status, reason=reason, at=self._clock()))
        except Exception:  # noqa: BLE001 - 终态竞争：另一个恢复者已经写过了
            return

    async def run(self, plan_id: str) -> list[PlanStepOutcome]:
        """有界推进 ready 步骤；返回**实际执行**的步骤事实。

        一旦某一步没有 accepted（失败/证据不足/取消/预算拒绝），驱动就停在原地：
        既不把后续依赖步骤当 ready 继续派发，也不替作者重试。
        """

        snapshot = await self._snapshot(plan_id)
        finished = {
            PlanStatus.COMPLETED,
            PlanStatus.FAILED,
            PlanStatus.CANCELLED,
            PlanStatus.PAUSED,
            PlanStatus.REPLANNING,
            PlanStatus.CANCELLING,
        }
        if snapshot.record.status is PlanStatus.CANCELLING:
            await self.finalize_cancellation_if_quiet(plan_id)
            return []
        if snapshot.record.status in finished:
            return []
        if snapshot.record.status not in {PlanStatus.APPROVED, PlanStatus.EXECUTING}:
            raise PlanRefused(
                "plan_not_approved",
                f"plan status {snapshot.record.status.value} cannot execute",
            )
        self._require_active_approval(snapshot)

        # 先收敛上一进程留下的"Run 已提交、结算未写"窗口，再推进新步骤。
        outcomes: list[PlanStepOutcome] = list(await self.recover(plan_id))
        blocked = [item for item in outcomes if item.acceptance != "accepted"]
        if blocked:
            return outcomes
        for _ in range(self._max_steps):
            page = await self._store.read_ready_steps(self._namespace, limit=64)
            candidate = next(
                (item for item in page.candidates if item.plan_id == plan_id), None
            )
            if candidate is None:
                break
            outcome = await self._run_step(candidate)
            outcomes.append(outcome)
            if outcome.acceptance != "accepted":
                break
            # 作者在步骤进行中请求取消：这一步结算后立即尝试收敛取消。
            latest = await self._snapshot(plan_id)
            if latest.record.status is PlanStatus.CANCELLING:
                await self.finalize_cancellation_if_quiet(plan_id)
                break
        # 取消可能是在最后一步结算之后才落库的（暂停→取消的常见顺序）：
        # 收尾时再读一次，静止就收敛，否则保持 cancelling 等下一次驱动。
        latest = await self._snapshot(plan_id)
        if latest.record.status is PlanStatus.CANCELLING:
            await self.finalize_cancellation_if_quiet(plan_id)
        return outcomes

    async def finalize_cancellation_if_quiet(self, plan_id: str) -> Any | None:
        """取消请求已持久化后，静止条件满足时把计划收敛成 `cancelled`。

        包要求 `finalize_plan_cancellation` 只在没有活动绑定/未知操作时调用；
        这里先读事实，读不懂就保持 `cancelling`，不假装已经取消。
        """

        snapshot = await self._snapshot(plan_id)
        if snapshot.record.status is not PlanStatus.CANCELLING:
            return None
        bindings = await self._store.read_plan_bindings(
            self._namespace, plan_id, snapshot.record.current_revision
        )
        from yanxu_harness.tasks.types import TaskStatus

        terminal_run = {"completed", "failed", "cancelled", "rejected", "usage_limited"}
        for binding in bindings:
            # 已经定论的 binding 不再重放：accepted 是完成，rejected 是**等作者决定**
            # （retry 会准入新的 binding）。把 rejected 当"未完成"会每轮重跑旧 run 的
            # 验收并让计划停在原地，新 binding 永远轮不到。
            if str(getattr(binding, "binding_status", "")) in {"accepted", "rejected"}:
                continue
            task = await self._store.read_task(binding.task_id)
            run = await self._store.load_run(binding.run_id)
            if task is None or run is None:
                # 没有 run 的绑定无法用静止证明结算；保持 cancelling，等待人工核对。
                return None
            run_state = dict(run.state or {})
            run_status = str(run_state.get("status") or "")
            # 取消时步骤正挂起在 planstep 审批（WAITING / suspended）：显式关闭等待回合、
            # 推进 Task 与 Run 到 cancelled 终态，避免 cancelling 永久死锁。
            if run_status == "suspended" and not task.is_terminal:
                planstep_turn_id = str(run_state.get("planstep_turn_id") or "")
                if (
                    planstep_turn_id
                    and self._planstep is not None
                    and hasattr(self._planstep, "close_planstep_turn")
                ):
                    try:
                        self._planstep.close_planstep_turn(
                            self._namespace,
                            planstep_turn_id,
                            status="cancelled",
                            error_code="plan_cancelled",
                            error_message="plan cancelled while awaiting approval",
                        )
                    except Exception:  # noqa: BLE001 - 收敛取消优先
                        pass
                now = self._clock()
                try:
                    if task.status in {
                        TaskStatus.WAITING,
                        TaskStatus.WAITING_MESSAGE,
                        TaskStatus.QUEUED,
                        TaskStatus.PAUSED,
                    }:
                        task = await self._store.save_task(
                            task.transition(
                                TaskStatus.CANCELLING,
                                reason="cancel_requested",
                                cancel_requested_at=now,
                                at=now,
                            )
                        )
                    if not task.is_terminal:
                        task = await self._store.save_task(
                            task.transition(
                                TaskStatus.CANCELLED,
                                reason="cancellation_settled",
                                at=now,
                            )
                        )
                except Exception:  # noqa: BLE001 - 终态竞争或非法迁移时保持 cancelling
                    return None
                cancelled_state = {
                    **run_state,
                    "run_id": str(binding.run_id),
                    "namespace": self._namespace,
                    "session_id": str(task.session_id),
                    "status": "cancelled",
                    "error_code": "plan_cancelled",
                }
                new_version = await self._store.save_run(
                    binding.run_id,
                    cancelled_state,
                    expected_version=int(run.version),
                )
                run_state = cancelled_state
                run_status = "cancelled"
                run_version = new_version
            else:
                run_version = int(run.version)
            if not task.is_terminal:
                return None
            if run_status not in terminal_run:
                return None
            # 取消落库后验收会被控制层拒绝，绑定可能仍是 admitted/awaiting_validation。
            # 包要求取消收尾前用静止证明结算这些绑定，否则 finalize 会被 active_binding 拒绝。
            from .step_run import settle_after_run

            try:
                await settle_after_run(
                    self._store,
                    binding,
                    run_id=binding.run_id,
                    run_state=run_state,
                    run_version=run_version,
                    expected_control_version=snapshot.record.control_version,
                    request_id=f"cancel-settle:{binding.binding_id}",
                    principal=self._principal,
                    task_status=task.status.value,
                )
            except PlanRefused:
                return None
            snapshot = await self._snapshot(plan_id)
            if snapshot.record.status is not PlanStatus.CANCELLING:
                return None
        try:
            record = await self._store.finalize_plan_cancellation(
                self._namespace,
                plan_id,
                expected_control_version=snapshot.record.control_version,
                request_id=f"finalize-cancel:{plan_id}:{snapshot.record.control_version}",
                principal=self._principal,
            )
        except PlanRefused:
            return None
        await self._notify_plan(plan_id, "plan_cancelled")
        return record

    async def _notify_plan(self, plan_id: str, event_type: str) -> None:
        if self._notify is None:
            return
        try:
            snapshot = await self._snapshot(plan_id)
            self._notify(
                snapshot.record.session_id,
                plan_id,
                snapshot.record.current_revision,
                snapshot.record.control_version,
                event_type,
            )
        except Exception:  # noqa: BLE001
            return

    async def finalize_if_complete(self, plan_id: str) -> Any | None:
        """所有步骤 accepted 且没有 ready/claimed 时才 finalize；否则原样返回 `None`。"""

        snapshot = await self._snapshot(plan_id)
        if snapshot.record.status not in {PlanStatus.APPROVED, PlanStatus.EXECUTING}:
            return None
        page = await self._store.read_ready_steps(self._namespace, limit=256)
        if any(item.plan_id == plan_id for item in page.candidates):
            return None
        bindings = await self._store.read_plan_bindings(
            self._namespace, plan_id, snapshot.record.current_revision
        )
        # retry 会为同一步留下旧的 rejected binding；定论按**这一步最新的** binding 算，
        # 否则任何一次合法 retry 都让计划永远 finalize 不了。
        latest_by_step: dict[str, Any] = {}
        for item in bindings:
            latest_by_step[str(item.step_id)] = item
        if len(latest_by_step) < len(snapshot.definition.steps):
            return None
        if any(
            str(getattr(item, "binding_status", "")) != "accepted"
            for item in latest_by_step.values()
        ):
            return None
        record = await self._store.finalize_plan(
            self._namespace,
            plan_id,
            expected_control_version=snapshot.record.control_version,
            request_id=f"finalize:{plan_id}:{snapshot.record.current_revision}",
            principal=self._principal,
        )
        await self._notify_plan(plan_id, "plan_finalized")
        return record


async def execute_approved_plan(executor: ApprovedPlanExecutor, plan_id: str) -> list[PlanStepOutcome]:
    resumed = await executor.resume_suspended(plan_id)
    outcomes = await executor.run(plan_id)
    await executor.finalize_if_complete(plan_id)
    return [*resumed, *outcomes]
