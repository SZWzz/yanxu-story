"""Release-gate contracts for the Agent authorization runtime."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from types import SimpleNamespace

from pydantic import BaseModel
from pydantic_ai.models.test import TestModel
from fastapi.testclient import TestClient

from backend import main
from backend.agent_harness import AgentHarness
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolContext, AgentToolRegistry, ToolDefinition, build_story_tool_registry
from backend.agent_authorization import decide_tool_authorization
from backend.story_state import StoryStateStore


class _MutationArgs(BaseModel):
    value: str = "approved"


def _run(coro):
    return asyncio.run(coro)


def test_authorization_modes_have_server_owned_tool_decisions():
    read = ToolDefinition(
        name="read_story",
        description="read",
        args_model=_MutationArgs,
        category="story.read",
        access="read",
        handler=lambda _ctx, _args: {"ok": True},
    )
    mutation = ToolDefinition(
        name="mutate_story",
        description="mutate",
        args_model=_MutationArgs,
        category="story.propose",
        access="mutate",
        requires_approval=True,
        risk_level="medium",
        handler=lambda _ctx, _args: {"ok": True},
    )
    command = ToolDefinition(
        name="run_bash",
        description="command",
        args_model=_MutationArgs,
        category="workspace.command",
        access="mutate",
        requires_approval=True,
        risk_level="high",
        handler=lambda _ctx, _args: {"ok": True},
    )

    assert decide_tool_authorization(read, "ask").allowed is True
    assert decide_tool_authorization(mutation, "ask").requires_user_approval is True
    assert decide_tool_authorization(mutation, "auto").allowed is True
    assert decide_tool_authorization(command, "auto").requires_user_approval is True
    assert decide_tool_authorization(command, "full").allowed is True


def test_full_mode_exposes_only_the_hardened_command_tool(tmp_path):
    registry = build_story_tool_registry()
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode="full",
    )

    assert "run_bash" not in {tool.name for tool in registry.model_tools()}
    assert "run_bash" in {tool.name for tool in registry.model_tools(context)}
    assert "run_bash" not in {
        tool.name for tool in registry.model_tools(replace(context, authorization_mode="auto"))
    }


def test_author_mode_executes_approved_mutation_without_review_interaction(tmp_path):
    calls: list[str] = []

    async def mutate(_context: AgentToolContext, args: _MutationArgs):
        calls.append(args.value)
        return {"applied": True, "value": args.value}

    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="mutate_story",
                description="Make one author-scoped mutation.",
                args_model=_MutationArgs,
                category="story.propose",
                access="mutate",
                requires_approval=True,
                handler=mutate,
            )
        ]
    )
    store = StoryStateStore(tmp_path, project_id="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        authorization_mode="auto",
    )
    harness = AgentHarness(
        registry,
        model_factory=lambda _request: TestModel(
            call_tools=["mutate_story"],
            custom_output_text="已完成。",
        ),
    )

    async def collect():
        events = []
        result = await harness.run(prompt="执行变更", context=context, on_event=events.append)
        return result, events

    result, events = _run(collect())

    assert result.deferred is None
    assert calls == ["approved"]
    assert any(event.type == "tool_finished" for event in events)


def test_auto_mode_commits_typed_canon_change_without_review_interaction(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    agent_store = AgentStore(story_store)
    session = agent_store.create_session(authorization_mode="auto")
    turn = agent_store.create_turn(session["id"], request_id="auto-canon", prompt="创建人物")
    attempt = agent_store.claim_attempt(turn["current_attempt_id"], worker_id="test-worker")
    assert attempt is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story_store,
        notes_root=tmp_path,
        operation_journal=agent_store,
        authorization_mode="auto",
    )
    registry = AgentToolRegistry([build_story_tool_registry().get("stage_entity_change")])
    tool = registry.model_tools()[0]

    result = _run(
        tool.function(
            SimpleNamespace(deps=context, tool_call_id="call-auto-canon"),
            action="create",
            kind="character",
            name="授权人物",
            commit_message="创建授权人物",
        )
    )

    assert result["status"] == "committed"
    assert story_store.list_entities(status=None)[0]["name"] == "授权人物"
    assert story_store.list_proposals(status="pending") == []
    assert story_store.list_commits()[0]["author"] == "agent-authorized"


def test_session_authorization_mode_is_project_scoped_and_persisted(tmp_path):
    alpha = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    beta = AgentStore(StoryStateStore(tmp_path, project_id="beta"))

    session = alpha.create_session(authorization_mode="auto")

    assert session["authorization_mode"] == "auto"
    assert alpha.get_session(session["id"])["authorization_mode"] == "auto"
    assert beta.get_session(session["id"]) is None


def test_auto_mode_does_not_create_a_waiting_review_interaction(tmp_path):
    calls: list[str] = []

    async def mutate(_context: AgentToolContext, args: _MutationArgs):
        calls.append(args.value)
        return {"applied": True, "value": args.value}

    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="mutate_story",
                description="Make one author-scoped mutation.",
                args_model=_MutationArgs,
                category="story.propose",
                access="mutate",
                requires_approval=True,
                handler=mutate,
            )
        ]
    )
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        model_factory=lambda _request: TestModel(
            call_tools=["mutate_story"],
            custom_output_text="已完成。",
        ),
        registry_factory=lambda: registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="auto")

    async def submit_and_wait():
        submission = await service.submit_message(
            "alpha", session["id"], request_id="auto-mode", content="执行变更"
        )
        for _ in range(200):
            current = service.timeline("alpha", session["id"])["turns"][0]
            if current["status"] in {"succeeded", "waiting_user", "failed"}:
                return current
            await asyncio.sleep(0.01)
        raise AssertionError("Agent did not finish")

    current = _run(submit_and_wait())

    assert current["status"] == "succeeded", current
    assert current["pending_interaction"] is None
    assert calls == ["approved"]


def test_full_mode_does_not_create_a_waiting_review_interaction(tmp_path):
    calls: list[str] = []

    async def mutate(_context: AgentToolContext, args: _MutationArgs):
        calls.append(args.value)
        return {"applied": True, "value": args.value}

    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="mutate_story",
                description="Make one author-scoped mutation.",
                args_model=_MutationArgs,
                category="story.propose",
                access="mutate",
                requires_approval=True,
                handler=mutate,
            )
        ]
    )
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        model_factory=lambda _request: TestModel(
            call_tools=["mutate_story"],
            custom_output_text="已完成。",
        ),
        registry_factory=lambda: registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="full")

    async def submit_and_wait():
        await service.submit_message(
            "alpha", session["id"], request_id="full-mode", content="执行变更"
        )
        for _ in range(200):
            current = service.timeline("alpha", session["id"])["turns"][0]
            if current["status"] in {"succeeded", "waiting_user", "failed"}:
                return current
            await asyncio.sleep(0.01)
        raise AssertionError("Agent did not finish")

    current = _run(submit_and_wait())

    assert current["status"] == "succeeded", current
    assert current["pending_interaction"] is None
    assert calls == ["approved"]


def test_authorization_mode_api_is_session_scoped(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = "authorization-api"
    project = client.post(
        "/api/story/projects",
        json={"project_id": project_id, "name": "Authorization API"},
    )
    assert project.status_code == 200

    created = client.post(
        "/api/agent/sessions",
        params={"project_id": project_id},
        json={"authorization_mode": "auto"},
    )
    assert created.status_code == 200
    session = created.json()
    assert session["authorization_mode"] == "auto"

    changed = client.patch(
        f"/api/agent/sessions/{session['id']}/authorization",
        params={"project_id": project_id},
        json={"authorization_mode": "full"},
    )
    assert changed.status_code == 200
    assert changed.json()["authorization_mode"] == "full"

    loaded = client.get(
        f"/api/agent/sessions/{session['id']}",
        params={"project_id": project_id},
    )
    assert loaded.status_code == 200
    assert loaded.json()["session"]["authorization_mode"] == "full"
