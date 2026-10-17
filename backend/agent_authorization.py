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


def normalize_authorization_mode(value: str | None, *, default: AuthorizationMode = "auto") -> AuthorizationMode:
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

    ``auto`` is the default for a new author session and covers routine,
    author-scoped project work, including direct structured story-material
    writes when the current author request routes to them. ``ask`` requests an
    interaction for each write, while command execution, Skill writes, and
    other high-risk operations still stop for an explicit confirmation.
    ``full`` means all registered StoryIDE capabilities, not arbitrary
    operating-system access; the existing tool sandbox and command allowlist
    remain authoritative.
    """

    normalized = normalize_authorization_mode(mode)
    requires_approval = bool(getattr(definition, "requires_approval", False))
    access = str(getattr(definition, "access", "read") or "read")
    risk = str(getattr(definition, "risk_level", "low") or "low")
    name = str(getattr(definition, "name", "") or "")
    category = str(getattr(definition, "category", "") or "")
    effects = {str(item) for item in (getattr(definition, "side_effects", ()) or ())}

    if access == "author_action":
        # Adoption of stored proposals is a canon write. The route only decides
        # that the tool is declared and reachable; it is never the approval.
        # `auto`/`full` may already hold a server-recorded author confirmation
        # for this exact scope (resolved by the gateway), otherwise this falls
        # back to a concrete preview plus a persisted author decision.
        return ToolAuthorization(normalized, True, True, "author_confirmation_required")
    if not requires_approval or access == "read":
        return ToolAuthorization(normalized, True, False, "read_only")
    if normalized == "ask":
        return ToolAuthorization(normalized, False, True, "author_approval_required")
    if normalized == "full":
        return ToolAuthorization(normalized, True, False, "full_access_grant")

    # Auto covers ordinary structured story data, but cannot silently execute a
    # command, change the Skill runtime, or replace canonical prose. PRODUCT.md:
    # generated prose stays reviewable or read-only until the author explicitly
    # authorizes a canonical write, so document writes keep a concrete preview
    # plus a persisted author decision even under the session grant.
    high_risk_categories = {"workspace.command", "skills.write"}
    if name in {"run_bash", "manage_skill"} or category in high_risk_categories or risk == "high":
        return ToolAuthorization(normalized, False, True, "high_risk_requires_approval")
    if "document_write" in effects and "canon_write" in effects:
        return ToolAuthorization(normalized, False, True, "author_confirmation_required")
    if access in {"propose", "mutate"} and risk in {"low", "medium"}:
        return ToolAuthorization(normalized, True, False, "author_project_grant")
    return ToolAuthorization(normalized, False, True, "tool_scope_requires_approval")
