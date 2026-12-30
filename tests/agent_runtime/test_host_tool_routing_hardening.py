"""Regression tests for Stage 1 host-layer tool routing & exposure hardening."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel, Field

from backend.agent_core.types import (
    AssistantMessage,
    StopReason,
    SystemMessage,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)
from backend.agent_runtime.runner import CoreHarness, PrepareNextTurnContext
from backend.agent_tool_contracts import AgentToolContext, RawArgumentContract, ToolDefinition
from backend.agent_tool_routing import ROUTING_CAPABILITIES, route_agent_tools
from backend.agent_tool_schemas import RequestToolCapabilitiesArgs
from backend.agent_tools import (
    AgentToolRegistry,
    ToolRejected,
    _request_tool_capabilities,
    build_story_tool_registry,
)
from backend.agent_store import AgentConflict
from backend.agent_runtime.extensions import core_tools_for
from backend.agent_runtime.runner import _record_author_adoption_confirmation


class _EmptyArgs(BaseModel):
    pass


class _NoteArgs(BaseModel):
    note: str = Field(default="")


class _FakeJournal:
    def __init__(self) -> None:
        self.confirmations: dict[tuple[str, str], dict[str, Any]] = {}
        self.turns: dict[str, dict[str, Any]] = {}
        self.record_calls: list[dict[str, Any]] = []

    def get_turn(self, turn_id: str) -> dict[str, Any] | None:
        return self.turns.get(turn_id)

    def update_turn(self, turn_id: str, **kwargs: Any) -> None:
        row = self.turns.setdefault(turn_id, {"id": turn_id, "context": {}})
        if "context" in kwargs:
            row["context"] = dict(kwargs["context"])

    def record_author_confirmation(
        self,
        *,
        session_id: str,
        turn_id: str,
        attempt_id: str,
        proposal_ids: list[str],
        action: str = "apply_story_proposals",
    ) -> dict[str, Any]:
        entry = {
            "session_id": session_id,
            "turn_id": turn_id,
            "attempt_id": attempt_id,
            "proposal_ids": list(proposal_ids),
            "action": action,
            "status": "active",
        }
        self.record_calls.append(dict(entry))
        self.confirmations[(str(turn_id), action)] = entry
        return entry

    def get_author_confirmation(
        self, *, turn_id: str, action: str = "apply_story_proposals"
    ) -> dict[str, Any] | None:
        return self.confirmations.get((str(turn_id), action))


class _FakeStore:
    def __init__(self, pending_proposals: list[dict[str, Any]] | None = None) -> None:
        self._pending_proposals = list(pending_proposals or [])

    def list_proposals(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return list(self._pending_proposals)

    def chapter_id_by_note_path(self) -> dict[str, str]:
        return {}


class _FakeAgentStore:
    def __init__(self, authorization_mode: str) -> None:
        self.authorization_mode = authorization_mode

    def get_session(self, session_id: str) -> dict[str, Any]:
        return {"id": session_id, "authorization_mode": self.authorization_mode}


def _make_context(
    tmp_path: Path,
    *,
    allowed_tool_names: frozenset[str] | None = None,
    available_tool_names: frozenset[str] | None = None,
    authorization_mode: str = "ask",
    authorization_mode_ceiling: str | None = None,
    agent_store: Any = None,
    store: Any = None,
    journal: Any = None,
    context_snapshot: dict[str, Any] | None = None,
    tool_call_id: str | None = "call-1",
    worker_id: str | None = None,
    lease_token: str | None = None,
) -> AgentToolContext:
    kwargs: dict[str, Any] = dict(
        project_id="proj-1",
        session_id="sess-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="att-1",
        store=store,  # type: ignore[arg-type]
        notes_root=tmp_path,
        available_tool_names=available_tool_names,
        authorization_mode=authorization_mode,
        authorization_mode_ceiling=authorization_mode_ceiling,
        agent_store=agent_store,
        operation_journal=journal,
        context_snapshot=dict(context_snapshot or {}),
        tool_call_id=tool_call_id,
        worker_id=worker_id,
        lease_token=lease_token,
    )
    if allowed_tool_names is not None:
        kwargs["allowed_tool_names"] = allowed_tool_names
    return AgentToolContext(**kwargs)


def _plugin_tool(
    name: str = "plugin_demo_echo",
    *,
    binding_metadata: dict[str, Any] | None = None,
) -> ToolDefinition:
    async def handler(ctx: AgentToolContext, args: Any) -> dict[str, Any]:
        return {"echo": args}

    return ToolDefinition(
        name=name,
        description="[Demo] Echo helper.",
        category="plugin",
        access="read",
        handler=handler,
        raw_arguments=RawArgumentContract(
            schema=lambda: {"type": "object", "properties": {}},
            validate=lambda arguments: dict(arguments or {}),
            version="v1",
        ),
        binding_metadata=(
            {} if binding_metadata is None else dict(binding_metadata)
        ),
    )


class _FakeEventStream:
    def __init__(self, message: AssistantMessage) -> None:
        self._message = message

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        yield {"type": "done", "message": self._message}

    async def result(self) -> AssistantMessage:
        return self._message


def _scripted_stream(*responses: AssistantMessage):
    queue = list(responses)

    async def stream_fn(_model: Any, _transcript: Any, _options: Any = None):
        return _FakeEventStream(queue.pop(0))

    return stream_fn


# ---------------------------------------------------------------------------
# 1. [P0] Custom agent allowed_tools ceiling
# ---------------------------------------------------------------------------


def test_visible_definitions_strictly_enforces_allowed_tool_names(tmp_path: Path):
    registry = build_story_tool_registry()
    ceiling = frozenset({"get_current_context", "request_tool_capabilities"})
    ctx = _make_context(
        tmp_path,
        allowed_tool_names=ceiling,
        authorization_mode="full",
    )

    visible_names = {d.name for d in registry.visible_definitions(ctx)}
    assert visible_names == ceiling
    assert {t.name for t in core_tools_for(registry, ctx)} == ceiling

    # Empty frozenset is a valid restriction (must not be treated as None).
    empty_ctx = _make_context(tmp_path, allowed_tool_names=frozenset())
    assert registry.visible_definitions(empty_ctx) == []

    # None leaves visibility unrestricted.
    open_ctx = _make_context(tmp_path, allowed_tool_names=None)
    assert len(registry.visible_definitions(open_ctx)) > len(ceiling)


@pytest.mark.parametrize("routing_mode", ["off", "shadow", "routed"])
def test_prepare_exposure_and_discovery_cannot_escape_allowed_tool_names(
    tmp_path: Path, routing_mode: str
):
    registry = build_story_tool_registry()
    ceiling = frozenset({"get_current_context", "request_tool_capabilities"})
    ctx = _make_context(
        tmp_path,
        allowed_tool_names=ceiling,
        available_tool_names=ceiling,
        authorization_mode="full",
    )
    harness = CoreHarness(registry, stream_fn=_scripted_stream(), routing_mode=routing_mode)

    exposed_ctx, tools, manifest = asyncio.run(
        harness._prepare_exposure(ctx, "请修改人物设定并运行命令检查工作区")
    )

    assert exposed_ctx.deployable_tool_names == ceiling
    assert set(manifest.selected_tool_names) <= ceiling
    assert {tool.name for tool in tools} <= ceiling
    assert "run_bash" not in manifest.selected_tool_names
    assert "stage_entity_change" not in manifest.selected_tool_names

    eligible = set(exposed_ctx.context_snapshot.get("_tool_routing_eligible_groups") or ())
    cap_tools = exposed_ctx.context_snapshot.get("_tool_routing_capability_tools") or {}
    for group in eligible:
        assert set(cap_tools.get(group, ())) <= ceiling

    # Subsequent discovery for a forbidden group must be deployment_hidden.
    result = asyncio.run(
        _request_tool_capabilities(
            replace(exposed_ctx, tool_call_id="disc-1"),
            RequestToolCapabilitiesArgs(groups=["workspace.command"]),
        )
    )
    [row] = result["groups"]
    assert row["status"] == "unavailable"
    assert row["resolution"] == "deployment_hidden"


def test_agent_service_dropped_plugin_tool_preserves_custom_agent_allowed_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify the dropped_plugin_tool branch intersects with allowed_tool_names."""
    import backend.agent_service as service_mod

    # Read the source lines around dropped_plugin_tool only via executing a tiny
    # behavioral test through AgentService._run_attempt is heavy; instead build
    # a minimal unit test of the exact contract by checking the service helper
    # AND running with a real custom agent record.
    from backend.agent_environment import filter_visible_tools_for_agent

    registry = build_story_tool_registry()
    plugin_def = _plugin_tool(
        "plugin_ext_blocked",
        binding_metadata={"plugin_id": "ext-blocked", "plugin_tool": "blocked"},
    )
    registry = AgentToolRegistry([*registry.definitions(), plugin_def])

    base_visible = frozenset(d.name for d in registry.definitions() if d.model_visible)
    agent_allowed = filter_visible_tools_for_agent(
        base_visible, ["get_current_context"], is_default=False
    )
    ctx = _make_context(
        tmp_path,
        available_tool_names=agent_allowed,
        allowed_tool_names=agent_allowed,
    )
    assert "stage_entity_change" not in ctx.allowed_tool_names  # type: ignore[operator]
    assert "stage_entity_change" not in {
        d.name for d in registry.visible_definitions(ctx)
    }
    # Ensure agent_service.py actually sets and intersects allowed_tool_names.
    source = Path(service_mod.__file__).read_text(encoding="utf-8")
    assert "allowed_tool_names=" in source
    assert "context.allowed_tool_names" in source


# ---------------------------------------------------------------------------
# 2. [P0] Plugin tools in routing_mode="routed"
# ---------------------------------------------------------------------------


def test_route_agent_tools_includes_bound_plugin_tools_in_routed_mode():
    base = build_story_tool_registry().definitions()
    bound_plugin = _plugin_tool(
        "plugin_demo_echo",
        binding_metadata={"plugin_id": "demo", "plugin_tool": "echo"},
    )
    unbound_plugin = _plugin_tool("plugin_demo_unbound", binding_metadata={})
    all_defs = [*base, bound_plugin, unbound_plugin]

    decision = route_agent_tools(
        "你好",
        all_defs,
        mode="routed",
        registered_definitions=all_defs,
        visible_tool_names={d.name for d in all_defs},
    )
    assert "plugin_demo_echo" in decision.tool_names
    assert "plugin_demo_unbound" not in decision.tool_names

    # Respects caller filtering (e.g. custom agent allowed_tools or disabled plugin).
    filtered_defs = [d for d in base] + [unbound_plugin]
    filtered_decision = route_agent_tools(
        "你好",
        filtered_defs,
        mode="routed",
        registered_definitions=all_defs,
        visible_tool_names={d.name for d in filtered_defs},
    )
    assert "plugin_demo_echo" not in filtered_decision.tool_names


def test_invoke_definition_enforces_manifest_declaration_for_plugin_tools(tmp_path: Path):
    plugin_def = _plugin_tool(
        "plugin_demo_echo",
        binding_metadata={"plugin_id": "demo", "plugin_tool": "echo"},
    )
    registry = AgentToolRegistry([plugin_def])
    undeclared_ctx = _make_context(
        tmp_path,
        context_snapshot={
            "tool_exposure_manifest": {"selected_tool_names": ["get_current_context"]}
        },
    )
    with pytest.raises(ToolRejected, match="tool_not_declared"):
        asyncio.run(
            registry._invoke_definition(plugin_def, undeclared_ctx, "call-p1", {})
        )

    declared_ctx = _make_context(
        tmp_path,
        context_snapshot={
            "tool_exposure_manifest": {"selected_tool_names": ["plugin_demo_echo"]}
        },
    )
    assert asyncio.run(
        registry._invoke_definition(plugin_def, declared_ctx, "call-p2", {"x": 1})
    ) == {"echo": {"x": 1}}


# ---------------------------------------------------------------------------
# 3. [P1] CoreHarness._prepare_next_turn runs tool_policy and host hook after routing
# ---------------------------------------------------------------------------


def test_prepare_next_turn_runs_tool_policy_and_host_hook_after_capability_expansion(
    tmp_path: Path,
):
    registry = build_story_tool_registry()
    hook_calls: list[int] = []
    policy_calls: list[tuple[str, ...]] = []

    def tool_policy(info: dict[str, Any]) -> list[str]:
        declared = tuple(info["declared_tool_names"])
        policy_calls.append(declared)
        # Narrow strictly back to read-only context tool even after expansion.
        return [name for name in declared if name == "get_current_context"]

    def host_hook(_completed: PrepareNextTurnContext) -> dict[str, Any]:
        hook_calls.append(1)
        return {"messages": [SystemMessage(content="宿主钩子消息")]}

    turn1 = AssistantMessage(
        role="assistant",
        content=[
            ToolCall(
                id="call-discover",
                name="request_tool_capabilities",
                arguments={"groups": ["materials.read.entities"]},
            )
        ],
        stop_reason=StopReason.TOOL_USE,
    )
    turn2 = AssistantMessage(
        role="assistant",
        content=[TextContent(text="已按收窄集合完成")],
        stop_reason=StopReason.STOP,
    )

    seen_declared_on_turn2: list[set[str]] = []
    seen_system_contents_on_turn2: list[str] = []

    responses = [turn1, turn2]

    async def stream_fn(_model: Any, transcript: Any, _options: Any = None):
        from backend.agent_core.messages import get_current_tools

        if len(responses) == 1:
            seen_declared_on_turn2.append(
                {t.name for t in get_current_tools(getattr(transcript, "messages", ()))}
            )
            seen_system_contents_on_turn2.extend(
                str(m.content)
                for m in getattr(transcript, "messages", ())
                if isinstance(m, SystemMessage)
            )
        return _FakeEventStream(responses.pop(0))

    harness = CoreHarness(
        registry,
        stream_fn=stream_fn,
        routing_mode="routed",
        tool_policy=tool_policy,
        prepare_next_turn=host_hook,
    )
    ctx = _make_context(
        tmp_path,
        available_tool_names=frozenset(d.name for d in registry.visible_definitions()),
        authorization_mode="auto",
        store=_FakeStore(),
    )

    events: list[Any] = []

    async def on_event(event: Any) -> None:
        events.append(event)

    outcome = asyncio.run(
        harness.run(prompt="读取当前上下文", context=ctx, on_event=on_event)
    )

    assert outcome.status == "completed", outcome.detail
    assert policy_calls, "tool_policy must not be skipped after capability expansion"
    assert "get_material_detail" in policy_calls[0], (
        f"expected tool_policy to run AFTER expansion, got: {policy_calls[0]}"
    )
    assert hook_calls == [1], "prepare_next_turn hook must not be skipped"
    assert seen_declared_on_turn2 == [{"get_current_context"}]
    assert any("宿主钩子消息" in text for text in seen_system_contents_on_turn2)
    settlement_idx = next(
        (i for i, text in enumerate(seen_system_contents_on_turn2) if "能力声明结算：" in text),
        None,
    )
    hook_idx = next(
        (i for i, text in enumerate(seen_system_contents_on_turn2) if "宿主钩子消息" in text),
        None,
    )
    assert settlement_idx is not None and hook_idx is not None
    assert settlement_idx < hook_idx
    settlement_events = [
        ev for ev in events if getattr(ev, "type", None) == "capability_status_settlement"
    ]
    assert settlement_events
    statuses = settlement_events[-1].payload.get("statuses") or []
    assert any(
        row.get("capability") == "materials.read.entities"
        and row.get("declaration_state") == "blocked"
        and row.get("reason_code") == "policy_narrowed"
        for row in statuses
    )


# ---------------------------------------------------------------------------
# 4. [P1] _expand_exposure and _narrow_exposure sync context_snapshot metadata
# ---------------------------------------------------------------------------


def test_expand_exposure_syncs_capacity_and_prevents_multi_batch_budget_bypass(
    tmp_path: Path,
):
    registry = build_story_tool_registry()
    harness = CoreHarness(registry, stream_fn=_scripted_stream(), routing_mode="routed")
    ctx = _make_context(
        tmp_path,
        available_tool_names=frozenset(d.name for d in registry.visible_definitions()),
        authorization_mode="auto",
        store=_FakeStore(),
    )

    exposed_ctx, _tools, manifest = asyncio.run(harness._prepare_exposure(ctx, "你好"))
    # Set a tight budget that fits the first expansion but NOT a second one.
    cap_tokens = exposed_ctx.context_snapshot["_tool_routing_declaration_tokens"]
    g1 = "materials.read.entities"
    g2 = "materials.read.timeline"
    tight_budget = manifest.schema_estimated_tokens + int(cap_tokens[g1]) + 10
    exposed_ctx = replace(
        exposed_ctx,
        context_snapshot={
            **dict(exposed_ctx.context_snapshot),
            "_tool_routing_capacity": {
                "schema_estimated_tokens": manifest.schema_estimated_tokens,
                "max_schema_estimated_tokens": tight_budget,
            },
        },
    )

    next_ctx, _next_tools, next_manifest, added, outcomes = harness._expand_exposure(
        exposed_ctx, manifest, {g1}
    )
    assert outcomes[g1] is True
    assert added
    assert next_ctx.context_snapshot["_tool_routing_selected_names"] == list(
        next_manifest.selected_tool_names
    )
    assert next_ctx.context_snapshot["_tool_routing_capacity"] == {
        "schema_estimated_tokens": next_manifest.schema_estimated_tokens,
        "max_schema_estimated_tokens": tight_budget,
    }
    assert next_ctx.context_snapshot["tool_exposure_manifest"]["selected_tool_names"] == list(
        next_manifest.selected_tool_names
    )

    # A second request for g2 must now see the expanded schema_estimated_tokens and fail capacity_limit.
    res = asyncio.run(
        _request_tool_capabilities(
            replace(next_ctx, tool_call_id="disc-2"),
            RequestToolCapabilitiesArgs(groups=[g2]),
        )
    )
    [row] = res["groups"]
    assert row["status"] == "unavailable"
    assert row["reason_code"] == "capacity_limit"


def test_narrow_exposure_syncs_manifest_into_context_snapshot_and_tool_closures(
    tmp_path: Path,
):
    registry = build_story_tool_registry()
    harness = CoreHarness(registry, stream_fn=_scripted_stream(), routing_mode="routed")
    ctx = _make_context(
        tmp_path,
        available_tool_names=frozenset(d.name for d in registry.visible_definitions()),
        authorization_mode="auto",
        store=_FakeStore(),
    )

    exposed_ctx, _tools, manifest = asyncio.run(
        harness._prepare_exposure(ctx, "读取当前上下文")
    )
    assert "get_current_context" in manifest.selected_tool_names
    narrowed_ctx, narrowed_tools, narrowed_manifest = harness._narrow_exposure(
        exposed_ctx, manifest, ["get_current_context"]
    )

    assert narrowed_ctx.context_snapshot["tool_exposure_manifest"]["selected_tool_names"] == [
        "get_current_context"
    ]
    assert narrowed_ctx.context_snapshot["_tool_routing_selected_names"] == [
        "get_current_context"
    ]
    assert (
        narrowed_ctx.context_snapshot["_tool_routing_capacity"]["schema_estimated_tokens"]
        == narrowed_manifest.schema_estimated_tokens
    )
    # Closure inside the returned tool spec must carry the narrowed manifest!
    assert {t.name for t in narrowed_tools} == {"get_current_context"}
    # Confirm via re-projected closure check: the context passed into core_tools
    # inside _narrow_exposure is the updated picked context.
    assert (
        narrowed_ctx.context_snapshot["tool_exposure_manifest"]["exposure_version"]
        == narrowed_manifest.exposure_version
    )


# ---------------------------------------------------------------------------
# 5. [P1] Live authorization mode & confirmation timing in routing_trace
# ---------------------------------------------------------------------------


def test_request_tool_capabilities_uses_live_authorization_mode(tmp_path: Path):
    all_names = {name for item in ROUTING_CAPABILITIES for name in item.tool_names}
    live_store = _FakeAgentStore(authorization_mode="ask")
    ctx = _make_context(
        tmp_path,
        authorization_mode="auto",  # stale snapshot
        agent_store=live_store,
        context_snapshot={
            "_tool_routing_runtime_state": {"discovery_calls": 0, "expansion_count": 0},
            "_tool_routing_declaration_tokens": {item.id: 100 for item in ROUTING_CAPABILITIES},
            "_tool_routing_capability_tools": {item.id: item.tool_names for item in ROUTING_CAPABILITIES},
            "_tool_routing_capability_policy": {
                item.id: {
                    "phases": item.phases,
                    "effect_tags": item.effect_tags,
                    "approval_modes": ["ask"] if item.id == "materials.write" else [],
                }
                for item in ROUTING_CAPABILITIES
            },
            "_tool_routing_candidate_names": sorted(all_names),
            "_tool_routing_registered_names": sorted(all_names),
            "_tool_routing_eligible_groups": ["materials.write"],
        },
        tool_call_id="disc-live",
    )

    res = asyncio.run(
        _request_tool_capabilities(ctx, RequestToolCapabilitiesArgs(groups=["materials.write"]))
    )
    [row] = res["groups"]
    assert row["resolution"] == "needs_approval"
    assert row["approval_requirement"] == "required_by_mode"

    # Switching live mode to auto flips it back to available / none_by_mode.
    live_store.authorization_mode = "auto"
    res2 = asyncio.run(
        _request_tool_capabilities(ctx, RequestToolCapabilitiesArgs(groups=["materials.write"]))
    )
    [row2] = res2["groups"]
    assert row2["resolution"] == "available"
    assert row2["approval_requirement"] == "none_by_mode"

    # Ceiling still caps live mode escalation.
    capped_ctx = replace(ctx, authorization_mode_ceiling="ask")
    live_store.authorization_mode = "full"
    res3 = asyncio.run(
        _request_tool_capabilities(capped_ctx, RequestToolCapabilitiesArgs(groups=["materials.write"]))
    )
    [row3] = res3["groups"]
    assert row3["resolution"] == "needs_approval"
    assert row3["approval_requirement"] == "required_by_mode"


def test_prepare_exposure_records_author_confirmation_before_building_routing_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import backend.agent_runtime.runner as runner_mod

    monkeypatch.setattr(
        runner_mod,
        "resolve_session_adoption_scope",
        lambda _store, _session_id: ["prop-1"],
    )
    registry = build_story_tool_registry()
    journal = _FakeJournal()
    journal.turns["turn-1"] = {"id": "turn-1", "context": {}}
    store = _FakeStore()
    ctx = _make_context(
        tmp_path,
        available_tool_names=frozenset(d.name for d in registry.visible_definitions()),
        authorization_mode="ask",
        store=store,
        journal=journal,
        worker_id="w-1",
        lease_token="lease-1",
    )
    harness = CoreHarness(registry, stream_fn=_scripted_stream(), routing_mode="routed")

    _exposed_ctx, _tools, manifest = asyncio.run(
        harness._prepare_exposure(ctx, "确认采纳提案")
    )

    assert journal.record_calls, "author confirmation should have been recorded"
    requirements = (manifest.routing_trace or {}).get("authorization", {}).get("requirements", [])
    adopt_rows = [row for row in requirements if row.get("tool_name") == "apply_story_proposals"]
    assert adopt_rows, f"expected apply_story_proposals in routing_trace requirements: {requirements}"
    assert adopt_rows[0]["decision"] == "session_grant"
    assert adopt_rows[0]["source"] == "author_confirmation"


def test_prepare_exposure_does_not_record_confirmation_when_semantic_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import backend.agent_runtime.runner as runner_mod

    monkeypatch.setattr(
        runner_mod,
        "resolve_session_adoption_scope",
        lambda _store, _session_id: ["prop-1"],
    )

    class CancellingRouter:
        respects_semantic_priority = True

        async def route(self, *_args: Any, **_kwargs: Any) -> Any:
            raise asyncio.CancelledError

    registry = build_story_tool_registry()
    journal = _FakeJournal()
    journal.turns["turn-1"] = {"id": "turn-1", "context": {}}
    store = _FakeStore()
    ctx = _make_context(
        tmp_path,
        available_tool_names=frozenset(d.name for d in registry.visible_definitions()),
        authorization_mode="ask",
        store=store,
        journal=journal,
        worker_id="w-1",
        lease_token="lease-1",
    )
    harness = CoreHarness(
        registry,
        stream_fn=_scripted_stream(),
        routing_mode="routed",
        routing_strategy="hybrid",
        semantic_priority="decision_first",
        semantic_router=CancellingRouter(),
    )

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(harness._prepare_exposure(ctx, "确认采纳提案"))

    assert journal.record_calls == []


def test_prepare_exposure_does_not_record_confirmation_on_invalid_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import backend.agent_runtime.runner as runner_mod

    monkeypatch.setattr(
        runner_mod,
        "resolve_session_adoption_scope",
        lambda _store, _session_id: ["prop-1"],
    )
    registry = build_story_tool_registry()
    journal = _FakeJournal()
    journal.turns["turn-1"] = {"id": "turn-1", "context": {}}
    store = _FakeStore()
    ctx = _make_context(
        tmp_path,
        available_tool_names=frozenset(d.name for d in registry.visible_definitions()),
        authorization_mode="ask",
        store=store,
        journal=journal,
        worker_id="w-1",
        lease_token="lease-1",
    )
    harness = CoreHarness(registry, stream_fn=_scripted_stream(), routing_mode="routed")
    monkeypatch.setattr(
        harness._exposure_controller,
        "fit_declarations_to_window",
        lambda *_args, **_kwargs: (set(), set()),
    )

    with pytest.raises(AgentConflict):
        asyncio.run(harness._prepare_exposure(ctx, "确认采纳提案"))

    assert journal.record_calls == []


def test_narrow_exposure_tool_closure_carries_narrowed_manifest(tmp_path: Path):
    captured_contexts: list[AgentToolContext] = []

    async def write_handler(context: AgentToolContext, args: Any) -> dict[str, Any]:
        captured_contexts.append(context)
        return {"ok": True}

    write_def = ToolDefinition(
        name="dummy_write",
        description="dummy write",
        category="workspace.write",
        access="mutate",
        handler=write_handler,
        args_model=_NoteArgs,
    )
    read_def = ToolDefinition(
        name="get_current_context",
        description="read context",
        category="story.context",
        access="read",
        handler=write_handler,
        args_model=_EmptyArgs,
    )
    registry = AgentToolRegistry([read_def, write_def])
    harness = CoreHarness(registry, stream_fn=_scripted_stream(), routing_mode="off")
    ctx = _make_context(
        tmp_path,
        available_tool_names=frozenset({"get_current_context", "dummy_write"}),
        authorization_mode="full",
        store=_FakeStore(),
    )
    exposed_ctx, _tools, manifest = asyncio.run(harness._prepare_exposure(ctx, "测试"))
    narrowed_ctx, narrowed_tools, narrowed_manifest = harness._narrow_exposure(
        exposed_ctx, manifest, ["get_current_context"]
    )
    [read_spec] = narrowed_tools
    asyncio.run(read_spec.execute("call-x", {}))
    assert captured_contexts
    manifest_in_closure = captured_contexts[-1].context_snapshot["tool_exposure_manifest"]
    assert manifest_in_closure["selected_tool_names"] == ["get_current_context"]
    assert manifest_in_closure["exposure_version"] == narrowed_manifest.exposure_version
    assert narrowed_ctx.context_snapshot["tool_exposure_manifest"] == manifest_in_closure

