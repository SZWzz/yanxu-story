"""External declarations are retrieved through the ordinary safe-batch protocol."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from dataclasses import replace

import pytest

from backend.agent_core.messages import get_current_tools
from backend.agent_core.types import StopReason, TextContent, ToolResultMessage
from backend.agent_runtime import declaration_plan
from backend.agent_runtime.runner import CoreHarness
from backend.agent_store import AgentConflict
from backend.agent_tool_contracts import AgentToolContext, RawArgumentContract, ToolDefinition
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from tests.agent_core.loop_helpers import RecordingSink, assistant, stepping, tool_call


def _external(name, *, plugin=False, write=False, revision="1", size=0, bound=True):
    metadata = {"plugin_id": "library"} if plugin else {"server_id": "library"}
    return ToolDefinition(
        name=name,
        description="external untrusted text " + "x" * size,
        category="plugin" if plugin else "mcp.external",
        access="mutate" if write else "read",
        requires_approval=write,
        side_effects=("mcp_external", "effect:write") if write else (),
        handler=lambda ctx, args: {"called": name},
        raw_arguments=RawArgumentContract(
            schema=lambda: {"type": "object"}, validate=dict, version=revision,
        ),
        binding_metadata=metadata if bound else {},
    )


def _prepare(tmp_path, *, revision="1", only=None, snapshot=None):
    registry = build_story_tool_registry()
    registry.register(_external("mcp.library.lookup", revision=revision))
    registry.register(_external("mcp.library.publish", write=True))
    registry.register(_external("mcp.library.huge", size=200_000))
    registry.register(_external("mcp.library.unbound", bound=False))
    for i in range(12):
        registry.register(_external(f"plugin_library_glossary{i}", plugin=True))
    context = AgentToolContext(
        project_id="a", session_id="s", turn_id="t", run_id="r", attempt_id="attempt",
        store=None, notes_root=tmp_path, context_snapshot=snapshot or {}, authorization_mode="full",
        allowed_tool_names=only,
    )
    harness = CoreHarness(registry, stream_fn=None, routing_mode="routed")
    return harness, *asyncio.run(harness._prepare_exposure(context, "读取第三章"))


def _request(harness, context, groups, **options):
    return asyncio.run(harness.registry.invoke_tool_neutral(
        "request_tool_capabilities", context, "discover", {"groups": groups, **options},
    ))


def _lookup(harness, context, query):
    return _request(harness, context, ["external.find"], query=query)["matches"][0]["group"]


def test_initial_window_fit_does_not_recount_deferred_or_unbound_schemas(tmp_path, monkeypatch):
    cost = declaration_plan._tool_declaration_record_from_definition
    calls = Counter()

    def record(definition):
        calls[definition.name] += 1
        return cost(definition)

    monkeypatch.setattr(declaration_plan, "_tool_declaration_record_from_definition", record)
    _prepare(tmp_path)
    assert calls["mcp.library.unbound"] == 0
    assert calls["mcp.library.huge"] <= 1


def test_only_requested_external_binding_joins_next_batch_and_survives_recovery(tmp_path):
    harness, context, tools, manifest = _prepare(tmp_path)
    names = {tool.name for tool in tools}
    assert not any(name.startswith(("mcp.", "plugin_")) for name in names)
    assert {"read_chapter", "request_tool_capabilities"} <= names
    group = _lookup(harness, context, "lookup")
    assert group.startswith("external.mcp.library.read.")
    assert not context.context_snapshot["_tool_routing_runtime_state"]["pending_capability_requests"]
    result = _request(harness, context, [group])
    assert result["groups"][0]["declaration_state"] == "queued"
    with pytest.raises(ToolRejected, match="tool_not_declared"):
        asyncio.run(harness.registry.invoke_tool_neutral("mcp.library.lookup", context, "early", {}))
    changed, _tools, next_manifest, added, outcomes = harness._expand_exposure(context, manifest, [group])
    assert outcomes[group] and added == {"mcp.library.lookup"}
    assert asyncio.run(harness.registry.invoke_tool_neutral("mcp.library.lookup", changed, "late", {})) == {
        "called": "mcp.library.lookup"
    }
    snapshot = {"_agent_tool_exposure_manifest": next_manifest.to_record()}
    _, _, resumed, _ = _prepare(tmp_path, snapshot=snapshot)
    assert {tool.name for tool in resumed} == names | added
    with pytest.raises(AgentConflict, match="contract changed"):
        _prepare(tmp_path, revision="2", snapshot=snapshot)


def test_external_search_cannot_leak_hidden_bindings_or_queue_an_oversized_schema(tmp_path):
    harness, context, _, _ = _prepare(tmp_path)
    first = _request(harness, context, ["external.find"], query="glossary")
    second = _request(harness, context, ["external.find"], query="glossary", offset=first["next_offset"])
    assert first["matches"] and second["matches"]
    assert not {r["group"] for r in first["matches"]} & {r["group"] for r in second["matches"]}
    assert "external untrusted text" not in str(first)
    assert _request(harness, context, ["external.find"], query="unbound")["matches"] == []
    group = _lookup(harness, context, "huge")
    assert _request(harness, context, [group])["groups"][0]["reason_code"] == "capacity_limit"
    hidden = _lookup(harness, context, "lookup")
    visible = frozenset(d.name for d in harness.registry.definitions() if d.name != "mcp.library.lookup")
    limited, filtered, _, _ = _prepare(tmp_path, only=visible)
    assert _request(limited, filtered, ["external.find"], query="lookup")["matches"] == []
    assert _request(limited, filtered, [hidden])["groups"][0]["declaration_state"] == "blocked"


def test_full_external_write_still_needs_an_approval_and_plugin_is_discoverable(tmp_path):
    harness, context, _, manifest = _prepare(tmp_path)
    read = _lookup(harness, context, "glossary3")
    write = _lookup(harness, context, "publish")
    assert read.startswith("external.plugin.library.read.")
    assert write.startswith("external.mcp.library.write.")
    result = _request(harness, context, [read, write])
    assert [row["resolution"] for row in result["groups"]] == ["available", "needs_approval"]
    changed, _, _, added, _ = harness._expand_exposure(context, manifest, [read, write])
    assert added == {"plugin_library_glossary3", "mcp.library.publish"}
    with pytest.raises(ToolRejected, match="approved interaction"):
        asyncio.run(harness.registry.invoke_tool_neutral(
            "mcp.library.publish", replace(changed, operation_journal=object()), "publish", {},
        ))


def test_multiple_discoveries_in_one_batch_share_one_declaration_budget(tmp_path):
    harness, context, _, _ = _prepare(tmp_path)
    first = _lookup(harness, context, "glossary2")
    second = _lookup(harness, context, "glossary4")
    capacity = context.context_snapshot["_tool_routing_capacity"]
    members = context.context_snapshot["_tool_routing_capability_tools"]
    capacity["max_schema_estimated_tokens"] = context.declaration_plan.tokens(
        set(context.available_tool_names) | set(members[first])
    )
    queued = _request(harness, context, [first])
    assert queued["groups"][0]["declaration_state"] == "queued"
    overflow = asyncio.run(harness.registry.invoke_tool_neutral(
        "request_tool_capabilities", context, "second", {"groups": [second]},
    ))
    assert overflow["groups"][0]["reason_code"] == "capacity_limit"


def test_three_requested_bindings_fit_the_gateway_result_budget(tmp_path):
    harness, context, _, _ = _prepare(tmp_path)
    groups = [_lookup(harness, context, f"glossary{i}") for i in range(3)]
    result = asyncio.run(harness.registry.invoke_tool_neutral(
        "request_tool_capabilities", context, "x" * 240, {"groups": groups},
    ))
    assert [row["capability"] for row in result["groups"] if row["declaration_state"] == "queued"] == groups


def test_search_then_declare_then_execute_through_the_live_loop(tmp_path):
    harness, context, _, _ = _prepare(tmp_path)
    group = _lookup(harness, context, "lookup")
    stream = stepping(
        assistant(tool_call("find", "request_tool_capabilities", {"groups": ["external.find"], "query": "lookup"}),
                  stop=StopReason.TOOL_USE),
        assistant(tool_call("request", "request_tool_capabilities", {"groups": [group]}), stop=StopReason.TOOL_USE),
        assistant(tool_call("read", "mcp.library.lookup", {}), stop=StopReason.TOOL_USE),
        assistant(TextContent(text="已读取。")),
    )
    outcome = asyncio.run(CoreHarness(harness.registry, stream_fn=stream, routing_mode="routed").run(
        prompt="查询外部目录", context=replace(
            context, available_tool_names=None, context_snapshot={}, store=StoryStateStore(tmp_path, project_id="a"),
        ),
        on_event=RecordingSink(),
    ))
    batches = [{tool.name for tool in get_current_tools(call[1].messages)} for call in stream.calls]
    assert len(batches) == 4
    assert batches[0] == batches[1]
    assert "mcp.library.lookup" not in batches[0]
    assert batches[2] - batches[1] == {"mcp.library.lookup"}
    results = {
        msg.tool_call_id: json.loads(msg.content[0].text)
        for msg in stream.calls[-1][1].messages if isinstance(msg, ToolResultMessage)
    }
    assert results["find"]["matches"][0]["group"] == group
    assert results["read"]["called"] == "mcp.library.lookup"
    assert outcome.exposure_manifest["expansion_count"] == 1
