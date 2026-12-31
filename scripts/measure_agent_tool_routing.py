#!/usr/bin/env python3
"""Reproducibly compare current full and deterministic routed tool schemas.

This is a static declaration measurement. It does not call a provider, invoke a
tool handler, open a project database, or claim semantic/author-task quality.
"""

from __future__ import annotations

import hashlib
import json
import platform
import statistics
import subprocess
import argparse
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from backend.agent_core.types import ToolSpec
from backend.agent_runtime.tool_exposure import MANIFEST_SCHEMA_VERSION, tool_exposure_fingerprints
from backend.agent_tool_routing import ROUTING_CAPABILITIES, ROUTING_PROFILES, route_agent_tools, validate_routing_catalog
from backend.agent_tools import AgentToolRegistry, build_story_tool_registry


ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILES = (
    "backend/agent_tool_registry.py",
    "backend/agent_tool_catalog_workspace.py",
    "backend/agent_tool_catalog_story.py",
    "backend/agent_tool_catalog_plot.py",
    "backend/agent_tool_catalog_writing.py",
    "backend/agent_tool_catalog_collaboration.py",
    "backend/agent_tool_contracts.py",
    "backend/agent_tool_schemas.py",
    "backend/agent_tools.py",
    "backend/agent_tool_routing.py",
    "backend/agent_runtime/extensions.py",
    "backend/agent_runtime/tool_exposure.py",
    "backend/agent_runtime/runner.py",
    "backend/agent_runtime/model_dispatch.py",
    "backend/agent_service_environment.py",
    "scripts/measure_agent_tool_routing.py",
)
DEFAULT_OUTPUT = "docs/implementation/tool-routing-final-snapshot-2026-10-08.json"


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout.strip()


def _measure(definitions: list[Any], names: set[str]) -> dict[str, int]:
    selected = [definition for definition in definitions if definition.name in names]
    specs = [
        ToolSpec(
            name=definition.name,
            description=definition.description,
            parameters=definition.args_model.model_json_schema(),
            execute=lambda *_args, **_kwargs: None,
        )
        for definition in selected
    ]
    declaration_fingerprint, contract_fingerprint, schema_bytes, schema_tokens = tool_exposure_fingerprints(
        definitions=selected,
        tool_specs=specs,
        selected_tool_names=sorted(names),
    )
    return {
        "count": len(names),
        "schema_bytes": schema_bytes,
        "schema_estimated_tokens": schema_tokens,
        "declarations_fingerprint": declaration_fingerprint,
        "execution_contract_fingerprint": contract_fingerprint,
    }


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def collect() -> dict[str, Any]:
    source_registry = build_story_tool_registry()
    validation_errors = validate_routing_catalog(
        ROUTING_CAPABILITIES, ROUTING_PROFILES, source_registry.definitions()
    )
    if validation_errors:
        raise ValueError("invalid tool routing catalog: " + "; ".join(validation_errors))
    ask_definitions = source_registry.visible_definitions()
    full_registry = AgentToolRegistry([*ask_definitions, source_registry.get("run_bash")])
    full_definitions = full_registry.visible_definitions(type("FullAuth", (), {"authorization_mode": "full"})())
    ask_names = {item.name for item in ask_definitions}
    full_names = {item.name for item in full_definitions}

    baseline_stats: dict[str, dict[str, int]] = {
        "ask": _measure(ask_definitions, ask_names),
        "full": _measure(full_definitions, full_names),
    }
    rows: list[dict[str, Any]] = []
    route_latency_samples_ms: list[float] = []
    for profile in ROUTING_PROFILES:
        authorization = "full" if "workspace_command" in {profile.id} else "ask"
        definitions = full_definitions if authorization == "full" else ask_definitions
        visible_names = full_names if authorization == "full" else ask_names
        for example in profile.positive_examples:
            decision = None
            for _ in range(5):
                started_ns = time.perf_counter_ns()
                decision = route_agent_tools(
                    example,
                    definitions,
                    authorization_mode=authorization,
                    mode="routed",
                    registered_definitions=source_registry.definitions(),
                    visible_tool_names=visible_names,
                )
                route_latency_samples_ms.append((time.perf_counter_ns() - started_ns) / 1_000_000)
            assert decision is not None
            routed_names = set(decision.tool_names)
            full_measure = _measure(definitions, visible_names)
            routed_measure = _measure(definitions, routed_names)
            savings = (
                (full_measure["schema_estimated_tokens"] - routed_measure["schema_estimated_tokens"])
                / full_measure["schema_estimated_tokens"] * 100
                if full_measure["schema_estimated_tokens"]
                else 0.0
            )
            rows.append(
                {
                    "profile_id": profile.id,
                    "example": example,
                    "authorization_mode": authorization,
                    "matched_profile_ids": list(decision.profile_ids),
                    "rule_ids": list(decision.rule_ids),
                    "unavailable_capability_ids": list(decision.unavailable_capability_ids),
                    "capability_availability": [
                        [item.id, item.available, item.absence_reason]
                        for item in decision.capability_states
                    ],
                    "object_evidence": [
                        [item.profile_id, item.object_domain, item.evidence_ref]
                        for item in decision.object_evidence
                    ],
                    "fallback_reason": decision.fallback_reason,
                    "full": full_measure,
                    "routed": routed_measure,
                    "schema_token_reduction_percent": round(savings, 2),
                    "selected_tool_names": sorted(routed_names),
                }
            )

    reductions = [row["schema_token_reduction_percent"] for row in rows]
    negative_example_count = 0
    negative_self_false_positive_count = 0
    positive_self_miss_count = sum(
        1 for row in rows if row["profile_id"] not in row["matched_profile_ids"]
    )
    for profile in ROUTING_PROFILES:
        for example in profile.negative_examples:
            negative_example_count += 1
            decision = route_agent_tools(
                example,
                ask_definitions,
                mode="routed",
                registered_definitions=source_registry.definitions(),
                visible_tool_names=ask_names,
            )
            if profile.id in decision.profile_ids:
                negative_self_false_positive_count += 1
    tool_counts: dict[str, list[str]] = {}
    for definition in source_registry.definitions():
        tool_counts.setdefault(definition.category.split(".")[0], []).append(definition.name)
    source_sha256 = {
        path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in SOURCE_FILES
    }
    catalog_record = {
        "capabilities": [asdict(item) for item in ROUTING_CAPABILITIES],
        "profiles": [asdict(item) for item in ROUTING_PROFILES],
    }
    catalog_sha256 = hashlib.sha256(
        json.dumps(catalog_record, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    head = _git("rev-parse", "HEAD")
    source_tree_sha256 = hashlib.sha256(
        json.dumps(
            {"head": head, "source_sha256": source_sha256, "catalog_sha256": catalog_sha256},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    side_effect_counts: dict[str, int] = {}
    for definition in source_registry.definitions():
        for effect in definition.side_effects:
            side_effect_counts[effect] = side_effect_counts.get(effect, 0) + 1
    return {
        "date": "2026-10-08",
        "root": str(ROOT),
        "branch": _git("branch", "--show-current"),
        "head": head,
        "working_tree_source_sha256": source_sha256,
        "manifest_schema_version": MANIFEST_SCHEMA_VERSION,
        "routing_catalog_sha256": catalog_sha256,
        "source_tree_sha256": source_tree_sha256,
        "routing_profile_ids": [item.id for item in ROUTING_PROFILES],
        "routing_capability_ids": [item.id for item in ROUTING_CAPABILITIES],
        "registered_count": len(source_registry.definitions()),
        "legacy_count": sum(1 for item in source_registry.definitions() if item.legacy),
        "tool_side_effect_counts": dict(sorted(side_effect_counts.items())),
        "authorization_visible": {"ask": sorted(ask_names), "full": sorted(full_names)},
        "full_schema_baseline": baseline_stats,
        "profile_positive_example_count": len(rows),
        "profile_negative_example_count": negative_example_count,
        "profile_example_smoke": {
            "positive_self_profile_misses": positive_self_miss_count,
            "negative_self_profile_false_positives": negative_self_false_positive_count,
            "is_human_labeled_quality_evaluation": False,
        },
        "measurement_environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "route_repetitions_per_positive_example": 5,
            "route_sample_count": len(route_latency_samples_ms),
        },
        "profile_examples": rows,
        "summary": {
            "schema_token_reduction_p50_percent": round(statistics.median(reductions), 2) if reductions else None,
            "routed_schema_token_p50": round(statistics.median(
                row["routed"]["schema_estimated_tokens"] for row in rows
            )) if rows else None,
            "full_schema_token_p50": round(statistics.median(
                row["full"]["schema_estimated_tokens"] for row in rows
            )) if rows else None,
            "deterministic_route_latency_p50_ms": round(statistics.median(route_latency_samples_ms), 4)
            if route_latency_samples_ms else None,
            "deterministic_route_latency_p95_ms": round(_percentile(route_latency_samples_ms, 0.95), 4)
            if route_latency_samples_ms else None,
            "tool_categories": {key: sorted(value) for key, value in sorted(tool_counts.items())},
        },
        "measurement": (
            "Exact selected names from the deterministic rules router. Schema bytes and estimated tokens use "
            "tool_exposure_fingerprints over compact native declarations. This excludes messages, output reserve, "
            "safety margin, semantic router cost, discovery follow-up requests, and task completion quality; "
            "deterministic route timing is a local microbenchmark over only the profile positive examples; "
            "it is not a release gate result. No provider, handler, app, or project DB was used."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=DEFAULT_OUTPUT, help="snapshot JSON output path")
    args = parser.parse_args()
    report = collect()
    output = Path(args.out)
    if not output.is_absolute():
        output = ROOT / output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "summary": report["summary"],
                      "profile_positive_example_count": report["profile_positive_example_count"]},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
