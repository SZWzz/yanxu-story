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


def matches_interaction(
    item: Mapping[str, Any], interaction_id: str | None, tool_call_id: str | None
) -> bool:
    """Match every supplied identifier against the same public item or ledger row."""
    return (
        bool(interaction_id or tool_call_id)
        and (interaction_id is None or (item.get("interaction_id") or item.get("id")) == interaction_id)
        and (tool_call_id is None or item.get("tool_call_id") == tool_call_id)
    )


def resolve_pending_decision(
    items: Sequence[Mapping[str, Any]],
    *,
    pending_kind: str,
    interaction_id: str | None,
    tool_call_id: str | None,
    approved: bool | None,
    answer: str | None,
    reason: str,
    version: int | None = None,
) -> PendingDecision:
    """Select one pending interaction and normalize its author decision."""

    if not items:
        raise ValueError("agent interaction has no pending call")
    if interaction_id is None and tool_call_id is None:
        if len(items) != 1:
            raise ValueError("interaction_id or tool_call_id is required for multiple pending items")
        selected = items[0]
    else:
        matches = [item for item in items if matches_interaction(item, interaction_id, tool_call_id)]
        if len(matches) != 1:
            raise ValueError("the decision must identify one matching interaction")
        selected = matches[0]

    selected_call_id = str(selected.get("tool_call_id") or "")
    selected_kind = str(selected.get("kind") or pending_kind or "")
    if selected_kind == "approval":
        if not isinstance(approved, bool) or answer is not None:
            raise ValueError("approved is required")
        # A provider may reuse a call ID. The new preview replaces the old
        # ledger row with a fresh interaction ID and a higher version.
        if (
            not interaction_id
            and selected.get("status", "pending") == "pending"
            and int(selected.get("version") or 1) > 1
            and not (tool_call_id and version)
        ):
            raise ValueError("provide interaction_id or tool_call_id with version for the new approval preview")
        event_type = "approval_resolved"
        event_payload = {"approved": approved, "reason": reason}
        decision = {"approved": approved, "reason": reason}
    elif selected_kind == "question":
        if answer is None or approved is not None:
            raise ValueError("answer is required")
        event_type = "user_question_answered"
        event_payload = {"answered": True}
        decision = {"answer": str(answer)}
    else:
        raise ValueError("this interaction does not accept author input")

    return PendingDecision(
        selected=selected,
        tool_call_id=selected_call_id,
        kind=selected_kind,
        event_type=event_type,
        event_payload=event_payload,
        decision=decision,
    )
