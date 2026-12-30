"""One token-window policy shared by Agent preparation and provider dispatch."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


DEFAULT_RESERVE_TOKENS = 16_384
DEFAULT_SAFETY_TOKENS = 512
DEFAULT_KEEP_RECENT_TOKENS = 20_000
DEFAULT_SUMMARY_MAX_TOKENS = 4_096
DEFAULT_SUMMARY_MAX_CALLS = 32
DEFAULT_SUMMARY_MAX_LEVELS = 3
DEFAULT_SUMMARY_DEADLINE_SECONDS = 300
DEFAULT_MAX_REBASE_ATTEMPTS = 2
DEFAULT_OVERFLOW_RETRY_LIMIT = 1
DEFAULT_SOFT_COMPACTION_MIN_WINDOW = 100_000
DEFAULT_SOFT_COMPACTION_RATIO = 0.75
DEFAULT_SOFT_COMPACTION_MAX_TOKENS = 140_000

_POLICY_FIELDS = frozenset(
    {
        "enabled",
        "reserve_tokens",
        "safety_tokens",
        "keep_recent_tokens",
        "summary_max_tokens",
        "summary_max_calls",
        "summary_max_levels",
        "summary_deadline_seconds",
        "max_rebase_attempts",
        "overflow_retry_limit",
        "soft_compaction_tokens",
    }
)
_NONNEGATIVE_FIELDS = frozenset(
    {"keep_recent_tokens", "max_rebase_attempts", "overflow_retry_limit"}
)


class ContextPolicyError(ValueError):
    """An explicit context policy cannot fit its output reserve in the model window."""


@dataclass(frozen=True)
class ContextBudgetDecision:
    input_tokens: int
    trigger_threshold: int | None
    needs_compaction: bool | None
    dispatch_allowed: bool | None


@dataclass(frozen=True)
class ContextPolicy:
    enabled: bool
    context_window: int | None
    output_tokens: int
    reserve_tokens: int
    safety_tokens: int
    keep_recent_tokens: int
    summary_max_tokens: int
    summary_max_calls: int
    summary_max_levels: int
    summary_deadline_seconds: int
    max_rebase_attempts: int
    overflow_retry_limit: int
    soft_compaction_tokens: int | None = None

    @property
    def trigger_threshold(self) -> int | None:
        if self.context_window is None:
            return None
        return self.context_window - self.reserve_tokens - self.safety_tokens

    @property
    def effective_soft_threshold(self) -> int | None:
        if not self.enabled or self.trigger_threshold is None:
            return None
        if self.soft_compaction_tokens is not None:
            return min(self.trigger_threshold, self.soft_compaction_tokens)
        if self.context_window is not None and self.context_window >= DEFAULT_SOFT_COMPACTION_MIN_WINDOW:
            scaled = max(
                64_000,
                min(
                    DEFAULT_SOFT_COMPACTION_MAX_TOKENS,
                    int(self.context_window * DEFAULT_SOFT_COMPACTION_RATIO),
                ),
            )
            return min(self.trigger_threshold, scaled)
        return self.trigger_threshold

    def needs_soft_compaction(self, input_tokens: int) -> bool:
        if isinstance(input_tokens, bool) or not isinstance(input_tokens, int) or input_tokens < 0:
            raise ValueError("input_tokens must be a nonnegative integer")
        threshold = self.effective_soft_threshold
        return bool(self.enabled and threshold is not None and input_tokens > threshold)

    def decide(self, input_tokens: int) -> ContextBudgetDecision:
        if isinstance(input_tokens, bool) or not isinstance(input_tokens, int) or input_tokens < 0:
            raise ValueError("input_tokens must be a nonnegative integer")
        threshold = self.trigger_threshold
        if threshold is None:
            return ContextBudgetDecision(input_tokens, None, None, None)
        needs_compaction = input_tokens > threshold
        return ContextBudgetDecision(
            input_tokens=input_tokens,
            trigger_threshold=threshold,
            needs_compaction=needs_compaction,
            dispatch_allowed=not needs_compaction,
        )


def resolve_context_policy(
    context_window: int | None,
    *,
    output_tokens: int | None,
    provider: str = "",
    model: str = "",
    global_overrides: Mapping[str, Any] | None = None,
    model_overrides: Mapping[str, Any] | None = None,
) -> ContextPolicy:
    """Resolve defaults, global settings, and an exact provider/model override.

    Wildcards and partial model names are intentionally ignored. The configured
    reserve is a floor; the request's actual output cap can only raise it.
    """

    window = _optional_positive_int(context_window, "context_window")
    explicit_output = _optional_positive_int(output_tokens, "output_tokens")

    values: dict[str, Any] = {
        "enabled": True,
        "reserve_tokens": DEFAULT_RESERVE_TOKENS,
        "safety_tokens": DEFAULT_SAFETY_TOKENS,
        "keep_recent_tokens": DEFAULT_KEEP_RECENT_TOKENS,
        "summary_max_tokens": DEFAULT_SUMMARY_MAX_TOKENS,
        "summary_max_calls": DEFAULT_SUMMARY_MAX_CALLS,
        "summary_max_levels": DEFAULT_SUMMARY_MAX_LEVELS,
        "summary_deadline_seconds": DEFAULT_SUMMARY_DEADLINE_SECONDS,
        "max_rebase_attempts": DEFAULT_MAX_REBASE_ATTEMPTS,
        "overflow_retry_limit": DEFAULT_OVERFLOW_RETRY_LIMIT,
        "soft_compaction_tokens": None,
    }
    global_values = _validated_overrides(global_overrides, "global")
    values.update(global_values)

    key = f"{str(provider or '').strip().lower()}/{str(model or '').strip()}"
    exact_override = (model_overrides or {}).get(key)
    exact_values = _validated_overrides(exact_override, key) if exact_override is not None else {}
    values.update(exact_values)

    reserve_was_configured = "reserve_tokens" in global_values or "reserve_tokens" in exact_values
    if window is not None:
        default_output = min(DEFAULT_RESERVE_TOKENS, max(256, window // 5))
    else:
        default_output = DEFAULT_RESERVE_TOKENS
    effective_output = explicit_output or default_output

    configured_reserve = int(values["reserve_tokens"])
    if window is not None and not reserve_was_configured:
        configured_reserve = min(DEFAULT_RESERVE_TOKENS, max(256, window // 5))
    reserve = max(configured_reserve, effective_output)
    safety = int(values["safety_tokens"])
    if window is not None and reserve + safety >= window:
        raise ContextPolicyError(
            f"output/reserve ({reserve}) and safety ({safety}) do not fit model window ({window})"
        )

    return ContextPolicy(
        enabled=bool(values["enabled"]),
        context_window=window,
        output_tokens=effective_output,
        reserve_tokens=reserve,
        safety_tokens=safety,
        keep_recent_tokens=int(values["keep_recent_tokens"]),
        summary_max_tokens=int(values["summary_max_tokens"]),
        summary_max_calls=int(values["summary_max_calls"]),
        summary_max_levels=int(values["summary_max_levels"]),
        summary_deadline_seconds=int(values["summary_deadline_seconds"]),
        max_rebase_attempts=int(values["max_rebase_attempts"]),
        overflow_retry_limit=int(values["overflow_retry_limit"]),
        soft_compaction_tokens=(
            int(values["soft_compaction_tokens"])
            if values["soft_compaction_tokens"] is not None
            else None
        ),
    )


def normalize_context_policy_options(value: Mapping[str, Any] | None) -> dict[str, Any]:
    """Validate and normalize the persisted global/exact-model policy shape."""

    if value is None:
        value = {}
    if not isinstance(value, Mapping):
        raise ContextPolicyError("context_policy_options must be an object")
    unknown = set(value) - {"global", "models"}
    if unknown:
        raise ContextPolicyError(
            f"context_policy_options has unknown sections: {', '.join(sorted(map(str, unknown)))}"
        )

    global_values = _validated_overrides(value.get("global"), "global")
    raw_models = value.get("models", {})
    if not isinstance(raw_models, Mapping):
        raise ContextPolicyError("context_policy_options.models must be an object")
    model_values: dict[str, dict[str, Any]] = {}
    for raw_key, raw_override in raw_models.items():
        if not isinstance(raw_key, str) or "/" not in raw_key:
            raise ContextPolicyError("model policy keys must use provider/model form")
        provider, model = raw_key.split("/", 1)
        provider = provider.strip().lower()
        model = model.strip()
        if not provider or not model or "*" in provider or "*" in model:
            raise ContextPolicyError("model policy keys must name an exact provider/model")
        key = f"{provider}/{model}"
        if key in model_values:
            raise ContextPolicyError(f"duplicate model policy key: {key}")
        model_values[key] = _validated_overrides(raw_override, key)
    return {"global": global_values, "models": model_values}


def _validated_overrides(value: Mapping[str, Any] | None, label: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ContextPolicyError(f"{label} context policy must be an object")
    unknown = set(value) - _POLICY_FIELDS
    if unknown:
        raise ContextPolicyError(f"{label} context policy has unknown fields: {', '.join(sorted(unknown))}")
    checked: dict[str, Any] = {}
    for name, raw in value.items():
        if name == "enabled":
            if not isinstance(raw, bool):
                raise ContextPolicyError(f"{label} enabled must be a boolean")
            checked[name] = raw
            continue
        if name == "soft_compaction_tokens" and raw is None:
            checked[name] = None
            continue
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise ContextPolicyError(f"{label} {name} must be an integer")
        minimum = 0 if name in _NONNEGATIVE_FIELDS else 1
        if raw < minimum:
            raise ContextPolicyError(f"{label} {name} must be at least {minimum}")
        checked[name] = raw
    return checked


def _optional_positive_int(value: Any, label: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ContextPolicyError(f"{label} must be a positive integer or unknown")
    return value
