"""Per-session turn ordering for the Agent in-process host."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol


class CancellationState(Protocol):
    @property
    def cancelled(self) -> bool: ...


class AgentTurnOrder:
    """Serialize turns in a session without owning their durable state."""

    def __init__(self) -> None:
        self._conditions: dict[tuple[str, str], asyncio.Condition] = {}

    def condition(self, project_id: str, session_id: str) -> asyncio.Condition:
        key = (project_id, session_id)
        condition = self._conditions.get(key)
        if condition is None:
            condition = asyncio.Condition()
            self._conditions[key] = condition
        return condition

    async def notify_session(self, project_id: str, session_id: str) -> None:
        condition = self.condition(project_id, session_id)
        async with condition:
            condition.notify_all()

    async def wait_for_turn_order(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        token: CancellationState,
        *,
        load_turns: Callable[[], Sequence[Mapping[str, Any]]],
    ) -> bool:
        condition = self.condition(project_id, session_id)
        async with condition:
            while True:
                if token.cancelled:
                    return False
                turns = load_turns()
                index = next((i for i, item in enumerate(turns) if item["id"] == turn_id), None)
                if index is None:
                    return False
                prior_active = any(
                    item["status"] in {"queued", "running", "waiting_user"}
                    for item in turns[:index]
                )
                if not prior_active:
                    return True
                try:
                    await asyncio.wait_for(condition.wait(), timeout=0.25)
                except asyncio.TimeoutError:
                    # Another service process can finish a preceding turn without
                    # being able to notify this process's in-memory condition.
                    continue
