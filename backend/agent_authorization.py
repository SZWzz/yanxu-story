"""Server-owned authorization policy for Agent tools.

The policy is deliberately separate from tool handlers and from the browser.
Skills can describe a procedure, but only this module decides whether a tool
call runs immediately or becomes an author interaction.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Literal, Mapping


AuthorizationMode = Literal["ask", "auto", "full"]
AUTHORIZATION_MODES = frozenset({"ask", "auto", "full"})
_AUTHORIZATION_MODE_RANK: dict[AuthorizationMode, int] = {"ask": 0, "auto": 1, "full": 2}


def _apply_authorization_ceiling(mode: AuthorizationMode, ceiling: object) -> AuthorizationMode:
    raw = str(ceiling or "").strip().lower()
    if raw not in AUTHORIZATION_MODES:
        return mode
    normalized_ceiling: AuthorizationMode = raw  # type: ignore[assignment]
    if _AUTHORIZATION_MODE_RANK[normalized_ceiling] < _AUTHORIZATION_MODE_RANK[mode]:
        return normalized_ceiling
    return mode


def authorization_mode_guidance(definitions: Iterable[object], mode: str | None) -> str:
    """Render a bounded, deployment-scoped explanation from the real policy decisions.

    This is prompt guidance only. It does not declare a tool, approve a call, or
    replace the authorization gateway. The high-risk set is derived by asking
    the policy about each supplied definition in ``auto`` mode.
    """

    normalized = normalize_authorization_mode(mode)
    rows = tuple(
        definition for definition in definitions
        if not bool(getattr(definition, "legacy", False))
        and bool(getattr(definition, "model_visible", True))
    )
    decisions = {str(getattr(row, "name", "")): decide_tool_authorization(row, normalized) for row in rows}
    auto_decisions = {str(getattr(row, "name", "")): decide_tool_authorization(row, "auto") for row in rows}

    def names_for(predicate: object) -> list[str]:
        check = predicate
        return sorted(
            name for name, decision in decisions.items()
            if callable(check) and check(name, decision)
        )

    def bounded_names(values: list[str], limit: int = 16) -> str:
        if not values:
            return "none"
        shown = ", ".join(values[:limit])
        return f"{shown} (+{len(values) - limit} more)" if len(values) > limit else shown

    read_only_count = sum(decision.reason == "read_only" for decision in decisions.values())
    author_action_names = names_for(lambda _name, decision: decision.reason == "author_confirmation_required")
    high_risk_names = sorted(
        name for name, decision in auto_decisions.items()
        if decision.reason == "high_risk_requires_approval"
    )
    lines = [
        f"Authorization guidance derived from {len(rows)} deployed tool definitions and the server policy for mode {normalized!r}:",
        f"- Read-only tools ({read_only_count}) do not need a write approval.",
    ]
    if normalized == "ask":
        approval_names = names_for(lambda _name, decision: decision.requires_user_approval)
        routine_approval = sorted(set(approval_names) - set(high_risk_names) - set(author_action_names))
        lines.append(f"- This mode asks the author before ordinary registered mutations: {bounded_names(routine_approval)}.")
        lines.append(f"- High-risk tools remain separately gated by policy: {bounded_names(high_risk_names)}.")
    elif normalized == "auto":
        grant_names = names_for(lambda _name, decision: decision.reason == "author_project_grant")
        lines.append(
            f"- The session grant covers {len(grant_names)} routine project-scoped mutations; use them only for the author's current request."
        )
        lines.append(f"- High-risk tools require approval: {bounded_names(high_risk_names)}.")
    else:
        grant_names = names_for(lambda _name, decision: decision.reason == "full_access_grant")
        lines.append(
            f"- Full mode grants the registered tools allowed by policy ({len(grant_names)} ordinary tools), within existing project and command safeguards."
        )
    if author_action_names:
        lines.append(
            "- These tools still require a concrete, current author confirmation bound to their preview: "
            + bounded_names(author_action_names)
            + ". A route choice or model statement is not that confirmation."
        )
    lines.append(
        "- A skill or capability-discovery result is guidance/declaration only: it does not grant execution permission. "
        "Only tools in the current batch may be called; the server rechecks every call. Do not add a second review after a completed action."
    )
    lines.append(
        "- If an operation is unavailable or denied, continue independent work within the author's permissions "
        "and report what did not run. Ask for missing input when needed. Never bypass a denial or assume success."
    )
    return "\n".join(lines)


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

    if "mcp_external" in effects and access != "read":
        # 外部副作用工具：ask/auto/full 三模式都要作者对**这一次**的具体预览批准。
        # 这是本方案对外部操作的保守政策，不改变已有本地工具的三模式。
        return ToolAuthorization(normalized, False, True, "external_action_requires_approval")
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


def live_authorization_mode(context: object, *, require_live: bool = False) -> AuthorizationMode:
    """读**此刻**的授权模式，而不是回合开始时的快照。

    授权模式是「这一刻的许可」：作者可能在审批卡上停几分钟，期间把 `ask` 改成
    `full`。一个回合里有很多次工具调用，每一次都该按最新的值判定。

    仅旧调用、只读操作和不绑定会话的独立调用可以使用快照。绑定会话的写操作要求
    读到当前模式。自定义智能体的 `authorization_mode_ceiling` 仍是权限上限。
    """

    ceiling = getattr(context, "authorization_mode_ceiling", None)
    fallback = normalize_authorization_mode(getattr(context, "authorization_mode", None))
    store = getattr(context, "agent_store", None)
    session_id = str(getattr(context, "session_id", "") or "")
    if store is None or not session_id:
        return _apply_authorization_ceiling(fallback, ceiling)
    try:
        session = store.get_session(session_id)
    except Exception:  # noqa: BLE001 - Do not leak store errors to the model.
        session = None
    if not isinstance(session, Mapping) or str(session.get("authorization_mode") or "") not in AUTHORIZATION_MODES:
        if require_live:
            from .agent_tool_outcomes import ToolRejected

            raise ToolRejected("authorization_unavailable: 无法核对当前会话授权，写入已暂停。")
        return _apply_authorization_ceiling(fallback, ceiling)
    live = normalize_authorization_mode(session["authorization_mode"])
    return _apply_authorization_ceiling(live, ceiling)
