"""In-process task lifecycle for durable Agent turns."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from .agent_core.cancellation import CancellationToken


TurnRunner = Callable[..., Awaitable[Any]]


class AgentTaskHost:
    """Own scheduled turn tasks and their cancellation tokens for one service."""

    def __init__(self) -> None:
        self.tasks: dict[str, asyncio.Task[Any]] = {}
        self.tokens: dict[str, CancellationToken] = {}
        #: Plan 执行驱动按 (project, plan) 唯一；它不是产品回合，不占 `tasks` 的 turn key。
        self.plan_tasks: dict[str, asyncio.Task[Any]] = {}
        self.plan_tokens: dict[str, CancellationToken] = {}
        #: 同一回合在同一时刻只能有一个在跑的任务；跑完之前到达的**续跑**请求排队等它。
        #: 同一个 attempt 的重复调度仍然算一次运行（幂等），不排第二次。
        self.pending: dict[str, dict[str, Any]] = {}
        self.running_attempts: dict[str, str] = {}
        self.accepting = True

    def schedule_turn(
        self,
        project_id: str,
        session_id: str,
        turn: Mapping[str, Any],
        *,
        run_turn: TurnRunner,
        attempt_id: str | None = None,
        run_id: str | None = None,
    ) -> None:
        if not self.accepting:
            return
        turn_id = str(turn["id"])
        wanted_attempt = str(attempt_id or turn.get("current_attempt_id") or "")
        existing_task = self.tasks.get(turn_id)
        if existing_task is not None and not existing_task.done():
            if wanted_attempt and wanted_attempt == self.running_attempts.get(turn_id):
                # 同一个 attempt 的重复调度：这就是同一次运行，丢掉后来那一份（幂等）。
                return
            # 父任务挂起、孩子在它收尾窗口里结算时，**续跑**请求会跟当前任务撞在同一个 turn id 上。
            # 持久事实（新 attempt 已 queued）不能因为“宿主正忙”被静默丢掉：记下来，等它跑完再接上。
            self.pending[turn_id] = {
                "project_id": project_id,
                "session_id": session_id,
                "turn": dict(turn),
                "run_turn": run_turn,
                "attempt_id": attempt_id,
                "run_id": run_id,
            }
            return
        # Cancellation is fenced by turn_id, the same key used by host commands.
        token = CancellationToken(turn_id)
        self.tokens[turn_id] = token
        self.running_attempts[turn_id] = wanted_attempt
        task = asyncio.create_task(
            run_turn(
                project_id,
                session_id,
                turn_id,
                attempt_id=attempt_id or str(turn.get("current_attempt_id") or ""),
                run_id=run_id or "",
                token=token,
                provider=str(turn.get("provider") or ""),
                model=str(turn.get("model") or ""),
                reasoning_effort=str(turn.get("reasoning_effort") or "none"),
            )
        )
        self.tasks[turn_id] = task

        def forget(completed: asyncio.Task[Any]) -> None:
            if self.tokens.get(turn_id) is token:
                self.tokens.pop(turn_id, None)
            if self.tasks.get(turn_id) is not completed:
                return
            self.tasks.pop(turn_id, None)
            self.running_attempts.pop(turn_id, None)
            follow_up = self.pending.pop(turn_id, None)
            if follow_up is not None and self.accepting:
                self.schedule_turn(
                    str(follow_up["project_id"]),
                    str(follow_up["session_id"]),
                    dict(follow_up["turn"]),
                    run_turn=follow_up["run_turn"],
                    attempt_id=follow_up.get("attempt_id"),
                    run_id=follow_up.get("run_id"),
                )

        task.add_done_callback(forget)

    # -- Plan 执行驱动 ---------------------------------------------------------------

    def schedule_plan(
        self,
        project_id: str,
        plan_id: str,
        *,
        run_plan: Callable[..., Awaitable[Any]],
        token: CancellationToken | None = None,
    ) -> bool:
        """同一项目/计划同时只允许一个驱动；重复调度返回 False（不是排队）。"""

        if not self.accepting:
            return False
        key = f"{project_id}:{plan_id}"
        current = self.plan_tasks.get(key)
        if current is not None and not current.done():
            return False
        plan_token = token if token is not None else CancellationToken(f"plan:{project_id}:{plan_id}")
        self.plan_tokens[key] = plan_token
        accepts_token = False
        try:
            sig = inspect.signature(run_plan)
            params = list(sig.parameters.values())
            accepts_token = (
                len(params) >= 3
                or any(p.kind is inspect.Parameter.VAR_POSITIONAL for p in params)
            )
        except (TypeError, ValueError):
            accepts_token = False
        coro = run_plan(project_id, plan_id, plan_token) if accepts_token else run_plan(project_id, plan_id)
        task = asyncio.create_task(coro)
        self.plan_tasks[key] = task

        def forget(completed: asyncio.Task[Any]) -> None:
            if self.plan_tokens.get(key) is plan_token:
                self.plan_tokens.pop(key, None)
            if self.plan_tasks.get(key) is completed:
                self.plan_tasks.pop(key, None)

        task.add_done_callback(forget)
        return True

    def cancel_plan(self, project_id: str, plan_id: str) -> bool:
        """触发指定计划驱动的取消令牌（若正在运行）。"""

        key = f"{project_id}:{plan_id}"
        token = self.plan_tokens.get(key)
        if token is None:
            return False
        token.cancel()
        return True

    async def wait_plan(self, project_id: str, plan_id: str, *, timeout: float = 300.0) -> Any:
        task = self.plan_tasks.get(f"{project_id}:{plan_id}")
        if task is None:
            return None
        return await asyncio.wait_for(asyncio.shield(task), timeout=max(0.0, float(timeout)))

    async def shutdown(self, *, grace_seconds: float = 5.0) -> None:
        """Stop scheduling, await owned tasks, then cancel work past the grace window."""

        self.accepting = False
        self.pending.clear()
        self.running_attempts.clear()
        owned_plans = {
            key: task
            for key, task in self.plan_tasks.items()
            if task is not asyncio.current_task()
        }
        pending_plans = [task for task in owned_plans.values() if not task.done()]
        for task in pending_plans:
            task.cancel()
        if pending_plans:
            await asyncio.gather(*pending_plans, return_exceptions=True)
        for key, token in list(self.plan_tokens.items()):
            token.cancel()
        for key, task in owned_plans.items():
            if self.plan_tasks.get(key) is task:
                self.plan_tasks.pop(key, None)
            self.plan_tokens.pop(key, None)
        owned = {
            turn_id: task
            for turn_id, task in self.tasks.items()
            if task is not asyncio.current_task()
        }
        tasks = {task for task in owned.values() if not task.done()}
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=max(0.0, float(grace_seconds)))
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        for turn_id, task in owned.items():
            if self.tasks.get(turn_id) is task:
                self.tasks.pop(turn_id, None)
            self.tokens.pop(turn_id, None)
