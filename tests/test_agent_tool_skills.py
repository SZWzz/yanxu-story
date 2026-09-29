"""The SkillRuntime adapters have one implementation behind the old facade."""


def test_skill_handlers_are_owned_by_the_skill_adapter_module():
    import backend.agent_tools as facade
    from backend.agent_tool_skills import (
        list_skills,
        manage_skill,
        preview_manage_skill,
        skill_runtime,
        view_skill,
    )

    assert facade._skill_runtime is skill_runtime
    assert facade._list_skills is list_skills
    assert facade._view_skill is view_skill
    assert facade._preview_manage_skill is preview_manage_skill
    assert facade._manage_skill is manage_skill
