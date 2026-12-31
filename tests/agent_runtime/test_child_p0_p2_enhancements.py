"""Focused tests for P0-P2 subagent (child run) enhancements.

Covers:
- P0-1: real-time ephemeral `child_progress` SSE push, `public_turn` [:12], `public_child_run` additive fields
- P1-1: `model_tier="fast"` reasoning downgrade without breaking inherit
- P1-2: `role` + `custom_agent_id` bridge (persona overlay, model profile inheritance, unavailable refusal, boundary)
- P1-3: `staged-collaboration` concurrent `target_scope` isolation, `propose`-phase routing, `_drive_child_runs` >4 batches
- P2-1: `continue_child_run` RB01 archive reuse, scoping/session/terminal/immutability/max_depth=1 guards
- P2-2: budget grant settlement resilience (no stuck outstanding_reserved when typed settler raises)
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from backend.agent_child_policy import (
    CHILD_PROFILE_READONLY,
    CHILD_PROFILE_STAGED,
    CONTINUE_CHILD_TOOL,
    DELEGATION_TOOLS,
    plan_child_delegation,
)
from backend.agent_child_runner import ReadonlyChildRunner
from backend.agent_child_scope import build_scope_fact
from backend.agent_contracts import public_child_run, public_turn
from backend.agent_core.types import (
    AssistantMessage,
    Model,
    StopReason,
    TextContent,
    ToolCall,
    Usage,
)
from backend.agent_runtime.artifact_read_tool import ARTIFACT_READ_TOOL_NAME
from backend.agent_service import AgentService
from backend.agent_simulations import SimulationStore
from backend.agent_store import AgentStore
from backend.agent_tool_registry import ToolDefinition
from backend.agent_tool_routing import ROUTING_CAPABILITIES, route_agent_tools
from backend.agent_tool_schemas import (
    ContinueChildRunArgs,
    DelegateReadonlyAnalysisArgs,
    DelegateStagedTaskArgs,
)
from backend.agent_tools import AgentToolContext, AgentToolRegistry
from backend.ai import update_model_settings
from backend.licensing_gate import TOOL_FEATURES
from backend.story_state import StoryStateStore
from pydantic import BaseModel, ValidationError


class _FactArgs(BaseModel):
    key: str = ""


class _ArtifactArgs(BaseModel):
    artifact_id: str = ""


def _run(coro: Any) -> Any:
    return asyncio.run(asyncio.wait_for(coro, timeout=20))


class _FakeEventStream:
    def __init__(self, message: AssistantMessage) -> None:
        self._message = message

    def __aiter__(self):
        async def _gen():
            yield {"type": "done", "reason": self._message.stop_reason, "message": self._message}

        return _gen()

    async def result(self) -> AssistantMessage:
        return self._message


def _assistant_text(text: str) -> AssistantMessage:
    return AssistantMessage(
        content=[TextContent(text=text)],
        api="openai-completions",
        provider="fixture",
        model="fixture-model",
        usage=Usage(input=10, output=10, total_tokens=20),
        stop_reason=StopReason.STOP,
    )


def _assistant_tool_call(call_id: str, name: str, args: dict[str, Any]) -> AssistantMessage:
    return AssistantMessage(
        content=[ToolCall(id=call_id, name=name, arguments=args)],
        api="openai-completions",
        provider="fixture",
        model="fixture-model",
        usage=Usage(input=10, output=10, total_tokens=20),
        stop_reason=StopReason.TOOL_USE,
    )


def _make_registry() -> AgentToolRegistry:
    async def _get_fact(_ctx: AgentToolContext, args: Any) -> dict[str, Any]:
        return {"fact": f"fact:{getattr(args, 'key', '')}"}

    async def _artifact_read(_ctx: AgentToolContext, args: Any) -> dict[str, Any]:
        return {"text": ""}

    return AgentToolRegistry(
        [
            ToolDefinition(
                name="get_story_fact",
                description="read a fact",
                args_model=_FactArgs,
                category="materials.read",
                access="read",
                handler=_get_fact,
            ),
            ToolDefinition(
                name=ARTIFACT_READ_TOOL_NAME,
                description="read bounded artifact",
                args_model=_ArtifactArgs,
                category="materials.read",
                access="read",
                handler=_artifact_read,
            ),
        ]
    )


def _seed_service(tmp_path: Path, *, stream_fn_factory: Any = None) -> tuple[StoryStateStore, AgentStore, AgentService]:
    story = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(story, provider="openai", base_url="http://127.0.0.1:1/v1", model="parent-model", api_key="k")
    journal = AgentStore(story)
    service = AgentService(
        lambda _pid: story,
        lambda _pid: tmp_path,
        stream_fn_factory=stream_fn_factory,
    )
    return story, journal, service


def _seed_turn(journal: AgentStore, *, session_ctx: dict[str, Any] | None = None, turn_ctx: dict[str, Any] | None = None, request_id: str = "req-1"):
    session = journal.create_session(context=session_ctx or {})
    created = journal.create_turn(
        session_id=session["id"],
        request_id=request_id,
        prompt="分析一下",
        context=turn_ctx or {"scope": "author"},
        provider="openai",
        model="parent-model",
        reasoning_effort="high",
        config={
            "provider": "openai",
            "model": "parent-model",
            "reasoning_effort": "high",
            "context_window": 128_000,
            "max_output_tokens": 4_096,
        },
    )
    return session, created, journal.get_attempt(created["current_attempt_id"])


# --- P0-1: public DTOs & live ephemeral child_progress SSE -----------------


def test_public_turn_returns_up_to_12_child_runs():
    children = [
        {
            "child_run_id": f"child-{i}",
            "status": "succeeded",
            "profile": "readonly-analysis",
            "instruction": f"任务 {i}",
            "created_at": f"2026-12-29T00:00:{i:02d}+00:00",
            "updated_at": f"2026-12-29T00:00:{i:02d}+00:00",
        }
        for i in range(14)
    ]
    projected = public_turn({"id": "t1", "session_id": "s1", "project_id": "alpha", "child_runs": children})
    assert projected is not None
    assert len(projected["child_runs"]) == 12
    assert projected["child_runs"][-1]["child_run_id"] == "child-11"


def test_public_child_run_projects_safe_additive_fields_only():
    row = {
        "child_run_id": "child-opt-1",
        "status": "running",
        "profile": "staged-collaboration",
        "instruction": "起草第三章",
        "options": {
            "role": "结构审校编辑" * 20,  # > 80 chars -> must be bounded
            "model_tier": "fast",
            "custom_agent_id": "secret-agent-id-must-not-leak",
            "target_scope": "chapter:" + "c" * 150,  # > 120 chars -> bounded
            "continued_from_child_run_id": "child-prev-" + "x" * 150,
        },
        "created_at": "2026-12-29T00:00:00+00:00",
        "updated_at": "2026-12-29T00:00:01+00:00",
    }
    projected = public_child_run(row)
    assert projected is not None
    assert len(projected["role"]) == 80
    assert projected["model_tier"] == "fast"
    assert len(projected["target_scope"]) == 120
    assert len(projected["continued_from_child_run_id"]) == 120
    assert "custom_agent_id" not in projected
    assert "secret-agent-id-must-not-leak" not in repr(projected)


def test_child_progress_callback_emits_on_tool_and_turn(tmp_path: Path):
    story, journal, _service = _seed_service(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    progress_events: list[dict[str, Any]] = []

    async def on_progress(payload: dict[str, Any]) -> None:
        progress_events.append(dict(payload))

    calls = {"n": 0}

    async def stream_fn(_model: Any, _ctx: Any, _opts: Any = None) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            return _FakeEventStream(_assistant_tool_call("tc-1", "get_story_fact", {"key": "a"}))
        return _FakeEventStream(_assistant_text("完成：已核对 get_story_fact。"))

    registry = _make_registry()
    scope_fact = build_scope_fact({"scope": "author"})
    ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        agent_store=journal,
        notes_root=tmp_path,
        context_snapshot={"scope": "author"},
    )
    runner = ReadonlyChildRunner(
        registry=registry,
        journal=journal,
        story_store=story,
        notes_root=tmp_path,
        stream_fn=stream_fn,
        model=Model(id="fixture-model", provider="fixture", context_window=64_000, max_output_tokens=2_048),
        parent_context=ctx,
        scope_fact=scope_fact,
        scope_refs=(),
        parent_remaining_budget=16.0,
        visible_tool_names=("get_story_fact", ARTIFACT_READ_TOOL_NAME),
        child_run_id_factory=lambda: "child-prog-1",
        call_id="call-prog-1",
        model_action_id="action-1",
        on_progress=on_progress,
        progress_throttle_seconds=0.0,
    )
    started = _run(
        runner.start(
            {
                "instruction": "核对事实",
                "tools": ["get_story_fact"],
                "role": "事实核查员",
                "model_tier": "fast",
                "budget": 4.0,
            }
        )
    )
    assert started["status"] == "waiting", started
    payload = _run(runner.execute("child-prog-1"))
    assert payload["status"] == "succeeded", payload
    assert progress_events, "expected on_progress callbacks during execution"
    assert any(ev.get("current_tool") == "get_story_fact" for ev in progress_events), progress_events
    assert any(ev.get("activity") == "协作助手正在使用工具。" for ev in progress_events), progress_events
    assert all("get_story_fact" not in str(ev.get("activity") or "") for ev in progress_events)
    assert all(ev.get("status") == "running" for ev in progress_events)
    assert all(ev.get("role") == "事实核查员" for ev in progress_events)
    assert all(ev.get("model_tier") == "fast" for ev in progress_events)


def test_stream_events_delivers_ephemeral_child_progress_without_sqlite_bloat(tmp_path: Path):
    story, journal, service = _seed_service(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    events_before = len(journal.list_events(session["id"]))

    async def scenario() -> list[dict[str, Any]]:
        seen: list[dict[str, Any]] = []
        stream = service.events_stream("alpha", session["id"], after=0)
        # First frame triggers initial timeout heartbeat/connected
        first = await stream.__anext__()
        seen.append(first)
        service._publish(
            "alpha",
            session["id"],
            {
                "type": "child_progress",
                "status": "running",
                "project_id": "alpha",
                "session_id": session["id"],
                "turn_id": turn["id"],
                "payload": {
                    "child_run_id": "child-live-1",
                    "tool_call_id": "tc-live-1",
                    "status": "running",
                    "current_tool": "get_story_fact",
                    "activity": "正在调用工具 get_story_fact",
                },
            },
        )
        second = await asyncio.wait_for(stream.__anext__(), timeout=3.0)
        seen.append(second)
        await stream.aclose()
        return seen

    frames = _run(scenario())
    progress_frames = [f for f in frames if f.get("type") == "child_progress"]
    assert len(progress_frames) == 1, frames
    assert progress_frames[0].get("sequence") is None
    assert progress_frames[0]["payload"]["child_run_id"] == "child-live-1"
    assert len(journal.list_events(session["id"])) == events_before


# --- P1-1: model_tier routing ----------------------------------------------


def test_model_tier_fast_downgrades_reasoning_effort(tmp_path: Path):
    story, journal, service = _seed_service(tmp_path)
    session, turn, attempt = _seed_turn(journal, turn_ctx={"reasoning_effort": "high"})

    _s1, _p1, _m1, _cw1, _out1, effort_inherit, _ov1 = service._resolve_child_model_config(
        "alpha",
        journal,
        parent_attempt=attempt,
        parent_session=session,
        turn=turn,
        model_tier="inherit",
    )
    _s2, _p2, _m2, _cw2, _out2, effort_fast, _ov2 = service._resolve_child_model_config(
        "alpha",
        journal,
        parent_attempt=attempt,
        parent_session=session,
        turn=turn,
        model_tier="fast",
    )
    assert effort_inherit == "high"
    assert effort_fast == "none"

    with pytest.raises(ValidationError):
        DelegateReadonlyAnalysisArgs(instruction="查", model_tier="ultra")  # type: ignore[arg-type]


# --- P1-2: role & custom_agent_id bridge -----------------------------------


def test_child_agent_uses_the_parent_vault_for_profile_and_persona(tmp_path, monkeypatch):
    story, journal, service = _seed_service(tmp_path / "local")
    session, turn, attempt = _seed_turn(journal)
    local = SimulationStore(story.state_dir / "simulations.sqlite3")
    other = SimulationStore(tmp_path / "other" / ".storyide" / "simulations.sqlite3")
    try:
        for db, persona, effort in [(local, "本书的编辑", "low"), (other, "另一部作品", "high")]:
            db.create_agent(
                project_id="alpha", agent_id="editor", name="编辑", persona_prompt=persona,
                model_profile={"reasoning_effort": effort},
            )
        ambient = SimpleNamespace(config={"storage": {"notes_dir": str(tmp_path / "other")}}, simulation_store=other)
        monkeypatch.setattr("backend.agent_simulations.current_runtime", lambda: ambient)
        settings, *_ = service._resolve_child_model_config(
            "alpha", journal, parent_attempt=attempt, parent_session=session, turn=turn,
            child_custom_agent_id="editor",
        )
        assert settings["reasoning_effort"] == "low"
        assert service._resolve_child_custom_agent_overlay(journal, "editor", story.vault_root) == "本书的编辑"
    finally:
        local.close()
        other.close()


def test_custom_agent_id_missing_or_disabled_is_refused(tmp_path: Path):
    story, journal, _service = _seed_service(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    sim_store = SimulationStore(story.state_dir / "simulations.sqlite3")
    disabled = sim_store.create_agent(
        project_id="alpha",
        name="禁用审校",
        persona_prompt="严格校对",
        enabled=False,
    )
    sim_store.close()
    registry = _make_registry()
    ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        agent_store=journal,
        notes_root=tmp_path,
        context_snapshot={"scope": "author"},
    )
    runner = ReadonlyChildRunner(
        registry=registry,
        journal=journal,
        story_store=story,
        notes_root=tmp_path,
        stream_fn=None,
        model=None,
        parent_context=ctx,
        scope_fact=build_scope_fact({"scope": "author"}),
        scope_refs=(),
        parent_remaining_budget=16.0,
        visible_tool_names=("get_story_fact", ARTIFACT_READ_TOOL_NAME),
        child_run_id_factory=lambda: "child-ca-refused",
        call_id="c-ca-1",
        model_action_id="a-ca-1",
    )
    missing_res = _run(
        runner.start(
            {"instruction": "核对", "custom_agent_id": "non-existent-agent", "budget": 4.0}
        )
    )
    assert missing_res["status"] == "refused"
    assert missing_res["code"] == "child-custom-agent-unavailable"

    disabled_res = _run(
        runner.start(
            {"instruction": "核对", "custom_agent_id": disabled["agent_id"], "budget": 4.0}
        )
    )
    assert disabled_res["status"] == "refused"
    assert disabled_res["code"] == "child-custom-agent-unavailable"


def test_role_and_custom_agent_overlay_and_profile_inheritance(tmp_path: Path):
    story, journal, service = _seed_service(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    sim_store = SimulationStore(story.state_dir / "simulations.sqlite3")
    agent = sim_store.create_agent(
        project_id="alpha",
        name="冷静编辑",
        persona_prompt="偏好：先列出核心矛盾，再引用证据。",
        enabled=True,
        model_profile={"reasoning_effort": "low", "context_window_override": 32_000},
    )
    sim_store.close()
    settings, _provider, _model, cw, _out, effort, _override = service._resolve_child_model_config(
        "alpha",
        journal,
        parent_attempt=attempt,
        parent_session=session,
        turn=turn,
        child_custom_agent_id=agent["agent_id"],
    )
    assert cw == 32_000
    assert effort == "low"
    assert settings["reasoning_effort"] == "low"

    seen_system_prompts: list[str] = []

    async def stream_fn(_model: Any, ctx: Any, _opts: Any = None) -> Any:
        msgs = getattr(ctx, "messages", ()) or ()
        seen_system_prompts.append(
            "\n".join(str(getattr(m, "content", "")) for m in msgs if getattr(m, "role", "") == "system")
        )
        return _FakeEventStream(_assistant_text("已完成。"))

    registry = _make_registry()
    tool_ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        agent_store=journal,
        notes_root=tmp_path,
        context_snapshot={"scope": "author"},
    )
    runner = ReadonlyChildRunner(
        registry=registry,
        journal=journal,
        story_store=story,
        notes_root=tmp_path,
        stream_fn=stream_fn,
        model=Model(id="fixture-model", provider="fixture", context_window=32_000, max_output_tokens=2_048),
        parent_context=tool_ctx,
        scope_fact=build_scope_fact({"scope": "author"}),
        scope_refs=(),
        parent_remaining_budget=16.0,
        visible_tool_names=("get_story_fact", ARTIFACT_READ_TOOL_NAME),
        child_run_id_factory=lambda: "child-ca-ok",
        call_id="c-ca-ok",
        model_action_id="a-ca-ok",
        custom_agent_overlay="偏好：先列出核心矛盾，再引用证据。",
    )
    started = _run(
        runner.start(
            {
                "instruction": "审校节奏",
                "role": "节奏审校官",
                "custom_agent_id": agent["agent_id"],
                "budget": 4.0,
            }
        )
    )
    assert started["status"] == "waiting", started
    _run(runner.execute("child-ca-ok"))
    assert seen_system_prompts
    sys_text = seen_system_prompts[0]
    assert "角色分工：节奏审校官" in sys_text
    assert "偏好：先列出核心矛盾，再引用证据。" in sys_text
    assert "偏好" in sys_text and "不得覆盖" in sys_text


# --- P1-3: staged target isolation, propose routing, driver loop -----------


def test_staged_children_serialize_same_target_scope_and_parallelize_distinct(tmp_path: Path):
    active_by_scope: dict[str, int] = {}
    max_concurrent_by_scope: dict[str, int] = {}

    def stream_factory(**_kwargs: Any) -> Any:
        async def stream_fn(_model: Any, ctx: Any, _opts: Any = None) -> Any:
            prompt = "\n".join(str(getattr(m, "content", "")) for m in getattr(ctx, "messages", ()) or ())
            scope = "same" if "SCOPE_SAME" in prompt else "other"
            active_by_scope[scope] = active_by_scope.get(scope, 0) + 1
            max_concurrent_by_scope[scope] = max(max_concurrent_by_scope.get(scope, 0), active_by_scope[scope])
            try:
                await asyncio.sleep(0.08)
            finally:
                active_by_scope[scope] -= 1
            return _FakeEventStream(_assistant_text("完成。"))

        return stream_fn

    story, journal, service = _seed_service(tmp_path, stream_fn_factory=stream_factory)
    session, turn, attempt = _seed_turn(journal)
    scope_fact = build_scope_fact({"scope": "author"})

    for idx, (tag, target) in enumerate(
        [
            ("SCOPE_SAME_1", "chapter:ch1"),
            ("SCOPE_SAME_2", "chapter:ch1"),
            ("SCOPE_OTHER_1", "chapter:ch2"),
        ]
    ):
        journal.register_child_run_admitted(
            child_run_id=f"child-iso-{idx}",
            parent_turn_id=turn["id"],
            parent_attempt_id=attempt["id"],
            parent_run_id=attempt["run_id"],
            parent_task_id=turn["id"],
            spawn_identity=f"spawn-iso-{idx}",
            call_id=f"call-iso-{idx}",
            model_action_id="action-iso",
            instruction=f"执行 {tag}",
            profile=CHILD_PROFILE_STAGED,
            tools=("get_story_fact",),
            budget_reserved=2.0,
            scope_fact=scope_fact,
            options={"target_scope": target},
        )

    reports = _run(service.run_pending_child_runs("alpha", limit=6))
    assert len(reports) == 3
    assert max_concurrent_by_scope.get("same", 0) == 1, f"same target_scope overlapped: {max_concurrent_by_scope}"


def test_propose_phase_routes_delegation_and_continue_tools():
    from backend.agent_tools import build_story_tool_registry

    cap = next(c for c in ROUTING_CAPABILITIES if c.id == "agent.delegation")
    assert "propose" in cap.phases
    assert CONTINUE_CHILD_TOOL in cap.tool_names
    assert CONTINUE_CHILD_TOOL in DELEGATION_TOOLS
    assert TOOL_FEATURES[CONTINUE_CHILD_TOOL] == "agent.child_runs"

    registry = build_story_tool_registry()
    route = route_agent_tools(
        "起草第三章的改动提案并先核查设定",
        registry.definitions(),
        authorization_mode="auto",
    )
    assert route.phase in {"propose", "generate"}
    assert "delegate_readonly_analysis" in route.tool_names
    assert CONTINUE_CHILD_TOOL in route.tool_names


def test_drive_child_runs_drains_more_than_4_batches(tmp_path: Path):
    _story, _journal, service = _seed_service(tmp_path)
    calls = {"n": 0}

    async def fake_run_pending(_pid: str) -> list[dict[str, Any]]:
        calls["n"] += 1
        if calls["n"] <= 6:
            return [{"child_run_id": f"c-{calls['n']}", "payload": {"status": "succeeded"}}]
        return []

    service.run_pending_child_runs = fake_run_pending  # type: ignore[method-assign]
    _run(service._drive_child_runs("alpha"))
    assert calls["n"] == 7, f"expected driver to drain all 6 batches + empty check, got {calls['n']}"


# --- P2-1: continue_child_run reusing RB01 archive -------------------------


def test_continue_child_run_reuses_rb01_archive_and_preserves_original(tmp_path: Path):
    story, journal, _service = _seed_service(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    other_session, other_turn, other_attempt = _seed_turn(journal, request_id="req-other")
    seen_prompts: list[str] = []
    call_idx = {"n": 0}

    async def stream_fn(_model: Any, ctx: Any, _opts: Any = None) -> Any:
        call_idx["n"] += 1
        text = "\n".join(str(getattr(m, "content", "")) for m in getattr(ctx, "messages", ()) or ())
        seen_prompts.append(text)
        if call_idx["n"] == 1:
            return _FakeEventStream(_assistant_tool_call("tc-orig", "get_story_fact", {"key": "clue_a"}))
        if call_idx["n"] == 2:
            return _FakeEventStream(_assistant_text("首轮发现：线索A指向码头（已核对 get_story_fact）。"))
        if call_idx["n"] == 3:
            return _FakeEventStream(_assistant_tool_call("tc-cont", "get_story_fact", {"key": "dock_time"}))
        return _FakeEventStream(_assistant_text("续跑补充：结合线索A确认码头时间线（已核对 get_story_fact）。"))

    registry = _make_registry()
    scope_fact = build_scope_fact({"scope": "author"})
    ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        agent_store=journal,
        notes_root=tmp_path,
        context_snapshot={"scope": "author"},
    )
    ids = iter(["child-orig-1", "child-cont-2"])
    runner = ReadonlyChildRunner(
        registry=registry,
        journal=journal,
        story_store=story,
        notes_root=tmp_path,
        stream_fn=stream_fn,
        model=Model(id="fixture-model", provider="fixture", context_window=64_000, max_output_tokens=2_048),
        parent_context=ctx,
        scope_fact=scope_fact,
        scope_refs=(),
        parent_remaining_budget=32.0,
        visible_tool_names=("get_story_fact", ARTIFACT_READ_TOOL_NAME),
        child_run_id_factory=lambda: next(ids),
        call_id="call-orig-1",
        model_action_id="action-orig-1",
    )

    # First child succeeds and writes RB01 archive
    started1 = _run(
        runner.start({"instruction": "追踪线索A", "tools": ["get_story_fact"], "role": "线索核查", "budget": 4.0})
    )
    assert started1["status"] == "waiting"
    res1 = _run(runner.execute("child-orig-1"))
    assert res1["status"] == "succeeded"

    orig_before = journal.get_child_run("child-orig-1")
    attempts_before = journal.list_child_attempts("child-orig-1")

    # Wrong session must be refused
    other_ctx = AgentToolContext(
        project_id="alpha",
        session_id=other_session["id"],
        turn_id=other_turn["id"],
        run_id=other_attempt["run_id"],
        attempt_id=other_attempt["id"],
        store=story,
        agent_store=journal,
        notes_root=tmp_path,
        context_snapshot={"scope": "author"},
    )
    other_runner = ReadonlyChildRunner(
        registry=registry,
        journal=journal,
        story_store=story,
        notes_root=tmp_path,
        stream_fn=stream_fn,
        model=Model(id="fixture-model", provider="fixture", context_window=64_000, max_output_tokens=2_048),
        parent_context=other_ctx,
        scope_fact=scope_fact,
        scope_refs=(),
        parent_remaining_budget=32.0,
        visible_tool_names=("get_story_fact", ARTIFACT_READ_TOOL_NAME),
        child_run_id_factory=lambda: "child-should-not-exist",
        call_id="call-wrong-sess",
        model_action_id="action-wrong-sess",
    )
    refused_sess = _run(
        other_runner.continue_from({"child_run_id": "child-orig-1", "instruction": "跨会话偷看"})
    )
    assert refused_sess["status"] == "refused"
    assert refused_sess["code"] == "child-run-not-found"

    # Continue in same session succeeds & injects prior RB01 archive
    started2 = _run(
        runner.continue_from(
            {
                "child_run_id": "child-orig-1",
                "instruction": "进一步核对码头时间线",
                "budget": 4.0,
                "call_id": "call-cont-2",
                "model_action_id": "action-cont-2",
            }
        )
    )
    assert started2["status"] == "waiting", started2
    assert started2["child_run_id"] == "child-cont-2"
    res2 = _run(runner.execute("child-cont-2"))
    assert res2["status"] == "succeeded", res2

    # Prior child row & attempts remain immutable
    assert journal.get_child_run("child-orig-1") == orig_before
    assert journal.list_child_attempts("child-orig-1") == attempts_before
    # New row links back
    cont_row = journal.get_child_run("child-cont-2")
    assert cont_row is not None
    assert (cont_row.get("options") or {}).get("continued_from_child_run_id") == "child-orig-1"
    assert (cont_row.get("options") or {}).get("role") == "线索核查"
    # Continuation prompt (call 3, index 2) contains prior child RB01 transcript finding
    assert "首轮发现：线索A指向码头" in seen_prompts[2]


def test_continue_child_run_refuses_non_terminal_and_widened_scope(tmp_path: Path):
    story, journal, _service = _seed_service(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    registry = _make_registry()
    author_scope = build_scope_fact({"scope": "author"})

    journal.register_child_run_admitted(
        child_run_id="child-planned-1",
        parent_turn_id=turn["id"],
        parent_attempt_id=attempt["id"],
        parent_run_id=attempt["run_id"],
        parent_task_id=turn["id"],
        spawn_identity="spawn-planned-1",
        call_id="call-p1",
        model_action_id="act-p1",
        instruction="还在排队",
        tools=("get_story_fact",),
        budget_reserved=2.0,
        scope_fact=author_scope,
    )
    journal.register_child_run_admitted(
        child_run_id="child-wide-1",
        parent_turn_id=turn["id"],
        parent_attempt_id=attempt["id"],
        parent_run_id=attempt["run_id"],
        parent_task_id=turn["id"],
        spawn_identity="spawn-wide-1",
        call_id="call-w1",
        model_action_id="act-w1",
        instruction="全知分析",
        tools=("get_story_fact",),
        budget_reserved=2.0,
        scope_fact=author_scope,
    )
    journal.update_child_run("child-wide-1", status="succeeded", result={"findings": "ok", "sources": []})

    pov_scope = build_scope_fact(
        {"scope": "pov", "viewer_entity_id": "ent-alice", "story_position_id": "pos-1"}
    )
    ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        agent_store=journal,
        notes_root=tmp_path,
        context_snapshot={"scope": "pov", "viewer_entity_id": "ent-alice", "story_position_id": "pos-1"},
    )
    runner = ReadonlyChildRunner(
        registry=registry,
        journal=journal,
        story_store=story,
        notes_root=tmp_path,
        stream_fn=None,
        model=None,
        parent_context=ctx,
        scope_fact=pov_scope,
        scope_refs=(),
        parent_remaining_budget=16.0,
        visible_tool_names=("get_story_fact", ARTIFACT_READ_TOOL_NAME),
        child_run_id_factory=lambda: "child-never",
        call_id="call-c",
        model_action_id="act-c",
    )
    r_non_term = _run(runner.continue_from({"child_run_id": "child-planned-1", "instruction": "继续"}))
    assert r_non_term["status"] == "refused"
    assert r_non_term["code"] == "child-not-terminal"

    r_wide = _run(runner.continue_from({"child_run_id": "child-wide-1", "instruction": "继续"}))
    assert r_wide["status"] == "refused"
    assert r_wide["code"] == "child-continuation-scope-widened"


# --- P2-2: settlement resilience -------------------------------------------


def test_settle_grant_still_settles_journal_when_typed_settler_raises(tmp_path: Path):
    story, journal, _service = _seed_service(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    row, _created, _code, _reason = journal.register_child_run_admitted(
        child_run_id="child-budget-1",
        parent_turn_id=turn["id"],
        parent_attempt_id=attempt["id"],
        parent_run_id=attempt["run_id"],
        parent_task_id=turn["id"],
        spawn_identity="spawn-budget-1",
        call_id="call-b1",
        model_action_id="act-b1",
        instruction="核对预算",
        tools=("get_story_fact",),
        budget_reserved=4.0,
        root_task_id=turn["id"],
        scope_fact=build_scope_fact({"scope": "author"}),
    )

    async def failing_settler(_spawn: str, _state: str, _actual: Any, _note: str) -> None:
        raise RuntimeError("typed ledger unavailable")

    runner = ReadonlyChildRunner(
        registry=_make_registry(),
        journal=journal,
        story_store=story,
        notes_root=tmp_path,
        stream_fn=None,
        model=None,
        parent_context=AgentToolContext(
            project_id="alpha",
            session_id=session["id"],
            turn_id=turn["id"],
            run_id=attempt["run_id"],
            attempt_id=attempt["id"],
            store=story,
            agent_store=journal,
            notes_root=tmp_path,
        ),
        scope_fact=build_scope_fact({"scope": "author"}),
        scope_refs=(),
        parent_remaining_budget=16.0,
        visible_tool_names=("get_story_fact",),
        child_run_id_factory=lambda: "unused",
        grant_settler=failing_settler,
    )
    _run(runner._settle_grant(row, state="settled", actual=2.0, note="test"))
    budget = journal.get_root_budget(turn["id"])
    assert budget is not None
    assert float(budget["outstanding_reserved"]) == 0.0
    assert float(budget["used"]) == 2.0
