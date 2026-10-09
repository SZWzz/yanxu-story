"""HTTP and public DTO contracts for Agent v2.

These models deliberately separate browser input from server-owned provider,
model, tool, and execution authority.  The public mappers are allowlists so a
new internal Store column cannot accidentally become a browser API field.
"""

from __future__ import annotations

from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .agent_limits import bounded_value


class AgentRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentSessionRequest(AgentRequestModel):
    chapter_id: str | None = Field(default=None, max_length=200)
    context: dict[str, Any] = Field(default_factory=dict)
    title: str = Field(default="", max_length=160)
    authorization_mode: Literal["ask", "auto", "full"] = "ask"


class AgentSessionUpdateRequest(AgentRequestModel):
    """Metadata only. Content and lifecycle keep their own endpoints."""

    title: str | None = Field(default=None, max_length=160)
    archived: bool | None = None
    expected_updated_at: str | None = Field(default=None, max_length=64)


class AgentSessionDeleteRequest(AgentRequestModel):
    """Permanent deletion is limited to an archived session at its rendered version."""

    expected_updated_at: str | None = Field(default=None, max_length=64)


class AgentAuthorizationRequest(AgentRequestModel):
    authorization_mode: Literal["ask", "auto", "full"]


class AgentSkillSelectionRequest(AgentRequestModel):
    """A stable, server-resolved project Skill selection for one turn."""

    name: str = Field(
        min_length=1,
        max_length=80,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
    )
    fingerprint: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")


class AgentTargetSelectionRequest(AgentRequestModel):
    kind: Literal["chapter", "document"]
    id: str = Field(min_length=1, max_length=200)


class AgentMessageRequest(AgentRequestModel):
    request_id: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=1, max_length=20_000)
    chapter_id: str | None = Field(default=None, max_length=200)
    target_selection: AgentTargetSelectionRequest | None = None
    context: dict[str, Any] = Field(default_factory=dict)
    # The three delivered novel tasks (main plan §「三类真实任务」). It is a first-class
    # field rather than a free-form context key because it decides what the resulting
    # artifact may write where, and an unknown name is refused instead of quietly
    # degrading to "just answer".
    workflow: Literal["", "continue_chapter", "rewrite_selection", "continuity_check"] = ""
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"] | None = None
    skills: list[AgentSkillSelectionRequest] = Field(default_factory=list, max_length=8)
    task_id: str | None = Field(default=None, max_length=160)
    batch_id: str | None = Field(default=None, max_length=160)
    item_id: str | None = Field(default=None, max_length=160)

    @model_validator(mode="after")
    def validate_task_batch_binding(self) -> "AgentMessageRequest":
        binding = (self.task_id, self.batch_id, self.item_id)
        if any(value is not None for value in binding) and not all(
            str(value or "").strip() for value in binding
        ):
            raise ValueError("task_id, batch_id and item_id must be provided together")
        skill_names = [skill.name for skill in self.skills]
        if len(skill_names) != len(set(skill_names)):
            raise ValueError("skills must not contain duplicate names")
        return self


class AgentSkillCatalogRequest(AgentRequestModel):
    """Current composer scope used to apply the existing Skill visibility filter."""

    context: dict[str, Any] = Field(default_factory=dict)


class AgentContextCompressionCreateRequest(AgentRequestModel):
    operation_id: str = Field(min_length=1, max_length=160)
    context: dict[str, Any] = Field(default_factory=dict)


class AgentContextCompressionConfirmRequest(AgentRequestModel):
    expected_checkpoint_version: int = Field(ge=0, le=2_147_483_647)
    context: dict[str, Any] = Field(default_factory=dict)


class AgentContextCompressionCancelRequest(AgentRequestModel):
    """An empty body keeps cancellation free of client-owned operation options."""


class AgentTaskItemRequest(AgentRequestModel):
    """One stable, version-bound target in a durable author task."""

    target_kind: Literal["chapter", "document"]
    target_id: str = Field(min_length=1, max_length=128)
    base_version: str = Field(min_length=1, max_length=128)
    label: str = Field(default="", max_length=160)


class AgentTaskCreateRequest(AgentRequestModel):
    """Plan a task; this endpoint does not start a model run or grant authority."""

    request_id: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=160)
    items: list[AgentTaskItemRequest] = Field(min_length=1, max_length=32)


class AgentTaskBatchCreateRequest(AgentRequestModel):
    """Create an ordered batch from stable items already owned by a task."""

    request_id: str = Field(min_length=1, max_length=160)
    item_ids: list[str] = Field(min_length=1, max_length=32)


class AgentTaskBatchPauseRequest(AgentRequestModel):
    request_id: str = Field(min_length=1, max_length=160)
    expected_control_version: int = Field(ge=1, le=1_000_000)


class AgentTaskBatchResumeRequest(AgentRequestModel):
    request_id: str = Field(min_length=1, max_length=160)
    expected_control_version: int = Field(ge=1, le=1_000_000)


class AgentTaskSessionLinkRequest(AgentRequestModel):
    """Associate an existing same-project session without copying its authority."""

    request_id: str = Field(min_length=1, max_length=160)
    session_id: str = Field(min_length=1, max_length=160)
    item_id: str | None = Field(default=None, max_length=160)
    relation: Literal["continuation", "item_work", "review"] = "continuation"


class AgentTaskSummaryCreateRequest(AgentRequestModel):
    """Create a reviewable summary, optionally bound to one linked source revision."""

    request_id: str = Field(min_length=1, max_length=160)
    content_text: str = Field(min_length=1, max_length=20_000)
    item_id: str | None = Field(default=None, max_length=160)
    source_turn_id: str | None = Field(default=None, max_length=160)
    source_artifact_id: str | None = Field(default=None, max_length=160)
    source_version: int | None = Field(default=None, ge=1, le=1_000_000)


class AgentTaskSummaryEditRequest(AgentRequestModel):
    request_id: str = Field(min_length=1, max_length=160)
    expected_version: int = Field(ge=1, le=1_000_000)
    content_text: str = Field(min_length=1, max_length=20_000)


class AgentTaskDecisionEditRequest(AgentRequestModel):
    request_id: str = Field(min_length=1, max_length=160)
    expected_version: int = Field(ge=1, le=1_000_000)
    content_text: str = Field(min_length=1, max_length=20_000)


class AgentTaskActionRequest(AgentRequestModel):
    request_id: str = Field(min_length=1, max_length=160)
    expected_version: int = Field(ge=1, le=1_000_000)


class AgentInteractionRequest(AgentRequestModel):
    interaction_id: str | None = Field(default=None, max_length=200)
    tool_call_id: str | None = Field(default=None, max_length=200)
    version: int | None = Field(default=None, ge=1, le=1_000_000)
    approved: bool | None = None
    decision: Literal["approve", "reject"] | None = None
    answer: str | None = Field(default=None, max_length=8_000)
    reason: str = Field(default="", max_length=1_000)


class AgentOperationReconcileRequest(AgentRequestModel):
    decision: Literal["applied", "not_applied"]


class AgentArtifactApplyRequest(AgentRequestModel):
    """Apply an artifact the author already reviewed.

    There is deliberately no content, target or tool field here: the server reads the
    reviewed bytes from the durable artifact and writes to the document that artifact is
    bound to. Accepting a body would let a caller apply text nobody reviewed, and
    accepting a target would let it land somewhere the author never looked.
    """

    artifact_version: int | None = Field(default=None, ge=1, le=1_000_000)
    request_id: str | None = Field(default=None, max_length=160)
    target_version: str | None = Field(default=None, max_length=128)


class AgentArtifactReviseRequest(AgentRequestModel):
    """Author-side revision of a staged artifact.

    ``expected_artifact_version`` is required by the route, not by the model: the
    handler has to answer ``precondition_required`` rather than a bare 422, because a
    client that forgot the precondition is exactly the client that overwrites someone
    else's edit.
    """

    expected_artifact_version: int | None = Field(default=None, ge=1, le=1_000_000)
    title: str | None = Field(default=None, max_length=200)
    content: str | None = Field(default=None, max_length=80_000)
    kind: str | None = Field(default=None, max_length=40)
    target_document_id: str | None = Field(default=None, max_length=128)
    target_chapter_id: str | None = Field(default=None, max_length=128)
    base_fingerprint: str | None = Field(default=None, max_length=128)
    parent_artifact_id: str | None = Field(default=None, max_length=160)
    # Deliberately a plain string: the store owns the status vocabulary (it also refuses
    # `applied`, which no PATCH may set), and a Literal here would answer this mistake
    # with an untyped 400 instead of the documented `invalid_patch` code.
    status: str | None = Field(default=None, max_length=24)


class AgentShortTermMemoryRequest(AgentRequestModel):
    content: str = Field(min_length=1, max_length=200_000)
    expected_revision: int | None = Field(default=None, ge=0, le=1_000_000)


class AgentLongTermMemoryRequest(AgentRequestModel):
    kind: Literal["preference", "workflow", "lesson", "episode", "constraint", "summary"]
    content: str = Field(min_length=1, max_length=20_000)
    title: str = Field(default="", max_length=240)
    summary: str = Field(default="", max_length=2_000)
    confidence: float = Field(default=0.5, ge=0, le=1)


class AgentMemoryRevisionRequest(AgentRequestModel):
    expected_revision: int = Field(ge=1, le=1_000_000)


def public_pending(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, Mapping):
        return None
    result: dict[str, Any] = {}
    for key in ("id", "batch_id", "kind", "version", "expires_at", "items"):
        if key in value:
            result[key] = value[key]
    items = []
    for item in value.get("items") or []:
        if not isinstance(item, Mapping):
            continue
        projected = {
            key: item[key]
            for key in ("interaction_id", "tool_call_id", "tool_name", "kind", "status", "args", "preview", "metadata", "version", "expires_at")
            if key in item
        }
        items.append(bounded_value(projected, 12_000))
    result["items"] = items
    return bounded_value(result, 24_000)


def public_session(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    allowed = (
        "id", "project_id", "agent_id", "chapter_id", "title", "context", "authorization_mode",
        "created_at", "updated_at", "archived", "attention",
    )
    return bounded_value({key: value[key] for key in allowed if key in value}, 32_000)


def public_turn(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    allowed = (
        "id", "session_id", "project_id", "request_id", "prompt", "chapter_id", "context",
        "status", "assistant_text", "pending_interaction", "error_code", "error_message",
        "attempt_count", "created_at", "updated_at", "version",
    )
    projected = {key: value[key] for key in allowed if key in value}
    context = projected.get("context")
    if isinstance(context, Mapping):
        public_context = dict(context)
        public_context.pop("recovery_source_snapshot", None)
        public_context.pop("recovery_artifact_spec", None)
        public_context.pop("recovery_continuation", None)
        projected["context"] = public_context
    if "pending_interaction" in projected:
        projected["pending_interaction"] = public_pending(projected["pending_interaction"])
    return bounded_value(projected, 64_000)


def public_attempt(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """A retryable execution's author-facing provenance without its config or transcript."""
    if value is None:
        return None
    allowed = (
        "id", "turn_id", "run_id", "attempt_no", "trigger", "status",
        "retry_of_attempt_id", "error_code", "created_at", "started_at", "completed_at",
    )
    projected = {key: value[key] for key in allowed if key in value}
    usage = value.get("usage")
    if isinstance(usage, Mapping):
        usage_allowed = (
            "requests", "tool_calls", "input_tokens", "max_input_tokens",
            "output_tokens", "total_tokens", "cost", "price_version", "duration_ms",
        )
        safe_usage = {key: usage[key] for key in usage_allowed if key in usage}
        # A bare number is not an estimate. Cost is reportable only when its exact
        # pricing table/version travels with the value.
        if not str(safe_usage.get("price_version") or "").strip():
            safe_usage["cost"] = None
            safe_usage["price_version"] = None
        projected["usage"] = safe_usage
    else:
        projected["usage"] = None
    return bounded_value(projected, 8_000)


ARTIFACT_FIELDS = (
    "artifact_id",
    "project_id",
    "session_id",
    "turn_id",
    "attempt_id",
    "task_id",
    "item_id",
    "kind",
    "title",
    "artifact_version",
    "target_document_id",
    "target_chapter_id",
    "base_fingerprint",
    "parent_artifact_id",
    "applied_result",
    "revision_history",
    "revision_history_truncated",
    "content_ref",
    "content_sha256",
    "content_chars",
    "source_manifest",
    "status",
    "incomplete",
    "applicable",
    "applied_operation_id",
    "created_at",
    "updated_at",
)


def public_artifact(value: Mapping[str, Any] | None, *, include_content: bool = False) -> dict[str, Any] | None:
    """The reviewable shape of a staged artifact.

    The allowlist is the boundary: a raw store row carries the model's result history
    and hidden reasoning next to the text, and neither belongs in a payload the author
    shares or an agent re-reads. ``content`` appears only where it was asked for.
    """
    if value is None:
        return None
    fields = ARTIFACT_FIELDS + (("content",) if include_content else ())
    projected = {key: value[key] for key in fields if key in value}
    return bounded_value(projected, 96_000)


def public_event(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    allowed = ("id", "session_id", "project_id", "turn_id", "sequence", "type", "status", "payload", "created_at")
    projected = {key: value[key] for key in allowed if key in value}
    if "payload" in projected:
        projected["payload"] = bounded_value(projected["payload"], 12_000)
    return bounded_value(projected, 16_000)


def public_operation(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    allowed = (
        "operation_id", "turn_id", "tool_call_id", "tool_name", "status",
        "result", "error", "created_at", "updated_at",
    )
    projected = {key: value[key] for key in allowed if key in value}
    preview = value.get("preview")
    if isinstance(preview, Mapping):
        projected["preview"] = bounded_value(
            {
                key: preview[key]
                for key in (
                    "operation", "summary", "target", "risk", "reversible",
                    "before_hash", "after_hash", "diff", "cwd", "timeout_seconds",
                )
                if key in preview
            },
            16_000,
        )
    return bounded_value(projected, 24_000)
