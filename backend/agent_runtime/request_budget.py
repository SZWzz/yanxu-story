"""Conservative request-budget checks for complete model payloads."""

from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass
from threading import RLock
from typing import Any, Mapping

from ..agent_core.types import AssistantMessage, StopReason
from ..agent_context_policy import ContextPolicy, resolve_context_policy
from ..context_builder import estimate_context_tokens

__all__ = [
    "BudgetRejectedStream",
    "MAX_TOKEN_CALIBRATION_FACTOR",
    "MIN_CALIBRATION_SAMPLE_TOKENS",
    "MIN_TOKEN_CALIBRATION_FACTOR",
    "RequestBudgetAssessment",
    "RequestBudgetExceeded",
    "assess_request_budget",
    "clamp_calibration_factor",
    "effective_provider_input_tokens",
    "inspect_request_budget",
    "request_budget_error_message",
    "update_token_calibration_factor",
]

MIN_TOKEN_CALIBRATION_FACTOR = 0.65
MAX_TOKEN_CALIBRATION_FACTOR = 1.50
MIN_CALIBRATION_SAMPLE_TOKENS = 500


def clamp_calibration_factor(value: float | None) -> float:
    """Normalize a calibration multiplier into the safe bounded range."""
    if value is None or isinstance(value, bool):
        return 1.0
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(numeric) or numeric <= 0.0:
        return 1.0
    return max(MIN_TOKEN_CALIBRATION_FACTOR, min(MAX_TOKEN_CALIBRATION_FACTOR, numeric))


def update_token_calibration_factor(
    current_factor: float,
    *,
    raw_estimated_tokens: int,
    provider_input_tokens: int | None,
    has_previous_sample: bool = False,
) -> tuple[float, bool]:
    """Update the per-run estimator multiplier from one provider input count."""
    safe_current = clamp_calibration_factor(current_factor)
    if (
        isinstance(provider_input_tokens, bool)
        or not isinstance(provider_input_tokens, int)
        or provider_input_tokens <= 0
        or isinstance(raw_estimated_tokens, bool)
        or not isinstance(raw_estimated_tokens, int)
        or raw_estimated_tokens < MIN_CALIBRATION_SAMPLE_TOKENS
    ):
        return safe_current, False
    observed = clamp_calibration_factor(provider_input_tokens / raw_estimated_tokens)
    if has_previous_sample:
        blended = 0.5 * safe_current + 0.5 * observed
    else:
        blended = 0.3 * 1.0 + 0.7 * observed
    return round(clamp_calibration_factor(blended), 4), True


def effective_provider_input_tokens(
    usage: Any,
    *,
    provider: str = "",
    api: str = "",
) -> int | None:
    """Return total prompt tokens billed by the provider without double-counting cache hits.

    OpenAI Chat Completions / Responses include ``cached_tokens`` inside
    ``prompt_tokens`` / ``input_tokens``, whereas Anthropic Messages reports
    only uncached tokens in ``input_tokens`` alongside separate
    ``cache_read_input_tokens`` and ``cache_creation_input_tokens`` fields.
    """
    if usage is None:
        return None

    def _nonneg_int(attr: str) -> int | None:
        value = getattr(usage, attr, None)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
        return None

    raw_input = _nonneg_int("input")
    cache_read = _nonneg_int("cache_read")
    cache_write = _nonneg_int("cache_write")

    api_norm = str(api or "").strip().lower()
    provider_norm = str(provider or "").strip().lower()
    is_anthropic = (
        api_norm == "anthropic-messages"
        or "anthropic" in api_norm
        or "anthropic" in provider_norm
        or cache_write is not None
    )
    if is_anthropic:
        if raw_input is None and cache_read is None and cache_write is None:
            return None
        return (raw_input or 0) + (cache_read or 0) + (cache_write or 0)
    return raw_input


_MESSAGE_WEIGHT_CACHE_LIMIT = 4096
_MESSAGE_WEIGHT_CACHE: OrderedDict[tuple[int, bytes], int] = OrderedDict()
_MESSAGE_WEIGHT_CACHE_LOCK = RLock()
_MESSAGE_WEIGHT_CACHE_HITS = 0
_MESSAGE_WEIGHT_CACHE_MISSES = 0


def _weight_quarters(text: str) -> int:
    """Return the existing local counter's unrounded weight in quarter-tokens."""
    return sum(
        4 if unicodedata.east_asian_width(char) in {"W", "F"} else 1
        for char in text
    )


def _message_weight_quarters(serialized: str) -> int:
    """Cache one immutable wire-message measurement by its canonical content hash."""
    global _MESSAGE_WEIGHT_CACHE_HITS, _MESSAGE_WEIGHT_CACHE_MISSES
    encoded = serialized.encode("utf-8")
    key = (len(encoded), hashlib.sha256(encoded).digest())
    with _MESSAGE_WEIGHT_CACHE_LOCK:
        cached = _MESSAGE_WEIGHT_CACHE.get(key)
        if cached is not None:
            _MESSAGE_WEIGHT_CACHE.move_to_end(key)
            _MESSAGE_WEIGHT_CACHE_HITS += 1
            return cached
        _MESSAGE_WEIGHT_CACHE_MISSES += 1

    weight = _weight_quarters(serialized)
    with _MESSAGE_WEIGHT_CACHE_LOCK:
        _MESSAGE_WEIGHT_CACHE[key] = weight
        _MESSAGE_WEIGHT_CACHE.move_to_end(key)
        while len(_MESSAGE_WEIGHT_CACHE) > _MESSAGE_WEIGHT_CACHE_LIMIT:
            _MESSAGE_WEIGHT_CACHE.popitem(last=False)
    return weight


def _clear_message_weight_cache() -> None:
    global _MESSAGE_WEIGHT_CACHE_HITS, _MESSAGE_WEIGHT_CACHE_MISSES
    with _MESSAGE_WEIGHT_CACHE_LOCK:
        _MESSAGE_WEIGHT_CACHE.clear()
        _MESSAGE_WEIGHT_CACHE_HITS = 0
        _MESSAGE_WEIGHT_CACHE_MISSES = 0


def _message_weight_cache_info() -> dict[str, int]:
    with _MESSAGE_WEIGHT_CACHE_LOCK:
        return {
            "hits": _MESSAGE_WEIGHT_CACHE_HITS,
            "misses": _MESSAGE_WEIGHT_CACHE_MISSES,
            "size": len(_MESSAGE_WEIGHT_CACHE),
        }


def _estimate_payload_tokens(payload: Mapping[str, Any]) -> tuple[int, str]:
    """Count the exact canonical envelope while reusing immutable message weights."""
    # The actual provider payload uses string keys. Preserve the old serializer
    # behavior for any nonstandard mapping that cannot be assembled this way.
    if any(not isinstance(key, str) for key in payload):
        serialized = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return estimate_context_tokens(serialized), hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    dump = lambda value: json.dumps(  # noqa: E731 - keeps serializer options identical below
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    total_quarters = 0
    fingerprint = hashlib.sha256()

    def add(serialized: str, *, cached: bool = False) -> None:
        nonlocal total_quarters
        encoded = serialized.encode("utf-8")
        fingerprint.update(encoded)
        total_quarters += _message_weight_quarters(serialized) if cached else _weight_quarters(serialized)

    add("{")
    for field_index, key in enumerate(sorted(payload)):
        if field_index:
            add(",")
        add(dump(key))
        add(":")
        value = payload[key]
        if key in {"messages", "input"} and isinstance(value, list):
            add("[")
            for message_index, message in enumerate(value):
                if message_index:
                    add(",")
                add(dump(message), cached=True)
            add("]")
        else:
            add(dump(value))
    add("}")
    return (total_quarters + 3) // 4, fingerprint.hexdigest()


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
    safety_margin_tokens: int = 512,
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


def inspect_request_budget(
    payload: Mapping[str, Any],
    *,
    context_window: int | None,
    context_policy: ContextPolicy | None = None,
    calibration_factor: float = 1.0,
) -> dict[str, Any]:
    """Estimate the complete input payload, output reserve, and protocol margin.

    `max_tokens` is read from the payload actually being dispatched. The
    serialized input includes messages, tool declarations, and wire envelope
    fields, so schema growth and CJK text are counted by the same estimator.
    """

    window = int(context_window or 0)
    output_fields = ("max_tokens", "max_completion_tokens", "max_output_tokens")
    input_payload = {key: value for key, value in payload.items() if key not in output_fields}
    raw_input_tokens, fingerprint = _estimate_payload_tokens(input_payload)
    factor = clamp_calibration_factor(calibration_factor)
    if factor != 1.0 and raw_input_tokens > 0:
        input_tokens = max(1, int(math.ceil(raw_input_tokens * factor)))
    else:
        input_tokens = raw_input_tokens
    raw_messages = input_payload.get("messages")
    if not isinstance(raw_messages, list):
        raw_messages = input_payload.get("input")
    messages = raw_messages if isinstance(raw_messages, list) else []
    message_count = len(messages) if isinstance(raw_messages, list) else int(isinstance(raw_messages, str) and bool(raw_messages))
    role_counts: dict[str, int] = {}
    for message in messages:
        if not isinstance(message, Mapping):
            continue
        role = message.get("role")
        if isinstance(role, str) and role in {
            "system", "developer", "user", "assistant", "tool", "toolResult", "tool_result"
        }:
            normalized_role = "tool_result" if role in {"tool", "toolResult", "tool_result"} else role
        else:
            item_type = message.get("type")
            if not isinstance(item_type, str) or item_type not in {"function_call_output", "tool_result"}:
                continue
            normalized_role = "tool_result"
        role_counts[normalized_role] = role_counts.get(normalized_role, 0) + 1
    raw_tools = input_payload.get("tools")
    tool_count = len(raw_tools) if isinstance(raw_tools, list) else 0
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
    policy = context_policy or resolve_context_policy(
        window if window > 0 else None,
        output_tokens=output_reserve or None,
    )
    output_reserve = policy.reserve_tokens
    safety_reserve = policy.safety_tokens if window > 0 else 0
    estimated_total = input_tokens + output_reserve + safety_reserve
    report: dict[str, Any] = {
        "fit": estimated_total <= window if window > 0 else None,
        "estimated": True,
        "measurement_source": "local_payload_counter",
        "measurement_algorithm": "context_token_estimator_v1",
        "context_window": window or None,
        "estimated_input_tokens": input_tokens,
        "raw_estimated_input_tokens": raw_input_tokens,
        # Shape-only diagnostics make it possible to tell whether prior turns
        # survived history bounding without persisting prompt/tool contents.
        "input_message_count": message_count,
        "input_message_role_counts": role_counts,
        "tool_definition_count": tool_count,
        "output_reserve": output_reserve,
        "safety_reserve": safety_reserve,
        "estimated_total": estimated_total,
        "payload_fingerprint": fingerprint,
    }
    if factor != 1.0:
        report["calibration_factor"] = factor
    return report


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
