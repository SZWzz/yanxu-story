from __future__ import annotations

from backend.agent_core.types import ToolSpec
from backend.agent_runtime.envelope import CHECKPOINT_SCHEMA_VERSION, HostOutcome, RunCheckpoint
from backend.agent_runtime.tools import core_tools
from backend.agent_runtime.checkpoint import as_record, from_record
from backend.agent_tool_routing import route_agent_tools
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
    manifest = _sample_manifest(
        "新增顾宁的童年经历，再续写第三章。",
        include_routed_tools=True,
    )

    assert manifest.intent_phases == ("propose", "generate")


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


def test_exposure_manifest_explicitly_rejects_the_pre_side_effect_contract_version():
    record = _sample_manifest().to_record()
    record["schema_version"] = 1

    try:
        type(_sample_manifest()).from_record(record)
    except ValueError as exc:
        assert "predates object-scope and side-effect contracts" in str(exc)
    else:
        raise AssertionError("legacy approval-bound tool snapshots must not be reinterpreted")
