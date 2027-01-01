"""One model request, with distinct metered attempts for disconnect and overflow recovery."""

from __future__ import annotations

import asyncio
import inspect
import time
import uuid
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Mapping, Sequence

from ..agent_core.types import AssistantMessage, StopReason, ToolCall
from ..agent_harness import HarnessEvent
from .dispatch_streams import (
    _CancelledBeforeDispatchStream,
    _ContextOverflowRecoveryStream,
    _ContextOverflowRejectedStream,
    _DisconnectRecoveryStream,
    _DispatchRefusedStream,
    _MeteredStream,
    _RequestUsageStream,
    _RunDeadlineStream,
    mark_dispatch_unknown,
)
from .request_budget import (
    BudgetRejectedStream,
    effective_provider_input_tokens,
    update_token_calibration_factor,
)
from .stream_diagnostics import public_stream_diagnostics

if TYPE_CHECKING:
    from .runner import CoreHarness, EventSink

MAX_CONTEXT_OVERFLOW_RETRIES_PER_REQUEST = 1
MAX_DISCONNECT_RETRIES_PER_REQUEST = 2
_TRANSIENT_DISCONNECT_ERROR_TOKENS = (
    "RemoteDisconnected",
    "ConnectionResetError",
    "BrokenPipeError",
    "IncompleteRead",
    "SSLEOFError",
)


def _has_visible_output_or_tool_call(message: AssistantMessage) -> bool:
    for block in message.content or ():
        block_type = getattr(block, "type", None)
        if block_type == "text" and str(getattr(block, "text", "") or ""):
            return True
        if isinstance(block, ToolCall) or block_type in {"tool_call", "toolCall"}:
            return True
    return False


def _retryable_disconnect_reason(
    final: AssistantMessage,
    diagnostics: Mapping[str, Any] | None,
) -> str | None:
    if final.stop_reason is not StopReason.ERROR:
        return None
    code, _, detail = str(final.error_message or "").partition(":")
    code = code.strip()
    close_reason = str((diagnostics or {}).get("close_reason") or "").strip()
    if code == "provider_failed" and (
        close_reason == "eof" or (not close_reason and "without a terminal frame (EOF)" in detail)
    ):
        return "eof"
    if code == "provider_unavailable":
        if "ConnectionRefusedError" in detail:
            return None
        if any(token in detail for token in _TRANSIENT_DISCONNECT_ERROR_TOKENS):
            return "transport_disconnect"
    return None


async def _sleep_with_cancel(
    delay_seconds: float,
    signal: Any,
    deadline_at: float | None,
) -> bool:
    """Sleep up to delay_seconds in cancellable slices; return False if cancelled or expired."""
    remaining = max(0.0, float(delay_seconds))
    while remaining > 0.0:
        if bool(getattr(signal, "cancelled", False)):
            return False
        if deadline_at is not None and time.time() >= deadline_at:
            return False
        step = min(0.05, remaining)
        await asyncio.sleep(step)
        remaining -= step
    if bool(getattr(signal, "cancelled", False)):
        return False
    if deadline_at is not None and time.time() >= deadline_at:
        return False
    return True


def _cancellation_requested(token: Any) -> str | None:
    """取消信号的读法：`cancelled` 为真就回一条给作者看的理由，否则 `None`。

    只按鸭子形状读（`cancelled`/`reason`）——孩子的信号是一个每次读都同步查账本的适配器，
    这里再包一层判断只会把「取消落地到下一次派发」之间的窗口放大。
    """

    if token is None or not bool(getattr(token, "cancelled", False)):
        return None
    reason = str(getattr(token, "reason", "") or "").strip()
    return f"cancelled: {reason}" if reason else "cancelled: 这一跑已取消，不再派发新的模型请求。"


def has_context_overflow_code(final: AssistantMessage) -> bool:
    error = final.error_message
    return (
        final.stop_reason == StopReason.ERROR
        and isinstance(error, str)
        and error.partition(":")[0].strip() == "provider_context_overflow"
    )


class ModelDispatch:
    """Keep retry counters and diagnostics local to this request, even on a shared harness."""

    def __init__(
        self,
        harness: CoreHarness,
        on_event: EventSink,
        model: Any,
        context: Any,
        options: Any,
        retry_delays: Sequence[float],
    ) -> None:
        self.harness = harness
        self.on_event = on_event
        self.model = model
        self.context = context
        self.options = dict(options or {})
        self.retry_delays = retry_delays
        self.overflow_projector = harness._overflow_projector or harness.context_projector
        self.request_id = uuid.uuid4().hex
        self.next_ordinal = 2
        self.retry_ordinal = 0
        self.retry_fingerprint: str | None = None

    async def _refuse(self, code: str, detail: str, retry: Mapping[str, Any] | None) -> str:
        fields = (
            {"deadline_at": self.harness._deadline_at}
            if retry is None
            else {**retry, "reason": "retry_dispatch_refused"}
        )
        await self.on_event(
            HarnessEvent(
                "request_budget",
                "dispatch_refused",
                {
                    **fields,
                    "dispatch_attempted": False,
                    "code": code,
                    "detail": detail,
                },
            )
        )
        return f"{code}: {detail}"

    async def _check_guard(self, retry: Mapping[str, Any] | None = None) -> str:
        guard = self.harness.dispatch_guard
        if guard is None:
            return ""
        try:
            refusal = str(guard() or "")
        except Exception as exc:
            refusal = f"dispatch_guard_failed: {type(exc).__name__}"
        if refusal:
            code, _, detail = refusal.partition(":")
            await self._refuse(code.strip(), detail.strip(), retry)
        return refusal

    async def _reserve(self, suffix: str, retry: Mapping[str, Any] | None = None) -> tuple[Any, str]:
        meter = self.harness.dispatch_meter
        if meter is None:
            return None, ""
        try:
            reservation = await meter.reserve(
                dispatch_identity=f"{self.request_id}:{suffix}",
                request_instance=self.request_id,
            )
        except Exception as exc:
            from .dispatch_metering import refusal_code

            return None, await self._refuse(refusal_code(exc), str(exc), retry)
        if reservation is None:
            # No fresh permission. Never replay a previously claimed dispatch.
            return None, await self._refuse(
                "dispatch_replayed",
                "this dispatch identity has no fresh permission to call the provider",
                retry,
            )
        return reservation, ""

    async def _open(
        self, context: Any, ordinal: int, reservation: Any, raw_estimated_tokens: int | None = None
    ) -> tuple[Any, Any]:
        meter = self.harness.dispatch_meter
        try:
            result = self.harness.stream_fn(
                self.model, context, self.harness._with_calibration_option(self.options)
            )
            raw = await result if inspect.isawaitable(result) else result
            stream = await self._track(raw, ordinal, raw_estimated_tokens=raw_estimated_tokens)
        except BaseException as exc:
            # Adapter entry can already have sent bytes, even if it never returned a stream.
            if reservation is not None:
                await mark_dispatch_unknown(meter, reservation, exc)
            raise
        if reservation is not None:
            stream = _MeteredStream(stream, meter=meter, reservation=reservation)
        return stream, raw

    async def start(self) -> Any:
        model = self.model
        cancellation = _cancellation_requested(self.harness._active_cancellation_token)
        if cancellation is not None:
            # 取消（跨进程的账本取消也算）在**请求发出之前**生效：不派发，回取消终态。
            await self.on_event(
                HarnessEvent(
                    "request_budget",
                    "canceled_before_dispatch",
                    {
                        "dispatch_attempted": False,
                        "reason": cancellation,
                        "deadline_at": self.harness._deadline_at,
                    },
                )
            )
            return _CancelledBeforeDispatchStream(model, cancellation)
        refusal = await self._check_guard()
        if refusal:
            return _DispatchRefusedStream(model, refusal)
        if self.harness._deadline_expired():
            # 期限到点：**不发**请求。超限的跑不许以「完成」收尾（PTR-R2 的宿主面）。
            await self.on_event(
                HarnessEvent(
                    "request_budget",
                    "max_runtime_exceeded",
                    {
                        "deadline_at": self.harness._deadline_at,
                        "run_deadline_seconds": self.harness.run_deadline_seconds,
                        "dispatch_attempted": False,
                    },
                )
            )
            return _RunDeadlineStream(model, self.harness._deadline_at)
        report = self.report = self._budget_report()
        accepted = report.get("fit") is not False
        await self.on_event(HarnessEvent("request_budget", "accepted" if accepted else "rejected", report))
        if not accepted:
            return BudgetRejectedStream(model, report)
        reservation, refusal = await self._reserve("1")
        if refusal:
            return _DispatchRefusedStream(model, refusal)
        initial_stream, raw = await self._open(self.context, 1, reservation)
        stream = _DisconnectRecoveryStream(initial_stream, raw, self._recover_disconnect, initial_ordinal=1)
        return _ContextOverflowRecoveryStream(stream, self._recover_overflow, self._on_retry_final)

    def _budget_report(self) -> dict[str, Any]:
        model = self.model
        messages = list(getattr(self.context, "messages", []) or ())
        facts = dict(self.harness._preparation_facts or {})
        report = self.harness._inspect_payload(model, messages, self.options)
        # This DTO contains counts and one-way payload fingerprints only.
        report = {
            **dict(report),
            "projection_attempted": bool(facts.get("projection_attempted")),
            "projection_applied": bool(facts.get("projection_applied")),
            "model_request_id": self.request_id,
            "provider": str(getattr(model, "provider", "") or ""),
            "model": str(getattr(model, "id", "") or getattr(model, "model", "") or ""),
            "request_ordinal": 1,
            "overflow_retry_count": 0,
            **(
                {"pre_projection_input_tokens": facts.get("pre_projection_input_tokens")}
                if facts.get("projection_attempted")
                and isinstance(facts.get("pre_projection_input_tokens"), int)
                else {}
            ),
        }
        if isinstance(facts.get("checkpoint_version"), int):
            report["checkpoint_version"] = facts["checkpoint_version"]
        if facts.get("projection_error"):
            report["projection_error"] = str(facts["projection_error"])
        if isinstance(facts.get("microcompact_folded_count"), int) and facts["microcompact_folded_count"] > 0:
            report["microcompact_folded_count"] = facts["microcompact_folded_count"]
            if isinstance(facts.get("microcompact_chars_saved"), int):
                report["microcompact_chars_saved"] = facts["microcompact_chars_saved"]
        return report

    async def _track(
        self,
        stream: Any,
        request_ordinal: int,
        *,
        raw_estimated_tokens: int | None = None,
    ) -> _RequestUsageStream:
        model = self.model
        report = self.report
        initial_raw_tokens = report.get("raw_estimated_input_tokens")
        if not isinstance(initial_raw_tokens, int) or isinstance(initial_raw_tokens, bool):
            initial_raw_tokens = report.get("estimated_input_tokens")

        await self.on_event(
            HarnessEvent(
                "context_dispatched",
                "dispatched",
                {
                    "model_request_id": self.request_id,
                    "request_ordinal": request_ordinal,
                },
            )
        )

        async def report_usage(final: AssistantMessage) -> None:
            diagnostics = public_stream_diagnostics(getattr(stream, "transport_diagnostics", None))
            if diagnostics:
                await self.on_event(
                    HarnessEvent(
                        "provider_stream_diagnostics",
                        "closed",
                        {
                            **diagnostics,
                            "model_request_id": self.request_id,
                            "request_ordinal": request_ordinal,
                        },
                    )
                )
            usage = getattr(final, "usage", None)
            input_tokens = getattr(usage, "input", None)
            if isinstance(input_tokens, int) and not isinstance(input_tokens, bool) and input_tokens >= 0:
                await self.on_event(
                    HarnessEvent(
                        "context_usage",
                        "corrected",
                        {
                            "model_request_id": self.request_id,
                            "request_ordinal": request_ordinal,
                            "input_tokens": input_tokens,
                        },
                    )
                )
            if getattr(final, "stop_reason", None) != StopReason.ERROR:
                observed_input = effective_provider_input_tokens(
                    usage,
                    provider=str(getattr(final, "provider", "") or getattr(model, "provider", "") or ""),
                    api=str(
                        getattr(final, "api", "")
                        or getattr(self.harness.stream_fn, "endpoint_kind", "")
                        or ""
                    ),
                )
                sample_raw = (
                    raw_estimated_tokens
                    if isinstance(raw_estimated_tokens, int) and not isinstance(raw_estimated_tokens, bool)
                    else initial_raw_tokens
                )
                if isinstance(sample_raw, int) and not isinstance(sample_raw, bool):
                    new_factor, updated = update_token_calibration_factor(
                        self.harness._token_calibration_factor,
                        raw_estimated_tokens=sample_raw,
                        provider_input_tokens=observed_input,
                        has_previous_sample=self.harness._token_calibration_samples > 0,
                    )
                    if updated:
                        self.harness._token_calibration_factor = new_factor
                        self.harness._token_calibration_samples += 1

        return _RequestUsageStream(stream, report_usage)

    async def _recover_disconnect(
        self,
        raw_stream: Any,
        current_ordinal: int,
        final: AssistantMessage,
        saw_visible_text: bool,
        saw_tool_call: bool,
        retry_index: int,
    ) -> tuple[Any, Any, int] | None:
        if retry_index > MAX_DISCONNECT_RETRIES_PER_REQUEST:
            return None
        signal = self.options.get("signal")
        if bool(getattr(signal, "cancelled", False)):
            return None
        if self.harness._deadline_at is not None and time.time() >= self.harness._deadline_at:
            return None
        if saw_visible_text or saw_tool_call or _has_visible_output_or_tool_call(final):
            return None
        diagnostics = public_stream_diagnostics(getattr(raw_stream, "transport_diagnostics", None))
        reason = _retryable_disconnect_reason(final, diagnostics)
        if reason is None:
            return None
        if await self._check_guard({"model_request_id": self.request_id, "request_ordinal": current_ordinal}):
            return None
        retry_ordinal = self.next_ordinal
        delay_seconds = (
            self.retry_delays[min(retry_index - 1, len(self.retry_delays) - 1)] if self.retry_delays else 0.0
        )
        error_code = str(final.error_message or "").partition(":")[0].strip()
        retry_payload: dict[str, Any] = {
            "model_request_id": self.request_id,
            "request_ordinal": current_ordinal,
            "next_request_ordinal": retry_ordinal,
            "retry_count": retry_index,
            "max_retries": MAX_DISCONNECT_RETRIES_PER_REQUEST,
            "delay_seconds": delay_seconds,
            "reason": reason,
            "error_code": error_code,
        }
        upstream_ids = diagnostics.get("upstream_request_ids")
        if isinstance(upstream_ids, Mapping) and upstream_ids:
            retry_payload["upstream_request_ids"] = dict(upstream_ids)
        await self.on_event(HarnessEvent("provider_stream_retry", "retrying", retry_payload))
        if not await _sleep_with_cancel(delay_seconds, signal, self.harness._deadline_at):
            return None
        reservation, refusal = await self._reserve(
            f"disconnect:{retry_index}",
            {
                "model_request_id": self.request_id,
                "request_ordinal": retry_ordinal,
            },
        )
        if refusal:
            return None
        self.next_ordinal = retry_ordinal + 1
        stream, raw = await self._open(self.context, retry_ordinal, reservation)
        return stream, raw, retry_ordinal

    async def _recover_overflow(self, final: AssistantMessage, saw_frame: bool) -> Any | None:
        model, context, report = self.model, self.context, self.report
        project_context = self.overflow_projector
        if not has_context_overflow_code(final):
            return None

        signal = self.options.get("signal")
        canceled = bool(getattr(signal, "cancelled", False))
        clean_rejection = not saw_frame and not final.content and not canceled
        dispatched_ordinal = max(1, int(self.next_ordinal) - 1)

        def try_microcompact_fallback() -> tuple[list[Any], dict[str, Any]] | None:
            from ..agent_context_compaction import microcompact_core_messages

            mc_messages, mc_stats = microcompact_core_messages(
                list(context.messages),
                keep_recent_tool_results=2,
                min_chars_to_fold=800,
            )
            if not mc_stats["applied"]:
                return None
            mc_report = self.harness._inspect_payload(model, mc_messages, self.options)
            original_tokens = report.get("estimated_input_tokens")
            compacted_tokens = mc_report.get("estimated_input_tokens")
            if (
                mc_report.get("payload_fingerprint") != report.get("payload_fingerprint")
                and isinstance(original_tokens, int)
                and isinstance(compacted_tokens, int)
                and compacted_tokens < original_tokens
            ):
                return mc_messages, mc_stats
            return None

        mc_fallback: tuple[list[Any], dict[str, Any]] | None = None
        if (
            clean_rejection
            and not callable(project_context)
            and MAX_CONTEXT_OVERFLOW_RETRIES_PER_REQUEST >= 1
        ):
            mc_fallback = try_microcompact_fallback()

        provider_report = {
            "model_request_id": self.request_id,
            "request_ordinal": dispatched_ordinal,
            "overflow_retry_count": 0,
            "provider_error_code": "provider_context_overflow",
            "payload_fingerprint": report.get("payload_fingerprint"),
            "retry_eligible": clean_rejection and (callable(project_context) or mc_fallback is not None),
        }
        await self.on_event(HarnessEvent("request_budget", "context_overflow", provider_report))
        if not clean_rejection or MAX_CONTEXT_OVERFLOW_RETRIES_PER_REQUEST < 1:
            return None

        projection_report = {
            **dict(report),
            "fit": False,
            "reason": "provider_context_overflow",
            "provider_error_code": "provider_context_overflow",
            "model_request_id": self.request_id,
            "request_ordinal": dispatched_ordinal,
            "overflow_retry_count": 0,
        }
        projected_messages: Any = None
        recovery_mc_stats: dict[str, Any] | None = None
        if callable(project_context):
            try:
                projected_messages = await project_context(
                    list(context.messages),
                    list(self.harness._active_user_messages),
                    model,
                    projection_report,
                    signal,
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                await self.on_event(
                    HarnessEvent(
                        "request_budget",
                        "retry_rejected",
                        {
                            **provider_report,
                            "reason": "context_projection_failed",
                            "retry_ordinal": dispatched_ordinal + 1,
                            "dispatch_attempted": False,
                        },
                    )
                )
                return None
        if projected_messages is None and not bool(getattr(signal, "cancelled", False)):
            fallback = mc_fallback if mc_fallback is not None else try_microcompact_fallback()
            if fallback is not None:
                projected_messages, recovery_mc_stats = fallback
        if projected_messages is None or bool(getattr(signal, "cancelled", False)):
            await self.on_event(
                HarnessEvent(
                    "request_budget",
                    "retry_rejected",
                    {
                        **provider_report,
                        "reason": "context_projection_unavailable",
                        "retry_ordinal": dispatched_ordinal + 1,
                        "dispatch_attempted": False,
                    },
                )
            )
            return None

        projected_messages = list(projected_messages)
        retry_context = replace(context, messages=tuple(projected_messages))
        retry_report = self.harness._inspect_payload(model, list(projected_messages), self.options)
        retry_report = {
            **dict(retry_report),
            "model_request_id": self.request_id,
            "provider": str(getattr(model, "provider", "") or ""),
            "model": str(getattr(model, "id", "") or getattr(model, "model", "") or ""),
            "request_ordinal": dispatched_ordinal + 1,
            "overflow_retry_count": 1,
            "projection_attempted": True,
            "projection_applied": True,
            "reason": "provider_context_overflow",
        }
        if recovery_mc_stats is not None and recovery_mc_stats.get("folded_count", 0) > 0:
            retry_report["microcompact_folded_count"] = int(recovery_mc_stats["folded_count"])
            retry_report["microcompact_chars_saved"] = int(recovery_mc_stats["chars_saved"])
        fingerprint = retry_report.get("payload_fingerprint")
        self.retry_fingerprint = str(fingerprint) if isinstance(fingerprint, str) else None
        if retry_report.get("fit") is False:
            await self.on_event(
                HarnessEvent(
                    "request_budget",
                    "retry_rejected",
                    {
                        **retry_report,
                        "reason": "projected_context_still_over_budget",
                        "dispatch_attempted": False,
                    },
                )
            )
            return _ContextOverflowRejectedStream()
        if retry_report.get("payload_fingerprint") == report.get("payload_fingerprint"):
            await self.on_event(
                HarnessEvent(
                    "request_budget",
                    "retry_rejected",
                    {
                        **retry_report,
                        "reason": "context_projection_unchanged_request",
                        "overflow_retry_count": 0,
                        "dispatch_attempted": False,
                    },
                )
            )
            return None
        if bool(getattr(signal, "cancelled", False)):
            await self.on_event(
                HarnessEvent(
                    "request_budget",
                    "retry_rejected",
                    {
                        **retry_report,
                        "reason": "canceled_before_retry_dispatch",
                        "overflow_retry_count": 0,
                        "dispatch_attempted": False,
                    },
                )
            )
            return None
        if await self._check_guard(retry_report):
            return None
        if self.harness._deadline_expired():
            await self.on_event(
                HarnessEvent(
                    "request_budget",
                    "retry_rejected",
                    {
                        **retry_report,
                        "reason": "max_runtime_exceeded",
                        "overflow_retry_count": 0,
                        "dispatch_attempted": False,
                        "deadline_at": self.harness._deadline_at,
                    },
                )
            )
            return None
        retry_ordinal = self.next_ordinal
        reservation, refusal = await self._reserve(
            "overflow:1",
            {
                **retry_report,
                "model_request_id": self.request_id,
                "request_ordinal": retry_ordinal,
            },
        )
        if refusal:
            return None
        await self.on_event(HarnessEvent("request_budget", "accepted", retry_report))
        self.retry_ordinal = retry_ordinal
        self.next_ordinal = retry_ordinal + 1
        stream, _ = await self._open(
            retry_context, retry_ordinal, reservation, retry_report.get("raw_estimated_input_tokens")
        )
        return stream

    async def _on_retry_final(self, final: AssistantMessage) -> None:
        if not self.retry_ordinal or not has_context_overflow_code(final):
            return
        await self.on_event(
            HarnessEvent(
                "request_budget",
                "context_overflow_retry_exhausted",
                {
                    "model_request_id": self.request_id,
                    "request_ordinal": self.retry_ordinal,
                    "overflow_retry_count": 1,
                    "provider_error_code": "provider_context_overflow",
                    "payload_fingerprint": self.retry_fingerprint,
                },
            )
        )
