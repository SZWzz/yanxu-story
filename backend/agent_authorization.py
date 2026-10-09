"""Server-owned authorization policy for Agent tools.

The policy is deliberately separate from tool handlers and from the browser.
Skills can describe a procedure, but only this module decides whether a tool
call runs immediately or becomes an author interaction.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


AuthorizationMode = Literal["ask", "auto", "full"]
AUTHORIZATION_MODES = frozenset({"ask", "auto", "full"})


def normalize_authorization_mode(value: str | None, *, default: AuthorizationMode = "ask") -> AuthorizationMode:
    normalized = str(value or "").strip().lower()
    if normalized not in AUTHORIZATION_MODES:
        return default
    return normalized  # type: ignore[return-value]


@dataclass(frozen=True)
class ToolAuthorization:
    """The immutable decision consumed by both PydanticAI and the adapter."""

    mode: AuthorizationMode
    allowed: bool
    requires_user_approval: bool
    reason: str


def decide_tool_authorization(definition: object, mode: str | None) -> ToolAuthorization:
    """Classify one server-registered tool for the current authorization mode.

    ``ask`` is the safe default. ``auto`` covers author-scoped project work,
    while command execution, Skill writes, and other high-risk operations still
    stop for an explicit confirmation. ``full`` means all registered StoryIDE
    capabilities, not arbitrary operating-system access; the existing tool
    sandbox and command allowlist remain authoritative.
    """

    normalized = normalize_authorization_mode(mode)
    requires_approval = bool(getattr(definition, "requires_approval", False))
    access = str(getattr(definition, "access", "read") or "read")
    risk = str(getattr(definition, "risk_level", "low") or "low")
    name = str(getattr(definition, "name", "") or "")
    category = str(getattr(definition, "category", "") or "")

    if access == "author_action":
        # The current-turn author intent is checked against the server-owned
        # routing manifest again in the tool handler; this access class avoids
        # creating a second, redundant approval interaction. The gateway still
        # journals the operation because the definition requires approval.
        return ToolAuthorization(normalized, True, False, "explicit_author_intent")
    if not requires_approval or access == "read":
        return ToolAuthorization(normalized, True, False, "read_only")
    if normalized == "ask":
        return ToolAuthorization(normalized, False, True, "author_approval_required")
    if normalized == "full":
        return ToolAuthorization(normalized, True, False, "full_access_grant")

    # The middle mode is useful during writing: it can keep the story state and
    # reversible workspace edits moving, but it cannot silently execute a
    # command or change the Skill runtime itself.
    high_risk_categories = {"workspace.command", "skills.write"}
    if name in {"run_bash", "manage_skill"} or category in high_risk_categories or risk == "high":
        return ToolAuthorization(normalized, False, True, "high_risk_requires_approval")
    if access in {"propose", "mutate"} and risk in {"low", "medium"}:
        return ToolAuthorization(normalized, True, False, "author_project_grant")
    return ToolAuthorization(normalized, False, True, "tool_scope_requires_approval")
