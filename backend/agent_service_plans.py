"""Plan drafting, execution envelopes, planstep turns, and suspension handling for AgentService."""

from __future__ import annotations

from .agent_core.cancellation import CancellationToken
from .agent_core.types import Model
from .agent_interaction_host import resolve_pending_decision
from .agent_runtime.history import core_history_json
from .agent_tools import AgentToolContext
from .agent_tools import AgentToolRegistry
from .ai import resolve_agent_endpoint
from collections.abc import Mapping
from pathlib import Path
from time import time
from typing import Any
import asyncio
import uuid
from . import agent_service as _service_host


class AgentPlanServiceMixin:
    """Plan drafting, execution envelopes, planstep turns, and suspension handling for AgentService."""
    async def build_plan_execution_envelope(self, project_id: str):
        """服务端为 Plan 盖章用的执行边界（与执行时同一批贡献算出的指纹）。"""

        from .agent_runtime.plan_service_runtime import build_plan_execution_wiring

        store = self._store(project_id)
        wiring = await build_plan_execution_wiring(
            story_store=store.story_store,
            notes_root=self.notes_root_provider(project_id),
            registry=self.registry_factory(),
            namespace=project_id,
        )
        try:
            return wiring.envelope
        finally:
            await wiring.aclose()

    async def run_plan(
        self,
        project_id: str,
        plan_id: str,
        *,
        max_steps: int = 8,
        cancellation_token: Any = None,
    ) -> list[Any]:
        """执行一个**已批准** Plan 的 ready 步骤；每一步都经 CoreHarness 与持久账本。

        这是产品入口（HTTP 批准后由 `AgentTaskHost` 调度，测试直接 await）。它不选模型：
        Provider/模型来自服务端配置快照；没有可用 Provider 时在 claim **之前**拒绝，
        不留下"已占额但从未派发"的半个 Task。
        """

        from .agent_control_store import AgentControlStore
        from .agent_runtime.plan_service_runtime import (
            build_plan_execution_wiring,
            build_plan_step_executor,
            run_plan_to_completion,
        )

        store = self._store(project_id)
        control = AgentControlStore(
            store.story_store, enable_orchestration=True, enable_typed_budgets=True
        )
        try:
            port = control.require_orchestration()
            snapshot = await port.read_plan(project_id, plan_id)
            if snapshot is None:
                raise KeyError(f"no plan {plan_id!r} in project {project_id!r}")
            settings = self._provider_snapshot(project_id)
            provider = str(settings.get("provider") or "")
            model_id = str(settings.get("model") or "")
            if self.stream_fn_factory is None:
                # 提前解析 = Provider 不可用在任何 claim 之前失败（失败要落在作者眼前，
                # 不是留下一个 running Task 等恢复）。
                resolve_agent_endpoint(store.story_store, settings)
            model = Model(
                id=model_id,
                provider=provider,
                context_window=settings.get("context_window"),
                max_output_tokens=settings.get("max_output_tokens"),
            )
            wiring = await build_plan_execution_wiring(
                story_store=store.story_store,
                notes_root=self.notes_root_provider(project_id),
                registry=self.registry_factory(),
                namespace=project_id,
            )
            try:
                executor = build_plan_step_executor(
                    service=self,
                    wiring=wiring,
                    store=store,
                    control_port=port,
                    settings=settings,
                    project_id=project_id,
                    plan_id=plan_id,
                    model=model,
                    provider=provider,
                    cancellation_token=cancellation_token,
                    max_steps=max_steps,
                )
                return await run_plan_to_completion(executor, plan_id)
            finally:
                await wiring.aclose()
        finally:
            control.close()

    def begin_planstep_turn(
        self,
        project_id: str,
        session_id: str,
        *,
        plan_id: str,
        revision: int,
        step_id: str,
        instruction: str,
    ) -> dict[str, Any]:
        """为一个 Plan 步骤先取得共享执行准入，再建 planstep 产品回合（AC20 / R-HUP-01）。

        准入与产品回合是同一件事：`agent_v2_attempts` 里那条 `running` 租约就是共享执行槽
        的持久证据，checkpoint / 具体工具审批 / 恢复也都挂在这条回合上。拿不到槽位时**显式
        拒绝**（`PlanStepExecutionUnavailable`），调用方必须等待/收敛，不能退回“无产品回合”
        的执行路径。
        """

        from .agent_runtime.plan_execution import PlanStepExecutionUnavailable

        store = self._store(project_id)
        settings = self._provider_snapshot(project_id)
        created = store.create_turn(
            session_id,
            request_id=f"planstep:{plan_id}:{step_id}:{uuid.uuid4().hex}",
            prompt=str(instruction or ""),
            context={
                "kind": "planstep",
                "plan_id": str(plan_id),
                "revision": int(revision),
                "step_id": str(step_id),
            },
            provider=str(settings.get("provider") or ""),
            model=str(settings.get("model") or ""),
            config=dict(settings),
        )
        turn_id = str(created.get("id") or "")
        attempt_id = str(created.get("current_attempt_id") or "")
        if not turn_id or not attempt_id:
            raise PlanStepExecutionUnavailable("the planstep product turn has no attempt")
        try:
            claimed = store.claim_attempt(
                attempt_id, worker_id=self.worker_id, lease_seconds=1800.0
            )
        except BaseException:
            # 准入异常也可能留下半条产品回合：收掉它，别让一个没有结算者的 turn 占着槽。
            try:
                store.close_planstep_turn(
                    turn_id,
                    status="failed",
                    error_code="planstep_admission_failed",
                    error_message="the product attempt could not be admitted",
                )
            except Exception:  # noqa: BLE001
                pass
            raise
        if claimed is None:
            try:
                store.drop_queued_turn(turn_id)
            except Exception:  # noqa: BLE001
                pass
            raise PlanStepExecutionUnavailable(
                "the shared execution slot is occupied; this plan step did not dispatch"
            )
        self._planstep_turns[(project_id, turn_id)] = {
            "attempt_id": attempt_id,
            "lease_token": str(claimed.get("lease_token") or ""),
            "run_id": str(created.get("run_id") or claimed.get("run_id") or ""),
        }
        return {"turn_id": turn_id, "attempt_id": attempt_id}

    def attach_planstep_binding(
        self,
        project_id: str,
        turn_id: str,
        *,
        binding: Any,
        task: Any,
    ) -> None:
        """把 claim 之后的 binding/task/run 身份补进已建好的产品回合。"""

        store = self._store(project_id)
        turn = store.get_turn(str(turn_id)) or {}
        context = dict(turn.get("context") or {})
        context.update(
            {
                "kind": "planstep",
                "plan_id": str(binding.plan_id),
                "revision": int(getattr(binding, "revision", context.get("revision") or 1)),
                "step_id": str(binding.step_id),
                "binding_id": str(binding.binding_id),
                "task_id": str(binding.task_id),
                "run_id": str(binding.run_id),
            }
        )
        store.update_turn(str(turn_id), context=context)
        meta = self._planstep_turns.get((project_id, str(turn_id)))
        if meta is not None:
            meta["run_id"] = str(binding.run_id)

    def admit_planstep_resume(self, project_id: str, turn_id: str) -> dict[str, Any]:
        """恢复一个 planstep 回合前重新取得共享执行准入（R-HUP-02）。

        批准会在 `resolve_interaction` 里生成一条新的 `queued` attempt；它从没占过槽。
        这里和首次执行用同一把尺子：拿不到槽位就显式拒绝，绝不带着已释放的旧 lease
        去写第二次挂起。
        """

        from .agent_runtime.plan_execution import PlanStepExecutionUnavailable

        store = self._store(project_id)
        turn = store.get_turn(str(turn_id)) or {}
        attempt_id = str(turn.get("current_attempt_id") or "")
        if not attempt_id:
            raise PlanStepExecutionUnavailable("the planstep turn has no current attempt")
        claimed = store.claim_attempt(
            attempt_id, worker_id=self.worker_id, lease_seconds=1800.0
        )
        if claimed is None:
            raise PlanStepExecutionUnavailable(
                "the shared execution slot is occupied; the planstep resume did not dispatch"
            )
        meta = self._planstep_turns.get((project_id, str(turn_id)))
        run_id = str(
            claimed.get("run_id")
            or (meta or {}).get("run_id")
            or (turn.get("context") or {}).get("run_id")
            or ""
        )
        self._planstep_turns[(project_id, str(turn_id))] = {
            "attempt_id": attempt_id,
            "lease_token": str(claimed.get("lease_token") or ""),
            "run_id": run_id,
        }
        return {"turn_id": str(turn_id), "attempt_id": attempt_id, "run_id": run_id}

    async def persist_planstep_suspension(
        self,
        project_id: str,
        *,
        turn_id: str,
        binding: Any,
        context: Any,
        registry: Any,
        outcome: Any,
    ) -> dict[str, Any] | None:
        """把挂起的步骤批次写成 planstep 回合的 pending/checkpoint（AC20 的审批入口）。"""

        state = self._planstep_turns.get((project_id, str(turn_id)))
        if state is None:
            return None
        pending = self._pending_with_previews(
            getattr(outcome, "pending", None), registry=registry, context=context
        )
        if pending is None:
            return None
        store = self._store(project_id)
        messages = list(getattr(outcome, "messages", ()) or ())
        checkpoint = self._core_checkpoint(
            registry=registry,
            context=context,
            # 用触发这次步骤的 run（context.run_id）而不是 CoreHarness 内部生成的 id：
            # exposure manifest 的 identity 校验比对的就是 context.run_id。
            run_id=str(context.run_id or state["run_id"]),
            messages=messages,
            pending=pending,
            exposure_manifest=getattr(outcome, "exposure_manifest", None),
        )
        persisted = store.persist_deferred_interaction(
            turn_id=str(turn_id),
            attempt_id=state["attempt_id"],
            pending=pending,
            result_history=core_history_json(messages),
            checkpoint=checkpoint,
            usage=dict(getattr(outcome, "usage", {}) or {}),
            worker_id=self.worker_id,
            lease_token=state["lease_token"],
        )
        state["lease_token"] = ""
        session_id = str(persisted.get("session_id") or context.session_id)
        for event in persisted.get("events") or []:
            self._publish(project_id, session_id, event)
        public_pending = persisted.get("pending_interaction")
        return dict(public_pending) if isinstance(public_pending, Mapping) else pending

    def planstep_attempt_id(self, project_id: str, turn_id: str) -> str:
        """planstep 回合当前的 attempt（恢复时 resolve_interaction 会生成新的）。"""

        turn = self._store(project_id).get_turn(str(turn_id)) or {}
        return str(turn.get("current_attempt_id") or "")

    def planstep_interactions_resolved(self, project_id: str, turn_id: str) -> bool:
        """planstep 回合里的每个 pending 交互是否都已由作者定论。"""

        try:
            items = self._store(project_id).list_interactions(str(turn_id))
        except Exception:  # noqa: BLE001
            return False
        return bool(items) and all(str(item.get("status")) == "resolved" for item in items)

    def close_planstep_turn(
        self,
        project_id: str,
        turn_id: str,
        *,
        status: str,
        text: str = "",
        error_code: str = "",
        error_message: str = "",
    ) -> None:
        self._planstep_turns.pop((project_id, str(turn_id)), None)
        try:
            self._store(project_id).close_planstep_turn(
                str(turn_id),
                status=status,
                text=text,
                error_code=error_code,
                error_message=error_message,
            )
        except Exception:  # noqa: BLE001 - 回合投影写失败不能回滚步骤事实
            return

    async def resolve_plan_step_interaction(
        self,
        project_id: str,
        plan_id: str,
        step_id: str,
        *,
        approved: bool,
        interaction_id: str | None = None,
        tool_call_id: str | None = None,
        reason: str = "",
        schedule: bool = True,
    ) -> dict[str, Any]:
        """作者对 Plan 步骤里的具体工具审批做决定：写交互事实并唤醒计划驱动。"""

        def _matches_interaction(candidate_turn: str) -> bool:
            try:
                candidate_items = store.list_interactions(candidate_turn)
            except Exception:  # noqa: BLE001
                return False
            if interaction_id or tool_call_id:
                return any(
                    (interaction_id and str(item.get("id")) == str(interaction_id))
                    or (tool_call_id and str(item.get("tool_call_id")) == str(tool_call_id))
                    for item in candidate_items
                )
            return any(str(item.get("status") or "") == "pending" for item in candidate_items)

        store = self._store(project_id)
        turn_id = ""
        fallback_turn_id = ""
        for (candidate_project, candidate_turn), meta in reversed(list(self._planstep_turns.items())):
            if candidate_project != project_id:
                continue
            turn = store.get_turn(candidate_turn) or {}
            context = turn.get("context") if isinstance(turn.get("context"), Mapping) else {}
            if (
                str(context.get("plan_id") or "") == str(plan_id)
                and str(context.get("step_id") or "") == str(step_id)
            ):
                if _matches_interaction(candidate_turn) or str(turn.get("status") or "") == "waiting_user":
                    turn_id = candidate_turn
                    break
                if not fallback_turn_id:
                    fallback_turn_id = candidate_turn
        if not turn_id:
            # 进程重启后内存映射为空：从计划 run 快照里的 planstep_turn_id 找回。
            # 优先最新且非终结（非 rejected/accepted）的 binding，避免命中历史已拒绝 binding。
            try:
                from .agent_control_store import AgentControlStore

                control = AgentControlStore(
                    store.story_store,
                    enable_orchestration=True,
                    enable_typed_budgets=True,
                )
                try:
                    port = control.require_orchestration()
                    bindings = [
                        b
                        for b in await port.read_plan_bindings(project_id, plan_id)
                        if str(b.step_id) == str(step_id)
                    ]
                    active_bindings = [
                        b
                        for b in reversed(bindings)
                        if str(getattr(b, "binding_status", "")) not in {"accepted", "rejected"}
                    ]
                    ordered_bindings = active_bindings + [
                        b
                        for b in reversed(bindings)
                        if b not in active_bindings
                    ]
                    first_existing = ""
                    first_existing_run = ""
                    for binding in ordered_bindings:
                        run = await port.load_run(str(binding.run_id))
                        candidate = str((run.state or {}).get("planstep_turn_id") or "") if run else ""
                        if not candidate:
                            continue
                        turn = store.get_turn(candidate)
                        if turn is None:
                            continue
                        if not first_existing:
                            first_existing = candidate
                            first_existing_run = str(binding.run_id)
                        run_status = str((run.state or {}).get("status") or "") if run else ""
                        if (
                            run_status == "suspended"
                            or str(turn.get("status") or "") == "waiting_user"
                            or _matches_interaction(candidate)
                        ):
                            turn_id = candidate
                            self._planstep_turns[(project_id, candidate)] = {
                                "attempt_id": "",
                                "lease_token": "",
                                "run_id": str(binding.run_id),
                            }
                            break
                    if not turn_id and first_existing:
                        turn_id = first_existing
                        self._planstep_turns[(project_id, first_existing)] = {
                            "attempt_id": "",
                            "lease_token": "",
                            "run_id": first_existing_run,
                        }
                finally:
                    control.close()
            except Exception:  # noqa: BLE001 - 找不到就是显式的 not found
                turn_id = fallback_turn_id
        if not turn_id:
            turn_id = fallback_turn_id
        if not turn_id:
            raise KeyError("plan step interaction not found")
        items = store.list_interactions(turn_id)
        target = next(
            (
                item
                for item in items
                if (interaction_id and str(item.get("id")) == str(interaction_id))
                or (tool_call_id and str(item.get("tool_call_id")) == str(tool_call_id))
            ),
            None,
        )
        if target is None:
            raise KeyError("plan step interaction not found")
        # 具体审批的决定必须带上 pending 项里的 preview/args 基线；否则恢复时会被判成
        # `approval_revalidation_required`，批准等于没批。
        resolution = resolve_pending_decision(
            items,
            pending_kind="approval",
            interaction_id=str(target.get("id") or ""),
            tool_call_id=str(target.get("tool_call_id") or ""),
            approved=bool(approved),
            answer=None,
            reason=str(reason or ""),
        )
        store.resolve_interaction(
            turn_id=turn_id,
            interaction_id=str(target.get("id") or ""),
            tool_call_id=str(resolution.tool_call_id or target.get("tool_call_id") or ""),
            version=int(target.get("version") or 0) or None,
            decision=resolution.decision,
        )
        if schedule:
            self.start_plan_execution(project_id, plan_id)
        return {"turn_id": turn_id, "interaction_id": str(target.get("id") or ""), "approved": bool(approved)}

    async def draft_plan(
        self,
        project_id: str,
        session_id: str,
        goal: str,
        *,
        title: str = "",
        max_steps: int = 8,
        cancellation_token: Any = None,
    ) -> dict[str, Any]:
        """HUP-08：用一次真实、受根预算约束的模型请求拟一份**候选**。

        模型只产出文本；结构校验、step id、依赖与验收预设都由服务端做。候选不落计划库，
        作者在界面里审阅/编辑后才提交。Provider 不可用或输出不合格都是显式失败。
        """

        from .agent_control_store import AgentControlStore
        from .agent_plan_draft import PlanDraftError, draft_prompt, parse_plan_draft
        from .agent_runtime.dispatch_metering import TypedDispatchMeter
        from .agent_runtime.runner import CoreHarness as _CoreHarness
        from yanxu_harness.tasks.budgets import BudgetLimit, BudgetOwnerRef, BudgetPolicySnapshot
        from yanxu_harness.tasks.types import TaskAdmission, TaskStatus

        store = self._store(project_id)
        if store.get_session(str(session_id)) is None:
            raise KeyError("agent session not found")
        settings = self._provider_snapshot(project_id)
        provider = str(settings.get("provider") or "")
        model_id = str(settings.get("model") or "")
        if self.stream_fn_factory is None:
            # 与 Plan 执行同一条尺子：Provider 不可用在任何模型调用/预算之前失败。
            resolve_agent_endpoint(store.story_store, settings)
        prompt = draft_prompt(goal, title=title, max_steps=max_steps)

        # AC32：计划候选走 typed 根账本（同一规范 reservation），不再只记宿主
        # `agent_v2_root_budgets`。任务身份按会话固定，重复拟稿累计在同一 owner 上。
        draft_task_id = f"plan-draft:{session_id}"
        control = AgentControlStore(
            store.story_store, enable_orchestration=True, enable_typed_budgets=True
        )
        try:
            budget = control.require_typed_budgets()
        except BaseException:
            control.close()
            raise
        owner = BudgetOwnerRef(kind="task_root", namespace=project_id, owner_id=draft_task_id)
        try:
            # typed 账本要求派发身份能解析到真实 Task（`required_budget_scopes` 读 task 表）。
            # 拟稿是宿主的真实执行单元，admit 一次即可；同 id/同内容重复提交是幂等的。
            await budget.admit_task(
                TaskAdmission(
                    namespace=project_id,
                    session_id=str(session_id),
                    task_id=draft_task_id,
                    run_id=draft_task_id,
                    root_task_id=draft_task_id,
                )
            )
            if await budget.read_budget_policy(owner) is None:
                await budget.put_budget_policy(
                    BudgetPolicySnapshot(
                        owner=owner,
                        session_id=str(session_id),
                        policy_version="v1",
                        limits=(
                            BudgetLimit(
                                unit="model_requests",
                                limit=int(max(1.0, float(self.agent_root_request_limit))),
                                mode="hard",
                            ),
                        ),
                    )
                )
        except BaseException:
            control.close()
            raise
        meter = TypedDispatchMeter(budget, task_id=draft_task_id, run_id=draft_task_id)
        stream_fn = self._core_stream_fn(
            store.story_store,
            settings,
            provider=provider,
            model=model_id,
            session_id=str(session_id),
            project_id=project_id,
        )
        context = AgentToolContext(
            project_id=project_id,
            session_id=str(session_id),
            turn_id=draft_task_id,
            run_id=draft_task_id,
            attempt_id="",
            store=store.story_store,
            notes_root=Path(self.notes_root_provider(project_id)).resolve(),
            agent_store=store,
            workspace_root=Path(self.workspace_root_provider(project_id)).resolve(),
            operation_journal=store,
            authorization_mode="ask",
            context_snapshot={"scope": "author"},
            model_provider=provider,
            model_id=model_id,
        )
        harness = _CoreHarness(
            AgentToolRegistry(),
            stream_fn=stream_fn,
            model=Model(
                id=model_id,
                provider=provider,
                context_window=settings.get("context_window"),
                max_output_tokens=settings.get("max_output_tokens"),
            ),
            max_turns=2,
            run_deadline_seconds=self.agent_run_deadline_seconds,
            dispatch_meter=meter,
        )

        async def noop(_event: Any) -> None:
            return None

        try:
            outcome = await asyncio.wait_for(
                harness.run(
                    prompt=prompt,
                    context=context,
                    on_event=noop,
                    settings_snapshot=dict(settings),
                    cancellation_token=cancellation_token,
                ),
                timeout=self.plan_draft_timeout_seconds,
            )
        except asyncio.TimeoutError as exc:
            raise PlanDraftError(
                "plan_draft_timeout", "拟计划超时了；没有生成候选，可以重试或手工填写。"
            ) from exc
        finally:
            control.close()

        async def _close_draft_task(succeeded: bool) -> None:
            try:
                control2 = AgentControlStore(
                    store.story_store, enable_orchestration=True, enable_typed_budgets=True
                )
                try:
                    port2 = control2.require_typed_budgets()
                    task = await port2.read_task(draft_task_id)
                    if task is not None and not task.is_terminal:
                        await port2.save_task(
                            task.transition(
                                TaskStatus.COMPLETED if succeeded else TaskStatus.FAILED,
                                reason="work_completed" if succeeded else "work_failed",
                                at=time(),
                            )
                        )
                finally:
                    control2.close()
            except Exception:  # noqa: BLE001 - 收尾失败不改写候选结论
                return

        if str(getattr(outcome, "status", "")) != "completed":
            await _close_draft_task(False)
            detail = dict(getattr(outcome, "detail", None) or {})
            code = str(detail.get("code") or "plan_draft_failed")
            raise PlanDraftError(
                f"plan_draft_{code}" if not code.startswith("plan_draft_") else code,
                str(detail.get("message") or "模型没有完成这次拟定；没有生成候选。"),
            )
        await _close_draft_task(True)
        return parse_plan_draft(
            str(getattr(outcome, "output", "") or ""), goal=goal, max_steps=max_steps
        )

    def start_plan_execution(self, project_id: str, plan_id: str, *, max_steps: int = 8) -> bool:
        """非阻塞入口：同一 (project, plan) 只允许一个驱动；重复调用返回 False。"""

        token = CancellationToken(f"plan:{project_id}:{plan_id}")

        async def run(project: str, plan: str) -> Any:
            try:
                return await self.run_plan(
                    project, plan, max_steps=max_steps, cancellation_token=token
                )
            except Exception as exc:  # noqa: BLE001 - 失败要落成作者可见的控制事实
                _service_host.logger.warning(
                    "plan dispatch failed project=%s plan=%s type=%s detail=%s",
                    project,
                    plan,
                    type(exc).__name__,
                    str(exc)[:400],
                )
                await self._record_plan_dispatch_failure(project, plan, exc)
                return None

        return self._task_host.schedule_plan(project_id, plan_id, run_plan=run, token=token)

    def cancel_plan_execution(self, project_id: str, plan_id: str) -> bool:
        """触发指定计划的在途执行取消令牌（若存在）。"""

        return self._task_host.cancel_plan(project_id, plan_id)

    async def _record_plan_dispatch_failure(self, project_id: str, plan_id: str, exc: Exception) -> None:
        """派发前失败（Provider 不可用、部署漂移…）：暂停计划并写明原因。

        暂停是控制事实：不会自动重试，作者修好配置后可以恢复/继续执行。这里吞掉二级失败
        （控制库不可用），因为调度器本来就不是本次失败的根因。
        """

        from .agent_control_store import AgentControlStore

        reason = f"dispatch_failed: {type(exc).__name__}: {exc}"[:500]
        try:
            store = self._store(project_id)
            control = AgentControlStore(
                store.story_store, enable_orchestration=True, enable_typed_budgets=True
            )
            try:
                port = control.require_orchestration()
                snapshot = await port.read_plan(project_id, plan_id)
                if snapshot is None:
                    return
                if snapshot.record.status.value not in {"approved", "executing"}:
                    return
                await port.pause_plan(
                    project_id,
                    plan_id,
                    reason=reason,
                    expected_control_version=snapshot.record.control_version,
                    request_id=f"dispatch-failed:{plan_id}:{snapshot.record.control_version}",
                    principal=f"author:{project_id}",
                )
            finally:
                control.close()
        except Exception:  # noqa: BLE001
            return

    async def wait_for_plan(self, project_id: str, plan_id: str, *, timeout: float = 300.0) -> Any:
        return await self._task_host.wait_plan(project_id, plan_id, timeout=timeout)
