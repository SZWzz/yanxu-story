"""Assistant and thinking delta buffering and timed flushing for AgentService."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import replace
from typing import Any, Sequence

from . import agent_plot_flow as plot_flow
from . import agent_service as _service_host
from .agent_capability_status import stable_capability_request_id
from .agent_core.cancellation import CancellationToken
from .agent_harness import HarnessEvent
from .agent_limits import bounded_value
from .agent_service_run_state import (
    CoreRunCanceled,
    CoreRunFailed,
    _StreamPhaseState,
)
from .agent_store import AgentStore
from .agent_tools import AgentToolContext, AgentToolRegistry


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

    async def _record_harness_event(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        run_id: str,
        attempt_id: str,
        event: HarnessEvent,
        assistant_text: list[str],
        deferred_events: list[HarnessEvent] | None = None,
        assistant_delta_buffer: list[str] | None = None,
        worker_id: str | None = None,
        lease_token: str | None = None,
        store: AgentStore | None = None,
    ) -> None:
        payload = dict(event.payload)
        if event.type == "assistant_message_delta":
            delta = str(payload.get("text_delta") or "")
            assistant_text.append(delta)
            if len("".join(assistant_text)) > _service_host.MAX_ASSISTANT_OUTPUT_CHARS:
                raise ValueError("assistant output exceeds the Agent response limit")
            if assistant_delta_buffer is not None:
                assistant_delta_buffer.append(delta)
                if sum(len(item) for item in assistant_delta_buffer) < _service_host.ASSISTANT_DELTA_BATCH_CHARS:
                    return
                delta = "".join(assistant_delta_buffer)
                assistant_delta_buffer.clear()
            self._persist_assistant_delta_batch(
                project_id,
                session_id,
                turn_id,
                run_id,
                attempt_id,
                delta,
                assistant_text_snapshot="".join(assistant_text),
                status=event.status,
                worker_id=worker_id,
                lease_token=lease_token,
                store=store,
            )
            return
        elif event.type == "assistant_message_completed":
            text = str(payload.get("text") or "")
            if len(text) > _service_host.MAX_ASSISTANT_OUTPUT_CHARS:
                raise ValueError("assistant output exceeds the Agent response limit")
            assistant_text[:] = [text]
            if assistant_delta_buffer:
                self._persist_assistant_delta_batch(
                    project_id,
                    session_id,
                    turn_id,
                    run_id,
                    attempt_id,
                    "".join(assistant_delta_buffer),
                    assistant_text_snapshot=text,
                    status="running",
                    worker_id=worker_id,
                    lease_token=lease_token,
                    store=store,
                )
                assistant_delta_buffer.clear()
            # The final assistant event is emitted by finalize_success inside
            # the same SQLite transaction as the succeeded turn/history fact.
            return
        elif event.type in {"approval_required", "user_question_required", "child_wait_registered"}:
            # The durable interaction and its public request event are
            # committed together below, so a crash cannot leave an approval
            # event without a recoverable waiting state.
            if deferred_events is not None:
                deferred_events.append(event)
            return
        payload = bounded_value(payload, _service_host.MAX_EVENT_PAYLOAD_CHARS)
        store = store or self._store(project_id)
        if event.type == "capability_status_settlement":
            rows_value = payload.get("statuses")
            rows = rows_value if isinstance(rows_value, list) else []
            if not rows:
                return
            manifest = payload.get("manifest")
            persisted = store.persist_capability_statuses(
                session_id,
                turn_id=turn_id,
                run_id=run_id,
                attempt_id=attempt_id,
                statuses=rows,
                worker_id=str(worker_id or ""),
                lease_token=str(lease_token or ""),
                manifest=manifest if isinstance(manifest, Mapping) else None,
            )
            for durable_event in persisted["events"]:
                self._publish(project_id, session_id, durable_event)
            return

        if event.type == "tool_finished" and str(payload.get("tool_name") or "") == "request_tool_capabilities":
            result = payload.get("result")
            groups = result.get("groups") if isinstance(result, Mapping) else None
            tool_call_id = str(payload.get("tool_call_id") or "")
            rows: list[dict[str, Any]] = []
            if isinstance(groups, list) and tool_call_id:
                for item in groups[:3]:
                    if not isinstance(item, Mapping) or item.get("status_schema_version") != 1:
                        continue
                    row = dict(item)
                    capability = str(row.get("capability") or "")
                    request_id = stable_capability_request_id(
                        project_id=project_id,
                        session_id=session_id,
                        turn_id=turn_id,
                        tool_call_id=tool_call_id,
                        capability=capability,
                    )
                    if request_id is None:
                        continue
                    # The model cannot supply these identities. The handler's copy
                    # is checked against the host event, then normalized from it.
                    if row.get("request_id") not in (None, request_id) or row.get("source_tool_call_id") not in (None, tool_call_id):
                        row.update(
                            declaration_state="unknown",
                            reason_code="routing_metadata_missing",
                            next_action="inspect_status",
                        )
                    row["request_id"] = request_id
                    row["source_tool_call_id"] = tool_call_id
                    if event.status != "succeeded" and row.get("declaration_state") == "queued":
                        row.update(
                            declaration_state="blocked",
                            reason_code="discovery_result_failed",
                            next_action="stop",
                        )
                    rows.append(row)
            if rows:
                persisted = store.persist_capability_statuses(
                    session_id,
                    turn_id=turn_id,
                    run_id=run_id,
                    attempt_id=attempt_id,
                    statuses=rows,
                    worker_id=str(worker_id or ""),
                    lease_token=str(lease_token or ""),
                    related_event={
                        "event_type": "tool_finished",
                        "status": event.status,
                        "payload": payload,
                    },
                )
                for durable_event in persisted["events"]:
                    self._publish(project_id, session_id, durable_event)
                return
        with store.story_store.connection_scope():
            self._append(
                project_id,
                session_id,
                turn_id=turn_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type=event.type,
                status=event.status,
                payload=payload,
                worker_id=worker_id,
                lease_token=lease_token,
                store=store,
            )

    def _persist_assistant_delta_batch(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        run_id: str,
        attempt_id: str,
        delta: str,
        *,
        assistant_text_snapshot: str,
        status: str,
        worker_id: str | None,
        lease_token: str | None,
        store: AgentStore | None,
    ) -> None:
        """Persist one bounded assistant delta and its cumulative turn text together."""
        store = store or self._store(project_id)
        payload = bounded_value({"text_delta": delta}, _service_host.MAX_EVENT_PAYLOAD_CHARS)
        with store.story_store.connection_scope():
            store.update_turn(
                turn_id,
                assistant_text=assistant_text_snapshot,
                attempt_id=attempt_id,
                worker_id=worker_id,
                lease_token=lease_token,
            )
            self._append(
                project_id,
                session_id,
                turn_id=turn_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type="assistant_message_delta",
                status=status,
                payload=payload,
                worker_id=worker_id,
                lease_token=lease_token,
                store=store,
            )


    async def _handle_harness_event(
        self, event: HarnessEvent, *, state: _StreamPhaseState, attempt_id: str,
        lease_token: str, project_id: str, run_id: str, session_id: str,
        store: AgentStore, turn_id: str,
    ) -> None:
        """Keep all writes and timed flushes bound to the same run and lease."""
        flush = dict(
            state=state, attempt_id=attempt_id, lease_token=lease_token, project_id=project_id,
            run_id=run_id, session_id=session_id, store=store, turn_id=turn_id,
        )

        async def record(buffer: list[str] | None) -> None:
            await self._record_harness_event(
                project_id, session_id, turn_id, run_id, attempt_id, event,
                state.assistant_text, state.deferred_events, buffer, self.worker_id,
                lease_token, store=store,
            )

        if state.assistant_delta_flush_error is not None:
            raise state.assistant_delta_flush_error
        if state.thinking_delta_flush_error is not None:
            raise state.thinking_delta_flush_error
        if state.plot_phase == "plan" and event.type in ("assistant_message_delta", "assistant_message_completed"):
            return
        if event.type == "tool_finished" and (plot := plot_flow.plot_event(event.payload)):
            state.plot_result = plot
            self._append(
                project_id, session_id, turn_id=turn_id, run_id=run_id, attempt_id=attempt_id,
                event_type=plot["plot_event"], status="running", payload=plot,
                worker_id=self.worker_id, lease_token=lease_token, store=store,
            )
        if event.type == "assistant_thinking_delta":
            await self._flush_assistant_delta_buffer(**flush)
            if state.assistant_delta_flush_error is not None:
                raise state.assistant_delta_flush_error
            delta = str(event.payload.get("thinking_delta") or "")
            if not delta:
                await record(None)
                return
            state.thinking_delta_buffer.append(delta)
            if len("".join(state.thinking_delta_buffer)) >= _service_host.THINKING_DELTA_BATCH_CHARS:
                await self._flush_thinking_delta_buffer(**flush)
            else:
                self._schedule_thinking_delta_flush(**flush)
            return
        # Persist thought before any following text, tool, or terminal event so
        # coalescing never changes the durable/public event order.
        await self._flush_thinking_delta_buffer(**flush)
        if (
            not state.context_consumption_recorded
            and state.context_consumption_payload
            and event.type in {"assistant_message_delta", "assistant_message_completed", "tool_finished"}
        ):
            self._append(
                project_id,
                session_id,
                turn_id=turn_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type="context_consumed",
                status="consumed",
                payload=state.context_consumption_payload,
                worker_id=self.worker_id,
                lease_token=lease_token,
                store=store,
            )
            state.context_consumption_recorded = True
        if event.type == "run_usage":
            state.usage.update(dict(event.payload))
        if event.type == "assistant_message_completed":
            state.completion_payload.update(dict(event.payload))
        if event.type != "assistant_message_delta":
            # Keep timeline ordering stable: pending text is durable before
            # a tool, completion, or terminal event becomes observable.
            await self._flush_assistant_delta_buffer(**flush)
        if event.type in {"run_failed", "run_canceled"}:
            # 终态事件归 finalize 那一次事务写。投影器那份在这里落地，作者就会在同一份
            # 时间线上读到两个结局，而且事件里的代码与 turn 行的代码各说各话。
            return
        if event.type != "assistant_message_delta":
            await record(state.assistant_delta_buffer)
        elif not state.assistant_delta_first_emitted:
            # Deliver the first chunk immediately. Coalesce subsequent chunks.
            state.assistant_delta_first_emitted = True
            await record(None)
        else:
            await record(state.assistant_delta_buffer)
            if state.assistant_delta_buffer:
                self._schedule_assistant_delta_flush(**flush)
            else:
                await self._flush_assistant_delta_buffer(**flush)

    async def _drive_harness(
        self,
        *,
        store: AgentStore,
        harness: Any,
        registry: AgentToolRegistry,
        context: AgentToolContext,
        history: Sequence[Any],
        turn: Mapping[str, Any],
        resume_prompt: str | None,
        provider: str,
        model: str,
        reasoning_effort: str,
        attempt: Mapping[str, Any],
        state: _StreamPhaseState,
        project_id: str,
        run_id: str,
        session_id: str,
        turn_id: str,
        attempt_id: str,
        lease_token: str,
        token: CancellationToken,
    ) -> Any:
        """Provider-stream phase lifted out of `_run_turn` (step 5, 2026-10-02)."""
        if context.context_snapshot.get("required_context_model_input"):
            prepared = context.context_snapshot.get("prepared_context_bundle")
            prepared = prepared if isinstance(prepared, Mapping) else {}
            manifest = prepared.get("manifest")
            state.context_consumption_payload = {
                "context_version": int(context.context_snapshot.get("context_version") or 1),
                "work_scope": str(context.context_snapshot.get("work_scope") or "project"),
                "knowledge_mode": str(
                    context.context_snapshot.get("resolved_knowledge_mode")
                    or context.context_snapshot.get("knowledge_mode")
                    or "author"
                ),
                "policy_fingerprint": str(context.context_snapshot.get("policy_fingerprint") or ""),
                "preparation_id": str(
                    context.context_snapshot.get("required_context_preparation_id") or ""
                ),
                "model_input_fingerprint": str(
                    context.context_snapshot.get("required_context_model_input_fingerprint") or ""
                ),
                "source_count": len(manifest) if isinstance(manifest, list) else 0,
            }
        core_resume = self._core_resume_ready(store, turn_id)
        if core_resume:
            result = await harness.resume(
                context=context,
                on_event=(lambda event: self._handle_harness_event(event, state=state, attempt_id=attempt_id, lease_token=lease_token, project_id=project_id, run_id=run_id, session_id=session_id, store=store, turn_id=turn_id)),
                turn_id=turn_id,
                planning_prompt=resume_prompt or turn["prompt"],
                reasoning_effort=reasoning_effort,
                cancellation_token=token,
            )
        else:
            continue_saved_history = (
                str(attempt.get("trigger") or "") == "retry_continue"
                and resume_prompt is None
            )
            prior_turn_interrupted = False
            for row in reversed(store.list_turns(session_id)):
                if str(row.get("id") or "") == str(turn_id):
                    continue
                prior_turn_interrupted = str(row.get("status") or "") in {"failed", "outcome_unknown"}
                break
            run_context = (
                replace(
                    context,
                    context_snapshot={**dict(context.context_snapshot), "_prior_turn_interrupted": True},
                )
                if prior_turn_interrupted
                else context
            )
            result = await harness.run(
                prompt=(
                    resume_prompt
                    if resume_prompt is not None
                    else None if continue_saved_history else turn["prompt"]
                ),
                context=run_context,
                on_event=(lambda event: self._handle_harness_event(event, state=state, attempt_id=attempt_id, lease_token=lease_token, project_id=project_id, run_id=run_id, session_id=session_id, store=store, turn_id=turn_id)),
                planning_prompt=resume_prompt or turn["prompt"],
                message_history=None if resume_prompt is not None else (history or None),
                provider=provider,
                model=model,
                reasoning_effort=reasoning_effort,
                settings_snapshot=dict(attempt.get("config") or {}),
                cancellation_token=token,
            )
        if state.assistant_delta_flush_error is not None:
            raise state.assistant_delta_flush_error
        await self._flush_assistant_delta_buffer(state=state, attempt_id=attempt_id, lease_token=lease_token, project_id=project_id, run_id=run_id, session_id=session_id, store=store, turn_id=turn_id)
        state.result_history = list(getattr(result, "messages", ()) or ())
        if result.status in {"failed", "canceled"}:
            state.continuation_checkpoint = self._failed_continuation_checkpoint(
                registry=registry,
                context=context,
                run_id=run_id,
                messages=state.result_history,
                outcome_status=str(result.status),
                exposure_manifest=getattr(result, "exposure_manifest", None),
            )
        if isinstance(result.usage, Mapping):
            state.usage.update(dict(result.usage))
        if result.status == "canceled":
            raise CoreRunCanceled()
        if result.status == "outcome_unknown":
            detail = dict(result.detail or {})
            raise CoreRunFailed(
                "outcome_unknown",
                str(detail.get("message") or "外部调用的结果未知，需要业务证据核对。"),
            )
        if result.status == "failed":
            detail = dict(result.detail or {})
            raise CoreRunFailed(
                str(detail.get("code") or "agent_failed"),
                str(detail.get("message") or ""),
            )
        return result
