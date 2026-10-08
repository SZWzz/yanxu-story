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
    # AM21 加入 `stage_material_change`，TR04 加入受限能力发现工具：78 → 80。
    assert len(catalog_names) == 80
    assert len(set(catalog_names)) == len(catalog_names)
    assert registry_names == catalog_names
    assert definitions == registry.definitions()
