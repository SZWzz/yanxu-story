"""Regression tests for tool error guidance and continuation read-only inheritance."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from backend.agent_core.messages import content_text, get_current_tools
from backend.agent_core.types import (
    AssistantMessage,
    StopReason,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)
from backend.agent_harness import HarnessEvent
from backend.agent_runtime.runner import CoreHarness
from backend.agent_runtime.tool_exposure_controller import ToolExposureController, ToolExposureState
from backend.agent_store import AgentStore
from backend.agent_tool_schemas import WriteMaterialChangeArgs
from backend.agent_tools import (
    AgentToolContext,
    build_story_tool_registry,
)
from backend.story_material_candidates import bounded_changes
from backend.story_state import StoryStateStore
from backend.story_state_base import StoryStateError

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_core"))
from loop_helpers import stepping  # noqa: E402


def _run(coro: Any) -> Any:
    return asyncio.run(asyncio.wait_for(coro, timeout=10))


def _said(*blocks: Any, stop: StopReason = StopReason.STOP) -> AssistantMessage:
    return AssistantMessage(content=list(blocks), stop_reason=stop)


class _Sink:
    def __init__(self) -> None:
        self.events: list[HarnessEvent] = []

    async def __call__(self, event: HarnessEvent) -> None:
        self.events.append(event)

    def of(self, event_type: str) -> list[HarnessEvent]:
        return [event for event in self.events if event.type == event_type]


def _setup(tmp_path: Path, *, authorization_mode: str = "ask") -> tuple[StoryStateStore, AgentToolContext]:
    notes = tmp_path / "notes"
    notes.mkdir(exist_ok=True)
    (notes / "guide.txt").write_text("hello world", encoding="utf-8")
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    journal = AgentStore(store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="req-1", prompt="test")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=store,
        operation_journal=journal,
        notes_root=notes,
        workspace_root=notes,
        context_snapshot={"scope": "author"},
        authorization_mode=authorization_mode,
        defer_unapproved=True,
    )
    return store, context


# -- 1. write_material_change / write_entity_change schema & error guidance ----


def test_write_material_change_schema_explains_nested_profile_example() -> None:
    schema = WriteMaterialChangeArgs.model_json_schema()
    description = str(schema["properties"]["changes"].get("description") or "")
    for key in ("name", "summary", "profile", "extension_values"):
        assert key in description
    assert "builtin:goals" in description or '"profile": {' in description
    assert "builtin:" in description
    assert "top" in description.lower() or "顶层" in description


def test_bounded_changes_builtin_top_level_key_guides_to_profile() -> None:
    with pytest.raises(StoryStateError) as exc_info:
        bounded_changes({"builtin:goals": "活下去"}, entity_kind="character")
    message = str(exc_info.value)
    assert message.startswith("material_change_unsupported_field: builtin:goals")
    assert "changes.profile" in message
    for key in ("name", "summary", "profile", "extension_values", "new_attribute_suggestions"):
        assert key in message


def test_bounded_changes_unknown_key_lists_allowed_top_level_keys() -> None:
    with pytest.raises(StoryStateError) as exc_info:
        bounded_changes({"mystery_key": "value"}, entity_kind="character")
    message = str(exc_info.value)
    assert message.startswith("material_change_unsupported_field: mystery_key")
    for key in ("name", "summary", "profile", "extension_values", "new_attribute_suggestions"):
        assert key in message


def test_write_entity_change_update_with_profile_guides_both_material_tools(tmp_path: Path) -> None:
    store, context = _setup(tmp_path)
    entity = store.create_entity(kind="character", name="顾宁")
    registry = build_story_tool_registry()
    definition = registry.get("write_entity_change")
    args = definition.args_model(
        action="update",
        entity_id=entity["id"],
        profile={"builtin:goals": "寻灯"},
    )
    with pytest.raises(StoryStateError) as exc_info:
        _run(definition.handler(context, args))
    message = str(exc_info.value)
    assert "structured profiles can only be included when creating an entity" in message
    assert "write_material_change" in message
    assert "stage_material_change" in message


# -- 2A. Inactive / unknown tool error guidance --------------------------------


@pytest.mark.parametrize(
    ("tool_name", "expected_group"),
    [
        ("read_chapter", "chapter.read"),
        ("read_document", "workspace.read"),
    ],
)
def test_inactive_tool_not_found_guides_model_to_request_capability(
    tmp_path: Path, tool_name: str, expected_group: str
) -> None:
    registry = build_story_tool_registry()
    _store, context = _setup(tmp_path)
    sink = _Sink()
    stream = stepping(
        _said(ToolCall(id="call-missing", name=tool_name, arguments={}), stop=StopReason.TOOL_USE),
        _said(TextContent(text="I will request the capability group first.")),
    )

    outcome = _run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="你好",
            context=context,
            on_event=sink,
        )
    )

    assert outcome.status == "completed"
    # Second request sent to the model MUST carry the enriched ToolResultMessage.
    next_messages = stream.calls[1][1].messages
    tool_results = [m for m in next_messages if isinstance(m, ToolResultMessage)]
    assert tool_results, "next model request must include ToolResultMessage"
    model_text = content_text(tool_results[-1].content)
    assert "not found" in model_text
    assert expected_group in model_text
    assert "request_tool_capabilities" in model_text

    # Event stream must carry the same actionable guidance.
    finished = sink.of("tool_finished")
    assert finished
    event_text = str(finished[-1].payload.get("error") or "")
    assert "not found" in event_text
    assert expected_group in event_text
    assert "request_tool_capabilities" in event_text


def test_missing_compact_family_guides_only_the_requested_operation_without_activating_it(tmp_path: Path) -> None:
    _, context = _setup(tmp_path)
    sink = _Sink()
    stream = stepping(
        _said(
            ToolCall(id="entities", name="yx_materials_read", arguments={"op": "list_story_entities", "limit": 50}),
            ToolCall(id="relations", name="yx_materials_read", arguments={"op": "list_story_relationships"}),
            stop=StopReason.TOOL_USE,
        ),
        _said(TextContent(text="Understood.")),
    )
    outcome = _run(CoreHarness(build_story_tool_registry(), stream_fn=stream, routing_mode="routed").run(
        prompt="你好", context=context, on_event=sink,
    ))
    assert outcome.status == "completed"
    messages = stream.calls[1][1].messages
    assert "list_story_entities" not in {tool.name for tool in get_current_tools(messages)}
    results = [m for m in messages if isinstance(m, ToolResultMessage)]
    assert len(results) == 2
    groups = {"entities": "materials.read.entities", "relations": "materials.read.relationships"}
    for result in results:
        assert result.is_error and result.tool_name == "yx_materials_read"
        text = content_text(result.content)
        assert f"request_tool_capabilities(groups=['{groups[result.tool_call_id]}'])" in text
        assert "get_story_graph" not in text and "ask_user_question" not in text
    assert [event.payload["error"] for event in sink.of("tool_finished")] == [
        content_text(m.content) for m in results
    ]


@pytest.mark.parametrize("family,op,restricted", [
    ("yx_chapter_read", "list_story_entities", False),
    ("yx_materials_read", "unknown_operation", False),
    ("yx_materials_read", ["list_story_entities"], False),
    ("yx_materials_read", "list_story_entities", True),
])
def test_unknown_or_ineligible_compact_operation_never_suggests_activation(
    tmp_path: Path, family: str, op: Any, restricted: bool,
) -> None:
    _, context = _setup(tmp_path)
    if restricted:
        context = replace(context, allowed_tool_names=frozenset({"request_tool_capabilities", "ask_user_question"}))
    stream = stepping(
        _said(ToolCall(id="missing", name=family, arguments={"op": op}), stop=StopReason.TOOL_USE),
        _said(TextContent(text="Understood.")),
    )
    outcome = _run(CoreHarness(build_story_tool_registry(), stream_fn=stream, routing_mode="routed").run(
        prompt="你好", context=context, on_event=_Sink(),
    ))
    assert outcome.status == "completed"
    result, = [m for m in stream.calls[1][1].messages if isinstance(m, ToolResultMessage)]
    text = content_text(result.content)
    assert result.is_error and "not found" in text
    assert "groups=[" not in text and "list_story_entities" not in text and "unknown_operation" not in text


def test_compact_guidance_is_scoped_to_one_call_and_only_rewrites_exact_missing_errors(tmp_path: Path) -> None:
    _, context = _setup(tmp_path)
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    exposed, _, manifest = _run(harness._prepare_exposure(context, "你好"))
    state = ToolExposureState(manifest=manifest, tool_context=exposed)
    other = ToolExposureState(manifest=manifest, tool_context=exposed)
    common = {"tool_name": "yx_materials_read", "tool_call_id": "same"}
    rewrite = ToolExposureController.rewrite_tool_not_found
    rewrite(SimpleNamespace(type="tool_execution_start", args={"op": "list_story_entities"}, **common), state)

    def finish(turn: ToolExposureState, text: str = "Tool yx_materials_read not found") -> str:
        result = {"content": [TextContent(text=text)]}
        rewrite(SimpleNamespace(type="tool_execution_end", result=result, is_error=True, **common), turn)
        return content_text(result["content"])

    assert "materials.read.entities" not in finish(other)
    error = "Tool yx_materials_read not found in project"
    assert finish(state, error) == error
    assert "materials.read.entities" not in finish(state)


def test_unknown_tool_not_found_lists_active_tools(tmp_path: Path) -> None:
    registry = build_story_tool_registry()
    _store, context = _setup(tmp_path)
    sink = _Sink()
    stream = stepping(
        _said(ToolCall(id="call-fake", name="workspace_read_file", arguments={}), stop=StopReason.TOOL_USE),
        _said(TextContent(text="Got it.")),
    )

    outcome = _run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="你好",
            context=context,
            on_event=sink,
        )
    )

    assert outcome.status == "completed"
    next_messages = stream.calls[1][1].messages
    tool_results = [m for m in next_messages if isinstance(m, ToolResultMessage)]
    model_text = content_text(tool_results[-1].content)
    assert "not found" in model_text
    assert "workspace_read_file" in model_text
    assert "request_tool_capabilities" in model_text
    # Always-on active tool names should be listed.
    assert "ask_user_question" in model_text


@pytest.mark.parametrize("mode", ["ask", "auto"])
def test_unauthorized_run_bash_not_found_never_suggests_activation(tmp_path: Path, mode: str) -> None:
    registry = build_story_tool_registry()
    _store, context = _setup(tmp_path, authorization_mode=mode)
    sink = _Sink()
    stream = stepping(
        _said(ToolCall(id="call-bash", name="run_bash", arguments={"command": "echo hi"}), stop=StopReason.TOOL_USE),
        _said(TextContent(text="Understood.")),
    )

    outcome = _run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="你好",
            context=context,
            on_event=sink,
        )
    )

    assert outcome.status == "completed"
    next_messages = stream.calls[1][1].messages
    tool_results = [m for m in next_messages if isinstance(m, ToolResultMessage)]
    model_text = content_text(tool_results[-1].content)
    assert "not found" in model_text
    assert "workspace.command" not in model_text
    assert "groups=['workspace.command']" not in model_text


# -- 2B. Read-only capability inheritance on continuation turns ----------------


def test_continuation_inherits_readonly_capability_but_never_write_capability(tmp_path: Path) -> None:
    registry = build_story_tool_registry()
    _store, context = _setup(tmp_path)
    sink = _Sink()
    prior_history = [
        UserMessage(content="阅读 guide.txt 并检查"),
        AssistantMessage(
            content=[
                ToolCall(
                    id="disc-1",
                    name="request_tool_capabilities",
                    arguments={"groups": ["workspace.read", "workspace.write"]},
                )
            ],
            stop_reason=StopReason.TOOL_USE,
        ),
        ToolResultMessage(
            tool_call_id="disc-1",
            tool_name="request_tool_capabilities",
            content=[TextContent(text='{"status": "queued"}')],
            details={
                "capability_statuses": [
                    {"capability": "workspace.read", "declaration_state": "queued"},
                    {"capability": "workspace.write", "declaration_state": "queued"},
                ]
            },
            is_error=False,
        ),
    ]
    stream = stepping(
        _said(ToolCall(id="doc-1", name="read_file", arguments={"path": "guide.txt"}), stop=StopReason.TOOL_USE),
        _said(TextContent(text="Read successfully.")),
    )

    outcome = _run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="继续",
            context=context,
            on_event=sink,
            message_history=prior_history,
        )
    )

    assert outcome.status == "completed"
    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "read_document" in declared
    assert "read_file" in declared
    assert "list_directory" in declared
    assert "search_files" in declared
    # Write capabilities MUST NEVER be auto-inherited.
    assert "write_file" not in declared
    assert "apply_patch" not in declared
    # Model called read_file directly without needing another request_tool_capabilities.
    finished = sink.of("tool_finished")
    assert len(finished) == 1
    assert finished[0].payload["tool_name"] == "read_file"
    assert finished[0].payload["outcome"] == "success"


def test_interrupted_prior_turn_inherits_readonly_from_json_history(tmp_path: Path) -> None:
    registry = build_story_tool_registry()
    _store, context = _setup(tmp_path)
    context = replace(context, context_snapshot={**context.context_snapshot, "_prior_turn_interrupted": True})
    prior_json_history = [
        {"role": "user", "content": "看一下 guide.txt"},
        {
            "role": "assistant",
            "content": [
                {
                    "type": "toolCall",
                    "id": "disc-json-1",
                    "name": "request_tool_capabilities",
                    "arguments": {"groups": ["workspace.read", "workspace.command"]},
                }
            ],
            "stop_reason": "toolUse",
        },
        {
            "role": "toolResult",
            "tool_call_id": "disc-json-1",
            "tool_name": "request_tool_capabilities",
            "content": [{"type": "text", "text": "ok"}],
            "details": {
                "capability_statuses": [
                    {"capability": "workspace.read", "declaration_state": "queued"},
                ]
            },
            "is_error": False,
        },
    ]
    stream = stepping(_said(TextContent(text="Resumed.")))

    outcome = _run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="帮我接着做",
            context=context,
            on_event=_Sink(),
            message_history=prior_json_history,
        )
    )

    assert outcome.status == "completed"
    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "read_document" in declared
    assert "read_file" in declared
    assert "run_bash" not in declared


def test_unrelated_turn_does_not_inherit_previous_readonly_capabilities(tmp_path: Path) -> None:
    registry = build_story_tool_registry()
    _store, context = _setup(tmp_path)
    prior_history = [
        UserMessage(content="阅读 guide.txt"),
        AssistantMessage(
            content=[
                ToolCall(
                    id="disc-1",
                    name="request_tool_capabilities",
                    arguments={"groups": ["workspace.read"]},
                )
            ],
            stop_reason=StopReason.TOOL_USE,
        ),
        ToolResultMessage(
            tool_call_id="disc-1",
            tool_name="request_tool_capabilities",
            content=[TextContent(text="ok")],
            is_error=False,
        ),
    ]
    stream = stepping(_said(TextContent(text="Hi!")))

    _run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="你好",
            context=context,
            on_event=_Sink(),
            message_history=prior_history,
        )
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "read_document" not in declared


# -- 3. get_story_entity friendly hint for non-entity ID prefixes --------------


@pytest.mark.parametrize(
    ("bad_id", "expected_prefix"),
    [
        ("thread_abc123", "thread_"),
        ("chapter_001", "chapter_"),
        ("fact_xyz", "fact_"),
        ("rel_999", "rel_"),
    ],
)
def test_get_story_entity_hints_for_non_entity_id_prefixes(
    tmp_path: Path, bad_id: str, expected_prefix: str
) -> None:
    _store, context = _setup(tmp_path)
    registry = build_story_tool_registry()
    definition = registry.get("get_story_entity")
    args = definition.args_model(id=bad_id)
    with pytest.raises(StoryStateError) as exc_info:
        _run(definition.handler(context, args))
    message = str(exc_info.value)
    assert message.startswith("entity not found")
    assert expected_prefix in message


def test_get_story_entity_plain_missing_id_keeps_exact_message(tmp_path: Path) -> None:
    _store, context = _setup(tmp_path)
    registry = build_story_tool_registry()
    definition = registry.get("get_story_entity")
    args = definition.args_model(id="ent_does_not_exist")
    with pytest.raises(StoryStateError) as exc_info:
        _run(definition.handler(context, args))
    assert str(exc_info.value) == "entity not found"
