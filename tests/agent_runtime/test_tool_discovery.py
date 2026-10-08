from __future__ import annotations

import pytest
from pydantic import ValidationError
from typing import get_args

from backend.agent_tool_schemas import RequestToolCapabilitiesArgs, ToolCapabilityId
from backend.agent_tool_routing import ROUTING_CAPABILITIES, eligible_discovery_capability_ids
from backend.agent_tools import build_story_tool_registry


def test_capability_discovery_is_a_small_sequential_read_tool():
    definition = build_story_tool_registry().get("request_tool_capabilities")

    assert definition is not None
    assert definition.model_visible is True
    assert definition.access == "read"
    assert definition.sequential is True
    assert definition.requires_approval is False
    assert definition.max_result_chars <= 2_000


def test_discovery_schema_accepts_one_to_three_known_groups_and_rejects_other_authority():
    parsed = RequestToolCapabilitiesArgs(groups=["story.context", "materials.read"])

    assert parsed.groups == ["story.context", "materials.read"]
    with pytest.raises(ValidationError):
        RequestToolCapabilitiesArgs(groups=[])
    with pytest.raises(ValidationError):
        RequestToolCapabilitiesArgs(groups=["story.context", "chapter.read", "materials.read", "story.review"])
    with pytest.raises(ValidationError):
        RequestToolCapabilitiesArgs(groups=["secret.hidden_tool"])
    with pytest.raises(ValidationError):
        RequestToolCapabilitiesArgs(groups=["story.context"], tool_names=["write_chapter"])


def test_discovery_schema_rejects_duplicate_groups():
    with pytest.raises(ValidationError):
        RequestToolCapabilitiesArgs(groups=["story.context", "story.context"])


def test_discovery_schema_tracks_every_routable_capability_id():
    assert set(get_args(ToolCapabilityId)) == {item.id for item in ROUTING_CAPABILITIES}


def test_discovery_eligibility_comes_from_matched_profile_phase_and_safe_dependencies():
    read_groups = set(eligible_discovery_capability_ids(("chapter_read",)))
    propose_groups = set(eligible_discovery_capability_ids(("materials_propose",)))
    apply_groups = set(eligible_discovery_capability_ids(("chapter_apply",)))
    no_match_groups = set(eligible_discovery_capability_ids(()))
    unknown_groups = set(eligible_discovery_capability_ids(("unrecognized_profile",)))

    assert {"chapter.read", "story.context", "materials.read"} <= read_groups
    assert "chapter.edit" not in read_groups
    assert {"materials.propose", "materials.read"} <= propose_groups
    assert "chapter.edit" not in propose_groups
    assert {"chapter.edit", "chapter.read", "story.context"} <= apply_groups
    assert "workspace.command" not in apply_groups
    assert {"routing.discovery", "chapter.read", "materials.read", "workspace.read"} <= no_match_groups
    assert not {"chapter.edit", "materials.propose", "workspace.write", "workspace.command"} & no_match_groups
    assert unknown_groups == {"routing.discovery"}


def test_context_discovery_tracks_the_requested_reader_and_only_compares_in_compare_profile():
    current = set(eligible_discovery_capability_ids(("chapter_read",)))
    preview = set(eligible_discovery_capability_ids(("chapter_read",), context_reader_slot="preview"))
    comparison = set(eligible_discovery_capability_ids(("context_compare",), context_reader_slot="compare"))

    assert "story.context.preview" not in current
    assert "story.context.preview" in preview
    assert {"story.context", "story.context.preview"} <= comparison


def test_domain_fallback_capabilities_are_not_discoverable_as_substitutes():
    eligible = set(eligible_discovery_capability_ids(("chapter_apply",)))
    capabilities = {item.id: item for item in ROUTING_CAPABILITIES}

    assert {"workspace.command", "workspace.write"} <= set(capabilities["chapter.edit"].forbidden_substitutes)
    assert not {"workspace.command", "workspace.write"} & eligible


def test_candidate_capabilities_cannot_auto_adopt_after_tool_approval():
    registry = build_story_tool_registry()
    proposal_tools = [
        registry.get(name)
        for name in (
            "stage_entity_change",
            "stage_relationship_change",
            "stage_fact_change",
            "stage_material_change",
            "stage_thread_change",
        )
    ]

    assert all("candidate_write" in item.side_effects for item in proposal_tools)
    assert all(item.auto_commit_on_approval is False for item in proposal_tools)
