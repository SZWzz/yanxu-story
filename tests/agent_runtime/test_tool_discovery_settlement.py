"""A declaration request has one receipt per call and one effective batch."""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from backend.agent_capability_status import normalize_status_record, stable_capability_request_id, status_fields
from backend.agent_core.events import ToolExecutionEnd
from backend.agent_core.messages import get_current_tools
from backend.agent_core.types import StopReason, SystemMessage, ToolResultMessage
from backend.agent_runtime.event_projection import EventProjector
from backend.agent_runtime.runner import CoreHarness
from backend.agent_runtime.tool_exposure_controller import ToolExposureController
from backend.agent_service import AgentService
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from tests.agent_runtime.test_core_runner import _Sink, _call, _said, _setup, _text, run, stepping
from tests.agent_runtime.test_core_service_flow import _submit_and_wait


def _discover(call_id, *groups):
    return _call(call_id, "request_tool_capabilities", {"groups": list(groups)})


def _batch(*calls):
    return _said(*calls, stop=StopReason.TOOL_USE)


def _receipt(call_id, group):
    request_id = stable_capability_request_id(
        project_id="alpha", session_id="session", turn_id="turn", tool_call_id=call_id, capability=group,
    )
    return {
        "capability": group,
        **status_fields(
            declaration_state="queued", reason_code="awaiting_batch_boundary",
            source_tool_call_id=call_id, request_id=request_id,
        ),
    }


def _submit(tmp_path, *calls):
    store = StoryStateStore(tmp_path, project_id="alpha")
    stream = stepping(_batch(*calls), _said(_text("完成")))
    service = AgentService(
        lambda _: store, lambda _: tmp_path,
        stream_fn_factory=lambda **_: stream, tool_routing_mode="routed",
    )
    session = service.create_session("alpha", authorization_mode="auto")
    turn = _submit_and_wait(service, session["id"], "discovery", "你好", {"failed", "succeeded"})
    assert turn["status"] == "succeeded", turn
    journal = AgentStore(store)
    entries = journal.list_transcript_entries(session["id"], limit=30)["entries"]
    for call in calls:
        assert sum(e["tool_call_id"] == call.id for e in entries) == 1
    status = journal.get_turn(turn["id"])["context"].get("_agent_capability_status_v1", [])
    return stream.calls[1][1].messages, status


def test_frozen_external_binding_preserves_the_case_of_its_server_id_in_status_records():
    group = "external.mcp.MyLibrary.read.0123456789abcdef"
    row = _receipt("req", group)
    assert normalize_status_record(row)["capability"] == group
    assert normalize_status_record({**row, "capability": "Fake.Untrusted"}) is None


def test_discovery_projection_exposes_only_public_status_fields():
    row = _receipt("one", "chapter.read")
    details = {"capability_statuses": [{**row, "accepted_run_id": "private", "data": "secret"}]}
    event = ToolExecutionEnd(
        tool_name="request_tool_capabilities", tool_call_id="one", is_error=False,
        result={"content": [_text("{}")], "details": details},
    )
    assert EventProjector().project(event)[0].payload["result"]["groups"] == [row]


def test_success_without_the_matching_live_receipt_cannot_silently_clear_the_queue(tmp_path):
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    exposed, _, manifest = run(harness._prepare_exposure(_setup(tmp_path)[-1], "你好"))
    state = {"tool_context": exposed, "manifest": manifest}
    runtime = exposed.context_snapshot["_tool_routing_runtime_state"]
    runtime["pending_capability_requests"] = {"current": ["chapter.read"]}

    class Batch:
        tool_results = [ToolResultMessage(
            tool_call_id="current", tool_name="request_tool_capabilities", is_error=False,
            details={}, content=[_text("{}")],
        )]

    with pytest.raises(AgentConflict, match="receipt"):
        harness._prepare_next_routed_turn(Batch(), state)
    assert runtime["pending_capability_requests"] == {"current": ["chapter.read"]}
    assert state["manifest"] == manifest


def test_suspended_batch_cannot_use_a_failed_or_unrelated_receipt_to_activate_tools(tmp_path):
    group = "chapter.read"
    context = replace(_setup(tmp_path)[-1], session_id="session", turn_id="turn")
    previous = ToolResultMessage(
        tool_name="request_tool_capabilities", tool_call_id="previous", is_error=False, content=[],
        details={"capability_statuses": [_receipt("previous", group)]},
    )
    wrong_call = replace(previous, tool_call_id="current")
    receipt = _receipt("current", group)
    matching = replace(wrong_call, details={"capability_statuses": [receipt]})
    failed = replace(matching, is_error=True)
    extract = ToolExposureController.capability_status_rows
    requests = {"current": [group]}
    assert extract([previous, failed, wrong_call], requests, context) == []
    assert extract([matching], requests, replace(context, project_id="beta")) == []
    assert extract([matching], requests, context) == [receipt]


@pytest.mark.parametrize("call_id", ["req01", "x" * 240], ids=["short", "long"])
def test_three_groups_keep_all_receipts_despite_the_model_result_limit(tmp_path, call_id):
    groups = ["chapter.read", "materials.write", "story.context"]
    messages, status = _submit(tmp_path, _discover(call_id, *groups))
    result = next(m for m in messages if isinstance(m, ToolResultMessage) and m.tool_call_id == call_id)
    assert not result.is_error
    text = result.content[0].text
    assert len(text) <= build_story_tool_registry().get("request_tool_capabilities").max_result_chars
    assert [row["capability"] for row in json.loads(text).get("groups", [])] == groups
    queued = result.details["capability_statuses"]
    assert [row["source_tool_call_id"] for row in queued] == [call_id] * 3
    assert {row["declaration_state"] for row in queued} == {"queued"}
    assert {"read_chapter", "write_entity_change", "get_current_context"} <= {
        t.name for t in get_current_tools(messages)
    }
    assert {r["request_id"]: r["declaration_state"] for r in status} == {
        r["request_id"]: "active" for r in queued
    }


def test_same_group_in_two_calls_settles_both_request_ids(tmp_path):
    messages, status = _submit(
        tmp_path, _discover("one", "chapter.read"), _discover("two", "chapter.read", "story.context"),
    )
    assert {t.name for t in get_current_tools(messages)} >= {"read_chapter", "get_current_context"}
    assert {(r["source_tool_call_id"], r["capability"]): r["declaration_state"] for r in status} == {
        ("one", "chapter.read"): "active",
        ("two", "chapter.read"): "active",
        ("two", "story.context"): "active",
    }
    assert len({r["request_id"] for r in status}) == 3


def test_requested_dependency_already_expanded_by_another_group_is_active(tmp_path):
    messages, status = _submit(tmp_path, _discover("one", "story.blueprint", "story.context"))
    assert {"read_blueprint", "get_current_context", "open_story_knowledge", "search_story_context"} <= {
        t.name for t in get_current_tools(messages)
    }
    assert {r["capability"]: r["declaration_state"] for r in status} == {
        "story.blueprint": "active",
        "story.context": "active",
    }


def test_later_batches_leave_settled_declarations_and_protocol_notes_intact(tmp_path):
    context = replace(_setup(tmp_path)[-1], authorization_mode="auto")
    stream = stepping(
        _batch(_discover("one", "story.blueprint")),
        _batch(_discover("two", "chapter.read")),
        _batch(_call("three", "list_story_chapters", {})),
        _said(_text("完成")),
    )
    snapshots = []

    async def capture(model, transcript, options=None):
        snapshots.append([
            m.content for m in transcript.messages
            if isinstance(m, SystemMessage) and str(m.content).startswith("能力声明结算：")
        ])
        return await stream(model, transcript, options)

    outcome = run(CoreHarness(build_story_tool_registry(), stream_fn=capture, routing_mode="routed").run(
        prompt="你好", context=context, on_event=_Sink(),
    ))
    assert outcome.status == "completed"
    assert len(snapshots[1]) == 1 and "story.blueprint" in snapshots[1][0]
    assert "新增工具操作协议" in snapshots[1][0]
    assert len(snapshots[2]) == 2 and snapshots[2][:1] == snapshots[1]
    assert "chapter.read" in snapshots[2][1]
    assert snapshots[3] == snapshots[2]
