"""Exercise real dispatch and project-specific overlays with local scripted model streams."""
import json
from pathlib import Path

import pytest

from backend.agent_environment import AgentEnvironment, build_agent_runtime_overlay
from backend.agent_experts import EXPERTS
from tests.agent_runtime.test_expert_profiles import _env, _request, _run
from test_agent_creative_team import service_run
from test_agent_expert_dispatch import AGENT, TASK, consult

ROOT = Path(__file__).resolve().parents[1]


def _binding(root, agent_id, names, **policy):
    env = AgentEnvironment(root, agent_id)
    env.root.mkdir(parents=True, exist_ok=True)
    env.extensions_path.write_text(json.dumps({"expert_skills": names, **policy}), encoding="utf-8")
    return env


def _method(name):
    text = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
    return text.split("\n---\n", 1)[1].split("[来源与改编]")[0].strip()


@pytest.mark.parametrize("kind", sorted(EXPERTS))
def test_real_child_gets_only_its_own_bundled_method(tmp_path, kind):
    runner, service, scripts, chapter, _ = _env(tmp_path)
    name = kind.replace("_", "-")
    shadow = runner.notes_root / ".storyide" / "skills" / name
    shadow.mkdir(parents=True)
    (shadow / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: 本地同名\n---\n让读者预知结局", encoding="utf-8",
    )

    async def run():
        try:
            args = _request(kind, tools=["read_chapter"], material_refs=[chapter])
            start = await runner.start(args)
            row = runner.journal.get_child_run(start["child_run_id"])
            await service._run_one_child_run("alpha", runner.journal, row)
            assert runner.journal.get_child_run(row["child_run_id"])["status"] == "succeeded"
            assert len(scripts) == 1
            prompt = str(scripts[0].calls[0]).replace("\\n", "\n")
            assert _method(name) in prompt
            assert all(_method(other.replace("_", "-")) not in prompt for other in EXPERTS if other != kind)
            assert "让读者预知结局" not in prompt and "references/provenance.md" not in prompt
            assert EXPERTS[kind]["skill"] == name
            assert set(row["tools"]) == {"read_chapter"}
        finally:
            await service.shutdown()
    _run(run())


def test_broken_bundled_method_cannot_run_or_spend(tmp_path, monkeypatch):
    runner, service, scripts, chapter, _ = _env(tmp_path)

    async def run():
        try:
            result = await runner.start(_request(material_refs=[chapter]))
            row = runner.journal.get_child_run(result["child_run_id"])
            monkeypatch.setenv("STORYIDE_RESOURCE_ROOT", str(tmp_path / "missing"))
            await service._run_one_child_run("alpha", runner.journal, row)
            final = runner.journal.get_child_run(row["child_run_id"])
            assert final["status"] == "failed" and final["error_code"] == "child-expert-skill-unavailable"
            assert not any(s.calls for s in scripts)
            assert runner.journal.child_charged_requests(row["child_run_id"]) == 0
        finally:
            await service.shutdown()
    _run(run())


def test_custom_binding_uses_only_selected_methods_and_enforces_policy(tmp_path):
    env = _binding(tmp_path, "winter", ["expert-style", "expert-reader"])
    overlay = build_agent_runtime_overlay(env)
    assert _method("expert-style") in overlay and _method("expert-reader") in overlay
    assert _method("expert-character") not in overlay
    assert _method("expert-style") not in build_agent_runtime_overlay(AgentEnvironment(tmp_path, "other"))
    _binding(tmp_path, "winter", ["expert-style"], disabled_skills=["expert-style"])
    assert _method("expert-style") not in build_agent_runtime_overlay(env)


@pytest.mark.parametrize("route", ["auto", "selected", "main"])
def test_custom_agent_keeps_pinned_skill_in_its_own_context_only(tmp_path, route):
    _binding(tmp_path, "winter", ["expert-character"])
    if route == "auto":
        turn, rows, scripts = consult(tmp_path)
    else:
        turn, rows, scripts = service_run(
            tmp_path, {"mode": "selected", "custom_agent_ids": ["winter"]} if route == "selected" else {},
            text=TASK, agents=[AGENT], chapter=True,
            session_context={"scope": "author", "custom_agent_id": "winter"} if route == "main" else None,
        )
    assert turn["status"] == "succeeded", turn.get("error_message")
    assert len(rows) == (0 if route == "main" else 1)
    prompts = [str(script.calls[0]).replace("\\n", "\n") for script in scripts]
    own = 0 if route == "main" else 1
    assert prompts[own].count(_method("expert-character")) == 1
    assert all(_method("expert-character") not in text for i, text in enumerate(prompts) if i != own)
    if route == "auto":
        assert "人物心理专家" in prompts[0].split("<available-custom-agents>")[1].split("</available-custom-agents>")[0]


def test_disabled_expert_cannot_be_invited_even_by_explicit_tool_call(tmp_path):
    _binding(tmp_path, "default", [], disabled_skills=["expert-character"])
    turn, rows, scripts = consult(tmp_path, expert={"subagent_type": "expert_character"})
    assert not rows and turn["status"] == "succeeded"
    assert "expert_character" not in str(scripts[0].calls[0])
    assert "expert_plot" in str(scripts[0].calls[0])


def test_turn_skill_picker_respects_live_agent_policy_and_rejects_stale_selection(tmp_path):
    from backend.agent_store import AgentConflict
    from core_script import core_script
    from test_skill_readiness_agent_service import _service

    service, _, scope = _service(tmp_path, core_script())
    sid, notes = scope["session"]["id"], scope["notes_root"]
    try:
        def catalog():
            return {
                item["name"]: item for item in service.list_project_skills("sr20", sid)["items"]
            }
        seen = catalog()["expert-reader"]
        _binding(notes, "default", [], skills_mode="selected", enabled_skills=["expert-style"])
        assert set(catalog()) == {"expert-style"}
        with pytest.raises(AgentConflict):
            service._resolve_selected_skill_material("sr20", sid, context={}, selections=[seen])
    finally:
        _run(service.shutdown())


def test_disabled_reader_is_absent_even_from_dispatch_examples(tmp_path):
    _binding(tmp_path, "default", [], disabled_skills=["expert-reader"])
    turn, _, scripts = service_run(tmp_path, {"mode": "auto"}, text=TASK)
    assert turn["status"] == "succeeded"
    assert "expert_reader" not in str(scripts[0].calls[0])


def test_queued_expert_cannot_keep_a_revoked_method(tmp_path):
    runner, service, scripts, chapter, _ = _env(tmp_path)

    async def run():
        try:
            result = await runner.start(_request(material_refs=[chapter]))
            row = runner.journal.get_child_run(result["child_run_id"])
            _binding(runner.notes_root, "default", [], disabled_skills=["expert-character"])
            await service._run_one_child_run("alpha", runner.journal, row)
            final = runner.journal.get_child_run(row["child_run_id"])
            assert final["status"] == "failed" and final["error_code"] == "child-expert-skill-unavailable"
            assert not any(s.calls for s in scripts)
        finally:
            await service.shutdown()
    _run(run())


@pytest.mark.parametrize("shadow", [False, True])
def test_picker_and_pin_together_respect_separate_workspace_and_do_not_duplicate(tmp_path, shadow):
    from backend.agent_simulations import SimulationStore
    from core_script import core_script
    from test_skill_readiness_agent_service import _service, _submit_and_wait, _system_prompt

    script = core_script(output_text="不用反复说‘就是’。")
    service, story, scope = _service(tmp_path, script)
    db = SimulationStore(story.state_dir / "simulations.sqlite3")
    try:
        db.create_agent(project_id="sr20", **AGENT)
    finally:
        db.close()
    _binding(scope["notes_root"], "winter", ["expert-style", "expert-world"])
    if shadow:
        folder = tmp_path / "workspace/.storyide/skills/expert-style"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(
            "---\nname: expert-style\ndescription: 对照文字\n---\n项目作者自己的改稿方法", encoding="utf-8",
        )
    chapter = scope["chapter"]["id"]
    sid = service.create_session("sr20", chapter_id=chapter, context={"custom_agent_id": "winter"})["id"]
    selected = next(s for s in service.list_project_skills("sr20", sid)["items"] if s["name"] == "expert-style")

    async def run():
        try:
            turn, _ = await _submit_and_wait(
                service, sid, request_id="review", prompt="听听这里的说话口气", chapter_id=chapter,
                skills=[{"name": "expert-style", "fingerprint": selected["fingerprint"]}],
            )
            assert turn["status"] == "succeeded"
            prompt = _system_prompt(script.calls[0])
            assert prompt.count(_method("expert-world")) == 1
            assert prompt.count(_method("expert-style")) == (0 if shadow else 1)
            assert ("项目作者自己的改稿方法" in prompt) is shadow
        finally:
            await service.shutdown()
    _run(run())


def test_manual_prose_picker_uses_principal_switches_and_rechecks_them(tmp_path):
    from core_script import core_script
    from test_skill_readiness_agent_service import _service

    service, _, scope = _service(tmp_path, core_script())
    sid, notes = scope["session"]["id"], scope["notes_root"]
    try:
        def reviewers():
            return service.list_project_skills("sr20", sid, query="expert-")["prose_reviewers"]

        assert reviewers() == ["expert_deai", "expert_style_consistency"]
        _binding(notes, "default", [], skills_mode="selected", enabled_skills=["expert-style-consistency"])
        assert reviewers() == ["expert_style_consistency"]
    finally:
        _run(service.shutdown())

    _binding(tmp_path, "default", [], disabled_skills=["expert-deai"])
    turn, rows, scripts = service_run(tmp_path, {"mode": "selected", "subagent_types": ["expert_deai"]},
                                      chapter=True, text="只检查这段。")
    assert not rows and not any(s.calls for s in scripts)
    assert "停用" in turn["context"]["creative_team_result"]["note"]
