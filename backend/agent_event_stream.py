"""In-process Agent event wake-ups for durable, session-scoped streams.

The durable event log remains authoritative. This component only fans a bounded,
public projection out to subscribers so stream generators know when to reread it.
"""

from __future__ import annotations

import asyncio
from typing import Any, Mapping

from .agent_contracts import public_event


class AgentEventFanout:
    """Own the volatile subscriber queues shared by AgentService streams."""

    def __init__(self, *, queue_maxsize: int = 1000) -> None:
        self._queue_maxsize = max(1, int(queue_maxsize))
        self._subscribers: dict[
            tuple[str, str], set[asyncio.Queue[dict[str, Any]]]
        ] = {}

    def subscribe(self, project_id: str, session_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=self._queue_maxsize)
        self._subscribers.setdefault((project_id, session_id), set()).add(queue)
        return queue

    def publish(self, project_id: str, session_id: str, event: Mapping[str, Any]) -> None:
        projected = public_event(event)
        if projected is None:
            return
        for queue in tuple(self._subscribers.get((project_id, session_id), ())):
            try:
                queue.put_nowait(projected)
            except asyncio.QueueFull:
                # Durable replay remains authoritative; a slow client can
                # reconnect with its last sequence instead of blocking a run.
                continue

    def unsubscribe(
        self,
        project_id: str,
        session_id: str,
        queue: asyncio.Queue[dict[str, Any]],
    ) -> None:
        key = (project_id, session_id)
        subscribers = self._subscribers.get(key)
        if subscribers is None:
            return
        subscribers.discard(queue)
        if not subscribers:
            self._subscribers.pop(key, None)
