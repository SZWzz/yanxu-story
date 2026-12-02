"""Neutral tool results: recognize them at the *host* settle boundary (YMC04).

The MCP adapter answers with a ``ToolExecutionResult`` whose ``state`` is a
``yanxu_harness.tools.EffectState``. Two host layers used to flatten that: the host
gateway journaled every returned value as ``applied``, and the delegated harness
backend recorded every returned value as ``SUCCEEDED``. Both are wrong for the same
reason — "the handler returned" is not "the effect happened".

This module is the one place that answers "what did this value *claim*", by
duck-typing the neutral shape (so no new import edge into the adapter):

* ``SUCCEEDED`` → applied / succeeded;
* ``FAILED``    → failed (never "rolled back", never a retry);
* ``UNKNOWN``   → unknown, which blocks further dispatch and further model turns;
* ``CANCELLED`` → no dispatch (the adapter only returns this before sending);
* ``DEFERRED`` / ``REJECTED`` / ``INVALID_ARGS`` → their host vocabulary.

Nothing here decides policy or touches the ledger; callers own that.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from yanxu_harness.tools.execution import EffectState

__all__ = [
    "NeutralOutcome",
    "neutral_outcome",
    "NEUTRAL_STATE_TO_EFFECT",
    "UNKNOWN_DETAIL_MARKER",
]

#: Stable, machine-checkable marker for "this may already have happened remotely".
#: The run finalizer and the reconciliation surface key on the *state*, not on text.
UNKNOWN_DETAIL_MARKER = "outcome_unknown"

NEUTRAL_STATE_TO_EFFECT: dict[str, EffectState] = {
    "succeeded": EffectState.SUCCEEDED,
    "failed": EffectState.FAILED,
    "unknown": EffectState.UNKNOWN,
    "cancelled": EffectState.CANCELLED,
    "deferred": EffectState.DEFERRED,
    "rejected": EffectState.REJECTED,
    "invalid_args": EffectState.INVALID_ARGS,
}

_EFFECT_TO_NEUTRAL: dict[EffectState, str] = {
    effect: name for name, effect in NEUTRAL_STATE_TO_EFFECT.items()
}


@dataclass(frozen=True)
class NeutralOutcome:
    """One handler answer, reduced to the host's own vocabulary."""

    state: str
    result: Any = None
    detail: str = ""
    details: Mapping[str, Any] = field(default_factory=dict)
    external_id: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.state == "succeeded"

    @property
    def unknown(self) -> bool:
        return self.state == "unknown"


def neutral_outcome(value: Any) -> NeutralOutcome | None:
    """Return the neutral outcome ``value`` claims, or ``None`` for ordinary values.

    Ordinary host handlers still return plain dicts; only an object carrying the
    harness's ``EffectState`` is interpreted. The check is deliberately structural so
    this module cannot create an import cycle with the adapter or the harness gateway.
    """

    state = getattr(value, "state", None)
    if not isinstance(state, EffectState):
        return None
    name = _EFFECT_TO_NEUTRAL.get(state)
    if name is None:
        # QUEUED/RUNNING are not terms for a finished handler; treating them as a
        # success would be the exact fabrication this module exists to stop.
        name = "unknown"
    return NeutralOutcome(
        state=name,
        result=getattr(value, "result", None),
        detail=str(getattr(value, "detail", "") or ""),
        details=dict(getattr(value, "details", {}) or {}),
        external_id=getattr(value, "external_id", None),
    )
