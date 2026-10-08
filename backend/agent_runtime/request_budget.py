"""Conservative, provider-independent budget checks for complete model payloads."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping

from backend.context_builder import estimate_context_tokens

__all__ = ["RequestBudgetAssessment", "assess_request_budget"]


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
