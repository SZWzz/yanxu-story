"""Own admission, leases, heartbeat and lifecycle of queued and active runs."""

from __future__ import annotations

import asyncio
import inspect
import logging
import uuid
from collections.abc import Mapping
from dataclasses import replace
from time import monotonic
from typing import Any, Iterable

from . import agent_plot_flow as plot_flow
from . import agent_plot_audit as plot_audit
from .agent_core.cancellation import CancellationToken
from .agent_limits import redact_secrets
from .agent_service_run_state import (
    AgentEngineBlocked,
    CoreRunCanceled,
    _StreamPhaseState,
)
from .agent_store import AgentConflict, AgentStore
from .agent_tool_context import run_in_story_executor
from .story_state_base import StoryProjectNotFound

logger = logging.getLogger("storyide.agent")


class AgentLifecycleServiceMixin:
    def _schedule_queued_attempts(self, project_id: str, *, session_id: str | None = None) -> None:
        """Wake durable queued work when a live event loop is available.

        SQLite is the source of truth.  The in-process task map is only a
        de-duplication optimization, so a fresh service instance can discover
        work on its first timeline read without relying on the old process's
        asyncio condition.
        """

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        try:
            store = self._store(project_id)
        except StoryProjectNotFound:
            # A catalog snapshot may outlive a project. Retire only that
            # scheduler entry so the next project still gets its wakeup.
            with self._admission_lock:
                self._stores.pop(project_id, None)
                self._recovered_projects.discard(project_id)
                self._compression_recovered_projects.discard(project_id)
                self._invalidate_admission_candidate_cache()
            return
        for attempt in store.list_queued_attempts(session_id=session_id):
            turn_id = str(attempt.get("turn_id") or "")
            if not turn_id:
                continue
            # The task host deduplicates by attempt and queues a newer one
            # if the previous worker is still unwinding.
            turn = store.get_turn(turn_id)
            if turn is None:
                continue
            self._schedule_turn(
                project_id,
                str(attempt.get("session_id") or session_id or ""),
                turn,
                attempt_id=str(attempt["id"]),
                run_id=str(attempt.get("run_id") or ""),
            )

    def _next_agent_admission_candidate(self) -> tuple[str, str] | None:
        """Pick the next runnable Agent attempt using a project round robin.

        A paused batch or a turn waiting for an earlier author response is not
        runnable work and must not hold up another project. Within each project
        and session, the durable creation order remains authoritative.
        """

        now = monotonic()
        if now < self._admission_cache_expires_at:
            return self._admission_candidate_cache

        first_by_project: dict[str, str] = {}
        for candidate_project in sorted(self._stores):
            candidate_store = self._stores[candidate_project]
            for attempt in candidate_store.list_queued_attempts():
                attempt_id = str(attempt.get("id") or "")
                session_id = str(attempt.get("session_id") or "")
                turn_id = str(attempt.get("turn_id") or "")
                if not attempt_id or not session_id or not turn_id:
                    continue
                if (candidate_project, attempt_id) in self._admission_skipped_candidates:
                    continue
                turns = candidate_store.list_turns(session_id)
                current_index = next(
                    (index for index, turn in enumerate(turns) if str(turn.get("id")) == turn_id),
                    None,
                )
                if current_index is None:
                    continue
                if any(
                    str(turn.get("status") or "") in {"queued", "running", "waiting_user"}
                    for turn in turns[:current_index]
                ):
                    continue
                first_by_project[candidate_project] = attempt_id
                break

        if not first_by_project:
            candidate = None
        else:
            projects = sorted(first_by_project)
            cursor = self._last_admitted_project
            next_project = next(
                (project for project in projects if cursor is not None and project > cursor),
                projects[0],
            )
            candidate = (next_project, first_by_project[next_project])
        self._admission_candidate_cache = candidate
        self._admission_cache_expires_at = now + 0.05
        return candidate

    def _claim_agent_attempt_fairly(self, project_id: str, attempt_id: str) -> dict[str, Any] | None:
        """Claim only the next runnable project turn, then advance the cursor."""

        wake_project: str | None = None
        with self._admission_lock:
            candidate = self._next_agent_admission_candidate()
            if candidate != (str(project_id), str(attempt_id)):
                if candidate is not None:
                    candidate_project, candidate_attempt_id = candidate
                    if candidate_project != str(project_id):
                        candidate_store = self._stores.get(candidate_project)
                        candidate_attempt = (
                            candidate_store.get_attempt(candidate_attempt_id)
                            if candidate_store is not None
                            else None
                        )
                        candidate_turn_id = str((candidate_attempt or {}).get("turn_id") or "")
                        active_task = (
                            self._task_host.tasks.get((candidate_project, candidate_turn_id))
                            if candidate_turn_id
                            else None
                        )
                        if active_task is None or active_task.done():
                            wake_project = candidate_project
                            skips = self._admission_skip_counts.get(candidate, 0) + 1
                            self._admission_skip_counts[candidate] = skips
                            if skips >= 3:
                                self._admission_skipped_candidates.add(candidate)
                                self._last_admitted_project = candidate_project
                                self._invalidate_admission_candidate_cache()
                else:
                    return None
                if wake_project is None:
                    return None
            else:
                claimed = self._store(str(project_id)).claim_attempt(
                    str(attempt_id), worker_id=self.worker_id
                )
                if claimed is not None:
                    self._last_admitted_project = str(project_id)
                    self._admission_skip_counts.pop(candidate, None)
                    self._admission_skipped_candidates.discard(candidate)
                    self._invalidate_admission_candidate_cache()
                return claimed
        if wake_project is not None:
            self._schedule_queued_attempts(wake_project)
        return None

    def _invalidate_admission_candidate_cache(self) -> None:
        self._admission_cache_expires_at = 0.0

    def _schedule_turn(
        self,
        project_id: str,
        session_id: str,
        turn: Mapping[str, Any],
        *,
        attempt_id: str | None = None,
        run_id: str | None = None,
    ) -> None:
        self._invalidate_admission_candidate_cache()
        self._task_host.schedule_turn(
            project_id,
            session_id,
            turn,
            run_turn=self._run_turn,
            attempt_id=attempt_id,
            run_id=run_id,
        )

    async def start(self, project_ids: Iterable[str] | None = None) -> None:
        """Claim queued attempts left by an earlier service process."""

        self._task_host.accepting = True
        projects = list(project_ids) if project_ids is not None else list(self._stores)
        for project_id in projects:
            self._schedule_queued_attempts(str(project_id))
            await plot_flow.recover_dispatches(self, str(project_id))
            try:
                await plot_audit.recover(self, str(project_id))
            except Exception:
                logger.exception("Could not recover plot reviews for %s", project_id)

    async def shutdown(self, *, grace_seconds: float = 5.0) -> None:
        """Stop scheduling new turns and await this service's in-process tasks.

        Tasks that finish during the grace window keep their own durable outcome.
        Remaining tasks are canceled and awaited; a running lease is left for the
        existing startup recovery path to classify as ``outcome_unknown``.
        Budget ledgers are closed last so tasks finishing within the grace
        window can still settle their reservations.
        """

        try:
            await self._task_host.shutdown(grace_seconds=grace_seconds)
            await plot_audit.shutdown(self)
            await self._await_child_drivers(grace_seconds=grace_seconds)
            for compression_token in list(self._context_compression_tokens.values()):
                if hasattr(compression_token, "cancel"):
                    try:
                        compression_token.cancel("service_shutdown")
                    except Exception:
                        pass
            pending_submissions = [
                task for task in list(self._submission_tasks.values()) if not task.done()
            ]
            for task in pending_submissions:
                task.cancel()
            if pending_submissions:
                try:
                    await asyncio.wait_for(
                        asyncio.gather(*pending_submissions, return_exceptions=True),
                        timeout=max(0.1, float(grace_seconds)),
                    )
                except asyncio.TimeoutError:
                    pass
                except Exception:
                    pass
        finally:
            await self._close_budget_ledgers()

    async def _wait_for_turn_order(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        token: CancellationToken,
    ) -> bool:
        return await self._turn_order.wait_for_turn_order(
            project_id,
            session_id,
            turn_id,
            token,
            load_turns=lambda: self._store(project_id).list_turns(session_id),
        )

    async def _notify_session(self, project_id: str, session_id: str) -> None:
        await self._turn_order.notify_session(project_id, session_id)

    async def _hand_over(self, *, turns: int = 6) -> None:
        """把事件循环交给等待中的任务（SSE 发送、作者的停止按钮）。

        asyncio 不抢占：worker 落库一条 durable 事件之后如果还要连着跑几十毫秒同步代码，
        被 `_publish` 叫醒的 SSE 发送任务一步都走不动，作者看到的进度就攒成整坨在回合结束
        时才出现（本机逐格打点量到 38–53 ms）。轮数是量出来的，不是拍的：唤醒链要走过
        「`wait_for(queue.get())` 的内层任务 → 外层 `wait_for` → 生成器往下读 durable log →
        把帧交给 Starlette → body task 写 socket」。**安静窗口三臂**（p06 的 `sse_delivery_ms`，
        每臂 n=20/形状）：0 轮 31.29 / 2 轮 31.27 / **6 轮 2.50 ms** —— 2 轮与 0 轮之间没有台阶
        （差 0.02 ms，噪声以下），所以「加两条 sleep(0)」那种剂量量不到任何东西；6 轮把首事件
        P95 从 47.4 ms 带到 7.84 ms。样本与判定见 perf 基线文档 §3.11。
        **调小这个数之前必须重跑那条基线**：进程内用例碰不到 socket 那一跳，1 轮还是 6 轮它都绿；
        它守的是「移除这次让渡」—— 把本函数变成空操作，
        `test_a_waiting_sse_client_is_served_before_the_model_is_called` 就红。
        """
        for _ in range(max(1, int(turns))):
            await asyncio.sleep(0)

    async def _admit_claimed_attempt(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        *,
        attempt_id: str,
        run_id: str,
        token: CancellationToken,
    ) -> Any:
        """Admission phase lifted out of `_run_turn` (step 5, 2026-10-02)."""
        if not await self._wait_for_turn_order(project_id, session_id, turn_id, token):
            store = self._store(project_id)
            try:
                outcome = store.finalize_terminal(
                    attempt_id=attempt_id,
                    status="canceled",
                    error_code="canceled",
                    error_message="已取消",
                    event_type="run_canceled",
                    payload={"message": "已取消"},
                    run_id=run_id or None,
                )
                self._publish(project_id, session_id, outcome["event"])
            except (AgentConflict, KeyError):
                pass
            if store.get_turn(turn_id):
                await self._notify_session(project_id, session_id)
            return None

        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None:
            return None
        claimed = None
        while not token.cancelled:
            claimed = self._claim_agent_attempt_fairly(project_id, attempt_id)
            if claimed is not None:
                break
            current_attempt = store.get_attempt(attempt_id)
            if current_attempt is None or str(current_attempt.get("status")) != "queued":
                # Another process may have won the durable claim, or an
                # author may have canceled the attempt.  Do not spin forever
                # on a row that this task can no longer own.
                return None
            await asyncio.sleep(min(0.25, max(0.02, self.heartbeat_interval)))
        if claimed is None:
            return None
        return store, turn, claimed

    async def _run_turn(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        *,
        attempt_id: str,
        run_id: str,
        token: CancellationToken,
        provider: str,
        model: str,
        reasoning_effort: str,
    ) -> None:
        admission = await self._admit_claimed_attempt(
            project_id,
            session_id,
            turn_id,
            attempt_id=attempt_id,
            run_id=run_id,
            token=token,
        )
        if admission is None:
            return
        store, turn, claimed = admission
        frozen_artifact_spec: dict[str, Any] | None = None
        recovery_source_snapshot: dict[str, Any] = {}
        run_id = str(claimed.get("run_id") or run_id or f"agent_run_{uuid.uuid4().hex}")
        attempt_count = int(claimed.get("attempt_no") or turn.get("attempt_count") or 1)
        lease_token = str(claimed.get("lease_token") or "")
        resume_prompt: str | None = None
        # AC31 前置：lease 从**领取成功那一刻**就要被续租，而不是等准备结束。
        # 准备阶段（上下文/记忆/预算/外部工具）将来会出现真实 await；没有这里，短租约会在
        # 准备期过期，后续 `update_turn` 被 fence 掉（1M 重启节点就是这么暴露的）。
        heartbeat_task: asyncio.Task[Any] | None = asyncio.create_task(
            self._heartbeat_attempt(store, attempt_id, lease_token, token)
        )

        try:
            start_events = store.append_event_batch(
                session_id,
                [
                    {
                        "turn_id": turn_id,
                        "run_id": run_id,
                        "attempt_id": attempt_id,
                        "event_type": event_type,
                        "status": "running",
                        "payload": {"attempt": attempt_count},
                    }
                    for event_type in ("run_started", "model_started")
                ],
                worker_id=self.worker_id,
                lease_token=lease_token,
            )
            for event in start_events:
                self._publish(project_id, session_id, event)
            # 这两条已经落库并 `_publish` 了：先把它交出去，再去做那段不撒手的回合前言
            # （引擎绑定、历史、记忆检索、注册表、harness）。放在同一个 try 里，
            # 所以掉 lease 时仍然走原来那条 `AgentConflict → 静默返回` 的路。
            await self._hand_over()
            # AC31/32：预算句柄按项目持久；根任务在准备前就登记/建 policy，准备期也能续租。
            budget_ledger = await self._budget_ledger(project_id)
            from types import SimpleNamespace as _TokenSettings

            from .agent_runtime.typed_budget import (
                trusted_token_bounds as _trusted_token_bounds,
            )

            _token_settings = self._provider_snapshot(project_id)
            token_bounds = _trusted_token_bounds(
                _TokenSettings(
                    context_window=_token_settings.get("context_window"),
                    max_output_tokens=_token_settings.get("max_output_tokens"),
                )
            )
            await budget_ledger.ensure_root(
                root_task_id=turn_id,
                session_id=session_id,
                limit=float(self.agent_root_request_limit),
                token_bounds=token_bounds,
                dispatch_limit=int(self.agent_root_dispatch_limit),
            )
            from .agent_service import _RootRequestBudgetGuard

            budget_guard = _RootRequestBudgetGuard(
                budget_ledger,
                root_task_id=turn_id,
                task_id=turn_id,
                limit=float(self.agent_root_request_limit),
                token_bounds=token_bounds,
            )
            parent_remaining_budget = (
                await budget_ledger.balance(
                    root_task_id=turn_id, limit=float(self.agent_root_request_limit)
                )
            )["available"]
            prefer = self._prepare_claimed_run
            prepare_kwargs = dict(
                attempt_id=attempt_id,
                claimed=claimed,
                lease_token=lease_token,
                model=model,
                project_id=project_id,
                provider=provider,
                resume_prompt=resume_prompt,
                run_id=run_id,
                session_id=session_id,
                store=store,
                token=token,
                turn=turn,
                turn_id=turn_id,
                budget_guard=budget_guard,
                budget_ledger=budget_ledger,
                parent_remaining_budget=parent_remaining_budget,
            )
            if inspect.iscoroutinefunction(prefer):
                # Never hold a synchronous connection scope across an await.
                prepared = await prefer(**prepare_kwargs)
            else:
                prepared = await run_in_story_executor(store.story_store, prefer, **prepare_kwargs)
            (
                session, attempt, history, context, registry, harness,
                resume_prompt, compression_restore_history,
            ) = prepared
            if context.context_snapshot.get("creative_team") and not context.context_snapshot.get("_plot_phase"):
                from .agent_creative_dispatch import consult

                context = await consult(self, context, store, turn, registry)
            # AC32：工具入口与模型请求共用同一份 typed 账（`dispatches` unit）。
            from .agent_runtime.typed_budget import ToolDispatchMeter as _ToolDispatchMeter

            context = replace(
                context,
                dispatch_meter=_ToolDispatchMeter(
                    budget_ledger,
                    root_task_id=turn_id,
                    limit=int(self.agent_root_dispatch_limit),
                ),
            )
            # 外部工具在注册表建好之后、模型第一次请求之前接入：目录发现是异步的，
            # 而 `_prepare_claimed_run` 是同步的。失败只记录不抛出 —— 外部服务不可用
            # 不能让普通写作或本地工具停下来。
            external_report = await self._attach_external_tools(
                registry, project_id=project_id, session_id=session_id
            )
            from .agent_service import _artifact_spec

            frozen_target = self._chapter_target(project_id, turn)
            frozen_artifact_spec = _artifact_spec(turn, target=frozen_target)
            recovery_source_snapshot = self._recovery_source_snapshot(
                store, turn, context, frozen_artifact_spec
            )
            durable_context = dict(turn.get("context") or {})
            if external_report is not None:
                durable_context["mcp_attachment"] = external_report
            durable_context["recovery_source_snapshot"] = recovery_source_snapshot
            durable_context["recovery_artifact_spec"] = frozen_artifact_spec
            if (
                "_frozen_instruction_prompts" not in durable_context
                and isinstance(context.context_snapshot.get("_frozen_instruction_prompts"), Mapping)
            ):
                durable_context["_frozen_instruction_prompts"] = dict(
                    context.context_snapshot["_frozen_instruction_prompts"]
                )
            turn = store.update_turn(
                turn_id,
                context=durable_context,
                attempt_id=attempt_id,
                worker_id=self.worker_id,
                lease_token=lease_token,
            )
        except asyncio.CancelledError:
            # The streaming cleanup below does not own the heartbeat yet.
            # Stop renewing this attempt so normal expiry recovery can run.
            token.cancel()
            await self._stop_heartbeat(heartbeat_task)
            raise
        except Exception as exc:
            await self._stop_heartbeat(heartbeat_task)
            heartbeat_task = None
            preparation_conflict = isinstance(exc, AgentConflict)
            if preparation_conflict:
                # A fenced worker cannot publish a terminal state. An owner with
                # a live lease must explicitly settle a corrupt/stale checkpoint,
                # rather than abandon the attempt until recovery calls it unknown.
                if not store.is_attempt_lease_valid(
                    attempt_id, worker_id=self.worker_id, lease_token=lease_token
                ):
                    return
                code = "agent_preparation_conflict"
                message = "任务准备或恢复时发现记录冲突：" + redact_secrets(str(exc))[:600]
            else:
                code, message = self._safe_failure_with_context(
                    exc,
                    provider=provider,
                    model=model,
                )
            if isinstance(exc, AgentEngineBlocked):
                # 判据说谁都不能跑：代码就是它给的那个原因，不许被压成 `agent_failed`
                # 再被上层当成「重试一次也许就好了」。
                code, message = exc.reason, redact_secrets(exc.detail or exc.reason)
            logger.exception(
                "StoryIDE agent preparation failed code=%s exception_type=%s",
                code,
                type(exc).__name__,
            )
            try:
                finalized = store.finalize_terminal(
                    attempt_id=attempt_id,
                    status="failed",
                    error_code=code,
                    error_message=message,
                    worker_id=self.worker_id,
                    lease_token=lease_token,
                    run_id=run_id,
                    event_type="run_failed",
                    payload={"code": code, "message": message, "retryable": not preparation_conflict},
                )
                self._publish(project_id, session_id, finalized["event"])
            except AgentConflict:
                pass
            if (turn.get("context") or {}).get("_plot_phase") in plot_flow.DRAFT_PHASES:
                plot_flow.try_reconcile_turn(self, project_id, store, turn_id)
            await self._notify_session(project_id, session_id)
            return

        state = _StreamPhaseState(
            plot_phase=str(context.context_snapshot.get("_plot_phase") or ""),
            assistant_text=[],
            usage={},
            result_history=[],
            continuation_checkpoint=None,
            completion_payload={},
            deferred_events=[],
            assistant_delta_buffer=[],
            assistant_delta_first_emitted=False,
            assistant_delta_flush_task=None,
            assistant_delta_flush_error=None,
            thinking_delta_buffer=[],
            thinking_delta_flush_task=None,
            thinking_delta_flush_error=None,
            heartbeat_task=heartbeat_task,
            context_consumption_payload={},
            context_consumption_recorded=False,
        )

        try:
            result = await self._drive_harness(
                store=store,
                harness=harness,
                registry=registry,
                context=context,
                history=history,
                turn=turn,
                resume_prompt=resume_prompt,
                provider=provider,
                model=model,
                reasoning_effort=reasoning_effort,
                attempt=attempt,
                state=state,
                project_id=project_id,
                run_id=run_id,
                session_id=session_id,
                turn_id=turn_id,
                attempt_id=attempt_id,
                lease_token=lease_token,
                token=token,
            )
            if state.thinking_delta_flush_error is not None:
                raise state.thinking_delta_flush_error
            await self._flush_thinking_delta_buffer(
                state=state,
                attempt_id=attempt_id,
                lease_token=lease_token,
                project_id=project_id,
                run_id=run_id,
                session_id=session_id,
                store=store,
                turn_id=turn_id,
            )
            await self._settle_run_result(
                result=result,
                store=store,
                registry=registry,
                context=context,
                run_id=run_id,
                session_id=session_id,
                turn_id=turn_id,
                attempt_id=attempt_id,
                lease_token=lease_token,
                project_id=project_id,
                state=state,
                turn=turn,
                frozen_artifact_spec=frozen_artifact_spec,
                compression_restore_history=compression_restore_history,
                # 期限跟着这一跑进暂停记录：批准/重启之后按原时刻停，不重新起算。
                deadline_at=getattr(harness, "deadline_at", None),
            )
        except CoreRunCanceled:
            await self._settle_canceled_run(
                state=state,
                store=store,
                run_id=run_id,
                attempt_id=attempt_id,
                lease_token=lease_token,
                project_id=project_id,
                session_id=session_id,
                turn_id=turn_id,
                frozen_artifact_spec=frozen_artifact_spec,
                recovery_source_snapshot=recovery_source_snapshot,
            )
        except Exception as exc:  # provider and model failures are explicit product states
            await self._settle_failed_run(
                exc,
                state=state,
                store=store,
                run_id=run_id,
                attempt_id=attempt_id,
                lease_token=lease_token,
                project_id=project_id,
                session_id=session_id,
                turn_id=turn_id,
                provider=provider,
                model=model,
                frozen_artifact_spec=frozen_artifact_spec,
                recovery_source_snapshot=recovery_source_snapshot,
            )
        finally:
            if state.plot_phase == "plan":
                try:
                    plot_audit.after_plan(self, project_id, turn_id)
                except Exception:
                    logger.exception("Could not schedule plot review for %s", turn_id)
            if state.plot_phase in plot_flow.DRAFT_PHASES:
                plot_flow.try_reconcile_turn(self, project_id, store, turn_id)
            for task in (state.assistant_delta_flush_task, state.thinking_delta_flush_task, state.heartbeat_task):
                if task is not None:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
            # A shared SQLite admission slot may have blocked work in another
            # project. Wake every project this service already owns when a run
            # releases its slot, preserving the AgentService as the runner.
            for queued_project_id in tuple(self._stores):
                # Opening a live store also wakes its child driver.
                self._schedule_queued_attempts(queued_project_id)
            await self._notify_session(project_id, session_id)

    async def _heartbeat_attempt(
        self,
        store: AgentStore,
        attempt_id: str,
        lease_token: str,
        token: CancellationToken,
    ) -> None:
        """Keep a running attempt lease alive while the model is streaming."""

        interval = min(2.0, max(0.1, self.heartbeat_interval))
        while True:
            await asyncio.sleep(interval)
            if store.is_cancel_requested(
                attempt_id,
                worker_id=self.worker_id,
                lease_token=lease_token,
            ):
                token.cancel()
                return
            if not store.heartbeat_attempt(
                attempt_id,
                worker_id=self.worker_id,
                lease_token=lease_token,
                # 续租窗口必须大于一次同步工作的最长阻塞（1M 上下文构造/序列化会到秒级），
                # 否则 heartbeat 每 0.1s 把租约缩到 1s，长时间同步段里照样过期。
                # fencing 不依赖“租约短”：新 worker claim 会替换 token，旧 worker 的下一次写
                # 立刻被拒；这里只是给崩溃恢复留一个明确的等待窗口。
                lease_seconds=max(30.0, interval * 4),
            ):
                # 续租失败 = fence 已被别人取代：停止这一跑，而不是带着失效租约继续写。
                token.cancel()
                return

    @staticmethod
    async def _stop_heartbeat(task: asyncio.Task[Any] | None) -> None:
        if task is None or task.done():
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
