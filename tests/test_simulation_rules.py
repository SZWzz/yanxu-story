"""Tests for pure narrative simulation rules, casts, presets, and resource checks."""

from __future__ import annotations

import pytest

from backend.story_simulation_rules import (
    SIMULATION_PRESETS,
    SimulationCastMember,
    SimulationValidationError,
    build_actor_profiles,
    build_topology,
    check_resource_delta_proposals,
    list_simulation_presets,
    normalize_cast_members,
    normalize_convergence_beats,
    normalize_topology_kind,
)


def test_normalize_topology_kind_accepts_all_four_harness_topologies() -> None:
    assert normalize_topology_kind("router") == "router"
    assert normalize_topology_kind("round_robin") == "round_robin"
    assert normalize_topology_kind("fanout_gather") == "fanout_gather"
    assert normalize_topology_kind("handoff") == "handoff"
    with pytest.raises(SimulationValidationError):
        normalize_topology_kind("free_for_all_chaos")


def test_normalize_cast_members_supports_mixed_roles_and_rejects_duplicates() -> None:
    cast = normalize_cast_members(
        [
            {"actor_id": "director", "role_kind": "director", "name": "导演"},
            {"actor_id": "lin", "role_kind": "character", "entity_id": "ent_lin", "name": "林渊"},
            {"actor_id": "critic", "role_kind": "critic", "name": "节奏编辑", "model": "fast-model"},
            {"actor_id": "analyst", "role_kind": "analyst", "name": "逻辑审校", "allowed_tools": ["read_chapter"]},
        ]
    )
    assert [m.role_kind for m in cast] == ["director", "character", "critic", "analyst"]
    assert cast[1].entity_id == "ent_lin"
    assert cast[2].model == "fast-model"
    assert cast[3].allowed_tools == ("read_chapter",)

    with pytest.raises(SimulationValidationError):
        normalize_cast_members(
            [
                {"actor_id": "lin", "role_kind": "character", "entity_id": "ent_a", "name": "林"},
                {"actor_id": "lin", "role_kind": "character", "entity_id": "ent_b", "name": "林二"},
            ]
        )


def test_character_cast_requires_entity_id_for_pov_isolation() -> None:
    with pytest.raises(SimulationValidationError):
        normalize_cast_members([{"actor_id": "hero", "role_kind": "character", "name": "无绑定主角"}])


def test_build_actor_profiles_and_topologies_use_yanxu_harness_types() -> None:
    cast = (
        SimulationCastMember(actor_id="director", role_kind="director", name="导演"),
        SimulationCastMember(actor_id="a", role_kind="character", name="甲", entity_id="ent_a", max_requests=6),
        SimulationCastMember(actor_id="b", role_kind="character", name="乙", entity_id="ent_b", max_requests=6),
    )
    profiles = build_actor_profiles(cast, default_model="stub-model")
    assert profiles["a"].profile_id == "a"
    assert profiles["a"].max_requests_per_actor == 6
    assert profiles["director"].model == "stub-model"

    assert build_topology("router", cast, max_rounds=4).__class__.__name__ == "RouterTopology"
    assert build_topology("round_robin", cast, max_rounds=4).__class__.__name__ == "RoundRobinTopology"
    assert build_topology("fanout_gather", cast, max_rounds=2).__class__.__name__ == "FanoutGatherTopology"
    assert build_topology("handoff", cast, max_rounds=4).__class__.__name__ == "HandoffTopology"


def test_check_resource_delta_proposals_flags_depleted_usage() -> None:
    manifest = {
        "depleted_resources": [{"entity_id": "ent_lin", "name": "玄铁丹", "value_after": "0"}],
        "limited_resources": [{"entity_id": "ent_lin", "name": "灵力", "value_after": "低"}],
    }
    warnings = check_resource_delta_proposals(
        actor_id="lin",
        entity_id="ent_lin",
        text="我立刻吞下玄铁丹强行硬拼。",
        proposals=[{"name": "玄铁丹", "delta": "-1"}],
        manifest=manifest,
    )
    assert len(warnings) >= 1
    assert any("玄铁丹" in w for w in warnings)


def test_normalize_convergence_beats_respects_blueprint_kinds() -> None:
    beats = normalize_convergence_beats(
        [
            {"beat_kind": "opening", "title": "试探", "active_entity_id": "ent_a", "subtext": "隐瞒密信"},
            {"beat_kind": "invalid_kind", "title": "交锋", "subtext": "亮出底牌"},
            {"beat_kind": "hook", "title": "门外警报"},
        ]
    )
    assert len(beats) == 3
    assert beats[0]["beat_kind"] == "opening"
    assert beats[1]["beat_kind"] == "conflict"
    assert beats[2]["beat_kind"] == "hook"
    assert all(b["beat_id"] for b in beats)


def test_presets_cover_character_duel_and_mixed_review_teams() -> None:
    presets = list_simulation_presets()
    ids = {p["preset_id"] for p in presets}
    assert {"duel", "banquet", "mystery_review", "editorial_panel"} <= ids
    assert len(SIMULATION_PRESETS) == len(presets)
