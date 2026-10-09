"""Conservative request-budget checks for complete model payloads."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any, Mapping

from ..agent_core.types import AssistantMessage, StopReason
from ..context_builder import estimate_context_tokens

__all__ = ["BudgetRejectedStream", "RequestBudgetAssessment", "RequestBudgetExceeded", "assess_request_budget", "inspect_request_budget", "request_budget_error_message"]

@dataclass(frozen=True)
class RequestBudgetAssessment:
    """A safe estimate of the payload, generation reserve, and safety margin."""

    context_window: int | None
    message_tokens: int
    tool_tokens: int
    request_tokens: int
    output_reserve_tokens: int
    safety_margin_tokens: int
    total_tokens: int
    remaining_tokens: int | None
    overflow_tokens: int
    within_budget: bool | None


def assess_request_budget(
    payload: Mapping[str, Any],
    *,
    context_window: int | None,
    output_reserve_tokens: int,
    safety_margin_tokens: int = 256,
) -> RequestBudgetAssessment:
    """Estimate all messages and tool declarations before provider dispatch.

    The project's tokenizer-free estimator intentionally counts wide East Asian
    characters conservatively. ``within_budget=None`` means the provider model
    supplied no usable context-window metadata; unknown capacity is never
    represented as a confirmed pass.
    """

    window = _positive_int(context_window)
    output_reserve = _nonnegative_int(output_reserve_tokens, "output_reserve_tokens")
    safety_margin = _nonnegative_int(safety_margin_tokens, "safety_margin_tokens")

    request_payload = {
        key: value
        for key, value in payload.items()
        if key not in {"max_tokens", "max_completion_tokens", "max_output_tokens"}
    }
    messages = payload.get("messages", [])
    tools = payload.get("tools", [])
    message_tokens = _estimate(messages)
    tool_tokens = _estimate(tools) if tools else 0
    # Count every serialized wire field except the output cap, which is already
    # represented by ``output_reserve_tokens``. This includes framing, model,
    # reasoning options, messages, and all tool schemas.
    request_tokens = _estimate(request_payload)
    total_tokens = request_tokens + output_reserve + safety_margin
    remaining = window - total_tokens if window is not None else None
    within_budget = remaining >= 0 if remaining is not None else None
    return RequestBudgetAssessment(
        context_window=window,
        message_tokens=message_tokens,
        tool_tokens=tool_tokens,
        request_tokens=request_tokens,
        output_reserve_tokens=output_reserve,
        safety_margin_tokens=safety_margin,
        total_tokens=total_tokens,
        remaining_tokens=remaining,
        overflow_tokens=max(0, -remaining) if remaining is not None else 0,
        within_budget=within_budget,
    )


def _estimate(value: Any) -> int:
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return estimate_context_tokens(serialized)


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _nonnegative_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label} must be a nonnegative integer")
    return value


class RequestBudgetExceeded(ValueError):
    """Internal signal raised when the final payload cannot fit its window."""

    def __init__(self, report: Mapping[str, Any]) -> None:
        self.report = {str(key): value for key, value in report.items()}
        super().__init__(request_budget_error_message(self.report))


def inspect_request_budget(payload: Mapping[str, Any], *, context_window: int | None) -> dict[str, Any]:
    """Estimate the complete input payload, output reserve, and protocol margin.

    `max_tokens` is read from the payload actually being dispatched. The
    serialized input includes messages, tool declarations, and wire envelope
    fields, so schema growth and CJK text are counted by the same estimator.
    """

    window = int(context_window or 0)
    output_fields = ("max_tokens", "max_completion_tokens", "max_output_tokens")
    input_payload = {key: value for key, value in payload.items() if key not in output_fields}
    serialized = json.dumps(
        input_payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    input_tokens = estimate_context_tokens(serialized)
    raw_output = next(
        (
            payload.get(name)
            for name in output_fields
            if isinstance(payload.get(name), int)
            and not isinstance(payload.get(name), bool)
            and payload.get(name) > 0
        ),
        None,
    )
    output_reserve = (
        int(raw_output)
        if isinstance(raw_output, int) and not isinstance(raw_output, bool) and raw_output > 0
        else 0
    )
    safety_reserve = max(512, math.ceil(window * 0.05)) if window > 0 else 0
    estimated_total = input_tokens + output_reserve + safety_reserve
    fingerprint = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return {
        "fit": estimated_total <= window if window > 0 else None,
        "estimated": True,
        "context_window": window or None,
        "estimated_input_tokens": input_tokens,
        "output_reserve": output_reserve,
        "safety_reserve": safety_reserve,
        "estimated_total": estimated_total,
        "payload_fingerprint": fingerprint,
    }


def request_budget_error_message(report: Mapping[str, Any]) -> str:
    window = int(report.get("context_window") or 0)
    return (
        "本地保守估算发现模型请求超出上下文窗口："
        f"输入约 {int(report.get('estimated_input_tokens') or 0)} tokens，"
        f"输出预留 {int(report.get('output_reserve') or 0)}，"
        f"协议余量 {int(report.get('safety_reserve') or 0)}，"
        f"合计约 {int(report.get('estimated_total') or 0)} / {window}。"
        "请缩小本次任务或选择更大上下文的模型。"
    )


class BudgetRejectedStream:
    """A normal core stream result for a local pre-dispatch rejection."""

    def __init__(self, model: Any, report: Mapping[str, Any]) -> None:
        self._result = AssistantMessage(
            provider=str(getattr(model, "provider", "") or ""),
            model=str(getattr(model, "id", "") or ""),
            stop_reason=StopReason.ERROR,
            error_message=f"request_budget_exceeded: {request_budget_error_message(report)}",
        )

    async def __aiter__(self):
        yield {"type": "error"}

    async def result(self) -> AssistantMessage:
        return self._result
