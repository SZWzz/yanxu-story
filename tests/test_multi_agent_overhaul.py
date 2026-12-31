"""Comprehensive tests for the multi-agent overhaul (P0 + P1 + P2).

Covers:
- P0-1: Multi-turn messages on wire, dynamic context_window snapshot scaling,
  in-memory auto-compaction (no DB checkpoint mutation), overflow retry.
- P0-2: Controlled CoreHarness tool loop for authorized group-chat members,
  strict exclusion of mutate/author_action/workspace/MCP/plugin/delegation/question tools.
- P1-1: True concurrent fanout_gather (asyncio.Event barrier) + single-actor
  fault tolerance with deterministic ordering.
- P1-2: POV cognition projection & fail-closed anti-spoiler for group chat
  members bound to entity_id.
- P2-1: Single-chat custom agent verifier_id execution & event reporting.
- P2-2: memory_write_mode (read_only / ask / auto) enforcement & isolation.
- P2-3: Member-level max_requests accounting & actor_budget_exhausted circuit breaker.
- P2-4: agent_harness.py prompt aligned with child-policy-v4 (24/32, default 8, max 8).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from backend.agent_environment import AgentEnvironment
from backend.agent_simulations import SimulationStore
from backend.agent_simulation_runner import SimulationRunner
from backend.provider_contracts import ModelRequest, ModelServiceError
from backend.provider_openai import (
    ANTHROPIC_MESSAGES,
    OPENAI_CHAT_COMPLETIONS,
    OPENAI_RESPONSES,
    OpenAICompatibleProvider,
)
from backend.story_simulation_rules import SimulationCastMember


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _FakeHTTPResponse:
    def __init__(self, body: dict[str, Any]) -> None:
        self._raw = json.dumps(body, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False


class _FakeBlueprintService:
    def current(self, scope_key: str) -> dict[str, Any]:
        return {"content": {"title": "秘密蓝图", "premise": "未来第三卷主角背叛", "themes": ["背叛"]}}

    def outline(self, *, limit: int = 20) -> dict[str, Any]:
        return {"items": [{"chapter_order": 1, "title": "第一章", "goal": "埋下毒药伏笔"}]}


class _FakePOVStoryStore:
    def __init__(self, *, support_scope: bool = True) -> None:
        self.project_id = "proj-pov"
        self._support_scope = support_scope

    def list_chapters(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "ch_1",
                "title": "第一章 暗涌",
                "note_path": "ch1.md",
                "status": "draft",
                "contract": {"goals": [{"text": "密谋刺杀"}]},
                "content": "顾宁暗中在酒里下了毒。" * 30,
            },
            {
                "id": "ch_2",
                "title": "第二章 剧透",
                "note_path": "ch2.md",
                "status": "draft",
                "contract": {"goals": [{"text": "未来大反转"}]},
                "content": "凶手其实就是陆沉的父亲！",
            },
        ]

    def list_entities(self, *, limit: int = 120) -> list[dict[str, Any]]:
        return [
            {"id": "ent_public", "kind": "character", "name": "陆沉", "summary": "主角本人"},
            {"id": "ent_secret", "kind": "item", "name": "密室毒药", "summary": "绝密毒药配方"},
        ]

    def list_facts(self, *, limit: int = 80) -> list[dict[str, Any]]:
        return [
            {
                "id": "fact_known",
                "subject_entity_id": "ent_public",
                "predicate": "出身",
                "object_value": "边城孤儿",
            },
            {
                "id": "fact_misbelieved",
                "subject_entity_id": "ent_secret",
                "predicate": "真相",
                "object_value": "毒药其实是顾宁所下",
            },
            {
                "id": "fact_hidden",
                "subject_entity_id": "ent_secret",
                "predicate": "身份",
                "object_value": "幕后黑手是父亲",
            },
        ]

    def list_threads(self, *, limit: int = 60) -> list[dict[str, Any]]:
        return [
            {"id": "th_secret", "title": "父亲才是真凶", "status": "open", "payoff_max_chapter": 10},
        ]

    def blueprint_service(self) -> _FakeBlueprintService:
        return _FakeBlueprintService()

    def evaluate_thread_payoff_windows(self, *, chapter_id: str | None = None) -> dict[str, Any]:
        return {
            "overdue_count": 1,
            "approaching_count": 0,
            "items": [{"thread_id": "th_secret", "title": "父亲才是真凶", "urgency_status": "overdue"}],
        }

    def record_scope(
        self,
        *,
        record_type: str,
        record_id: str,
        viewer_entity_id: str | None = None,
        at_position_id: str | None = None,
        reader_position_id: str | None = None,
    ) -> dict[str, Any]:
        if not self._support_scope:
            raise AttributeError("record_scope unavailable")
        if viewer_entity_id is None:
            return {"allowed": True, "epistemic": "confirmed", "purpose": "author"}
        if record_type == "chapter":
            return {"allowed": record_id == "ch_1", "reason": "future_chapter" if record_id != "ch_1" else ""}
        if record_type == "entity":
            return {"allowed": record_id == "ent_public", "reason": "hidden_entity"}
        if record_type == "fact":
            if record_id == "fact_known":
                return {"allowed": True, "epistemic": "confirmed", "purpose": "pov_generation"}
            if record_id == "fact_misbelieved":
                return {
                    "allowed": True,
                    "epistemic": "misbelieved",
                    "purpose": "pov_generation",
                    "believed_content": "毒药是店小二误放的",
                }
            return {"allowed": False, "reason": "secret_fact"}
        if record_type == "thread":
            return {"allowed": False, "reason": "secret_thread"}
        return {"allowed": False, "reason": "unknown_type"}


# ---------------------------------------------------------------------------
# P0-1: Multi-turn messages, dynamic context_window, auto-compaction
# ---------------------------------------------------------------------------


def test_openai_provider_preserves_multiturn_messages_across_protocols(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_payloads: list[dict[str, Any]] = []

    def _capture_open(self: OpenAICompatibleProvider, req: Any) -> _FakeHTTPResponse:
        body = json.loads(req.data.decode("utf-8"))
        captured_payloads.append(body)
        if self.endpoint_kind == OPENAI_RESPONSES:
            return _FakeHTTPResponse({"output_text": "ok"})
        if self.endpoint_kind == ANTHROPIC_MESSAGES:
            return _FakeHTTPResponse({"content": [{"type": "text", "text": "ok"}]})
        return _FakeHTTPResponse({"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(OpenAICompatibleProvider, "_open_request", _capture_open)

    msgs = [
        {"role": "system", "content": "你是审校员"},
        {"role": "user", "content": "第一轮问题"},
        {"role": "assistant", "content": "第一轮答复"},
        {"role": "user", "content": "第二轮追问"},
    ]
    req = ModelRequest(task="group_chat_turn", prompt="fallback", messages=msgs)

    chat = OpenAICompatibleProvider(
        base_url="https://example.com/v1",
        model="gpt-5-mini",
        api_key="sk-test",
        endpoint_kind=OPENAI_CHAT_COMPLETIONS,
    )
    chat.generate(req)
    assert captured_payloads[-1]["messages"] == msgs

    anth = OpenAICompatibleProvider(
        base_url="https://example.com",
        model="claude-sonnet-4",
        api_key="sk-test",
        endpoint_kind=ANTHROPIC_MESSAGES,
    )
    anth.generate(req)
    assert captured_payloads[-1]["system"] == "你是审校员"
    assert captured_payloads[-1]["messages"] == msgs[1:]

    resp = OpenAICompatibleProvider(
        base_url="https://example.com/v1",
        model="gpt-5-mini",
        api_key="sk-test",
        endpoint_kind=OPENAI_RESPONSES,
    )
    resp.generate(req)
    assert captured_payloads[-1]["instructions"] == "你是审校员"
    assert captured_payloads[-1]["input"] == msgs[1:]


def test_snapshot_scales_with_context_window() -> None:
    from backend.group_chat_context import build_readonly_project_snapshot, snapshot_section_limit

    assert snapshot_section_limit(None) == 2600
    assert snapshot_section_limit(32_000) == 2600
    assert snapshot_section_limit(64_000) == 6000
    assert snapshot_section_limit(128_000) == 12_000
    assert snapshot_section_limit(256_000) == 24_000

    class _LongChapterStore:
        def list_chapters(self) -> list[dict[str, Any]]:
            return [
                {
                    "id": "ch_1",
                    "title": "长章节",
                    "note_path": "ch1.md",
                    "status": "draft",
                    "content": "这是一段很长的正文内容用于测试窗口缩放。" * 800,
                }
            ]

    small = build_readonly_project_snapshot(
        "proj-1",
        allowed_tools=["read_chapters"],
        story_store=_LongChapterStore(),
        chapter_id="ch_1",
        context_window=32_000,
    )
    large = build_readonly_project_snapshot(
        "proj-1",
        allowed_tools=["read_chapters"],
        story_store=_LongChapterStore(),
        chapter_id="ch_1",
        context_window=128_000,
    )
    assert len(large) > len(small) * 2


def test_compact_actor_messages_summarizes_older_history_without_touching_db() -> None:
    from backend.group_chat_context import compact_actor_messages

    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"第{i}条历史讨论：" + ("设定细节" * 180)}
        for i in range(12)
    ]
    compacted, meta = compact_actor_messages(
        "系统指令：保持客观",
        history,
        context_window=4096,
        max_output_tokens=512,
    )
    assert meta["compacted"] is True
    assert meta["dropped_count"] > 0
    assert compacted[0]["role"] == "system"
    assert compacted[0]["content"] == "系统指令：保持客观"
    # Summary message injected before recent turns
    assert any("自动摘要" in m["content"] for m in compacted[1:])
    # Most recent turn preserved verbatim
    assert compacted[-1]["content"] == history[-1]["content"]


def test_default_actor_invoker_sends_multiturn_messages_and_retries_on_overflow(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from backend.http.routers import simulations as sim_router

    sim_store = SimulationStore(tmp_path / "sim.sqlite3")
    monkeypatch.setattr(sim_router, "simulation_store_for_runtime", lambda: sim_store)
    monkeypatch.setattr(sim_router, "get_story_store", lambda _pid: _FakePOVStoryStore())
    monkeypatch.setattr(
        sim_router,
        "resolve_endpoint_for_agent",
        lambda *_a, **_kw: {
            "provider": "openai",
            "model": "gpt-5-mini",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test",
            "timeout_seconds": 30.0,
            "endpoint_kind": "openai-chat-completions",
            "context_window": 32_000,
            "max_output_tokens": 1024,
            "reasoning_effort": "none",
            "temperature": None,
            "top_p": None,
            "fallback_used": False,
            "fallback_from": "",
        },
    )

    calls: list[ModelRequest] = []

    class _OverflowOnceProvider:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def generate(self, req: ModelRequest):
            calls.append(req)
            if len(calls) == 1:
                raise ModelServiceError("provider_context_overflow: maximum context length exceeded")
            return SimpleNamespace(text="压缩后回复成功")

    monkeypatch.setattr(sim_router, "OpenAICompatibleProvider", _OverflowOnceProvider)

    member = SimulationCastMember(actor_id="ag_a", role_kind="analyst", name="审校员")
    invoker = sim_router._default_actor_invoker("proj-pov", member)
    msgs = [
        {"role": "system", "content": "房间背景"},
        {"role": "user", "content": "第一条消息" + ("长" * 200)},
        {"role": "assistant", "content": "第二条消息" + ("长" * 200)},
        {"role": "user", "content": "请总结风险"},
    ]
    res = asyncio.run(invoker(member, msgs, {"room_mode": "group_chat", "title": "测试室"}))
    assert res["public_text"] == "压缩后回复成功"
    assert len(calls) == 2
    assert calls[0].messages is not None
    assert calls[0].messages[0]["role"] == "system"
    assert any(m["role"] == "user" and "请总结风险" in m["content"] for m in calls[0].messages)
    assert any(m["role"] == "assistant" and "第二条消息" in m["content"] for m in calls[0].messages)
    assert any("自动摘要" in m["content"] for m in (calls[1].messages or ()))


# ---------------------------------------------------------------------------
# P0-2: Controlled CoreHarness tool loop in group chat
# ---------------------------------------------------------------------------


def test_filter_group_chat_harness_tools_excludes_unsafe_tools() -> None:
    from backend.agent_environment import filter_group_chat_harness_tools
    from backend.agent_tools import build_story_tool_registry

    registry = build_story_tool_registry()
    safe_tools = filter_group_chat_harness_tools(
        registry,
        [
            "read_chapters",
            "read_story_entities",
            "read_blueprint",
            "propose_story_changes",
            "propose_blueprint_changes",
            "run_bash",
            "write_file",
        ],
    )
    assert "read_chapter" in safe_tools
    assert "list_story_entities" in safe_tools
    assert "read_blueprint" in safe_tools
    assert "stage_entity_change" in safe_tools
    assert "stage_blueprint_proposal" in safe_tools

    # Strictly forbidden tools must never appear
    forbidden = {
        "list_directory",
        "read_file",
        "read_document",
        "search_files",
        "write_file",
        "apply_patch",
        "run_bash",
        "git_status",
        "git_diff",
        "delegate_readonly_analysis",
        "delegate_staged_task",
        "ask_user_question",
        "ask_story_direction",
        "apply_story_proposals",
        "write_entity_change",
        "propose_agent_memory",
        "forget_agent_memory",
    }
    assert safe_tools.isdisjoint(forbidden)
    for name in safe_tools:
        defn = registry.get(name)
        assert defn is not None
        assert defn.access in {"read", "propose"}, f"unsafe access {defn.access} on {name}"
        assert defn.category not in {"mcp.external", "plugin"}


def test_group_chat_invoker_uses_controlled_harness_when_stream_fn_available(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from backend.agent_core.events import MessageEnd, MessageStart
    from backend.agent_core.types import AssistantMessage, StopReason, TextContent, ToolCall
    from backend.http.routers import simulations as sim_router
    from backend.story_state import StoryStateStore

    vault = tmp_path / "vault"
    vault.mkdir()
    story_store = StoryStateStore(vault, project_id="proj-h")
    story_store.create_entity(kind="character", name="沈清", summary="关键证人")
    sim_store = SimulationStore(vault / ".storyide" / "sim.sqlite3")
    monkeypatch.setattr(sim_router, "simulation_store_for_runtime", lambda: sim_store)
    monkeypatch.setattr(sim_router, "get_story_store", lambda _pid: story_store)
    monkeypatch.setattr(
        sim_router,
        "resolve_endpoint_for_agent",
        lambda *_a, **_kw: {
            "provider": "openai",
            "model": "gpt-5-mini",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test",
            "timeout_seconds": 30.0,
            "endpoint_kind": "openai-chat-completions",
            "context_window": 64_000,
            "max_output_tokens": 1024,
            "reasoning_effort": "none",
            "temperature": None,
            "top_p": None,
            "fallback_used": False,
            "fallback_from": "",
        },
    )

    step_count = 0

    class _FakeStream:
        def __init__(self, msg: AssistantMessage) -> None:
            self._msg = msg

        def __aiter__(self):
            async def _gen():
                yield MessageStart(message=self._msg)
                yield MessageEnd(message=self._msg)

            return _gen()

        async def result(self) -> AssistantMessage:
            return self._msg

    def _fake_stream_fn(_model: Any, context: Any, _options: Any = None) -> _FakeStream:
        nonlocal step_count
        step_count += 1
        if step_count == 1:
            msg = AssistantMessage(
                content=[ToolCall(id="tc_1", name="list_story_entities", arguments={})],
                stop_reason=StopReason.TOOL_USE,
            )
            return _FakeStream(msg)
        # Second turn must see the tool result containing 沈清
        raw_transcript = json.dumps([str(getattr(m, "content", "")) for m in context.messages], ensure_ascii=False)
        assert "沈清" in raw_transcript
        msg = AssistantMessage(
            content=[TextContent(text="已核查资料库，发现角色沈清（关键证人）。")],
            stop_reason=StopReason.STOP,
        )
        return _FakeStream(msg)

    member = SimulationCastMember(
        actor_id="ag_reader",
        role_kind="analyst",
        name="资料审校",
        allowed_tools=("read_story_entities",),
    )
    invoker = sim_router._default_actor_invoker("proj-h", member)
    res = asyncio.run(
        invoker(
            member,
            [{"role": "user", "content": "请查一下角色沈清"}],
            {
                "room_mode": "group_chat",
                "title": "审校群",
                "harness_stream_fn": _fake_stream_fn,
            },
        )
    )
    assert step_count == 2
    assert "沈清" in res["public_text"]
    assert res["model_requests_used"] == 2


# ---------------------------------------------------------------------------
# P1-1: fanout_gather true concurrency + single-actor fault tolerance
# ---------------------------------------------------------------------------


def test_fanout_gather_runs_concurrently_and_tolerates_single_failure(tmp_path: Path) -> None:
    arrived: set[str] = set()
    both_entered = asyncio.Event()
    in_flight = 0
    max_in_flight = 0

    async def parallel_invoker(actor: SimulationCastMember, _messages: list[dict[str, Any]], _ctx: Any) -> dict[str, Any]:
        nonlocal in_flight, max_in_flight
        if actor.actor_id in {"a", "b", "c"}:
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            arrived.add(actor.actor_id)
            if len(arrived) >= 3:
                both_entered.set()
            try:
                await asyncio.wait_for(both_entered.wait(), timeout=2.0)
            finally:
                in_flight -= 1
            if actor.actor_id == "b":
                raise RuntimeError("actor_b_timeout")
        return {"public_text": f"{actor.name} 回复"}

    sim_store = SimulationStore(tmp_path / "sim.sqlite3")
    runner = SimulationRunner(sim_store, actor_invoker=parallel_invoker)

    async def _run() -> None:
        room = await runner.create_room(
            project_id="proj-1",
            title="并发测试",
            room_mode="simulation",
            topology_kind="fanout_gather",
            max_rounds=1,
            cast=[
                {"actor_id": "director", "role_kind": "director", "name": "导演"},
                {"actor_id": "a", "role_kind": "character", "name": "甲", "entity_id": "ent_a"},
                {"actor_id": "b", "role_kind": "character", "name": "乙", "entity_id": "ent_b"},
                {"actor_id": "c", "role_kind": "character", "name": "丙", "entity_id": "ent_c"},
            ],
        )
        s1 = await runner.step(project_id="proj-1", group_id=room["group_id"])
        assert max_in_flight == 3
        # Deterministic ordering matches pending_actors
        assert s1["actor_ids"] == ["a", "b", "c"]
        # Partial success preserved instead of discarding a & c
        assert s1["status"] == "partial"
        assert len(s1["failed_actors"]) == 1
        assert s1["failed_actors"][0]["actor_id"] == "b"
        assert "actor_b_timeout" in s1["failed_actors"][0]["error"]

        events = await runner.read_stage_events(project_id="proj-1", group_id=room["group_id"])
        public_actors = [
            e["value"]["actor_id"]
            for e in events
            if e["key"].startswith("turn:")
        ]
        assert public_actors == ["a", "c"]

        # Gather phase still advances cleanly!
        s2 = await runner.step(project_id="proj-1", group_id=room["group_id"])
        assert s2["actor_ids"] == ["director"]
        assert s2["group_status"] == "completed"

    asyncio.run(_run())


def test_fanout_gather_all_fail_marks_room_failed(tmp_path: Path) -> None:
    async def failing_invoker(actor: SimulationCastMember, _messages: list[dict[str, Any]], _ctx: Any) -> dict[str, Any]:
        raise RuntimeError(f"{actor.actor_id}_boom")

    sim_store = SimulationStore(tmp_path / "sim.sqlite3")
    runner = SimulationRunner(sim_store, actor_invoker=failing_invoker)

    async def _run() -> None:
        room = await runner.create_room(
            project_id="proj-1",
            title="全失败测试",
            room_mode="simulation",
            topology_kind="fanout_gather",
            max_rounds=1,
            cast=[
                {"actor_id": "director", "role_kind": "director", "name": "导演"},
                {"actor_id": "a", "role_kind": "character", "name": "甲", "entity_id": "ent_a"},
                {"actor_id": "b", "role_kind": "character", "name": "乙", "entity_id": "ent_b"},
            ],
        )
        s1 = await runner.step(project_id="proj-1", group_id=room["group_id"])
        assert s1["status"] == "failed"
        assert len(s1["failed_actors"]) == 2
        binding = sim_store.get_binding("proj-1", room["group_id"])
        assert binding is not None and binding["status"] == "failed"

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# P1-2: POV cognition projection anti-spoiler in group chat
# ---------------------------------------------------------------------------


def test_group_chat_snapshot_enforces_pov_belief_projection_and_fail_closed() -> None:
    from backend.group_chat_context import build_readonly_project_snapshot

    store = _FakePOVStoryStore(support_scope=True)
    pov_snap = build_readonly_project_snapshot(
        "proj-pov",
        allowed_tools=["read_chapters", "read_story_entities", "read_blueprint", "check_continuity"],
        story_store=store,
        chapter_id="ch_1",
        viewer_entity_id="ent_public",
    )
    # Allowed public info & confirmed fact visible
    assert "陆沉" in pov_snap
    assert "边城孤儿" in pov_snap
    # Misbelieved fact MUST project believed content, NEVER canonical truth
    assert "毒药是店小二误放的" in pov_snap
    assert "毒药其实是顾宁所下" not in pov_snap
    # Secret entity/fact/thread/future chapter/blueprint MUST NOT leak
    assert "密室毒药" not in pov_snap
    assert "幕后黑手是父亲" not in pov_snap
    assert "父亲才是真凶" not in pov_snap
    assert "未来大反转" not in pov_snap
    assert "凶手其实就是陆沉的父亲" not in pov_snap
    assert "秘密蓝图" not in pov_snap
    assert "未来第三卷主角背叛" not in pov_snap

    # Fail-closed when story_store lacks record_scope
    class _NoScopeStore:
        list_chapters = _FakePOVStoryStore.list_chapters
        list_entities = _FakePOVStoryStore.list_entities
        list_facts = _FakePOVStoryStore.list_facts
        list_threads = _FakePOVStoryStore.list_threads
        blueprint_service = _FakePOVStoryStore.blueprint_service
        evaluate_thread_payoff_windows = _FakePOVStoryStore.evaluate_thread_payoff_windows

    fc_snap = build_readonly_project_snapshot(
        "proj-pov",
        allowed_tools=["read_chapters", "read_story_entities", "read_blueprint", "check_continuity"],
        story_store=_NoScopeStore(),
        chapter_id="ch_1",
        viewer_entity_id="ent_public",
    )
    assert "第一章 暗涌" in fc_snap
    assert "顾宁暗中在酒里下了毒" not in fc_snap
    assert "密室毒药" not in fc_snap
    assert "毒药其实是顾宁所下" not in fc_snap
    assert "秘密蓝图" not in fc_snap


# ---------------------------------------------------------------------------
# P2-1: Single-chat custom agent verifier_id execution & event reporting
# ---------------------------------------------------------------------------


def test_single_chat_custom_agent_runs_verifier_id_and_reports_results(tmp_path: Path) -> None:
    from backend.agent_service import AgentService, _StreamPhaseState
    from backend.agent_store import AgentStore
    from backend.agent_tool_contracts import AgentToolContext
    from backend.agent_tools import build_story_tool_registry
    from backend.story_state import StoryStateStore

    vault = tmp_path / "vault"
    vault.mkdir()
    story_store = StoryStateStore(vault, project_id="proj-v")
    bp = story_store.blueprint_service()
    cur = bp.current("book")
    draft = bp.save_draft(
        scope_key="book",
        content={"style_profile": {"custom_banned_phrases": ["禁忌套话"]}},
        base_content_hash=cur["content_hash"],
        base_adopted_revision_id=cur["adopted_revision_id"],
        base_book_revision_id=cur["adopted_revision_id"],
        operation_id="op_draft_1",
    )
    bp.adopt(
        draft_id=draft["draft_id"],
        expected_draft_revision=draft["revision"],
        expected_current_hash=cur["content_hash"],
        expected_adopted_revision_id=cur["adopted_revision_id"],
        operation_id="op_adopt_1",
    )

    agent_store = AgentStore(story_store)
    session = agent_store.create_session(title="custom")
    turn = agent_store.create_turn(session["id"], prompt="写一段", request_id="req_v1")
    attempt_id = turn.get("current_attempt_id") or turn.get("active_attempt_id")
    if not attempt_id:
        with agent_store._connect() as conn:
            row = conn.execute(
                "SELECT id FROM agent_v2_attempts WHERE turn_id = ? ORDER BY attempt_no DESC LIMIT 1",
                (turn["id"],),
            ).fetchone()
            attempt_id = str(row["id"])
    service = AgentService(lambda _pid: story_store, lambda _pid: vault)
    attempt = agent_store.claim_attempt(attempt_id, worker_id=service.worker_id, lease_seconds=60.0)
    assert attempt is not None

    ctx = AgentToolContext(
        project_id="proj-v",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=str(attempt["run_id"]),
        attempt_id=str(attempt["id"]),
        store=story_store,
        notes_root=vault,
        context_snapshot={"_custom_agent_verifier_id": "no_forbidden_terms,continuity_refs"},
    )
    published: list[dict[str, Any]] = []
    service._publish = lambda _pid, _sid, ev: published.append(ev)  # type: ignore[method-assign]

    raw_output = "这是一段包含禁忌套话但没有任何引用的正文。"
    fake_result = SimpleNamespace(
        output=raw_output,
        messages=[{"role": "user", "content": "写一段"}, {"role": "assistant", "content": raw_output}],
        pending=None,
        usage={},
        exposure_manifest=None,
    )
    state = _StreamPhaseState(
        assistant_text=[raw_output],
        usage={},
        result_history=[],
        continuation_checkpoint=None,
        completion_payload={"text": raw_output},
        deferred_events=[],
        assistant_delta_buffer=[],
        assistant_delta_first_emitted=False,
        assistant_delta_flush_task=None,
        assistant_delta_flush_error=None,
        thinking_delta_buffer=[],
        thinking_delta_flush_task=None,
        thinking_delta_flush_error=None,
        heartbeat_task=None,
        context_consumption_payload={},
        context_consumption_recorded=False,
    )

    asyncio.run(
        service._settle_run_result(
            result=fake_result,
            store=agent_store,
            registry=build_story_tool_registry(),
            context=ctx,
            run_id=str(attempt["run_id"]),
            session_id=session["id"],
            turn_id=turn["id"],
            attempt_id=str(attempt["id"]),
            lease_token=str(attempt["lease_token"]),
            project_id="proj-v",
            state=state,
            turn=turn,
            frozen_artifact_spec=None,
        )
    )
    # Must NOT mutate final output text
    turns = agent_store.list_turns(session["id"])
    assert turns[0]["assistant_text"] == raw_output
    completed = [e for e in published if e.get("type") == "run_finished"]
    assistant_ev = [e for e in published if e.get("type") == "assistant_message_completed"]
    assert completed and assistant_ev
    for ev in (completed[-1], assistant_ev[-1]):
        payload = ev["payload"]
        assert payload["verifiers_passed"] is False
        by_id = {vr["id"]: vr for vr in payload["verifier_results"]}
        assert by_id["no_forbidden_terms"]["passed"] is False
        assert "禁忌套话" in by_id["no_forbidden_terms"]["detail"]
        assert by_id["continuity_refs"]["passed"] is False


# ---------------------------------------------------------------------------
# P2-2: memory_write_mode (read_only / ask / auto) enforcement & isolation
# ---------------------------------------------------------------------------


def test_custom_memory_always_uses_the_server_resolved_project_notes_root(tmp_path: Path) -> None:
    from backend.agent_tool_contracts import AgentToolContext
    from backend.agent_tool_memory import _custom_agent_env
    from backend.story_state import StoryStateStore

    current = tmp_path / "project"
    previous = tmp_path / "old-project"
    context = AgentToolContext(
        project_id="alpha", session_id="session", turn_id="turn", run_id="run", attempt_id="attempt",
        notes_root=current, store=StoryStateStore(tmp_path, project_id="alpha"),
        context_snapshot={"_custom_agent_id": "editor", "_agent_env_root": str(previous)},
    )
    env = _custom_agent_env(context)
    assert env.vault_root == current
    assert not previous.exists()


def test_memory_write_mode_read_only_ask_auto_and_isolation(tmp_path: Path) -> None:
    from backend.agent_tool_contracts import AgentToolContext
    from backend.agent_tool_outcomes import ToolDeferred, ToolRejected
    from backend.agent_tools import build_story_tool_registry
    from backend.story_state import StoryStateStore

    vault = tmp_path / "vault"
    vault.mkdir()
    story_store = StoryStateStore(vault, project_id="proj-m")
    registry = build_story_tool_registry()
    args = {
        "kind": "preference",
        "title": "偏好",
        "content": "偏好简洁对白",
        "record_refs": [],
    }

    def _ctx(agent_id: str, mode: str, *, auth_mode: str = "auto", defer: bool = True) -> AgentToolContext:
        return AgentToolContext(
            project_id="proj-m",
            session_id="s1",
            turn_id="t1",
            run_id="r1",
            attempt_id="a1",
            store=story_store,
            notes_root=vault,
            authorization_mode=auth_mode,
            defer_unapproved=defer,
            context_snapshot={
                "_custom_agent_id": agent_id,
                "_agent_memory_write_mode": mode,
                "_agent_env_root": str(vault),
                "tool_exposure_manifest": {"selected_tool_names": ["propose_agent_memory", "forget_agent_memory"]},
            },
        )

    # read_only: strictly rejected even in full mode
    with pytest.raises(ToolRejected, match="read_only"):
        asyncio.run(registry.invoke_tool_neutral("propose_agent_memory", _ctx("ag_ro", "read_only", auth_mode="full"), "c1", args))
    assert not AgentEnvironment(vault, "ag_ro").list_facts()

    # ask: requires approval even when session authorization_mode is auto/full
    with pytest.raises(ToolDeferred):
        asyncio.run(registry.invoke_tool_neutral("propose_agent_memory", _ctx("ag_ask", "ask", auth_mode="auto", defer=True), "c2", args))
    assert not AgentEnvironment(vault, "ag_ask").list_facts()

    # auto: writes directly to that agent's isolated AgentEnvironment ONLY
    res = asyncio.run(registry.invoke_tool_neutral("propose_agent_memory", _ctx("ag_auto", "auto", auth_mode="auto"), "c3", args))
    assert res["status"] == "saved"
    assert res["agent_id"] == "ag_auto"
    facts_auto = AgentEnvironment(vault, "ag_auto").list_facts()
    assert len(facts_auto) == 1
    assert "偏好简洁对白" in facts_auto[0]["text"]
    # Isolation: another agent & default env untouched
    assert not AgentEnvironment(vault, "ag_other").list_facts()
    assert not AgentEnvironment(vault, "default").list_facts()


def test_group_chat_memory_note_respects_memory_write_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from backend.http.routers import simulations as sim_router

    vault = tmp_path / "vault"
    vault.mkdir()
    sim_store = SimulationStore(vault / ".storyide" / "sim.sqlite3")
    ro_agent = sim_store.create_agent(
        project_id="proj-gm",
        name="只读员",
        role_kind="analyst",
        context_policy={"memory_write_mode": "read_only"},
    )
    auto_agent = sim_store.create_agent(
        project_id="proj-gm",
        name="自记员",
        role_kind="analyst",
        context_policy={"memory_write_mode": "auto"},
    )
    monkeypatch.setattr(sim_router, "simulation_store_for_runtime", lambda: sim_store)
    monkeypatch.setattr(sim_router, "get_story_store", lambda _pid: _FakePOVStoryStore())
    monkeypatch.setattr(
        sim_router, "_agent_env", lambda _store, agent_id, _pid=None: AgentEnvironment(vault, agent_id)
    )
    monkeypatch.setattr(
        sim_router,
        "resolve_endpoint_for_agent",
        lambda *_a, **_kw: {
            "provider": "openai",
            "model": "gpt-5-mini",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test",
            "timeout_seconds": 30.0,
            "endpoint_kind": "openai-chat-completions",
            "context_window": 32_000,
            "max_output_tokens": 512,
            "reasoning_effort": "none",
            "temperature": None,
            "top_p": None,
            "fallback_used": False,
            "fallback_from": "",
        },
    )

    class _MemoryNoteProvider:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def generate(self, _req: ModelRequest):
            return SimpleNamespace(
                text=json.dumps({"public_text": "记录一下", "memory_note": "重要线索A"}, ensure_ascii=False)
            )

    monkeypatch.setattr(sim_router, "OpenAICompatibleProvider", _MemoryNoteProvider)

    ro_member = SimulationCastMember(actor_id=ro_agent["agent_id"], role_kind="analyst", name="只读员")
    ro_res = asyncio.run(sim_router._default_actor_invoker("proj-gm", ro_member)(ro_member, [{"role": "user", "content": "hi"}], {"room_mode": "group_chat"}))
    assert "这个成员只能查看记忆，本次笔记没有保存。" in ro_res["resource_warnings"]
    assert not AgentEnvironment(vault, ro_agent["agent_id"]).list_facts()

    auto_member = SimulationCastMember(actor_id=auto_agent["agent_id"], role_kind="analyst", name="自记员")
    asyncio.run(sim_router._default_actor_invoker("proj-gm", auto_member)(auto_member, [{"role": "user", "content": "hi"}], {"room_mode": "group_chat"}))
    auto_facts = AgentEnvironment(vault, auto_agent["agent_id"]).list_facts()
    assert len(auto_facts) == 1
    assert "重要线索A" in auto_facts[0]["text"]
    assert not AgentEnvironment(vault, ro_agent["agent_id"]).list_facts()


# ---------------------------------------------------------------------------
# P2-3: Member-level max_requests accounting & circuit breaker
# ---------------------------------------------------------------------------


def test_actor_max_requests_enforced_in_simulation_and_group_chat(tmp_path: Path) -> None:
    calls: dict[str, int] = {}

    async def counting_invoker(actor: SimulationCastMember, _messages: list[dict[str, Any]], _ctx: Any) -> dict[str, Any]:
        calls[actor.actor_id] = calls.get(actor.actor_id, 0) + 1
        return {"public_text": f"{actor.name} 第{calls[actor.actor_id]}次发言"}

    sim_store = SimulationStore(tmp_path / "sim.sqlite3")
    runner = SimulationRunner(sim_store, actor_invoker=counting_invoker)

    async def _run() -> None:
        # Simulation theater: actor a has max_requests=1
        sim_room = await runner.create_room(
            project_id="proj-b",
            title="预算推演",
            room_mode="simulation",
            topology_kind="round_robin",
            max_rounds=4,
            cast=[
                {"actor_id": "a", "role_kind": "character", "name": "甲", "entity_id": "ent_a", "max_requests": 1},
                {"actor_id": "b", "role_kind": "character", "name": "乙", "entity_id": "ent_b", "max_requests": 4},
            ],
        )
        s1 = await runner.step(project_id="proj-b", group_id=sim_room["group_id"])
        assert s1["status"] == "completed"
        s2 = await runner.step(project_id="proj-b", group_id=sim_room["group_id"])
        assert s2["status"] == "completed"
        # Third step tries actor a again -> MUST trip budget circuit breaker
        s3 = await runner.step(project_id="proj-b", group_id=sim_room["group_id"])
        assert s3["status"] == "failed"
        assert s3["budget_exhausted"] is True
        assert calls["a"] == 1

        # Group chat: actor g1 has max_requests=1
        gc_room = await runner.create_room(
            project_id="proj-b",
            title="预算群聊",
            room_mode="group_chat",
            topology_kind="round_robin",
            max_rounds=3,
            cast=[
                {"actor_id": "g1", "role_kind": "analyst", "name": "限额员", "max_requests": 1},
            ],
        )
        r1 = await runner.send_message(project_id="proj-b", group_id=gc_room["group_id"], text="第一问")
        assert r1["status"] == "completed"
        assert calls["g1"] == 1
        r2 = await runner.send_message(project_id="proj-b", group_id=gc_room["group_id"], text="第二问")
        assert calls["g1"] == 1
        assert "g1" in r2.get("budget_exhausted_actors", [])
        events = await runner.read_stage_events(project_id="proj-b", group_id=gc_room["group_id"])
        assert any(e["value"].get("event_type") == "actor_budget_exhausted" and e["value"].get("actor_id") == "g1" for e in events)

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# P2-4: agent_harness.py stale quota wording aligned with child-policy-v4
# ---------------------------------------------------------------------------


def test_agent_harness_team_prompt_aligned_with_child_policy_v4() -> None:
    text = Path("backend/agent_harness.py").read_text(encoding="utf-8")
    assert "up to 16 model requests per child" not in text
    assert "64" in text and "12" in text
    assert "default 48" in text
