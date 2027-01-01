"""Release-gate contracts for the Agent authorization runtime.

0.6.0 P10：跑这些回合的引擎是 `CoreHarness`（Python core），授权判定仍然只有
`decide_tool_authorization` + `AgentToolRegistry` 那一座网关：三种模式各自「谁需要作者批、
谁直接落库、命令工具什么时候露面」都从这里出去，换引擎不许换语义。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest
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
from backend.agent_tool_outcomes import ToolDeferred  # noqa: E402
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


def test_author_action_never_derives_its_approval_from_the_route():
    """TA01: adopting stored proposals is a canon write; the route only
    decides that the tool is reachable. The gateway then requires either a
    persisted author decision or the turn's server-recorded confirmation."""

    action = ToolDefinition(
        name="apply_story_proposals",
        description="apply selected canonical proposals",
        args_model=_MutationArgs,
        category="story.material",
        access="author_action",
        requires_approval=True,
        handler=lambda _ctx, _args: {"ok": True},
    )

    for mode in ("ask", "auto", "full"):
        decision = decide_tool_authorization(action, mode)
        assert decision.allowed is True
        assert decision.requires_user_approval is True
        assert decision.reason == "author_confirmation_required"


def test_routing_profile_and_rule_ids_do_not_approve_material_staging(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")

    class _Journal:
        def find_applied_operation(self, **_kwargs):
            return None

        def get_operation(self, _operation_id):
            return None

        def create_operation(self, **_kwargs):
            raise AssertionError("routing metadata bypassed the required approval")

    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=story_store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode="ask",
        operation_journal=_Journal(),
        defer_unapproved=True,
        context_snapshot={
            "tool_exposure_manifest": {
                "project_id": "alpha",
                "session_id": "session-1",
                "turn_id": "turn-1",
                "profile_ids": ["materials_propose", "materials_apply"],
                "rule_ids": ["materials.apply.v1"],
                "intent_phases": ["propose", "apply"],
                "selected_tool_names": ["stage_material_change", "apply_story_proposals"],
            }
        },
    )
    stage = ToolDefinition(
        name="stage_material_change",
        description="stage a material proposal",
        args_model=_MutationArgs,
        category="story.material",
        access="propose",
        requires_approval=True,
        handler=lambda _ctx, _args: {"ok": True},
    )
    registry = AgentToolRegistry([stage])

    with pytest.raises(ToolDeferred):
        _run(registry.invoke_tool_neutral("stage_material_change", context, "call-1", {}))


@pytest.mark.parametrize("routing_mode", ["off", "shadow", "routed"])
@pytest.mark.parametrize("strategy", ["off", "rules_only", "rules_first", "decision_first"])
@pytest.mark.parametrize("authorization_mode", ["ask", "auto", "full"])
def test_routing_metadata_does_not_override_session_authorization_for_mutations(
    tmp_path, routing_mode, strategy, authorization_mode,
):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story_store)
    session = journal.create_session(authorization_mode=authorization_mode)
    turn = journal.create_turn(session["id"], request_id="routing-auth", prompt="执行变更")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="routing-worker")
    assert attempt is not None
    invoked = []

    async def mutate(_context, _args):
        invoked.append(True)
        return {"ok": True}

    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story_store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode=authorization_mode,
        operation_journal=journal,
        defer_unapproved=True,
        context_snapshot={
            "tool_exposure_manifest": {
                "project_id": "alpha",
                "session_id": session["id"],
                "turn_id": turn["id"],
                "routing_mode": routing_mode,
                "routing_strategy": strategy,
                "profile_ids": ["materials_propose"],
                "rule_ids": ["materials.propose.v1"],
                "intent_phases": ["propose"],
                "selected_tool_names": ["mutate_story"],
            }
        },
    )
    mutation = ToolDefinition(
        name="mutate_story",
        description="Make one author-scoped mutation.",
        args_model=_MutationArgs,
        category="story.propose",
        access="mutate",
        requires_approval=True,
        risk_level="medium",
        handler=mutate,
    )
    registry = AgentToolRegistry([mutation])

    if authorization_mode == "ask":
        with pytest.raises(ToolDeferred):
            _run(registry.invoke_tool_neutral("mutate_story", context, "call-1", {}))
        assert invoked == []
        assert journal.list_operations(turn["id"]) == []
    else:
        assert _run(registry.invoke_tool_neutral("mutate_story", context, "call-1", {})) == {"ok": True}
        assert invoked == [True]
        assert journal.list_operations(turn["id"])[0]["status"] == "applied"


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

    # `auto` 授权允许 Agent 生成候选，但资料正典仍须由作者在候选审阅中明确提交。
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
    assert result["status"] == "pending"
    assert story_store.list_entities(status=None) == []
    assert len(story_store.list_proposals(status="pending")) == 1
    assert story_store.list_commits() == []


def test_session_authorization_mode_is_project_scoped_and_persisted(tmp_path):
    alpha = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    beta = AgentStore(StoryStateStore(tmp_path, project_id="beta"))

    session = alpha.create_session(authorization_mode="auto")

    assert session["authorization_mode"] == "auto"
    assert alpha.get_session(session["id"])["authorization_mode"] == "auto"
    assert beta.get_session(session["id"]) is None


def _approved_mutation_registry(calls: list[str]) -> AgentToolRegistry:
    def fingerprint(values: list[str]) -> str:
        return hashlib.sha256(json.dumps(values).encode("utf-8")).hexdigest()

    def preview(_context: AgentToolContext, args: _MutationArgs):
        return {
            "operation": "mutate_story", "target": "fixture.calls",
            "before_hash": fingerprint(calls), "after_hash": fingerprint([*calls, args.value]),
        }

    async def mutate(_context: AgentToolContext, args: _MutationArgs):
        calls.append(args.value)
        return {"applied": True, "value": calls[-1], "after_hash": fingerprint(calls)}

    return AgentToolRegistry(
        [
            ToolDefinition(
                name="mutate_story",
                description="Make one author-scoped mutation.",
                args_model=_MutationArgs,
                category="story.propose",
                access="mutate",
                requires_approval=True,
                side_effects=("canon_write",),
                preview=preview,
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


@pytest.mark.parametrize("selected", [False, True])
def test_agent_preparation_never_borrows_another_vaults_team_or_custom_agent(tmp_path, monkeypatch, selected):
    from types import SimpleNamespace
    from backend import agent_simulations

    other = tmp_path / "other"
    foreign = agent_simulations.SimulationStore(other / ".storyide" / "simulations.sqlite3")
    foreign.create_agent(project_id="alpha", agent_id="editor", name="其他作品的编辑")
    ambient = SimpleNamespace(config={"storage": {"notes_dir": str(other)}}, simulation_store=foreign)
    monkeypatch.setattr(agent_simulations, "current_runtime", lambda: ambient)
    monkeypatch.setattr("backend.licensing_gate.capability_denied", lambda *_a, **_kw: False)
    calls = []
    local = tmp_path / "local"
    service = _core_service(local, registry=_approved_mutation_registry(calls))
    session = service.create_session("alpha", context={"custom_agent_id": "editor"} if selected else {})
    observed = []
    prepare = service._prepare_claimed_run

    def capture(**kwargs):
        prepared = prepare(**kwargs)
        observed.extend(prepared[3].context_snapshot.get("_available_custom_agents") or [])
        return prepared

    monkeypatch.setattr(service, "_prepare_claimed_run", capture)

    async def exercise():
        try:
            submitted = await service.submit_message("alpha", session["id"], request_id="local", content="执行变更")
            await asyncio.wait_for(service._tasks["alpha", submitted.turn["id"]], timeout=5)
            return service._store("alpha").get_turn(submitted.turn["id"])
        finally:
            await service.shutdown()

    try:
        turn = _run(exercise())
        if selected:
            assert turn["status"] == "failed" and turn["error_code"] == "custom_agent_unavailable"
            assert not calls
        else:
            assert turn["status"] == "succeeded"
        assert not observed
        assert not (local / ".storyide" / "simulations.sqlite3").exists()
    finally:
        foreign.close()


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
    operation, = service._store("alpha").list_operations(current["id"])
    assert operation["status"] == "applied"
    assert operation["result"]["after_hash"] == operation["preview"]["after_hash"]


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
    operation, = service._store("alpha").list_operations(current["id"])
    assert operation["status"] == "applied"
    assert operation["result"]["after_hash"] == operation["preview"]["after_hash"]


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
