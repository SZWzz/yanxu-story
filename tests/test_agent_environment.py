"""Tests for isolated per-agent runtime environments (<vault>/.storyide/agents/<id>/)."""

from __future__ import annotations

from pathlib import Path

from backend.agent_environment import (
    DEFAULT_AGENT_ENV_ID,
    AgentEnvironment,
    build_agent_runtime_overlay,
)


def test_agent_environments_are_isolated(tmp_path: Path) -> None:
    env_a = AgentEnvironment(tmp_path, "agent_alpha")
    env_b = AgentEnvironment(tmp_path, "agent_beta")
    env_default = AgentEnvironment(tmp_path, DEFAULT_AGENT_ENV_ID)

    env_a.ensure_initialized({"name": "甲", "role_kind": "analyst", "persona_prompt": "只看时间线"})
    env_b.ensure_initialized({"name": "乙", "role_kind": "critic", "persona_prompt": "只看节奏"})
    env_default.ensure_initialized()

    # Default writer keeps using the legacy .storyide/agent/memory/working.md path
    assert env_default.working_memory_path == tmp_path / ".storyide" / "agent" / "memory" / "working.md"
    # Custom agents live under .storyide/agents/<agent_id>/
    assert env_a.root == tmp_path / ".storyide" / "agents" / "agent_alpha"
    assert env_b.root == tmp_path / ".storyide" / "agents" / "agent_beta"

    env_a.write_working_memory("甲的私有工作记忆")
    fact_a = env_a.add_fact("第三章夜雨持续到寅时", kind="constraint")
    env_a.write_private_skill("timeline-check", "---\nname: timeline-check\ndescription: 时间线核查\n---\n核查时辰")

    # Zero cross-agent bleed
    assert env_b.read_working_memory() == ""
    assert env_b.list_facts() == []
    assert env_b.list_private_skills() == []
    assert env_default.read_working_memory() == ""

    overlay_a = build_agent_runtime_overlay(env_a, agent_record={"name": "甲", "role_kind": "analyst", "response_style": "critical"})
    assert "只看时间线" in overlay_a
    assert "甲的私有工作记忆" in overlay_a
    assert "第三章夜雨持续到寅时" in overlay_a
    assert "timeline-check" in overlay_a
    assert "批判审校" in overlay_a

    info_a = env_a.inspect()
    assert info_a["facts_count"] == 1
    assert info_a["private_skills_count"] == 1
    assert env_a.delete_fact(fact_a["id"]) is True
    assert env_a.list_facts() == []
    assert env_a.delete_private_skill("timeline-check") is True
    assert env_a.list_private_skills() == []

    env_a.clear_memory()
    assert env_a.read_working_memory() == ""
    env_a.remove()
    assert not env_a.root.exists()
    assert env_b.root.exists()


def test_agent_extensions_policy_and_private_skill_install(tmp_path: Path) -> None:
    import io
    import zipfile

    env_default = AgentEnvironment(tmp_path, DEFAULT_AGENT_ENV_ID)
    env_a = AgentEnvironment(tmp_path, "agent_alpha")
    env_b = AgentEnvironment(tmp_path, "agent_beta")
    env_default.ensure_initialized()
    env_a.ensure_initialized()
    env_b.ensure_initialized()

    # Default writer's private skills live in .storyide/agent/skills (not shared .storyide/skills)
    assert env_default.private_skills_dir == tmp_path / ".storyide" / "agent" / "skills"
    assert env_default.private_skills_dir != env_default.skills_dir

    # Built-in / project skill switches are independent per agent
    env_a.write_extensions(skills_mode="all", disabled_skills=["style-guide"])
    env_b.write_extensions(skills_mode="selected", enabled_skills=["continuity-check"])

    assert env_a.is_skill_enabled("continuity-check") is True
    assert env_a.is_skill_enabled("style-guide") is False
    assert env_b.is_skill_enabled("continuity-check") is True
    assert env_b.is_skill_enabled("style-guide") is False
    assert env_default.is_skill_enabled("style-guide") is True

    # Plugin scope checks honor both global_enabled and per-agent policy
    env_a.write_extensions(plugins_mode="global", disabled_plugins=["plug_noisy"])
    env_b.write_extensions(plugins_mode="selected", enabled_plugins=["plug_search"])

    assert env_a.is_plugin_enabled("plug_search", global_enabled=True) is True
    assert env_a.is_plugin_enabled("plug_noisy", global_enabled=True) is False
    assert env_a.is_plugin_enabled("plug_search", global_enabled=False) is False
    assert env_b.is_plugin_enabled("plug_search", global_enabled=True) is True
    assert env_b.is_plugin_enabled("plug_other", global_enabled=True) is False

    # Copy a source skill into agent_alpha only
    src_skill = tmp_path / "builtin_sample"
    src_skill.mkdir()
    (src_skill / "SKILL.md").write_text("---\nname: sample-check\ndescription: 示例\n---\n内容A\n", encoding="utf-8")
    copied = env_a.install_private_skill_copy("sample-check", src_skill)
    assert copied["name"] == "sample-check"
    assert [s["name"] for s in env_a.list_private_skills()] == ["sample-check"]
    assert env_b.list_private_skills() == []

    # Install a zip skill package into agent_beta only
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("zip-skill/SKILL.md", "---\nname: zip-skill\ndescription: 压缩包技能\n---\n# Zip\n")
    installed = env_b.install_private_skill_archive(buf.getvalue())
    assert installed["name"] == "zip-skill"
    assert [s["name"] for s in env_b.list_private_skills()] == ["zip-skill"]
    assert [s["name"] for s in env_a.list_private_skills()] == ["sample-check"]

    # Reject path traversal zip
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("../evil/SKILL.md", "---\nname: evil\n---\n")
    try:
        env_b.install_private_skill_archive(bad_buf.getvalue())
        raise AssertionError("expected ValueError for path traversal")
    except ValueError:
        pass


def test_agent_tool_skills_filters_disabled_skills(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace
    from backend.agent_tool_skills import list_skills, view_skill
    from backend.agent_tool_schemas import ListSkillsArgs, ViewSkillArgs

    skills_root = tmp_path / ".storyide" / "skills"
    (skills_root / "alpha-skill").mkdir(parents=True)
    (skills_root / "alpha-skill" / "SKILL.md").write_text(
        "---\nname: alpha-skill\ndescription: Alpha\n---\n# Alpha\n",
        encoding="utf-8",
    )
    (skills_root / "beta-skill").mkdir(parents=True)
    (skills_root / "beta-skill" / "SKILL.md").write_text(
        "---\nname: beta-skill\ndescription: Beta\n---\n# Beta\n",
        encoding="utf-8",
    )

    monkeypatch.setattr("backend.agent_tool_skills.workspace_root", lambda _ctx: tmp_path)
    monkeypatch.setattr("backend.agent_tool_skills.project_skill_material_hidden", lambda _ctx: False)
    ctx_disabled = SimpleNamespace(
        project_id="proj-1",
        deployable_tool_names=None,
        context_snapshot={"_agent_skills_mode": "all", "_agent_disabled_skills": ["beta-skill"]},
    )
    listed = list_skills(ctx_disabled, ListSkillsArgs(limit=50))
    names = [item["name"] for item in listed["skills"]]
    assert "alpha-skill" in names
    assert "beta-skill" not in names

    assert view_skill(ctx_disabled, ViewSkillArgs(name="alpha-skill"))["name"] == "alpha-skill"
    try:
        view_skill(ctx_disabled, ViewSkillArgs(name="beta-skill"))
        raise AssertionError("expected disabled skill to be unavailable")
    except Exception:
        pass

    ctx_selected = SimpleNamespace(
        project_id="proj-1",
        deployable_tool_names=None,
        context_snapshot={"_agent_skills_mode": "selected", "_agent_enabled_skills": ["beta-skill"]},
    )
    listed_sel = list_skills(ctx_selected, ListSkillsArgs(limit=50))
    names_sel = [item["name"] for item in listed_sel["skills"]]
    assert "beta-skill" in names_sel
    assert "alpha-skill" not in names_sel
