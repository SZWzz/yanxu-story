"""Small, server-owned contract for capability declaration status.

This module deliberately describes tool routing and declaration facts only. It
does not infer a pending approval or a business write from an available tool.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

from .agent_limits import bounded_value, serialized_size


CAPABILITY_STATUS_CONTEXT_KEY = "_agent_capability_status_v1"
CAPABILITY_STATUS_SCHEMA_VERSION = 1
MAX_CAPABILITY_STATUS_RECORDS = 90  # bounded by the catalog, not by a 3×3 call quota

DECLARATION_STATES = frozenset({"queued", "active", "blocked", "closed", "unknown"})
APPROVAL_REQUIREMENTS = frozenset({"required_by_mode", "none_by_mode", "unknown"})
NEXT_ACTIONS = frozenset(
    {"continue", "wait_batch", "clarify", "stop", "inspect_configuration", "inspect_status"}
)

REASON_DEFAULTS: dict[str, tuple[str, str]] = {
    "already_declared": ("active", "continue"),
    "awaiting_batch_boundary": ("queued", "wait_batch"),
    "declarations_activated": ("active", "continue"),
    # Historical decode only: new turns never produce a profile-gated refusal.
    "not_eligible_for_turn": ("blocked", "stop"),
    # Historical decode only: the 3-call / 2-expansion hard caps are gone.
    "discovery_limit_reached": ("blocked", "stop"),
    "expansion_limit_reached": ("blocked", "stop"),
    "capacity_limit": ("blocked", "stop"),
    "repeated_refusal": ("blocked", "stop"),
    "routing_metadata_missing": ("unknown", "inspect_status"),
    "not_registered": ("blocked", "inspect_configuration"),
    "not_exposed_by_configuration": ("blocked", "inspect_configuration"),
    "dependency_unavailable": ("blocked", "stop"),
    "discovery_result_failed": ("blocked", "stop"),
    "run_canceled": ("closed", "stop"),
    "run_ended_before_activation": ("closed", "stop"),
    "activation_unconfirmed": ("unknown", "inspect_status"),
    "legacy_status_unavailable": ("unknown", "inspect_status"),
}


def stable_capability_request_id(
    *, project_id: Any, session_id: Any, turn_id: Any, tool_call_id: Any, capability: Any
) -> str | None:
    """Return an opaque stable identity only when every server identity exists."""

    values = [project_id, session_id, turn_id, tool_call_id, capability]
    normalized = [str(value or "").strip() for value in values]
    if any(not value or len(value) > 240 for value in normalized):
        return None
    payload = json.dumps(normalized, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return "cap_" + hashlib.sha256(payload).hexdigest()[:32]


def status_fields(
    *,
    declaration_state: str,
    reason_code: str,
    approval_requirement: str = "unknown",
    next_action: str | None = None,
    request_id: str | None = None,
    source_tool_call_id: str | None = None,
    exposure_version: int | None = None,
) -> dict[str, Any]:
    """Build a bounded v1 result row without accepting arbitrary reason text."""

    defaults = REASON_DEFAULTS.get(reason_code)
    if defaults is None:
        declaration_state, reason_code, next_action = "unknown", "legacy_status_unavailable", "inspect_status"
    else:
        expected_state, expected_action = defaults
        if declaration_state not in DECLARATION_STATES:
            declaration_state = expected_state
        if next_action not in NEXT_ACTIONS:
            next_action = expected_action
    if approval_requirement not in APPROVAL_REQUIREMENTS:
        approval_requirement = "unknown"
    if request_id is not None:
        request_id = str(request_id)[:48]
    if source_tool_call_id is not None:
        source_tool_call_id = str(source_tool_call_id)[:240]
    if not isinstance(exposure_version, int) or exposure_version < 0:
        exposure_version = None
    return {
        "status_schema_version": CAPABILITY_STATUS_SCHEMA_VERSION,
        "request_id": request_id,
        "declaration_state": declaration_state,
        "reason_code": reason_code,
        "approval_requirement": approval_requirement,
        "next_action": next_action,
        "exposure_version": exposure_version,
        "source_tool_call_id": source_tool_call_id,
    }


_CAPABILITY_ID = re.compile(
    r"[a-z][a-z0-9_.-]{0,79}|external\.(?:mcp|plugin)\.[a-zA-Z0-9_-]{1,32}\.(?:read|propose|write)\.[0-9a-f]{16}"
)
_REQUEST_ID = re.compile(r"^cap_[0-9a-f]{32}$")
_STATUS_ROW_FIELDS = (
    "status_schema_version",
    "request_id",
    "source_tool_call_id",
    "capability",
    "status",
    "resolution",
    "declaration_state",
    "reason_code",
    "approval_requirement",
    "next_action",
    "exposure_version",
    "status_sequence",
)
_INTERNAL_STATUS_ROW_FIELDS = (
    "accepted_run_id",
    "accepted_attempt_id",
    "settled_run_id",
    "settled_attempt_id",
)


class DiscoveryResult(dict[str, Any]):
    """The mapping is the bounded model view. Receipts travel separately to the host."""

    def __init__(self, result: Mapping[str, Any], limit: int) -> None:
        # Keep all three call-bound rows for the next batch and durable history.
        # Only the public contract fields can reach tool details or status events.
        self.statuses = [
            {key: row[key] for key in _STATUS_ROW_FIELDS if key in row}
            for row in result["groups"][:3] if isinstance(row, Mapping)
        ]
        if serialized_size(result) <= limit:
            super().__init__(result)
            return
        # Drop redundant identifiers before truncating guidance. Every group
        # (including a refusal mixed with valid requests) must remain readable.
        keys = ("capability", "status", "resolution", "declaration_state", "reason_code",
                "approval_requirement", "next_action")
        visible = {"groups": [{key: row[key] for key in keys if key in row} for row in self.statuses]}
        for key in ("next_step", "note"):
            if key in result:
                visible[key] = result[key]
        super().__init__(bounded_value(visible, limit))


def normalize_status_record(
    value: Any,
    *,
    project_id: Any = None,
    session_id: Any = None,
    turn_id: Any = None,
    include_internal: bool = False,
) -> dict[str, Any] | None:
    """Copy one bounded v1 status row, optionally verifying its server identity."""

    if not isinstance(value, dict):
        return None
    capability = str(value.get("capability") or "")
    source_tool_call_id = str(value.get("source_tool_call_id") or "")
    request_id = str(value.get("request_id") or "")
    if (
        value.get("status_schema_version") != CAPABILITY_STATUS_SCHEMA_VERSION
        or not _CAPABILITY_ID.fullmatch(capability)
        or not source_tool_call_id
        or len(source_tool_call_id) > 240
        or not _REQUEST_ID.fullmatch(request_id)
    ):
        return None
    if project_id is not None or session_id is not None or turn_id is not None:
        expected = stable_capability_request_id(
            project_id=project_id,
            session_id=session_id,
            turn_id=turn_id,
            tool_call_id=source_tool_call_id,
            capability=capability,
        )
        if expected != request_id:
            return None

    reason_code = str(value.get("reason_code") or "")
    if reason_code not in REASON_DEFAULTS:
        reason_code = "legacy_status_unavailable"
    expected_state, expected_action = REASON_DEFAULTS[reason_code]
    declaration_state = str(value.get("declaration_state") or "")
    if declaration_state not in DECLARATION_STATES:
        declaration_state = expected_state
    approval_requirement = str(value.get("approval_requirement") or "unknown")
    if approval_requirement not in APPROVAL_REQUIREMENTS:
        approval_requirement = "unknown"
    next_action = str(value.get("next_action") or "")
    if next_action not in NEXT_ACTIONS:
        next_action = expected_action
    exposure_version = value.get("exposure_version")
    if not isinstance(exposure_version, int) or exposure_version < 0:
        exposure_version = None

    result: dict[str, Any] = {
        "status_schema_version": CAPABILITY_STATUS_SCHEMA_VERSION,
        "request_id": request_id,
        "source_tool_call_id": source_tool_call_id,
        "capability": capability,
        "declaration_state": declaration_state,
        "reason_code": reason_code,
        "approval_requirement": approval_requirement,
        "next_action": next_action,
        "exposure_version": exposure_version,
    }
    for key in ("status", "resolution"):
        item = value.get(key)
        if isinstance(item, str) and len(item) <= 48:
            result[key] = item
    sequence = value.get("status_sequence")
    if isinstance(sequence, int) and sequence >= 0:
        result["status_sequence"] = sequence
    if include_internal:
        for key in _INTERNAL_STATUS_ROW_FIELDS:
            item = value.get(key)
            if isinstance(item, str) and item and len(item) <= 240:
                result[key] = item
    return result
