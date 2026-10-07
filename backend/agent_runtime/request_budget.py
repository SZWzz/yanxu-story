"""Conservative local gate for the final serialized model request.

The estimate uses StoryIDE's existing CJK-aware packing estimator. It is a
dispatch safety check, not a provider tokenizer or billing measurement.
Reports contain counts and a one-way payload fingerprint only; never request
text, tool schemas, headers, or credentials.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Mapping

from ..agent_core.types import AssistantMessage, StopReason
from ..context_builder import estimate_context_tokens

__all__ = [
    "BudgetRejectedStream",
    "RequestBudgetExceeded",
    "inspect_request_budget",
    "request_budget_error_message",
]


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
    input_payload = {key: value for key, value in payload.items() if key != "max_tokens"}
    serialized = json.dumps(
        input_payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    input_tokens = estimate_context_tokens(serialized)
    raw_output = payload.get("max_tokens")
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
