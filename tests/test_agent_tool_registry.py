"""The tool catalogue has one owner; the old module remains its gateway facade."""


def test_catalog_module_owns_the_registered_tool_definitions():
    import backend.agent_tools as facade
    from backend.agent_tool_registry import build_story_tool_catalog

    definitions = build_story_tool_catalog(facade._story_tool_handlers())
    registry = facade.build_story_tool_registry()
    catalog_names = tuple(definition.name for definition in definitions)
    registry_names = tuple(definition.name for definition in registry.definitions())

    assert build_story_tool_catalog.__module__ == "backend.agent_tool_registry"
    assert facade.AgentToolRegistry.__module__ == "backend.agent_tools"
    # The bounded Agent history reads, Skill ZIP inspection, and direct
    # author-requested write tools live in the single built-in catalogue.
    assert {"search_agent_history", "open_agent_history", "open_story_knowledge"} <= set(catalog_names)
    assert "inspect_attached_skill_archive" in catalog_names
    assert len(set(catalog_names)) == len(catalog_names)
    assert registry_names == catalog_names
    assert definitions == registry.definitions()
