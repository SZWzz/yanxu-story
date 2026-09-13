"""Detached local worker for durable Agent Runtime attempts."""

from __future__ import annotations

import asyncio
from threading import Event
from typing import Any
import uuid

from .agent_runtime import AgentRuntime
from .agent_runtime_store import AgentRuntimeStore


class AgentRuntimeWorker:
    """Small queue adapter whose source of truth remains SQLite."""

    def __init__(
        self,
        *,
        runtime: AgentRuntime,
        runtime_store: AgentRuntimeStore,
        project_id: str,
        worker_id: str | None = None,
    ) -> None:
        self.runtime = runtime
        self.runtime_store = runtime_store
        self.project_id = str(project_id or "").strip()
        self.worker_id = str(worker_id or f"agent-worker-{uuid.uuid4().hex[:12]}")[:160]
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._stop = Event()

    def enqueue(self, attempt_id: str) -> None:
        self._queue.put_nowait(str(attempt_id))

    def stop(self) -> None:
        self._stop.set()

    async def run_once(self, attempt_id: str | None = None) -> dict[str, Any] | None:
        self.runtime_store.recover_expired_attempts(project_id=self.project_id)
        selected = attempt_id
        if selected is None:
            try:
                selected = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                queued = self.runtime_store.next_queued_attempt(project_id=self.project_id)
                selected = str(queued["id"]) if queued else None
        if not selected:
            return None
        return await self.runtime.run_attempt(project_id=self.project_id, attempt_id=str(selected))

    async def run_forever(self, *, poll_seconds: float = 0.25) -> None:
        while not self._stop.is_set():
            result = await self.run_once()
            if result is None:
                await asyncio.sleep(max(0.05, min(float(poll_seconds), 5.0)))


__all__ = ["AgentRuntimeWorker"]
