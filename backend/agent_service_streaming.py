"""Assistant and thinking delta buffering and timed flushing for AgentService."""

from __future__ import annotations

from .agent_harness import HarnessEvent
from typing import Any
import asyncio
from . import agent_service as _service_host


class AgentStreamingServiceMixin:
    """Assistant and thinking delta buffering and timed flushing for AgentService."""
    async def _flush_assistant_delta_buffer(self, *, state: _service_host._StreamPhaseState, attempt_id: Any, lease_token: Any, project_id: Any, run_id: Any, session_id: Any, store: Any, turn_id: Any) -> Any:
        """Lifted out of `_run_turn` (step 5, 2026-10-02)."""
        task = state.assistant_delta_flush_task
        current = asyncio.current_task()
        state.assistant_delta_flush_task = None
        if task is not None and task is not current and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if not state.assistant_delta_buffer:
            return
        delta = "".join(state.assistant_delta_buffer)
        state.assistant_delta_buffer.clear()
        self._persist_assistant_delta_batch(
            project_id,
            session_id,
            turn_id,
            run_id,
            attempt_id,
            delta,
            assistant_text_snapshot="".join(state.assistant_text),
            status="running",
            worker_id=self.worker_id,
            lease_token=lease_token,
            store=store,
        )

    async def _timed_assistant_delta_flush(self, *, state: _service_host._StreamPhaseState, attempt_id: Any, lease_token: Any, project_id: Any, run_id: Any, session_id: Any, store: Any, turn_id: Any) -> Any:
        """Lifted out of `_run_turn` (step 5, 2026-10-02)."""
        current = asyncio.current_task()
        try:
            await asyncio.sleep(_service_host.ASSISTANT_DELTA_BATCH_MAX_WAIT_SECONDS)
            await self._flush_assistant_delta_buffer(
                state=state,
                attempt_id=attempt_id,
                lease_token=lease_token,
                project_id=project_id,
                run_id=run_id,
                session_id=session_id,
                store=store,
                turn_id=turn_id,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Surface asynchronous persistence failures at the next
            # harness boundary or immediately after the stream returns.
            state.assistant_delta_flush_error = exc
        finally:
            if state.assistant_delta_flush_task is current:
                state.assistant_delta_flush_task = None

    def _schedule_assistant_delta_flush(self, *, state: _service_host._StreamPhaseState, attempt_id: Any, lease_token: Any, project_id: Any, run_id: Any, session_id: Any, store: Any, turn_id: Any) -> Any:
        """Lifted out of `_run_turn` (step 5, 2026-10-02)."""
        if not state.assistant_delta_buffer:
            return
        if state.assistant_delta_flush_task is None or state.assistant_delta_flush_task.done():
            state.assistant_delta_flush_task = asyncio.create_task(
                self._timed_assistant_delta_flush(
                    state=state,
                    attempt_id=attempt_id,
                    lease_token=lease_token,
                    project_id=project_id,
                    run_id=run_id,
                    session_id=session_id,
                    store=store,
                    turn_id=turn_id,
                )
            )

    async def _flush_thinking_delta_buffer(
        self,
        *,
        state: _service_host._StreamPhaseState,
        attempt_id: Any,
        lease_token: Any,
        project_id: Any,
        run_id: Any,
        session_id: Any,
        store: Any,
        turn_id: Any,
    ) -> None:
        task = state.thinking_delta_flush_task
        current = asyncio.current_task()
        state.thinking_delta_flush_task = None
        if task is not None and task is not current and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if not state.thinking_delta_buffer:
            return
        delta = "".join(state.thinking_delta_buffer)
        state.thinking_delta_buffer.clear()
        for offset in range(0, len(delta), _service_host.THINKING_DELTA_BATCH_CHARS):
            await self._record_harness_event(
                project_id,
                session_id,
                turn_id,
                run_id,
                attempt_id,
                HarnessEvent(
                    "assistant_thinking_delta",
                    "running",
                    {
                        "activity": "thinking",
                        "thinking_delta": delta[offset:offset + _service_host.THINKING_DELTA_BATCH_CHARS],
                    },
                ),
                state.assistant_text,
                state.deferred_events,
                None,
                self.worker_id,
                lease_token,
                store=store,
            )

    async def _timed_thinking_delta_flush(
        self,
        *,
        state: _service_host._StreamPhaseState,
        attempt_id: Any,
        lease_token: Any,
        project_id: Any,
        run_id: Any,
        session_id: Any,
        store: Any,
        turn_id: Any,
    ) -> None:
        current = asyncio.current_task()
        try:
            await asyncio.sleep(_service_host.THINKING_DELTA_BATCH_MAX_WAIT_SECONDS)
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
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            state.thinking_delta_flush_error = exc
        finally:
            if state.thinking_delta_flush_task is current:
                state.thinking_delta_flush_task = None

    def _schedule_thinking_delta_flush(
        self,
        *,
        state: _service_host._StreamPhaseState,
        attempt_id: Any,
        lease_token: Any,
        project_id: Any,
        run_id: Any,
        session_id: Any,
        store: Any,
        turn_id: Any,
    ) -> None:
        if not state.thinking_delta_buffer:
            return
        if state.thinking_delta_flush_task is None or state.thinking_delta_flush_task.done():
            state.thinking_delta_flush_task = asyncio.create_task(
                self._timed_thinking_delta_flush(
                    state=state,
                    attempt_id=attempt_id,
                    lease_token=lease_token,
                    project_id=project_id,
                    run_id=run_id,
                    session_id=session_id,
                    store=store,
                    turn_id=turn_id,
                )
            )
