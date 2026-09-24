"""Release-gate contracts for the Agent authorization runtime.

0.6.0 P10：跑这些回合的引擎是 `CoreHarness`（Python core），授权判定仍然只有
`decide_tool_authorization` + `AgentToolRegistry` 那一座网关：三种模式各自「谁需要作者批、
谁直接落库、命令工具什么时候露面」都从这里出去，换引擎不许换语义。
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import replace
from pathlib import Path

from pydantic import BaseModel
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from backend import main  # noqa: E402
from backend.agent_runtime.runner import CoreHarness  # noqa: E402
from backend.agent_service import AgentService  # noqa: E402
from backend.agent_store import AgentStore  # noqa: E402
from backend.agent_tools import (  # noqa: E402
    AgentToolContext,
    AgentToolRegistry,
    ToolDefinition,
    build_story_tool_registry,
)
from backend.agent_authorization import decide_tool_authorization  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from core_script import core_script  # noqa: E402


class _MutationArgs(BaseModel):
    value: str = "approved"


class _Events:
    """宿主面的 `on_event` 是被 await 的：这一格收序就是作者时间线的顺序。"""

    def __init__(self) -> None:
        self.events: list[object] = []

    async def __call__(self, event) -> None:
        self.events.append(event)

    def types(self) -> list[str]:
        return [str(event.type) for event in self.events]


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

    visible = {tool.name for tool in registry.visible_definitions()}
    assert "run_bash" not in visible, "不带会话上下文时，命令工具永远不露面"
    assert "run_bash" in {tool.name for tool in registry.visible_definitions(context)}
    assert "run_bash" not in {
        tool.name for tool in registry.visible_definitions(replace(context, authorization_mode="auto"))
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
    harness = CoreHarness(
        registry,
        stream_fn=core_script(call_tools=["mutate_story"], output_text="已完成。"),
    )

    async def collect():
        events = _Events()
        result = await harness.run(prompt="执行变更", context=context, on_event=events)
        return result, events

    result, events = _run(collect())

    assert result.pending is None, "预授权模式不许把这笔写折成一次等作者的审批"
    assert calls == ["approved"]
    assert events.types().count("tool_finished") == 1, events.types()
    assert result.output == "已完成。"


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
    definition = registry.visible_definitions()[0]

    # `invoke_tool_neutral` 是本构建唯一的一段工具网关：授权判定、args 指纹、operation 记账、
    # 批准即提交都在这里，换引擎不动这一格，所以「auto 模式直接落库」必须仍然从它身上验。
    result = _run(
        registry.invoke_tool_neutral(
            definition.name,
            context,
            "call-auto-canon",
            {
                "action": "create",
                "kind": "character",
                "name": "授权人物",
                "commit_message": "创建授权人物",
            },
        )
    )

    assert definition.name == "stage_entity_change"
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


def _approved_mutation_registry(calls: list[str]) -> AgentToolRegistry:
    async def mutate(_context: AgentToolContext, args: _MutationArgs):
        calls.append(args.value)
        return {"applied": True, "value": args.value}

    return AgentToolRegistry(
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


def _core_service(tmp_path, *, registry: AgentToolRegistry) -> AgentService:
    """新会话默认绑 core，所以「过服务面」的用例必须给 core 一条脚本流。

    注意引擎**不能**靠「只传哪一个工厂」来选：判据只看库里的会话状态（P09 的
    `decide_engine`），工厂缺了就是显式 `engine_blocked`，不会退回旧引擎。要让某个用例
    真的跑旧引擎，就得先给它造出未迁移的旧状态 —— 那正是
    `tests/agent_runtime/test_core_service_flow.py` 里两组对照用例做的事。
    """
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    return AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(
            call_tools=["mutate_story"], output_text="已完成。"
        ),
        registry_factory=lambda: registry,
        heartbeat_interval=0.02,
    )


def test_auto_mode_does_not_create_a_waiting_review_interaction(tmp_path):
    calls: list[str] = []
    service = _core_service(tmp_path, registry=_approved_mutation_registry(calls))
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
        raise AssertionError(f"Agent did not finish: {submission}")

    current = _run(submit_and_wait())

    assert current["status"] == "succeeded", current
    assert current["pending_interaction"] is None
    assert calls == ["approved"]


def test_full_mode_does_not_create_a_waiting_review_interaction(tmp_path):
    calls: list[str] = []
    service = _core_service(tmp_path, registry=_approved_mutation_registry(calls))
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
