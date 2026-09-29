"""Selection and decision policy for Agent approval and question host flows."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PendingDecision:
    selected: Mapping[str, Any]
    tool_call_id: str
    kind: str
    event_type: str
    event_payload: dict[str, Any]
    decision: dict[str, Any]


def resolve_pending_decision(
    items: Sequence[Mapping[str, Any]],
    *,
    pending_kind: str,
    interaction_id: str | None,
    tool_call_id: str | None,
    approved: bool | None,
    answer: str | None,
    reason: str,
) -> PendingDecision:
    """Select one pending interaction and normalize its author decision."""

    if not items:
        raise ValueError("agent interaction has no pending call")
    selected = next(
        (item for item in items if interaction_id and item.get("interaction_id") == interaction_id),
        None,
    )
    if selected is None:
        selected = next(
            (item for item in items if tool_call_id and item.get("tool_call_id") == tool_call_id),
            None,
        )
    if selected is None:
        if len(items) != 1:
            raise ValueError("interaction_id or tool_call_id is required for multiple pending items")
        selected = items[0]

    selected_call_id = str(selected.get("tool_call_id") or "")
    selected_kind = str(selected.get("kind") or pending_kind or "")
    if selected_kind == "approval":
        if approved is None:
            raise ValueError("approved is required")
        event_type = "approval_resolved"
        event_payload = {"approved": bool(approved), "reason": reason}
        decision = {"approved": bool(approved), "reason": reason}
    else:
        if answer is None:
            raise ValueError("answer is required")
        event_type = "user_question_answered"
        event_payload = {"answered": True}
        decision = {"answer": str(answer)}

    return PendingDecision(
        selected=selected,
        tool_call_id=selected_call_id,
        kind=selected_kind,
        event_type=event_type,
        event_payload=event_payload,
        decision=decision,
    )
