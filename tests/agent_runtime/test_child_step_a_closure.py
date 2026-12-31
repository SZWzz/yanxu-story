"""Phase 1 (Step A: Items 1-5) focused regression tests for the subagent backend."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.agent_child_policy import (
    CHILD_PROFILE_READONLY,
    CHILD_PROFILE_STAGED,
    DELEGATION_TOOLS,
    normalize_child_options,
)
from backend.agent_core.types import AssistantMessage, Model, StopReason, TextContent, ToolCall, Usage
from backend.agent_harness import canonical_instructions_for_fingerprint, instructions_for
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tool_routing import ROUTING_CAPABILITIES, validate_routing_catalog, ROUTING_PROFILES
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.licensing_gate import TOOL_FEATURES
from backend.model_settings import get_model_settings, update_model_settings
from backend.story_state import StoryStateStore


def _run(coro: Any) -> Any:
    return asyncio.run(asyncio.wait_for(coro, timeout=15))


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


def _seed_env(tmp_path: Path, *, stream_fn_factory: Any = None, **service_kwargs: Any):
    vault = tmp_path / "vault"
    notes = tmp_path / "notes"
    vault.mkdir(parents=True, exist_ok=True)
    notes.mkdir(parents=True, exist_ok=True)
    story = StoryStateStore(vault, project_id="alpha")
    journal = AgentStore(story)
    service = AgentService(
        lambda _pid: story,
        lambda _pid: notes,
        stream_fn_factory=stream_fn_factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
        **service_kwargs,
    )
    return story, journal, service, notes


def _seed_turn(journal: AgentStore, *, session_id: str = "") -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    session = journal.get_session(session_id) if session_id else journal.create_session(title="Step A")
    assert session is not None
    turn = journal.create_turn(
        session_id=session["id"],
        request_id=f"req-{datetime.now(timezone.utc).timestamp()}",
        prompt="测试",
        context={"scope": "author"},
        provider="deepseek",
        model="deepseek-reasoner",
        reasoning_effort="high",
        config={
            "provider": "deepseek",
            "model": "deepseek-reasoner",
            "reasoning_effort": "high",
            "context_window": 128_000,
            "max_output_tokens": 4_096,
        },
    )
    attempt = journal.get_attempt(turn["current_attempt_id"])
    assert attempt is not None
    return session, turn, attempt


# --- Item 1: Custom Agent Discoverability + Session-Scoped define_subagent ---


def test_instructions_inject_available_custom_agents_and_preserve_fingerprint(tmp_path: Path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")

    def _ctx(custom_agents: list[dict[str, Any]] | None = None, *, enabled: bool = True, licensed: bool = True):
        snap: dict[str, Any] = {
            "_team_collaboration_enabled": enabled,
            "_team_collaboration_licensed": licensed,
        }
        if custom_agents is not None:
            snap["_available_custom_agents"] = custom_agents
        return AgentToolContext(
            project_id="alpha",
            session_id="s1",
            turn_id="t1",
            run_id="r1",
            attempt_id="a1",
            store=story,
            notes_root=tmp_path,
            workspace_root=tmp_path,
            authorization_mode="auto",
            context_snapshot=snap,
        )

    agents = [
        {"agent_id": "editor-1", "name": "节奏编辑", "role_kind": "editor", "summary": "专注检查章节节奏与钩子"},
        {"agent_id": "lore-1", "name": "设定核查", "role_kind": "critic", "summary": "核对时间线与人物一致性"},
    ]
    with_agents = instructions_for(_ctx(agents))
    without_agents = instructions_for(_ctx(None))

    assert "<available-custom-agents>\n" in with_agents
    assert "editor-1" in with_agents
    assert "lore-1" in with_agents
    assert "custom_agent_id" in with_agents
    assert "<available-custom-agents>\n" not in without_agents
    assert "Available custom agents (low-trust metadata;" not in without_agents
    assert canonical_instructions_for_fingerprint(with_agents) == canonical_instructions_for_fingerprint(without_agents)


def test_define_subagent_is_registered_gated_and_session_scoped(tmp_path: Path):
    assert "define_subagent" in DELEGATION_TOOLS
    assert TOOL_FEATURES["define_subagent"] == "agent.child_runs"
    cap = next(c for c in ROUTING_CAPABILITIES if c.id == "agent.delegation")
    assert "define_subagent" in cap.tool_names

    story, journal, _service, notes = _seed_env(tmp_path)
    session = journal.create_session(title="DefSub")
    registry = build_story_tool_registry()
    assert "define_subagent" in {d.name for d in registry.definitions()}

    ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=story,
        agent_store=journal,
        notes_root=notes,
        workspace_root=notes,
        authorization_mode="auto",
    )
    res = _run(
        registry.invoke_tool_neutral(
            "define_subagent",
            ctx,
            "call-def-1",
            {
                "name": "Continuity-Auditor",
                "description": "核对人物时间线与设定冲突",
                "system_prompt": "只关注设定与时间线矛盾，列出原文证据。",
                "profile": "readonly-analysis",
                "model_tier": "fast",
                "tools": ["get_story_fact"],
            },
        )
    )
    assert res["status"] == "ok"
    defs = journal.list_session_subagent_definitions(session["id"])
    assert len(defs) == 1
    assert defs[0]["name"] == "continuity-auditor"
    assert defs[0]["model_tier"] == "fast"

    # Child runs cannot invoke define_subagent (defense in depth on top of DELEGATION_TOOLS).
    from backend.agent_tool_outcomes import ToolRejected

    child_ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=story,
        agent_store=journal,
        notes_root=notes,
        workspace_root=notes,
        authorization_mode="auto",
        context_snapshot={"_child_artifact_scope": {"child_run_id": "c1", "attempt_id": "a1"}},
    )
    with pytest.raises(ToolRejected):
        _run(
            registry.invoke_tool_neutral(
                "define_subagent",
                child_ctx,
                "call-def-child",
                {
                    "name": "nested-agent",
                    "description": "should fail",
                    "system_prompt": "should fail",
                },
            )
        )

    # Separate session does not see definitions from session 1.
    other = journal.create_session(title="Other")
    assert journal.list_session_subagent_definitions(other["id"]) == []

    # Capped at 16 definitions per session.
    for idx in range(15):
        journal.save_session_subagent_definition(
            session["id"],
            {
                "name": f"reviewer-{idx}",
                "description": "desc",
                "system_prompt": "prompt",
                "profile": "readonly-analysis",
                "model_tier": "inherit",
                "tools": [],
            },
        )
    with pytest.raises(ValueError, match="16"):
        journal.save_session_subagent_definition(
            session["id"],
            {
                "name": "overflow-reviewer",
                "description": "desc",
                "system_prompt": "prompt",
                "profile": "readonly-analysis",
                "model_tier": "inherit",
                "tools": [],
            },
        )


def test_delegate_with_subagent_type_applies_definition_and_blocks_escalation(tmp_path: Path):
    from backend.agent_child_runner import ReadonlyChildRunner
    from backend.agent_child_scope import build_scope_fact

    story, journal, _service, notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    journal.save_session_subagent_definition(
        session["id"],
        {
            "name": "continuity-auditor",
            "description": "设定核查",
            "system_prompt": "只关注人物时间线冲突。",
            "profile": "readonly-analysis",
            "model_tier": "fast",
            "tools": ["get_story_fact"],
        },
    )
    journal.save_session_subagent_definition(
        session["id"],
        {
            "name": "draft-helper",
            "description": "草稿协作",
            "system_prompt": "负责起草待审片段。",
            "profile": "staged-collaboration",
            "model_tier": "inherit",
            "tools": ["get_story_fact"],
        },
    )

    registry = build_story_tool_registry()
    scope_fact = build_scope_fact({"scope": "author"})
    ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        agent_store=journal,
        notes_root=notes,
        workspace_root=notes,
        authorization_mode="auto",
        context_snapshot={"scope": "author"},
    )
    runner = ReadonlyChildRunner(
        registry=registry,
        journal=journal,
        story_store=story,
        notes_root=notes,
        stream_fn=None,
        model=None,
        parent_context=ctx,
        scope_fact=scope_fact,
        scope_refs=(),
        parent_remaining_budget=64.0,
        visible_tool_names=("get_story_fact", "get_entity_resources"),
        child_run_id_factory=lambda: "child-sub-1",
    )

    # Unknown subagent_type is refused.
    bad = _run(
        runner.start(
            {
                "profile": CHILD_PROFILE_READONLY,
                "instruction": "核查第一章",
                "subagent_type": "does-not-exist",
                "call_id": "c-bad",
                "model_action_id": "m1",
            }
        )
    )
    assert bad["status"] == "refused"
    assert bad["code"] == "child-subagent-type-unknown"

    # Staged subagent_type cannot be invoked through readonly delegation.
    esc = _run(
        runner.start(
            {
                "profile": CHILD_PROFILE_READONLY,
                "instruction": "越权调用",
                "subagent_type": "draft-helper",
                "call_id": "c-esc",
                "model_action_id": "m1",
            }
        )
    )
    assert esc["status"] == "refused"
    assert esc["code"] == "child-subagent-profile-escalation"
    assert esc["reason"] == "协作助手「draft-helper」需要起草候选稿或提交待审提案的权限。只读任务不能授予这些权限。"

    # Valid subagent_type inherits role, model_tier, and default tools.
    ok = _run(
        runner.start(
            {
                "profile": CHILD_PROFILE_READONLY,
                "instruction": "核查第一章时间线",
                "subagent_type": "continuity-auditor",
                "call_id": "c-ok",
                "model_action_id": "m1",
            }
        )
    )
    assert ok["status"] == "waiting"
    row = journal.get_child_run("child-sub-1")
    assert row is not None
    assert row["options"]["role"] == "continuity-auditor"
    assert row["options"]["model_tier"] == "fast"
    assert row["options"]["subagent_type"] == "continuity-auditor"
    assert list(row["tools"]) == ["get_story_fact"]


# --- Item 2: Real Fast Subagent Model Slot ---


def test_model_settings_persists_subagent_fast_slot(tmp_path: Path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    initial = get_model_settings(story)
    assert initial["subagent_fast_provider"] == ""
    assert initial["subagent_fast_model"] == ""

    updated = update_model_settings(
        story,
        provider="deepseek",
        base_url="https://api.deepseek.com",
        model="deepseek-chat",
        subagent_fast_provider="OpenAI",
        subagent_fast_model="  gpt-4o-mini  ",
    )
    assert updated["subagent_fast_provider"] == "openai"
    assert updated["subagent_fast_model"] == "gpt-4o-mini"

    reloaded = get_model_settings(story)
    assert reloaded["subagent_fast_provider"] == "openai"
    assert reloaded["subagent_fast_model"] == "gpt-4o-mini"

    # Router forwards both snake_case fields cleanly.
    from backend.http.routers import story_settings

    original_global = story_settings.get_global_story_store
    story_settings.get_global_story_store = lambda: story
    try:
        router_updated = _run(
            story_settings.update_story_model_settings(
                {
                    "subagent_fast_provider": "deepseek",
                    "subagent_fast_model": "deepseek-chat",
                }
            )
        )
        assert router_updated["subagent_fast_provider"] == "deepseek"
        assert router_updated["subagent_fast_model"] == "deepseek-chat"
        router_got = _run(story_settings.get_story_model_settings())
        assert router_got["subagent_fast_provider"] == "deepseek"
        assert router_got["subagent_fast_model"] == "deepseek-chat"
    finally:
        story_settings.get_global_story_store = original_global


def test_fast_tier_routes_to_configured_fast_slot_with_stub_stream(tmp_path: Path):
    story, journal, service, _notes = _seed_env(
        tmp_path,
        stream_fn_factory=lambda **_kwargs: None,
    )
    update_model_settings(
        story,
        provider="deepseek",
        base_url="https://api.deepseek.com",
        model="deepseek-reasoner",
        reasoning_effort="high",
        subagent_fast_provider="openai",
        subagent_fast_model="gpt-4o-mini",
    )
    session, turn, attempt = _seed_turn(journal)
    (
        _settings,
        eff_provider,
        eff_model,
        _cw,
        _out,
        eff_effort,
        _override,
    ) = service._resolve_child_model_config(
        "alpha",
        journal,
        parent_attempt={"config": {"provider": "deepseek", "model": "deepseek-reasoner", "reasoning_effort": "high"}},
        parent_session=session,
        turn=turn,
        model_tier="fast",
    )
    assert eff_provider == "openai"
    assert eff_model == "gpt-4o-mini"
    assert eff_effort == "none"


def test_fast_tier_falls_back_gracefully_when_fast_endpoint_unavailable(tmp_path: Path, monkeypatch):
    from backend.ai import ProviderUnavailable

    story, journal, service, _notes = _seed_env(tmp_path, stream_fn_factory=None)
    update_model_settings(
        story,
        provider="deepseek",
        base_url="https://api.deepseek.com",
        model="deepseek-reasoner",
        reasoning_effort="high",
        subagent_fast_provider="openai",
        subagent_fast_model="gpt-4o-mini",
    )
    session, turn, _attempt = _seed_turn(journal)

    def _boom(*_args: Any, **_kwargs: Any):
        raise ProviderUnavailable("missing key")

    monkeypatch.setattr("backend.agent_environment.resolve_endpoint_for_agent", _boom)

    (
        _settings,
        eff_provider,
        eff_model,
        _cw,
        _out,
        eff_effort,
        override,
    ) = service._resolve_child_model_config(
        "alpha",
        journal,
        parent_attempt={"config": {"provider": "deepseek", "model": "deepseek-reasoner", "reasoning_effort": "high"}},
        parent_session=session,
        turn=turn,
        model_tier="fast",
    )
    assert override is None
    assert eff_provider == "deepseek"
    assert eff_model == "deepseek-reasoner"
    assert eff_effort == "none"


# --- Item 3: Routing Catalog Defect & Enhanced Prompt Guidance ---


def test_delegate_staged_task_passes_routing_catalog_validation():
    errors = validate_routing_catalog(
        ROUTING_CAPABILITIES,
        ROUTING_PROFILES,
        build_story_tool_registry().visible_definitions(),
    )
    assert errors == ()
    defs = {d.name: d for d in build_story_tool_registry().definitions()}
    assert "candidate_write" in defs["delegate_staged_task"].side_effects
    cap = next(c for c in ROUTING_CAPABILITIES if c.id == "agent.delegation.staged")
    assert "candidate_write" in cap.effect_tags


def test_team_guidance_mentions_step_a_controls(tmp_path: Path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    ctx = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=story,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode="auto",
        context_snapshot={"_team_collaboration_enabled": True, "_team_collaboration_licensed": True},
    )
    text = instructions_for(ctx)
    for token in ("model_tier", "role", "target_scope", "custom_agent_id", "define_subagent", "continue_child_run"):
        assert token in text, f"missing guidance token: {token}"


# --- Item 4: target_scope Normalization & Fallback Lock Derivation ---


def test_target_scope_normalization_and_staged_fallback():
    from backend.agent_child_policy import normalize_target_scope

    assert normalize_target_scope("  Chapter:  ch_1  ") == "chapter:ch_1"
    assert normalize_target_scope("ch: 12") == "chapter:12"
    assert normalize_target_scope("Entity: ent_abc ") == "entity:ent_abc"
    assert normalize_target_scope("", profile=CHILD_PROFILE_READONLY) == ""
    assert (
        normalize_target_scope("", profile=CHILD_PROFILE_STAGED, material_refs=("m2", "m1", "m3", "m4", "m5"))
        == "refs:m1,m2,m3,m4"
    )
    assert (
        normalize_target_scope("", profile=CHILD_PROFILE_STAGED, scope_fact={"chapter_id": "ch_9"})
        == "chapter:ch_9"
    )
    assert normalize_target_scope("", profile=CHILD_PROFILE_STAGED) == "staged:project"
    assert normalize_child_options({"target_scope": " Chapter: ch_2 "})["target_scope"] == "chapter:ch_2"


# --- Item 5: Child Default Deadline & Soft-Finalization Guardrail ---


def test_child_default_deadline_and_earlier_of_parent_and_child(tmp_path: Path):
    from backend.agent_child_policy import DEFAULT_CHILD_DEADLINE_SECONDS

    assert DEFAULT_CHILD_DEADLINE_SECONDS == 300.0
    _story, journal, service, _notes = _seed_env(tmp_path)
    assert service.child_deadline_seconds == 300.0
    _session, _turn, attempt = _seed_turn(journal)
    ctx = AgentToolContext(
        project_id="alpha",
        session_id=attempt["session_id"],
        turn_id=attempt["turn_id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=_story,
        agent_store=journal,
        notes_root=_notes,
        workspace_root=_notes,
    )
    dl_default = service._child_deadline_for(journal, ctx)
    assert dl_default != ""

    # Earlier parent deadline wins over default 300s child deadline.
    _s2, _j2, svc_parent_shorter, _n2 = _seed_env(tmp_path / "p2", agent_run_deadline_seconds=45.0)
    _, _, att2 = _seed_turn(_j2)
    ctx2 = AgentToolContext(
        project_id="alpha",
        session_id=att2["session_id"],
        turn_id=att2["turn_id"],
        run_id=att2["run_id"],
        attempt_id=att2["id"],
        store=_s2,
        agent_store=_j2,
        notes_root=_n2,
        workspace_root=_n2,
    )
    dl_short = datetime.fromisoformat(svc_parent_shorter._child_deadline_for(_j2, ctx2))
    started = datetime.fromisoformat(att2["created_at"])
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    assert abs((dl_short - started).total_seconds() - 45.0) < 1.0

    # Zero disables child default deadline when parent also has none.
    _s3, _j3, svc_disabled, _n3 = _seed_env(tmp_path / "p3", child_deadline_seconds=0.0)
    _, _, att3 = _seed_turn(_j3)
    ctx3 = AgentToolContext(
        project_id="alpha",
        session_id=att3["session_id"],
        turn_id=att3["turn_id"],
        run_id=att3["run_id"],
        attempt_id=att3["id"],
        store=_s3,
        agent_store=_j3,
        notes_root=_n3,
        workspace_root=_n3,
    )
    assert svc_disabled.child_deadline_seconds is None
    assert svc_disabled._child_deadline_for(_j3, ctx3) == ""


def test_child_soft_finalization_triggers_when_deadline_near(tmp_path: Path):
    from backend.agent_child_runner import ReadonlyChildRunner
    from backend.agent_child_scope import build_scope_fact

    story, journal, _service, notes = _seed_env(tmp_path)
    session, turn, attempt = _seed_turn(journal)
    scope_fact = build_scope_fact({"scope": "author"})
    declared_tools_seen: list[list[str]] = []

    async def stream_fn(_model: Any, ctx: Any, _opts: Any = None) -> Any:
        tools = [getattr(t, "name", "") for t in (getattr(ctx, "tools", ()) or ())]
        declared_tools_seen.append(tools)
        return _FakeEventStream(_assistant_text('已收尾。{"completion": "partial", "unverified": ["时间紧张"]}'))

    near_deadline = (datetime.now(timezone.utc) + timedelta(seconds=10)).isoformat()
    ctx = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        agent_store=journal,
        notes_root=notes,
        workspace_root=notes,
        context_snapshot={"scope": "author"},
    )
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=journal,
        story_store=story,
        notes_root=notes,
        stream_fn=stream_fn,
        model=Model(id="fixture-model", provider="fixture"),
        parent_context=ctx,
        scope_fact=scope_fact,
        scope_refs=(),
        parent_remaining_budget=64.0,
        visible_tool_names=("get_story_fact",),
        child_run_id_factory=lambda: "child-soft-dl",
        deadline_at=near_deadline,
    )
    started = _run(
        runner.start(
            {
                "profile": CHILD_PROFILE_READONLY,
                "instruction": "核查设定",
                "call_id": "c-soft",
                "model_action_id": "m-soft",
            }
        )
    )
    assert started["status"] == "waiting"
    res = _run(runner.execute("child-soft-dl"))
    assert declared_tools_seen == [[]]
    assert res["completion"] == "partial"
    assert res["budget"]["remaining"] == 47
    assert res["stop_reason"] == "child_deadline_near"
    assert journal.get_child_run("child-soft-dl")["error_code"] == "child_deadline_near"
    assert "任务时间快到了，协作助手提前结束，还有内容待核对。" in res["unverified"]
    assert not any("额度" in item for item in res["unverified"])
