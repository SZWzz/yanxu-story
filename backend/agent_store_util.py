"""Shared storage exceptions and serialization helpers for AgentStore.

Leaf module: it imports nothing from the agent package, so both
``agent_store`` and ``agent_store_schema`` can depend on it.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping


class AgentConflict(ValueError):
    """A durable Agent state change lost a version/lease/CAS race."""

    status_code = 409


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json(value: Any, default: Any) -> Any:
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def task_status_for_author(status: str, pending_json: str | None) -> str:
    """Only the server can answer a child_wait. Leave genuine or unclear author waits visible."""
    if status != "waiting_user":
        return status
    batch = _json(pending_json, None)
    if not isinstance(batch, dict):
        return status
    kind = batch.get("kind")
    items = batch.get("items")
    if not items:
        return "running" if kind == "child_wait" else status
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        return status
    active = [item for item in items if item.get("status") != "resolved"]
    if active and all(item.get("kind", kind) == "child_wait" for item in active):
        return "running"
    return status


def operation_effect(row: Mapping[str, Any]) -> str:
    """Resolve the effect of a stored operation, including raw history rows."""
    status = str(row.get("status") or "")
    if status != "reconciled":
        return status
    result = row.get("result", row.get("result_json"))
    if isinstance(result, str) and "result" not in row:
        result = _json(result, None)
    verdict = result.get("reconciled_as") if isinstance(result, Mapping) else None
    return verdict if verdict in ("applied", "not_applied") else "outcome_unknown"


def operation_call_key(row: Mapping[str, Any]) -> tuple[str, ...]:
    """Match an approval to its effect within a project across resume attempts."""
    return tuple(str(row.get(field) or "") for field in ("turn_id", "tool_call_id", "tool_name", "args_hash"))


def _attempt_usage_json(usage: Mapping[str, Any] | None) -> str | None:
    if not isinstance(usage, Mapping):
        return None

    def nonnegative_integer(field: str) -> int | None:
        value = usage.get(field)
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None

    price_version = str(usage.get("price_version") or "").strip() or None
    cost_value = usage.get("cost")
    if isinstance(cost_value, Mapping):
        cost_value = cost_value.get("total")
    cost: str | None = None
    if price_version is not None and cost_value is not None:
        try:
            amount = Decimal(str(cost_value))
            if amount.is_finite() and amount >= 0:
                cost = format(amount.normalize(), "f")
        except (InvalidOperation, TypeError, ValueError):
            pass
    snapshot = {
        field: nonnegative_integer(field)
        for field in (
            "requests", "tool_calls", "input_tokens", "max_input_tokens",
            "cache_read_tokens", "output_tokens", "total_tokens", "duration_ms"
        )
    }
    snapshot.update({"cost": cost, "price_version": price_version if cost is not None else None})
    return json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
