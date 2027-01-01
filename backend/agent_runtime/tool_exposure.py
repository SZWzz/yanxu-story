"""Versioned, content-free records of the tools actually declared to a model."""

from __future__ import annotations

import hashlib
import json
import math
from collections import OrderedDict
from dataclasses import asdict, dataclass, replace
from threading import Lock
from typing import Any, Mapping, Sequence

from ..agent_author_constraints import AUTHOR_LIMITS
from ..agent_core.messages import to_tool_declaration
from ..agent_core.types import ToolDeclaration, ToolSpec
from ..agent_tool_contracts import AgentToolContext
from ..agent_tool_routing import ROUTING_PROFILES, RoutingDecision
from ..agent_tools import ToolDefinition
from .compact_tools import project_tools

__all__ = [
    "SessionToolCache",
    "ToolExposureManifest",
    "build_tool_exposure_manifest",
    "declaration_budget_tokens",
    "declaration_token_cost",
    "tool_exposure_fingerprints",
    "MAX_DECLARATION_TOKENS",
    "DISCOVERY_POLICY_VERSION",
    "PROJECTED_SCHEMA_POLICIES",
]

MANIFEST_SCHEMA_VERSION = 2
MAX_MANIFEST_BYTES = 64_000
MAX_ROUTING_TRACE_BYTES = 16_000
# Storage bounds for observed discovery activity, not execution quotas. Keep
# the nested diagnostic trace consistent with the manifest's own counters.
MAX_DISCOVERY_COUNTER = 1000
# Declarations share the per-request input budget with the transcript. This
# ceiling keeps capability discovery from silently starving the conversation;
# it is a bounded resource check (TA02 `capacity_limit`), not a call quota, and
# the pre-dispatch request-budget check stays the hard stop. The full deployment
# face exceeded the old 30k ceiling after adding subagent lifecycle and
# continuity tools, which made routing-off batches silently drop skill-write
# declarations; keep headroom above the real catalogue while still bounding the
# no-window case.
MAX_DECLARATION_TOKENS = 34_000
# TA04/§7: the deployment-policy discovery surface introduced by TA02. Manifests
# written before this version decode as "profile-gated-v0" and keep that value,
# so a resumed old turn is never silently widened into the new policy.
DISCOVERY_POLICY_VERSION = "deployment-policy-v3"
# V2 introduced compact schema accounting. V3 also projects session-specific
# read grants and reports the full set of tools needed by each direct request.
PROJECTED_SCHEMA_POLICIES = frozenset({"deployment-policy-v2", DISCOVERY_POLICY_VERSION})
# With a known model window, declarations may claim at most this share of it, so
# a small-window model still has room for the transcript and the answer. The
# remainder is the delivery reserve; the pre-dispatch request-budget check stays
# the hard stop.
DECLARATION_WINDOW_SHARE = 0.30
# Even a tiny window keeps this much declaration room for the always-on tools and
# the core read groups; below it the request-budget gate reports the honest
# capacity_limit instead of pretending the turn can run.
MIN_DECLARATION_TOKENS = 1_500


class SessionToolCache:
    """Last verified wire order only. Never retain specs, arguments or approvals."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._orders: OrderedDict[tuple[str, str], tuple[tuple[str, ...], tuple[str, ...]]] = OrderedDict()

    @staticmethod
    def _scope(context: AgentToolContext) -> tuple[str, ...]:
        snapshot = context.context_snapshot
        return (
            str(snapshot.get("agent_compressed_context_version") or 0),
            str(snapshot.get("_custom_agent_id") or ""),
            str(snapshot.get("policy_fingerprint") or ""),
            str(snapshot.get("scope") or "author"),
            str(snapshot.get("viewer_entity_id") or ""),
            str(snapshot.get("reader_position_id") or ""),
            str(snapshot.get("story_position_id") or ""),
            context.authorization_mode,
            context.model_provider,
            context.model_id,
        )

    def previous(self, context: AgentToolContext) -> tuple[str, ...]:
        key = context.project_id, context.session_id
        with self._lock:
            saved = self._orders.get(key)
            if saved is not None and saved[0] == self._scope(context):
                return saved[1]
            self._orders.pop(key, None)
            return ()

    def remember(self, context: AgentToolContext, names: tuple[str, ...]) -> None:
        key = context.project_id, context.session_id
        with self._lock:
            self._orders[key] = self._scope(context), names
            self._orders.move_to_end(key)
            if len(self._orders) > 128:
                self._orders.popitem(last=False)


def declaration_budget_tokens(context_window: int | None) -> int:
    """Declaration-token ceiling for one request on a model with this window."""

    window = context_window if isinstance(context_window, int) and not isinstance(context_window, bool) else None
    if window is None or window <= 0:
        return MAX_DECLARATION_TOKENS
    return max(MIN_DECLARATION_TOKENS, min(MAX_DECLARATION_TOKENS, int(window * DECLARATION_WINDOW_SHARE)))


def declaration_token_cost(definition: ToolDefinition) -> int:
    """Canonical cost of a single ungrouped declaration."""

    return (len(_canonical(_tool_declaration_record_from_definition(definition))) + 3) // 4


def _tool_declaration_record_from_definition(definition: ToolDefinition) -> dict[str, Any]:
    """一条工具声明。`parameters` 走**全进程共用**的那份缓存（作者 2026-10-17 的性能决定）。

    为什么能缓存：pydantic 的 `model_json_schema()` 只取决于 args 模型本身，同一个类的结果恒定；
    而"这条声明属于哪个工具、这个工具这一轮在不在可见集里"是**动态**的，仍然每轮现算 —— 缓存的是
    静态形状，不是资格判定。

    为什么必须深拷贝：调用方会把它拼进 manifest 记录，一旦有人就地改（加字段、删 key），共享的那份
    就脏了，后面每个回合都会读到脏形状。这里返回的是隔离副本，代价是深拷贝而不是重新生成 schema。
    """

    from .tools import tool_args_schema

    return {
        "name": definition.name,
        "description": definition.description,
        "parameters": tool_args_schema(definition),
    }


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")


def projected_schema_bytes(records: Sequence[dict[str, Any]]) -> int:
    """Measure the adapter's whole projection. Shared fields are counted once."""
    if not any(row["name"] == "request_tool_capabilities" for row in records):
        return len(_canonical(records))
    projection = project_tools([ToolDeclaration(**row) for row in records])
    return len(_canonical([
        {"name": tool.name, "description": tool.description, "parameters": tool.parameters}
        for tool in projection.declarations
    ]))


_INTENT_SOURCES = ("author", "explicit", "dispatch", "unknown")
_CREATION_PHASES = (
    "exploring", "existing_work", "blueprint_review", "materials_discussion",
    "chapter_planning", "ready_to_write", "unknown",
)


def intent_trace(snapshot: Mapping[str, Any], constraints: Sequence[str]) -> dict[str, Any] | None:
    """Record only host enums. Never copy the guide, prompt, answers or target identifiers."""
    version = snapshot.get("_intent_policy_version")
    if type(version) is not int or version != 1:
        return None
    source = snapshot.get("_intent_source")
    guide = snapshot.get("_creation_guidance")
    phase = guide.get("phase") if isinstance(guide, Mapping) else None
    return {
        "version": version,
        "source": source if source in _INTENT_SOURCES else "unknown",
        "phase": phase if phase in _CREATION_PHASES else "unknown",
        "constraints": [code for code in AUTHOR_LIMITS if code in constraints],
    }


def _normalize_routing_trace(value: Any, *, truncate: bool) -> dict[str, Any]:
    def mapping(item: Any, name: str, allowed: set[str]) -> Mapping[str, Any]:
        if not isinstance(item, Mapping) or set(item) - allowed:
            raise ValueError(f"invalid tool exposure field: routing_trace.{name}")
        return item

    def text(item: Any, name: str, limit: int = 240) -> str:
        if not isinstance(item, str) or len(item) > limit:
            raise ValueError(f"invalid tool exposure field: routing_trace.{name}")
        return item

    def strings(item: Any, name: str, *, maximum: int, item_limit: int = 160) -> list[str]:
        if not isinstance(item, (list, tuple)) or len(item) > maximum:
            raise ValueError(f"invalid tool exposure field: routing_trace.{name}")
        result = [text(part, name, item_limit) for part in item]
        if any(not part for part in result):
            raise ValueError(f"invalid tool exposure field: routing_trace.{name}")
        return result

    def number(item: Any, name: str, minimum: float, maximum: float) -> float | None:
        if item is None:
            return None
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError(f"invalid tool exposure field: routing_trace.{name}")
        result = float(item)
        if not math.isfinite(result) or not minimum <= result <= maximum:
            raise ValueError(f"invalid tool exposure field: routing_trace.{name}")
        return result

    trace = mapping(
        value,
        "",
        {
            "trace_version", "attempt_id", "routing_mode", "routing_strategy", "semantic_strategy",
            "router_backend", "policy_version", "catalog_version", "rule_matches", "semantic_decision",
            "history_evidence", "final", "duration_ms", "truncated", "rule_coverage",
            "semantic_dispatch", "discovery", "authorization", "omitted_count", "intent",
        },
    )
    version = trace.get("trace_version")
    duration = trace.get("duration_ms")
    if type(version) is not int or version not in {1, 2, 3}:
        raise ValueError("invalid tool exposure field: routing_trace.trace_version")
    if version < 3 and "intent" in trace:
        raise ValueError("invalid tool exposure field: routing_trace.intent")
    if not isinstance(duration, int) or isinstance(duration, bool) or not 0 <= duration <= 60_000:
        raise ValueError("invalid tool exposure field: routing_trace.duration_ms")
    if not isinstance(trace.get("truncated"), bool):
        raise ValueError("invalid tool exposure field: routing_trace.truncated")
    omitted_count = trace.get("omitted_count", 0)
    if not isinstance(omitted_count, int) or isinstance(omitted_count, bool) or not 0 <= omitted_count <= 10_000:
        raise ValueError("invalid tool exposure field: routing_trace.omitted_count")
    routing_mode = text(trace.get("routing_mode"), "routing_mode", 20)
    routing_strategy = text(trace.get("routing_strategy"), "routing_strategy", 20)
    semantic_strategy = text(trace.get("semantic_strategy"), "semantic_strategy", 20)
    if routing_mode not in {"off", "shadow", "routed"}:
        raise ValueError("invalid tool exposure field: routing_trace.routing_mode")
    if routing_strategy not in {"rules", "hybrid"}:
        raise ValueError("invalid tool exposure field: routing_trace.routing_strategy")
    if semantic_strategy not in {"off", "rules_only", "rules_first", "decision_first"}:
        raise ValueError("invalid tool exposure field: routing_trace.semantic_strategy")

    rule_rows = trace.get("rule_matches")
    if not isinstance(rule_rows, (list, tuple)) or len(rule_rows) > 128:
        raise ValueError("invalid tool exposure field: routing_trace.rule_matches")
    rules: list[dict[str, Any]] = []
    rule_keys = {
        "rule_id", "profile_id", "clause_index", "object_domain", "operation",
        "evidence_level", "source", "rejected_reason",
    }
    for row in rule_rows:
        item = mapping(row, "rule_matches", rule_keys)
        clause_index = item.get("clause_index")
        if not isinstance(clause_index, int) or isinstance(clause_index, bool) or not 0 <= clause_index <= 10_000:
            raise ValueError("invalid tool exposure field: routing_trace.rule_matches")
        evidence_level = text(item.get("evidence_level"), "rule_matches.evidence_level", 16)
        if evidence_level not in {"explicit", "weak", "conflict"}:
            raise ValueError("invalid tool exposure field: routing_trace.rule_matches")
        rules.append({
            "rule_id": text(item.get("rule_id"), "rule_matches.rule_id", 160),
            "profile_id": text(item.get("profile_id"), "rule_matches.profile_id", 120),
            "clause_index": clause_index,
            "object_domain": text(item.get("object_domain"), "rule_matches.object_domain", 120),
            "operation": text(item.get("operation"), "rule_matches.operation", 80),
            "evidence_level": evidence_level,
            "source": text(item.get("source"), "rule_matches.source", 40),
            "rejected_reason": text(item.get("rejected_reason"), "rule_matches.rejected_reason", 120),
        })

    decision_keys = {
        "author_phase", "status", "fallback_reason", "object_domains", "candidate_count",
        "candidate_profile_ids", "candidates_truncated", "none_offered", "request_sent",
        "request_status", "result_source", "choice", "confidence", "probabilities", "confidence_threshold",
        "margin_threshold", "observed_margin", "filtered_profiles", "replaced_weak_profile_ids",
        "retained_explicit_profile_ids", "accepted_profile_ids", "uncertain_profile_ids",
        "candidate_assessments", "candidate_budget",
    }
    decision = mapping(trace.get("semantic_decision"), "semantic_decision", decision_keys)
    candidate_count = decision.get("candidate_count")
    if not isinstance(candidate_count, int) or isinstance(candidate_count, bool) or not 0 <= candidate_count <= 1000:
        raise ValueError("invalid tool exposure field: routing_trace.semantic_decision.candidate_count")
    for flag in ("candidates_truncated", "none_offered", "request_sent"):
        if not isinstance(decision.get(flag), bool):
            raise ValueError(f"invalid tool exposure field: routing_trace.semantic_decision.{flag}")
    request_status = text(decision.get("request_status"), "semantic_decision.request_status", 20)
    if request_status not in {"not_sent", "sent", "unknown"}:
        raise ValueError("invalid tool exposure field: routing_trace.semantic_decision.request_status")
    phase = text(decision.get("author_phase"), "semantic_decision.author_phase", 20)
    if phase not in {"read", "propose", "generate", "apply"}:
        raise ValueError("invalid tool exposure field: routing_trace.semantic_decision.author_phase")
    profile_ids = strings(decision.get("candidate_profile_ids"), "semantic_decision.candidate_profile_ids", maximum=32, item_limit=120)
    accepted_profile_ids = strings(
        decision.get("accepted_profile_ids", ()), "semantic_decision.accepted_profile_ids", maximum=8, item_limit=120,
    )
    uncertain_profile_ids = strings(
        decision.get("uncertain_profile_ids", ()), "semantic_decision.uncertain_profile_ids", maximum=32, item_limit=120,
    )
    assessment_rows = decision.get("candidate_assessments", ())
    if not isinstance(assessment_rows, (list, tuple)) or len(assessment_rows) > 32:
        raise ValueError("invalid tool exposure field: routing_trace.semantic_decision.candidate_assessments")
    assessments: list[dict[str, str]] = []
    for row in assessment_rows:
        item = mapping(row, "semantic_decision.candidate_assessments", {"profile_id", "state", "reason"})
        state = text(item.get("state"), "semantic_decision.candidate_assessments.state", 16)
        if state not in {"accepted", "rejected", "uncertain"}:
            raise ValueError("invalid tool exposure field: routing_trace.semantic_decision.candidate_assessments")
        assessments.append({
            "profile_id": text(item.get("profile_id"), "semantic_decision.candidate_assessments.profile_id", 120),
            "state": state,
            "reason": text(item.get("reason"), "semantic_decision.candidate_assessments.reason", 80),
        })
    raw_budget = mapping(
        decision.get("candidate_budget", {}),
        "semantic_decision.candidate_budget",
        {"question_count", "request_bytes", "request_characters", "estimated_input_tokens"},
    )

    def optional_count(item: Any, name: str, maximum: int = 65_536) -> int | None:
        if item is None:
            return None
        if not isinstance(item, int) or isinstance(item, bool) or not 0 <= item <= maximum:
            raise ValueError(f"invalid tool exposure field: routing_trace.semantic_decision.candidate_budget.{name}")
        return item

    candidate_budget = {
        key: optional_count(raw_budget.get(key), key)
        for key in ("question_count", "request_bytes", "request_characters", "estimated_input_tokens")
    }
    probability_rows = decision.get("probabilities")
    if not isinstance(probability_rows, (list, tuple)) or len(probability_rows) > 13:
        raise ValueError("invalid tool exposure field: routing_trace.semantic_decision.probabilities")
    probabilities: list[list[Any]] = []
    for row in probability_rows:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            raise ValueError("invalid tool exposure field: routing_trace.semantic_decision.probabilities")
        probabilities.append([
            text(row[0], "semantic_decision.probabilities.profile_id", 120),
            number(row[1], "semantic_decision.probabilities.score", 0, 1),
        ])
    filtered = decision.get("filtered_profiles")
    if not isinstance(filtered, (list, tuple)) or len(filtered) > 32:
        raise ValueError("invalid tool exposure field: routing_trace.semantic_decision.filtered_profiles")
    filtered_profiles: list[list[str]] = []
    for row in filtered:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            raise ValueError("invalid tool exposure field: routing_trace.semantic_decision.filtered_profiles")
        filtered_profiles.append([
            text(row[0], "semantic_decision.filtered_profiles.profile_id", 120),
            text(row[1], "semantic_decision.filtered_profiles.reason", 80),
        ])

    final = mapping(trace.get("final"), "final", {"profile_ids", "capability_ids", "tool_names"})
    normalized = {
        "trace_version": version,
        "attempt_id": text(trace.get("attempt_id"), "attempt_id", 160),
        "routing_mode": routing_mode,
        "routing_strategy": routing_strategy,
        "semantic_strategy": semantic_strategy,
        "router_backend": text(trace.get("router_backend"), "router_backend", 240),
        "policy_version": text(trace.get("policy_version"), "policy_version", 80),
        "catalog_version": text(trace.get("catalog_version"), "catalog_version", 80),
        "rule_matches": rules,
        "history_evidence": strings(trace.get("history_evidence"), "history_evidence", maximum=8, item_limit=40),
        "semantic_decision": {
            "author_phase": phase,
            "status": text(decision.get("status"), "semantic_decision.status", 80),
            "fallback_reason": text(decision.get("fallback_reason"), "semantic_decision.fallback_reason", 240),
            "object_domains": strings(decision.get("object_domains"), "semantic_decision.object_domains", maximum=32, item_limit=120),
            "candidate_count": candidate_count,
            "candidate_profile_ids": profile_ids,
            "candidates_truncated": decision["candidates_truncated"],
            "none_offered": decision["none_offered"],
            "request_sent": decision["request_sent"],
            "request_status": request_status,
            "result_source": text(decision.get("result_source"), "semantic_decision.result_source", 40),
            "choice": text(decision.get("choice"), "semantic_decision.choice", 120),
            "confidence": number(decision.get("confidence"), "semantic_decision.confidence", 0, 1),
            "probabilities": probabilities,
            "confidence_threshold": number(decision.get("confidence_threshold"), "semantic_decision.confidence_threshold", 0, 1),
            "margin_threshold": number(decision.get("margin_threshold"), "semantic_decision.margin_threshold", 0, 1),
            "observed_margin": number(decision.get("observed_margin"), "semantic_decision.observed_margin", -1, 1),
            "filtered_profiles": filtered_profiles,
            "replaced_weak_profile_ids": strings(decision.get("replaced_weak_profile_ids"), "semantic_decision.replaced_weak_profile_ids", maximum=32, item_limit=120),
            "retained_explicit_profile_ids": strings(decision.get("retained_explicit_profile_ids"), "semantic_decision.retained_explicit_profile_ids", maximum=32, item_limit=120),
        },
        "final": {
            "profile_ids": strings(final.get("profile_ids"), "final.profile_ids", maximum=128, item_limit=120),
            "capability_ids": strings(final.get("capability_ids"), "final.capability_ids", maximum=128, item_limit=120),
            "tool_names": strings(final.get("tool_names"), "final.tool_names", maximum=128, item_limit=160),
        },
        "duration_ms": duration,
        "truncated": trace["truncated"],
    }
    if version == 3:
        intent = mapping(trace.get("intent"), "intent", {"version", "source", "phase", "constraints"})
        limits = strings(intent.get("constraints"), "intent.constraints", maximum=len(AUTHOR_LIMITS))
        if (type(intent.get("version")) is not int or intent["version"] != 1
                or intent.get("source") not in _INTENT_SOURCES or intent.get("phase") not in _CREATION_PHASES
                or not set(limits).issubset(AUTHOR_LIMITS)):
            raise ValueError("invalid tool exposure field: routing_trace.intent")
        normalized["intent"] = {**intent, "constraints": limits}
    if version >= 2:
        normalized["semantic_decision"].update({
            "accepted_profile_ids": accepted_profile_ids,
            "uncertain_profile_ids": uncertain_profile_ids,
            "candidate_assessments": assessments,
            "candidate_budget": candidate_budget,
        })
        rule_coverage = mapping(
            trace.get("rule_coverage", {}),
            "rule_coverage",
            {"matched_profile_ids", "explicit_profile_ids", "weak_profile_ids", "rejected_rule_count", "has_uncovered_action"},
        )
        rejected_rule_count = rule_coverage.get("rejected_rule_count", 0)
        if not isinstance(rejected_rule_count, int) or isinstance(rejected_rule_count, bool) or not 0 <= rejected_rule_count <= 128:
            raise ValueError("invalid tool exposure field: routing_trace.rule_coverage.rejected_rule_count")
        if not isinstance(rule_coverage.get("has_uncovered_action", False), bool):
            raise ValueError("invalid tool exposure field: routing_trace.rule_coverage.has_uncovered_action")
        dispatch = mapping(trace.get("semantic_dispatch", {}), "semantic_dispatch", {"called", "reason"})
        if not isinstance(dispatch.get("called", False), bool):
            raise ValueError("invalid tool exposure field: routing_trace.semantic_dispatch.called")
        discovery = mapping(trace.get("discovery", {}), "discovery", {"calls", "expansions", "pending_capability_requests"})
        authorization = mapping(trace.get("authorization", {}), "authorization", {"mode", "requirements"})
        authorization_mode = text(authorization.get("mode", "ask"), "authorization.mode", 16)
        if authorization_mode not in {"ask", "auto", "full"}:
            raise ValueError("invalid tool exposure field: routing_trace.authorization.mode")
        requirements = authorization.get("requirements", ())
        if not isinstance(requirements, (list, tuple)) or len(requirements) > 128:
            raise ValueError("invalid tool exposure field: routing_trace.authorization.requirements")
        normalized_requirements: list[dict[str, str]] = []
        for row in requirements:
            item = mapping(row, "authorization.requirements", {"tool_name", "decision", "source"})
            requirement = text(item.get("decision"), "authorization.requirements.decision", 24)
            source = text(item.get("source"), "authorization.requirements.source", 32)
            if requirement not in {"approval_required", "session_grant", "read_only"}:
                raise ValueError("invalid tool exposure field: routing_trace.authorization.requirements")
            if source not in {
                "author_action", "authorization_mode", "session_grant", "read_only",
                "author_confirmation",
            }:
                raise ValueError("invalid tool exposure field: routing_trace.authorization.requirements")
            normalized_requirements.append({
                "tool_name": text(item.get("tool_name"), "authorization.requirements.tool_name", 160),
                "decision": requirement,
                "source": source,
            })
        normalized.update({
            "rule_coverage": {
                "matched_profile_ids": strings(rule_coverage.get("matched_profile_ids", ()), "rule_coverage.matched_profile_ids", maximum=32, item_limit=120),
                "explicit_profile_ids": strings(rule_coverage.get("explicit_profile_ids", ()), "rule_coverage.explicit_profile_ids", maximum=32, item_limit=120),
                "weak_profile_ids": strings(rule_coverage.get("weak_profile_ids", ()), "rule_coverage.weak_profile_ids", maximum=32, item_limit=120),
                "rejected_rule_count": rejected_rule_count,
                "has_uncovered_action": rule_coverage.get("has_uncovered_action", False),
            },
            "semantic_dispatch": {
                "called": dispatch.get("called", False),
                "reason": text(dispatch.get("reason", ""), "semantic_dispatch.reason", 80),
            },
            "discovery": {
                "calls": optional_count(discovery.get("calls", 0), "discovery.calls", MAX_DISCOVERY_COUNTER),
                "expansions": optional_count(discovery.get("expansions", 0), "discovery.expansions", MAX_DISCOVERY_COUNTER),
                "pending_capability_requests": strings(
                    discovery.get("pending_capability_requests", ()),
                    "discovery.pending_capability_requests", maximum=128, item_limit=120,
                ),
            },
            "authorization": {"mode": authorization_mode, "requirements": normalized_requirements},
            "omitted_count": omitted_count,
        })
    if len(_canonical(normalized)) > MAX_ROUTING_TRACE_BYTES:
        if not truncate:
            raise ValueError("tool exposure routing_trace exceeds its bounded storage size")
        normalized["truncated"] = True
        while len(_canonical(normalized)) > MAX_ROUTING_TRACE_BYTES:
            collections = (
                normalized["rule_matches"],
                normalized["semantic_decision"]["filtered_profiles"],
                normalized["semantic_decision"]["probabilities"],
                normalized["semantic_decision"].get("candidate_assessments", []),
                normalized["semantic_decision"]["candidate_profile_ids"],
                normalized["semantic_decision"].get("uncertain_profile_ids", []),
                normalized["discovery"]["pending_capability_requests"] if version >= 2 else [],
                # These are diagnostic copies. The manifest and live gateway
                # retain all declarations, author constraints and approvals.
                normalized["authorization"]["requirements"] if version >= 2 else [],
            )
            collection = next((items for items in collections if items), None)
            if collection is None:
                raise ValueError("tool exposure routing_trace exceeds its bounded storage size")
            collection.pop()
            if version >= 2:
                normalized["omitted_count"] += 1
                if normalized["omitted_count"] > 10_000:
                    raise ValueError("tool exposure routing_trace omitted count exceeds its bounded size")
    return normalized


def _tool_declaration_record(tool: ToolSpec) -> dict[str, Any]:
    declaration = to_tool_declaration(tool)
    record = {
        "name": declaration.name,
        "description": declaration.description,
        "parameters": declaration.parameters,
    }
    if declaration.constrained_sampling is not None:
        record["constrained_sampling"] = declaration.constrained_sampling
    return record


@dataclass(frozen=True)
class ToolExposureManifest:
    schema_version: int
    policy_version: str
    catalog_version: str
    exposure_version: int
    routing_mode: str
    semantic_backend_revision: str
    semantic_status: str
    semantic_fallback_reason: str
    context_reader_slot: str
    unavailable_capability_ids: tuple[str, ...]
    capability_availability: tuple[tuple[str, bool, str], ...]
    object_evidence: tuple[tuple[str, str, str], ...]
    project_id: str
    session_id: str
    turn_id: str
    run_id: str
    profile_ids: tuple[str, ...]
    capability_ids: tuple[str, ...]
    rule_ids: tuple[str, ...]
    fallback_reason: str
    intent_phases: tuple[str, ...]
    phase_evidence_refs: tuple[str, ...]
    memory_subjects: tuple[str, ...]
    selected_tool_names: tuple[str, ...]
    proposed_tool_names: tuple[str, ...]
    declarations_fingerprint: str
    execution_contract_fingerprint: str
    schema_bytes: int
    schema_estimated_tokens: int
    semantic_profile_ids: tuple[str, ...] = ()
    pending_capability_requests: tuple[str, ...] = ()
    request_sequence: int = 0
    discovery_calls: int = 0
    expansion_count: int = 0
    author_constraints: tuple[str, ...] = ()
    # TA04/§7: the discovery policy a manifest was created under. A resumed turn
    # keeps its own version (and therefore its own declaration surface); only a
    # new turn picks up the current policy. Records written before the field
    # existed decode as the legacy profile-gated policy, and re-encoding keeps
    # that value instead of silently migrating it upward.
    discovery_policy_version: str = "profile-gated-v0"
    # Immutable tool set used to render the first system capability catalog.
    # Later discovery expansions change selected_tool_names, but must not
    # rewrite the prompt whose fingerprint is stored in a pause checkpoint.
    initial_tool_names: tuple[str, ...] = ()
    routing_trace: dict[str, Any] | None = None
    # Keep the canonical (sorted) set and fingerprints unchanged for replay.
    # Old checkpoints omit the wire order and still use registry order.
    declaration_order: tuple[str, ...] = ()

    def with_author_confirmation(self, tool_name: str) -> "ToolExposureManifest":
        """Reflect a separately persisted confirmation in the diagnostic trace."""
        trace = self.routing_trace or {}
        auth = trace.get("authorization") or {}
        requirements = auth.get("requirements") or ()
        if not any(row.get("tool_name") == tool_name for row in requirements):
            return self
        updated = [
            dict(row, decision="session_grant", source="author_confirmation")
            if row.get("tool_name") == tool_name else row
            for row in requirements
        ]
        return replace(self, routing_trace={**trace, "authorization": {**auth, "requirements": updated}})

    def to_record(self) -> dict[str, Any]:
        record = asdict(self)
        for key, value in tuple(record.items()):
            if isinstance(value, tuple):
                record[key] = [list(item) if isinstance(item, tuple) else item for item in value]
        if self.routing_trace is None:
            record.pop("routing_trace", None)
        else:
            record["routing_trace"] = _normalize_routing_trace(self.routing_trace, truncate=True)
        if not self.declaration_order:
            record.pop("declaration_order", None)
        if len(_canonical(record)) > MAX_MANIFEST_BYTES:
            raise ValueError("tool exposure manifest exceeds its bounded storage size")
        return record

    @classmethod
    def from_record(cls, value: Mapping[str, Any]) -> "ToolExposureManifest":
        if len(_canonical(value)) > MAX_MANIFEST_BYTES:
            raise ValueError("tool exposure manifest exceeds its bounded storage size")
        record_schema_version = value.get("schema_version")
        if (
            not isinstance(record_schema_version, int)
            or isinstance(record_schema_version, bool)
            or record_schema_version not in {1, MANIFEST_SCHEMA_VERSION}
        ):
            raise ValueError("unknown tool exposure manifest schema")

        def text(key: str, limit: int = 240) -> str:
            item = value.get(key, "")
            if not isinstance(item, str) or len(item) > limit:
                raise ValueError(f"invalid tool exposure field: {key}")
            return item

        def strings(key: str, *, max_items: int = 128, item_limit: int = 160) -> tuple[str, ...]:
            items = value.get(key, ())
            if not isinstance(items, (list, tuple)) or len(items) > max_items:
                raise ValueError(f"invalid tool exposure field: {key}")
            normalized = tuple(items)
            if any(not isinstance(item, str) or not item or len(item) > item_limit for item in normalized):
                raise ValueError(f"invalid tool exposure field: {key}")
            return normalized

        selected = strings("selected_tool_names")
        order = strings("declaration_order")
        if order and (len(order) != len(set(order)) or set(order) != set(selected)):
            raise ValueError("invalid tool exposure field: declaration_order")
        proposed = strings("proposed_tool_names")
        initial = strings("initial_tool_names") or selected
        declaration_fingerprint = text("declarations_fingerprint", 64)
        contract_fingerprint = text("execution_contract_fingerprint", 64)
        fingerprints = (declaration_fingerprint, contract_fingerprint)
        if any(
            item and (len(item) != 64 or any(char not in "0123456789abcdef" for char in item))
            for item in fingerprints
        ) or (record_schema_version == MANIFEST_SCHEMA_VERSION and not all(fingerprints)):
            raise ValueError("invalid tool exposure fingerprints")

        def count(key: str, maximum: int) -> int:
            item = value.get(key, 0)
            if not isinstance(item, int) or isinstance(item, bool) or not 0 <= item <= maximum:
                raise ValueError(f"invalid tool exposure field: {key}")
            return item

        def records(key: str, width: int) -> tuple[tuple[str, ...], ...]:
            items = value.get(key, ())
            if not isinstance(items, (list, tuple)) or len(items) > 128:
                raise ValueError(f"invalid tool exposure field: {key}")
            normalized: list[tuple[str, ...]] = []
            for item in items:
                if not isinstance(item, (list, tuple)) or len(item) != width:
                    raise ValueError(f"invalid tool exposure field: {key}")
                row = tuple(item)
                if any(not isinstance(part, str) or not part or len(part) > 240 for part in row):
                    raise ValueError(f"invalid tool exposure field: {key}")
                normalized.append(row)
            return tuple(normalized)

        availability_rows = value.get("capability_availability", ())
        if not isinstance(availability_rows, (list, tuple)) or len(availability_rows) > 128:
            raise ValueError("invalid tool exposure field: capability_availability")
        availability: list[tuple[str, bool, str]] = []
        for row in availability_rows:
            if (
                not isinstance(row, (list, tuple))
                or len(row) != 3
                or not isinstance(row[0], str)
                or not row[0]
                or len(row[0]) > 120
                or not isinstance(row[1], bool)
                or not isinstance(row[2], str)
                or len(row[2]) > 240
            ):
                raise ValueError("invalid tool exposure field: capability_availability")
            availability.append((row[0], row[1], row[2]))
        object_evidence = records("object_evidence", 3)
        raw_routing_trace = value.get("routing_trace")
        routing_trace = (
            None if raw_routing_trace is None
            else _normalize_routing_trace(raw_routing_trace, truncate=False)
        )

        return cls(
            schema_version=record_schema_version,
            policy_version=text("policy_version"),
            catalog_version=text("catalog_version"),
            exposure_version=count("exposure_version", 1_000_000),
            routing_mode=text("routing_mode", 20),
            semantic_backend_revision=text("semantic_backend_revision", 240),
            semantic_status=text("semantic_status", 80),
            semantic_fallback_reason=text("semantic_fallback_reason", 240),
            context_reader_slot=text("context_reader_slot", 40) or "current",
            unavailable_capability_ids=strings("unavailable_capability_ids", item_limit=120),
            capability_availability=tuple(availability),
            object_evidence=object_evidence,
            project_id=text("project_id"),
            session_id=text("session_id"),
            turn_id=text("turn_id"),
            run_id=text("run_id"),
            profile_ids=strings("profile_ids", item_limit=120),
            capability_ids=strings("capability_ids", item_limit=120),
            rule_ids=strings("rule_ids", item_limit=160),
            fallback_reason=text("fallback_reason", 240),
            intent_phases=strings("intent_phases", item_limit=40),
            phase_evidence_refs=strings("phase_evidence_refs", item_limit=160),
            memory_subjects=strings("memory_subjects", item_limit=80),
            selected_tool_names=selected,
            declaration_order=order,
            proposed_tool_names=proposed,
            initial_tool_names=initial,
            declarations_fingerprint=declaration_fingerprint,
            execution_contract_fingerprint=contract_fingerprint,
            schema_bytes=count("schema_bytes", 10_000_000),
            schema_estimated_tokens=count("schema_estimated_tokens", 2_500_000),
            semantic_profile_ids=strings("semantic_profile_ids", item_limit=120),
            pending_capability_requests=strings("pending_capability_requests", item_limit=120),
            request_sequence=count("request_sequence", 1000),
            discovery_calls=count("discovery_calls", MAX_DISCOVERY_COUNTER),
            expansion_count=count("expansion_count", MAX_DISCOVERY_COUNTER),
            author_constraints=strings("author_constraints", max_items=8, item_limit=40),
            discovery_policy_version=(
                text("discovery_policy_version", 60) or "profile-gated-v0"
            ),
            routing_trace=routing_trace,
        )

    def expanded(self, *, selected_tool_names: Sequence[str], pending_capability_requests: Sequence[str] = ()) -> "ToolExposureManifest":
        return replace(
            self,
            exposure_version=self.exposure_version + 1,
            selected_tool_names=tuple(sorted(set(selected_tool_names))),
            declaration_order=stable_tool_order(self.declaration_order, selected_tool_names),
            pending_capability_requests=tuple(pending_capability_requests),
            expansion_count=self.expansion_count + 1,
        )


def stable_tool_order(previous: Sequence[str], current: Sequence[str]) -> tuple[str, ...]:
    """Filter removed names, then append new declarations in their given order."""
    selected = set(current)
    return tuple(dict.fromkeys([*(name for name in previous if name in selected), *current]))


def build_tool_exposure_manifest(
    *,
    decision: RoutingDecision,
    definitions: Sequence[ToolDefinition],
    tool_specs: Sequence[ToolSpec] | None = None,
    routing_mode: str,
    project_id: str,
    session_id: str,
    turn_id: str,
    run_id: str,
    selected_tool_names: Sequence[str],
    proposed_tool_names: Sequence[str] = (),
    exposure_version: int = 0,
    pending_capability_requests: Sequence[str] = (),
    request_sequence: int = 0,
    discovery_calls: int = 0,
    expansion_count: int = 0,
    author_constraints: Sequence[str] = (),
    discovery_policy_version: str = DISCOVERY_POLICY_VERSION,
    routing_trace: Mapping[str, Any] | None = None,
) -> ToolExposureManifest:
    """Fingerprint the same declaration projection core stores in its transcript."""
    declaration_fingerprint, contract_fingerprint, schema_bytes, schema_tokens = tool_exposure_fingerprints(
        definitions=definitions,
        tool_specs=tool_specs,
        selected_tool_names=selected_tool_names,
        discovery_policy_version=discovery_policy_version,
    )
    profile_by_id = {profile.id: profile for profile in ROUTING_PROFILES}
    phase_order = {"read": 0, "propose": 1, "generate": 2, "apply": 3}
    intent_phases = {
        profile_by_id[profile_id].phase
        for profile_id in decision.profile_ids
        if profile_id in profile_by_id
    }
    intent_phases.add(decision.phase)
    memory_subjects = tuple(
        sorted({
            str(subject)
            for profile_id in decision.profile_ids
            if (profile := profile_by_id.get(profile_id)) is not None
            for subject in profile.memory_subjects
            if str(subject) not in {"", "none"}
        })
    )
    return ToolExposureManifest(
        schema_version=MANIFEST_SCHEMA_VERSION,
        policy_version=(
            "agent-intent-v3" if routing_trace is not None
            else ("hybrid-v1" if decision.semantic_backend_revision else "rules-v1")
        ),
        catalog_version="capability-catalog-v2",
        exposure_version=exposure_version,
        routing_mode=routing_mode,
        semantic_backend_revision=decision.semantic_backend_revision,
        semantic_status=decision.semantic_status,
        semantic_fallback_reason=decision.semantic_fallback_reason,
        context_reader_slot=decision.context_reader_slot,
        unavailable_capability_ids=tuple(sorted(set(decision.unavailable_capability_ids))),
        capability_availability=tuple(
            sorted(
                (item.id, bool(item.available), item.absence_reason)
                for item in decision.capability_states
            )
        ),
        object_evidence=tuple(
            sorted(
                (item.profile_id, item.object_domain, item.evidence_ref)
                for item in decision.object_evidence
            )
        ),
        project_id=project_id,
        session_id=session_id,
        turn_id=turn_id,
        run_id=run_id,
        profile_ids=tuple(sorted(set(decision.profile_ids))),
        capability_ids=tuple(sorted(set(decision.capability_ids))),
        rule_ids=tuple(sorted(set(decision.rule_ids))),
        fallback_reason=decision.fallback_reason,
        intent_phases=tuple(sorted(intent_phases, key=lambda phase: (phase_order.get(phase, 99), phase))),
        phase_evidence_refs=tuple(sorted(set(decision.rule_ids))),
        memory_subjects=memory_subjects,
        selected_tool_names=tuple(sorted(set(selected_tool_names))),
        proposed_tool_names=tuple(sorted(set(proposed_tool_names))),
        initial_tool_names=tuple(sorted(set(selected_tool_names))),
        declarations_fingerprint=declaration_fingerprint,
        execution_contract_fingerprint=contract_fingerprint,
        schema_bytes=schema_bytes,
        schema_estimated_tokens=schema_tokens,
        semantic_profile_ids=tuple(sorted(set(decision.semantic_profile_ids))),
        pending_capability_requests=tuple(sorted(set(pending_capability_requests))),
        request_sequence=request_sequence,
        discovery_calls=discovery_calls,
        expansion_count=expansion_count,
        author_constraints=tuple(sorted(set(author_constraints))),
        discovery_policy_version=str(discovery_policy_version or DISCOVERY_POLICY_VERSION)[:60],
        routing_trace=None if routing_trace is None else dict(routing_trace),
    )


def tool_exposure_fingerprints(
    *,
    definitions: Sequence[ToolDefinition],
    tool_specs: Sequence[ToolSpec] | None,
    selected_tool_names: Sequence[str],
    cached_contract_fingerprint: str | None = None,
    discovery_policy_version: str = DISCOVERY_POLICY_VERSION,
) -> tuple[str, str, int, int]:
    """Return declaration and execution-contract fingerprints for an exact subset."""
    selected = set(selected_tool_names)
    definition_by_name = {item.name: item for item in definitions}
    if not selected <= set(definition_by_name):
        raise ValueError("tool definitions, projected specs, and selected names must match exactly")
    if tool_specs is None:
        declarations = [
            _tool_declaration_record_from_definition(definition_by_name[name])
            for name in sorted(selected)
        ]
    else:
        spec_names = {tool.name for tool in tool_specs}
        if spec_names != selected:
            raise ValueError("tool definitions, projected specs, and selected names must match exactly")
        declarations = [_tool_declaration_record(tool) for tool in sorted(tool_specs, key=lambda item: item.name)]
    declaration_bytes = _canonical(declarations)
    if cached_contract_fingerprint is not None:
        contract_fp = cached_contract_fingerprint
    else:
        contracts = [
            {
                "name": name,
                "access": definition_by_name[name].access,
                "requires_approval": definition_by_name[name].requires_approval,
                "sequential": definition_by_name[name].sequential,
                "risk_level": definition_by_name[name].risk_level,
                "legacy": definition_by_name[name].legacy,
                "auto_commit_on_approval": definition_by_name[name].auto_commit_on_approval,
                "side_effects": list(definition_by_name[name].side_effects),
            }
            for name in sorted(selected)
        ]
        contract_fp = hashlib.sha256(_canonical(contracts)).hexdigest()
    # Fingerprints always bind the complete canonical schema and execution
    # policy. V1 checkpoints also saved the size of that unprojected schema.
    size = (projected_schema_bytes(declarations) if discovery_policy_version in PROJECTED_SCHEMA_POLICIES
            else len(declaration_bytes))
    return (
        hashlib.sha256(declaration_bytes).hexdigest(),
        contract_fp,
        size,
        (size + 3) // 4,
    )
