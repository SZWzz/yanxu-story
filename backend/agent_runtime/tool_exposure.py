"""Versioned, content-free records of the tools actually declared to a model."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, replace
from typing import Any, Mapping, Sequence

from ..agent_core.messages import to_tool_declaration
from ..agent_core.types import ToolSpec
from ..agent_tool_routing import ROUTING_PROFILES, RoutingDecision
from ..agent_tools import ToolDefinition

__all__ = [
    "ToolExposureManifest",
    "build_tool_exposure_manifest",
    "tool_exposure_fingerprints",
]

MANIFEST_SCHEMA_VERSION = 2
MAX_MANIFEST_BYTES = 64_000


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")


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

    def to_record(self) -> dict[str, Any]:
        record = asdict(self)
        for key, value in tuple(record.items()):
            if isinstance(value, tuple):
                record[key] = [list(item) if isinstance(item, tuple) else item for item in value]
        if len(_canonical(record)) > MAX_MANIFEST_BYTES:
            raise ValueError("tool exposure manifest exceeds its bounded storage size")
        return record

    @classmethod
    def from_record(cls, value: Mapping[str, Any]) -> "ToolExposureManifest":
        if len(_canonical(value)) > MAX_MANIFEST_BYTES:
            raise ValueError("tool exposure manifest exceeds its bounded storage size")
        if value.get("schema_version") == 1:
            raise ValueError(
                "tool exposure manifest version 1 predates object-scope and side-effect contracts; start a new turn"
            )
        if value.get("schema_version") != MANIFEST_SCHEMA_VERSION:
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
        proposed = strings("proposed_tool_names")
        declaration_fingerprint = text("declarations_fingerprint", 64)
        contract_fingerprint = text("execution_contract_fingerprint", 64)
        if any(len(item) != 64 or any(char not in "0123456789abcdef" for char in item)
               for item in (declaration_fingerprint, contract_fingerprint)):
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

        return cls(
            schema_version=MANIFEST_SCHEMA_VERSION,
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
            proposed_tool_names=proposed,
            declarations_fingerprint=declaration_fingerprint,
            execution_contract_fingerprint=contract_fingerprint,
            schema_bytes=count("schema_bytes", 10_000_000),
            schema_estimated_tokens=count("schema_estimated_tokens", 2_500_000),
            semantic_profile_ids=strings("semantic_profile_ids", item_limit=120),
            pending_capability_requests=strings("pending_capability_requests", item_limit=120),
            request_sequence=count("request_sequence", 1000),
            discovery_calls=count("discovery_calls", 3),
            expansion_count=count("expansion_count", 2),
        )

    def expanded(self, *, selected_tool_names: Sequence[str], pending_capability_requests: Sequence[str] = ()) -> "ToolExposureManifest":
        return replace(
            self,
            exposure_version=self.exposure_version + 1,
            selected_tool_names=tuple(sorted(set(selected_tool_names))),
            pending_capability_requests=tuple(pending_capability_requests),
            expansion_count=self.expansion_count + 1,
        )


def build_tool_exposure_manifest(
    *,
    decision: RoutingDecision,
    definitions: Sequence[ToolDefinition],
    tool_specs: Sequence[ToolSpec],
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
) -> ToolExposureManifest:
    """Fingerprint the same declaration projection core stores in its transcript."""
    declaration_fingerprint, contract_fingerprint, schema_bytes, schema_tokens = tool_exposure_fingerprints(
        definitions=definitions,
        tool_specs=tool_specs,
        selected_tool_names=selected_tool_names,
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
        policy_version="hybrid-v1" if decision.semantic_backend_revision else "rules-v1",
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
        declarations_fingerprint=declaration_fingerprint,
        execution_contract_fingerprint=contract_fingerprint,
        schema_bytes=schema_bytes,
        schema_estimated_tokens=schema_tokens,
        semantic_profile_ids=tuple(sorted(set(decision.semantic_profile_ids))),
        pending_capability_requests=tuple(sorted(set(pending_capability_requests))),
        request_sequence=request_sequence,
        discovery_calls=discovery_calls,
        expansion_count=expansion_count,
    )


def tool_exposure_fingerprints(
    *,
    definitions: Sequence[ToolDefinition],
    tool_specs: Sequence[ToolSpec],
    selected_tool_names: Sequence[str],
) -> tuple[str, str, int, int]:
    """Return declaration and execution-contract fingerprints for an exact subset."""
    selected = set(selected_tool_names)
    spec_names = {tool.name for tool in tool_specs}
    definition_by_name = {item.name: item for item in definitions}
    if spec_names != selected or not selected <= set(definition_by_name):
        raise ValueError("tool definitions, projected specs, and selected names must match exactly")
    declarations = [_tool_declaration_record(tool) for tool in sorted(tool_specs, key=lambda item: item.name)]
    declaration_bytes = _canonical(declarations)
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
        for name in sorted(set(selected_tool_names))
    ]
    return (
        hashlib.sha256(declaration_bytes).hexdigest(),
        hashlib.sha256(_canonical(contracts)).hexdigest(),
        len(declaration_bytes),
        (len(declaration_bytes) + 3) // 4,
    )
