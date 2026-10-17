"""HTTP and public DTO contracts for Agent v2.

These models deliberately separate browser input from server-owned provider,
model, tool, and execution authority.  The public mappers are allowlists so a
new internal Store column cannot accidentally become a browser API field.
"""

from __future__ import annotations

from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .agent_limits import bounded_value
from .agent_capability_status import (
    CAPABILITY_STATUS_CONTEXT_KEY,
    MAX_CAPABILITY_STATUS_RECORDS,
    normalize_status_record,
)


class AgentRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentSessionRequest(AgentRequestModel):
    chapter_id: str | None = Field(default=None, max_length=200)
    context: dict[str, Any] = Field(default_factory=dict)
    title: str = Field(default="", max_length=160)
    authorization_mode: Literal["ask", "auto", "full"] = "auto"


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


class AgentSkillArchiveAttachmentRequest(AgentRequestModel):
    """A server-issued handle for one Skill ZIP uploaded to this session."""

    archive_id: str = Field(min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")
    filename: str = Field(min_length=5, max_length=240)
    sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_filename(self) -> "AgentSkillArchiveAttachmentRequest":
        if (
            not self.filename.lower().endswith(".zip")
            or "/" in self.filename
            or "\\" in self.filename
            or any(ord(character) < 32 or ord(character) == 127 for character in self.filename)
        ):
            raise ValueError("invalid Skill archive filename")
        return self


class AgentTargetSelectionRequest(AgentRequestModel):
    kind: Literal["chapter", "document"]
    id: str = Field(min_length=1, max_length=200)


class AgentMessageRequest(AgentRequestModel):
    request_id: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=1, max_length=20_000)
    chapter_id: str | None = Field(default=None, max_length=200)
    target_selection: AgentTargetSelectionRequest | None = None
    context: dict[str, Any] = Field(default_factory=dict)
    # Workflow is a first-class field rather than a free-form context key. Some workflows
    # shape a reviewable artifact; others constrain a proposal-only task. Unknown names
    # are refused instead of quietly degrading to "just answer".
    workflow: Literal["", "continue_chapter", "rewrite_selection", "continuity_check", "canon_completion"] = ""
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"] | None = None
    skills: list[AgentSkillSelectionRequest] = Field(default_factory=list, max_length=8)
    skill_archives: list[AgentSkillArchiveAttachmentRequest] = Field(default_factory=list, max_length=1)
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
        archive_ids = [archive.archive_id for archive in self.skill_archives]
        if len(archive_ids) != len(set(archive_ids)):
            raise ValueError("skill_archives must not contain duplicate archives")
        return self


class AgentSkillCatalogRequest(AgentRequestModel):
    """Current composer scope used to apply the existing Skill visibility filter."""

    context: dict[str, Any] = Field(default_factory=dict)


class AgentContextCompressionCreateRequest(AgentRequestModel):
    operation_id: str = Field(min_length=1, max_length=160)
    retry_of_operation_id: str | None = Field(default=None, min_length=1, max_length=160)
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


class AgentAnswerFeedbackRequest(AgentRequestModel):
    """An author's optional rating for one exact, completed answer attempt."""

    rating: Literal["up", "down"] | None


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


# Match the bounded durable batch size in AgentStore. A smaller public cap can
# silently drop the tail of a valid approval batch and leave its turn waiting.
MAX_PUBLIC_PENDING_CHARS = 64_000
MAX_PUBLIC_TURN_CHARS = 160_000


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
        if item.get("revalidation_code") == "approval_revalidation_required":
            projected["revalidation_code"] = "approval_revalidation_required"
        items.append(bounded_value(projected, 12_000))
    result["items"] = items
    return bounded_value(result, MAX_PUBLIC_PENDING_CHARS)


_PRIVATE_ROUTING_FIELDS = frozenset({
    "_agent_tool_exposure_manifest",
    "_agent_tool_routing_trace_history",
    CAPABILITY_STATUS_CONTEXT_KEY,
    "exposure_manifest",
    "routing_trace",
})


def _without_private_routing(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            key: _without_private_routing(item)
            for key, item in value.items()
            if key not in _PRIVATE_ROUTING_FIELDS
        }
    if isinstance(value, (list, tuple)):
        return [_without_private_routing(item) for item in value]
    return value


def public_session(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    allowed = (
        "id", "project_id", "agent_id", "chapter_id", "title", "context", "authorization_mode",
        "created_at", "updated_at", "archived", "attention",
    )
    return bounded_value({key: value[key] for key in allowed if key in value}, 32_000)


#: 只读子任务给作者看的字段。刻意**不含** spawn 身份、父/子 run id、模型动作与 provider 细节：
#: 作者需要的是「它在做什么、做到哪一步、结果是什么、花了多少」，不是内部身份。
CHILD_RUN_PUBLIC_FIELDS = (
    "child_run_id", "status", "profile", "instruction", "tools", "material_refs",
    "budget_unit", "budget_reserved", "budget_used", "result", "result_source",
    "result_version", "error_code", "created_at", "updated_at",
)
CHILD_RUN_MAX_TEXT_CHARS = 4_000


def public_child_run(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """一次只读子任务的作者侧投影：状态、结果、来源版本与用量，别的都不出去。"""

    if not value:
        return None
    projected = {key: value[key] for key in CHILD_RUN_PUBLIC_FIELDS if key in value}
    findings = ""
    result = value.get("result")
    if isinstance(result, Mapping):
        findings = str(result.get("findings") or "")
        projected["result"] = {
            "findings": findings[:CHILD_RUN_MAX_TEXT_CHARS],
            "sources": [str(item) for item in (result.get("sources") or ())][:64],
            "truncated": len(findings) > CHILD_RUN_MAX_TEXT_CHARS,
        }
    instruction = str(value.get("instruction") or "")
    projected["instruction"] = instruction[:CHILD_RUN_MAX_TEXT_CHARS]
    projected.setdefault("status", "")
    return projected


def public_turn(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    allowed = (
        # Keep the actionable batch ahead of larger transcript/context fields so
        # an outer turn budget cannot hide the approvals that unblock the turn.
        "id", "session_id", "project_id", "status", "pending_interaction",
        "request_id", "prompt", "chapter_id", "context", "assistant_text", "error_code", "error_message",
        "attempt_count", "created_at", "updated_at", "version",
    )
    projected = {key: value[key] for key in allowed if key in value}
    children = value.get("child_runs")
    if isinstance(children, (list, tuple)) and children:
        projected_children = [
            item
            for item in (public_child_run(child) for child in children[:8] if isinstance(child, Mapping))
            if item is not None
        ]
        if projected_children:
            projected["child_runs"] = projected_children
    context = projected.get("context")
    if isinstance(context, Mapping):
        records = context.get(CAPABILITY_STATUS_CONTEXT_KEY)
        if isinstance(records, list):
            statuses = []
            for item in records[:MAX_CAPABILITY_STATUS_RECORDS]:
                row = normalize_status_record(
                    item,
                    project_id=value.get("project_id"),
                    session_id=value.get("session_id"),
                    turn_id=value.get("id"),
                )
                if row is not None:
                    statuses.append(row)
            if statuses:
                projected["capability_statuses"] = statuses
        public_context = _without_private_routing(context)
        public_context.pop("recovery_source_snapshot", None)
        public_context.pop("recovery_artifact_spec", None)
        public_context.pop("recovery_continuation", None)
        projected["context"] = public_context
    if "pending_interaction" in projected:
        projected["pending_interaction"] = public_pending(projected["pending_interaction"])
    return bounded_value(projected, MAX_PUBLIC_TURN_CHARS)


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
        payload = _without_private_routing(projected["payload"])
        if projected.get("type") == "assistant_thinking_delta" and isinstance(payload, Mapping):
            # This event is the author's bounded view of the model's thinking text,
            # not a raw provider frame. Keep only the product fields; signatures and
            # vendor-specific keys must never cross the DTO boundary.
            payload = {
                key: payload[key]
                for key in ("activity", "thinking_delta")
                if key in payload
                and (key != "thinking_delta" or isinstance(payload[key], str))
                and (key != "activity" or payload[key] == "thinking")
            }
        projected["payload"] = bounded_value(payload, 12_000)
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
