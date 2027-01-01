"""Stable tool-call contracts shared by the Agent host and tool adapters.

This module owns dependency/context data, tool metadata types, and the shared
write-operation idempotency key. Runtime authorization and journaling stay in
the compatibility gateway; categorized handlers and the tool catalog have
dedicated adapter and registry modules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Literal, Mapping

from pydantic import BaseModel, ValidationError

from .agent_tool_outcomes import ToolArgsInvalid
from .story_state import StoryStateStore

if TYPE_CHECKING:
    from .agent_runtime.declaration_plan import DeclarationPlan


# ``author_action`` is authorized by the current turn's explicit author intent;
# its handler must validate the trusted exposure manifest before writing.
ToolAccess = Literal["read", "propose", "mutate", "author_action"]
ToolHandler = Callable[["AgentToolContext", BaseModel], Any | Awaitable[Any]]
ToolPreview = Callable[["AgentToolContext", BaseModel], Mapping[str, Any]]

# Keep small deployments compatible with single-tool MCP/plugin workflows.
EXTERNAL_PREFETCH_LIMIT = 2


@dataclass(frozen=True)
class AgentToolContext:
    """Server-owned dependencies available to one model tool call."""

    project_id: str
    session_id: str
    turn_id: str
    run_id: str
    attempt_id: str
    store: StoryStateStore
    notes_root: Path
    workspace_root: Path | None = None
    context_snapshot: Mapping[str, Any] = field(default_factory=dict)
    tool_call_id: str | None = None
    is_cancelled: Callable[[], bool] | None = None
    worker_id: str | None = None
    lease_token: str | None = None
    lease_is_valid: Callable[[], bool] | None = None
    approved_interactions: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    # 作者已经拒绝过的那几笔：Python core 侧「等作者」由这座网关说出口，
    # 所以「没批过」与「批过又被拒」必须分得开 —— 把拒绝当成没问过，
    # 等于让作者每按一次「拒绝」就再收到一次同样的审批提示。
    declined_interactions: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    operation_journal: Any | None = None
    # Server-selected tools that this host may declare to this run. This is a
    # deployment fact; unlike ``available_tool_names`` it does not narrow to
    # the current provider request or grant execution authority.
    deployable_tool_names: frozenset[str] | None = None
    # Optional deployment-level upper bound (for example, a custom agent's
    # allowed_tools). Unlike ``available_tool_names`` (which changes across
    # routing and expansion), this ceiling only restricts visibility and is
    # never widened by routing or plugin filtering.
    allowed_tool_names: frozenset[str] | None = None
    # Tool schemas declared to the current model batch. Tool execution remains
    # bound to the signed exposure manifest and authorization gateway.
    available_tool_names: frozenset[str] | None = None
    authorization_mode: str = "auto"
    # Optional upper bound imposed by a custom agent's approval_mode so live
    # session switches can never escalate beyond what the agent permits.
    authorization_mode_ceiling: str | None = None
    # ToolLoopGuard stays an opaque host dependency to avoid importing the
    # handler module back into this shared contract module.
    loop_guard: Any | None = None
    operation_id: str | None = None
    #: AC32：工具派发的 typed 计量器（unit=`dispatches`）。None = 这一跑没有接账本。
    dispatch_meter: Any | None = None
    # Frozen server-side target/source versions from the approved preview.
    # Model arguments may repeat these values but never establish them.
    approval_baseline: Mapping[str, Any] = field(default_factory=dict)
    # PydanticAI has a deferred-tool channel; Python core callers set this
    # explicitly so missing approval stays a pending state, not a retry.
    defer_unapproved: bool = False
    # Non-secret, server-selected inference identity for this run. Credentials
    # stay inside the provider adapter and are never part of tool context.
    model_provider: str = ""
    model_id: str = ""
    model_context_window: int | None = None
    agent_store: Any | None = None
    # HA05 S3：只在**父任务**的上下文里存在。子任务的上下文里它是 None —— 这就是「只允许一层」
    # 的执行面落点（孩子拿不到委派器，也就发不出第二次委派）。
    child_delegator: Any | None = None
    #: 发起这次调用的**模型动作批次**（core 的 batch reference）。包的 `accepts_batch_reference`
    #: 会按签名把它交给 `execute`；委派身份（`derive_spawn_identity(parent, model_action, call_id)`）
    #: 要它，否则「同一段文字出现在另一个动作里」就分不开了。没有批次的调用者为空串。
    model_action_id: str = ""
    # Never serialized into the context snapshot or inherited as an author grant.
    declaration_plan: DeclarationPlan | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class RawArgumentContract:
    """An argument contract whose schema is *not* a Pydantic model (MCP).

    ``schema`` returns the frozen JSON Schema document (a fresh copy each call, so a
    projection cannot mutate the definition); ``validate`` runs the real JSON Schema
    validator and returns the caller's mapping **unchanged** on success — no defaults
    filled in, no type coercion, no unknown keys dropped. ``version`` is the frozen
    definition version, and it is what a schema cache may key on (never a transient
    model class created by a discovery).
    """

    schema: Callable[[], Mapping[str, Any]]
    validate: Callable[[Mapping[str, Any]], Mapping[str, Any]]
    version: str = ""


@dataclass(frozen=True)
class ToolDefinition:
    """One model-visible tool and its StoryIDE adapter."""

    name: str
    description: str
    category: str
    access: ToolAccess
    handler: ToolHandler
    requires_approval: bool = False
    model_visible: bool = True
    # Compatibility adapters stay registered so persisted calls can be read
    # and migrated, but the current Agent contract must identify them without
    # relying on names or descriptions.
    legacy: bool = False
    sequential: bool = False
    max_result_chars: int = 20_000
    risk_level: Literal["low", "medium", "high"] = "low"
    preview: ToolPreview | None = None
    # Direct writes may commit after tool approval. Candidate-staging tools
    # must leave this false so approval never silently adopts into canon.
    auto_commit_on_approval: bool = False
    # Actual handler effects are catalog metadata, distinct from the approval
    # mode and the route phase that exposed this tool.
    side_effects: tuple[str, ...] = ()
    #: The old, Pydantic-based argument path. Exactly one of ``args_model`` /
    #: ``raw_arguments`` is set (enforced below); every validation/schema call site goes
    #: through the helpers in this module instead of reading either field directly.
    args_model: type[BaseModel] | None = None
    #: The raw JSON-Schema path (MCP). Kept separate on purpose: translating arbitrary
    #: schemas into Pydantic fields is how oneOf/ref/unknown keys silently change.
    raw_arguments: RawArgumentContract | None = None
    #: A synchronous, no-I/O refusal a host can run before admission (drift/revocation).
    #: Forwarded to the harness declaration and executed by the host bridge before the
    #: gateway records an intent.
    dispatch_guard: Callable[[Mapping[str, Any]], str | None] | None = None
    #: Frozen, non-secret facts a recovered run must re-check (MCP: server, original tool
    #: name, definition version, effects, policy/config/secret revisions, protocol and
    #: transport). It travels into the operation preview and the checkpoint fingerprint;
    #: it never carries a credential or a connection handle.
    binding_metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if (self.args_model is None) == (self.raw_arguments is None):
            raise ValueError(
                f"{self.name}: exactly one of args_model / raw_arguments must be provided"
            )

    @property
    def bound_external(self) -> bool:
        return self.category in {"mcp.external", "plugin"} and bool(self.binding_metadata)


# Keep the declared access & schema stable for old checkpoint fingerprints. A
# session control or an outbound lookup still needs a live dispatch boundary.
_READ_EFFECTS = {
    "define_subagent": ("session_control",),
    "send_subagent_message": ("session_control", "child_run"),
    "continue_child_run": ("child_run",),
    "manage_subagents": ("session_control",),
    "delegate_readonly_analysis": ("child_run",),
    "web_search": ("outbound_read",),
    "web_fetch": ("outbound_read",),
    "skill_store_search": ("outbound_read",),
    "skill_store_inspect": ("outbound_read", "private_upload"),
}


def effective_tool_effects(
    definition: ToolDefinition, raw_args: Mapping[str, Any] | None = None,
) -> tuple[str, ...]:
    if definition.access == "read":
        if definition.name == "manage_subagents" and (raw_args or {}).get("action") == "list":
            return ()
        return _READ_EFFECTS.get(definition.name, definition.side_effects)
    if definition.name == "reject_story_proposals":
        return ("proposal_rejection",)
    return definition.side_effects


# These adapters already have domain-owned evidence. Only the host may add a
# new exemption. Never treat arbitrary successful payloads as durable writes.
DOMAIN_RECEIPT_KEYS = {
    "stage_material_change": "proposal_id",
    "stage_story_changeset": "proposal_id",
    "stage_chapter_draft_segment": "draft_id + segment_index",
    "finalize_chapter_draft": "draft_id + content_sha256",
    "stage_plot_graph": "graph_id + revision",
    "delegate_staged_task": "parent_run + model_action_id + tool_call_id",
    "run_chapter_settlement": "settlement.id",
    "run_chapter_seam_review": "seam_review.audit_id",
    "run_blind_reader_review": "blind_reader.audit_id",
    "propose_canon_from_settlement": "settlement_id + proposal.proposal_id",
}

# These append-only reports have no domain replay key. On new turns the
# existing operation journal guards the paid dispatch as well as the result.
JOURNALED_REPORTS = frozenset({
    "run_chapter_settlement", "run_chapter_seam_review", "run_blind_reader_review",
})


def has_domain_receipt(
    name: str, args: Mapping[str, Any], result: Mapping[str, Any],
) -> bool:
    """Validate typed adapter receipts before they are truncated for the model."""
    if name not in DOMAIN_RECEIPT_KEYS:
        return False
    if args.get("chapter_id") and result.get("chapter_id") != args["chapter_id"]:
        return False
    if name in {"stage_material_change", "stage_story_changeset"}:
        proposal = result.get("proposal")
        return bool(result.get("proposal_id") or (
            isinstance(proposal, Mapping) and (proposal.get("id") or proposal.get("proposal_id"))
        ))
    if name in {"stage_chapter_draft_segment", "finalize_chapter_draft"}:
        if not result.get("draft_id") or result["draft_id"] != args.get("draft_id"):
            return False
        if name == "stage_chapter_draft_segment":
            return result.get("segment_index") == args.get("segment_index")
        return bool(
            result.get("status") == "ready" and result.get("content_sha256")
            and result.get("segment_count") == args.get("expected_segment_count")
        )
    if name == "stage_plot_graph":
        return bool(result.get("graph_id") and result.get("revision") and (
            not args.get("graph_id") or args["graph_id"] == result["graph_id"]
        ))
    if name == "propose_canon_from_settlement":
        proposal = result.get("proposal")
        return bool(
            result.get("settlement_id") and isinstance(proposal, Mapping) and proposal.get("proposal_id")
            and (not args.get("settlement_id") or args["settlement_id"] == result["settlement_id"])
        )
    if name == "delegate_staged_task":
        return bool(child_receipt_id(result))
    parent, _, field_name = DOMAIN_RECEIPT_KEYS[name].partition(".")
    row = result.get(parent)
    return bool(isinstance(row, Mapping) and row.get(field_name))


def child_receipt_id(result: Mapping[str, Any], *, parent_turn_id: str = "") -> str:
    """A terminal child replay can carry its identity in the source alone."""
    source = result.get("source", {})
    if not isinstance(source, Mapping):
        return ""
    if "child_run_id" not in result and not source.get("parent_turn_id"):
        return ""
    if parent_turn_id and source.get("parent_turn_id", parent_turn_id) != parent_turn_id:
        return ""
    child = result.get("child_run_id", source.get("child_run_id"))
    if not isinstance(child, str) or not child.strip() or source.get("child_run_id", child) != child:
        return ""
    return child


def validate_tool_arguments(definition: ToolDefinition, raw_args: Mapping[str, Any]) -> Any:
    """The single validation entry point (preview, core validator, gateway).

    The Pydantic branch keeps the historical error message and dump; the raw branch
    returns the model's mapping untouched so the argument fingerprint stays exactly
    what the model asked for.
    """

    arguments = dict(raw_args or {})
    if definition.raw_arguments is not None:
        try:
            return definition.raw_arguments.validate(arguments)
        except ToolArgsInvalid:
            raise
        except Exception as exc:  # noqa: BLE001 - the contract raises its own errors
            raise ToolArgsInvalid(f"{definition.name}: {exc}") from exc
    model = definition.args_model
    assert model is not None  # enforced by __post_init__
    try:
        return model.model_validate(arguments)
    except ValidationError as exc:
        raise ToolArgsInvalid(f"Invalid arguments for {definition.name}: {exc}") from exc


def _agent_idempotency_key(ctx: AgentToolContext, suffix: str) -> str:
    """Build the stable idempotency key shared by Agent tool write adapters."""

    return f"agent:{ctx.session_id}:{ctx.turn_id}:{ctx.tool_call_id or suffix}"
