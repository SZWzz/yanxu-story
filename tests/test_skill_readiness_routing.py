from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from backend.agent_tool_schemas import ListSkillsArgs, ViewSkillArgs
from backend.agent_tool_skills import list_skills, view_skill
from backend.agent_tools import build_story_tool_registry


def test_builtin_skill_readiness_uses_deployment_not_current_batch(tmp_path: Path):
    """A writing guide stays loadable when only its read dependencies are deployable."""

    from backend.agent_skills import SkillRuntime
    from backend.agent_tool_contracts import AgentToolContext
    from backend.story_state import StoryStateStore

    registry = build_story_tool_registry()
    deployed = frozenset(
        definition.name
        for definition in registry.visible_definitions()
        if definition.name not in {"write_chapter", "manage_chapter"}
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        workspace_root=tmp_path,
        # This is the first model batch; it intentionally does not declare the
        # chapter readers that will be needed after the skill has been loaded.
        available_tool_names=frozenset(
            {"list_skills", "view_skill", "request_tool_capabilities", "ask_user_question"}
        ),
        deployable_tool_names=deployed,
        context_snapshot={"scope": "author"},
    )

    result = list_skills(context, ListSkillsArgs(query="humanized-chinese-prose"))
    skill = next(item for item in result["skills"] if item["name"] == "humanized-chinese-prose")
    body = view_skill(context, ViewSkillArgs(name=skill["name"]))

    assert "read_chapter" in skill["requires_tools"]
    assert "write_chapter" not in skill["requires_tools"]
    assert body["missing_required_tools"] == []
    assert "preserve" in body["content"].lower()
    assert SkillRuntime(tmp_path, deployable_tools=deployed).view_skill(
        "humanized-chinese-prose", "references/anti-ai-patterns-zh.md"
    )["kind"] == "resource"


def test_missing_deployment_snapshot_never_means_all_registered_tools(tmp_path: Path):
    from backend.agent_skills import SkillRuntime

    catalog = SkillRuntime(tmp_path, deployable_tools=None).list_skills()
    skipped = {item["name"]: item["reason"] for item in catalog["skipped"]}

    assert skipped.get("humanized-chinese-prose") == "deployment_availability_unknown"


def test_python_cache_directories_are_not_reported_as_invalid_skills(tmp_path: Path):
    from backend.agent_skills import SkillRuntime

    cache = tmp_path / ".storyide" / "skills" / "__pycache__"
    cache.mkdir(parents=True)
    (cache / "ignored.cpython-312.pyc").write_bytes(b"cache")

    catalog = SkillRuntime(tmp_path, deployable_tools=set()).list_skills()

    assert "__pycache__" not in {item["name"] for item in catalog["skipped"]}


def test_deployment_disabled_skill_dependency_stays_unavailable(tmp_path: Path):
    from backend.agent_skills import SkillRuntime

    runtime = SkillRuntime(tmp_path, deployable_tools={"get_current_context"})
    catalog = runtime.list_skills()
    skipped = {item["name"]: item["reason"] for item in catalog["skipped"]}

    assert skipped.get("humanized-chinese-prose") == "required_tool_unavailable"


def test_authorization_guidance_tracks_policy_for_new_high_risk_variants():
    from pydantic import BaseModel

    from backend.agent_authorization import authorization_mode_guidance
    from backend.agent_tool_contracts import ToolDefinition

    class Args(BaseModel):
        pass

    high_risk_variant = ToolDefinition(
        name="inspect_sensitive_export",
        description="fixture high-risk operation",
        args_model=Args,
        category="fixture.sensitive",
        access="mutate",
        handler=lambda _ctx, _args: None,
        requires_approval=True,
        risk_level="high",
    )
    concrete_author_action = ToolDefinition(
        name="adopt_fixture_change",
        description="fixture author-confirmed operation",
        args_model=Args,
        category="fixture.author_action",
        access="author_action",
        handler=lambda _ctx, _args: None,
        requires_approval=True,
    )

    guidance = authorization_mode_guidance(
        (high_risk_variant, concrete_author_action), "auto"
    )

    assert "inspect_sensitive_export" in guidance
    assert "High-risk tools require approval" in guidance
    assert "adopt_fixture_change" in guidance
    assert "concrete, current author confirmation" in guidance
    assert "second review" in guidance


def test_host_exposure_keeps_deployment_tools_separate_from_declared_batch(tmp_path: Path):
    import asyncio

    from backend.agent_core.types import Model
    from backend.agent_runtime.runner import CoreHarness
    from backend.agent_store import AgentStore
    from backend.agent_tool_contracts import AgentToolContext
    from backend.story_state import StoryStateStore

    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    journal = AgentStore(store)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="sr02", prompt="读取第三章")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="sr02-worker")
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode="auto",
        operation_journal=journal,
        defer_unapproved=True,
    )
    harness = CoreHarness(
        build_story_tool_registry(),
        stream_fn=None,
        model=Model(id="fixture", provider="test", context_window=32_768, max_output_tokens=2_048),
        routing_mode="routed",
    )

    exposed, tools, _manifest = asyncio.run(harness._prepare_exposure(context, "读取第三章"))

    declared = {tool.name for tool in tools}
    assert exposed.deployable_tool_names
    assert declared < set(exposed.deployable_tool_names)
    assert {"read_chapter", "write_chapter"} <= set(exposed.deployable_tool_names)
    assert "write_chapter" not in declared

