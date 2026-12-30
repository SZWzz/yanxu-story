"""Strongly-typed controller and state machine for agent tool exposure & routing.

Extracted from `backend/agent_runtime/runner.py` (Stage 3 #6/#11) to separate
declaration routing, exposure fingerprinting, capability discovery expansion,
policy narrowing, settlement, and missing-tool guidance from the core agent
loop driver.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Callable

from ..agent_authorization import authorization_mode_guidance, decide_tool_authorization, live_authorization_mode
from ..agent_core.messages import get_current_tools, to_tool_declaration
from ..agent_core.types import AssistantMessage, StopReason, SystemMessage, TextContent, ToolCall, ToolResultMessage
from ..agent_harness import HarnessEvent, tool_protocol_notes_for
from ..agent_store import AgentConflict
from ..agent_tool_contracts import AgentToolContext
from ..agent_tool_routing import (
    ALWAYS_ON_TOOL_NAMES,
    ROUTING_CAPABILITIES,
    ROUTING_PROFILES,
    analyze_agent_tool_routing,
    bound_author_intent_text,
    discoverable_capability_ids,
    route_agent_tools,
)
from ..agent_tools import AgentToolRegistry
from .extensions import tool_names_for
from .tool_exposure import (
    ToolExposureManifest,
    build_tool_exposure_manifest,
    declaration_budget_tokens,
    declaration_token_cost,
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
        _has_prior_material_write_approval(history, is_explicit_retry_fn=is_explicit_retry_fn)
        and (
            is_explicit_retry_fn(clean_prompt)
            or _MATERIALS_APPROVAL_ASSERTION.search(clean_prompt) is not None
        )
        and _MATERIALS_CHANGE_REQUEST.search(clean_prompt) is None
        and not any(cue in clean_prompt for cue in _MATERIALS_NO_WRITE_CUES)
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
        record_author_confirmation_fn: Callable[[Any, Any], None] | None = None,
        inherited_readonly_fn: Callable[..., tuple[str, ...]] | None = None,
        should_retain_readonly_fn: Callable[..., bool] | None = None,
        is_continuation_fn: Callable[[str], bool] | None = None,
    ) -> None:
        self.registry = registry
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
        self._record_author_confirmation_fn = record_author_confirmation_fn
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
        record_confirm_fn = self._record_author_confirmation_fn or runner_mod._record_author_adoption_confirmation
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
        candidate_names = {definition.name for definition in candidate_definitions}
        context = replace(context, deployable_tool_names=frozenset(candidate_names))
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
            rule_analysis = analyze_agent_tool_routing(
                effective_prompt,
                skill_archive_attached=isinstance(skill_archive_attachments, (list, tuple))
                and bool(skill_archive_attachments),
                confirmed_profile_ids=confirmed_profile_ids,
            )
            if self.routing_mode != "off":
                semantic_dispatch_reason = "rules_strategy"
                if self.routing_strategy == "hybrid":
                    semantic_dispatch_reason = "router_unavailable"
            decision = route_agent_tools(
                effective_prompt,
                candidate_definitions,
                authorization_mode=context.authorization_mode,
                mode="off" if self.routing_mode == "off" else "routed",
                rule_analysis=rule_analysis,
                registered_definitions=self.registry.definitions(),
                visible_tool_names=candidate_names,
                confirmed_profile_ids=confirmed_profile_ids,
            )
            if self.routing_mode != "off" and self.routing_strategy == "hybrid":
                semantic_status = "not_configured"
                semantic_profile_ids: Sequence[str] = ()
                semantic_revision = ""
                semantic_fallback = "semantic_backend_not_configured"
                if self.semantic_router is not None:
                    priority_aware = bool(getattr(self.semantic_router, "respects_semantic_priority", False))
                    explicit_rule_profiles = {
                        item.profile_id for item in decision.rule_match_evidence
                        if item.evidence_level == "explicit" and not item.rejected_reason
                    }
                    unresolved_rule_evidence = any(
                        item.evidence_level == "weak"
                        and not item.rejected_reason
                        and item.profile_id not in explicit_rule_profiles
                        for item in decision.rule_match_evidence
                    )
                    should_route = self.semantic_priority not in {"off", "rules_only"} and (
                        (priority_aware and self.semantic_priority == "decision_first")
                        or (
                            priority_aware
                            and self.semantic_priority == "rules_first"
                            and (
                                not decision.profile_ids
                                or unresolved_rule_evidence
                                or rule_analysis.has_uncovered_action
                            )
                        )
                        or (
                            not priority_aware
                            and (
                                self.semantic_priority == "decision_first"
                                or unresolved_rule_evidence
                                or not decision.profile_ids
                                or rule_analysis.has_uncovered_action
                            )
                        )
                    )
                    if should_route:
                        if self.semantic_priority == "decision_first":
                            semantic_dispatch_reason = "decision_first"
                        elif not decision.profile_ids:
                            semantic_dispatch_reason = "no_rule_match"
                        elif unresolved_rule_evidence:
                            semantic_dispatch_reason = "weak_rule_match"
                        elif rule_analysis.has_uncovered_action:
                            semantic_dispatch_reason = "uncovered_action"
                        else:
                            semantic_dispatch_reason = "semantic_requested"
                        semantic_called = True
                        semantic_fallback = ""
                        try:
                            outcome = await self.semantic_router.route(
                                bound_author_intent_text(effective_prompt),
                                author_phase=decision.phase,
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
                    else:
                        semantic_status = "skipped"
                        if self.semantic_priority in {"off", "rules_only"}:
                            semantic_fallback = "semantic_rules_only"
                            semantic_dispatch_reason = "strategy_disabled"
                        else:
                            semantic_fallback = (
                                "semantic_rules_matched"
                                if self.semantic_priority == "rules_first" and decision.profile_ids
                                else "semantic_rules_first_covered"
                            )
                            semantic_dispatch_reason = "rules_covered"
                decision = route_agent_tools(
                    effective_prompt,
                    candidate_definitions,
                    authorization_mode=context.authorization_mode,
                    mode="off" if self.routing_mode == "off" else "routed",
                    semantic_profile_ids=semantic_profile_ids,
                    semantic_priority=(
                        self.semantic_priority
                        if (
                            bool(getattr(self.semantic_router, "respects_semantic_priority", False))
                            and self.semantic_priority in {"rules_first", "decision_first"}
                        )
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
            if self.routing_mode == "off" or self.semantic_priority == "off":
                semantic_dispatch_reason = "routing_off" if self.routing_mode == "off" else "strategy_disabled"
                decision = replace(
                    decision,
                    semantic_status="routing_off",
                    semantic_fallback_reason="routing_off",
                )
            elif self.semantic_priority == "rules_only":
                semantic_dispatch_reason = "strategy_disabled"
                decision = replace(
                    decision,
                    semantic_status="rules_only",
                    semantic_fallback_reason="semantic_rules_only",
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
                if inherited_readonly_groups:
                    capability_by_id = {item.id: item for item in ROUTING_CAPABILITIES}
                    inherited_tools = {
                        name
                        for cap_id in inherited_readonly_groups
                        for name in capability_by_id[cap_id].tool_names
                        if not (
                            cap_id == "story.context"
                            and decision.context_reader_slot == "preview"
                            and name == "get_current_context"
                        )
                    } & candidate_names
                    proposed_names |= inherited_tools
                    decision = replace(
                        decision,
                        capability_ids=tuple(sorted(set(decision.capability_ids) | set(inherited_readonly_groups))),
                        tool_names=tuple(sorted(set(decision.tool_names) | inherited_tools)),
                    )
            selected_names = proposed_names if self.routing_mode == "routed" else candidate_names
            preferred_read_capabilities = tuple(dict.fromkeys((
                *(
                    self.required_read_capability_order(decision.profile_ids)
                    if self.routing_mode == "routed" and decision.phase == "read"
                    else ()
                ),
                *inherited_readonly_groups,
            )))
            selected_names, capacity_limited_groups = self.fit_declarations_to_window(
                selected_names,
                candidate_definitions,
                preferred_capability_ids=preferred_read_capabilities,
            )
            if not selected_names <= candidate_names or (candidate_names and not selected_names):
                raise AgentConflict("tool exposure contains tools that are no longer visible")
            if not semantic_cancelled:
                record_confirm_fn(context, decision)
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
        if not selected_names <= candidate_names or (candidate_names and not selected_names):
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
        if self.routing_mode == "routed":
            preference_prompt = (
                str(exposed_context.context_snapshot.get("agent_preference_memory_prompt") or "").strip()
                if "author_preference" in manifest.memory_subjects
                else ""
            )
            exposed_context = replace(
                exposed_context,
                context_snapshot={
                    **dict(exposed_context.context_snapshot),
                    "agent_memory_prompt": preference_prompt,
                },
            )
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
        registered_names = set(definitions)
        capability_tools = {
            item.id: [
                name
                for name in item.tool_names
                if not (
                    (item.id == "story.context" and manifest.context_reader_slot == "preview" and name == "get_current_context")
                    or (item.id == "story.context.preview" and manifest.context_reader_slot == "current")
                )
            ]
            for item in ROUTING_CAPABILITIES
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
                        for name in item.tool_names
                        if (definition := definitions.get(name)) is not None
                    )
                ],
            }
            for item in ROUTING_CAPABILITIES
        }
        available_groups = {
            item.id
            for item in ROUTING_CAPABILITIES
            if item.tool_names and set(item.tool_names) <= candidate_names
        }
        eligible_groups = set(
            discoverable_capability_ids(
                registered_names=registered_names,
                candidate_names=candidate_names,
                context_reader_slot=manifest.context_reader_slot,
            )
        ) & available_groups
        declaration_tokens = {
            item.id: sum(
                declaration_token_cost(definitions[name]) for name in item.tool_names if name in definitions
            )
            for item in ROUTING_CAPABILITIES
        }
        instruction_names = context.context_snapshot.get("_tool_routing_instruction_names")
        if not isinstance(instruction_names, (list, tuple, set, frozenset)):
            instruction_names = manifest.initial_tool_names or context.available_tool_names
        if not isinstance(instruction_names, (list, tuple, set, frozenset)):
            instruction_names = manifest.selected_tool_names
        return replace(
            context,
            context_snapshot={
                **dict(context.context_snapshot),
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
                "_tool_routing_declaration_tokens": declaration_tokens,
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
        results = {
            result.tool_call_id: result
            for result in completed.tool_results
            if isinstance(result, ToolResultMessage)
        }
        groups: set[str] = set()
        statuses: dict[str, dict[str, Any]] = {}
        for call_id, requested in pending.items():
            result = results.get(str(call_id))
            if result is None or result.is_error or result.tool_name != "request_tool_capabilities":
                continue
            if isinstance(requested, (list, tuple)):
                returned = self.capability_status_rows((result,), set(str(group) for group in requested))
                for row in returned:
                    if row.get("declaration_state") == "queued":
                        group = str(row.get("capability") or "")
                        if group:
                            groups.add(group)
                            statuses[group] = row
        runtime_state["pending_capability_requests"] = {}
        if not groups:
            exposure_state["tool_context"] = context
            exposure_state["manifest"] = manifest
            return None
        next_context, next_tools, next_manifest, added_names, outcomes = self.expand_exposure(
            context, manifest, groups
        )
        rows = self.settle_capability_rows(list(statuses.values()), outcomes, next_manifest)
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
        capabilities = {item.id: item for item in ROUTING_CAPABILITIES}
        expanded_capabilities: set[str] = set()
        outcomes: dict[str, bool] = {}

        def group_names_for(capability_id: str) -> set[str]:
            return {
                str(name) for name in capability_tools.get(capability_id, ())
                if isinstance(name, str) and name
            }

        def closure(capability_id: str, visiting: set[str] | None = None) -> set[str] | None:
            if capability_id in expanded_capabilities:
                return set()
            visiting = set() if visiting is None else visiting
            if capability_id in visiting:
                return None
            capability = capabilities.get(capability_id)
            if capability is None:
                return None
            names = group_names_for(capability_id)
            if not names or not names <= candidate_names:
                return None
            if not names <= selected_names and capability_id not in eligible:
                return None
            nested = set(visiting)
            nested.add(capability_id)
            closure_names: set[str] = set(names)
            closure_capabilities: set[str] = {capability_id}
            for dependency in capability.requires:
                dependency_names = group_names_for(dependency)
                if dependency_names and dependency_names <= selected_names:
                    continue
                dependency_closure = closure(dependency, nested)
                if dependency_closure is None:
                    return None
                closure_names.update(dependency_closure)
                closure_capabilities.add(dependency)
            expanded_capabilities.update(closure_capabilities)
            return closure_names

        requested = sorted(set(str(item) for item in requested_groups))
        compatibility_expansions = {
            "materials.read": (
                "materials.read.entities",
                "materials.read.relationships",
                "materials.read.timeline",
                "materials.read.plot",
            ),
        }
        optional_compatibility_expansions = {
            "materials.read": ("materials.read.resources",),
        }
        accepted_names: set[str] = set()
        for group in requested:
            previous_expansions = set(expanded_capabilities)
            targets = (group, *compatibility_expansions.get(group, ()))
            candidate_closure: set[str] = set()
            for target in targets:
                target_closure = closure(target)
                if target_closure is None:
                    candidate_closure = set()
                    expanded_capabilities.difference_update(
                        expanded_capabilities - previous_expansions
                    )
                    break
                candidate_closure.update(target_closure)
            if not candidate_closure:
                outcomes[group] = False
                continue
            for optional_target in optional_compatibility_expansions.get(group, ()):
                before_optional = set(expanded_capabilities)
                optional_closure = closure(optional_target)
                if optional_closure is None:
                    expanded_capabilities.difference_update(
                        expanded_capabilities - before_optional
                    )
                    continue
                candidate_closure.update(optional_closure)
            outcomes[group] = True
            accepted_names.update(candidate_closure)
        new_names = {
            name
            for capability_id in expanded_capabilities
            for name in capability_tools.get(capability_id, ())
            if isinstance(name, str)
        }
        added_names = (new_names | accepted_names) - selected_names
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
        )
        expansion_count = manifest.expansion_count + (1 if added_names else 0)
        next_manifest = replace(
            manifest,
            exposure_version=manifest.exposure_version + (1 if added_names else 0),
            selected_tool_names=tuple(sorted(next_selected)),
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
        )
        narrowed = replace(
            manifest,
            selected_tool_names=tuple(sorted(selected)),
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
                        capability_tools = narrowed_context.context_snapshot.get(
                            "_tool_routing_capability_tools"
                        )
                        capability_tools = capability_tools if isinstance(capability_tools, Mapping) else {}
                        adjusted_rows: list[dict[str, Any]] = []
                        for row in pending_rows:
                            if not isinstance(row, Mapping):
                                continue
                            updated_row = dict(row)
                            capability = str(updated_row.get("capability") or "")
                            required_names = {
                                str(name)
                                for name in capability_tools.get(capability, ())
                                if isinstance(name, str) and name
                            }
                            if (
                                updated_row.get("declaration_state") == "active"
                                and required_names
                                and not (required_names <= narrowed_names)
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
        next_manifest = replace(manifest, request_sequence=manifest.request_sequence + 1)
        pending_rows = exposure_state.get("capability_status_rows")
        pending_rows = pending_rows if isinstance(pending_rows, list) else []
        settlement_rows: list[dict[str, Any]] = []
        capability_tools = active_context.context_snapshot.get("_tool_routing_capability_tools")
        capability_tools = capability_tools if isinstance(capability_tools, Mapping) else {}
        for source in pending_rows:
            if not isinstance(source, Mapping):
                continue
            row = dict(source)
            capability = str(row.get("capability") or "")
            required_names = {
                str(name) for name in capability_tools.get(capability, ())
                if isinstance(name, str) and name
            }
            if row.get("declaration_state") == "active" and required_names and required_names <= declared_names:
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
            activated_tools: set[str] = set()
            for row in settlement_rows:
                if row.get("declaration_state") != "active":
                    continue
                capability = str(row.get("capability") or "")
                for name in capability_tools.get(capability, ()):
                    if isinstance(name, str) and name in declared_names:
                        activated_tools.add(name)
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
            for message in getattr(transcript, "messages", ()):
                if isinstance(message, SystemMessage) and str(message.content).startswith("能力声明结算："):
                    message.content = summary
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
        exposure_state["manifest"] = next_manifest
        exposure_state["capability_status_rows"] = []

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

    def fit_declarations_to_window(
        self,
        selected_names: set[str],
        candidate_definitions: Sequence[Any],
        *,
        preferred_capability_ids: Sequence[str] = (),
    ) -> tuple[set[str], set[str]]:
        definition_by_name = {item.name: item for item in candidate_definitions if not item.legacy}
        budget = declaration_budget_tokens(self._window())
        cost = {name: declaration_token_cost(definition) for name, definition in definition_by_name.items()}
        if sum(cost.get(name, 0) for name in selected_names) <= budget:
            return selected_names, set()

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
        used = sum(cost.get(name, 0) for name in keep)
        dropped: set[str] = set()
        for capability in capability_order:
            names = {name for name in capability.tool_names if name in selected_names}
            if not names:
                continue
            if not names <= keep and not names <= set(definition_by_name):
                continue
            group_cost = sum(cost.get(name, 0) for name in names)
            if names <= keep:
                continue
            if used + group_cost > budget:
                dropped.add(capability.id)
                continue
            keep.update(names)
            used += group_cost
        for name in sorted(selected_names - keep):
            if cost.get(name, 0) + used <= budget:
                keep.add(name)
                used += cost.get(name, 0)
            elif name in deferred_always_on:
                dropped.add("context.artifact")
        return keep, dropped

    @staticmethod
    def capability_status_rows(results: Sequence[Any], requested: set[str]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for result in results:
            if not isinstance(result, ToolResultMessage) or result.tool_name != "request_tool_capabilities":
                continue
            details = result.details if isinstance(result.details, Mapping) else {}
            groups = details.get("capability_statuses", details.get("groups"))
            if not isinstance(groups, (list, tuple)):
                continue
            for value in groups:
                if not isinstance(value, Mapping):
                    continue
                capability = str(value.get("capability") or "")
                request_id = str(value.get("request_id") or "")
                if (
                    capability not in requested
                    or value.get("status_schema_version") != 1
                    or value.get("declaration_state") != "queued"
                    or not request_id
                    or request_id in seen
                ):
                    continue
                row = dict(value)
                row.setdefault("source_tool_call_id", result.tool_call_id)
                rows.append(row)
                seen.add(request_id)
        return rows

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
        for row in rows:
            capability = str(row.get("capability") or "能力")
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

    @staticmethod
    def settled_discovery_groups(
        transcript: Sequence[Any],
        settled_results: Sequence[Any],
        pending_groups: Sequence[str],
    ) -> set[str]:
        requested = set(pending_groups)
        if not requested:
            return set()
        calls = {
            call.id: call
            for message in transcript
            if isinstance(message, AssistantMessage)
            for call in message.content or ()
            if isinstance(call, ToolCall) and call.name == "request_tool_capabilities"
        }
        settled = {
            result.tool_call_id
            for result in settled_results
            if isinstance(result, ToolResultMessage)
            and result.tool_name == "request_tool_capabilities"
            and not result.is_error
        }
        settled.update(
            result.tool_call_id
            for result in transcript
            if isinstance(result, ToolResultMessage)
            and result.tool_name == "request_tool_capabilities"
            and not result.is_error
        )
        groups: set[str] = set()
        for call_id in calls.keys() & settled:
            raw_groups = calls[call_id].arguments.get("groups")
            if isinstance(raw_groups, (list, tuple)):
                groups.update(str(group) for group in raw_groups if str(group) in requested)
        return groups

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
        if isinstance(routing_trace, Mapping) and routing_trace.get("trace_version") == 2:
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
        if tool_name in candidate_names:
            for group_id in sorted(eligible_groups):
                group_tools = capability_tools.get(group_id)
                if isinstance(group_tools, (list, tuple)) and tool_name in group_tools:
                    return (
                        f"Tool '{tool_name}' not found in active tools for this turn; "
                        f"it belongs to capability group '{group_id}' — "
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
        guidance = cls.tool_not_found_guidance(tool_name, exposure_state)
        if guidance:
            content[0] = TextContent(text=guidance)
