from __future__ import annotations

from dataclasses import replace

import pytest

from backend.agent_tools import build_story_tool_registry
from backend.agent_tool_routing import (
    ROUTING_CAPABILITIES,
    ROUTING_PROFILES,
    build_tool_capability_index,
    validate_routing_catalog,
)


def test_every_visible_registered_tool_has_exactly_one_routing_capability() -> None:
    registry = build_story_tool_registry()
    visible = registry.visible_definitions()

    index = build_tool_capability_index(visible)

    assert set(index) == {item.name for item in visible}
    assert len(index) == len(visible)
    assert "run_bash" not in index
    assert all(item.name in index for item in visible if item.model_visible)


def test_routing_catalog_has_unique_ids_and_acyclic_dependencies() -> None:
    assert validate_routing_catalog(
        ROUTING_CAPABILITIES,
        ROUTING_PROFILES,
        build_story_tool_registry().visible_definitions(),
    ) == ()


def test_story_time_mutations_declare_their_canonical_write_effects() -> None:
    definitions = {
        item.name: item
        for item in build_story_tool_registry().definitions()
    }

    for name in (
        "write_story_time_model",
        "create_story_position",
        "add_story_position_precedence",
    ):
        definition = definitions[name]
        assert definition.access == "mutate"
        assert definition.side_effects == ("canon_write",)
        assert definition.requires_approval is True
        assert definition.auto_commit_on_approval is True


def test_catalog_rejects_unclassified_tools_instead_of_making_them_always_on() -> None:
    with pytest.raises(ValueError, match="unclassified model-visible tool"):
        build_tool_capability_index(
            [*build_story_tool_registry().visible_definitions(), _tool_definition("future_tool")]
        )


def test_effectful_capabilities_declare_domains_and_forbidden_substitutes() -> None:
    capabilities = {item.id: item for item in ROUTING_CAPABILITIES}
    chapter_edit = capabilities["chapter.edit"]
    materials_propose = capabilities["materials.propose"]

    assert chapter_edit.mutation_domains == ("story.chapter.canon",)
    assert {"workspace.command", "workspace.write"} <= set(chapter_edit.forbidden_substitutes)
    assert materials_propose.mutation_domains == ("story.material.proposals",)
    assert "canon_change" not in materials_propose.effect_tags


def test_every_profile_declares_its_object_scope_and_comparison_is_explicit() -> None:
    profiles = {item.id: item for item in ROUTING_PROFILES}

    assert all(item.object_domains for item in profiles.values())
    assert profiles["context_compare"].object_domains == ("story.context",)
    assert profiles["context_compare"].required_capabilities == (
        "story.context",
        "story.context.preview",
    )


def test_catalog_rejects_proposal_capability_that_claims_canon_mutation() -> None:
    capabilities = [
        replace(item, effect_tags=("candidate_write", "canon_change"))
        if item.id == "materials.propose"
        else item
        for item in ROUTING_CAPABILITIES
    ]

    errors = validate_routing_catalog(
        capabilities,
        ROUTING_PROFILES,
        build_story_tool_registry().definitions(),
    )

    assert any("proposal capability" in error and "canon" in error for error in errors)


def _tool_definition(name: str):
    from backend.agent_tool_contracts import ToolDefinition
    from backend.agent_tool_schemas import _NoArgs

    async def handler(_context, _args):
        return {"content": []}

    return ToolDefinition(
        name=name,
        description="fixture",
        args_model=_NoArgs,
        category="unmapped.example",
        access="read",
        handler=handler,
    )
