"""Regression tests for Stage 2 routing UX, dynamic protocol injection, cache stability, and performance."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from backend.agent_core.messages import get_current_tools
from backend.agent_core.types import (
    AssistantMessage,
    StopReason,
    SystemMessage,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)
from backend.agent_harness import instructions_for
from backend.agent_runtime.runner import (
    CoreHarness,
    _inherited_readonly_capability_groups,
)
from backend.agent_runtime.tool_exposure import (
    build_tool_exposure_manifest,
    tool_exposure_fingerprints,
)
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_routing import (
    ALWAYS_ON_TOOL_NAMES,
    ROUTING_CAPABILITIES,
    route_agent_tools,
)
from backend.agent_tools import build_story_tool_registry


class _FakeStore:
    def list_proposals(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return []

    def chapter_id_by_note_path(self) -> dict[str, str]:
        return {}


class _FakeEventStream:
    def __init__(self, message: AssistantMessage) -> None:
        self._message = message

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        yield {"type": "done", "message": self._message}

    async def result(self) -> AssistantMessage:
        return self._message


def _make_context(
    tmp_path: Path,
    *,
    allowed_tool_names: frozenset[str] | None = None,
    available_tool_names: frozenset[str] | None = None,
    authorization_mode: str = "auto",
    context_snapshot: dict[str, Any] | None = None,
) -> AgentToolContext:
    return AgentToolContext(
        project_id="proj-1",
        session_id="sess-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="att-1",
        store=_FakeStore(),  # type: ignore[arg-type]
        notes_root=tmp_path,
        workspace_root=tmp_path,
        allowed_tool_names=allowed_tool_names,
        available_tool_names=available_tool_names,
        authorization_mode=authorization_mode,
        context_snapshot=dict(context_snapshot or {}),
    )


# ---------------------------------------------------------------------------
# 1. [#14] artifact.read is always-on with no story.context dependency
# ---------------------------------------------------------------------------


def test_artifact_read_is_always_on_and_detached_from_story_context():
    assert "artifact.read" in ALWAYS_ON_TOOL_NAMES

    caps = {item.id: item for item in ROUTING_CAPABILITIES}
    assert caps["context.artifact"].requires == ()

    definitions = build_story_tool_registry().visible_definitions()
    # Unrelated greeting gets artifact.read without story.context.
    chat_decision = route_agent_tools("你好", definitions, mode="routed")
    assert "artifact.read" in chat_decision.tool_names
    assert "story.context" not in chat_decision.capability_ids
    assert "get_current_context" not in chat_decision.tool_names

    # Workspace-only task also gets artifact.read without pulling in story.context.
    ws_decision = route_agent_tools("检查 git status 差异", definitions, mode="routed")
    assert "artifact.read" in ws_decision.tool_names
    assert "story.context" not in ws_decision.capability_ids


# ---------------------------------------------------------------------------
# 2. [#13] Dynamic capability settlement injects compact domain protocols
# ---------------------------------------------------------------------------


def test_tool_protocol_notes_for_covers_expanded_tools_and_excludes_initial():
    from backend.agent_harness import tool_protocol_notes_for

    notes = tool_protocol_notes_for(
        ["write_relationship_change", "write_entity_change"],
        exclude_tool_names=["get_current_context"],
    )
    joined = "\n".join(notes)
    assert "list_story_relation_types" in joined
    assert "affected.entity_id" in joined

    # Already covered in initial_tool_names -> omitted to avoid duplication.
    deduped = tool_protocol_notes_for(
        ["write_relationship_change", "write_entity_change"],
        exclude_tool_names=["stage_relationship_change", "stage_entity_change"],
    )
    assert deduped == ()

    # Blueprint scope protocol excluded inside artifact workflows.
    bp_notes = tool_protocol_notes_for(
        ["stage_blueprint_proposal"], artifact_workflow=False
    )
    assert any("chapter:<id>" in n for n in bp_notes)
    assert (
        tool_protocol_notes_for(
            ["stage_blueprint_proposal"], artifact_workflow=True
        )
        == ()
    )


def test_dynamic_expansion_settlement_injects_protocol_without_changing_initial_instructions(
    tmp_path: Path,
):
    registry = build_story_tool_registry()
    turn1 = AssistantMessage(
        role="assistant",
        content=[
            ToolCall(
                id="call-expand-write",
                name="request_tool_capabilities",
                arguments={"groups": ["materials.write"]},
            )
        ],
        stop_reason=StopReason.TOOL_USE,
    )
    turn2 = AssistantMessage(
        role="assistant",
        content=[TextContent(text="ok")],
        stop_reason=StopReason.STOP,
    )
    responses = [turn1, turn2]
    turn_transcripts: list[list[Any]] = []

    async def stream_fn(_model: Any, transcript: Any, _options: Any = None):
        turn_transcripts.append(list(getattr(transcript, "messages", ())))
        return _FakeEventStream(responses.pop(0))

    harness = CoreHarness(registry, stream_fn=stream_fn, routing_mode="routed")
    ctx = _make_context(
        tmp_path,
        available_tool_names=frozenset(d.name for d in registry.visible_definitions()),
        authorization_mode="auto",
    )
    events: list[Any] = []

    async def on_event(ev: Any) -> None:
        events.append(ev)

    outcome = asyncio.run(harness.run(prompt="你好", context=ctx, on_event=on_event))
    assert outcome.status == "completed", outcome.detail
    assert len(turn_transcripts) == 2

    # First-turn system message must NOT contain materials.write protocol.
    turn1_sys = "\n".join(
        str(m.content) for m in turn_transcripts[0] if isinstance(m, SystemMessage)
    )
    assert "list_story_relation_types" not in turn1_sys

    # Turn-2 settlement system message MUST include compact protocols for newly activated write tools.
    settlement_msgs = [
        str(m.content)
        for m in turn_transcripts[1]
        if isinstance(m, SystemMessage) and str(m.content).startswith("能力声明结算：")
    ]
    assert settlement_msgs, "expected settlement system message on turn 2"
    settlement_text = "\n".join(settlement_msgs)
    assert "materials.write" in settlement_text
    assert "list_story_relation_types" in settlement_text
    assert "affected.entity_id" in settlement_text


# ---------------------------------------------------------------------------
# 3. [#12] materials.read.resources compatibility + long-context readonly retention
# ---------------------------------------------------------------------------


def test_expand_materials_read_includes_resources_optionally(tmp_path: Path):
    registry = build_story_tool_registry()
    harness = CoreHarness(registry, stream_fn=None, routing_mode="routed")
    ctx = _make_context(
        tmp_path,
        available_tool_names=frozenset(d.name for d in registry.visible_definitions()),
        authorization_mode="auto",
    )
    exposed, _tools, manifest = asyncio.run(harness._prepare_exposure(ctx, "你好"))
    _next_ctx, _next_tools, next_manifest, added, outcomes = harness._expand_exposure(
        exposed, manifest, ["materials.read"]
    )
    assert outcomes["materials.read"] is True
    assert "get_entity_resources" in next_manifest.selected_tool_names
    assert "get_entity_resources" in added

    # If materials.read.resources is hidden by allowed_tool_names, the other
    # four sub-groups still expand cleanly instead of failing the whole request.
    restricted_allowed = frozenset(
        d.name
        for d in registry.visible_definitions()
        if d.name != "get_entity_resources"
    )
    restricted_ctx = _make_context(
        tmp_path,
        allowed_tool_names=restricted_allowed,
        available_tool_names=restricted_allowed,
        authorization_mode="auto",
    )
    r_exposed, _r_tools, r_manifest = asyncio.run(
        harness._prepare_exposure(restricted_ctx, "你好")
    )
    _rn_ctx, _rn_tools, rn_manifest, _r_added, r_outcomes = harness._expand_exposure(
        r_exposed, r_manifest, ["materials.read"]
    )
    assert r_outcomes["materials.read"] is True
    assert "get_material_detail" in rn_manifest.selected_tool_names
    assert "get_entity_resources" not in rn_manifest.selected_tool_names


def test_long_context_retains_previous_turn_strictly_readonly_groups_only(
    tmp_path: Path,
):
    registry = build_story_tool_registry()
    visible_defs = registry.visible_definitions()
    visible_names = {d.name for d in visible_defs}
    # Construct a history with substantial context (> 12 messages) where the
    # previous turn expanded BOTH a strictly read-only group AND a write group.
    filler_messages: list[Any] = []
    for idx in range(6):
        filler_messages.append(UserMessage(content=f"前情讨论 {idx}：" + "细节" * 100))
        filler_messages.append(
            AssistantMessage(
                role="assistant",
                content=[TextContent(text=f"回复 {idx}：" + "分析" * 100)],
                stop_reason=StopReason.STOP,
            )
        )
    history = [
        *filler_messages,
        UserMessage(content="查一下人物关系"),
        AssistantMessage(
            role="assistant",
            content=[
                ToolCall(
                    id="c-prev-disc",
                    name="request_tool_capabilities",
                    arguments={"groups": ["materials.read.relationships", "materials.write"]},
                )
            ],
            stop_reason=StopReason.TOOL_USE,
        ),
        ToolResultMessage(
            tool_call_id="c-prev-disc",
            tool_name="request_tool_capabilities",
            content=[TextContent(text="ok")],
            details={
                "capability_statuses": [
                    {"capability": "materials.read.relationships", "declaration_state": "active"},
                    {"capability": "materials.write", "declaration_state": "active"},
                ]
            },
        ),
        AssistantMessage(
            role="assistant",
            content=[TextContent(text="关系已查询")],
            stop_reason=StopReason.STOP,
        ),
    ]

    # Direct helper check: strictly readonly group kept, write group never kept.
    retained = _inherited_readonly_capability_groups(
        history,
        candidate_definitions=visible_defs,
        candidate_names=visible_names,
        context_reader_slot="current",
        include_previous_user_turn=True,
    )
    assert "materials.read.relationships" in retained
    assert "materials.write" not in retained

    # Full _prepare_exposure in long-context session retains readonly group for
    # a follow-up story request without forcing re-discovery, while never
    # retaining write groups or firing on unrelated greeting "你好".
    harness = CoreHarness(registry, stream_fn=None, routing_mode="routed")
    ctx = _make_context(
        tmp_path,
        available_tool_names=frozenset(visible_names),
        authorization_mode="auto",
    )
    _exp, tools, manifest = asyncio.run(
        harness._prepare_exposure(
            ctx,
            "查一下顾遥这一章的出场",
            message_history=history,
        )
    )
    tool_names = {t.name for t in tools}
    assert "list_story_relationships" in tool_names
    assert "write_entity_change" not in tool_names
    assert "materials.write" not in manifest.capability_ids

    # Pure greeting does NOT pull in prior turn's domain readonly groups.
    _g_exp, g_tools, _g_manifest = asyncio.run(
        harness._prepare_exposure(ctx, "你好", message_history=history)
    )
    assert "list_story_relationships" not in {t.name for t in g_tools}


# ---------------------------------------------------------------------------
# 4. [#15] Eliminate duplicate projections & cache static contract fingerprint
# ---------------------------------------------------------------------------


def test_prepare_exposure_avoids_full_and_duplicate_core_tools_projection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import backend.agent_runtime.runner as runner_mod

    core_tools_for_calls: list[int] = []
    core_tools_calls: list[list[str]] = []
    real_core_tools_for = runner_mod.core_tools_for
    real_core_tools = runner_mod.core_tools

    def spy_core_tools_for(*args: Any, **kwargs: Any):
        core_tools_for_calls.append(1)
        return real_core_tools_for(*args, **kwargs)

    def spy_core_tools(*args: Any, **kwargs: Any):
        core_tools_calls.append(list(kwargs.get("definitions") or ()))
        return real_core_tools(*args, **kwargs)

    monkeypatch.setattr(runner_mod, "core_tools_for", spy_core_tools_for)
    monkeypatch.setattr(runner_mod, "core_tools", spy_core_tools)

    registry = build_story_tool_registry()
    harness = CoreHarness(registry, stream_fn=None, routing_mode="routed")
    ctx = _make_context(
        tmp_path,
        available_tool_names=frozenset(d.name for d in registry.visible_definitions()),
        authorization_mode="auto",
    )

    exposed, tools, manifest = asyncio.run(harness._prepare_exposure(ctx, "读取第三章"))
    assert core_tools_for_calls == [], "must not project all 50+ tools just to get candidate_names"
    assert len(core_tools_calls) == 1, f"expected single core_tools projection, got {len(core_tools_calls)}"
    assert {t.name for t in tools} == set(manifest.selected_tool_names)
    assert manifest.declarations_fingerprint
    assert manifest.execution_contract_fingerprint

    # _expand_exposure and _narrow_exposure also project only once.
    core_tools_calls.clear()
    next_ctx, next_tools, next_manifest, _added, _outcomes = harness._expand_exposure(
        exposed, manifest, ["materials.read.entities"]
    )
    assert len(core_tools_calls) == 1
    assert {t.name for t in next_tools} == set(next_manifest.selected_tool_names)

    core_tools_calls.clear()
    _narrowed_ctx, narrowed_tools, narrowed_manifest = harness._narrow_exposure(
        next_ctx, next_manifest, ["read_chapter"]
    )
    assert len(core_tools_calls) == 1
    assert {t.name for t in narrowed_tools} == set(narrowed_manifest.selected_tool_names)


def test_guarded_stream_caches_contract_fingerprint_but_still_checks_declarations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import backend.agent_runtime.runner as runner_mod

    fp_calls: list[bool] = []
    real_fp = runner_mod.tool_exposure_fingerprints

    def spy_fp(*args: Any, **kwargs: Any):
        fp_calls.append(kwargs.get("cached_contract_fingerprint") is not None)
        return real_fp(*args, **kwargs)

    monkeypatch.setattr(runner_mod, "tool_exposure_fingerprints", spy_fp)

    registry = build_story_tool_registry()
    turn1 = AssistantMessage(
        role="assistant",
        content=[ToolCall(id="c1", name="ask_user_question", arguments={"question": "q"})],
        stop_reason=StopReason.TOOL_USE,
    )
    # Use a harmless tool call loop: calculate returns a normal result.
    turn1 = AssistantMessage(
        role="assistant",
        content=[ToolCall(id="c1", name="calculate", arguments={"expression": "1+1"})],
        stop_reason=StopReason.TOOL_USE,
    )
    turn2 = AssistantMessage(
        role="assistant",
        content=[TextContent(text="2")],
        stop_reason=StopReason.STOP,
    )
    responses = [turn1, turn2]

    async def stream_fn(_model: Any, _transcript: Any, _options: Any = None):
        return _FakeEventStream(responses.pop(0))

    harness = CoreHarness(registry, stream_fn=stream_fn, routing_mode="routed")
    ctx = _make_context(
        tmp_path,
        available_tool_names=frozenset(d.name for d in registry.visible_definitions()),
        authorization_mode="auto",
    )

    async def noop(_ev: Any) -> None:
        return None

    outcome = asyncio.run(harness.run(prompt="算一下 1+1", context=ctx, on_event=noop))
    assert outcome.status == "completed", outcome.detail
    # First guarded_stream call computes contract_fp (False), second reuses cached (True).
    assert fp_calls == [False, True], f"expected [False, True], got {fp_calls}"


def test_tool_exposure_fingerprints_matches_with_and_without_tool_specs():
    registry = build_story_tool_registry()
    defs = [
        d for d in registry.visible_definitions() if d.name in {"calculate", "web_search"}
    ]
    from backend.agent_runtime.tools import core_tools

    specs = core_tools(registry, _make_context(Path("/tmp"), authorization_mode="auto"), definitions=["calculate", "web_search"])
    fp_with = tool_exposure_fingerprints(
        definitions=defs, tool_specs=specs, selected_tool_names=["calculate", "web_search"]
    )
    fp_without = tool_exposure_fingerprints(
        definitions=defs, tool_specs=None, selected_tool_names=["calculate", "web_search"]
    )
    assert fp_with == fp_without
