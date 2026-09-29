"""In-process task lifecycle for durable Agent turns."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from .agent_core.cancellation import CancellationToken


TurnRunner = Callable[..., Awaitable[Any]]


class AgentTaskHost:
    """Own scheduled turn tasks and their cancellation tokens for one service."""

    def __init__(self) -> None:
        self.tasks: dict[str, asyncio.Task[Any]] = {}
        self.tokens: dict[str, CancellationToken] = {}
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
        existing_task = self.tasks.get(turn_id)
        if existing_task is not None and not existing_task.done():
            return
        # Cancellation is fenced by turn_id, the same key used by host commands.
        token = CancellationToken(turn_id)
        self.tokens[turn_id] = token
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
            if self.tasks.get(turn_id) is completed:
                self.tasks.pop(turn_id, None)
            if self.tokens.get(turn_id) is token:
                self.tokens.pop(turn_id, None)

        task.add_done_callback(forget)

    async def shutdown(self, *, grace_seconds: float = 5.0) -> None:
        """Stop scheduling, await owned tasks, then cancel work past the grace window."""

        self.accepting = False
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
