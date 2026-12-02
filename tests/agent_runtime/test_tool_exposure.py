from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from backend.agent_core.types import ToolSpec
from backend.agent_runtime.envelope import CHECKPOINT_SCHEMA_VERSION, HostOutcome, RunCheckpoint
from backend.agent_runtime.tools import core_tools
from backend.agent_runtime.checkpoint import as_record, from_record
from backend.agent_runtime.runner import _routing_trace_record
from backend.agent_tool_routing import analyze_agent_tool_routing, route_agent_tools
from backend.agent_tools import build_story_tool_registry
from backend.agent_runtime.tool_exposure import build_tool_exposure_manifest


def _sample_manifest(prompt="读一下当前第三章并概括人物动机。", *, include_routed_tools=False):
    registry = build_story_tool_registry()
    definitions = registry.visible_definitions()
    decision = route_agent_tools(
        prompt,
        definitions,
        authorization_mode="ask",
        mode="routed",
    )
    selected_names = set(decision.tool_names) if include_routed_tools else {"read_chapter"}
    selected_definitions = [item for item in definitions if item.name in selected_names]
    tool_specs = [
        ToolSpec(
            name=item.name,
            description=item.description,
            parameters=item.args_model.model_json_schema(),
            execute=lambda _args: None,
        )
        for item in selected_definitions
    ]

    return build_tool_exposure_manifest(
        decision=decision,
        definitions=selected_definitions,
        tool_specs=tool_specs,
        routing_mode="routed",
        project_id="project-a",
        session_id="session-a",
        turn_id="turn-a",
        run_id="run-a",
        selected_tool_names=selected_names,
    )


def test_exposure_manifest_fingerprints_only_the_selected_schema_and_execution_contract():
    manifest = _sample_manifest()
    record = manifest.to_record()

    assert record["selected_tool_names"] == ["read_chapter"]
    assert len(record["declarations_fingerprint"]) == 64
    assert len(record["execution_contract_fingerprint"]) == 64
    assert record["catalog_version"] == "capability-catalog-v2"
    assert record["object_evidence"]
    assert record["capability_availability"]
    assert record["schema_bytes"] > 0 and record["schema_estimated_tokens"] > 0
    assert not {"prompt", "api_key", "provider_payload", "hidden_reasoning"} & set(record)
    assert manifest == type(manifest).from_record(record)


def test_exposure_manifest_preserves_each_phase_in_a_mixed_intent_route():
    """直写与生成同句时，两个阶段都进 manifest（顺序按 read→apply）。"""

    manifest = _sample_manifest(
        "补充顾宁的童年经历，再续写第三章。",
        include_routed_tools=True,
    )

    assert manifest.intent_phases == ("generate", "apply")


@pytest.mark.parametrize(
    ("prompt", "expected_phases"),
    [
        ("把顾宁的童年经历整理成待审提案，再续写第三章。", ("propose", "generate")),
        ("读一下第三章并查看人物设定。", ("read",)),
        ("把这份提案全部采用。", ("apply",)),
    ],
)
def test_exposure_manifest_phase_projection_follows_the_route(prompt, expected_phases):
    manifest = _sample_manifest(prompt, include_routed_tools=True)

    assert manifest.intent_phases == expected_phases


def test_checkpoint_round_trip_preserves_an_exposure_manifest_without_changing_legacy_shape():
    manifest = _sample_manifest().to_record()
    checkpoint = RunCheckpoint(
        schema_version=CHECKPOINT_SCHEMA_VERSION,
        engine_id="storyide-agent-core",
        run_id="run-a",
        outcome=HostOutcome(status="suspended", run_id="run-a"),
        exposure_manifest=manifest,
    )

    restored = from_record(as_record(checkpoint))

    assert restored.exposure_manifest == manifest


def test_checkpoint_without_exposure_manifest_remains_a_legacy_checkpoint():
    checkpoint = RunCheckpoint(
        schema_version=CHECKPOINT_SCHEMA_VERSION,
        engine_id="storyide-agent-core",
        run_id="run-a",
        outcome=HostOutcome(status="suspended", run_id="run-a"),
    )

    restored = from_record(as_record(checkpoint))

    assert restored.exposure_manifest is None


def test_exposure_manifest_reads_records_written_before_semantic_routing_fields():
    manifest = _sample_manifest()
    record = manifest.to_record()
    record.pop("semantic_profile_ids")
    record.pop("semantic_fallback_reason")
    record.pop("context_reader_slot")
    record.pop("unavailable_capability_ids")
    record.pop("capability_availability")
    record.pop("object_evidence")

    restored = type(manifest).from_record(record)

    assert restored.semantic_profile_ids == ()
    assert restored.semantic_fallback_reason == ""
    assert restored.semantic_status == "not_configured"
    assert restored.context_reader_slot == "current"
    assert restored.unavailable_capability_ids == ()
    assert restored.capability_availability == ()
    assert restored.object_evidence == ()
    assert restored.routing_trace is None


def test_exposure_manifest_round_trips_a_bounded_private_routing_trace():
    trace = {
        "trace_version": 1,
        "attempt_id": "attempt-a",
        "routing_mode": "routed",
        "routing_strategy": "hybrid",
        "semantic_strategy": "rules_first",
        "router_backend": "DecisionModelSemanticRouter",
        "policy_version": "agent-intent-v2",
        "catalog_version": "capability-catalog-v2",
        "history_evidence": ["current_author"],
        "rule_matches": [
            {
                "rule_id": "chapter_read.read.v1",
                "profile_id": "chapter_read",
                "clause_index": 0,
                "object_domain": "story.chapter.canon",
                "operation": "read",
                "evidence_level": "explicit",
                "source": "deterministic_rule",
                "rejected_reason": "",
            }
        ],
        "semantic_decision": {
            "author_phase": "read",
            "status": "ready",
            "fallback_reason": "",
            "object_domains": ["story.material"],
            "candidate_count": 2,
            "candidate_profile_ids": ["materials_read", "setting_catalog"],
            "candidates_truncated": False,
            "none_offered": True,
            "request_sent": True,
            "request_status": "sent",
            "result_source": "model",
            "choice": "materials_read",
            "confidence": 0.9,
            "probabilities": [["materials_read", 0.9], ["none", 0.05], ["setting_catalog", 0.05]],
            "confidence_threshold": 0.65,
            "margin_threshold": 0.15,
            "observed_margin": 0.85,
            "filtered_profiles": [],
            "replaced_weak_profile_ids": ["materials_read"],
            "retained_explicit_profile_ids": ["chapter_read"],
        },
        "final": {
            "profile_ids": ["chapter_read", "materials_read"],
            "capability_ids": ["story.material.read"],
            "tool_names": ["read_chapter", "read_story_materials"],
        },
        "duration_ms": 12,
        "truncated": False,
    }
    manifest = replace(_sample_manifest(), routing_trace=trace)

    record = manifest.to_record()
    restored = type(manifest).from_record(record)

    assert restored.routing_trace == trace
    assert "author_text" not in record["routing_trace"]
    assert "api_key" not in record["routing_trace"]
    legacy = dict(record)
    legacy.pop("routing_trace")
    assert type(manifest).from_record(legacy).routing_trace is None


def test_exposure_manifest_rejects_raw_text_in_routing_trace():
    manifest = _sample_manifest()
    record = manifest.to_record()
    record["routing_trace"] = {"trace_version": 1, "author_text": "人物设定"}

    with pytest.raises(ValueError, match="routing_trace"):
        type(manifest).from_record(record)


def test_exposure_manifest_reads_legacy_contract_without_upgrading_it():
    record = _sample_manifest().to_record()
    record["schema_version"] = 1
    record.pop("execution_contract_fingerprint")
    record.pop("object_evidence")
    record.pop("capability_availability")
    record.pop("unavailable_capability_ids")

    restored = type(_sample_manifest()).from_record(record)

    assert restored.schema_version == 1
    assert restored.execution_contract_fingerprint == ""
    assert restored.object_evidence == ()
    assert restored.selected_tool_names == ("read_chapter",)
    assert restored.to_record()["schema_version"] == 1


def test_trace_truncation_counts_omitted_details_and_preserves_execution_identity():
    registry = build_story_tool_registry()
    definitions = registry.visible_definitions()
    decision = route_agent_tools("读一下第三章", definitions, mode="routed")
    decision = replace(decision, semantic_status="rules_only", semantic_fallback_reason="semantic_rules_only")
    trace = _routing_trace_record(
        context=SimpleNamespace(attempt_id="attempt-a"),
        decision=decision,
        semantic_outcome=None,
        semantic_called=False,
        router=None,
        routing_mode="routed",
        routing_strategy="rules",
        semantic_strategy="rules_only",
        history_evidence=["current_author"],
        duration_ms=2,
        catalog_version="capability-catalog-v2",
        rule_analysis=analyze_agent_tool_routing("读一下第三章"),
        semantic_dispatch_reason="rules_only",
        authorization_requirements=[{
            "tool_name": "read_chapter",
            "decision": "read_only",
            "source": "read_only",
        }],
    )
    trace["rule_matches"] = [
        {**trace["rule_matches"][0], "rule_id": f"rule-{index}-{'x' * 140}"}
        for index in range(128)
    ]
    trace["final"]["tool_names"] = ["read_chapter", "get_current_context"]
    manifest = replace(_sample_manifest(), routing_trace=trace)

    record = manifest.to_record()
    stored_trace = record["routing_trace"]

    assert stored_trace["trace_version"] == 2
    assert stored_trace["omitted_count"] == 128 - len(stored_trace["rule_matches"])
    assert stored_trace["attempt_id"] == "attempt-a"
    assert stored_trace["semantic_decision"]["status"] == "rules_only"
    assert stored_trace["rule_coverage"]["matched_profile_ids"] == ["chapter_read"]
    assert stored_trace["semantic_dispatch"] == {"called": False, "reason": "rules_only"}
    assert stored_trace["authorization"]["requirements"] == [{
        "tool_name": "read_chapter",
        "decision": "read_only",
        "source": "read_only",
    }]
    assert stored_trace["discovery"] == {"calls": 0, "expansions": 0, "pending_capability_requests": []}
    assert stored_trace["final"]["tool_names"] == ["read_chapter", "get_current_context"]
    assert record["selected_tool_names"] == list(manifest.selected_tool_names)
    assert record["execution_contract_fingerprint"] == manifest.execution_contract_fingerprint


def _manifest_with_discovery_trace(calls=0, expansions=0):
    registry = build_story_tool_registry()
    decision = route_agent_tools("读一下第三章", registry.visible_definitions(), mode="routed")
    trace = _routing_trace_record(
        context=SimpleNamespace(attempt_id="attempt-a"), decision=decision,
        semantic_outcome=None, semantic_called=False, router=None,
        routing_mode="routed", routing_strategy="rules", semantic_strategy="rules_only",
        history_evidence=["current_author"], duration_ms=0, catalog_version="capability-catalog-v2",
        discovery_state={"calls": calls, "expansions": expansions, "pending_capability_requests": []},
    )
    return replace(_sample_manifest(), discovery_calls=calls, expansion_count=expansions, routing_trace=trace)


@pytest.mark.parametrize("calls,expansions", [(4, 3), (1000, 1000)])
def test_discovery_trace_round_trip_accepts_the_same_counts_as_the_manifest(calls, expansions):
    manifest = _manifest_with_discovery_trace(calls, expansions)
    record = manifest.to_record()
    restored = type(manifest).from_record(record)
    assert restored.discovery_calls == restored.routing_trace["discovery"]["calls"] == calls
    assert restored.expansion_count == restored.routing_trace["discovery"]["expansions"] == expansions
    assert restored.to_record() == record
    baseline = _sample_manifest()
    assert restored.selected_tool_names == baseline.selected_tool_names
    assert restored.declarations_fingerprint == baseline.declarations_fingerprint
    assert restored.execution_contract_fingerprint == baseline.execution_contract_fingerprint


@pytest.mark.parametrize("field", ["calls", "expansions"])
@pytest.mark.parametrize("value", [-1, True, 1001, 1.5, "4"])
def test_discovery_trace_counts_still_reject_invalid_or_unbounded_values(field, value):
    manifest = _manifest_with_discovery_trace()
    record = manifest.to_record()
    record["routing_trace"]["discovery"][field] = value
    with pytest.raises(ValueError):
        type(manifest).from_record(record)
    with pytest.raises(ValueError):
        replace(manifest, routing_trace=record["routing_trace"]).to_record()
