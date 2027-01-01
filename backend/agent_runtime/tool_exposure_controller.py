"""Strongly-typed controller and state machine for agent tool exposure & routing.

Extracted from `backend/agent_runtime/runner.py` (Stage 3 #6/#11) to separate
declaration routing, exposure fingerprinting, capability discovery expansion,
policy narrowing, settlement, and missing-tool guidance from the core agent
loop driver.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Callable

from ..agent_authorization import authorization_mode_guidance, decide_tool_authorization, live_authorization_mode
from ..agent_capability_status import normalize_status_record
from ..agent_core.messages import get_current_tools, to_tool_declaration
from ..agent_core.types import StopReason, SystemMessage, TextContent, ToolResultMessage
from ..agent_harness import HarnessEvent, tool_protocol_notes_for
from ..agent_plot_flow import DRAFT_PHASES, DRAFT_READ_TOOLS, plot_tool_rejection
from ..agent_store import AgentConflict
from ..agent_tool_contracts import AgentToolContext, ToolDefinition, effective_tool_effects
from ..agent_tool_routing import (
    ALWAYS_ON_TOOL_NAMES,
    ROUTING_CAPABILITIES,
    ROUTING_PROFILES,
    ToolCapability,
    analyze_agent_tool_routing,
    bound_author_intent_text,
    discoverable_capability_members,
    route_agent_tools,
)
from ..agent_tools import AgentToolRegistry
from ..agent_tool_schemas import ExternalDiscoveryArgs
from .compact_tools import matches_compact_operation
from .declaration_plan import DeclarationPlan
from .extensions import tool_names_for
from .tool_exposure import (
    DISCOVERY_POLICY_VERSION,
    PROJECTED_SCHEMA_POLICIES,
    SessionToolCache,
    ToolExposureManifest,
    build_tool_exposure_manifest,
    declaration_budget_tokens,
    stable_tool_order,
    tool_exposure_fingerprints,
)
from .tools import core_tools

__all__ = [
    "ConfirmationRouteSignal",
    "ToolExposureRuntimeState",
    "ToolExposureState",
    "ToolExposureController",
    "resolve_confirmation_route_signal",
]


_COMPACT_DECLARATION_BUDGET = declaration_budget_tokens(8_192)

_WORKFLOW_ENTRY = {"creative_workflow", "tool_search", "request_tool_capabilities"}
_WORKFLOW_COMMON = _WORKFLOW_ENTRY | {"view_skill", "ask_user_question", "artifact.read"}
_WORKFLOW_PRELOAD = {
    "plan": {"read_chapter", "read_blueprint", "read_chapter_settlement", "search_story_context",
             "stage_blueprint_proposal", "stage_plot_graph", "read_plot_graph", "validate_plot_graph",
             "request_plot_confirmation"},
    "edit": {"read_plot_graph", "read_plot_node", "get_plot_changes", "validate_plot_graph", "propose_plot_patch"},
    "draft": {"read_chapter"},
    "rewrite": {"read_chapter"},
    "report": {"read_chapter", "read_blueprint", "search_story_context"},
    "chapter_proposal": {"read_chapter", "read_blueprint", "stage_blueprint_proposal", "search_story_context"},
    "book_proposal": {"read_blueprint", "stage_blueprint_proposal"},
}


def _compact_workflow(snapshot: Mapping[str, Any], names: Sequence[str] | set[str]) -> bool:
    # A resumed checkpoint must render the same catalog as its initial batch.
    version = snapshot.get("_workflow_context_version")
    return type(version) is int and version == 1 and _WORKFLOW_ENTRY.issubset(names)


def _phase_candidates(snapshot: Mapping[str, Any], definitions: list[ToolDefinition]) -> list[ToolDefinition]:
    """Use the same phase boundary when first routing and when restoring discovery."""
    phase = snapshot.get("_plot_phase")
    if phase in DRAFT_PHASES:
        return [d for d in definitions
                if d.access == "read" and not d.bound_external and d.name in DRAFT_READ_TOOLS]
    if phase == "edit":
        return [d for d in definitions if not plot_tool_rejection(snapshot, d)]
    if not phase and (snapshot.get("_creation_request") or {}).get("chapter_steps") == 1:
        # The workflow can project a scoped route without offering raw graph readers.
        return [d for d in definitions if d.category != "story.plot.read"]
    return definitions


_SHORT_PROPOSAL_CONFIRMATION = re.compile(
    r"(?:可以(?:的)?|好(?:的)?|行|没问题|同意)"
    r"(?:[，,\s]*(?:先)?(?:暂存|整理提案))?[。.!！\s]*"
)
_SHORT_MATERIALS_WRITE_CONFIRMATION = re.compile(
    r"(?:就这样|按这个来|按上面的来|照这个执行|可以(?:的)?|好(?:的)?|行|没问题|同意|确认)"
    r"(?:[，,\s]*(?:现在)?(?:直接)?(?:写入|入库|落库))?[。.!！\s]*"
)
_MATERIALS_APPROVAL_ASSERTION = re.compile(
    r"(?:对话中|对话里|前面的对话中|上面的对话中|刚才|前面|上面|之前)[^。！？?\n]{0,32}"
    r"(?:已|已经)(?:明确)?(?:批准|确认|采纳|同意)"
)
_MATERIAL_PROPOSAL_OFFER = re.compile(
    r"(?:补|新增|新建|创建|建立|整理|暂存|生成|提出)[^。！？?\n]{0,200}?"
    r"(?:关系|人物|角色|资料|设定|地点|故事线)(?:变更)?(?:提案|候选)"
)
_PROPOSAL_OFFER_QUESTION = re.compile(
    r"(?:要不要|是否需要|需不需要|需要我)[^。！？?\n]{0,80}"
    r"(?:排上|暂存|整理|生成|提出|补上|继续|开始)[？?]\s*$"
)
_MATERIALS_CANON_WRITE_QUESTION = re.compile(
    r"(?:要不要|是否需要|需不需要|需要我|要我|要现在|是否)[^。！？?\n]{0,260}"
    r"(?:直接)?(?:写入(?:正典|故事资料|资料库|资料)|写进正典|写进资料库|入库|进库|落库|提交到正典|"
    r"采用(?:这些|上面的|刚才的)?(?:资料|提案|关系)|采纳(?:这些|上面的|刚才的)?(?:资料|提案|关系))"
    r"[^。！？?\n]*[？?]"
)
_MATERIALS_CANON_WRITE_CONDITIONAL = re.compile(
    r"(?:如果|若)[^。！？?\n]{0,100}(?:你希望|你想|你要|需要我|想要)"
    r"[^。！？?\n]{0,140}(?:直接)?(?:写入(?:正典|故事资料|资料库|资料)|写进正典|写进资料库|入库|进库|落库|提交到正典|"
    r"采用(?:这些|上面的|刚才的)?(?:资料|提案|关系)|采纳(?:这些|上面的|刚才的)?(?:资料|提案|关系))"
)
_MATERIALS_CANON_WRITE_PENDING = re.compile(
    r"(?:待|等)[^。！？?\n]{0,100}(?:你确认|作者确认|确认后)"
    r"[^。！？?\n]{0,100}(?:写入|写进正典|入库|进库|落库|提交到正典|建立|创建)"
)
_MATERIALS_CANON_TARGET = re.compile(r"(?:人物|角色|关系|故事资料|资料|设定|地点|故事线|正典|提案)")
_MATERIALS_NO_WRITE_CUES = (
    "不涉及写入", "不写入", "暂不写入", "不入库", "暂不入库", "不落库", "暂不落库",
    "不要写入", "不要入库", "不要落库", "先别写入", "先别入库", "先别落库",
    "不提交到正典", "不要采用", "不采用", "先不采用", "撤回批准", "取消这批", "停止写入",
)
_MATERIALS_CHANGE_REQUEST = re.compile(
    r"(?:补充?|补上|新增|增加|新建|添加|加入|追加|建立|创建|修改|改成|更改|删除|移除|完善|重写|重新整理)"
    r"[^。！？?\n]{0,120}(?:关系|人物|角色|资料|设定|地点|故事线)"
    r"|(?:把|将)[^。！？?\n]{1,80}(?:关系|人物|角色|资料|设定|地点|故事线)"
    r"[^。！？?\n]{0,60}(?:补|补上|新增|增加|添加|加入|加上|建立|创建|修改|改成|更改|删除|移除)"
    r"|(?:第[一二三四五六七八九十\d]+条|其中一条|最后一条)[^。！？?\n]{0,80}(?:改为|改成|调整为|替换成)"
)


@dataclass(frozen=True)
class ConfirmationRouteSignal:
    """Structured routing signal derived from an author confirmation reply.

    Replaces brittle Chinese prefix concatenation between `CoreHarness.run` and
    `route_agent_tools` while preserving author-intent provenance.
    """

    profile_ids: tuple[str, ...] = ()
    history_evidence: tuple[str, ...] = ("current_author",)
    explicit_apply: bool = False


@dataclass
class ToolExposureRuntimeState:
    """Mutable per-run discovery/expansion counters stored alongside context metadata."""

    discovery_calls: int = 0
    expansion_count: int = 0
    exposure_version: int = 0
    pending_capability_requests: dict[str, list[str]] = field(default_factory=dict)
    refusals: dict[str, int] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any] | None) -> "ToolExposureRuntimeState":
        if not isinstance(raw, Mapping):
            return cls()
        pending_raw = raw.get("pending_capability_requests")
        pending: dict[str, list[str]] = {}
        if isinstance(pending_raw, Mapping):
            for key, values in pending_raw.items():
                if isinstance(values, (list, tuple)):
                    pending[str(key)] = [str(v) for v in values if isinstance(v, str)]
        refusals_raw = raw.get("refusals")
        refusals: dict[str, int] = {}
        if isinstance(refusals_raw, Mapping):
            for key, value in refusals_raw.items():
                try:
                    refusals[str(key)] = int(value)
                except (TypeError, ValueError):
                    continue
        return cls(
            discovery_calls=int(raw.get("discovery_calls") or 0),
            expansion_count=int(raw.get("expansion_count") or 0),
            exposure_version=int(raw.get("exposure_version") or 0),
            pending_capability_requests=pending,
            refusals=refusals,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "discovery_calls": self.discovery_calls,
            "expansion_count": self.expansion_count,
            "exposure_version": self.exposure_version,
            "pending_capability_requests": {
                k: list(v) for k, v in self.pending_capability_requests.items()
            },
            "refusals": dict(self.refusals),
        }


@dataclass
class ToolExposureState:
    """Strongly-typed mutable state for one active agent turn's tool exposure.

    Supports lightweight dict-style access (`state["manifest"]`, `state.get(...)`)
    so existing helpers and tests interoperate without untyped dict coupling.
    """

    manifest: ToolExposureManifest | None = None
    tool_context: AgentToolContext | None = None
    capability_status_rows: list[dict[str, Any]] = field(default_factory=list)
    capability_status_message: SystemMessage | None = None
    contract_fp_cache: dict[tuple[Any, ...], str] = field(default_factory=dict)
    # Only the start event carries op. Retain no other arguments or durable state.
    _pending_ops: dict[tuple[str, str], str] = field(default_factory=dict, repr=False)

    _FIELDS = frozenset({
        "manifest",
        "tool_context",
        "capability_status_rows",
        "capability_status_message",
        "contract_fp_cache",
    })

    def __getitem__(self, key: str) -> Any:
        if key not in self._FIELDS:
            raise KeyError(key)
        return getattr(self, key)

    def __setitem__(self, key: str, value: Any) -> None:
        if key not in self._FIELDS:
            raise KeyError(key)
        setattr(self, key, value)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key in self._FIELDS

    def get(self, key: str, default: Any = None) -> Any:
        if key not in self._FIELDS:
            return default
        value = getattr(self, key)
        return default if value is None else value


def _message_role_stop_text(message: Any) -> tuple[str, Any, str]:
    if isinstance(message, Mapping):
        role = str(message.get("role") or "")
        stop = message.get("stop_reason")
        blocks = message.get("content")
    else:
        role = str(getattr(message, "role", "") or "")
        stop = getattr(message, "stop_reason", None)
        blocks = getattr(message, "content", None)
    if isinstance(blocks, str):
        return role, stop, blocks
    if isinstance(blocks, Sequence):
        text = "\n".join(
            str(block.get("text") or "") if isinstance(block, Mapping) else str(getattr(block, "text", "") or "")
            for block in blocks
            if (block.get("type") if isinstance(block, Mapping) else getattr(block, "type", None)) == "text"
        )
        return role, stop, text
    return role, stop, ""


def _final_offer_paragraph(text: str) -> str:
    paragraph = re.split(r"\n\s*\n", text.strip())[-1]
    if len(paragraph) > 1_000:
        return ""
    return bound_author_intent_text(paragraph)


def _is_materials_canon_write_offer(text: str) -> bool:
    paragraphs = re.split(r"\n\s*\n", text.strip())
    for index, paragraph in enumerate(paragraphs):
        offer = bound_author_intent_text(paragraph)
        if not offer or any(cue in offer for cue in _MATERIALS_NO_WRITE_CUES):
            continue
        has_write_offer = (
            _MATERIALS_CANON_WRITE_QUESTION.search(offer) is not None
            or _MATERIALS_CANON_WRITE_CONDITIONAL.search(offer) is not None
            or _MATERIALS_CANON_WRITE_PENDING.search(offer) is not None
        )
        has_target = _MATERIALS_CANON_TARGET.search(offer) is not None
        if not has_target and index > 0:
            previous = bound_author_intent_text(paragraphs[index - 1])
            has_target = (
                not any(cue in previous for cue in _MATERIALS_NO_WRITE_CUES)
                and _MATERIALS_CANON_TARGET.search(previous) is not None
            )
        if has_write_offer and has_target:
            return True
    return False


def _has_prior_material_write_approval(
    history: Sequence[Any] | None,
    *,
    is_explicit_retry_fn: Callable[[str], bool],
) -> bool:
    if not history:
        return False
    awaiting_write_approval = False
    approved = False
    for message in history:
        role, stop, text = _message_role_stop_text(message)
        if role == "assistant":
            if stop == StopReason.STOP and _is_materials_canon_write_offer(text):
                awaiting_write_approval = True
                approved = False
            continue
        if role != "user":
            continue
        text = bound_author_intent_text(text).strip()
        if not text:
            continue
        affirmative = (
            _SHORT_MATERIALS_WRITE_CONFIRMATION.fullmatch(text) is not None
            or _MATERIALS_APPROVAL_ASSERTION.search(text) is not None
            or is_explicit_retry_fn(text)
        ) and not any(cue in text for cue in _MATERIALS_NO_WRITE_CUES)
        if awaiting_write_approval:
            approved = affirmative
            awaiting_write_approval = False
            continue
        if approved and (
            any(cue in text for cue in _MATERIALS_NO_WRITE_CUES)
            or _MATERIALS_CHANGE_REQUEST.search(text) is not None
        ):
            approved = False
    return approved


def resolve_confirmation_route_signal(
    prompt: str,
    history: Sequence[Any] | None,
    *,
    author_prompt: str | None = None,
    is_explicit_retry_fn: Callable[[str], bool] | None = None,
) -> ConfirmationRouteSignal:
    """Resolve an author's confirmation reply into structured profile signals."""

    base_evidence = ("current_author",) if (author_prompt if author_prompt is not None else prompt) else ()
    if not history:
        return ConfirmationRouteSignal(history_evidence=base_evidence)
    if is_explicit_retry_fn is None:
        from .runner import _is_explicit_retry_prompt

        is_explicit_retry_fn = _is_explicit_retry_prompt
    clean_prompt = bound_author_intent_text(author_prompt if author_prompt is not None else prompt).strip()
    carries_prior_approval = (
        (
            is_explicit_retry_fn(clean_prompt)
            or _MATERIALS_APPROVAL_ASSERTION.search(clean_prompt) is not None
        )
        and _MATERIALS_CHANGE_REQUEST.search(clean_prompt) is None
        and not any(cue in clean_prompt for cue in _MATERIALS_NO_WRITE_CUES)
        and _has_prior_material_write_approval(history, is_explicit_retry_fn=is_explicit_retry_fn)
    )
    write_approval = (
        _SHORT_MATERIALS_WRITE_CONFIRMATION.fullmatch(clean_prompt) is not None
        or _MATERIALS_APPROVAL_ASSERTION.search(clean_prompt) is not None
        or carries_prior_approval
    )
    stage_confirmation = _SHORT_PROPOSAL_CONFIRMATION.fullmatch(clean_prompt) is not None
    if not write_approval and not stage_confirmation:
        return ConfirmationRouteSignal(history_evidence=base_evidence)
    if any(cue in clean_prompt for cue in _MATERIALS_NO_WRITE_CUES):
        return ConfirmationRouteSignal(history_evidence=base_evidence)
    derived_evidence = (
        ("current_author", "author_history_derived")
        if clean_prompt
        else ("author_history_derived",)
    )
    role, stop, text = _message_role_stop_text(history[-1])
    if role != "assistant" or stop != StopReason.STOP:
        if carries_prior_approval:
            return ConfirmationRouteSignal(
                profile_ids=("materials_apply",),
                history_evidence=derived_evidence,
                explicit_apply=True,
            )
        return ConfirmationRouteSignal(history_evidence=base_evidence)
    offer = _final_offer_paragraph(text)
    final_paragraph_is_write_question = any(
        pattern.search(offer) is not None
        for pattern in (
            _MATERIALS_CANON_WRITE_QUESTION,
            _MATERIALS_CANON_WRITE_CONDITIONAL,
            _MATERIALS_CANON_WRITE_PENDING,
        )
    )
    direct_write_question = (
        final_paragraph_is_write_question
        and _is_materials_canon_write_offer(text)
    )
    retry_confirms_direct_write = (
        direct_write_question
        and is_explicit_retry_fn(clean_prompt)
        and _MATERIALS_CHANGE_REQUEST.search(clean_prompt) is None
    )
    if (write_approval or retry_confirms_direct_write) and direct_write_question:
        return ConfirmationRouteSignal(
            profile_ids=("materials_propose", "materials_apply"),
            history_evidence=derived_evidence,
            explicit_apply=True,
        )
    if carries_prior_approval:
        return ConfirmationRouteSignal(
            profile_ids=("materials_propose", "materials_apply"),
            history_evidence=derived_evidence,
            explicit_apply=True,
        )
    if not stage_confirmation:
        return ConfirmationRouteSignal(history_evidence=base_evidence)
    question = _PROPOSAL_OFFER_QUESTION.search(offer)
    if (
        question is None
        or len(_MATERIAL_PROPOSAL_OFFER.findall(offer)) != 1
        or any(cue in offer[:question.start()] for cue in ("不要", "不需要", "无需", "暂不", "先不", "不用", "不必", "别"))
    ):
        return ConfirmationRouteSignal(history_evidence=base_evidence)
    return ConfirmationRouteSignal(
        profile_ids=("materials_propose",),
        history_evidence=derived_evidence,
        explicit_apply=False,
    )


def _required_declarations(context: AgentToolContext, group: str, selected: set[str]) -> frozenset[str]:
    """Recheck everything promised by this request, including aggregate readers."""
    if context.declaration_plan is not None:
        expansion = context.declaration_plan.resolve(group, selected)
        return expansion.names if expansion is not None else frozenset()
    members = context.context_snapshot.get("_tool_routing_capability_tools")
    if not isinstance(members, Mapping):
        return frozenset()
    return frozenset(name for name in members.get(group, ()) if isinstance(name, str) and name)


def _external_group(definition: Any) -> ToolCapability:
    """One frozen binding per group, so a lookup never loads sibling schemas."""
    plugin = definition.category == "plugin"
    kind = "plugin" if plugin else "mcp"
    source = definition.binding_metadata.get("plugin_id" if plugin else "server_id")
    owner = re.sub(r"[^a-zA-Z0-9_-]", "_", str(source or "external"))[:32]
    action = definition.access if definition.access in {"read", "propose"} else "write"
    identity = json.dumps(
        [definition.name, definition.binding_metadata, getattr(definition.raw_arguments, "version", "")],
        sort_keys=True, ensure_ascii=True, default=str,
    )
    revision = hashlib.sha256(identity.encode("ascii")).hexdigest()[:16]
    return ToolCapability(
        id=f"external.{kind}.{owner}.{action}.{revision}",
        title=owner, description=definition.name, tool_names=(definition.name,),
        phases=("apply" if action == "write" else action,), effect_tags=definition.side_effects,
    )


class ToolExposureController:
    """Owns the full per-turn tool exposure lifecycle outside the core agent loop."""

    def __init__(
        self,
        *,
        registry: AgentToolRegistry,
        enabled_extensions: Any = None,
        routing_mode: str = "shadow",
        routing_strategy: str = "rules",
        semantic_priority: str = "rules_first",
        semantic_router: Any = None,
        model_provider: Callable[[], Any] = lambda: None,
        core_tools_fn: Callable[..., list[Any]] = core_tools,
        fingerprints_fn: Callable[..., tuple[str, str, int, int]] = tool_exposure_fingerprints,
        trace_record_fn: Callable[..., dict[str, Any]] | None = None,
        has_author_confirmation_fn: Callable[[Any, str], bool] | None = None,
        inherited_readonly_fn: Callable[..., tuple[str, ...]] | None = None,
        should_retain_readonly_fn: Callable[..., bool] | None = None,
        is_continuation_fn: Callable[[str], bool] | None = None,
        session_tool_cache: SessionToolCache | None = None,
    ) -> None:
        self.registry = registry
        self._session_tool_cache = session_tool_cache if session_tool_cache is not None else SessionToolCache()
        self.enabled_extensions = enabled_extensions
        self.routing_mode = routing_mode
        self.routing_strategy = routing_strategy
        self.semantic_priority = semantic_priority
        self.semantic_router = semantic_router
        self._model_provider = model_provider
        self._core_tools = core_tools_fn
        self._fingerprints = fingerprints_fn
        self._trace_record_fn = trace_record_fn
        self._has_author_confirmation_fn = has_author_confirmation_fn
        self._inherited_readonly_fn = inherited_readonly_fn
        self._should_retain_readonly_fn = should_retain_readonly_fn
        self._is_continuation_fn = is_continuation_fn

    def _window(self) -> int | None:
        model = self._model_provider()
        window = getattr(model, "context_window", None)
        return window if isinstance(window, int) else None

    async def prepare_exposure(
        self,
        context: AgentToolContext,
        prompt: str,
        *,
        cancellation_token: Any = None,
        history_evidence: Sequence[str] = ("current_author",),
        message_history: Sequence[Any] | None = None,
        author_prompt: str | None = None,
        confirmation_signal: ConfirmationRouteSignal | None = None,
    ) -> tuple[AgentToolContext, list[Any], ToolExposureManifest]:
        from . import runner as runner_mod

        trace_record_fn = self._trace_record_fn or runner_mod._routing_trace_record
        has_confirm_fn = self._has_author_confirmation_fn or runner_mod._has_author_confirmation
        inherited_fn = self._inherited_readonly_fn or runner_mod._inherited_readonly_capability_groups
        should_retain_fn = self._should_retain_readonly_fn or runner_mod._should_retain_previous_turn_readonly
        is_continuation_fn = self._is_continuation_fn or runner_mod._is_continuation_or_retry_prompt

        visible_definitions = self.registry.visible_definitions(context)
        if self.enabled_extensions is None:
            candidate_definitions = visible_definitions
        else:
            enabled_names = tool_names_for(self.registry, enabled=self.enabled_extensions)
            candidate_definitions = [
                definition
                for definition in visible_definitions
                if definition.name in enabled_names
            ]
        # Skill compatibility uses the deployment. Both initial and discovered
        # declarations must also respect the confirmed route's narrower read set.
        context = replace(context, deployable_tool_names=frozenset(d.name for d in candidate_definitions))
        candidate_definitions = _phase_candidates(context.context_snapshot, candidate_definitions)
        candidate_names = {definition.name for definition in candidate_definitions}
        context = replace(
            context,
            context_snapshot={
                **context.context_snapshot,
                "_authorization_mode_guidance": authorization_mode_guidance(
                    candidate_definitions, context.authorization_mode
                ),
            },
        )
        persisted = context.context_snapshot.get("_agent_tool_exposure_manifest")
        previous: ToolExposureManifest | None = None
        previous_order: tuple[str, ...] = ()
        routing_trace: dict[str, Any] | None = None
        capacity_limited_groups: set[str] = set()
        semantic_cancelled = False
        semantic_dispatch_reason = "routing_off"
        if persisted is not None:
            if not isinstance(persisted, Mapping):
                raise AgentConflict("persisted tool exposure manifest has an invalid shape")
            try:
                previous = ToolExposureManifest.from_record(persisted)
            except (TypeError, ValueError) as exc:
                raise AgentConflict(f"persisted tool exposure manifest is invalid: {exc}") from exc
            if (
                previous.project_id != context.project_id
                or previous.session_id != context.session_id
                or previous.turn_id != context.turn_id
            ):
                raise AgentConflict("persisted tool exposure manifest identity mismatch")
            selected_names = set(previous.selected_tool_names)
            proposed_names = set(previous.proposed_tool_names)
            routing_mode = previous.routing_mode
            exposure_version = previous.exposure_version
            request_sequence = previous.request_sequence
        else:
            route_started = time.monotonic()
            semantic_outcome: Any = None
            semantic_called = False
            skill_archive_attachments = context.context_snapshot.get("skill_archive_attachments")
            confirmed_profile_ids = confirmation_signal.profile_ids if confirmation_signal is not None else ()
            effective_prompt = (
                author_prompt
                if confirmation_signal is not None and confirmation_signal.profile_ids and author_prompt is not None
                else prompt
            )
            effective_history_evidence = (
                confirmation_signal.history_evidence
                if confirmation_signal is not None and confirmation_signal.profile_ids
                else history_evidence
            )
            write_policy = context.context_snapshot.get("write_policy")
            workflow = str(context.context_snapshot.get("workflow") or "")
            plot_phase = context.context_snapshot.get("_plot_phase")
            if plot_phase in ("plan", "edit"):
                workflow = f"plot_{plot_phase}"
            rule_analysis = analyze_agent_tool_routing(
                effective_prompt,
                workflow_hint=workflow,
                author_constraints=(write_policy,) if isinstance(write_policy, str) else (),
                skill_archive_attached=isinstance(skill_archive_attachments, (list, tuple))
                and bool(skill_archive_attachments),
                confirmed_profile_ids=confirmed_profile_ids,
            )
            # Decide whether a classifier is needed from the author analysis
            # alone. Build the actual tool closure and budget only once.
            semantic_status = "not_configured"
            semantic_profile_ids: Sequence[str] = ()
            semantic_revision = ""
            semantic_fallback = ""
            if self.routing_mode == "off" or self.semantic_priority == "off":
                semantic_dispatch_reason = "routing_off" if self.routing_mode == "off" else "strategy_disabled"
                semantic_status = semantic_fallback = "routing_off"
            elif self.semantic_priority == "rules_only":
                semantic_dispatch_reason = "strategy_disabled"
                semantic_status = "rules_only"
                semantic_fallback = "semantic_rules_only"
            elif self.routing_strategy != "hybrid":
                semantic_dispatch_reason = "rules_strategy"
            elif self.semantic_router is None:
                semantic_dispatch_reason = "router_unavailable"
                semantic_fallback = "semantic_backend_not_configured"
            else:
                semantic_dispatch_reason = rule_analysis.semantic_dispatch_reason(self.semantic_priority)
                if semantic_dispatch_reason == "rules_covered":
                    semantic_status = "skipped"
                    semantic_fallback = (
                        "semantic_rules_matched"
                        if self.semantic_priority == "rules_first" and rule_analysis.profile_ids
                        else "semantic_rules_first_covered"
                    )
                else:
                    semantic_called = True
                    semantic_fallback = ""
                    try:
                        outcome = await self.semantic_router.route(
                            bound_author_intent_text(effective_prompt),
                            author_phase=rule_analysis.phase,
                            cancellation_token=cancellation_token,
                        )
                        semantic_outcome = outcome
                        semantic_status = str(outcome.status or "failed")
                        semantic_profile_ids = tuple(outcome.profile_ids)
                        semantic_revision = str(outcome.backend_revision or "")
                        semantic_fallback = str(outcome.fallback_reason or "")
                    except asyncio.CancelledError:
                        semantic_status = "canceled"
                        semantic_fallback = "semantic_cancelled"
                        semantic_outcome = {
                            "trace": {
                                "result_source": "canceled_unknown",
                                "request_sent": False,
                                "request_status": "unknown",
                            }
                        }
                        semantic_cancelled = True
                    except Exception:
                        semantic_status = "failed"
                        semantic_fallback = "semantic_backend_failed"
            decision = route_agent_tools(
                effective_prompt,
                candidate_definitions,
                authorization_mode=context.authorization_mode,
                mode="off" if self.routing_mode == "off" else "routed",
                semantic_profile_ids=semantic_profile_ids,
                semantic_priority=(
                    self.semantic_priority
                    if getattr(self.semantic_router, "respects_semantic_priority", False)
                    and self.semantic_priority in {"rules_first", "decision_first"}
                    else "supplement"
                ),
                semantic_status=semantic_status,
                semantic_backend_revision=semantic_revision,
                semantic_fallback_reason=semantic_fallback,
                rule_analysis=rule_analysis,
                registered_definitions=self.registry.definitions(),
                visible_tool_names=candidate_names,
                confirmed_profile_ids=confirmed_profile_ids,
            )
            # Natural-language creative questions often have no story profile.
            # Keep just the read-only invitation available to the primary model,
            # without exposing management, staging or follow-up capabilities.
            snapshot = context.context_snapshot
            if (context.child_delegator and snapshot.get("_team_collaboration_licensed")
                    and not snapshot.get("_plot_phase") and not snapshot.get("child_run_id")
                    and (snapshot.get("_creative_consultation") or (
                        not decision.profile_ids and decision.phase == "read" and not snapshot.get("workflow")
                    ))):
                from ..agent_child_policy import READONLY_DELEGATION_TOOL

                if READONLY_DELEGATION_TOOL in candidate_names and READONLY_DELEGATION_TOOL not in decision.tool_names:
                    decision = replace(
                        decision,
                        tool_names=tuple(sorted((*decision.tool_names, READONLY_DELEGATION_TOOL))),
                    )
            proposed_names = candidate_names & set(decision.tool_names)
            inherited_readonly_groups: tuple[str, ...] = ()
            effective_author_prompt = effective_prompt if author_prompt is None else author_prompt
            is_continuation = (
                is_continuation_fn(effective_author_prompt)
                or bool(context.context_snapshot.get("_prior_turn_interrupted"))
            )
            retain_long_context = (
                not is_continuation
                and should_retain_fn(message_history, context.context_snapshot, decision)
            )
            if self.routing_mode == "routed" and message_history and (is_continuation or retain_long_context):
                inherited_readonly_groups = inherited_fn(
                    message_history,
                    candidate_definitions=candidate_definitions,
                    candidate_names=candidate_names,
                    context_reader_slot=decision.context_reader_slot,
                    include_previous_user_turn=retain_long_context,
                )
            # An opening checklist or a selected, unplanned chapter already
            # has one bounded reader. Defer broad context and enumeration.
            # Keep the deployable set intact for missing evidence and discovery,
            # but don't preload competing readers from either rules or history.
            request = snapshot.get("_creation_request") or {}
            guide = snapshot.get("_creation_guidance") or {}
            progress = (guide.get("chapter") or {}).get("progress") or {}
            planning = (
                request.get("chapter_steps") == 1 and write_policy == "no_write"
                and guide.get("phase") == "chapter_planning" and progress.get("step") == "plan_chapter"
                and set(decision.profile_ids) <= {"chapter_read", "blueprint"}
            )
            workflow_first = (
                self.routing_mode == "routed" and write_policy != "candidate_only"
                and not snapshot.get("_blueprint_request")
                and (planning or bool(request.get("materials_revision")))
                and {"creative_workflow", "request_tool_capabilities"} <= proposed_names
            )
            selected_names = proposed_names if self.routing_mode == "routed" else candidate_names
            if workflow_first:
                selected_names = selected_names.intersection(ALWAYS_ON_TOOL_NAMES)
            if self.routing_mode == "routed" and _compact_workflow(snapshot, selected_names):
                # Keep discovery intact for deeper reads, and leave unbound
                # planning free to locate or create a missing chapter.
                phase = plot_phase or request.get("action")
                chapter = snapshot.get("chapter_id")
                book_proposal = bool(snapshot.get("_book_settings"))
                if (
                    (chapter or book_proposal) and not plot_phase and not snapshot.get("_creative_consultation")
                    and (snapshot.get("_blueprint_request") or {}).get("scope_key")
                    == ("book" if book_proposal else f"chapter:{chapter}")
                    and {"stage_blueprint_proposal", "read_blueprint"} <= candidate_names
                    and not {"no_write", "no_candidate", "no_blueprint_write"}.intersection(decision.author_constraints)
                ):
                    # The server bound a specific proposal even when the router
                    # recommended only reading. Never include settlement or canon.
                    phase = "book_proposal" if book_proposal else "chapter_proposal"
                    proposed_names = proposed_names | {"stage_blueprint_proposal", "read_blueprint"}
                    selected_names = proposed_names
                    decision = replace(decision, tool_names=tuple(sorted(proposed_names)),
                                       capability_ids=tuple(sorted(set(decision.capability_ids)
                                                                   | {"story.blueprint", "story.blueprint.propose"})))
                if workflow_first or ((chapter or book_proposal) and phase in _WORKFLOW_PRELOAD):
                    selected_names = selected_names.intersection(_WORKFLOW_COMMON | _WORKFLOW_PRELOAD.get(phase, set()))
                    workflow_first = True
            preferred_read_capabilities = (
                self.required_read_capability_order(decision.profile_ids)
                if self.routing_mode == "routed" and decision.phase == "read"
                else ()
            )
            selected_names, capacity_limited_groups = self.fit_declarations_to_window(
                selected_names,
                candidate_definitions,
                preferred_capability_ids=preferred_read_capabilities,
            )
            if self.routing_mode == "routed" and message_history and (decision.profile_ids or is_continuation):
                previous_order = self._session_tool_cache.previous(context)
            if (previous_order or inherited_readonly_groups) and not capacity_limited_groups and not workflow_first:
                retained, retained_ids = self._retained_reads(
                    previous_order, inherited_readonly_groups, selected_names,
                    candidate_definitions, decision.context_reader_slot,
                )
                if retained:
                    proposed_names = proposed_names | retained
                    selected_names = selected_names | retained
                    decision = replace(
                        decision,
                        capability_ids=tuple(sorted(set(decision.capability_ids) | retained_ids)),
                        tool_names=tuple(sorted(set(decision.tool_names) | retained)),
                    )
            routing_mode = self.routing_mode
            exposure_version = 0
            request_sequence = 0
            authorization_requirements = []
            definitions_by_name = {item.name: item for item in candidate_definitions}
            for name in decision.tool_names:
                definition = definitions_by_name.get(name)
                if definition is None:
                    continue
                authorization = decide_tool_authorization(definition, context.authorization_mode)
                confirmed_adoption = (
                    authorization.requires_user_approval
                    and definition.access == "author_action"
                    and has_confirm_fn(context, definition.name)
                )
                if authorization.requires_user_approval:
                    requirement = "session_grant" if confirmed_adoption else "approval_required"
                    source = (
                        "author_confirmation" if confirmed_adoption
                        else "author_action" if definition.access == "author_action"
                        else "authorization_mode"
                    )
                elif definition.access == "read":
                    requirement = "read_only"
                    source = "read_only"
                else:
                    requirement = "session_grant"
                    source = "session_grant"
                authorization_requirements.append({
                    "tool_name": name,
                    "decision": requirement,
                    "source": source,
                })
            routing_trace = trace_record_fn(
                context=context,
                decision=decision,
                semantic_outcome=semantic_outcome,
                semantic_called=semantic_called,
                router=self.semantic_router,
                routing_mode=routing_mode,
                routing_strategy=self.routing_strategy,
                semantic_strategy=self.semantic_priority,
                history_evidence=effective_history_evidence,
                duration_ms=int((time.monotonic() - route_started) * 1000),
                catalog_version="capability-catalog-v2",
                rule_analysis=rule_analysis,
                semantic_dispatch_reason=semantic_dispatch_reason,
                authorization_requirements=authorization_requirements,
            )
            # A Full deployment may exceed one batch. Bound the diagnostic
            # recommendation too, or the saved manifest cannot be read back.
            if len(proposed_names) > DeclarationPlan.MAX_NAMES:
                omitted = len(proposed_names) - DeclarationPlan.MAX_NAMES
                proposed_names = set(sorted(
                    proposed_names, key=lambda name: (name not in selected_names, name),
                )[:DeclarationPlan.MAX_NAMES])
                routing_trace["truncated"] = True
                routing_trace["omitted_count"] = omitted
            if routing_trace.get("trace_version") == 3:
                routing_trace["final"]["tool_names"] = sorted(selected_names)
        # Preloading may select nothing, even when the host has tools. Both fresh
        # and restored declarations must stay within the current visibility boundary.
        if not selected_names <= candidate_names:
            raise AgentConflict("tool exposure contains tools that are no longer visible")
        exposed_context = replace(
            context,
            available_tool_names=frozenset(selected_names),
            context_snapshot={
                **dict(context.context_snapshot),
                "tool_routing_mode": routing_mode,
            },
        )
        selected_definitions = [
            definition
            for definition in candidate_definitions
            if definition.name in selected_names
        ]
        if previous is not None:
            declaration_fp, contract_fp, schema_bytes, schema_tokens = self._fingerprints(
                definitions=selected_definitions,
                tool_specs=None,
                selected_tool_names=sorted(selected_names),
                discovery_policy_version=previous.discovery_policy_version,
            )
            legacy_contract_unavailable = (
                previous.schema_version == 1 and not previous.execution_contract_fingerprint
            )
            if (
                declaration_fp != previous.declarations_fingerprint
                or (not legacy_contract_unavailable and contract_fp != previous.execution_contract_fingerprint)
                or schema_bytes != previous.schema_bytes
                or schema_tokens != previous.schema_estimated_tokens
            ):
                raise AgentConflict("persisted tool exposure declaration or execution contract changed")
            manifest = replace(previous, run_id=context.run_id)
        else:
            manifest = build_tool_exposure_manifest(
                decision=decision,
                definitions=selected_definitions,
                tool_specs=None,
                routing_mode=routing_mode,
                project_id=context.project_id,
                session_id=context.session_id,
                turn_id=context.turn_id,
                run_id=context.run_id,
                selected_tool_names=sorted(selected_names),
                proposed_tool_names=sorted(proposed_names),
                exposure_version=exposure_version,
                request_sequence=request_sequence,
                author_constraints=decision.author_constraints,
                routing_trace=routing_trace,
            )
            if routing_mode == "routed":
                manifest = replace(
                    manifest,
                    declaration_order=stable_tool_order(previous_order, [item.name for item in selected_definitions]),
                )
            if capacity_limited_groups:
                manifest = replace(
                    manifest,
                    unavailable_capability_ids=tuple(
                        sorted(set(manifest.unavailable_capability_ids) | capacity_limited_groups)
                    ),
                    capability_availability=tuple(
                        sorted(
                            set(manifest.capability_availability)
                            | {(item, False, "capacity_limit") for item in capacity_limited_groups}
                        )
                    ),
                )
            self.persist_exposure_manifest(context, manifest)
            if semantic_cancelled:
                raise asyncio.CancelledError
        runtime_state = ToolExposureRuntimeState(
            discovery_calls=manifest.discovery_calls,
            expansion_count=manifest.expansion_count,
            exposure_version=manifest.exposure_version,
        ).to_dict()
        exposed_context = self.attach_routing_metadata(
            exposed_context,
            manifest,
            candidate_names=candidate_names,
            registry_definitions=self.registry.definitions(),
            runtime_state=runtime_state,
            declaration_budget=declaration_budget_tokens(self._window()),
            capacity_limited_groups=capacity_limited_groups,
        )
        tools = self._core_tools(self.registry, exposed_context, definitions=sorted(selected_names))
        return exposed_context, tools, manifest

    @staticmethod
    def attach_routing_metadata(
        context: AgentToolContext,
        manifest: ToolExposureManifest,
        *,
        candidate_names: set[str],
        registry_definitions: Sequence[Any],
        runtime_state: dict[str, Any],
        declaration_budget: int,
        capacity_limited_groups: set[str],
    ) -> AgentToolContext:
        runtime_state["exposure_version"] = manifest.exposure_version
        definitions = {
            definition.name: definition
            for definition in registry_definitions
            if not definition.legacy
        }
        # The resume path starts with the deployment. Do not expose reads
        # outside a bound workflow, even when the saved batch is compact.
        version = context.context_snapshot.get("_workflow_context_version")
        if type(version) is int and version == 1:
            visible = [d for d in definitions.values() if d.name in candidate_names]
            candidate_names = {d.name for d in _phase_candidates(context.context_snapshot, visible)}
        registered_names = set(definitions)
        discovery = definitions.get("request_tool_capabilities")
        external = ()
        if discovery is not None and discovery.args_model is ExternalDiscoveryArgs and discovery.name in candidate_names:
            external = tuple(
                _external_group(item) for item in definitions.values()
                if item.name in candidate_names and item.bound_external
            )
        capabilities = (*ROUTING_CAPABILITIES, *external)
        projected = manifest.discovery_policy_version in PROJECTED_SCHEMA_POLICIES
        # The reader slot controls prefetch only. Explicit discovery can correct
        # a missed preview, while a resumed v1 turn keeps its original catalog.
        discovery_slot = "compare" if projected else manifest.context_reader_slot
        grants = discoverable_capability_members(
            registered_names=registered_names,
            candidate_names=candidate_names,
            context_reader_slot=discovery_slot,
            scoped_reads=manifest.discovery_policy_version == DISCOVERY_POLICY_VERSION,
        )
        # A completed consultation may authorize exactly one proposal. The
        # settlement and canon operations in that group remain unavailable.
        snapshot = dict(context.context_snapshot)
        from ..story_creation_guidance import guided_discussion
        if guided_discussion(snapshot) or snapshot.get("_book_settings"):
            for group, name in (("story.blueprint.propose", "stage_blueprint_proposal"),
                                ("materials.propose", "stage_story_changeset")):
                if name in candidate_names & registered_names:
                    grants[group] = (name,)
        if (snapshot.get("_intent_policy_version") == 1 and snapshot.get("_creative_team_proposal")
                and "stage_blueprint_proposal" in candidate_names & registered_names):
            grants["story.blueprint.propose"] = ("stage_blueprint_proposal",)
        # For denied groups retain the original names so the request handler
        # can distinguish a missing registration from a hidden deployment.
        capability_tools = {
            item.id: [
                name
                for name in grants.get(item.id, item.tool_names)
                if not (
                    (item.id == "story.context" and manifest.context_reader_slot == "preview"
                     and name == "get_current_context" and context.context_snapshot.get("_intent_policy_version") != 1)
                    or (item.id == "story.context.preview" and discovery_slot == "current")
                    or (name == "tool_search" and (not projected or name not in candidate_names))
                )
            ]
            for item in capabilities
        }
        capability_policy = {
            item.id: {
                "phases": list(item.phases),
                "effect_tags": list(item.effect_tags),
                "approval_modes": [
                    mode
                    for mode in ("ask", "auto", "full")
                    if any(
                        definition is not None
                        and decide_tool_authorization(definition, mode).requires_user_approval
                        for name in capability_tools[item.id]
                        if (definition := definitions.get(name)) is not None
                    )
                ],
            }
            for item in capabilities
        }
        eligible_groups = set(grants)
        if "request_tool_capabilities" in candidate_names:
            eligible_groups.add("routing.discovery")
        external_ids = {item.id for item in external}
        bound_ids = {
            group for group in (*manifest.capability_ids, *manifest.pending_capability_requests)
            if group.startswith("external.")
        }
        if not bound_ids <= external_ids:
            raise AgentConflict("persisted external tool binding or execution contract changed")
        eligible_groups.update(external_ids)
        plan = DeclarationPlan(
            (definitions[name] for name in candidate_names if name in definitions),
            members=capability_tools, eligible=eligible_groups, policy_version=manifest.discovery_policy_version,
        )
        instruction_names = context.context_snapshot.get("_tool_routing_instruction_names")
        if not isinstance(instruction_names, (list, tuple, set, frozenset)):
            instruction_names = manifest.initial_tool_names or context.available_tool_names
        if not isinstance(instruction_names, (list, tuple, set, frozenset)):
            instruction_names = manifest.selected_tool_names
        # Run and resume must use the same scoped preference block before
        # hashing instructions. Only legacy turns consult the preload profile.
        if manifest.routing_mode == "routed":
            snapshot["agent_memory_prompt"] = (
                str(snapshot.get("agent_preference_memory_prompt") or "").strip()
                if snapshot.get("_intent_policy_version") == 1 or "author_preference" in manifest.memory_subjects
                else ""
            )
        return replace(
            context,
            declaration_plan=plan,
            context_snapshot={
                **snapshot,
                "_tool_routing_instruction_names": sorted(
                    str(name) for name in instruction_names if isinstance(name, str)
                ),
                "tool_exposure_manifest": manifest.to_record(),
                "_tool_routing_capability_tools": capability_tools,
                "_tool_routing_capability_policy": capability_policy,
                "_tool_routing_capacity": {
                    "schema_estimated_tokens": manifest.schema_estimated_tokens,
                    "max_schema_estimated_tokens": declaration_budget,
                },
                "_tool_routing_capacity_limited_groups": sorted(capacity_limited_groups),
                "_tool_routing_compact_catalog": projected and (
                    declaration_budget <= _COMPACT_DECLARATION_BUDGET
                    or (manifest.routing_mode == "routed" and _compact_workflow(snapshot, instruction_names))
                ),
                "_tool_routing_candidate_names": sorted(candidate_names),
                "_tool_routing_registered_names": sorted(registered_names),
                "_tool_routing_selected_names": list(manifest.selected_tool_names),
                "_tool_routing_eligible_groups": sorted(eligible_groups),
                "_tool_routing_runtime_state": runtime_state,
            },
        )

    def prepare_next_routed_turn(
        self,
        completed: Any,
        exposure_state: ToolExposureState | dict[str, Any],
    ) -> Mapping[str, Any] | None:
        manifest = exposure_state.get("manifest")
        context = exposure_state.get("tool_context")
        if not isinstance(manifest, ToolExposureManifest) or not isinstance(context, AgentToolContext):
            return None
        runtime_state = context.context_snapshot.get("_tool_routing_runtime_state")
        if not isinstance(runtime_state, dict):
            return None
        pending = runtime_state.get("pending_capability_requests")
        pending = pending if isinstance(pending, dict) else {}
        # Expand once per group, but acknowledge every call that requested it.
        statuses = self.capability_status_rows(completed.tool_results, pending, context)
        failed = {
            result.tool_call_id for result in completed.tool_results
            if isinstance(result, ToolResultMessage) and result.is_error
            and result.tool_name == "request_tool_capabilities"
        }
        expected = {
            (call_id, group) for call_id, requested in pending.items() if call_id not in failed
            for group in requested
        }
        if expected != {(row["source_tool_call_id"], row["capability"]) for row in statuses}:
            raise AgentConflict("missing or mismatched tool discovery receipt")
        groups = {row["capability"] for row in statuses}
        runtime_state["pending_capability_requests"] = {}
        if not groups:
            exposure_state["tool_context"] = context
            exposure_state["manifest"] = manifest
            return None
        next_context, next_tools, next_manifest, added_names, outcomes = self.expand_exposure(
            context, manifest, groups
        )
        rows = self.settle_capability_rows(statuses, outcomes, next_manifest)
        exposure_state["tool_context"] = next_context
        exposure_state["manifest"] = next_manifest
        exposure_state["capability_status_rows"] = rows
        declaration = SystemMessage(
            content="能力声明结算：正在核对下一批次的实际工具声明。",
            tools_added=[to_tool_declaration(tool) for tool in next_tools if tool.name in added_names] or None,
        )
        exposure_state["capability_status_message"] = declaration
        return {
            "context": replace(completed.context, tools=next_tools),
            "messages": [declaration],
        }

    def expand_exposure(
        self,
        context: AgentToolContext,
        manifest: ToolExposureManifest,
        requested_groups: Sequence[str] | set[str],
    ) -> tuple[AgentToolContext, list[Any], ToolExposureManifest, set[str], dict[str, bool]]:
        snapshot = context.context_snapshot
        eligible = set(snapshot.get("_tool_routing_eligible_groups") or ())
        candidate_names = set(snapshot.get("_tool_routing_candidate_names") or ())
        capability_tools = snapshot.get("_tool_routing_capability_tools")
        capability_tools = capability_tools if isinstance(capability_tools, Mapping) else {}
        selected_names = set(manifest.selected_tool_names)
        # Rebuild against the current authorized registry. A pending external
        # binding must still have the exact server-issued identity on resume.
        visible = {
            d.name: d for d in self.registry.visible_definitions(context)
            if d.name in candidate_names and not d.legacy
        }
        external_bindings = {
            _external_group(d).id: d.name for d in visible.values() if d.bound_external
        }
        eligible.intersection_update(
            {item.id for item in ROUTING_CAPABILITIES}
            | {key for key, name in external_bindings.items() if list(capability_tools.get(key, ())) == [name]}
        )
        plan = DeclarationPlan(
            visible.values(), members=capability_tools, eligible=eligible,
            policy_version=manifest.discovery_policy_version,
        )
        budget = declaration_budget_tokens(self._window())
        capacity = snapshot.get("_tool_routing_capacity")
        if isinstance(capacity, Mapping) and isinstance(capacity.get("max_schema_estimated_tokens"), int):
            budget = min(budget, capacity["max_schema_estimated_tokens"])
        expanded_capabilities: set[str] = set()
        outcomes: dict[str, bool] = {}
        added_names: set[str] = set()
        for group in sorted(set(requested_groups)):
            expansion = plan.resolve(group, selected_names | added_names) if group in eligible else None
            if expansion is None or not plan.fits(selected_names | added_names | expansion.names, budget):
                outcomes[group] = False
                continue
            expanded_capabilities.update(expansion.groups)
            added_names.update(expansion.names - selected_names)
            outcomes[group] = True
        runtime_state = snapshot.get("_tool_routing_runtime_state")
        runtime_state = runtime_state if isinstance(runtime_state, dict) else {}
        pending_groups = sorted(
            {
                str(group)
                for groups in (runtime_state.get("pending_capability_requests") or {}).values()
                if isinstance(groups, (list, tuple))
                for group in groups
                if isinstance(group, str)
            }
        )
        next_selected = selected_names | added_names
        next_context = replace(
            context,
            available_tool_names=frozenset(next_selected),
            declaration_plan=plan,
            context_snapshot={
                **dict(snapshot),
                "_tool_routing_runtime_state": runtime_state,
            },
        )
        definitions = [
            definition
            for definition in self.registry.visible_definitions(next_context)
            if definition.name in next_selected
        ]
        declaration_fp, contract_fp, schema_bytes, schema_tokens = self._fingerprints(
            definitions=definitions,
            tool_specs=None,
            selected_tool_names=sorted(next_selected),
            discovery_policy_version=manifest.discovery_policy_version,
        )
        expansion_count = manifest.expansion_count + (1 if added_names else 0)
        next_manifest = replace(
            manifest,
            exposure_version=manifest.exposure_version + (1 if added_names else 0),
            selected_tool_names=tuple(sorted(next_selected)),
            declaration_order=stable_tool_order(
                manifest.declaration_order or tuple(d.name for d in definitions if d.name in selected_names),
                [d.name for d in definitions],
            ),
            capability_ids=tuple(sorted(set(manifest.capability_ids) | expanded_capabilities)),
            declarations_fingerprint=declaration_fp,
            execution_contract_fingerprint=contract_fp,
            schema_bytes=schema_bytes,
            schema_estimated_tokens=schema_tokens,
            pending_capability_requests=tuple(pending_groups),
            discovery_calls=max(manifest.discovery_calls, int(runtime_state.get("discovery_calls") or 0)),
            expansion_count=max(manifest.expansion_count, expansion_count),
        )
        runtime_state["expansion_count"] = next_manifest.expansion_count
        runtime_state["discovery_calls"] = next_manifest.discovery_calls
        runtime_state["exposure_version"] = next_manifest.exposure_version
        existing_capacity = next_context.context_snapshot.get("_tool_routing_capacity")
        updated_capacity = {
            **(dict(existing_capacity) if isinstance(existing_capacity, Mapping) else {}),
            "schema_estimated_tokens": next_manifest.schema_estimated_tokens,
        }
        next_context = replace(
            next_context,
            context_snapshot={
                **dict(next_context.context_snapshot),
                "tool_exposure_manifest": next_manifest.to_record(),
                "_tool_routing_selected_names": list(next_manifest.selected_tool_names),
                "_tool_routing_capacity": updated_capacity,
            },
        )
        next_tools = self._core_tools(self.registry, next_context, definitions=sorted(next_selected))
        return next_context, next_tools, next_manifest, added_names, outcomes

    def narrow_exposure(
        self,
        context: AgentToolContext,
        manifest: ToolExposureManifest,
        allowed_names: Sequence[str],
    ) -> tuple[AgentToolContext, list[Any], ToolExposureManifest]:
        selected = set(str(name) for name in allowed_names)
        if not selected <= set(manifest.selected_tool_names):
            raise RuntimeError("tool_policy may only narrow the declared tool set")
        picked = replace(context, available_tool_names=frozenset(selected))
        definitions = [
            definition
            for definition in self.registry.visible_definitions(picked)
            if definition.name in selected
        ]
        declaration_fp, contract_fp, schema_bytes, schema_tokens = self._fingerprints(
            definitions=definitions,
            tool_specs=None,
            selected_tool_names=sorted(selected),
            discovery_policy_version=manifest.discovery_policy_version,
        )
        narrowed = replace(
            manifest,
            selected_tool_names=tuple(sorted(selected)),
            declaration_order=tuple(name for name in manifest.declaration_order if name in selected),
            declarations_fingerprint=declaration_fp,
            execution_contract_fingerprint=contract_fp,
            schema_bytes=schema_bytes,
            schema_estimated_tokens=schema_tokens,
            exposure_version=manifest.exposure_version + 1,
            request_sequence=0,
        )
        runtime_state = picked.context_snapshot.get("_tool_routing_runtime_state")
        if isinstance(runtime_state, dict):
            runtime_state["exposure_version"] = narrowed.exposure_version
        existing_capacity = picked.context_snapshot.get("_tool_routing_capacity")
        updated_capacity = {
            **(dict(existing_capacity) if isinstance(existing_capacity, Mapping) else {}),
            "schema_estimated_tokens": narrowed.schema_estimated_tokens,
        }
        picked = replace(
            picked,
            context_snapshot={
                **dict(picked.context_snapshot),
                "tool_exposure_manifest": narrowed.to_record(),
                "_tool_routing_selected_names": list(narrowed.selected_tool_names),
                "_tool_routing_capacity": updated_capacity,
            },
        )
        tools = self._core_tools(self.registry, picked, definitions=sorted(selected))
        return picked, tools, narrowed

    def prepare_next_turn(
        self,
        completed: Any,
        exposure_state: ToolExposureState | dict[str, Any],
        *,
        tool_policy: Callable[[dict[str, Any]], Sequence[str] | None] | None,
        host_hook: Callable[[Any], Mapping[str, Any] | None] | None,
        max_turns: int | None,
    ) -> Mapping[str, Any] | None:
        routed = self.prepare_next_routed_turn(completed, exposure_state)
        snapshot: dict[str, Any] | None = dict(routed) if routed is not None else None
        if tool_policy is not None:
            manifest = exposure_state.get("manifest")
            context = exposure_state.get("tool_context")
            if isinstance(manifest, ToolExposureManifest) and isinstance(context, AgentToolContext):
                try:
                    allowed = tool_policy(
                        {
                            "declared_tool_names": tuple(manifest.selected_tool_names),
                            "tools": tuple(self._core_tools(
                                self.registry,
                                replace(context, available_tool_names=frozenset(manifest.selected_tool_names)),
                                definitions=sorted(manifest.selected_tool_names),
                            )),
                            "completed": completed,
                            "max_turns": max_turns,
                        }
                    )
                except Exception:  # noqa: BLE001
                    allowed = ()
                if allowed is not None and set(allowed) != set(manifest.selected_tool_names):
                    narrowed_context, narrowed_tools, narrowed_manifest = self.narrow_exposure(
                        context, manifest, allowed
                    )
                    exposure_state["tool_context"] = narrowed_context
                    exposure_state["manifest"] = narrowed_manifest
                    narrowed_names = set(narrowed_manifest.selected_tool_names)
                    pending_rows = exposure_state.get("capability_status_rows")
                    if isinstance(pending_rows, list) and pending_rows:
                        adjusted_rows: list[dict[str, Any]] = []
                        for row in pending_rows:
                            if not isinstance(row, Mapping):
                                continue
                            updated_row = dict(row)
                            capability = str(updated_row.get("capability") or "")
                            required_names = _required_declarations(narrowed_context, capability, narrowed_names)
                            if updated_row.get("declaration_state") == "active" and (
                                not required_names or not required_names <= narrowed_names
                            ):
                                updated_row.update(
                                    declaration_state="blocked",
                                    reason_code="policy_narrowed",
                                    next_action="stop",
                                    exposure_version=narrowed_manifest.exposure_version,
                                )
                            adjusted_rows.append(updated_row)
                        exposure_state["capability_status_rows"] = adjusted_rows
                    else:
                        exposure_state["capability_status_rows"] = []
                    settlement_msg = exposure_state.get("capability_status_message")
                    if isinstance(settlement_msg, SystemMessage) and settlement_msg.tools_added:
                        narrowed_msg = replace(
                            settlement_msg,
                            tools_added=[
                                decl
                                for decl in settlement_msg.tools_added
                                if getattr(decl, "name", None) in narrowed_names
                            ]
                            or None,
                        )
                        exposure_state["capability_status_message"] = narrowed_msg
                        if snapshot and snapshot.get("messages"):
                            snapshot["messages"] = [
                                narrowed_msg if msg is settlement_msg else msg
                                for msg in snapshot["messages"]
                            ]
                    base_context = (
                        snapshot["context"]
                        if snapshot is not None and "context" in snapshot
                        else completed.context
                    )
                    snapshot = {**(snapshot or {}), "context": replace(base_context, tools=narrowed_tools)}
        if host_hook is not None:
            host = host_hook(completed)
            if host:
                host_dict = dict(host)
                merged = {**(snapshot or {}), **host_dict}
                if snapshot and snapshot.get("messages") and host_dict.get("messages"):
                    merged["messages"] = [*snapshot["messages"], *host_dict["messages"]]
                snapshot = merged
        return snapshot

    async def verify_and_settle_stream_declarations(
        self,
        transcript: Any,
        *,
        exposure_context: AgentToolContext,
        exposure_state: ToolExposureState | dict[str, Any],
        on_event: Any,
    ) -> None:
        manifest = exposure_state.get("manifest")
        active_context = exposure_state.get("tool_context") or exposure_context
        if manifest is None:
            return
        declared = get_current_tools(getattr(transcript, "messages", ()))
        declared_names = {tool.name for tool in declared}
        if declared_names != set(manifest.selected_tool_names):
            raise RuntimeError("tool_exposure_conflict: transcript declarations do not match manifest")
        sorted_declared_names = tuple(sorted(declared_names))
        if isinstance(exposure_state, ToolExposureState):
            contract_fp_cache = exposure_state.contract_fp_cache
        else:
            contract_fp_cache = exposure_state.setdefault("contract_fp_cache", {})
        cache_key = (
            manifest.exposure_version,
            sorted_declared_names,
            getattr(active_context, "allowed_tool_names", None),
            live_authorization_mode(active_context),
        )
        cached_contract_fp = contract_fp_cache.get(cache_key)
        if cached_contract_fp is not None:
            definitions = [
                definition
                for name in sorted_declared_names
                if (definition := self.registry.get(name)) is not None
            ]
        else:
            definitions = [
                definition
                for definition in self.registry.visible_definitions(active_context)
                if definition.name in declared_names
            ]
        declaration_fp, contract_fp, schema_bytes, schema_tokens = self._fingerprints(
            definitions=definitions,
            tool_specs=declared,
            selected_tool_names=sorted_declared_names,
            cached_contract_fingerprint=cached_contract_fp,
            discovery_policy_version=manifest.discovery_policy_version,
        )
        if cached_contract_fp is None:
            contract_fp_cache[cache_key] = contract_fp
        legacy_contract_unavailable = (
            manifest.schema_version == 1 and not manifest.execution_contract_fingerprint
        )
        if (
            declaration_fp != manifest.declarations_fingerprint
            or (not legacy_contract_unavailable and contract_fp != manifest.execution_contract_fingerprint)
            or schema_bytes != manifest.schema_bytes
            or schema_tokens != manifest.schema_estimated_tokens
        ):
            raise RuntimeError("tool_exposure_conflict: declared tool schema or contract changed")
        # A restored SystemMessage can supply a different insertion order for
        # the same verified declarations. Continue from the actual transcript.
        verified_order = tuple(tool.name for tool in declared)
        next_manifest = replace(
            manifest, request_sequence=manifest.request_sequence + 1,
            declaration_order=verified_order if manifest.declaration_order else (),
        )
        pending_rows = exposure_state.get("capability_status_rows")
        pending_rows = pending_rows if isinstance(pending_rows, list) else []
        settlement_rows: list[dict[str, Any]] = []
        activated_tools: set[str] = set()
        for source in pending_rows:
            if not isinstance(source, Mapping):
                continue
            row = dict(source)
            capability = str(row.get("capability") or "")
            required_names = _required_declarations(active_context, capability, declared_names)
            if row.get("declaration_state") == "active" and required_names and required_names <= declared_names:
                activated_tools.update(required_names)
                row.update(
                    declaration_state="active",
                    reason_code="declarations_activated",
                    next_action="continue",
                    exposure_version=next_manifest.exposure_version,
                )
            elif row.get("declaration_state") == "active":
                row.update(
                    declaration_state="unknown",
                    reason_code="activation_unconfirmed",
                    next_action="inspect_status",
                    exposure_version=next_manifest.exposure_version,
                )
            settlement_rows.append(row)
        settlement_message = exposure_state.get("capability_status_message")
        if isinstance(settlement_message, SystemMessage):
            workflow = str(active_context.context_snapshot.get("workflow") or "").strip()
            protocol_notes = tool_protocol_notes_for(
                activated_tools,
                exclude_tool_names=manifest.initial_tool_names or (),
                artifact_workflow=workflow in {
                    "continue_chapter", "rewrite_selection", "continuity_check"
                },
            )
            summary = self.capability_settlement_summary(
                settlement_rows,
                protocol_notes=protocol_notes,
            )
            # The harness may copy the declaration. Only replace this batch's
            # pending message, never a protocol note from a previous batch.
            for message in reversed(getattr(transcript, "messages", ())):
                if isinstance(message, SystemMessage) and message.content == settlement_message.content:
                    message.content = summary
                    break
            settlement_message.content = summary
        if settlement_rows:
            await on_event(
                HarnessEvent(
                    "capability_status_settlement",
                    "settled",
                    {
                        "statuses": settlement_rows,
                        "manifest": next_manifest.to_record(),
                    },
                )
            )
        else:
            self.persist_exposure_manifest(active_context, next_manifest)
        if manifest.routing_mode == "routed":
            self._session_tool_cache.remember(active_context, verified_order)
        exposure_state["manifest"] = next_manifest
        exposure_state["capability_status_rows"] = []
        exposure_state["capability_status_message"] = None

    @staticmethod
    def required_read_capability_order(profile_ids: Sequence[str]) -> tuple[str, ...]:
        profiles = {item.id: item for item in ROUTING_PROFILES}
        capabilities = {item.id: item for item in ROUTING_CAPABILITIES}
        ordered: list[str] = []
        seen: set[str] = set()

        def include(capability_id: str) -> None:
            if capability_id in seen:
                return
            capability = capabilities.get(capability_id)
            if capability is None:
                return
            for dependency in capability.requires:
                include(dependency)
            seen.add(capability_id)
            ordered.append(capability_id)

        for profile in sorted(
            (profiles[item] for item in profile_ids if item in profiles and profiles[item].phase == "read"),
            key=lambda item: (item.context_priority, item.id),
        ):
            for capability_id in profile.required_capabilities:
                include(capability_id)
        return tuple(ordered)

    def _retained_reads(
        self,
        previous_order: tuple[str, ...],
        inherited_groups: tuple[str, ...],
        selected_names: set[str],
        candidate_definitions: Sequence[Any],
        reader_slot: str,
    ) -> tuple[set[str], set[str]]:
        """Spend only spare capacity on complete, still-visible built-in read groups."""
        definitions = {item.name: item for item in candidate_definitions}
        previous = set(previous_order)
        if previous <= selected_names and not inherited_groups:
            return set(), set()
        budget = declaration_budget_tokens(self._window())
        plan = DeclarationPlan(candidate_definitions)
        retained: set[str] = set()
        accepted: set[str] = set()
        retained_ids: set[str] = set()
        # Dependencies precede dependents in the built-in catalog. Missing or
        # hidden dependencies simply skip the warm group, never fail this turn.
        for capability in ROUTING_CAPABILITIES:
            if set(capability.effect_tags) - {"read_only"} or not set(capability.requires) <= accepted:
                continue
            if capability.id == "story.context.preview" and reader_slot == "current":
                continue
            names = set(capability.required_members)
            names.update(previous.intersection(capability.tool_names, definitions))
            if reader_slot == "preview":
                names.discard("get_current_context")
            if capability.id not in inherited_groups and not names <= (previous | selected_names):
                continue
            if any(
                (definition := definitions.get(name)) is None
                or definition.legacy or definition.access != "read" or definition.requires_approval
                or effective_tool_effects(definition) or definition.category in {"mcp.external", "plugin"}
                for name in names
            ):
                continue
            additions = names - selected_names - retained
            if not additions or plan.fits(selected_names | retained | additions, budget):
                retained.update(additions)
                accepted.add(capability.id)
                if additions:
                    retained_ids.add(capability.id)
        return retained, retained_ids

    def fit_declarations_to_window(
        self,
        selected_names: set[str],
        candidate_definitions: Sequence[Any],
        *,
        preferred_capability_ids: Sequence[str] = (),
    ) -> tuple[set[str], set[str]]:
        plan = DeclarationPlan(candidate_definitions)
        budget = declaration_budget_tokens(self._window())
        dropped: set[str] = set()
        # Combined chapter and structured reads also need room for instructions
        # and evidence. Even compact schemas alone can fit while the request
        # cannot. Defer optional delegation as one discoverable group.
        if (
            budget <= _COMPACT_DECLARATION_BUDGET
            and "chapter.read" in preferred_capability_ids
            and any(key.startswith("materials.read") for key in preferred_capability_ids)
            and "agent.delegation" not in preferred_capability_ids
        ):
            delegation = next(group for group in ROUTING_CAPABILITIES if group.id == "agent.delegation")
            if not selected_names.isdisjoint(delegation.tool_names):
                selected_names = selected_names.difference(delegation.tool_names)
                dropped.add(delegation.id)
        if plan.fits(selected_names, budget):
            return selected_names, dropped

        capability_by_id = {item.id: item for item in ROUTING_CAPABILITIES}
        preferred = [
            capability_by_id[item]
            for item in dict.fromkeys(preferred_capability_ids)
            if item in capability_by_id
        ]
        preferred_ids = {item.id for item in preferred}
        capability_order = [
            *preferred,
            *sorted(
                (item for item in ROUTING_CAPABILITIES if item.id not in preferred_ids),
                key=lambda item: (item.context_priority, item.id),
            ),
        ]
        deferred_always_on = {"artifact.read"} if preferred else set()
        keep: set[str] = {
            name
            for name in ALWAYS_ON_TOOL_NAMES
            if name in selected_names and name not in deferred_always_on
        }
        # Full catalogs have no separate discovery step. Reserve room for
        # this project's already-selected bindings before optional groups
        # fill the manifest. Routed batches keep their explicit selection.
        if self.routing_mode != "routed" and len(selected_names) > plan.MAX_NAMES:
            bindings = {
                item.name for item in candidate_definitions
                if item.name in selected_names and item.bound_external
            }
            if bindings and plan.fits(keep | bindings, budget):
                keep.update(bindings)
        grouped: set[str] = set()
        partial: set[str] = set()
        for capability in capability_order:
            names = set(capability.tool_names) & selected_names
            grouped.update(names)
            if names <= keep:
                continue
            if dropped.intersection(capability.requires):
                dropped.add(capability.id)
                continue
            if not plan.fits(keep | names, budget):
                required = names.intersection(capability.required_members)
                if not required or required == names or not plan.fits(keep | required, budget):
                    dropped.add(capability.id)
                    continue
                # A suggestion is optional. It must not evict a complete set
                # of readers, or any group which only needs those readers.
                partial.add(capability.id)
                names = required
            keep.update(names)
        # Only singletons outside the catalog may fill gaps. A rejected group
        # must never leak some of its operations via a second, per-name pass.
        for name in sorted(selected_names - grouped - keep):
            if plan.fits(keep | {name}, budget):
                keep.add(name)
        return keep, dropped | partial

    @staticmethod
    def capability_status_rows(
        results: Sequence[Any], requested_by_call: Mapping[str, Any], context: AgentToolContext,
    ) -> list[dict[str, Any]]:
        """Bind each live or replayed receipt to its own call in this turn."""
        rows: dict[str, dict[str, Any]] = {}
        for result in results:
            if (
                not isinstance(result, ToolResultMessage) or result.is_error
                or result.tool_name != "request_tool_capabilities"
            ):
                continue
            requested = requested_by_call.get(result.tool_call_id)
            if not isinstance(requested, (list, tuple)):
                continue
            details = result.details if isinstance(result.details, Mapping) else {}
            groups = details.get("capability_statuses", details.get("groups"))
            if not isinstance(groups, (list, tuple)):
                continue
            for value in groups[:3]:
                row = normalize_status_record(
                    value, project_id=context.project_id, session_id=context.session_id,
                    turn_id=context.turn_id,
                )
                if (
                    row is not None and row["source_tool_call_id"] == result.tool_call_id
                    and row["capability"] in requested
                    and row["declaration_state"] == "queued"
                    and row["reason_code"] == "awaiting_batch_boundary"
                ):
                    rows[row["request_id"]] = row
        return list(rows.values())

    @staticmethod
    def settle_capability_rows(
        rows: Sequence[Mapping[str, Any]], outcomes: Mapping[str, bool], manifest: ToolExposureManifest,
    ) -> list[dict[str, Any]]:
        settled: list[dict[str, Any]] = []
        for source in rows:
            row = dict(source)
            capability = str(row.get("capability") or "")
            activated = outcomes.get(capability, False)
            row.update(
                declaration_state="active" if activated else "blocked",
                reason_code="declarations_activated" if activated else "dependency_unavailable",
                next_action="continue" if activated else "stop",
                exposure_version=manifest.exposure_version,
            )
            settled.append(row)
        return settled

    @staticmethod
    def capability_settlement_summary(
        rows: Sequence[Mapping[str, Any]],
        *,
        protocol_notes: Sequence[str] = (),
    ) -> str:
        if not rows:
            return ""
        lines = ["能力声明结算："]
        summarized: set[str] = set()
        for row in rows:
            capability = str(row.get("capability") or "能力")
            if capability in summarized:
                continue
            summarized.add(capability)
            if row.get("declaration_state") == "active":
                lines.append(f"- {capability}：已开放；实际工具仍受当前授权网关约束。")
            elif row.get("reason_code") == "policy_narrowed":
                lines.append(f"- {capability}：未开放（当前策略已收紧）；请停止重试并按现有能力继续。")
            else:
                lines.append(f"- {capability}：未开放（依赖工具不可用）；请停止重试并按现有能力继续。")
        if protocol_notes:
            lines.append("新增工具操作协议：")
            for note in protocol_notes:
                lines.append(f"- {note}")
        return "\n".join(lines)

    def sync_exposure_runtime_state(self, exposure_state: ToolExposureState | dict[str, Any]) -> None:
        manifest = exposure_state.get("manifest")
        context = exposure_state.get("tool_context")
        if not isinstance(manifest, ToolExposureManifest) or not isinstance(context, AgentToolContext):
            return
        runtime_state = context.context_snapshot.get("_tool_routing_runtime_state")
        if not isinstance(runtime_state, dict):
            return
        pending = runtime_state.get("pending_capability_requests")
        groups = sorted(
            {
                str(group)
                for values in (pending or {}).values()
                if isinstance(values, (list, tuple))
                for group in values
                if isinstance(group, str)
            }
        ) if isinstance(pending, dict) else []
        routing_trace = manifest.routing_trace
        if isinstance(routing_trace, Mapping) and routing_trace.get("trace_version") in {2, 3}:
            routing_trace = {
                **dict(routing_trace),
                "discovery": {
                    "calls": max(manifest.discovery_calls, int(runtime_state.get("discovery_calls") or 0)),
                    "expansions": max(manifest.expansion_count, int(runtime_state.get("expansion_count") or 0)),
                    "pending_capability_requests": groups[:128],
                },
            }
        updated = replace(
            manifest,
            discovery_calls=max(manifest.discovery_calls, int(runtime_state.get("discovery_calls") or 0)),
            expansion_count=max(manifest.expansion_count, int(runtime_state.get("expansion_count") or 0)),
            pending_capability_requests=tuple(groups),
            routing_trace=routing_trace,
        )
        if updated != manifest:
            exposure_state["manifest"] = updated
            self.persist_exposure_manifest(context, updated)

    @staticmethod
    def persist_exposure_manifest(context: AgentToolContext, manifest: ToolExposureManifest) -> None:
        journal = context.operation_journal
        if journal is None:
            return
        if not context.worker_id and not context.lease_token:
            return
        if not context.worker_id or not context.lease_token:
            raise RuntimeError("tool_exposure_persist_failed: incomplete attempt lease")
        turn = journal.get_turn(context.turn_id)
        if turn is None:
            raise RuntimeError("tool_exposure_persist_failed: turn disappeared before dispatch")
        durable_context = dict(turn.get("context") or {})
        durable_context["_agent_tool_exposure_manifest"] = manifest.to_record()
        try:
            journal.update_turn(
                context.turn_id,
                attempt_id=context.attempt_id,
                worker_id=context.worker_id,
                lease_token=context.lease_token,
                context=durable_context,
            )
        except Exception as exc:
            raise RuntimeError("tool_exposure_persist_failed: manifest could not be saved") from exc

    @staticmethod
    def tool_not_found_guidance(
        tool_name: str,
        exposure_state: ToolExposureState | Mapping[str, Any] | None,
        *,
        operation: str | None = None,
    ) -> str | None:
        if not isinstance(exposure_state, (ToolExposureState, Mapping)):
            return None
        manifest = exposure_state.get("manifest")
        tool_context = exposure_state.get("tool_context")
        if not isinstance(manifest, ToolExposureManifest) or not isinstance(tool_context, AgentToolContext):
            return None
        active_names = sorted(manifest.selected_tool_names)
        active_set = set(active_names)
        if tool_name in active_set:
            return None
        snapshot = tool_context.context_snapshot
        eligible_groups = {
            str(group) for group in (snapshot.get("_tool_routing_eligible_groups") or ()) if isinstance(group, str)
        }
        candidate_names = {
            str(name) for name in (snapshot.get("_tool_routing_candidate_names") or ()) if isinstance(name, str)
        }
        capability_tools = snapshot.get("_tool_routing_capability_tools")
        capability_tools = capability_tools if isinstance(capability_tools, Mapping) else {}
        target = operation if operation and tool_name not in candidate_names else tool_name
        if target in candidate_names and target not in active_set and "request_tool_capabilities" in active_set:
            for group_id in sorted(eligible_groups):
                group_tools = capability_tools.get(group_id)
                if isinstance(group_tools, (list, tuple)) and target in group_tools:
                    if tool_context.declaration_plan and tool_context.declaration_plan.resolve(group_id, active_set) is None:
                        continue
                    subject = f"op '{target}'" if target != tool_name else "it"
                    return (
                        f"Tool '{tool_name}' not found in active tools for this turn; "
                        f"{subject} belongs to capability group '{group_id}' — "
                        f"call request_tool_capabilities(groups=['{group_id}']) first."
                    )
        listed = active_names[:20]
        suffix = f" (+{len(active_names) - 20} more)" if len(active_names) > 20 else ""
        active_summary = ", ".join(listed) + suffix if listed else "(none)"
        hint = (
            " To enable another capability group, call request_tool_capabilities first."
            if "request_tool_capabilities" in active_set
            else ""
        )
        return (
            f"Tool '{tool_name}' not found. "
            f"Active tools for this turn: {active_summary}.{hint}"
        )

    @classmethod
    def rewrite_tool_not_found(
        cls,
        event: Any,
        exposure_state: ToolExposureState | Mapping[str, Any] | None,
    ) -> None:
        if exposure_state is None:
            return
        event_type = getattr(event, "type", "")
        operation = None
        if isinstance(exposure_state, ToolExposureState) and event_type in {
            "tool_execution_start", "tool_execution_end",
        }:
            key = (event.tool_call_id, event.tool_name)
            operation = exposure_state._pending_ops.pop(key, None)
            if event_type == "tool_execution_start":
                op = event.args.get("op") if isinstance(event.args, Mapping) else None
                manifest = exposure_state.manifest
                if isinstance(op, str) and manifest and matches_compact_operation(
                    event.tool_name, op, workflow="creative_workflow" in manifest.selected_tool_names,
                ):
                    exposure_state._pending_ops[key] = op
                return
        if event_type == "tool_execution_end" and getattr(event, "is_error", False):
            tool_name = str(getattr(event, "tool_name", "") or "")
            result = getattr(event, "result", None)
            content = result.get("content") if isinstance(result, Mapping) else None
        elif event_type in {"message_start", "message_end"}:
            message = getattr(event, "message", None)
            if not isinstance(message, ToolResultMessage) or not message.is_error:
                return
            tool_name = str(message.tool_name or "")
            content = message.content
        else:
            return
        if not tool_name or not isinstance(content, list) or len(content) != 1:
            return
        if getattr(content[0], "text", None) != f"Tool {tool_name} not found":
            return
        guidance = cls.tool_not_found_guidance(tool_name, exposure_state, operation=operation)
        if guidance:
            content[0] = TextContent(text=guidance)
