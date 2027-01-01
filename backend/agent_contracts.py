"""HTTP and public DTO contracts for Agent v2.

These models deliberately separate browser input from server-owned provider,
model, tool, and execution authority.  The public mappers are allowlists so a
new internal Store column cannot accidentally become a browser API field.
"""

from __future__ import annotations

from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from .agent_limits import MAX_AGENT_PROMPT_CHARS, bounded_value
from .agent_runtime.stream_diagnostics import public_stream_diagnostics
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
    team_collaboration_enabled: bool = False


class AgentTeamCollaborationUpdateRequest(AgentRequestModel):
    enabled: bool


class AgentChildMessageRequest(AgentRequestModel):
    request_id: str = Field(min_length=1, max_length=160, pattern=r"\S")
    message: str = Field(min_length=1, max_length=4_000, pattern=r"\S")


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
    content: str = Field(min_length=1, max_length=MAX_AGENT_PROMPT_CHARS)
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

    @model_validator(mode="after")
    def validate_skill_selections(self) -> "AgentMessageRequest":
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


class AgentInteractionRequest(AgentRequestModel):
    interaction_id: str | None = Field(default=None, min_length=1, max_length=200)
    tool_call_id: str | None = Field(default=None, min_length=1, max_length=200)
    version: int | None = Field(default=None, ge=1, le=1_000_000)
    approved: StrictBool | None = None
    decision: Literal["approve", "reject"] | None = None
    answer: str | None = Field(default=None, max_length=8_000)
    reason: str = Field(default="", max_length=1_000)

    @model_validator(mode="after")
    def validate_decision(self) -> "AgentInteractionRequest":
        if self.decision is not None and self.approved is not None and self.approved != (self.decision == "approve"):
            raise ValueError("approved and decision disagree")
        has_decision = self.approved is not None or self.decision is not None
        if has_decision == (self.answer is not None):
            raise ValueError("provide either an approval decision or an answer")
        return self


class AgentPlanStepInteractionRequest(AgentRequestModel):
    approved: StrictBool
    interaction_id: str | None = Field(default=None, max_length=200)
    tool_call_id: str | None = Field(default=None, max_length=200)
    reason: str = Field(default="", max_length=1_000)

    @model_validator(mode="after")
    def require_target(self) -> "AgentPlanStepInteractionRequest":
        if not self.interaction_id and not self.tool_call_id:
            raise ValueError("plan approval requires an interaction or tool call ID")
        return self


class AgentAnswerFeedbackRequest(AgentRequestModel):
    """An author's optional rating for one exact, completed answer attempt."""

    rating: Literal["up", "down"] | None


class AgentOperationReconcileRequest(AgentRequestModel):
    #: 本地工具由作者给出判定；外部（MCP）操作**不接受**作者的判定 —— 证据决定结论，
    #: 所以这里可以是 null（"请服务端去核对"）。本地工具缺 decision 时服务端拒绝。
    decision: Literal["applied", "not_applied"] | None = None


class AgentArtifactStageDraftRequest(AgentRequestModel):
    artifact_version: int = Field(ge=1, le=1_000_000, strict=True)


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
    # Only for an explicitly reviewed replacement of a requested continuation.
    replacement_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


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


class AgentLayeredMemoryRequest(AgentRequestModel):
    """One entry for the account or project layer (always-on, author-editable)."""

    text: str = Field(min_length=1, max_length=2_000)
    # 0 is a valid revision here: an empty layer file starts at 0, unlike a memory row.
    expected_revision: int | None = Field(default=None, ge=0, le=1_000_000)


class AgentLayeredMemoryUpdateRequest(AgentRequestModel):
    text: str = Field(min_length=1, max_length=2_000)
    expected_revision: int = Field(ge=0, le=1_000_000)


class AgentLayeredMemoryDeleteRequest(AgentRequestModel):
    expected_revision: int = Field(ge=0, le=1_000_000)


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
    "_intent_policy_version", "_intent_source", "_intent_task", "_blueprint_request", "_book_settings",
    "_creation_request", "_creation_guidance", "_workflow_offer", "_creative_workflow_version",
    "_agent_answer_constraints", "_workflow_context_version",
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
        "team_collaboration_enabled", "team_collaboration_source",
        "created_at", "updated_at", "archived", "attention",
    )
    return bounded_value({key: value[key] for key in allowed if key in value}, 32_000)


#: 只读子任务给作者看的字段。刻意**不含** spawn 身份、父/子 run id、模型动作与 provider 细节：
#: 作者需要的是「它在做什么、做到哪一步、结果是什么、花了多少」，不是内部身份。
CHILD_RUN_PUBLIC_FIELDS = (
    "child_run_id", "status", "profile", "instruction", "tools", "material_refs",
    "budget_unit", "budget_reserved", "budget_used", "result",
    "result_version", "error_code", "created_at", "updated_at",
)
CHILD_RUN_MAX_TEXT_CHARS = 4_000
# Generated by the host, unlike tool call IDs supplied by the model.
AUTHOR_CHILD_PREFIX = "child_author_"

#: 作者侧看得到的最多几条缺项/已读证据（超出就截断，不让一行 DTO 无限长）。
CHILD_RUN_MAX_GAP_ITEMS = 32


def _child_run_budget(value: Mapping[str, Any], result: Mapping[str, Any]) -> dict[str, Any]:
    """四个分开的额度事实（RB03）：requested / granted / charged / remaining。

    终态之后 `budget_reserved` 会被释放成 0，所以"获批多少"不能只看那一列：优先读结果里持久下来的
    那一份（它在结算之前写下），否则回退到关系行上的四个原始列。
    """

    stored = result.get("budget") if isinstance(result.get("budget"), Mapping) else None
    requested = float(value.get("budget_requested") or 0.0)
    granted = float(value.get("budget_reserved") or 0.0) or requested
    charged = float(value.get("budget_used") or 0.0)
    if isinstance(stored, Mapping):
        requested = float(stored.get("requested") or requested)
        granted = float(stored.get("granted") or granted)
        charged = float(stored.get("charged") or charged)
    return {
        "unit": str(value.get("budget_unit") or "model_requests"),
        "requested": requested,
        "granted": granted,
        "charged": charged,
        "remaining": max(0.0, granted - charged),
        "limited_by_cap": bool(requested > granted + 1e-9),
        "finalization_used": bool(
            isinstance(stored, Mapping) and stored.get("finalization_used")
        ),
    }


def public_expert_kind(options: Mapping[str, Any]) -> dict[str, str]:
    """Only expose the kind. A role name alone doesn't authenticate an expert."""
    if options.get("builtin_expert") is True:
        return {"expert_kind": "builtin"}
    if options.get("custom_agent_id"):
        return {"expert_kind": "project"}
    return {}


def public_child_run(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """一次只读子任务的作者侧投影：状态、完成度与缺项、结果、来源版本与额度，别的都不出去。

    RB03/RB04：完成度（complete/partial/none/unknown）、停止原因、已读证据与缺项与执行终态**分开**
    展示 —— 作者要能看到"查到什么、哪些没查、为什么停、用了几次"。旧记录没有这些字段时给 `unknown`，
    不拿旧成功补一个 `complete`。
    """

    if not value:
        return None
    projected = {key: value[key] for key in CHILD_RUN_PUBLIC_FIELDS if key in value}
    findings = ""
    result = value.get("result")
    if isinstance(result, Mapping):
        findings = str(result.get("findings") or "")
        # 长结论：行里只有有界预览，全文在 durable artifact 里按 ref 分片读回。
        projected["result"] = {
            "findings": findings[:CHILD_RUN_MAX_TEXT_CHARS],
            "sources": [str(item) for item in (result.get("sources") or ())][:64],
            "truncated": bool(result.get("truncated")) or len(findings) > CHILD_RUN_MAX_TEXT_CHARS,
            "result_ref": str(result.get("result_ref") or ""),
            "result_sha256": str(result.get("result_sha256") or ""),
            "result_chars": int(result.get("result_chars") or len(findings)),
        }
        projected["completion"] = str(result.get("completion") or "unknown")
        projected["stop_reason"] = str(result.get("stop_reason") or "")
        projected["unverified"] = [
            str(item)[:400] for item in (result.get("unverified") or ())
        ][:CHILD_RUN_MAX_GAP_ITEMS]
        status_value = str(value.get("status") or "")
        has_partial = bool(result.get("partial")) or (bool(findings) and status_value not in {"", "succeeded"})
        projected["partial"] = has_partial
        delivery_state = str(result.get("delivery_state") or "")
        if not delivery_state:
            if status_value == "succeeded" and projected["completion"] == "complete":
                delivery_state = "complete"
            elif has_partial and result.get("cited_evidence"):
                delivery_state = "partial_with_evidence"
            elif has_partial:
                delivery_state = "partial"
            elif status_value in {"cancelled", "outcome_unknown"}:
                delivery_state = status_value
            else:
                delivery_state = "failed"
        projected["delivery_state"] = delivery_state
        # 已读证据：只带"读了哪个工具/哪条引用/读回了几段"这类身份，不带任何正文副本。
        checked: list[dict[str, Any]] = []
        for item in list(result.get("checked") or ())[:CHILD_RUN_MAX_GAP_ITEMS]:
            if not isinstance(item, Mapping):
                continue
            row = {
                key: str(item.get(key) or "")[:200]
                for key in ("kind", "ref", "name", "version", "tool", "call_id", "artifact_ref")
                if item.get(key)
            }
            if item.get("original_chars"):
                row["original_chars"] = int(item.get("original_chars") or 0)
            if row:
                checked.append(row)
        projected["checked"] = checked
        projected["completion_downgrades"] = [
            str(item)[:120] for item in (result.get("completion_downgrades") or ())
        ][:8]
        raw_clarification = result.get("clarification")
        if isinstance(raw_clarification, Mapping):
            c_question = str(raw_clarification.get("question") or "").strip()[:600]
            if c_question:
                c_options = [
                    str(opt).strip()[:200]
                    for opt in (raw_clarification.get("options") or ())
                    if str(opt).strip()
                ][:6]
                projected["clarification"] = {"question": c_question, "options": c_options}
    else:
        # 旧记录 / 还没写结果：完成度如实未知。
        projected.setdefault("completion", "unknown")
        projected.setdefault("stop_reason", "")
        projected.setdefault("unverified", [])
        projected.setdefault("checked", [])
        projected.setdefault("partial", False)
        projected.setdefault("delivery_state", str(value.get("status") or "unknown"))
    projected["budget"] = _child_run_budget(value, result if isinstance(result, Mapping) else {})
    options = value.get("options") if isinstance(value.get("options"), Mapping) else {}
    role = str(options.get("role") or value.get("role") or "").strip()[:80]
    if role:
        projected["role"] = role
    raw_tier = str(options.get("model_tier") or value.get("model_tier") or "").strip().lower()
    if raw_tier in {"inherit", "fast"}:
        projected["model_tier"] = raw_tier
    target_scope = str(options.get("target_scope") or value.get("target_scope") or "").strip()[:120]
    if target_scope:
        projected["target_scope"] = target_scope
    continued_from = str(
        options.get("continued_from_child_run_id") or value.get("continued_from_child_run_id") or ""
    ).strip()[:120]
    if continued_from:
        projected["continued_from_child_run_id"] = continued_from
    if str(value.get("child_run_id") or "").startswith(AUTHOR_CHILD_PREFIX):
        projected["author_followup"] = True
    subagent_type = str(options.get("subagent_type") or value.get("subagent_type") or "").strip()[:64]
    if subagent_type:
        projected["subagent_type"] = subagent_type
    projected.update(public_expert_kind(options))
    if "options" not in value and value.get("expert_kind") in ("project", "builtin"):
        projected["expert_kind"] = value["expert_kind"]
    raw_exec_mode = str(options.get("execution_mode") or value.get("execution_mode") or "").strip().lower()
    projected["execution_mode"] = "background" if raw_exec_mode == "background" else "sync"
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
            for item in (public_child_run(child) for child in children[:12] if isinstance(child, Mapping))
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
            "cache_read_tokens", "output_tokens", "total_tokens", "cost", "price_version",
            "duration_ms",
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
        if projected.get("type") == "provider_stream_diagnostics":
            payload = public_stream_diagnostics(payload)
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


def _public_mcp_binding(binding: Any) -> dict[str, Any] | None:
    """The bounded, secret-free slice of a frozen external binding the UI may see.

    `Timeline` decides whether an `outcome_unknown` external row can be verified from
    exactly two facts: that this is an MCP operation, and which read-only tool is the
    configured evidence tool. Everything else (revisions, effects) is context. Argument
    values, headers, env and the connection are deliberately absent — the author's
    evidence recipe lives in the project grant, not in a timeline row.
    """

    if not isinstance(binding, Mapping):
        return None
    if str(binding.get("kind") or "") != "mcp":
        return None
    projected: dict[str, Any] = {
        key: binding[key]
        for key in (
            "kind",
            "server_id",
            "remote_tool",
            "alias",
            "tool_version",
            "effects",
            "policy_revision",
            "protocol",
            "transport",
            "config_revision",
            "authorization_scope",
        )
        if key in binding
    }
    verification = binding.get("verification")
    if isinstance(verification, Mapping):
        recipe: dict[str, Any] = {}
        if isinstance(verification.get("remote_name"), str):
            recipe["remote_name"] = verification["remote_name"]
        arguments = verification.get("arguments")
        if isinstance(arguments, Mapping):
            # Only the *shape* of the mapping: which argument is copied from the original
            # call. A literal value is reported as present, never echoed.
            recipe["arguments"] = {
                str(name): (
                    f"from_argument:{rule['from_argument']}"
                    if isinstance(rule, Mapping) and "from_argument" in rule
                    else "literal"
                )
                for name, rule in arguments.items()
            }
        applied_when = verification.get("applied_when")
        if isinstance(applied_when, Mapping):
            recipe["applied_when"] = {
                key: applied_when[key]
                for key in ("field", "at_least", "equals")
                if key in applied_when
            }
        if recipe:
            projected["verification"] = recipe
    return projected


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
        # 外部操作的冻结绑定必须出现在 operations 列表里：Timeline 靠它决定要不要给
        # 「核对服务端证据」按钮。少了这一段，那条分支在真实产品里永远不会渲染。
        binding = _public_mcp_binding(preview.get("mcp_binding"))
        if binding is not None:
            projected["preview"]["mcp_binding"] = binding
    return bounded_value(projected, 24_000)
